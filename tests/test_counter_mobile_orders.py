from contextlib import contextmanager
from datetime import datetime
import json
from uuid import uuid4
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from kk import customer_orders,customer_auth,service
from kk.api import app
from test_customer_portal import configured


def test_mobile_migration_order_reference_matches_existing_sql_order_key():
    from pathlib import Path
    import re
    root=Path(__file__).resolve().parents[1]/'outputs'/'sql'
    base=(root/'01_Create_VR_Kappi_Katte.sql').read_text(encoding='utf-8-sig')
    migration=(root/'22_Counter_Mobile_Orders.sql').read_text(encoding='utf-8-sig')
    parent=re.search(r'CREATE TABLE dbo\.Orders\s*\(\s*OrderId\s+(\w+)',base,re.I)
    child=re.search(r'OrderId\s+(\w+)\s+NULL REFERENCES dbo\.Orders',migration,re.I)
    assert parent and child and parent[1].lower()==child[1].lower()


def test_counter_ordering_does_not_require_razorpay(configured,monkeypatch):
    monkeypatch.setenv('VR_ONLINE_ORDERING_ENABLED','no')
    monkeypatch.delenv('VR_RAZORPAY_KEY_SECRET',raising=False)
    cfg=customer_auth.config()
    assert cfg['counter_ordering_enabled'] and not cfg['ordering_enabled']


@pytest.mark.parametrize('mode',['DINE_IN','TABLE',None,'walkin'])
def test_only_tableless_service_modes_are_allowed(mode):
    with pytest.raises(ValueError):customer_orders.service_mode(mode)


def test_unlinked_and_unauthenticated_customers_cannot_submit(configured,monkeypatch):
    c=TestClient(app,headers={'X-Kaapi-Customer':'1'})
    assert c.post('/api/customer/order-requests',json={}).status_code==401
    monkeypatch.setattr(customer_auth,'customer_session',lambda token:dict(CustomerId=None))
    assert c.post('/api/customer/order-requests',json={}).status_code==403
    assert c.post('/api/customer-order-requests/'+str(uuid4())+'/review',json={},headers={'X-KK-POS':'1'}).status_code==401


@pytest.mark.parametrize('mode,packing,total',[('WALK_IN',0,2500),('TAKEAWAY',200,2700)])
def test_mobile_request_is_server_priced_unpaid_and_linked(configured,monkeypatch,mode,packing,total):
    writes=[]
    class Connection:
        def execute(self,sql,*args):writes.append((sql,args))
    @contextmanager
    def connection():yield Connection()
    monkeypatch.setattr(customer_orders,'connect',connection)
    monkeypatch.setattr(service,'lock_restaurant',lambda *args:None)
    monkeypatch.setattr(service,'subscription',lambda *args:dict(Status='ACTIVE'))
    monkeypatch.setattr(customer_orders,'one',lambda c,sql,*args:None if 'PayloadHash' in sql else {'n':0})
    monkeypatch.setattr(customer_orders.online_orders,'quote_cart',lambda *args:dict(name='Customer',phone='9876543210',items=[],note='',subtotal=2500,tax=0,packing=200,total=2700))
    customer_orders.submit(dict(RestaurantId=1,CustomerId=42,Phone='9876543210'),dict(request_id=str(uuid4()),service_mode=mode))
    assert len(writes)==1 and 'CustomerOrderRequests' in writes[0][0]
    args=writes[0][1];snap=json.loads(args[-1])
    assert args[2]==42 and snap['packing']==packing and snap['total']==total
    assert not any('Payments' in sql or 'Loyalty' in sql for sql,_ in writes)


def test_review_retry_does_not_create_duplicate_counter_order(monkeypatch):
    monkeypatch.setattr(service,'lock_restaurant',lambda *args:None)
    monkeypatch.setattr(customer_orders,'one',lambda *args:dict(Status='ACCEPTED',OrderId=91))
    monkeypatch.setattr(service,'mutate',lambda *args:pytest.fail('Duplicate order created'))
    assert customer_orders.review(None,{'RestaurantId':1},str(uuid4()),dict(decision='ACCEPTED'))['order_id']==91


def test_stale_review_cannot_approve_a_changed_request(monkeypatch):
    monkeypatch.setattr(service,'lock_restaurant',lambda *args:None)
    monkeypatch.setattr(customer_orders,'one',lambda *args:dict(Status='SUBMITTED',Version=b'new'))
    with pytest.raises(HTTPException) as e:
        customer_orders.review(None,{'RestaurantId':1},str(uuid4()),dict(decision='ACCEPTED',revision='old'))
    assert e.value.status_code==409


def test_changed_menu_requires_a_fresh_customer_request(monkeypatch):
    monkeypatch.setattr(service,'lock_restaurant',lambda *args:None)
    snap=dict(service_mode='WALK_IN',items=[],total=2500)
    def query(c,sql,*args):
        if 'CustomerOrderRequests' in sql:return dict(Status='SUBMITTED',Version=b'v',Snapshot=json.dumps(snap),CustomerId=42)
        return dict(Name='Customer',Phone='9876543210')
    monkeypatch.setattr(customer_orders,'one',query)
    monkeypatch.setattr(customer_orders.online_orders,'quote_cart',lambda *args:dict(items=[],packing=200,subtotal=3000,tax=0,total=3200))
    monkeypatch.setattr(service,'mutate',lambda *args:pytest.fail('Stale price accepted'))
    with pytest.raises(HTTPException) as e:
        customer_orders.review(None,{'RestaurantId':1},str(uuid4()),dict(decision='ACCEPTED',revision=b'v'.hex()))
    assert e.value.status_code==409


def test_rejected_request_does_not_create_order_or_payment(monkeypatch):
    writes=[]
    class C:
        def execute(self,sql,*args):writes.append(sql)
    monkeypatch.setattr(service,'lock_restaurant',lambda *args:None)
    monkeypatch.setattr(service,'audit',lambda *args:None)
    monkeypatch.setattr(customer_orders,'one',lambda *args:dict(Status='SUBMITTED',Version=b'v',RequestId=uuid4()))
    monkeypatch.setattr(service,'mutate',lambda *args:pytest.fail('Rejected order created'))
    result=customer_orders.review(C(),dict(RestaurantId=1,UserId=3),str(uuid4()),dict(decision='REJECTED',revision=b'v'.hex(),reason='Shop closed'))
    assert result['order_id'] is None
    assert len(writes)==1 and 'UPDATE dbo.CustomerOrderRequests' in writes[0]


def test_counter_history_is_scoped_to_linked_customer_and_omits_private_fields(monkeypatch):
    def query(c,sql,*args):
        assert 'o.CustomerId=?' in sql and args==(1,42)
        assert 'NOT EXISTS' in sql
        return [{'OrderId':9}]
    monkeypatch.setattr(customer_orders,'rows',query)
    safe=('id','order_number','bill_number','service_mode','status','created','closed','lines','total','paid','due','loyalty_earned','earned_coupons')
    monkeypatch.setattr(service,'order',lambda *args:{**dict.fromkeys(safe), 'customer_phone':'private','customer_note':'private','revision':'private'})
    assert set(customer_orders.bills(None,dict(RestaurantId=1,CustomerId=42))[0])==set(safe)
