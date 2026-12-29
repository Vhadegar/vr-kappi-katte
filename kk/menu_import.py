"""Validated, transactional owner-only Excel menu imports."""
import hashlib
import io
import json
import unicodedata
import zipfile

from fastapi import HTTPException
from kk import db, service, security
from kk.finance import begin_request

MAX_BYTES=2*1024*1024
MAX_ROWS=500
HEADERS=['Name','Category','Unit','Price','Tax','Available']


def text(v):return str(v if v is not None else '').strip()


def normalized_key(name,unit):
    return ''.join(ch for ch in unicodedata.normalize('NFKD',name+'|'+unit) if not unicodedata.combining(ch)).casefold()


def validate_row(p):
    name,unit=text(p.get('name')),text(p.get('unit')) or 'portion'
    category=text(p.get('category'))
    categories={k.casefold():k for k in service.CATEGORIES}
    if category.casefold() not in categories:raise ValueError('Category must be Veg, Egg or Beverages.')
    if not name or len(name)>100 or len(unit)>30:raise ValueError('Name is required (up to 100 characters); unit up to 30 characters.')
    if text(p.get('price'))=='':raise ValueError('Price is required; enter 0 explicitly for a free item.')
    price=service.amount(p['price'])
    tax=service.amount(p.get('tax') if text(p.get('tax')) else 0)
    if tax>100:raise ValueError('Tax must be between 0 and 100.')
    available=text(p.get('available','Yes')).casefold()
    if available not in {'yes','no','true','false','1','0',''}:raise ValueError('Available must be Yes or No.')
    result=dict(name=name,category=categories[category.casefold()],unit=unit,price=str(price),tax=str(tax),active=available not in {'no','false','0'})
    if 'half_price' in p:
        from kk.menu_sizes import half_price
        half=half_price(p.get('half_price'),price)
        result['half_price']=str(half) if half is not None else None
    return result


def parse_excel(raw):
    if not raw or len(raw)>MAX_BYTES:raise ValueError('Choose an .xlsx workbook up to 2 MB.')
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            infos=z.infolist()
            if len(infos)>2000 or sum(i.file_size for i in infos)>20*1024*1024:
                raise ValueError('Workbook is too large when expanded. Use a simple template with up to 500 items.')
            if any('vbaproject' in i.filename.lower() for i in infos):raise ValueError('Macro-enabled workbooks are not supported.')
        from openpyxl import load_workbook
        book=load_workbook(io.BytesIO(raw),read_only=True,data_only=False,keep_links=False)
        try:
            if 'Menu' not in book.sheetnames:raise ValueError('Use the template sheet named Menu.')
            sheet=book['Menu'];sheet.reset_dimensions()
            iterator=sheet.iter_rows()
            first=next(iterator,None)
            if not first:raise ValueError('Workbook is empty.')
            headers=[text(c.value).casefold() for c in first]
            while headers and not headers[-1]:headers.pop()
            if headers!=[h.casefold() for h in HEADERS]:raise ValueError('Keep the template headers: '+', '.join(HEADERS)+'.')
            result=[];seen=set()
            for n,cells in enumerate(iterator,2):
                if n>2001:raise ValueError('Too many worksheet rows. Remove extra rows and use up to 500 items.')
                if not any(c.value is not None and text(c.value) for c in cells):continue
                if len(result)>=MAX_ROWS:raise ValueError('Upload at most 500 items at a time.')
                values=[c.value for c in cells[:6]];values += [None]*(6-len(values))
                row={'row':n,'input':dict(zip([h.lower() for h in HEADERS],values))}
                try:
                    if any(c.data_type in {'f','e'} for c in cells):raise ValueError('Use values only, without formulas or Excel errors.')
                    if any(text(c.value) for c in cells[6:]):raise ValueError('Remove values beyond the six template columns.')
                    clean=validate_row(row['input']);key=normalized_key(clean['name'],clean['unit'])
                    if key in seen:raise ValueError('Duplicate name and unit in this workbook.')
                    seen.add(key);row['item']=clean
                except (ValueError,ArithmeticError,TypeError) as exc:row['error']=str(exc)
                # Avoid serialising unsupported Excel cell types such as dates.
                row['input']={k:text(v) for k,v in row['input'].items()}
                result.append(row)
            if not result:raise ValueError('No menu items found. Fill rows below the headers.')
            return result
        finally:book.close()
    except ValueError:raise
    except ImportError:raise HTTPException(503,'Install the updated requirements.txt on the server before using Excel upload.')
    except Exception as exc:raise ValueError('Could not read this workbook. Save it as .xlsx using the supplied template.') from exc


def menu_revision(c,user):
    data=db.rows(c,'SELECT MenuItemId,CONVERT(varchar(18),Version,1) AS revision FROM dbo.MenuItems WHERE RestaurantId=? ORDER BY MenuItemId',user['RestaurantId'])
    return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()


