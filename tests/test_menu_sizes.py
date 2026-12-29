from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import pytest
from kk import menu_sizes,online_orders,finance,menu_import
from test_customer_portal import configured


def item(**changes):
    return dict(Name='Tea',Unit='1 cup',CategoryCode='BEVERAGES',Price=Decimal('10'),HalfPrice=Decimal('6'),TaxRate=Decimal('5'),**changes)


def test_full_and_half_are_prices_of_the_same_item():
    assert menu_sizes.resolve(item(),'FULL')==dict(size='FULL',price=Decimal('10'),unit='Full cup')
    assert menu_sizes.resolve(item(),'HALF')==dict(size='HALF',price=Decimal('6'),unit='Half cup')
    regular=item();regular['HalfPrice']=None
    assert menu_sizes.resolve(regular)['size']=='STANDARD'
    with pytest.raises(ValueError,match='no Full/Half'):menu_sizes.resolve(regular,'HALF')


@pytest.mark.parametrize('price',['0','-1','NaN','1.234'])
def test_half_price_must_be_valid_positive_money(price):
    with pytest.raises(ValueError):menu_sizes.half_price(price,'10')


def test_full_half_cart_uses_server_prices_and_separate_lines(configured,monkeypatch):
    monkeypatch.setenv('VR_ONLINE_PACKING_CHARGE','0')
    monkeypatch.setattr(online_orders,'one',lambda *args:item())
    quote=online_orders.quote_cart(None,{'RestaurantId':1,'Phone':'9876543210'},dict(name='Customer',items=[dict(id=1,size='FULL',qty=1,price=1),dict(id=1,size='HALF',qty=2,price=1)]))
    assert quote['subtotal']==2200 and quote['tax']==110 and quote['total']==2310
    assert {l['size']:l['price'] for l in quote['items']}=={'FULL':1000,'HALF':600}
    assert next(l for l in quote['items'] if l['size']=='HALF')['unit']=='Half cup'


def test_default_full_alias_cannot_bypass_quantity_limit(configured,monkeypatch):
    monkeypatch.setattr(online_orders,'one',lambda *args:item())
    with pytest.raises(ValueError,match='20 of each size'):
        online_orders.quote_cart(None,{'RestaurantId':1,'Phone':'9876543210'},dict(name='Customer',items=[dict(id=1,size='FULL',qty=20),dict(id=1,qty=1)]))


def test_half_servings_use_half_recipe_and_only_unaccounted_quantity(monkeypatch):
    writes=[]
    class C:
        def execute(self,*args):writes.append(args)
    def rows(c,sql,*args):
        if 'FROM dbo.OrderItems' in sql:return [dict(MenuItemId=1,Quantity=2,StockAccountedQuantity=1,SizeCode='FULL'),dict(MenuItemId=1,Quantity=2,StockAccountedQuantity=0,SizeCode='HALF')]
        return [dict(StockItemId=9,Quantity=Decimal('100'))]
    monkeypatch.setattr(finance,'rows',rows)
    monkeypatch.setattr(finance,'stock_item',lambda *args:dict(Name='Milk',Unit='ml'))
    monkeypatch.setattr(finance,'balance',lambda *args:Decimal('1000'))
    monkeypatch.setattr(finance,'today',lambda *args:date(2026,12,30))
    movements=[];monkeypatch.setattr(finance,'stock_movement',lambda *args,**kw:movements.append(args))
    finance.consume_order(C(),{'RestaurantId':1},3)
    assert len(movements)==1 and movements[0][3]==Decimal('-200')


def test_menu_draft_matches_confirmed_prices_and_keeps_filter_single_sized():
    data=json.loads((Path(__file__).resolve().parents[1]/'outputs/menu/kaapi-katte-menu.json').read_text(encoding='utf-8'))
    by_name={r['name']:r for r in data}
    assert by_name['Tea']['price']=='10' and by_name['Tea']['half_price']=='6'
    assert by_name['Filter Coffee']['price']=='25' and by_name['Filter Coffee']['half_price'] is None
    assert by_name['Corn Cheese Maggi']['price']=='60'
    assert by_name['Egg Maggi']['price']=='45' and by_name['Egg Maggi']['category']=='Egg'
    assert by_name['Maggi + Cold Coffee']['price']=='75'
    assert all(menu_import.validate_row(r) for r in data)


def test_legacy_excel_rows_do_not_disable_existing_half_price():
    row=menu_import.validate_row(dict(name='Tea',category='Beverages',price='10',unit='cup'))
    assert 'half_price' not in row
    assert menu_import.validate_row(dict(row,half_price='6'))['half_price']=='6.00'
