import pytest
from kk.db import database_name


def test_database_defaults_to_separate_cafe(monkeypatch):
    monkeypatch.delenv('VR_DATABASE', raising=False)
    assert database_name() == 'VR_Kappi_Katte'


@pytest.mark.parametrize('name', ['KK_Dhaba', 'VR_Automobiles', 'master', 'VR_Kappi_Katte;DROP DATABASE x'])
def test_rejects_other_business_databases(monkeypatch, name):
    monkeypatch.setenv('VR_DATABASE', name)
    with pytest.raises(ValueError):
        database_name()


def test_allows_explicit_cafe_test_database(monkeypatch):
    monkeypatch.setenv('VR_DATABASE', 'VR_Kappi_Katte_Test_billing')
    assert database_name() == 'VR_Kappi_Katte_Test_billing'
