"""Multi-item invoices use one payable/payment; every item receipt is atomic."""
import os
from decimal import Decimal
from uuid import uuid4

import pytest

from kk import db
from test_finance_sql import finance_database, post
from test_sql_integration import client, checked

pytestmark=pytest.mark.skipif(os.getenv('VR_RUN_SQL_TESTS')!='1',reason='Requires isolated SQL Server database.')


def test_multi_item_purchase_invoice(finance_database):
    owner,staff=client('vr_owner'),client('vr_staff')
    checked(post(staff,'purchases'),403)
    checked(post(owner,'cash',action='opening',amount='2000',reason='Opening'))
    for name,unit in [('Invoice rice','kg'),('Invoice oil','litre'),('Invoice whisky','ml')]:
        checked(post(owner,'inventory',action='item',name=name,unit=unit,category='Groceries',opening='0',minimum='0'))
    stock=checked(owner.get('/api/inventory'))['items']
    rice=next(i['id'] for i in stock if i['name']=='Invoice rice')
    oil=next(i['id'] for i in stock if i['name']=='Invoice oil')
    whisky=next(i['id'] for i in stock if i['name']=='Invoice whisky')
    purchase={'supplier':'SR Mart','invoice_number':'SR-101','description':'Weekly stock','category':'Groceries','discount':'20','charges':'10',
              'paid':'500','method':'CASH','request_id':str(uuid4()),'items':[
                  {'stock_id':rice,'quantity':'2','unit':'kg','rate':'60'},
                  {'stock_id':oil,'quantity':'500','unit':'ml','rate':'0.2'},
                  {'stock_id':whisky,'quantity':'750','unit':'ml','rate':'1.2'}]}
    checked(owner.post('/api/purchases',json=purchase));checked(owner.post('/api/purchases',json=purchase))
    book=checked(owner.get('/api/finance'))
    invoice=next(e for e in book['expenses'] if e['invoice_number']=='SR-101')
    eid=invoice['id']
    assert invoice['entry_type']=='PURCHASE' and invoice['total']==111000 and invoice['paid']==50000 and invoice['due']==61000
    assert invoice['subtotal']==112000 and invoice['discount']==2000 and invoice['charges']==1000
    assert book['cash_in_hand']==150000
    lines=[l for l in book['purchase_lines'] if l['expense_id']==eid]
    assert len(lines)==3 and [l['amount'] for l in lines]==[12000,10000,90000]
    with db.connect() as c:
        assert db.one(c,'SELECT COUNT(*) AS n FROM dbo.ExpensePayments WHERE ExpenseId=?',eid)['n']==1
    s={i['id']:Decimal(str(i['quantity'])) for i in checked(owner.get('/api/inventory'))['items']}
    assert s[rice]==2 and s[oil]==Decimal('0.5') and s[whisky]==750
    checked(owner.post('/api/purchases',json=dict(purchase,paid='501')),409)
    checked(owner.post('/api/purchases',json=dict(purchase,request_id=str(uuid4()))),409)
    # Invalid later rows cannot leave a financial record, payment or earlier item receipt.
    bad=dict(purchase,request_id=str(uuid4()),invoice_number='BAD',items=[purchase['items'][0],{'stock_id':999999,'quantity':'1','unit':'kg','rate':'1'}])
    checked(owner.post('/api/purchases',json=bad),400)
    checked(owner.post('/api/purchases',json=dict(purchase,request_id=str(uuid4()),paid='1111')),400)
    checked(owner.post('/api/purchases',json=dict(purchase,request_id=str(uuid4()),items=[])),400)
    assert not any(e['invoice_number']=='BAD' for e in checked(owner.get('/api/finance'))['expenses'])
    assert s=={i['id']:Decimal(str(i['quantity'])) for i in checked(owner.get('/api/inventory'))['items']}
    checked(post(owner,'expenses',action='pay_expense',expense_id=eid,amount='110',method='UPI'))
    book=checked(owner.get('/api/finance'))
    assert next(e for e in book['supplier_due'] if e['id']==eid)['due']==50000 and book['spent']['UPI']==11000
    # Reapplying the additive migration does not duplicate new purchase lines or receipts.
    with db.connect() as c:
        receipt_count=db.one(c,'SELECT COUNT(*) AS n FROM dbo.StockMovements')['n']
    db.initialize()
    with db.connect() as c:
        assert db.one(c,'SELECT COUNT(*) AS n FROM dbo.PurchaseLines WHERE ExpenseId=?',eid)['n']==3
        assert db.one(c,'SELECT COUNT(*) AS n FROM dbo.StockMovements')['n']==receipt_count
    checked(post(owner,'inventory',action='usage',stock_id=whisky,quantity='100',unit='ml',reason='Test usage'))
    before=checked(owner.get('/api/inventory'))['items']
    checked(post(owner,'expenses',action='void_expense',expense_id=eid,reason='Incorrect invoice'),400)
    assert before==checked(owner.get('/api/inventory'))['items']
    checked(post(owner,'inventory',action='adjust',stock_id=whisky,quantity='750',unit='ml',reason='Correct physical count'))
    checked(post(owner,'expenses',action='void_expense',expense_id=eid,reason='Duplicate invoice correction'))
    assert checked(owner.get('/api/finance'))['cash_in_hand']==200000
    s={i['id']:Decimal(str(i['quantity'])) for i in checked(owner.get('/api/inventory'))['items']}
    assert s[rice]==0 and s[oil]==0 and s[whisky]==0
    # Pre-upgrade one-item purchases are classified without inventing rates or adding stock/payments.
    with db.connect() as c:
        rid=db.one(c,'SELECT TOP(1) RestaurantId FROM dbo.Restaurants')['RestaurantId']
        uid=db.one(c,"SELECT UserId FROM dbo.AppUsers WHERE Username='vr_owner'")['UserId']
        day=db.one(c,"SELECT CONVERT(date,SYSUTCDATETIME() AT TIME ZONE 'UTC' AT TIME ZONE 'India Standard Time') AS d")['d']
        old_id=db.one(c,'INSERT dbo.Expenses(RestaurantId,BusinessDate,Category,Supplier,Description,Total,CreatedBy) OUTPUT INSERTED.ExpenseId VALUES(?,?,?,?,?,?,?)',rid,day,'Groceries','Old supplier','Old rice receipt',99,uid)['ExpenseId']
        c.execute("INSERT dbo.StockMovements(RestaurantId,StockItemId,BusinessDate,Quantity,Kind,ExpenseId,Reason,CreatedBy) VALUES(?,?,?,1,'PURCHASE',?,'Old receipt',?)",rid,rice,day,old_id,uid)
    db.initialize();db.initialize()
    book=checked(owner.get('/api/finance'))
    old=next(e for e in book['expenses'] if e['id']==old_id)
    assert old['entry_type']=='PURCHASE' and old['legacy'] and old['total']==9900
    lines=[l for l in book['purchase_lines'] if l['expense_id']==old_id]
    assert len(lines)==1 and lines[0]['rate'] is None and lines[0]['amount'] is None
    assert next(i['quantity'] for i in checked(owner.get('/api/inventory'))['items'] if i['id']==rice)==1
    # General operating expenses remain separate from purchase invoices.
    checked(post(owner,'expenses',action='expense',category='Rent',supplier='Landlord',description='Rent',total='100',paid='100',method='CASH'))
    assert next(e for e in checked(owner.get('/api/finance'))['expenses'] if e['description']=='Rent')['entry_type']=='EXPENSE'
