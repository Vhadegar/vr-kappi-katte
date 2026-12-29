from datetime import date,datetime
from decimal import Decimal
import pytest
from fastapi import HTTPException
from kk import order_offers as offers,loyalty


def test_automatic_selection_does_not_need_an_offer_lookup(monkeypatch):
    monkeypatch.setattr(offers,'one',lambda *args:pytest.fail('Unnecessary lookup'))
    assert offers.validate_selection(None,{},None) is None


def test_selected_programme_must_be_active_and_match_cart(monkeypatch):
    monkeypatch.setattr(offers,'today',lambda c:date(2026,12,29))
    monkeypatch.setattr(offers,'one',lambda *args:dict(OfferId=7,Name='Coffee five',Target=5))
    monkeypatch.setattr(offers,'rows',lambda *args:[{'MenuItemId':3}])
    assert offers.validate_selection(None,{'RestaurantId':1},7,{3})['target']==5
    with pytest.raises(ValueError,match='qualifying item'):offers.validate_selection(None,{'RestaurantId':1},7,{4})
    monkeypatch.setattr(offers,'one',lambda *args:None)
    with pytest.raises(ValueError,match='inactive'):offers.validate_selection(None,{'RestaurantId':1},7,{3})


def test_customer_cannot_request_someone_elses_coupon(monkeypatch):
    monkeypatch.setattr(offers,'today',lambda c:date(2026,12,29))
    def query(c,sql,*args):
        if 'CustomerId=?' in sql:assert args[1]==42
        return None
    monkeypatch.setattr(offers,'one',query)
    with pytest.raises(ValueError,match='unavailable'):
        offers.validate_coupon_request(None,dict(RestaurantId=1,CustomerId=42),'OTHER-CUSTOMER-COUPON')


def test_selected_programme_is_explicit_even_if_created_after_draft(monkeypatch):
    selection=7;credits=[]
    def one(c,sql,*args):
        if 'OpenedAt,Status' in sql:return dict(Status='PAID',CustomerId=42,CustomerPhone='9876543210',OpenedAt=datetime(2026,12,1),LoyaltyOfferId=selection)
        if 'SELECT Subtotal,Discount' in sql:return dict(Subtotal=Decimal('25'),Discount=Decimal('0'))
        if 'SELECT OrderId FROM' in sql:return None
        if 'SUM(i.Quantity)' in sql:return {'n':1}
        raise AssertionError(sql)
    def rows(c,sql,*args):
        assert '(CreatedAt<=? OR OfferId=?)' in sql
        assert args[-3:]==(7,7,7)
        return [dict(OfferId=7,Target=5,ValidDays=30)]
    monkeypatch.setattr(loyalty,'one',one);monkeypatch.setattr(loyalty,'rows',rows)
    monkeypatch.setattr(loyalty,'today',lambda c:date(2026,12,29))
    monkeypatch.setattr(loyalty,'credit_stamps',lambda *args:credits.append(args))
    loyalty.earn_paid_order(None,{'RestaurantId':1},3)
    assert len(credits)==1 and credits[0][3:6]==(3,42,1)


def test_stamp_diagnostic_checks_only_the_staff_restaurant(monkeypatch):
    def query(c,sql,*args):
        assert 'o.RestaurantId=?' in sql and args==(1,3)
        return None
    monkeypatch.setattr(offers,'one',query)
    with pytest.raises(HTTPException) as e:offers.diagnose(None,{'RestaurantId':1},3)
    assert e.value.status_code==404


def test_diagnostic_explains_offer_created_after_old_automatic_order(monkeypatch):
    order=dict(OrderId=3,SuccessfulNumber=3,Status='PAID',CustomerId=42,CustomerPhone='9876543210',CustomerName='Customer',Subtotal=Decimal('25'),Discount=0,LoyaltyOfferId=None,OpenedAt=datetime(2026,12,1),BillNumber='KK3')
    f=dict(OfferId=7,Name='Coffee',Target=5,IsEnabled=True,StartsOn=date(2026,12,1),EndsOn=date(2027,1,31),CreatedAt=datetime(2026,12,2))
    def query(c,sql,*args):
        if 'FROM dbo.Orders o LEFT JOIN' in sql:return order
        if 'SELECT Quantity FROM' in sql:return None
        if 'SUM(i.Quantity)' in sql:return {'n':1}
        if 'MAX(p.ReceivedOn)' in sql:return {'d':date(2026,12,3)}
        raise AssertionError(sql)
    monkeypatch.setattr(offers,'one',query);monkeypatch.setattr(offers,'rows',lambda *args:[f])
    monkeypatch.setattr(offers,'today',lambda c:date(2026,12,29))
    result=offers.diagnose(None,{'RestaurantId':1},3)
    assert 'created after this order opened' in result['offers'][0]['reason']
    assert result['offers'][0]['qualifying_quantity']==1
