import pytest
from kk import order_numbers


def test_finalised_order_gets_next_successful_number_once(monkeypatch):
    saved = {'number': None}
    locks = []
    class Connection:
        def execute(self, sql, *p):
            assert 'UPDATE dbo.Orders SET SuccessfulNumber' in sql
            saved['number'] = p[0]
    def query(c, sql, *p):
        return {'n': 11} if 'MAX(SuccessfulNumber)' in sql else {'SuccessfulNumber': saved['number'], 'Status': 'PAID'}
    monkeypatch.setattr(order_numbers, 'one', query)
    monkeypatch.setattr(order_numbers, 'lock_restaurant', lambda *args: locks.append(True))
    c, user = Connection(), {'RestaurantId': 1}
    assert order_numbers.assign_successful_number(c, user, 99) == 11
    assert order_numbers.assign_successful_number(c, user, 99) == 11
    assert saved['number'] == 11 and len(locks) == 2


@pytest.mark.parametrize('status', ['OPEN', 'CANCELLED'])
def test_open_and_cancelled_orders_never_consume_a_successful_number(monkeypatch, status):
    monkeypatch.setattr(order_numbers, 'lock_restaurant', lambda *args: None)
    monkeypatch.setattr(order_numbers, 'one', lambda *args: {'SuccessfulNumber': None, 'Status': status})
    with pytest.raises(ValueError, match='Only a finalised bill'):
        order_numbers.assign_successful_number(None, {'RestaurantId': 1}, 2)
