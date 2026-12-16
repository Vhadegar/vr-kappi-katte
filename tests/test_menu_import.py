import io
import os
from datetime import timedelta
from uuid import uuid4
import pytest
from openpyxl import Workbook
from fastapi.testclient import TestClient
from kk import db
from kk.api import app
from kk.finance import today
from kk.menu_import import parse_excel,HEADERS
from test_finance_sql import finance_database
from test_sql_integration import client,checked,act


def workbook(rows,headers=HEADERS):
    b=Workbook();s=b.active;s.title='Menu';s.append(headers)
    for row in rows:s.append(row)
    out=io.BytesIO();b.save(out);b.close();return out.getvalue()


def test_workbook_validation():
    data=parse_excel(workbook([['Dal','Veg',None,0,None,None],['Dal','Veg','portion',30,0,'Yes'],['Chicken','Bad','portion',100,0,'Yes'],['Roti','Veg','pcs',None,0,'Yes'],['Beer','Alcohol','bottle','=1+2',0,'Yes'],['Water','Beverages','bottle',20,101,'Yes']]))
    assert data[0]['item']['price']=='0.00' and data[0]['item']['active']
    assert all('error' in r for r in data[1:])
    with pytest.raises(ValueError):parse_excel(b'not an xlsx')
    with pytest.raises(ValueError):parse_excel(workbook([],['wrong']))
    with pytest.raises(ValueError):parse_excel(workbook([]))
    with pytest.raises(ValueError):parse_excel(workbook([[str(i),'Veg','portion',1,0,'Yes'] for i in range(501)]))
    c=TestClient(app,headers={'X-KK-POS':'1'})
    assert c.get('/api/menu-import/template').status_code==401
    assert c.get('/menu-import.js').status_code==200


@pytest.mark.skipif(os.getenv('VR_RUN_SQL_TESTS')!='1',reason='Opt-in isolated SQL database')
def test_preview_and_atomic_menu_import(finance_database):
    owner,staff,admin=[client(u) for u in ('vr_owner','vr_staff','vr_admin')]
    assert staff.get('/api/menu-import/template').status_code==403
    template=owner.get('/api/menu-import/template')
    assert template.status_code==200 and template.content[:2]==b'PK'
    original=checked(owner.get('/api/state'))['menu']
    existing=next(i for i in original if i['id']==finance_database)
    raw=workbook([[existing['name'],existing['category'],existing['unit'],150,5,'No'],['Excel Test Paneer','Veg','portion',180,0,'Yes']])
    assert staff.post('/api/menu-import/preview',content=raw).status_code==403
    preview=checked(owner.post('/api/menu-import/preview',content=raw))
    assert preview['counts']=={'add':1,'update':0,'skip':1}
    assert checked(owner.get('/api/state'))['menu']==original
    payload={'rows':[r['item'] for r in preview['rows']],'menu_revision':preview['menu_revision'],'mode':'add','request_id':str(uuid4())}
    checked(staff.post('/api/menu-import/commit',json=payload),403)
    result=checked(owner.post('/api/menu-import/commit',json=payload))
    assert result['counts']==preview['counts']
    assert checked(owner.post('/api/menu-import/commit',json=payload))['replayed']
    items=checked(owner.get('/api/state'))['menu']
    assert len(items)==len(original)+1
    assert next(i for i in items if i['id']==existing['id'])['price']==10000
    with db.connect() as c:d=today(c)
    checked(admin.post('/api/subscription',json={'action':'configure','starts_on':str(d),'paid_through':str(d+timedelta(days=30)),'monthly_fee':'999'}))
    order=checked(act(staff,'add',item=finance_database))['bill']
    update=checked(owner.post('/api/menu-import/preview?mode=update',content=raw))
    p={'rows':[r['item'] for r in update['rows']],'menu_revision':update['menu_revision'],'mode':'update','request_id':str(uuid4())}
    checked(owner.post('/api/menu-import/commit',json=p))
    state=checked(owner.get('/api/state'))
    assert state['orders'][0]['total']==order['total'] and state['orders'][0]['lines'][0]['price']==10000
    assert next(i for i in state['menu'] if i['id']==existing['id'])['price']==15000
    checked(owner.post('/api/menu-import/commit',json={**p,'request_id':str(uuid4())}),409)
    # Server rejects invalid rows even if the browser preview is bypassed; nothing is partially inserted.
    broken={'rows':[{'name':'Must not save','category':'Veg','unit':'portion','price':'10','tax':'0','active':True},{'name':'Bad price','category':'Veg','unit':'portion','price':'-1','tax':'0','active':True}],'menu_revision':checked(owner.post('/api/menu-import/preview',content=raw))['menu_revision'],'mode':'add','request_id':str(uuid4())}
    checked(owner.post('/api/menu-import/commit',json=broken),400)
    assert not any(i['name']=='Must not save' for i in checked(owner.get('/api/state'))['menu'])
    assert owner.post('/api/menu-import/preview',content=b'0'*(2*1024*1024+1)).status_code==413
