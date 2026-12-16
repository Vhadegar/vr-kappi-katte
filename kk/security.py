import hashlib
import hmac
import secrets

from fastapi import HTTPException

from kk.db import connect, one

ITERATIONS = 600_000


def hash_password(password):
    if not isinstance(password, str) or not 10 <= len(password) <= 128:
        raise ValueError('Use a password of 10 to 128 characters.')
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), ITERATIONS).hex()
    return f'pbkdf2_sha256${ITERATIONS}${salt}${digest}'


def verify_password(password, encoded):
    try:
        algorithm, iterations, salt, digest = encoded.split('$')
        if algorithm != 'pbkdf2_sha256' or not 100_000 <= int(iterations) <= 2_000_000:
            return False
        actual = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), int(iterations)).hex()
        return hmac.compare_digest(digest, actual)
    except (ValueError, TypeError, AttributeError):
        return False


DUMMY_HASH = hash_password(secrets.token_urlsafe(32))


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def login(username, password):
    authenticated = False
    token = None
    with connect() as c:
        user = one(c, '''SELECT *, CASE WHEN LockedUntil>SYSUTCDATETIME() THEN 1 ELSE 0 END AS Locked
            FROM dbo.AppUsers WITH(UPDLOCK,HOLDLOCK) WHERE Username=?''', username)
        valid = verify_password(password, user['PasswordHash'] if user and user['PasswordHash'] else DUMMY_HASH)
        if user and user['IsActive'] and not user['Locked']:
            if valid:
                token = secrets.token_urlsafe(32)
                c.execute('UPDATE dbo.AppUsers SET FailedLoginCount=0,LockedUntil=NULL WHERE UserId=?', user['UserId'])
                c.execute('DELETE FROM dbo.AppSessions WHERE ExpiresAt<=SYSUTCDATETIME()')
                c.execute('''INSERT dbo.AppSessions(TokenHash,UserId,ExpiresAt)
                    VALUES(?,?,DATEADD(hour,12,SYSUTCDATETIME()))''', token_hash(token), user['UserId'])
                authenticated = True
            else:
                c.execute('''UPDATE dbo.AppUsers SET
                    LockedUntil=CASE WHEN FailedLoginCount>=4 THEN DATEADD(minute,15,SYSUTCDATETIME()) ELSE NULL END,
                    FailedLoginCount=CASE WHEN FailedLoginCount>=4 THEN 0 ELSE FailedLoginCount+1 END WHERE UserId=?''', user['UserId'])
    if not authenticated:
        raise HTTPException(401, 'Incorrect credentials, inactive account, or temporarily locked account.')
    return token


def get_user(token):
    if not token or len(token) > 128:
        raise HTTPException(401, 'Sign in to continue.')
    with connect() as c:
        user = one(c, '''SELECT u.UserId,u.RestaurantId,u.Username,u.DisplayName,u.RoleCode
            FROM dbo.AppSessions s JOIN dbo.AppUsers u ON u.UserId=s.UserId
            WHERE s.TokenHash=? AND s.ExpiresAt>SYSUTCDATETIME() AND u.IsActive=1''', token_hash(token))
    if not user:
        raise HTTPException(401, 'Sign in to continue.')
    return user


def require_role(user, *roles):
    if user['RoleCode'] not in roles:
        raise HTTPException(403, 'Your account does not have permission for this action.')
