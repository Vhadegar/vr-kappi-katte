"""Opt-in real SQL Server tests. Creates and drops ONLY a unique VR_Kappi_Katte_Test_* DB."""
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from uuid import uuid4

import pyodbc
import pytest
from fastapi.testclient import TestClient

from kk import db
from kk.api import app
from kk.security import hash_password

pytestmark = pytest.mark.skipif(os.getenv('VR_RUN_SQL_TESTS') != '1', reason='Set VR_RUN_SQL_TESTS=1 for an isolated SQL Server test database.')
HEADERS = {'X-KK-POS': '1'}
PASSWORD = 'integration-only-password'


@pytest.fixture(scope='module')
def database():
    old = os.environ.get('VR_DATABASE')
    name = 'VR_Kappi_Katte_Test_' + uuid4().hex
    os.environ['VR_DATABASE'] = name
    pyodbc.pooling = False
    try:
        db.initialize()
        db.initialize()  # Rerunning setup must not overwrite seed records or fail.
        with db.connect() as c:
            digest = hash_password(PASSWORD)
            c.execute('UPDATE dbo.AppUsers SET PasswordHash=?,IsActive=1', digest)
            item = db.one(c, 'SELECT TOP(1) MenuItemId FROM dbo.MenuItems ORDER BY MenuItemId')['MenuItemId']
            c.execute('UPDATE dbo.MenuItems SET Price=100,TaxRate=5,IsAvailable=1 WHERE MenuItemId=?', item)
        yield item
    finally:
        try:
            assert name.startswith('VR_Kappi_Katte_Test_')
            c = db.open_connection(master=True, autocommit=True)
            try:
                c.execute(f"IF DB_ID(N'{name}') IS NOT NULL BEGIN ALTER DATABASE [{name}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE [{name}]; END")
            finally:
                c.close()
        finally:
            if old is None:
                os.environ.pop('VR_DATABASE', None)
            else:
                os.environ['VR_DATABASE'] = old


def client(username):
    c = TestClient(app, headers=HEADERS)
    r = c.post('/api/login', json={'username': username, 'password': PASSWORD})
    assert r.status_code == 200, r.text
    return c


