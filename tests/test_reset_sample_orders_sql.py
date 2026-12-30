"""Opt-in destructive tests ONLY in the fixture's disposable VR_Kappi_Katte_Test_* database."""
import json
import os
import re
from datetime import timedelta
from uuid import uuid4
import pyodbc
import pytest
from kk import db,finance,online_orders
from test_finance_sql import finance_database
from test_sql_integration import client,checked
from test_loyalty_sql import parcel,payment

pytestmark=pytest.mark.skipif(os.getenv('VR_RUN_SQL_TESTS')!='1',reason='Requires isolated SQL Server test database')


def reset(execute=True):
    name=db.database_name()
    assert name.startswith('VR_Kappi_Katte_Test_')
    source=(db.ROOT/'outputs/maintenance/RESET-SAMPLE-ORDERS.sql').read_text(encoding='utf-8')
    source=source.replace('[VR_Kappi_Katte]','['+name+']').replace('DECLARE @CreateVerifiedBackup bit = 1;','DECLARE @CreateVerifiedBackup bit = 0;')
    if execute:source=source.replace('DECLARE @ExecuteReset bit = 0;','DECLARE @ExecuteReset bit = 1;')
    reports=[];c=db.open_connection(autocommit=True)
    try:
        for batch in re.split(r'^\s*GO\s*$',source,flags=re.M|re.I):
            if not batch.strip():continue
            cur=c.cursor()
            try:
                cur.execute(batch)
                while True:
                    if cur.description:
                        keys=[d[0] for d in cur.description]
                        reports.extend(dict(zip(keys,r)) for r in cur.fetchall())
                    if not cur.nextset():break
            finally:cur.close()
    finally:c.close()
    return reports


def test_sample_reset_preserves_setup_restores_stock_and_restarts_visible_numbers(finance_database):
    owner,staff,admin=[client(u) for u in ('vr_owner','vr_staff','vr_admin')]
    with db.connect() as c:day=finance.today(c)
    checked(admin.post('/api/subscription',json=dict(action='configure',starts_on=str(day),paid_through=str(day+timedelta(days=30)),monthly_fee='999')))
    checked(owner.post('/api/offers',json=dict(name='Reset test coffee',kind='STAMPS',starts_on=str(day),ends_on=str(day+timedelta(days=30)),target=1,item_ids=[finance_database],reward_kind='FREE_ITEM',reward_item_id=finance_database,minimum_spend='0',valid_days=10,request_id=str(uuid4()))))
    with db.connect() as c:
        uid=db.one(c,"SELECT UserId FROM dbo.AppUsers WHERE Username='vr_owner'")['UserId']
        sid=db.one(c,"INSERT dbo.StockItems(RestaurantId,Name,Category,Unit) OUTPUT INSERTED.StockItemId VALUES(1,'Reset milk','Groceries','ml')")['StockItemId']
        c.execute("INSERT dbo.StockMovements(RestaurantId,StockItemId,BusinessDate,Quantity,Kind,Reason,CreatedBy) VALUES(1,?,?,1000,'OPENING','Real opening',?)",sid,day,uid)
        c.execute('INSERT dbo.RecipeIngredients(RestaurantId,MenuItemId,StockItemId,Quantity) VALUES(1,?,?,100)',finance_database,sid)
        c.execute("INSERT dbo.CashOpenings(RestaurantId,BusinessDate,Amount,Reason,CreatedBy) VALUES(1,?,500,'Real opening cash',?)",day,uid)
    o=parcel(staff,finance_database,phone='9876599990')
    paid=checked(payment(staff,o))['bill']
    assert paid['earned_coupons']
    with db.connect() as c:
        cid=db.one(c,'SELECT CustomerId FROM dbo.Orders WHERE OrderId=?',paid['id'])['CustomerId']
        c.execute("INSERT dbo.CustomerGoogleAccounts(RestaurantId,GoogleSubject,Email,DisplayName,CustomerId,LinkedPhone) VALUES(1,'reset-subject','reset@example.test','Reset customer',?,'9876599990')",cid)
        quote=online_orders.quote_cart(c,dict(RestaurantId=1,Phone='9876599990'),dict(name='Reset customer',items=[dict(id=finance_database,qty=1)]))
        c.execute("INSERT dbo.OnlineCheckouts(CheckoutId,RestaurantId,CustomerId,RequestId,PayloadHash,Snapshot,Amount,GatewayOrderId,GatewayMode,PaymentStatus,OrderId) VALUES(?,1,?,?,?, ?,?,'order_test_reset','test','PAID',?)",str(uuid4()),cid,str(uuid4()),'a'*64,json.dumps(quote),quote['total'],paid['id'])
        assert finance.balance(c,1,sid)==900
        counts={t:db.one(c,'SELECT COUNT_BIG(*) AS n FROM dbo.'+t)['n'] for t in ['MenuItems','AppUsers','Customers','CustomerGoogleAccounts','LoyaltyOffers','RecipeIngredients']}
    assert any(r.get('Stage')=='PREVIEW' for r in reset(False))
    assert any(r.get('Stage')=='RESET COMPLETE' for r in reset())
    assert staff.get('/api/state').status_code==401
    with db.connect() as c:
        for t,n in counts.items():assert db.one(c,'SELECT COUNT_BIG(*) AS n FROM dbo.'+t)['n']==n
        assert finance.balance(c,1,sid)==1000
        assert db.one(c,'SELECT Amount FROM dbo.CashOpenings WHERE RestaurantId=1')['Amount']==500
        for t in ['Orders','Bills','Payments','OrderItems','LoyaltyEarnings','LoyaltyCoupons','OnlineCheckouts']:
            assert db.one(c,'SELECT COUNT_BIG(*) AS n FROM dbo.'+t)['n']==0
    staff=client('vr_staff')
    first=parcel(staff,finance_database,phone='9876599990')
    first=checked(payment(staff,first))['bill']
    assert first['order_number']==1 and first['bill_number']=='KK00000001'
    assert first['id']>paid['id']


def test_live_gateway_records_refuse_reset_without_deleting_orders(finance_database):
    with db.connect() as c:
        cid=db.one(c,"INSERT dbo.Customers(RestaurantId,Name,Phone) OUTPUT INSERTED.CustomerId VALUES(1,'Live guard','9876599991')")['CustomerId']
        c.execute("INSERT dbo.OnlineCheckouts(CheckoutId,RestaurantId,CustomerId,RequestId,PayloadHash,Snapshot,Amount,GatewayOrderId,GatewayMode) VALUES(?,1,?,?,?,'{}',100,'order_live_guard','live')",str(uuid4()),cid,str(uuid4()),'b'*64)
        count=db.one(c,'SELECT COUNT_BIG(*) AS n FROM dbo.Orders')['n']
    with pytest.raises(pyodbc.Error,match='Live payment'):reset()
    with db.connect() as c:
        assert db.one(c,'SELECT COUNT_BIG(*) AS n FROM dbo.Orders')['n']==count
        assert db.one(c,"SELECT COUNT_BIG(*) AS n FROM dbo.OnlineCheckouts WHERE GatewayMode='live'")['n']==1