def plan(c,user,parsed,mode):
    if mode not in {'add','update'}:raise ValueError('Choose add-only or add/update mode.')
    output=[];targets=set()
    for row in parsed:
        row=dict(row)
        if 'error' not in row:
            item=row['item']
            existing=db.one(c,'SELECT MenuItemId,Price,TaxRate,Name,Unit,CategoryCode,IsAvailable FROM dbo.MenuItems WHERE RestaurantId=? AND Name=? AND Unit=?',user['RestaurantId'],item['name'],item['unit'])
            if existing and existing['MenuItemId'] in targets:row['error']='Duplicate existing item in this workbook.'
            if existing:
                targets.add(existing['MenuItemId'])
                row['existing']={'price':str(existing['Price']),'tax':str(existing['TaxRate']),'category':service.LABELS[existing['CategoryCode']],'active':bool(existing['IsAvailable'])}
            row['action']='update' if existing and mode=='update' else 'skip' if existing else 'add'
        output.append(row)
    return {'rows':output,'mode':mode,'menu_revision':menu_revision(c,user),'valid':not any('error' in r for r in output),
            'counts':{key:sum(r.get('action')==key and 'error' not in r for r in output) for key in ('add','update','skip')},'errors':sum('error' in r for r in output)}


def preview(raw,user,mode):
    security.require_role(user,'OWNER','ADMIN')
    parsed=parse_excel(raw)
    with db.connect() as c:
        service.lock_restaurant(c,user)
        return plan(c,user,parsed,mode)


def commit(c,user,p):
    security.require_role(user,'OWNER','ADMIN')
    if not begin_request(c,user,{**p,'operation':'menu_excel_import'}):return {'ok':True,'replayed':True}
    if p.get('menu_revision')!=menu_revision(c,user):raise HTTPException(409,'Menu changed since preview. Preview the workbook again before importing.')
    submitted=p.get('rows')
    if not isinstance(submitted,list) or not 1<=len(submitted)<=MAX_ROWS:raise ValueError('Import 1 to 500 items.')
    parsed=[];seen=set()
    for n,item in enumerate(submitted,2):
        if not isinstance(item,dict):raise ValueError('Invalid menu row.')
        # Commit goes through the same validation; never trust browser preview results.
        clean=validate_row({**item,'available':'Yes' if item.get('active') is True else 'No' if item.get('active') is False else item.get('available','Yes')})
        key=normalized_key(clean['name'],clean['unit'])
        if key in seen:raise ValueError('Duplicate item name and unit.')
        seen.add(key);parsed.append({'row':n,'item':clean})
    prepared=plan(c,user,parsed,p.get('mode'))
    if not prepared['valid']:raise ValueError('Fix duplicate or invalid rows before importing.')
    for row in prepared['rows']:
        if row['action']=='skip':continue
        item=row['item']
        existing=db.one(c,'SELECT MenuItemId FROM dbo.MenuItems WHERE RestaurantId=? AND Name=? AND Unit=?',user['RestaurantId'],item['name'],item['unit'])
        service.mutate(c,user,{'action':'menu',**item,'id':existing['MenuItemId'] if existing else None})
    service.audit(c,user,'IMPORT_MENU','RESTAURANT',user['RestaurantId'],prepared['counts'])
    return {'ok':True,'counts':prepared['counts']}


def cafe_draft(c,user,mode='update',choices=None):
    security.require_role(user,'OWNER','ADMIN')
    service.lock_restaurant(c,user)
    if choices is None:choices={}
    if not isinstance(choices,dict) or len(choices)>MAX_ROWS:raise ValueError('Invalid menu match choices.')
    source=json.loads((db.ROOT/'outputs'/'menu'/'kaapi-katte-menu.json').read_text(encoding='utf-8'))
    parsed=[];conflicts=[]
    for n,raw in enumerate(source,2):
        raw=dict(raw)
        source_name=raw['name']
        names=[source_name]+raw.pop('aliases',[])
        found={}
        for name in names:
            for match in db.rows(c,"""SELECT m.MenuItemId,m.Name,m.Unit,m.TaxRate,m.Price,m.IsAvailable,
                (SELECT COUNT_BIG(*) FROM dbo.OrderItems i WHERE i.MenuItemId=m.MenuItemId) AS OrderLines,
                (SELECT COUNT_BIG(*) FROM dbo.LoyaltyOfferItems f WHERE f.MenuItemId=m.MenuItemId) AS OfferLinks
                FROM dbo.MenuItems m WHERE m.RestaurantId=? AND m.Name=?""",user['RestaurantId'],name):
                found[match['MenuItemId']]=match
        matches=list(found.values())
        selected=choices.get(source_name)
        if selected not in (None,''):
            try:selected=int(selected)
            except (ValueError,TypeError):raise ValueError('Choose an existing item from the match list.')
            if selected not in found:raise ValueError('The selected match for '+source_name+' changed. Preview again.')
            match=found[selected]
        elif len(matches)>1:
            conflicts.append(dict(name=source_name,matches=[dict(id=m['MenuItemId'],name=m['Name'],unit=m['Unit'],price=str(m['Price']),active=bool(m['IsAvailable']),order_lines=int(m['OrderLines']),offer_links=int(m['OfferLinks'])) for m in matches]))
            parsed.append({'row':n,'input':raw,'error':'Select which existing '+source_name+' item to update, then preview again.'})
            continue
        else:match=matches[0] if matches else None
        if match:raw.update(name=match['Name'],unit=match['Unit'],tax=str(match['TaxRate']))
        parsed.append({'row':n,'item':validate_row(raw)})
    result=plan(c,user,parsed,mode)
    result['conflicts']=conflicts
    return result
