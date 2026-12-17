"""One-time, in-person staff approval. Never match a Google account by email/mobile input alone."""
import re
import secrets
from fastapi import HTTPException
from kk import customer_auth
from kk.db import one, rows
from kk.finance import begin_request
from kk.security import token_hash, require_role
from kk.service import lock_restaurant, audit

ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'


def normal_code(raw):
    value = str(raw or '').replace('-', '').replace(' ', '').upper()
    if not re.fullmatch(r'[A-HJ-NP-Z2-9]{8}', value):
        raise ValueError('Enter the eight-character code shown on the customer phone.')
    return value


def issue_code(c, account):
    lock_restaurant(c, account)
    current = one(c, 'SELECT CustomerId FROM dbo.CustomerGoogleAccounts WHERE RestaurantId=? AND GoogleAccountId=?', account['RestaurantId'], account['GoogleAccountId'])
    if not current or current['CustomerId'] is not None:
        raise HTTPException(409, 'This Google account is already linked. Refresh your account.')
    counts = one(c, '''SELECT COUNT(*) AS total,
        COALESCE(SUM(CASE WHEN CreatedAt>DATEADD(second,-30,SYSUTCDATETIME()) THEN 1 ELSE 0 END),0) AS recent
        FROM dbo.CustomerLinkCodes WHERE RestaurantId=? AND GoogleAccountId=? AND CreatedAt>DATEADD(hour,-1,SYSUTCDATETIME())''', account['RestaurantId'], account['GoogleAccountId'])
    if counts['recent'] or counts['total'] >= 10:
        raise HTTPException(429, 'Please wait before creating another linking code.')
    code = ''.join(secrets.choice(ALPHABET) for _ in range(8))
    c.execute('UPDATE dbo.CustomerLinkCodes SET UsedAt=SYSUTCDATETIME() WHERE RestaurantId=? AND GoogleAccountId=? AND UsedAt IS NULL', account['RestaurantId'], account['GoogleAccountId'])
    c.execute('INSERT dbo.CustomerLinkCodes(CodeHash,RestaurantId,GoogleAccountId,ExpiresAt) VALUES(?,?,?,DATEADD(minute,5,SYSUTCDATETIME()))', token_hash(code), account['RestaurantId'], account['GoogleAccountId'])
    return {'code': code[:4]+'-'+code[4:], 'expires_in': 300}


def resolve(c, user, p):
    code, phone = normal_code(p.get('code')), customer_auth.indian_mobile(p.get('phone'))
    claim = one(c, '''SELECT l.CodeHash,l.GoogleAccountId,g.Email,g.DisplayName,g.CustomerId,
        CASE WHEN l.ExpiresAt>SYSUTCDATETIME() AND l.UsedAt IS NULL THEN 1 ELSE 0 END AS Valid
        FROM dbo.CustomerLinkCodes l JOIN dbo.CustomerGoogleAccounts g ON g.GoogleAccountId=l.GoogleAccountId
        WHERE l.CodeHash=? AND l.RestaurantId=?''', token_hash(code), user['RestaurantId'])
    if not claim or not claim['Valid'] or claim['CustomerId'] is not None:
        raise HTTPException(409, 'Linking code expired, used or already linked. Ask the customer for a fresh code.')
    matches = rows(c, 'SELECT CustomerId,Name,Phone FROM dbo.Customers WHERE RestaurantId=? AND (Phone=? OR Phone=?)', user['RestaurantId'], phone, '91'+phone)
    if len(matches) > 1:
        raise ValueError('Duplicate mobile records found. Ask the owner to resolve them before linking.')
    customer = matches[0] if matches else None
    if customer and one(c, 'SELECT GoogleAccountId FROM dbo.CustomerGoogleAccounts WHERE RestaurantId=? AND CustomerId=?', user['RestaurantId'], customer['CustomerId']):
        raise HTTPException(409, 'This mobile record is linked to another Google account. Only the owner can unlink it after review.')
    return claim, customer, phone


def preview(c, user, p):
    lock_restaurant(c, user)
    claim, customer, phone = resolve(c, user, p)
    return dict(google_name=claim['DisplayName'], google_email=claim['Email'], phone=phone,
        customer_name=customer['Name'] if customer else claim['DisplayName'], existing=customer is not None)


