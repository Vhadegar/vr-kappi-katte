import json
from decimal import Decimal
import pytest
from kk import menu_import


def setup(monkeypatch,tmp_path,matches):
    folder=tmp_path/'outputs/menu';folder.mkdir(parents=True)
    (folder/'kaapi-katte-menu.json').write_text(json.dumps([dict(name='Filter Coffee',aliases=['FILTER COFFEE'],category='Beverages',unit='cup',price='25',tax='0',available='Yes',half_price=None)]),encoding='utf-8')
    monkeypatch.setattr(menu_import.db,'ROOT',tmp_path)
    monkeypatch.setattr(menu_import.service,'lock_restaurant',lambda *args:None)
    monkeypatch.setattr(menu_import.db,'rows',lambda *args:matches)
    monkeypatch.setattr(menu_import,'plan',lambda c,user,parsed,mode:dict(rows=parsed,valid=not any('error' in r for r in parsed)))


def match(i,unit):
    return dict(MenuItemId=i,Name='Filter Coffee',Unit=unit,TaxRate=Decimal('5'),Price=Decimal('25'),IsAvailable=True,OrderLines=2,OfferLinks=1)


def test_alias_matches_are_deduplicated_by_menu_id(monkeypatch,tmp_path):
    setup(monkeypatch,tmp_path,[match(7,'cup')])
    result=menu_import.cafe_draft(None,dict(RoleCode='OWNER',RestaurantId=1))
    assert result['valid'] and not result['conflicts']
    assert result['rows'][0]['item']['tax']=='5.00'


def test_real_duplicate_units_are_returned_as_choices_without_guessing(monkeypatch,tmp_path):
    setup(monkeypatch,tmp_path,[match(7,'cup'),match(8,'1 Cup')])
    result=menu_import.cafe_draft(None,dict(RoleCode='OWNER',RestaurantId=1))
    assert not result['valid']
    assert [m['id'] for m in result['conflicts'][0]['matches']]==[7,8]
    assert 'error' in result['rows'][0]


def test_selected_existing_item_keeps_its_name_unit_tax_and_links(monkeypatch,tmp_path):
    setup(monkeypatch,tmp_path,[match(7,'cup'),match(8,'1 Cup')])
    result=menu_import.cafe_draft(None,dict(RoleCode='OWNER',RestaurantId=1),choices={'Filter Coffee':8})
    assert result['valid'] and not result['conflicts']
    item=result['rows'][0]['item']
    assert item['unit']=='1 Cup' and item['name']=='Filter Coffee' and item['tax']=='5.00'
    assert item['price']=='25.00' and item['half_price'] is None


def test_unlisted_match_cannot_be_substituted(monkeypatch,tmp_path):
    setup(monkeypatch,tmp_path,[match(7,'cup'),match(8,'1 Cup')])
    with pytest.raises(ValueError,match='changed'):
        menu_import.cafe_draft(None,dict(RoleCode='OWNER',RestaurantId=1),choices={'Filter Coffee':99})
