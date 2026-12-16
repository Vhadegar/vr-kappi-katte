"""SMS-verified customer sessions, isolated from staff authentication."""
import hashlib
import os
import re
import secrets
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi import HTTPException
from kk import providers
from kk.db import connect, one, rows, database_name
from kk.loyalty import phone_number
from kk.security import token_hash
from kk.service import lock_restaurant

COOKIE = 'kaapi_customer_session'


def public_origin():
    value = os.getenv('VR_PUBLIC_ORIGIN', '').strip().rstrip('/')
    try:
        p = urlsplit(value)
        p.port
    except ValueError:
        return ''
    if any(c.isspace() for c in value):
        return ''
    if p.scheme != 'https' or not p.hostname or p.username or p.password or p.path or p.query or p.fragment:
        return ''
    return value


def portal_url():
    origin = public_origin()
    return origin+'/customer' if origin else ''


def config():
    enabled = (os.getenv('VR_CUSTOMER_PORTAL_ENABLED', 'no').lower() == 'yes' and
               os.getenv('VR_COOKIE_SECURE', 'no').lower() == 'yes' and public_origin() and
               os.getenv('VR_MSG91_AUTH_KEY') and os.getenv('VR_MSG91_TEMPLATE_ID'))
    key = os.getenv('VR_RAZORPAY_KEY_ID', '')
    mode = os.getenv('VR_RAZORPAY_MODE', 'test').lower()
    payments = (enabled and os.getenv('VR_ONLINE_ORDERING_ENABLED', 'no').lower() == 'yes' and
                mode in {'test', 'live'} and key.startswith('rzp_'+mode+'_') and
                os.getenv('VR_RAZORPAY_KEY_SECRET') and os.getenv('VR_RAZORPAY_WEBHOOK_SECRET') and
                os.getenv('VR_SHOP_ADDRESS') and os.getenv('VR_SHOP_PHONE') and
                ((mode == 'live' and database_name() == 'VR_Kappi_Katte') or
                 (mode == 'test' and database_name().startswith('VR_Kappi_Katte_Test_'))))
    return dict(enabled=bool(enabled), ordering_enabled=bool(payments), payment_mode=mode,
                shop_name='Kaapi Katte', shop_address=os.getenv('VR_SHOP_ADDRESS', ''),
                shop_phone=os.getenv('VR_SHOP_PHONE', ''), portal_url=portal_url())


def require_portal(ordering=False):
    settings = config()
    if not settings['enabled'] or (ordering and not settings['ordering_enabled']):
        raise HTTPException(503, 'Online '+('ordering' if ordering else 'sign-in')+' is not available yet. Please contact the cafe.')


def restaurant_id():
    return int(os.getenv('VR_PORTAL_RESTAURANT_ID', '1'))


def indian_mobile(raw):
    phone = phone_number(raw)
    if not re.fullmatch(r'[6-9][0-9]{9}', phone):
        raise ValueError('Enter a 10-digit Indian mobile number.')
    return phone


def send_code(raw_phone, ip):
    require_portal()
    phone, rid = indian_mobile(raw_phone), restaurant_id()
    ip_hash = hashlib.sha256((os.environ['VR_MSG91_AUTH_KEY']+'|'+str(ip)).encode()).hexdigest()
    challenge = str(uuid4())
    with connect() as c:
        lock_restaurant(c, {'RestaurantId': rid})
        limits = one(c, '''SELECT
            COALESCE(SUM(CASE WHEN Phone=? AND CreatedAt>DATEADD(second,-60,SYSUTCDATETIME()) THEN 1 ELSE 0 END),0) AS recent,
            COALESCE(SUM(CASE WHEN Phone=? AND CreatedAt>DATEADD(hour,-1,SYSUTCDATETIME()) THEN 1 ELSE 0 END),0) AS phone_count,
            COALESCE(SUM(CASE WHEN IpHash=? AND CreatedAt>DATEADD(hour,-1,SYSUTCDATETIME()) THEN 1 ELSE 0 END),0) AS ip_count,
            COUNT(*) AS day_count FROM dbo.CustomerOtpChallenges
            WHERE RestaurantId=? AND CreatedAt>DATEADD(day,-1,SYSUTCDATETIME())''', phone, phone, ip_hash, rid)
        if limits['recent'] or limits['phone_count'] >= 5 or limits['ip_count'] >= 20 or limits['day_count'] >= 100:
            raise HTTPException(429, 'Too many SMS requests. Wait before requesting another code.')
        c.execute('UPDATE dbo.CustomerOtpChallenges SET Consumed=1 WHERE RestaurantId=? AND Phone=? AND Consumed=0', rid, phone)
        c.execute('''INSERT dbo.CustomerOtpChallenges(ChallengeId,RestaurantId,Phone,IpHash,ExpiresAt)
            VALUES(?,?,?,?,DATEADD(minute,5,SYSUTCDATETIME()))''', challenge, rid, phone, ip_hash)
        c.execute('DELETE FROM dbo.CustomerOtpChallenges WHERE CreatedAt<DATEADD(day,-7,SYSUTCDATETIME())')
    # Attempt is committed before sending, so outages cannot bypass SMS rate limits.
    providers.send_otp(phone)
    with connect() as c:
        c.execute('UPDATE dbo.CustomerOtpChallenges SET Sent=1 WHERE ChallengeId=?', challenge)
    return {'challenge_id': challenge, 'retry_after': 60, 'expires_in': 300}


