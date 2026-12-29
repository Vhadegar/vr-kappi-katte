"""Size prices are server-owned; order lines preserve the chosen price and unit."""
from kk.service import amount


def half_price(raw,full):
    if raw in (None,''):return None
    value=amount(raw)
    if value<=0 or amount(full)<=0:raise ValueError('Full and Half prices must both be greater than zero.')
    return value


def resolve(item,raw=None):
    has_sizes=item.get('HalfPrice') is not None
    code=str(raw or ('FULL' if has_sizes else 'STANDARD')).upper()
    if has_sizes and code not in {'FULL','HALF'}:raise ValueError('Choose Full or Half for this item.')
    if not has_sizes and code!='STANDARD':raise ValueError('This item has no Full/Half prices. Refresh the menu.')
    price=item['HalfPrice'] if code=='HALF' else item['Price']
    unit=item['Unit']
    if code!='STANDARD':
        if unit.startswith('1 '):unit=unit[2:]
        unit=(('Half ' if code=='HALF' else 'Full ')+unit)[:30]
    return dict(size=code,price=price,unit=unit)
