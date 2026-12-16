"""Receivables use isolated SQL databases; never the live restaurant."""
import os
import re
from uuid import uuid4
from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
import pytest
from kk import db, receivables, security, service
from kk.finance import today
from test_finance_sql import finance_database
from test_sql_integration import client, checked, act

pytestmark=pytest.mark.skipif(os.getenv('VR_RUN_SQL_TESTS')!='1',reason='Opt-in SQL tests')


def test_pending_partial_customer_and_table_reuse(finance_database):
    owner,staff,admin=[client(u) for u in ('vr_owner','vr_staff','vr_admin')]
    with db.connect() as c:d=today(c)
    checked(admin.post('/api/subscription',json={'action':'configure','starts_on':str(d-timedelta(days=2)),'paid_through':str(d+timedelta(days=30)),'monthly_fee':'999','grace_days':7}))
    checked(owner.post('/api/inventory',json={'action':'item','name':'Receivable rice','category':'Ingredients','unit':'kg','opening':'5','minimum':'1','request_id':str(uuid4())}))
    stock=checked(owner.get('/api/inventory'))['items'][0]['id']
    checked(owner.post('/api/inventory',json={'action':'recipe','menu_id':finance_database,'ingredients':[{'stock_id':stock,'quantity':'500','unit':'g'}],'request_id':str(uuid4())}))
    o=checked(act(staff,'add',item=finance_database))['bill']
    url=f"/api/receivables/{o['id']}"
    p={'revision':o['revision'],'amount':'40','payment':'CASH','request_id':str(uuid4())}
    checked(staff.post(url,json=p),400)  # Cannot lose track of anonymous credit.
    assert checked(staff.get('/api/state'))['orders'][0]['id']==o['id']
    p.update(customer_name='Test Customer',customer_phone='98765 43210')
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies=list(pool.map(lambda _:staff.post(url,json=p),range(2)))
    assert [r.status_code for r in replies]==[200,200]
    bill=checked(replies[0])['bill']
    assert bill['status']=='pending' and bill['paid']==4000 and bill['due']==6500
    assert float(checked(owner.get('/api/inventory'))['items'][0]['quantity'])==4.5
    assert len(bill['payments'])==1 and not checked(staff.get('/api/state'))['orders']
    assert checked(staff.get('/api/customers'))[0]['phone']=='9876543210'
    next_guest=checked(act(staff,'add',item=finance_database))['bill']
    assert next_guest['id']!=bill['id'] and next_guest['table_no']==bill['table_no']
    checked(staff.post(url,json=p))  # Exact retry after table reuse.
    assert checked(staff.get('/api/state'))['orders'][0]['id']==next_guest['id']
    p2={'revision':bill['revision'],'amount':'10','payment':'UPI','request_id':str(uuid4())}
    bill=checked(staff.post(url,json=p2))['bill']
    assert bill['paid']==5000 and bill['due']==5500 and bill['payment']=='Mixed'
    checked(staff.post(url,json={**p2,'request_id':str(uuid4())}),409)
    checked(staff.post(url,json={**p2,'revision':bill['revision'],'amount':'56','request_id':str(uuid4())}),400)
    pending=checked(staff.get('/api/receivables'))
    assert pending['total_due']==5500 and pending['bills'][0]['customer_name']=='Test Customer'
    report=checked(owner.get('/api/finance'))
    assert report['collected']=={'CASH':4000,'UPI':1000} and report['pending_total']==16000
    assert checked(owner.get('/api/summary'))['total']==5000
    assert checked(owner.get('/api/summary'))['bills']==1
    bill=checked(staff.post(url,json={'revision':bill['revision'],'amount':'55','payment':'UPI','request_id':str(uuid4())}))['bill']
    assert bill['status']=='paid' and bill['due']==0 and len(bill['payments'])==3
    assert checked(staff.get('/api/receivables'))['bills']==[]
    assert checked(staff.get('/api/state'))['orders'][0]['id']==next_guest['id']
    assert checked(owner.get('/api/summary'))['total']==10500
    assert float(checked(owner.get('/api/inventory'))['items'][0]['quantity'])==4.5  # Collections never consume stock twice.
    db.initialize()  # Upgrade remains repeatable after multiple receipts.
    assert checked(owner.get('/api/history'))[0]['paid']==10500


def test_zero_release_dates_permissions_and_stock(finance_database):
    owner,staff=client('vr_owner'),client('vr_staff')
    # Existing order belongs to the next guest. Make it an older order for date testing.
    o=checked(staff.get('/api/state'))['orders'][0]
    with db.connect() as c:
        d=today(c)
        c.execute('UPDATE dbo.Orders SET OpenedAt=DATEADD(day,-2,OpenedAt) WHERE OrderId=?',o['id'])
    o=checked(staff.get('/api/state'))['orders'][0]
    p={'revision':o['revision'],'amount':'0','customer_name':'Walk-out / unknown','payment':'CASH','request_id':str(uuid4())}
    url=f"/api/receivables/{o['id']}"
    bill=checked(staff.post(url,json=p))['bill']
    assert bill['due']==10500 and bill['paid']==0 and bill['payments']==[]
    receipt={'revision':bill['revision'],'amount':'20','payment':'CASH','received_on':str(d-timedelta(days=1)),'request_id':str(uuid4())}
    checked(staff.post(url,json=receipt),403)
    bill=checked(owner.post(url,json=receipt))['bill']
    assert bill['paid']==2000
    assert checked(owner.get('/api/finance?day='+str(d-timedelta(days=1))))['collected']['CASH']==2000
    assert checked(owner.get('/api/finance'))['collected']['CASH']==4000
    assert checked(owner.get('/api/summary'))['total']==10500
    checked(owner.post(url,json={**receipt,'revision':bill['revision'],'received_on':str(d+timedelta(days=1)),'request_id':str(uuid4())}),400)
    checked(owner.post(url,json={**receipt,'revision':bill['revision'],'received_on':str(d-timedelta(days=3)),'request_id':str(uuid4())}),400)
    # Shipped runtime permissions allow customer edits and receipt writes.
    with db.connect() as c:
        c.execute('CREATE USER [VR_Receivable_Runtime] WITHOUT LOGIN')
        for script in ('07_Grant_Dell_App_Access.sql','09_Grant_Dell_Finance_Access.sql','11_Grant_Dell_Purchase_Access.sql','13_Grant_Dell_Receivables_Access.sql'):
            source=(db.ROOT/'outputs/sql'/script).read_text(encoding='utf-8-sig')
            for grant in re.findall(r'GRANT\s+[\s\S]*?;',source):c.execute(grant.replace('[VR-AUTOMOBILE-S\\VRServerAdmin]','[VR_Receivable_Runtime]'))
    user=security.get_user(owner.cookies.get('kk_session'))
    with db.connect() as c:
        c.execute("EXECUTE AS USER=N'VR_Receivable_Runtime'")
        db.check_schema(c)
        updated=receivables.update_customer(c,user,bill['id'],{'revision':bill['revision'],'customer_name':'Recovered contact','customer_phone':'9999999999','request_id':str(uuid4())})
        paid=receivables.finalize_or_pay(c,user,bill['id'],{'revision':updated['revision'],'amount':'85','payment':'UPI','request_id':str(uuid4())})
        assert paid['due']==0
        c.execute('REVERT')
