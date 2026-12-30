from datetime import date
import pytest
from kk import loyalty,receivables


@pytest.mark.parametrize('previous,bought,coupons,remaining',[(0,5,1,0),(2,5,1,2),(3,5,1,3),(0,10,2,0)])
def test_stamp_cycles_count_paid_quantity_and_preserve_extra_items(monkeypatch,previous,bought,coupons,remaining):
    issued=[];writes=[]
    class C:
        def execute(self,*args):writes.append(args)
    monkeypatch.setattr(loyalty,'one',lambda *args:{'n':previous})
    monkeypatch.setattr(loyalty,'issue_coupon',lambda *args:issued.append(args))
    monkeypatch.setattr(loyalty,'audit',lambda *args:None)
    loyalty.credit_stamps(C(),{'RestaurantId':1},dict(OfferId=7,Target=5,ValidDays=10),3,42,bought,date(2026,12,30))
    assert len(issued)==coupons and writes[0][-1]==bought
    assert (previous+bought)%5==remaining


def test_new_coupon_does_not_outlive_offer(monkeypatch):
    seen=[]
    monkeypatch.setattr(loyalty,'one',lambda c,sql,*args:seen.append(args) or {'CouponId':1})
    offer=dict(OfferId=7,Name='Coffee',RewardKind='FREE_ITEM',RewardItemId=3,RewardValue=0,MinimumSpend=0,EndsOn=date(2027,1,9))
    loyalty.issue_coupon(None,{'RestaurantId':1},offer,42,1,date(2027,1,20),3)
    assert seen[0][-2]==date(2027,1,9)


@pytest.mark.parametrize('query,expected',[('Suma','%Suma%'),('+91 99457 51088','%9945751088%'),('9945','%9945%')])
def test_customer_search_accepts_names_partial_mobile_and_formatted_mobile(monkeypatch,query,expected):
    def rows(c,sql,*args):
        assert 'Name LIKE ? OR Phone LIKE ?' in sql
        assert args[0]==1 and args[-1]==expected
        return []
    monkeypatch.setattr(receivables,'rows',rows)
    assert receivables.customers(None,{'RestaurantId':1},query)==[]
