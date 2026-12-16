from datetime import date, datetime
from decimal import Decimal

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from kk import loyalty
from kk.api import app


def offer_payload(**changes):
    p = dict(name='Coffee club', kind='STAMPS', starts_on='2026-12-01', ends_on='2027-01-31',
             target=10, item_ids=[3, 4], reward_kind='FREE_ITEM', reward_item_id=3,
             minimum_spend='0', valid_days=30)
    return {**p, **changes}


def test_owner_can_choose_specific_qualifying_and_reward_items():
    v = loyalty.validate_offer(offer_payload(item_ids=[4, 3, 4]))
    assert v['ids'] == [3, 4] and v['target'] == 10 and v['item'] == 3
    assert v['value'] == 0 and v['valid_days'] == 30


@pytest.mark.parametrize('changes', [
    {'item_ids': []}, {'item_ids': '3'}, {'target': '1.5'}, {'target': True},
    {'reward_item_id': None}, {'valid_days': 0}, {'valid_days': 366},
    {'reward_kind': 'PERCENT', 'reward_value': '101'},
    {'reward_kind': 'FIXED', 'reward_value': '-10'},
    {'reward_kind': 'FIXED', 'reward_value': 'NaN'},
    {'ends_on': '2026-11-01'}, {'kind': 'OTHER'},
    {'kind': 'FESTIVAL', 'code': 'bad code'},
])
def test_invalid_offer_terms_are_rejected(changes):
    with pytest.raises((ValueError, TypeError)):
        loyalty.validate_offer(offer_payload(**changes))


def test_festival_dates_code_and_percentage_are_explicit():
    v = loyalty.validate_offer(offer_payload(kind='FESTIVAL', code='diwali10', reward_kind='PERCENT',
                                           reward_value='10', minimum_spend='100', item_ids=[]))
    assert v['code'] == 'DIWALI10' and v['minimum'] == 100 and v['target'] == 1


@pytest.mark.parametrize('raw', ['98765 43210', '+91 98765-43210', '919876543210', '9876543210'])
def test_indian_phone_formats_share_one_loyalty_identity(raw):
    assert loyalty.phone_number(raw) == '9876543210'


@pytest.mark.parametrize('raw', ['abc', '１２３４５６７８９０', '123', '1' * 16])
def test_invalid_mobile_numbers_are_rejected(raw):
    with pytest.raises(ValueError):
        loyalty.phone_number(raw)


def test_discount_rounding_cap_and_free_item_do_not_change_packing():
    assert loyalty.discount_amount('PERCENT', '12.5', '25') == Decimal('3.13')
    assert loyalty.discount_amount('FIXED', '100', '25') == Decimal('25.00')
    assert loyalty.discount_amount('FREE_ITEM', '0', '25') == 0
    with pytest.raises(ValueError):
        loyalty.discount_amount('PERCENT', '101', '25')


def test_only_owners_can_write_offers_and_anonymous_requests_are_denied():
    with pytest.raises(HTTPException) as exc:
        loyalty.save_offer(None, {'RoleCode': 'STAFF'}, {})
    assert exc.value.status_code == 403
    client = TestClient(app)
    for path in ['/api/offers', '/api/loyalty?phone=9876543210']:
        assert client.get(path).status_code == 401
    assert client.post('/api/offers', json={}, headers={'X-KK-POS': '1'}).status_code == 401
    assert client.get('/loyalty.js').status_code == 200


def test_stamps_cross_multiple_targets_once_and_never_earn_on_partial_or_free_bills(monkeypatch):
    state = dict(status='PAID', phone='9876543210', subtotal=Decimal('100'), discount=Decimal('0'), recorded=False)
    issued, audits = [], []
    offer = dict(OfferId=1, Target=10, ValidDays=30)

    class Connection:
        def execute(self, sql, *args):
            if 'INSERT dbo.LoyaltyEarnings' in sql:
                state['recorded'] = True

    def query(c, sql, *args):
        if 'OpenedAt,Status' in sql:
            return dict(Status=state['status'], CustomerId=2, CustomerPhone=state['phone'], OpenedAt=datetime(2026, 12, 16))
        if 'SELECT Subtotal,Discount' in sql:
            return dict(Subtotal=state['subtotal'], Discount=state['discount'])
        if 'SELECT OrderId FROM dbo.LoyaltyEarnings' in sql:
            return {'OrderId': 5} if state['recorded'] else None
        if 'SUM(i.Quantity)' in sql:
            return {'n': 25}
        if 'SUM(Quantity)' in sql:
            return {'n': 7}
        raise AssertionError(sql)

    monkeypatch.setattr(loyalty, 'one', query)
    monkeypatch.setattr(loyalty, 'rows', lambda *args: [offer])
    monkeypatch.setattr(loyalty, 'today', lambda c: date(2026, 12, 16))
    monkeypatch.setattr(loyalty, 'issue_coupon', lambda *args: issued.append(args))
    monkeypatch.setattr(loyalty, 'audit', lambda *args: audits.append(args))
    c, user = Connection(), {'RestaurantId': 1}
    state['status'] = 'PENDING'
    loyalty.earn_paid_order(c, user, 5)
    assert not issued
    state['status'], state['discount'] = 'PAID', Decimal('100')
    loyalty.earn_paid_order(c, user, 5)
    assert not issued
    state['discount'], state['phone'] = Decimal('0'), ''
    loyalty.earn_paid_order(c, user, 5)
    assert not issued
    state['phone'] = '9876543210'
    loyalty.earn_paid_order(c, user, 5)
    assert [args[4] for args in issued] == [1, 2, 3]  # 7 + 25 = 32 paid items.
    assert all(args[-1] == 5 for args in issued)
    loyalty.earn_paid_order(c, user, 5)
    assert len(issued) == 3 and len(audits) == 1


def test_expired_or_under_minimum_reserved_coupon_cannot_finalise(monkeypatch):
    coupon = dict(CustomerId=2, MinimumSpend=Decimal('100'), ExpiresOn=date(2026, 12, 15), RewardKind='FIXED')
    def query(c, sql, *args):
        if 'SELECT * FROM dbo.LoyaltyCoupons' in sql:
            return coupon
        if 'CustomerId,CustomerPhone' in sql:
            return {'CustomerId': 2, 'CustomerPhone': '9876543210'}
        return {'Subtotal': Decimal('50')}
    monkeypatch.setattr(loyalty, 'one', query)
    monkeypatch.setattr(loyalty, 'today', lambda c: date(2026, 12, 16))
    with pytest.raises(ValueError, match='expired or minimum'):
        loyalty.refresh_reserved(None, {'RestaurantId': 1}, 5, finalize=True)


def test_sent_free_item_cannot_be_removed_without_owner_cancellation(monkeypatch):
    monkeypatch.setattr(loyalty, 'one', lambda c, sql, *args: {'CouponId': 1} if 'LoyaltyCoupons' in sql else {'OrderItemId': 2})
    with pytest.raises(ValueError, match='sent to the kitchen'):
        loyalty.release_coupon(None, {'RestaurantId': 1}, 3)
