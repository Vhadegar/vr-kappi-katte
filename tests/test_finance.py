from decimal import Decimal
import pytest
from kk.finance import quantity


@pytest.mark.parametrize('value,unit,base,expected', [('150','g','kg','0.1500'),('1','kg','g','1000'),('750','ml','litre','0.75'),('1.5','litre','ml','1500'),('2','pcs','pcs','2')])
def test_stock_unit_conversion(value, unit, base, expected):
    assert quantity(value, unit, base) == Decimal(expected)


@pytest.mark.parametrize('value,unit,base', [('NaN','kg','kg'),('1','ml','kg'),('1.5','pcs','pcs'),('-1','kg','kg'),('0.00001','kg','kg')])
def test_invalid_stock_quantities(value, unit, base):
    with pytest.raises(ValueError):
        quantity(value, unit, base)
