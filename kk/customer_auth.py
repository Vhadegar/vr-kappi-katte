"""Google customer identities and staff-approved mobile loyalty links."""
import hashlib
import hmac
import os
import re
import secrets
from urllib.parse import urlsplit
from fastapi import HTTPException
from kk.db import connect, one, database_name
from kk.loyalty import phone_number
from kk.security import token_hash
from kk.service import lock_restaurant

COOKIE = 'kaapi_customer_session'
NONCE_COOKIE = 'kaapi_google_nonce'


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
    return public_origin()+'/customer' if public_origin() else ''


def config():
    client_id = os.getenv('VR_GOOGLE_CLIENT_ID', '').strip()
    enabled = bool(os.getenv('VR_CUSTOMER_PORTAL_ENABLED', 'no').lower() == 'yes' and
        os.getenv('VR_COOKIE_SECURE', 'no').lower() == 'yes' and public_origin() and
        re.fullmatch(r'[A-Za-z0-9_-]+\.apps\.googleusercontent\.com', client_id))
    key, mode = os.getenv('VR_RAZORPAY_KEY_ID', ''), os.getenv('VR_RAZORPAY_MODE', 'test').lower()
    payments = (enabled and os.getenv('VR_ONLINE_ORDERING_ENABLED', 'no').lower() == 'yes' and
        mode in {'test', 'live'} and key.startswith('rzp_'+mode+'_') and os.getenv('VR_RAZORPAY_KEY_SECRET') and
        os.getenv('VR_RAZORPAY_WEBHOOK_SECRET') and os.getenv('VR_SHOP_ADDRESS') and os.getenv('VR_SHOP_PHONE') and
        ((mode == 'live' and database_name() == 'VR_Kappi_Katte') or
         (mode == 'test' and database_name().startswith('VR_Kappi_Katte_Test_'))))
    return dict(counter_ordering_enabled=enabled,enabled=enabled, google_client_id=client_id if enabled else '', ordering_enabled=bool(payments),
        payment_mode=mode, shop_name='Kaapi Katte', shop_address=os.getenv('VR_SHOP_ADDRESS', ''),
        shop_phone=os.getenv('VR_SHOP_PHONE', ''), portal_url=portal_url())


def require_portal(ordering=False):
    settings = config()
    if not settings['enabled'] or (ordering and not settings['ordering_enabled']):
        raise HTTPException(503, 'Online '+('ordering' if ordering else 'Google sign-in')+' is not available yet. Please contact the cafe.')


def restaurant_id():
    return int(os.getenv('VR_PORTAL_RESTAURANT_ID', '1'))


def indian_mobile(raw):
    phone = phone_number(raw)
    if not re.fullmatch(r'[6-9][0-9]{9}', phone):
        raise ValueError('Enter a 10-digit Indian mobile number.')
    return phone


def start_google(ip, old_nonce=None):
    require_portal()
    nonce, rid = secrets.token_urlsafe(32), restaurant_id()
    ip_hash = hashlib.sha256(str(ip).encode()).hexdigest()
    with connect() as c:
        lock_restaurant(c, {'RestaurantId': rid})
        limits = one(c, '''SELECT COUNT(*) AS total,
            COALESCE(SUM(CASE WHEN IpHash=? THEN 1 ELSE 0 END),0) AS ip_count
            FROM dbo.CustomerGoogleNonces WHERE RestaurantId=? AND CreatedAt>DATEADD(hour,-1,SYSUTCDATETIME())''', ip_hash, rid)
        if limits['ip_count'] >= 60 or limits['total'] >= 1000:
            raise HTTPException(429, 'Too many sign-in requests. Please try later.')
        if old_nonce and len(old_nonce) <= 128:
            c.execute('UPDATE dbo.CustomerGoogleNonces SET Consumed=1 WHERE NonceHash=? AND RestaurantId=?', token_hash(old_nonce), rid)
        c.execute('INSERT dbo.CustomerGoogleNonces(NonceHash,RestaurantId,ExpiresAt,IpHash) VALUES(?,?,DATEADD(minute,10,SYSUTCDATETIME()),?)', token_hash(nonce), rid, ip_hash)
        c.execute('DELETE FROM dbo.CustomerGoogleNonces WHERE ExpiresAt<DATEADD(day,-1,SYSUTCDATETIME())')
    return nonce


def validate_google_claims(claims, nonce):
    if (claims.get('iss') not in {'accounts.google.com', 'https://accounts.google.com'} or
        claims.get('aud') != os.getenv('VR_GOOGLE_CLIENT_ID', '').strip() or
        claims.get('email_verified') is not True or
        not isinstance(claims.get('sub'), str) or not 1 <= len(claims['sub']) <= 255 or
        not isinstance(claims.get('nonce'), str) or not hmac.compare_digest(claims['nonce'], nonce)):
        raise HTTPException(401, 'Google sign-in could not be verified. Reload the page and try again.')
    email = str(claims.get('email', '')).strip()
    if not email or len(email) > 254:
        raise HTTPException(401, 'A verified Google email is required.')
    return {'sub': claims['sub'], 'email': email, 'name': str(claims.get('name', '') or email)[:120]}


