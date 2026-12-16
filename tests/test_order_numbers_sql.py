import os
from datetime import timedelta
from uuid import uuid4
import pytest
from kk import db
from kk.finance import today
from test_finance_sql import finance_database
from test_sql_integration import client, checked
from test_loyalty_sql import parcel, change, payment

pytestmark=pytest.mark.skipif(os.getenv('VR_RUN_SQL_TESTS')!='1',reason='Requires isolated SQL Server')


def test_cancel_reuses_draft_number_and_only_successful_bills_advance(finance_database):
    owner,staff,admin=[client(u) for u in ('vr_owner','vr_staff','vr_admin')]
    with db.connect() as c:
        day=today(c)
    checked(admin.post('/api/subscription',json={'action':'configure','starts_on':str(day),
        'paid_through':str(day+timedelta(days=30)),'monthly_fee':'999'}))
    a=parcel(staff)
    assert a['order_number']==1
    a=change(owner,a,'cancel',reason='Test draft')
    assert a['order_number'] is None
    b=parcel(staff,finance_database)
    assert b['id']>a['id'] and b['order_number']==1
    b=checked(payment(staff,b))['bill']
    assert b['order_number']==1
    first,later=parcel(staff,finance_database),parcel(staff,finance_database)
    assert (first['order_number'],later['order_number'])==(2,3)
    later=checked(payment(staff,later))['bill']
    assert later['order_number']==2  # Successful sequence follows finalisation order.
    first=next(o for o in checked(staff.get('/api/state'))['parcels'] if o['id']==first['id'])
    assert first['order_number']==3
    change(owner,first,'cancel',reason='Cancelled draft must not consume 3')
    pending=parcel(staff,finance_database)
    assert pending['order_number']==3
    pending=checked(payment(staff,pending,amount='1'))['bill']
    assert pending['status']=='pending' and pending['order_number']==3
    payload={'revision':pending['revision'],'amount':str(pending['due']/100),'payment':'CASH','request_id':str(uuid4())}
    paid=checked(staff.post(f"/api/receivables/{pending['id']}",json=payload))['bill']
    retry=checked(staff.post(f"/api/receivables/{pending['id']}",json=payload))['bill']
    assert paid['order_number']==retry['order_number']==3
    assert parcel(staff)['order_number']==4
    db.initialize()
    with db.connect() as c:
        numbers=db.rows(c,"SELECT SuccessfulNumber FROM dbo.Orders WHERE Status IN ('PAID','PENDING') ORDER BY SuccessfulNumber")
    assert [o['SuccessfulNumber'] for o in numbers]==[1,2,3]
