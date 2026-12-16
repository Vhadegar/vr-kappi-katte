"""Parcel orders share payments and stock, never table occupancy."""
import os
from uuid import uuid4
from datetime import timedelta
import pytest
from kk import db
from kk.finance import today
from test_finance_sql import finance_database
from test_sql_integration import client,checked,act
pytestmark=pytest.mark.skipif(os.getenv('VR_RUN_SQL_TESTS')!='1',reason='Opt-in SQL tests')


def test_parcel_billing(finance_database):
    owner,staff,admin=[client(u) for u in ('vr_owner','vr_staff','vr_admin')]
    with db.connect() as c:d=today(c)
    create={'action':'new_parcel','request_id':str(uuid4())}
    checked(staff.post('/api/action',json=create),403)
    checked(admin.post('/api/subscription',json={'action':'configure','starts_on':str(d),'paid_through':str(d+timedelta(days=30)),'monthly_fee':'999','grace_days':7}))
    first=checked(staff.post('/api/action',json=create))['bill']
    assert checked(staff.post('/api/action',json=create))['bill']['id']==first['id']
    second=checked(staff.post('/api/action',json={'action':'new_parcel','request_id':str(uuid4())}))['bill']
    assert first['id']!=second['id'] and first['table_no'] is None
    assert first['order_type']=='PARCEL'
    def parcel(action,o,**kw):
        return staff.post('/api/action',json={'action':action,'order_type':'PARCEL','order_id':o['id'],'revision':o['revision'],**kw})
    checked(parcel('pay',first,payment='CASH',request_id=str(uuid4())),400)
    first=checked(parcel('add',first,item=finance_database))['bill']
    checked(parcel('packing',first,packing_charge='-1'),400)
    first=checked(parcel('packing',first,packing_charge='15.50'))['bill']
    assert first['total']==12050 and first['packing_charge']==1550 and first['tax_total']==500
    checked(parcel('move',first,destination=1),400)
    checked(parcel('add',second,item=finance_database))
    dining=checked(act(staff,'add',table=1,item=finance_database))['bill']
    state=checked(staff.get('/api/state'))
    assert len(state['orders'])==1 and len(state['parcels'])==2 and state['tables']==12
    assert checked(owner.get('/api/finance'))['pending_total']==33050
    pending=checked(staff.post('/api/receivables/'+str(first['id']),json={'revision':first['revision'],'amount':'20','payment':'CASH','customer_name':'Parcel Guest','request_id':str(uuid4())}))['bill']
    assert pending['due']==10050 and pending['packing_charge']==1550 and pending['table_no'] is None
    checked(parcel('packing',pending,packing_charge='0'),409)
    assert checked(staff.get('/api/receivables'))['bills'][0]['order_type']=='PARCEL'
    paid=checked(staff.post('/api/receivables/'+str(first['id']),json={'revision':pending['revision'],'amount':'100.50','payment':'UPI','request_id':str(uuid4())}))['bill']
    assert paid['paid']==12050 and paid['due']==0 and paid['status']=='paid'
    state=checked(staff.get('/api/state'))
    assert len(state['parcels'])==1 and state['orders'][0]['id']==dining['id']
    assert checked(owner.get('/api/summary'))['total']==12050
    db.initialize()
    bill=checked(owner.get('/api/history'))[0]
    assert bill['total']==12050 and bill['packing_charge']==1550
    # A parcel cannot accidentally be addressed as a table order.
    checked(staff.post('/api/action',json={'action':'add','table':1,'order_id':second['id'],'revision':second['revision'],'item':finance_database}),409)