def verify_google_credential(credential, nonce):
    if not isinstance(credential, str) or len(credential) > 12000 or credential.count('.') != 2:
        raise HTTPException(401, 'Invalid Google credential.')
    from google.oauth2 import id_token
    from google.auth.transport.requests import Request
    from google.auth.exceptions import GoogleAuthError
    class BoundedRequest(Request):
        def __call__(self, *args, **kwargs):
            kwargs['timeout'] = 10
            return super().__call__(*args, **kwargs)
    try:
        claims = id_token.verify_oauth2_token(credential, BoundedRequest(), os.environ['VR_GOOGLE_CLIENT_ID'].strip())
    except ValueError:
        raise HTTPException(401, 'Google sign-in expired or could not be verified.') from None
    except GoogleAuthError:
        raise HTTPException(503, 'Google verification is temporarily unavailable. Please try again.') from None
    return validate_google_claims(claims, nonce)


def _nonce(c, nonce, rid):
    return one(c, '''SELECT *,CASE WHEN ExpiresAt>SYSUTCDATETIME() THEN 1 ELSE 0 END AS Alive
        FROM dbo.CustomerGoogleNonces WITH(UPDLOCK,HOLDLOCK) WHERE NonceHash=? AND RestaurantId=?''', token_hash(nonce), rid)


def google_login(credential, nonce):
    require_portal()
    if not isinstance(nonce, str) or not 20 <= len(nonce) <= 128:
        raise HTTPException(401, 'Reload the sign-in page and try again.')
    rid = restaurant_id()
    with connect() as c:
        lock_restaurant(c, {'RestaurantId': rid})
        challenge = _nonce(c, nonce, rid)
        if not challenge or not challenge['Alive'] or challenge['Consumed'] or challenge['Attempts'] >= 5:
            raise HTTPException(401, 'Sign-in request expired. Reload the page.')
        c.execute('UPDATE dbo.CustomerGoogleNonces SET Attempts=Attempts+1 WHERE NonceHash=?', token_hash(nonce))
    claims = verify_google_credential(credential, nonce)
    with connect() as c:
        lock_restaurant(c, {'RestaurantId': rid})
        challenge = _nonce(c, nonce, rid)
        if not challenge or not challenge['Alive'] or challenge['Consumed']:
            raise HTTPException(401, 'Sign-in request expired or was already used.')
        account = one(c, 'SELECT GoogleAccountId FROM dbo.CustomerGoogleAccounts WHERE RestaurantId=? AND GoogleSubject=?', rid, claims['sub'])
        if account:
            gid = account['GoogleAccountId']
            c.execute('UPDATE dbo.CustomerGoogleAccounts SET Email=?,DisplayName=? WHERE GoogleAccountId=?', claims['email'], claims['name'], gid)
        else:
            gid = one(c, '''INSERT dbo.CustomerGoogleAccounts(RestaurantId,GoogleSubject,Email,DisplayName)
                OUTPUT INSERTED.GoogleAccountId VALUES(?,?,?,?)''', rid, claims['sub'], claims['email'], claims['name'])['GoogleAccountId']
        c.execute('UPDATE dbo.CustomerGoogleNonces SET Consumed=1 WHERE NonceHash=?', token_hash(nonce))
        token = secrets.token_urlsafe(32)
        c.execute('DELETE FROM dbo.CustomerGoogleSessions WHERE ExpiresAt<=SYSUTCDATETIME()')
        c.execute('INSERT dbo.CustomerGoogleSessions(TokenHash,RestaurantId,GoogleAccountId,ExpiresAt) VALUES(?,?,?,DATEADD(day,7,SYSUTCDATETIME()))', token_hash(token), rid, gid)
    return token


def customer_session(token):
    require_portal()
    if not token or len(token) > 128:
        raise HTTPException(401, 'Sign in with Google to continue.')
    with connect() as c:
        account = one(c, '''SELECT g.GoogleAccountId,g.RestaurantId,g.CustomerId,g.Email,g.DisplayName,
            g.LinkedPhone,c.Name,c.Phone FROM dbo.CustomerGoogleSessions s
            JOIN dbo.CustomerGoogleAccounts g ON g.GoogleAccountId=s.GoogleAccountId AND g.RestaurantId=s.RestaurantId
            LEFT JOIN dbo.Customers c ON c.CustomerId=g.CustomerId AND c.RestaurantId=g.RestaurantId
            WHERE s.TokenHash=? AND s.ExpiresAt>SYSUTCDATETIME() AND s.RestaurantId=?''', token_hash(token), restaurant_id())
    if not account:
        raise HTTPException(401, 'Your session expired. Please sign in with Google again.')
    if account['CustomerId']:
        if not account['Phone'] or phone_number(account['Phone']) != account['LinkedPhone']:
            raise HTTPException(409, 'The linked mobile record changed. Please ask the cafe owner to review it.')
        account['Phone'] = indian_mobile(account['Phone'])
    else:
        account['Name'], account['Phone'] = account['DisplayName'], ''
    return account


def linked_customer(token):
    account = customer_session(token)
    if not account['CustomerId']:
        raise HTTPException(403, 'Ask cafe staff to link your mobile number first. Your existing rewards will be preserved.')
    return account


def logout(token):
    if token and len(token) <= 128:
        with connect() as c:
            c.execute('DELETE FROM dbo.CustomerGoogleSessions WHERE TokenHash=?', token_hash(token))
