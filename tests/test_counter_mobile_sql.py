"""Opt-in SQL regression: mobile approvals and counter sales share history and loyalty."""
import os
from datetime import timedelta
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from kk import db,customer_auth
from kk.api import app
from kk.finance import today
from test_finance_sql import finance_database
from test_sql_integration import client,checked
from test_loyalty_sql import parcel,change,payment

pytestmark=pytest.mark.skipif(os.getenv('VR_RUN_SQL_TESTS')!='1',reason='Requires isolated SQL Server test database')


def test_mobile_and_counter_orders_share_history_and_loyalty(finance_database,monkeypatch):
    owner,staff,admin=[client(u) for u in ('vr_owner','vr_staff','vr_admin')]
    with db.connect() as c:day=today(c)
    checked(admin.post('/api/subscription',json=dict(action='configure',starts_on=str(day),paid_through=str(day+timedelta(days=30)),monthly_fee='999')))
    checked(owner.post('/api/offers',json=dict(name='Two paid coffees',kind='STAMPS',starts_on=str(day),ends_on=str(day+timedelta(days=30)),target=2,item_ids=[finance_database],reward_kind='FREE_ITEM',reward_item_id=finance_database,minimum_spend='0',valid_days=30,request_id=str(uuid4()))))
    # Ordinary counter order saved against the customer's mobile.
    counter=parcel(staff,finance_database,phone='9876500123')
    checked(payment(staff,counter))
    with db.connect() as c:
        cid=db.one(c,'SELECT CustomerId FROM dbo.Orders WHERE OrderId=?',counter['id'])['CustomerId']
    for k,v in dict(VR_CUSTOMER_PORTAL_ENABLED='yes',VR_COOKIE_SECURE='yes',VR_PUBLIC_ORIGIN='https://kaapi.test',VR_GOOGLE_CLIENT_ID='123-test.apps.googleusercontent.com',VR_ONLINE_ORDERING_ENABLED='no').items():monkeypatch.setenv(k,v)
    monkeypatch.setattr(customer_auth,'linked_customer',lambda token:dict(RestaurantId=1,CustomerId=cid,Phone='9876500123',Name='Customer'))
    browser=TestClient(app,base_url='https://kaapi.test',headers={'X-Kaapi-Customer':'1'})
    history=checked(browser.get('/api/customer/checkouts'))
    assert counter['id'] in [o['id'] for o in history['bills']]
    assert checked(browser.get('/api/customer/rewards'))['progress'][0]['total']==1
    p=dict(service_mode='WALK_IN',name='Customer',items=[dict(id=finance_database,qty=1)],request_id=str(uuid4()))
    result=checked(browser.post('/api/customer/order-requests',json=p))
    assert checked(browser.post('/api/customer/order-requests',json=p))==result
    request=next(r for r in checked(staff.get('/api/online-orders'))['requests'] if r['id']==result['id'])
    review=dict(decision='ACCEPTED',revision=request['revision'])
    accepted=checked(staff.post('/api/customer-order-requests/'+request['id']+'/review',json=review))
    assert checked(staff.post('/api/customer-order-requests/'+request['id']+'/review',json=review))==accepted
    o=next(o for o in checked(staff.get('/api/state'))['parcels'] if o['id']==accepted['order_id'])
    assert o['status']=='open' and o['service_mode']=='WALK_IN' and o['packing_charge']==0 and o['paid']==0
    assert checked(browser.get('/api/customer/rewards'))['progress'][0]['total']==1
    paid=checked(payment(staff,o))['bill']
    assert paid['status']=='paid' and len(paid['earned_coupons'])==1
    rewards=checked(browser.get('/api/customer/rewards'))
    assert rewards['progress'][0]['total']==2 and len(rewards['coupons'])==1
    bills=checked(browser.get('/api/customer/checkouts'))['bills']
    assert {counter['id'],paid['id']}<=set(o['id'] for o in bills)
    assert next(o for o in bills if o['id']==paid['id'])['status']=='paid'


def test_selected_offer_earns_for_counter_and_mobile_and_mobile_coupon_applies(finance_database,monkeypatch):
    owner,staff,admin=[client(u) for u in ('vr_owner','vr_staff','vr_admin')]
    with db.connect() as c:day=today(c)
    checked(admin.post('/api/subscription',json=dict(action='configure',starts_on=str(day),paid_through=str(day+timedelta(days=30)),monthly_fee='999')))
    draft=parcel(staff,finance_database,phone='9876500991')
    offers=checked(owner.post('/api/offers',json=dict(name='Selected coffee two',kind='STAMPS',starts_on=str(day),ends_on=str(day+timedelta(days=30)),target=2,item_ids=[finance_database],reward_kind='FREE_ITEM',reward_item_id=finance_database,minimum_spend='0',valid_days=30,request_id=str(uuid4()))))
    selected=next(o for o in offers['offers'] if o['name']=='Selected coffee two')
    draft=checked(staff.post('/api/orders/'+str(draft['id'])+'/stamp-offer',json=dict(offer_id=selected['id'],revision=draft['revision'],request_id=str(uuid4()))))['bill']
    paid=checked(payment(staff,draft))['bill']
    assert len(paid['loyalty_earned'])==1 and paid['loyalty_earned'][0]['stamps']==1
    with db.connect() as c:cid=db.one(c,'SELECT CustomerId FROM dbo.Orders WHERE OrderId=?',paid['id'])['CustomerId']
    for k,v in dict(VR_CUSTOMER_PORTAL_ENABLED='yes',VR_COOKIE_SECURE='yes',VR_PUBLIC_ORIGIN='https://kaapi.test',VR_GOOGLE_CLIENT_ID='123-test.apps.googleusercontent.com',VR_ONLINE_ORDERING_ENABLED='no').items():monkeypatch.setenv(k,v)
    monkeypatch.setattr(customer_auth,'linked_customer',lambda token:dict(RestaurantId=1,CustomerId=cid,Phone='9876500991',Name='Customer'))
    browser=TestClient(app,base_url='https://kaapi.test',headers={'X-Kaapi-Customer':'1'})
    def mobile(coupon=''):
        request=checked(browser.post('/api/customer/order-requests',json=dict(service_mode='WALK_IN',name='Customer',items=[dict(id=finance_database,qty=1)],stamp_offer_id=selected['id'],coupon_code=coupon,request_id=str(uuid4()))))
        r=next(r for r in checked(staff.get('/api/online-orders'))['requests'] if r['id']==request['id'])
        accepted=checked(staff.post('/api/customer-order-requests/'+r['id']+'/review',json=dict(decision='ACCEPTED',revision=r['revision'])))
        return next(o for o in checked(staff.get('/api/state'))['parcels'] if o['id']==accepted['order_id'])
    mobile_bill=mobile()
    paid=checked(payment(staff,mobile_bill))['bill']
    assert len(paid['earned_coupons'])==1
    reward_code=paid['earned_coupons'][0]['code']
    redemption=mobile(reward_code)
    assert redemption['coupon']['code']==reward_code
    assert sum(l['qty'] for l in redemption['lines'] if l['reward_coupon_id'])==1
    assert redemption['loyalty_offer_id']==selected['id']
