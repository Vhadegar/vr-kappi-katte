"""Real SQL Server tests for cash flow, purchase payments and recipe stock."""
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pyodbc
import pytest

from kk import db
from kk.finance import today
from kk.security import hash_password
from test_sql_integration import client, checked, act, PASSWORD

pytestmark = pytest.mark.skipif(os.getenv('VR_RUN_SQL_TESTS') != '1', reason='Requires opt-in isolated SQL Server database.')


@pytest.fixture(scope='module')
def finance_database():
    old = os.environ.get('VR_DATABASE')
    name = 'VR_Kappi_Katte_Test_Finance_' + uuid4().hex
    os.environ['VR_DATABASE'] = name
    pyodbc.pooling = False
    try:
        db.initialize()
        db.initialize()
        with db.connect() as c:
            c.execute('UPDATE dbo.AppUsers SET PasswordHash=?,IsActive=1', hash_password(PASSWORD))
            item = db.one(c, 'SELECT TOP(1) MenuItemId FROM dbo.MenuItems ORDER BY MenuItemId')['MenuItemId']
            c.execute('UPDATE dbo.MenuItems SET Price=100,TaxRate=5,IsAvailable=1 WHERE MenuItemId=?', item)
        yield item
    finally:
        try:
            assert name.startswith('VR_Kappi_Katte_Test_Finance_')
            c = db.open_connection(master=True, autocommit=True)
            try:
                c.execute(f"IF DB_ID(N'{name}') IS NOT NULL BEGIN ALTER DATABASE [{name}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE [{name}]; END")
            finally:
                c.close()
        finally:
            if old is None:
                os.environ.pop('VR_DATABASE', None)
            else:
                os.environ['VR_DATABASE'] = old


def post(c, path, **payload):
    return c.post('/api/' + path, json={**payload, 'request_id': str(uuid4())})


