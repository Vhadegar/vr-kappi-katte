"""Opt-in regression for owner recovery of a sale paid before the offer existed."""
import os
from datetime import timedelta
from uuid import uuid4
import pytest
from kk import db
from kk.finance import today
from test_finance_sql import finance_database
from test_sql_integration import client,checked
from test_loyalty_sql import parcel,payment

pytestmark=pytest.mark.skipif(os.getenv('VR_RUN_SQL_TESTS')!='1',reason='Requires isolated SQL Server test database')


def test_past_paid_bill_can_be_synced_once_without_changing_sales(finance_database):
    owner,staff,admin=[client(u) for u in ('vr_owner','vr_staff','vr_admin')]
    with db.connect() as c:day=today(c)
    checked(admin.post('/api/subscription',json=dict(action='configure',starts_on=str(day),paid_through=str(day+timedelta(days=30)),monthly_fee='999')))
    o=parcel(staff,finance_database,phone='9876540099')
    paid=checked(payment(staff,o))['bill']
    parcel(staff,finance_database,phone='9876540099')  # Unpaid: never credited.
    offers=checked(owner.post('/api/offers',json=dict(name='Recover coffee five',kind='STAMPS',starts_on=str(day),ends_on=str(day+timedelta(days=30)),target=5,item_ids=[finance_database],reward_kind='FREE_ITEM',reward_item_id=finance_database,minimum_spend='0',valid_days=30,request_id=str(uuid4()))))
    offer=offers['offers'][0]
    p=dict(offer_id=offer['id'],phone='9876540099',starts_on=str(day),ends_on=str(day))
    checked(staff.post('/api/loyalty/sync/preview',json=p),403)
    preview=checked(owner.post('/api/loyalty/sync/preview',json=p))
    assert preview['stamps']==1 and preview['coupons']==0
    assert [b['order_id'] for b in preview['bills']]==[paid['id']]
    apply={**p,'confirmed':True,'preview_hash':preview['preview_hash'],'request_id':str(uuid4())}
    assert checked(owner.post('/api/loyalty/sync/apply',json=apply))['stamps']==1
    assert checked(owner.post('/api/loyalty/sync/apply',json=apply))['replayed']
    assert checked(owner.post('/api/loyalty/sync/preview',json=p))['stamps']==0
    book=checked(owner.get('/api/loyalty?phone=9876540099'))
    assert book['progress'][0]['total']==1
    with db.connect() as c:
        row=db.one(c,'SELECT o.Status,b.GrandTotal,(SELECT SUM(Amount) FROM dbo.Payments p WHERE p.BillId=b.BillId) AS Paid FROM dbo.Orders o JOIN dbo.Bills b ON b.OrderId=o.OrderId WHERE o.OrderId=?',paid['id'])
        assert row['Status']=='PAID' and int(row['GrandTotal']*100)==paid['total'] and row['Paid']==row['GrandTotal']
