from decimal import Decimal
from datetime import date
import pytest
from fastapi import HTTPException
from kk import loyalty
from test_loyalty import offer_payload


def setup_edit(monkeypatch,used=False):
    writes=[]
    old=dict(id=7,name='Coffee',kind='STAMPS',code=None,target=10,item_ids=[3,4],reward_kind='FREE_ITEM',reward_item_id=3,
        reward_value=Decimal('0'),minimum_spend=Decimal('0'),valid_days=30,revision='rev1',has_activity=used)
    monkeypatch.setattr(loyalty,'offer_list',lambda *args:{'offers':[old]})
    monkeypatch.setattr(loyalty,'one',lambda *args:{'MenuItemId':3})
    monkeypatch.setattr(loyalty,'audit',lambda *args:None)
    class C:
        def execute(self,sql,*args):writes.append((sql,args))
    return C(),writes


def test_unused_offer_target_can_change_from_ten_to_five(monkeypatch):
    c,writes=setup_edit(monkeypatch)
    loyalty.edit_offer(c,{'RestaurantId':1},offer_payload(action='edit',id=7,revision='rev1',target=5))
    assert 'UPDATE dbo.LoyaltyOffers' in writes[0][0] and writes[0][1][3]==5
    assert any('DELETE FROM dbo.LoyaltyOfferItems' in sql for sql,_ in writes)


def test_used_offer_target_cannot_rewrite_customer_rewards(monkeypatch):
    c,writes=setup_edit(monkeypatch,True)
    with pytest.raises(ValueError,match='already has stamps'):
        loyalty.edit_offer(c,{'RestaurantId':1},offer_payload(action='edit',id=7,revision='rev1',target=5))
    assert not writes


def test_used_offer_date_edit_caps_only_unused_coupon_expiry_without_touching_stamps(monkeypatch):
    c,writes=setup_edit(monkeypatch,True)
    loyalty.edit_offer(c,{'RestaurantId':1},offer_payload(action='edit',id=7,revision='rev1',ends_on='2027-12-31'))
    assert len(writes)==2 and writes[0][1][2]==date(2027,12,31)
    assert "Status IN('AVAILABLE','RESERVED')" in writes[1][0]
    assert 'UPDATE dbo.LoyaltyOffers' in writes[0][0]


def test_delete_preserves_customer_history_and_disables_new_earning(monkeypatch):
    c,writes=setup_edit(monkeypatch,True)
    loyalty.edit_offer(c,{'RestaurantId':1},dict(action='delete',id=7,revision='rev1'))
    assert len(writes)==1 and 'IsDeleted=1,IsEnabled=0' in writes[0][0]
    assert 'DELETE FROM' not in writes[0][0]


def test_stale_offer_edit_is_rejected(monkeypatch):
    c,writes=setup_edit(monkeypatch)
    with pytest.raises(HTTPException) as e:
        loyalty.edit_offer(c,{'RestaurantId':1},offer_payload(action='edit',id=7,revision='old'))
    assert e.value.status_code==409 and not writes


@pytest.mark.parametrize('action',['edit','delete'])
def test_staff_cannot_edit_or_delete_offers(action):
    with pytest.raises(HTTPException) as e:
        loyalty.save_offer(None,{'RoleCode':'STAFF'},dict(action=action))
    assert e.value.status_code==403


def test_confirmed_used_terms_create_new_version_without_rewriting_earnings(monkeypatch):
    c,writes=setup_edit(monkeypatch,True)
    created=[]
    monkeypatch.setattr(loyalty,'save_offer',lambda c,user,p:created.append(p) or {'offers':[{'id':7},{'id':8}]})
    result=loyalty.edit_offer(c,{'RestaurantId':1},offer_payload(action='edit',id=7,revision='rev1',target=5,confirm_revision=True))
    assert created[0]['target']==5 and created[0]['action']=='create'
    assert 'id' not in created[0]
    assert result['revision_created']=={'previous_offer_id':7,'new_offer_id':8}
    assert len(writes)==1 and 'SET IsEnabled=0' in writes[0][0]