def verify_code(challenge_id, code):
    require_portal()
    challenge_id = str(UUID(str(challenge_id)))
    if not re.fullmatch(r'[0-9]{6}', str(code)):
        raise ValueError('Enter the six-digit SMS code.')
    rid, token = restaurant_id(), None
    with connect() as c:
        lock_restaurant(c, {'RestaurantId': rid})
        challenge = one(c, '''SELECT *,CASE WHEN ExpiresAt>SYSUTCDATETIME() THEN 1 ELSE 0 END AS Alive
            FROM dbo.CustomerOtpChallenges WITH(UPDLOCK,HOLDLOCK) WHERE ChallengeId=? AND RestaurantId=?''', challenge_id, rid)
        if not challenge or not challenge['Alive'] or not challenge['Sent'] or challenge['Consumed'] or challenge['Attempts'] >= 5:
            raise HTTPException(401, 'Code expired or unavailable. Request a new SMS code.')
        c.execute('UPDATE dbo.CustomerOtpChallenges SET Attempts=Attempts+1 WHERE ChallengeId=?', challenge_id)
        # Failed checks must commit the attempt counter; do not raise inside this transaction.
        provider_error = None
        try:
            valid = providers.verify_otp(challenge['Phone'], str(code))
        except HTTPException as exc:
            valid, provider_error = False, exc
        if valid:
            phone = challenge['Phone']
            matches = rows(c, 'SELECT CustomerId FROM dbo.Customers WHERE RestaurantId=? AND (Phone=? OR Phone=?)', rid, phone, '91'+phone)
            if len(matches) > 1:
                raise HTTPException(409, 'This mobile has duplicate customer records. Please ask the cafe to resolve them.')
            cid = matches[0]['CustomerId'] if matches else one(c,
                "INSERT dbo.Customers(RestaurantId,Name,Phone) OUTPUT INSERTED.CustomerId VALUES(?,N'Customer',?)", rid, phone)['CustomerId']
            c.execute('UPDATE dbo.CustomerOtpChallenges SET Consumed=1 WHERE ChallengeId=?', challenge_id)
            token = secrets.token_urlsafe(32)
            c.execute('DELETE FROM dbo.CustomerSessions WHERE ExpiresAt<=SYSUTCDATETIME()')
            c.execute('INSERT dbo.CustomerSessions(TokenHash,RestaurantId,CustomerId,Phone,ExpiresAt) VALUES(?,?,?,?,DATEADD(day,7,SYSUTCDATETIME()))', token_hash(token), rid, cid, phone)
    if not token:
        if provider_error:
            raise provider_error
        raise HTTPException(401, 'Incorrect or expired SMS code.')
    return token


def customer_session(token):
    require_portal()
    if not token or len(token) > 128:
        raise HTTPException(401, 'Verify your mobile number to continue.')
    with connect() as c:
        customer = one(c, '''SELECT c.CustomerId,c.RestaurantId,c.Name,c.Phone FROM dbo.CustomerSessions s
            JOIN dbo.Customers c ON c.CustomerId=s.CustomerId AND c.RestaurantId=s.RestaurantId
            WHERE s.TokenHash=? AND s.ExpiresAt>SYSUTCDATETIME() AND s.RestaurantId=?
            AND (c.Phone=s.Phone OR c.Phone='91'+s.Phone)''', token_hash(token), restaurant_id())
    if not customer:
        raise HTTPException(401, 'Your session expired. Please verify your mobile number again.')
    customer['Phone'] = indian_mobile(customer['Phone'])
    return customer


def logout(token):
    if token and len(token) <= 128:
        with connect() as c:
            c.execute('DELETE FROM dbo.CustomerSessions WHERE TokenHash=?', token_hash(token))
