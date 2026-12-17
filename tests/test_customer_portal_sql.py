"""Real SQL integration with fake external providers; never sends SMS or charges money."""
import hashlib
import hmac
import json
import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from kk import db, providers, customer_auth
from kk.api import app
from kk.finance import today
from test_finance_sql import finance_database
from test_sql_integration import client, checked

pytestmark=pytest.mark.skipif(os.getenv('VR_RUN_SQL_TESTS')!='1',reason='Requires isolated SQL Server test database')


def test_customer_login_checkout_capture_retry_and_pickup(finance_database,monkeypatch):
    owner,staff,admin=[client(u) for u in ('vr_owner','vr_staff','vr_admin')]
    with db.connect() as c:
        day=today(c)
    checked(admin.post('/api/subscription',json={'action':'configure','starts_on':str(day),
        'paid_through':str(day+timedelta(days=30)),'monthly_fee':'999'}))
    for k,v in dict(VR_CUSTOMER_PORTAL_ENABLED='yes',VR_COOKIE_SECURE='yes',VR_PUBLIC_ORIGIN='https://kaapi.test',
        VR_GOOGLE_CLIENT_ID='123-test.apps.googleusercontent.com',VR_ONLINE_ORDERING_ENABLED='yes',
        VR_RAZORPAY_MODE='test',VR_RAZORPAY_KEY_ID='rzp_test_fake',VR_RAZORPAY_KEY_SECRET='payment-secret',
        VR_RAZORPAY_WEBHOOK_SECRET='webhook-secret',VR_SHOP_ADDRESS='Test pickup counter',VR_SHOP_PHONE='9876543210',
        VR_ONLINE_PACKING_CHARGE='0').items():
        monkeypatch.setenv(k,v)
    monkeypatch.setattr(customer_auth,'verify_google_credential',lambda credential,nonce:dict(sub=credential,email=credential+'@example.test',name='Google customer'))
    gateway={}
    def razorpay(path,method='GET',data=None):
        if path=='orders':
            oid='order_test'+str(len(gateway)+1)
            gateway[oid]=dict(id='pay_test'+str(len(gateway)+1),order_id=oid,amount=data['amount'],currency='INR',
                status='captured',captured=True,amount_refunded=0,method='upi',created_at=int(datetime.now(timezone.utc).timestamp()))
            return {'id':oid,'amount':data['amount'],'currency':'INR'}
        if path.startswith('payments/'):
            return next(p for p in gateway.values() if p['id']==path.split('/')[1])
        if path.endswith('/payments'):
            return {'items':[gateway[path.split('/')[1]]]}
        raise AssertionError(path)
    monkeypatch.setattr(providers,'razorpay',razorpay)
    def login_and_link(subject,phone):
        browser=TestClient(app,base_url='https://kaapi.test',headers={'X-Kaapi-Customer':'1'})
        checked(browser.post('/api/customer/google/start',json={}))
        checked(browser.post('/api/customer/google/login',json={'credential':subject}))
        assert checked(browser.get('/api/customer/me'))['linked'] is False
        code=checked(browser.post('/api/customer/link-code',json={}))['code']
        p=dict(code=code,phone=phone,name='Google customer',confirmed_mobile=True,request_id=str(uuid4()))
        checked(staff.post('/api/customer-links/preview',json=p))
        checked(staff.post('/api/customer-links/link',json=p))
        checked(staff.post('/api/customer-links/link',json=p))
        assert checked(browser.get('/api/customer/me'))['linked'] is True
        return browser
    customer=login_and_link('google-a','9876543210')
    request=dict(name='Pickup customer',items=[{'id':finance_database,'qty':2,'price':1}],total=1,request_id=str(uuid4()))
    quote=checked(customer.post('/api/customer/checkout',json=request))
    assert quote['amount']==21000  # Server price 100 + 5% tax, twice.
    assert checked(customer.post('/api/customer/checkout',json=request))['id']==quote['id']
    pay=gateway[quote['gateway_order_id']]
    signature=hmac.new(b'payment-secret',(pay['order_id']+'|'+pay['id']).encode(),hashlib.sha256).hexdigest()
    payload={'razorpay_order_id':pay['order_id'],'razorpay_payment_id':pay['id'],'razorpay_signature':signature}
    confirmed=checked(customer.post('/api/customer/checkouts/'+quote['id']+'/verify',json=payload))
    assert confirmed['payment_status']=='PAID' and confirmed['order_number']==1
    assert checked(customer.post('/api/customer/checkouts/'+quote['id']+'/verify',json=payload))['order_number']==1
    body=json.dumps({'event':'payment.captured','payload':{'payment':{'entity':pay}}}).encode()
    webhook_sig=hmac.new(b'webhook-secret',body,hashlib.sha256).hexdigest()
    checked(TestClient(app).post('/api/customer/payments/webhook',content=body,headers={'X-Razorpay-Signature':webhook_sig}))
    with db.connect() as c:
        assert db.one(c,'SELECT COUNT(*) AS n FROM dbo.Bills')['n']==1
        assert db.one(c,'SELECT COUNT(*) AS n FROM dbo.Payments')['n']==1
        assert db.one(c,'SELECT Method FROM dbo.Payments')['Method']=='ONLINE'
    queue=checked(staff.get('/api/online-orders'))['orders']
    assert len(queue)==1 and queue[0]['payment_status']=='PAID'
    for status in ('PREPARING','READY','COLLECTED'):
        current=checked(staff.get('/api/online-orders'))['orders'][0]
        checked(staff.post('/api/online-orders/'+quote['id']+'/status',json={'status':status,
            'revision':current['revision'],'request_id':str(uuid4())}))
    assert checked(customer.get('/api/customer/checkouts'))['orders'][0]['pickup_status']=='COLLECTED'
    ticket=checked(staff.post('/api/online-orders/'+quote['id']+'/kitchen',json={}))
    assert ticket['lines'][0]['qty']==2
    checked(staff.post('/api/online-orders/'+quote['id']+'/kitchen',json={}),409)
    other=login_and_link('google-b','9999988888')
    assert not checked(other.get('/api/customer/checkouts'))['orders']
    checked(other.post('/api/customer/checkouts/'+quote['id']+'/refresh',json={}),404)
    # Captured payment survives a stock shortfall and is imported only once after repair.
    checked(owner.post('/api/inventory',json={'action':'item','name':'Portal stock','category':'Ingredients',
        'unit':'pcs','opening':'0','minimum':'0','request_id':str(uuid4())}))
    stock=checked(owner.get('/api/inventory'))['items'][0]['id']
    checked(owner.post('/api/inventory',json={'action':'recipe','menu_id':finance_database,
        'ingredients':[{'stock_id':stock,'quantity':'1','unit':'pcs'}],'request_id':str(uuid4())}))
    request['request_id']=str(uuid4())
    quote2=checked(customer.post('/api/customer/checkout',json=request))
    blocked=checked(customer.post('/api/customer/checkouts/'+quote2['id']+'/refresh',json={}))
    assert blocked['payment_status']=='CAPTURED'
    assert 'Insufficient' in next(o for o in checked(staff.get('/api/online-orders'))['orders'] if o['id']==quote2['id'])['error']
    checked(owner.post('/api/inventory',json={'action':'adjust','stock_id':stock,'quantity':'10','unit':'pcs',
        'reason':'Test stock repair','request_id':str(uuid4())}))
    repaired=checked(staff.post('/api/online-orders/'+quote2['id']+'/refresh',json={}))
    assert next(o for o in repaired['orders'] if o['id']==quote2['id'])['payment_status']=='PAID'
    with db.connect() as c:
        assert db.one(c,'SELECT COUNT(*) AS n FROM dbo.Bills')['n']==2
    db.initialize()  # Repeated migrations retain customer payment/session data.
    assert len(checked(customer.get('/api/customer/checkouts'))['orders'])==2
