"""Opt-in tests against a unique, disposable cafe SQL database only."""
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import pytest
from kk import db
from kk.finance import today
from test_finance_sql import finance_database
from test_sql_integration import client, checked

pytestmark = pytest.mark.skipif(os.getenv('VR_RUN_SQL_TESTS') != '1', reason='Requires isolated SQL Server test database')


def parcel(c, item=None, qty=1, phone='9876543210'):
    o = checked(c.post('/api/action', json={'action': 'new_parcel', 'request_id': str(uuid4())}))['bill']
    if item:
        o = change(c, o, 'add', item=item)
        if qty != 1:
            o = change(c, o, 'qty', line=o['lines'][0]['id'], qty=qty)
    return checked(c.post(f"/api/receivables/{o['id']}/customer", json={
        'revision': o['revision'], 'customer_name': 'Coffee customer', 'customer_phone': phone,
        'request_id': str(uuid4())}))['bill']


def change(c, o, action, **p):
    return checked(c.post('/api/action', json={'action': action, 'order_type': 'PARCEL',
        'order_id': o['id'], 'revision': o['revision'], **p}))['bill']


def payment(c, o, **p):
    return c.post(f"/api/receivables/{o['id']}", json={'revision': o['revision'],
        'amount': str(o['due'] / 100), 'payment': 'CASH', 'request_id': str(uuid4()), **p})


def test_earning_partial_payment_retry_reservation_race_and_free_bill(finance_database):
    owner, staff, admin = [client(u) for u in ('vr_owner', 'vr_staff', 'vr_admin')]
    with db.connect() as c:
        day = today(c)
    checked(admin.post('/api/subscription', json={'action': 'configure', 'starts_on': str(day),
        'paid_through': str(day + timedelta(days=30)), 'monthly_fee': '999'}))
    rules = dict(name='Coffee ten', kind='STAMPS', starts_on=str(day), ends_on=str(day + timedelta(days=30)),
        target=10, item_ids=[finance_database], reward_kind='FREE_ITEM', reward_item_id=finance_database,
        minimum_spend='0', valid_days=30, request_id=str(uuid4()))
    checked(staff.post('/api/offers', json=rules), 403)
    checked(owner.post('/api/offers', json=rules))
    checked(owner.post('/api/offers', json=rules))  # Create retry does not duplicate the offer.
    assert len(checked(owner.get('/api/offers'))['offers']) == 1
    o = parcel(staff, finance_database, 10, '+91 98765 43210')
    o = checked(payment(staff, o, amount='10'))['bill']
    assert o['status'] == 'pending'
    book = checked(staff.get('/api/loyalty?phone=9876543210'))
    assert not book['coupons'] and book['progress'][0]['count'] == 0
    request_id = str(uuid4())
    payload = dict(revision=o['revision'], amount=str(o['due'] / 100), payment='CASH', request_id=request_id)
    paid = checked(staff.post(f"/api/receivables/{o['id']}", json=payload))['bill']
    checked(staff.post(f"/api/receivables/{o['id']}", json=payload))
    assert paid['status'] == 'paid' and len(paid['earned_coupons']) == 1
    book = checked(staff.get('/api/loyalty?phone=%2B919876543210'))
    assert book['progress'][0]['total'] == 10 and len(book['coupons']) == 1
    coupon = book['coupons'][0]
    a, b = parcel(staff), parcel(staff)
    def apply(o):
        return staff.post(f"/api/orders/{o['id']}/coupon", json={'revision': o['revision'],
            'code': coupon['code'], 'request_id': str(uuid4())})
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(apply, [a, b]))
    assert sorted(r.status_code for r in results) == [200, 400]
    winner = next(r.json()['bill'] for r in results if r.status_code == 200)
    assert winner['total'] == 0 and winner['lines'][0]['reward_coupon_id'] == coupon['id']
    rejected = staff.post('/api/action', json={'action': 'qty', 'order_type': 'PARCEL',
        'order_id': winner['id'], 'revision': winner['revision'], 'line': winner['lines'][0]['id'], 'qty': 2})
    checked(rejected, 400)
    # Free-only receipt is finalised through Settle bill, including its zero payment.
    reward_bill = checked(staff.post('/api/action', json={'action': 'pay', 'order_id': winner['id'],
        'revision': winner['revision'], 'payment': 'CASH', 'request_id': str(uuid4())}))['bill']
    assert reward_bill['status'] == 'paid' and not reward_bill['loyalty_earned']
    book = checked(staff.get('/api/loyalty?phone=9876543210'))
    assert book['progress'][0]['total'] == 10 and book['coupons'][0]['status'] == 'REDEEMED'
    db.initialize()  # Migration is repeatable and retains loyalty balances.
    assert len(checked(staff.get('/api/loyalty?phone=9876543210'))['coupons']) == 1


