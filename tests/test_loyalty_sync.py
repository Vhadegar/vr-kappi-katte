from datetime import date
from decimal import Decimal
import pytest
from fastapi import HTTPException
from kk import loyalty_sync as sync


def setup_preview(monkeypatch):
    day=date(2026,12,29)
    offer=dict(OfferId=8,Name='Coffee five',Target=5,revision='v1',IsEnabled=True,StartsOn=date(2026,12,1),EndsOn=date(2027,1,31))
    def one(c,sql,*args):return offer if 'LoyaltyOffers' in sql else {'n':0}
    def rows(c,sql,*args):
        if 'dbo.Customers' in sql:return [dict(CustomerId=42,Name='Customer')]
        assert "o.Status='PAID'" in sql and 'p.Received>=b.GrandTotal' in sql
        assert 'i.RewardCouponId IS NULL' in sql and 'NOT EXISTS' in sql
        assert args[1:3]==(1,42)
        return [dict(order_id=9,order_number=3,bill_number='KK3',paid_on=day,quantity=1)]
    monkeypatch.setattr(sync,'one',one);monkeypatch.setattr(sync,'rows',rows)
    monkeypatch.setattr(sync,'today',lambda c:day)
    monkeypatch.setattr(sync.service,'lock_restaurant',lambda *args:None)
    payload=dict(offer_id=8,phone='9876543210',starts_on='2026-12-01',ends_on='2026-12-29')
    return payload,offer


def test_preview_is_customer_scoped_and_only_counts_unstamped_paid_items(monkeypatch):
    p,_=setup_preview(monkeypatch)
    r,_=sync.preview(None,dict(RoleCode='OWNER',RestaurantId=1),p)
    assert r['stamps']==1 and r['coupons']==0 and r['target']==5 and r['customer_id']==42
    assert len(r['preview_hash'])==64


def test_inactive_offer_needs_explicit_date_fix_before_sync(monkeypatch):
    p,offer=setup_preview(monkeypatch);offer['EndsOn']=date(2026,12,17)
    with pytest.raises(ValueError,match='Edit its dates'):
        sync.preview(None,dict(RoleCode='OWNER',RestaurantId=1),p)


@pytest.mark.parametrize('method',[sync.preview,sync.apply])
def test_only_owner_admin_can_sync(method):
    with pytest.raises(HTTPException) as e:method(None,{'RoleCode':'STAFF'},{})
    assert e.value.status_code==403


def test_apply_requires_preview_confirmation(monkeypatch):
    monkeypatch.setattr(sync.service,'lock_restaurant',lambda *args:None)
    with pytest.raises(ValueError,match='confirm'):
        sync.apply(None,{'RoleCode':'OWNER'},dict(confirmed=False))


def test_apply_rechecks_preview_and_rejects_changed_records(monkeypatch):
    monkeypatch.setattr(sync.service,'lock_restaurant',lambda *args:None)
    monkeypatch.setattr(sync,'begin_request',lambda *args:True)
    monkeypatch.setattr(sync,'preview',lambda *args:({'preview_hash':'new'},{}))
    monkeypatch.setattr(sync.loyalty,'credit_stamps',lambda *args:pytest.fail('Stale preview credited'))
    with pytest.raises(HTTPException) as e:sync.apply(None,{'RoleCode':'OWNER'},dict(confirmed=True,preview_hash='old'))
    assert e.value.status_code==409


def test_request_retry_does_not_duplicate_stamps(monkeypatch):
    monkeypatch.setattr(sync.service,'lock_restaurant',lambda *args:None)
    monkeypatch.setattr(sync,'begin_request',lambda *args:False)
    monkeypatch.setattr(sync,'preview',lambda *args:pytest.fail('Retry reapplied'))
    assert sync.apply(None,{'RoleCode':'OWNER'},dict(confirmed=True))['replayed']


def test_confirmed_preview_credits_only_listed_orders(monkeypatch):
    p,_=setup_preview(monkeypatch);user=dict(RoleCode='OWNER',RestaurantId=1)
    result,_=sync.preview(None,user,p)
    monkeypatch.setattr(sync,'begin_request',lambda *args:True)
    monkeypatch.setattr(sync.service,'audit',lambda *args:None)
    credits=[];monkeypatch.setattr(sync.loyalty,'credit_stamps',lambda *args:credits.append(args))
    answer=sync.apply(None,user,{**p,'confirmed':True,'preview_hash':result['preview_hash']})
    assert answer['stamps']==1 and len(credits)==1 and credits[0][3:6]==(9,42,1)
