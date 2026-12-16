import pytest
from kk.security import hash_password, verify_password
from kk.service import amount


def test_password_hashes_are_salted_and_verified():
    first = hash_password('a-long-test-password')
    assert first != hash_password('a-long-test-password')
    assert verify_password('a-long-test-password', first)
    assert not verify_password('wrong-password', first)
    assert not verify_password('a-long-test-password', 'not-a-hash')


@pytest.mark.parametrize('value', ['NaN', 'Infinity', '-1', '1.001', '10000001'])
def test_invalid_money_rejected(value):
    with pytest.raises(ValueError):
        amount(value)