def test_festival_discount_recalculates_once_per_customer_and_cancellation_releases(finance_database):
    owner, staff, admin = client('vr_owner'), client('vr_staff'), client('vr_admin')
    with db.connect() as c:
        day = today(c)
    if checked(admin.get('/api/state'))['subscription']['Status'] == 'NOT_CONFIGURED':
        checked(admin.post('/api/subscription', json={'action': 'configure', 'starts_on': str(day),
            'paid_through': str(day + timedelta(days=30)), 'monthly_fee': '999'}))
    checked(owner.post('/api/offers', json=dict(name='Festival ten percent', kind='FESTIVAL', code='FESTIVAL10',
        starts_on=str(day), ends_on=str(day + timedelta(days=3)), item_ids=[], reward_kind='PERCENT',
        reward_value='10', minimum_spend='50', valid_days=30, request_id=str(uuid4()))))
    o = parcel(staff, finance_database, 1, '9999988888')
    apply_payload = dict(revision=o['revision'], code='FESTIVAL10', request_id=str(uuid4()))
    o = checked(staff.post(f"/api/orders/{o['id']}/coupon", json=apply_payload))['bill']
    assert o['discount'] == 1000
    checked(staff.post(f"/api/orders/{o['id']}/coupon", json=apply_payload))  # Retry is stable.
    o = change(staff, o, 'qty', line=o['lines'][0]['id'], qty=2)
    assert o['discount'] == 2000
    cancelled = change(owner, o, 'cancel', reason='Test cancellation')
    assert cancelled['status'] == 'cancelled'
    o = parcel(staff, finance_database, 1, '9999988888')
    o = checked(staff.post(f"/api/orders/{o['id']}/coupon", json={'revision': o['revision'],
        'code': 'FESTIVAL10', 'request_id': str(uuid4())}))['bill']
    o = checked(payment(staff, o))['bill']
    assert o['status'] == 'paid' and o['discount'] == 1000
    another = parcel(staff, finance_database, 1, '9999988888')
    checked(staff.post(f"/api/orders/{another['id']}/coupon", json={'revision': another['revision'],
        'code': 'FESTIVAL10', 'request_id': str(uuid4())}), 400)


def test_earned_terms_survive_pause_and_expiry_blocks_redemption(finance_database):
    owner, staff, admin = client('vr_owner'), client('vr_staff'), client('vr_admin')
    with db.connect() as c:
        day = today(c)
    if checked(admin.get('/api/state'))['subscription']['Status'] == 'NOT_CONFIGURED':
        checked(admin.post('/api/subscription', json={'action': 'configure', 'starts_on': str(day),
            'paid_through': str(day + timedelta(days=30)), 'monthly_fee': '999'}))
    offers = checked(owner.post('/api/offers', json=dict(name='One paid item test', kind='STAMPS',
        starts_on=str(day), ends_on=str(day + timedelta(days=1)), target=1, item_ids=[finance_database],
        reward_kind='FIXED', reward_value='20', minimum_spend='50', valid_days=3, request_id=str(uuid4()))))
    offer = next(o for o in offers['offers'] if o['name'] == 'One paid item test')
    o = parcel(staff, finance_database, 1, '8888877777')
    checked(payment(staff, o))
    book = checked(staff.get('/api/loyalty?phone=8888877777'))
    coupon = next(c for c in book['coupons'] if c['name'] == offer['name'])
    checked(owner.post('/api/offers', json={'action': 'toggle', 'id': offer['id'], 'enabled': False,
        'revision': offer['revision'], 'request_id': str(uuid4())}))
    o = parcel(staff, finance_database, 1, '8888877777')
    o = checked(staff.post(f"/api/orders/{o['id']}/coupon", json={'revision': o['revision'],
        'code': coupon['code'], 'request_id': str(uuid4())}))['bill']
    assert o['discount'] == 2000  # Pausing the programme does not revoke its earned coupon.
    o = checked(staff.post(f"/api/orders/{o['id']}/coupon", json={'action': 'remove', 'revision': o['revision'],
        'request_id': str(uuid4())}))['bill']
    with db.connect() as c:
        assert db.database_name().startswith('VR_Kappi_Katte_Test_')
        c.execute('UPDATE dbo.LoyaltyCoupons SET ExpiresOn=? WHERE CouponId=?', day - timedelta(days=1), coupon['id'])
    checked(staff.post(f"/api/orders/{o['id']}/coupon", json={'revision': o['revision'],
        'code': coupon['code'], 'request_id': str(uuid4())}), 400)
