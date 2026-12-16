import argparse
import getpass
import os

import pyodbc
import uvicorn

from kk.db import connect, initialize, one, database_name, check_schema
from kk.security import hash_password


def provision(username):
    with connect() as c:
        user = one(c, 'SELECT UserId FROM dbo.AppUsers WHERE Username=?', username)
    if not user:
        raise ValueError('User not found. Run --init-db first; choose vr_owner, vr_staff or vr_admin.')
    password = getpass.getpass(f'Create password for {username} (10–128 characters): ')
    if password != getpass.getpass('Confirm password: '):
        raise ValueError('Passwords do not match.')
    digest = hash_password(password)
    with connect() as c:
        c.execute('UPDATE dbo.AppUsers SET PasswordHash=?,IsActive=1,FailedLoginCount=0,LockedUntil=NULL WHERE UserId=?', digest, user['UserId'])
        c.execute('DELETE FROM dbo.AppSessions WHERE UserId=?', user['UserId'])
    print(f'{username} is ready. Existing sessions were signed out.')


def main():
    parser = argparse.ArgumentParser(description='VR Kappi Katte FastAPI + SQL Server')
    parser.add_argument('--init-db', action='store_true', help='Create/update VR Kappi Katte schema and starter records')
    parser.add_argument('--set-password', metavar='USERNAME', help='Securely set password locally; enables account')
    parser.add_argument('--reset-password', action='store_true', help='Reset vr_owner password')
    parser.add_argument('--check-db', action='store_true')
    parser.add_argument('--setup-accounts', action='store_true', help='Provision starter accounts that do not have passwords')
    parser.add_argument('--host', default=os.getenv('VR_HOST', '127.0.0.1'))
    parser.add_argument('--port', type=int, default=int(os.getenv('VR_PORT', '8096')))
    args = parser.parse_args()
    try:
        if args.init_db:
            initialize()
            print(f'{database_name()} SQL Server schema is ready. Provision vr_owner, vr_staff and vr_admin passwords next.')
            return
        if args.set_password or args.reset_password:
            provision(args.set_password or 'vr_owner')
            return
        if args.setup_accounts:
            for username in ('vr_owner', 'vr_staff', 'vr_admin'):
                with connect() as c:
                    configured = one(c, 'SELECT PasswordHash FROM dbo.AppUsers WHERE Username=?', username)
                if not configured:
                    raise ValueError('Run --init-db first.')
                if not configured['PasswordHash']:
                    provision(username)
                else:
                    print(f'{username} already configured; password preserved.')
            return
        with connect() as c:
            check_schema(c)
            check = one(c, "SELECT DB_NAME() AS Name,OBJECT_ID('dbo.AppSessions') AS Sessions")
            if not check['Sessions']:
                raise ValueError('Run SETUP-DELL.bat or python app.py --init-db first.')
            enabled = one(c, 'SELECT COUNT(*) AS n FROM dbo.AppUsers WHERE IsActive=1')['n']
        print(f"Connected to SQL Server database {check['Name']} using Windows Authentication.")
        if args.check_db:
            return
        if not enabled:
            raise ValueError('No active users. Set account passwords with SETUP-DELL.bat first.')
    except (ValueError, pyodbc.Error) as exc:
        print(f'Setup error: {exc}\nCheck .env, SQL Server service, ODBC Driver 17 and Windows account permissions.')
        raise SystemExit(1)
    print(f'Open http://localhost:{args.port} on the Dell. Keep this window open.')
    uvicorn.run('kk.api:app', host=args.host, port=args.port, proxy_headers=True, forwarded_allow_ips='127.0.0.1')