def checked(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def act(c, action, table=1, **extra):
    state = checked(c.get('/api/state'))
    order = next((o for o in state['orders'] if o['table_no'] == table), None)
    return c.post('/api/action', json={'action': action, 'table': table,
        'order_id': order['id'] if order else None, 'revision': order['revision'] if order else None, **extra})


def test_sql_billing_accounts_and_plan(database):
    anon = TestClient(app)
    checked(anon.get('/api/state'), 401)
    checked(anon.post('/api/login', json={'username': 'vr_owner', 'password': PASSWORD}), 403)
    owner, staff, admin = [client(u) for u in ['vr_owner', 'vr_staff', 'vr_admin']]
    assert checked(owner.get('/api/health'))['backend'] == 'SQL Server'
    checked(staff.get('/api/history'), 403)
    checked(staff.get('/api/users'), 403)
    checked(staff.post('/api/subscription', json={'action': 'configure'}), 403)
    checked(owner.post('/api/subscription', json={'action': 'configure'}), 403)
    checked(act(staff, 'add', item=database), 403)  # No plan yet.
    today = date.today()
    checked(admin.post('/api/subscription', json={'action': 'configure', 'starts_on': str(today-timedelta(days=1)),
        'paid_through': str(today+timedelta(days=30)), 'monthly_fee': '999', 'grace_days': 7}))
    initial = checked(staff.get('/api/state'))
    payload = {'action': 'add', 'table': 1, 'order_id': None, 'item': database}
    # Two devices starting the same table produce one order, not duplicate additions.
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: staff.post('/api/action', json=payload), range(2)))
    assert sorted(r.status_code for r in responses) == [200, 409]
    o = checked(staff.get('/api/state'))['orders'][0]
    assert o['total'] == 10500 and o['lines'][0]['qty'] == 1
    checked(staff.post('/api/action', json={'action': 'details', 'table': 1}), 403)
    stale = {'action': 'add', 'table': 1, 'order_id': o['id'], 'revision': o['revision'], 'item': database}
    checked(act(staff, 'add', item=database))
    checked(staff.post('/api/action', json=stale), 409)
    r = checked(act(owner, 'details', discount='10', note='Less spicy'))
    assert r['bill']['subtotal'] == 20000 and r['bill']['tax_total'] == 950 and r['bill']['total'] == 19950
    ticket = checked(act(staff, 'kot'))['ticket']
    assert ticket['lines'][0]['qty'] == 2
    checked(act(staff, 'kot'), 400)
    checked(act(staff, 'qty', line=ticket['lines'][0]['id'], qty=1), 400)
    checked(act(staff, 'add', item=database))
    assert checked(act(staff, 'kot'))['ticket']['lines'][0]['qty'] == 1
    checked(act(staff, 'move', destination=2))
    o = checked(owner.get('/api/state'))['orders'][0]
    payment = {'action': 'pay', 'table': 2, 'order_id': o['id'], 'revision': o['revision'], 'payment': 'UPI', 'request_id': str(uuid4())}
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: staff.post('/api/action', json=payment), range(2)))
    assert [r.status_code for r in responses] == [200, 200], [r.text for r in responses]
    bill = responses[0].json()['bill']
    assert bill['status'] == 'paid' and bill['total'] == 30450 and bill['bill_number']
    assert checked(owner.get('/api/summary'))['total'] == 30450
    assert len(checked(owner.get('/api/history'))) == 1
    with db.connect() as c:
        assert db.one(c, 'SELECT COUNT(*) AS n FROM dbo.Payments')['n'] == 1
        assert db.one(c, 'SELECT COUNT(*) AS n FROM dbo.KitchenTickets')['n'] == 2
    item = next(i for i in checked(owner.get('/api/state'))['menu'] if i['id'] == database)
    edit = {'action': 'menu', 'id': database, 'name': item['name'], 'category': item['category'],
        'unit': 'plate', 'price': '100', 'tax': '5', 'active': True}
    checked(staff.post('/api/action', json=edit), 403)
    checked(owner.post('/api/action', json=edit))
    assert checked(owner.get('/api/history'))[0]['lines'][0]['unit'] == 'portion'
    # Reusing the table doesn't let a stale request change its new guest's order.
    checked(act(staff, 'add', table=2, item=database))
    checked(staff.post('/api/action', json=payment))  # Returns the previous paid bill.
    assert len(checked(staff.get('/api/state'))['orders']) == 1
    checked(act(owner, 'cancel', table=2, reason='Guest cancelled'))
    # Staff passwords are set by owner; the staff role cannot escalate itself.
    checked(owner.post('/api/users', json={'username': 'new_staff', 'name': 'Waiter', 'role': 'STAFF', 'password': PASSWORD, 'active': True}))
    new_staff = client('new_staff')
    checked(owner.post('/api/users', json={'username': 'new_staff', 'name': 'Waiter', 'role': 'OWNER', 'password': PASSWORD, 'active': True}), 403)
    checked(owner.post('/api/users', json={'username': 'new_staff', 'name': 'Waiter', 'role': 'STAFF', 'active': False}))
    checked(new_staff.get('/api/state'), 401)
    # Suspend new sales without blocking historical records or closing existing orders.
    checked(act(staff, 'add', item=database))
    checked(admin.post('/api/subscription', json={'action': 'terms', 'monthly_fee': '999', 'grace_days': 7, 'suspended': True}))
    checked(act(staff, 'add', item=database), 403)
    checked(act(staff, 'qty', line=checked(staff.get('/api/state'))['orders'][0]['lines'][0]['id'], qty=2), 403)
    checked(act(staff, 'pay', payment='Cash', request_id=str(uuid4())))
    assert len(checked(owner.get('/api/history'))) == 3
    renewal = {'action': 'renew', 'amount': '999', 'period_end': str(today+timedelta(days=60)), 'method': 'UPI', 'request_id': str(uuid4()), 'reference': 'test'}
    checked(admin.post('/api/subscription', json=renewal))
    checked(admin.post('/api/subscription', json=renewal))
    plan = checked(admin.get('/api/subscription'))
    assert len(plan['payments']) == 1 and plan['subscription']['Status'] == 'SUSPENDED'
    # Server-side origin check and session revocation.
    checked(owner.post('/api/action', headers={'Origin': 'https://untrusted.example'}, json={'action': 'tables', 'count': 15}), 403)
    checked(staff.post('/api/logout', json={}))
    checked(staff.get('/api/state'), 401)
    # Lockout state is committed even when a login response is rejected.
    bad = TestClient(app, headers=HEADERS)
    for _ in range(5):
        checked(bad.post('/api/login', json={'username': 'vr_staff', 'password': 'incorrect'}), 401)
    checked(bad.post('/api/login', json={'username': 'vr_staff', 'password': PASSWORD}), 401)
    with db.connect() as c:
        c.execute("UPDATE dbo.AppUsers SET LockedUntil=NULL,FailedLoginCount=0 WHERE Username='vr_staff'")
    fresh = client('vr_staff')
    with db.connect() as c:
        c.execute("UPDATE dbo.AppSessions SET ExpiresAt=DATEADD(minute,-1,SYSUTCDATETIME()) WHERE UserId=(SELECT UserId FROM dbo.AppUsers WHERE Username='vr_staff')")
    checked(fresh.get('/api/state'), 401)