def test_cash_stock_and_expenses(finance_database):
    owner, staff, admin = [client(u) for u in ('vr_owner', 'vr_staff', 'vr_admin')]
    menu_id = finance_database
    with db.connect() as c:
        d = today(c)
    yesterday = d - timedelta(days=1)
    checked(admin.post('/api/subscription', json={'action':'configure','starts_on':str(yesterday),'paid_through':str(d+timedelta(days=30)),'monthly_fee':'999','grace_days':7}))
    checked(staff.get('/api/finance'), 403)
    checked(staff.get('/api/inventory'), 403)
    checked(post(staff,'expenses',action='expense'),403)
    checked(post(staff,'cash',action='opening'),403)
    checked(post(staff,'inventory',action='item'),403)
    assert checked(owner.get('/api/finance'))['cash_in_hand']==0
    checked(post(owner,'cash',action='opening',day=str(yesterday),amount='500',reason='Morning float'))
    checked(post(owner,'cash',action='add',day=str(yesterday),amount='200',reason='Owner added'))
    checked(post(owner,'cash',action='withdraw',day=str(yesterday),amount='100',reason='Bank deposit'))
    checked(post(owner,'cash',action='opening',day=str(d+timedelta(days=1)),amount='100',reason='Future'),400)
    for name,unit,opening in [('Rice','kg','5'),('Chicken','kg','1'),('Beer','pcs','2')]:
        checked(post(owner,'inventory',action='item',name=name,category='Ingredients',unit=unit,opening=opening,minimum='1'))
    stocks=checked(owner.get('/api/inventory'))['items']
    rice=next(s['id'] for s in stocks if s['name']=='Rice')
    chicken=next(s['id'] for s in stocks if s['name']=='Chicken')
    beer=next(s['id'] for s in stocks if s['name']=='Beer')
    purchase={'action':'expense','day':str(yesterday),'category':'Groceries','supplier':'Rice supplier','description':'Rice invoice 1',
              'total':'100','paid':'40','method':'CASH','stock_id':rice,'quantity':'2000','unit':'g','request_id':str(uuid4())}
    checked(owner.post('/api/expenses',json=purchase))
    checked(owner.post('/api/expenses',json=purchase))
    checked(owner.post('/api/expenses',json=dict(purchase,total='200')),409)
    bad=dict(purchase,unit='ml',request_id=str(uuid4()))
    checked(owner.post('/api/expenses',json=bad),400)
    checked(post(owner,'expenses',action='expense',day=str(d),category='Utilities',description='UPI utility expense',total='50',paid='50',method='UPI'))
    recipe=[{'stock_id':rice,'quantity':'150','unit':'g'},{'stock_id':chicken,'quantity':'200','unit':'g'}]
    checked(post(owner,'inventory',action='recipe',menu_id=menu_id,ingredients=recipe))
    checked(post(owner,'inventory',action='recipe',menu_id=menu_id,ingredients=[recipe[0],recipe[0]]),400)
    checked(act(staff,'add',item=menu_id));checked(act(staff,'add',item=menu_id))
    checked(act(staff,'kot'))
    s=checked(owner.get('/api/inventory'))
    assert Decimal(str(next(i['quantity'] for i in s['items'] if i['id']==rice)))==Decimal('6.7')
    checked(act(staff,'kot'),400)
    state=checked(staff.get('/api/state'));o=state['orders'][0]
    pay={'action':'pay','table':1,'order_id':o['id'],'revision':o['revision'],'payment':'Cash','request_id':str(uuid4())}
    checked(staff.post('/api/action',json=pay));checked(staff.post('/api/action',json=pay))
    checked(act(staff,'add',table=2,item=menu_id))
    checked(act(staff,'pay',table=2,payment='UPI',request_id=str(uuid4())))
    checked(act(staff,'add',table=3,item=menu_id))
    book=checked(owner.get('/api/finance'))
    assert book['opening_cash']==56000 and book['cash_in_hand']==77000
    assert book['collected']['CASH']==21000 and book['collected']['UPI']==10500
    assert book['spent']['UPI']==5000 and book['pending_total']==10500
    assert not book['counted_today'] and book['opening_source']==str(yesterday)
    assert len(book['supplier_due'])==1 and book['supplier_due'][0]['due']==6000
    eid=book['supplier_due'][0]['id']
    supplier_payment={'action':'pay_expense','expense_id':eid,'day':str(d),'amount':'20','method':'CASH','request_id':str(uuid4())}
    checked(owner.post('/api/expenses',json=supplier_payment));checked(owner.post('/api/expenses',json=supplier_payment))
    book=checked(owner.get('/api/finance'))
    assert book['cash_in_hand']==75000 and book['supplier_due'][0]['due']==4000
    checked(post(owner,'expenses',action='pay_expense',expense_id=eid,amount='41',method='UPI'),400)
    checked(post(owner,'expenses',action='pay_expense',expense_id=eid,amount='40',method='UPI'))
    assert checked(owner.get('/api/finance'))['supplier_due']==[]
    # Today's opening count overrides carry-forward, with an audit record.
    checked(post(owner,'cash',action='opening',amount='800',reason='Actual start-of-day cash'))
    assert checked(owner.get('/api/finance'))['cash_in_hand']==99000
    # A failed recipe deduction rolls back all ingredients, kitchen tickets, and sent quantities.
    checked(act(staff,'add',table=3,item=menu_id));checked(act(staff,'add',table=3,item=menu_id))
    before=checked(owner.get('/api/inventory'))
    checked(act(staff,'kot',table=3),400)
    after=checked(owner.get('/api/inventory'))
    assert before['items']==after['items']
    assert next(o for o in checked(staff.get('/api/state'))['orders'] if o['table_no']==3)['lines'][0]['sent']==0
    checked(act(owner,'cancel',table=3,reason='Unprepared order cancelled'))
    checked(act(staff,'add',table=4,item=menu_id));checked(act(staff,'kot',table=4))
    consumed=checked(owner.get('/api/inventory'))['items']
    checked(act(owner,'cancel',table=4,reason='Already prepared; guest left'))
    assert checked(owner.get('/api/inventory'))['items']==consumed
    # Concurrent manual usage cannot drive stock negative.
    entries=[{'action':'usage','stock_id':beer,'quantity':'2','unit':'pcs','reason':'Manual stock use','request_id':str(uuid4())} for _ in range(2)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses=list(pool.map(lambda p:owner.post('/api/inventory',json=p),entries))
    assert sorted(r.status_code for r in responses)==[200,400]
    checked(post(owner,'inventory',action='adjust',stock_id=beer,quantity='3',unit='pcs',reason='Physical count'))
    checked(post(owner,'inventory',action='waste',stock_id=beer,quantity='1',unit='pcs',reason='Broken bottle'))
    assert next(i['quantity'] for i in checked(owner.get('/api/inventory'))['items'] if i['id']==beer)==2
    # Correcting a mistakenly entered utility expense removes its payment, without pretending to issue a refund.
    utility=next(e for e in checked(owner.get('/api/finance'))['expenses'] if e['category']=='Utilities')
    checked(post(owner,'expenses',action='void_expense',expense_id=utility['id'],reason='Duplicate utility entry'))
    assert checked(owner.get('/api/finance'))['spent']['UPI']==4000  # Supplier payment remains.
    # Runtime permissions: test the shipped object-level grants using an isolated database user.
    with db.connect() as c:
        c.execute('CREATE USER [VR_Test_Runtime] WITHOUT LOGIN')
        for script in ('07_Grant_Dell_App_Access.sql','09_Grant_Dell_Finance_Access.sql','11_Grant_Dell_Purchase_Access.sql','13_Grant_Dell_Receivables_Access.sql'):
            source=(db.ROOT/'outputs'/'sql'/script).read_text(encoding='utf-8-sig')
            for grant in re.findall(r'GRANT\s+[\s\S]*?;',source):
                c.execute(grant.replace('[VR-AUTOMOBILE-S\\VRServerAdmin]','[VR_Test_Runtime]'))
    with db.connect() as c:
        c.execute("EXECUTE AS USER=N'VR_Test_Runtime'")
        from kk import finance, security
        user=security.get_user(owner.cookies.get('kk_session'))
        db.check_schema(c)
        assert finance.cashflow(c,user)['collected']['CASH']==21000
        assert finance.inventory(c,user)['items']
        finance.mutate_cash(c,user,{'action':'add','amount':'1','reason':'Restricted runtime permission test','request_id':str(uuid4())})
        c.execute('REVERT')