def link(c, user, p):
    lock_restaurant(c, user)
    if p.get('confirmed_mobile') is not True:
        raise ValueError('Confirm the customer mobile number in person before linking.')
    if not begin_request(c, user, {**p, 'operation': 'link_google_customer'}):
        return {'ok': True}
    claim, customer, phone = resolve(c, user, p)
    cid = customer['CustomerId'] if customer else None
    if cid is None:
        name = str(p.get('name') or claim['DisplayName']).strip()
        if not 2 <= len(name) <= 120:
            raise ValueError('Enter a customer name from 2 to 120 characters.')
        cid = one(c, 'INSERT dbo.Customers(RestaurantId,Name,Phone) OUTPUT INSERTED.CustomerId VALUES(?,?,?)', user['RestaurantId'], name, phone)['CustomerId']
    # Existing CustomerId, balances, coupons, menu and historical orders are untouched.
    c.execute('''UPDATE dbo.CustomerGoogleAccounts SET CustomerId=?,LinkedPhone=?,LinkedBy=?,LinkedAt=SYSUTCDATETIME()
        WHERE RestaurantId=? AND GoogleAccountId=?''', cid, phone, user['UserId'], user['RestaurantId'], claim['GoogleAccountId'])
    c.execute('UPDATE dbo.CustomerLinkCodes SET UsedAt=SYSUTCDATETIME() WHERE CodeHash=?', claim['CodeHash'])
    audit(c, user, 'LINK_GOOGLE_CUSTOMER', 'CUSTOMER', cid, {'google_account_id': claim['GoogleAccountId'], 'confirmed_in_person': True})
    return {'ok': True}


def lookup(c, user, raw_phone):
    phone = customer_auth.indian_mobile(raw_phone)
    return one(c, '''SELECT g.GoogleAccountId AS id,g.Email AS email,g.DisplayName AS google_name,c.Name AS customer_name,
        g.LinkedPhone AS phone,CONVERT(varchar(18),g.Version,1) AS revision FROM dbo.CustomerGoogleAccounts g JOIN dbo.Customers c ON c.CustomerId=g.CustomerId
        WHERE g.RestaurantId=? AND (c.Phone=? OR c.Phone=?)''', user['RestaurantId'], phone, '91'+phone)


def unlink(c, user, p):
    require_role(user, 'OWNER', 'ADMIN')
    lock_restaurant(c, user)
    reason = str(p.get('reason', '')).strip()
    if not 3 <= len(reason) <= 500:
        raise ValueError('Enter a reason for unlinking (3–500 characters).')
    if not begin_request(c, user, {**p, 'operation': 'unlink_google_customer'}):
        return {'ok': True}
    account = one(c, 'SELECT CustomerId,CONVERT(varchar(18),Version,1) AS revision FROM dbo.CustomerGoogleAccounts WHERE RestaurantId=? AND GoogleAccountId=?', user['RestaurantId'], int(p['id']))
    if not account or account['CustomerId'] is None or account['revision']!=p.get('revision'):
        raise HTTPException(409, 'This account link changed. Look it up again before unlinking.')
    c.execute('DELETE FROM dbo.CustomerGoogleSessions WHERE RestaurantId=? AND GoogleAccountId=?', user['RestaurantId'], int(p['id']))
    c.execute('UPDATE dbo.CustomerLinkCodes SET UsedAt=SYSUTCDATETIME() WHERE RestaurantId=? AND GoogleAccountId=? AND UsedAt IS NULL', user['RestaurantId'], int(p['id']))
    c.execute('UPDATE dbo.CustomerGoogleAccounts SET CustomerId=NULL,LinkedPhone=NULL,LinkedBy=NULL,LinkedAt=NULL WHERE RestaurantId=? AND GoogleAccountId=?', user['RestaurantId'], int(p['id']))
    audit(c, user, 'UNLINK_GOOGLE_CUSTOMER', 'CUSTOMER', account['CustomerId'], {'google_account_id': int(p['id']), 'reason': reason})
    return {'ok': True}
