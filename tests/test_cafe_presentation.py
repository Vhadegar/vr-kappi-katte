from fastapi.testclient import TestClient
import pytest
from kk.api import app
from kk.menu_import import validate_row


def test_cafe_navigation_and_unicode():
    response = TestClient(app).get('/')
    assert response.status_code == 200
    text = response.content.decode('utf-8')
    assert 'ಕಾಫಿ ಕಟ್ಟೆ' in text and 'Kaapi Katte' in text
    assert 'data-view="tables"' not in text
    assert '<option>Alcohol</option>' not in text
    assert '<option>Non-veg</option>' not in text
    assert 'â' not in text and 'Â' not in text


@pytest.mark.parametrize('category', ['Alcohol', 'Non-veg'])
def test_reject_non_vegetarian_menu_import(category):
    with pytest.raises(ValueError, match='Veg, Egg or Beverages'):
        validate_row(dict(name='Test', category=category, price='20'))


def test_shop_logo_is_served_and_used_on_login_and_counter():
    client = TestClient(app)
    response = client.get('/icons/shop-logo.png')
    assert response.status_code == 200
    assert response.content.startswith(bytes.fromhex('89504e470d0a1a0a'))
    assert client.get('/').text.count('src="/icons/shop-logo.png"') == 2
