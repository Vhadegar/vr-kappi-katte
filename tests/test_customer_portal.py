import hashlib
import hmac
import json
from contextlib import contextmanager
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from kk import customer_auth, customer_api, online_orders, providers
from kk.api import app


@pytest.fixture
def configured(monkeypatch):
    for key, value in dict(VR_PUBLIC_ORIGIN='https://kaapikatte.vrenterprisesmdg.in', VR_COOKIE_SECURE='yes',
        VR_CUSTOMER_PORTAL_ENABLED='yes', VR_MSG91_AUTH_KEY='private-sms-key', VR_MSG91_TEMPLATE_ID='template',
        VR_ONLINE_ORDERING_ENABLED='yes', VR_RAZORPAY_MODE='test', VR_RAZORPAY_KEY_ID='rzp_test_example',
        VR_RAZORPAY_KEY_SECRET='private-payment-key', VR_RAZORPAY_WEBHOOK_SECRET='private-webhook-key',
        VR_SHOP_ADDRESS='Test pickup location', VR_SHOP_PHONE='9876543210',
        VR_DATABASE='VR_Kappi_Katte_Test_Portal', VR_ONLINE_PACKING_CHARGE='2.00').items():
        monkeypatch.setenv(key, value)


def test_public_qr_encodes_only_the_portal_and_setup_fails_closed(monkeypatch):
    monkeypatch.setenv('VR_PUBLIC_ORIGIN', 'https://kaapikatte.vrenterprisesmdg.in')
    monkeypatch.setenv('VR_CUSTOMER_PORTAL_ENABLED', 'no')
    client = TestClient(app)
    response = client.get('/customer/qr.svg')
    assert response.status_code == 200 and 'svg' in response.headers['content-type']
    assert b'<svg' in response.content or b'<svg:svg' in response.content
    assert customer_auth.portal_url() == 'https://kaapikatte.vrenterprisesmdg.in/customer'
    for path in ['/customer', '/customer/app.js', '/customer/style.css']:
        assert client.get(path).status_code == 200
    assert not client.get('/api/customer/config').json()['enabled']
    r = client.post('/api/customer/otp/send', json={'phone': '9876543210'}, headers={'X-Kaapi-Customer': '1'})
    assert r.status_code == 503 and 'challenge_id' not in r.text


def test_config_never_returns_secrets_and_test_payments_are_restricted_to_test_database(configured, monkeypatch):
    settings = customer_auth.config()
    assert settings['enabled'] and settings['ordering_enabled']
    assert 'private-' not in json.dumps(settings)
    monkeypatch.setenv('VR_DATABASE', 'VR_Kappi_Katte')
    assert not customer_auth.config()['ordering_enabled']
    monkeypatch.setenv('VR_RAZORPAY_MODE', 'live')
    monkeypatch.setenv('VR_RAZORPAY_KEY_ID', 'rzp_live_example')
    assert customer_auth.config()['ordering_enabled']
    monkeypatch.setenv('VR_COOKIE_SECURE', 'no')
    assert not customer_auth.config()['enabled']


@pytest.mark.parametrize('origin', ['http://shop.test', 'https://shop.test/path', 'https://user:password@shop.test', 'https://shop.test?phone=1'])
def test_qr_rejects_non_https_or_personalised_origin(monkeypatch, origin):
    monkeypatch.setenv('VR_PUBLIC_ORIGIN', origin)
    assert customer_auth.portal_url() == ''
    assert TestClient(app).get('/customer/qr.svg').status_code == 503


def test_customer_session_cookie_is_distinct_secure_and_not_a_staff_login(configured, monkeypatch):
    monkeypatch.setattr(customer_auth, 'verify_code', lambda *args: 'opaque-customer-token')
    client = TestClient(app, base_url='https://kaapikatte.vrenterprisesmdg.in')
    response = client.post('/api/customer/otp/verify', json={'challenge_id': str(uuid4()), 'code': '123456'}, headers={'X-Kaapi-Customer': '1'})
    assert response.status_code == 200 and response.json() == {'ok': True}
    cookie = response.headers['set-cookie'].lower()
    assert 'kaapi_customer_session=' in cookie and 'httponly' in cookie and 'secure' in cookie and 'samesite=strict' in cookie
    assert 'kk_session=' not in cookie and 'opaque-customer-token' not in response.text
    assert client.get('/api/state').status_code == 401


def test_customer_writes_require_origin_and_customer_csrf_header(configured, monkeypatch):
    monkeypatch.setattr(customer_auth, 'send_code', lambda *args: {'ok': True})
    client = TestClient(app, base_url='https://kaapikatte.vrenterprisesmdg.in')
    assert client.post('/api/customer/otp/send', json={'phone': '9876543210'}).status_code == 403
    assert client.post('/api/customer/otp/send', json={}, headers={'X-KK-POS': '1'}).status_code == 403
    assert client.post('/api/customer/otp/send', json={}, headers={'X-Kaapi-Customer': '1', 'Origin': 'https://elsewhere.test'}).status_code == 403
    assert client.post('/api/customer/otp/send', json={}, headers={'X-Kaapi-Customer': '1'}).status_code == 200


def test_failed_otp_attempt_is_committed_before_unauthorised_response(configured, monkeypatch):
    state = {'attempts': 0, 'commits': 0}
    class C:
        def execute(self, sql, *args):
            assert 'Attempts=Attempts+1' in sql
            state['attempts'] += 1
    @contextmanager
    def connection():
        yield C()
        state['commits'] += 1
    monkeypatch.setattr(customer_auth, 'connect', connection)
    monkeypatch.setattr(customer_auth, 'lock_restaurant', lambda *args: None)
    monkeypatch.setattr(customer_auth, 'one', lambda *args: dict(Alive=1, Sent=1, Consumed=0, Attempts=0, Phone='9876543210'))
    monkeypatch.setattr(providers, 'verify_otp', lambda *args: False)
    with pytest.raises(HTTPException) as exc:
        customer_auth.verify_code(str(uuid4()), '000000')
    assert exc.value.status_code == 401
    assert state == {'attempts': 1, 'commits': 1}


def test_consumed_otp_is_rejected_without_rechecking_provider(configured, monkeypatch):
    @contextmanager
    def connection():
        yield None
    monkeypatch.setattr(customer_auth, 'connect', connection)
    monkeypatch.setattr(customer_auth, 'lock_restaurant', lambda *args: None)
    monkeypatch.setattr(customer_auth, 'one', lambda *args: dict(Alive=1, Sent=1, Consumed=1, Attempts=1))
    monkeypatch.setattr(providers, 'verify_otp', lambda *args: pytest.fail('Consumed challenge reached provider'))
    with pytest.raises(HTTPException):
        customer_auth.verify_code(str(uuid4()), '123456')


def test_sms_rate_limit_prevents_provider_call(configured, monkeypatch):
    @contextmanager
    def connection():
        yield None
    monkeypatch.setattr(customer_auth, 'connect', connection)
    monkeypatch.setattr(customer_auth, 'lock_restaurant', lambda *args: None)
    monkeypatch.setattr(customer_auth, 'one', lambda *args: dict(recent=1, phone_count=1, ip_count=1, day_count=1))
    monkeypatch.setattr(providers, 'send_otp', lambda *args: pytest.fail('Rate-limited SMS was sent'))
    with pytest.raises(HTTPException) as exc:
        customer_auth.send_code('+91 98765 43210', '127.0.0.1')
    assert exc.value.status_code == 429


def test_msg91_type_error_and_already_verified_response_do_not_authenticate(monkeypatch):
    monkeypatch.setenv('VR_MSG91_AUTH_KEY', 'secret')
    for response in [{'type': 'error', 'message': 'OTP not match'}, {'type': 'success', 'message': 'already verified'}]:
        monkeypatch.setattr(providers, 'json_request', lambda *args, **kwargs: response)
        assert not providers.verify_otp('9876543210', '123456')
    monkeypatch.setattr(providers, 'json_request', lambda *args, **kwargs: {'type': 'success', 'message': 'OTP verified success'})
    assert providers.verify_otp('9876543210', '123456')


def test_server_cart_ignores_submitted_price_and_rounds_tax_per_line(configured, monkeypatch):
    monkeypatch.setattr(online_orders, 'one', lambda *args: dict(Name='Filter Coffee', Unit='cup', CategoryCode='BEVERAGES', Price=Decimal('25.00'), TaxRate=Decimal('5.00')))
    q = online_orders.quote_cart(None, {'RestaurantId': 1, 'Phone': '9876543210'},
        {'name': 'Customer', 'items': [{'id': 1, 'qty': 2, 'price': 1}], 'total': 1})
    assert q['subtotal'] == 5000 and q['tax'] == 250 and q['packing'] == 200 and q['total'] == 5450
    assert q['items'][0]['price'] == 2500


@pytest.mark.parametrize('items', [[], [{'id': 1, 'qty': -1}], [{'id': 1, 'qty': True}], [{'id': 1, 'qty': '1.5'}], [{'id': 1, 'qty': 21}], [{'id': 1, 'qty': 20}, {'id': 1, 'qty': 1}]])
def test_invalid_online_cart_quantities_are_rejected(items):
    with pytest.raises(ValueError):
        online_orders.quote_cart(None, {'RestaurantId': 1, 'Phone': '9876543210'}, {'name': 'Customer', 'items': items})


def payment(**changes):
    return dict(id='pay_test1', order_id='order_test1', amount=2500, currency='INR', status='captured', captured=True, amount_refunded=0, **changes)


@pytest.mark.parametrize('changes', [{'status': 'authorized'}, {'captured': False}, {'amount': 1}, {'amount': '2500'}, {'currency': 'USD'}, {'order_id': 'order_elsewhere'}, {'amount_refunded': 100}])
def test_only_exact_captured_unrefunded_payment_can_confirm_order(changes):
    p = payment()
    p.update(changes)
    with pytest.raises(HTTPException):
        providers.captured_payment(p, 'order_test1', 2500)
    assert providers.captured_payment(payment(), 'order_test1', 2500)['id'] == 'pay_test1'


def test_checkout_is_bound_to_verified_customer_before_gateway_access(monkeypatch):
    @contextmanager
    def connection():
        yield None
    monkeypatch.setattr(online_orders, 'connect', connection)
    monkeypatch.setattr(online_orders, 'one', lambda *args: dict(RestaurantId=1, CustomerId=20))
    monkeypatch.setattr(providers, 'razorpay', lambda *args: pytest.fail('Another customer checkout reached gateway'))
    with pytest.raises(HTTPException) as exc:
        online_orders.reconcile(str(uuid4()), {'RestaurantId': 1, 'CustomerId': 21})
    assert exc.value.status_code == 404


def test_raw_webhook_signature_is_required_even_without_browser_csrf(monkeypatch):
    monkeypatch.setenv('VR_RAZORPAY_WEBHOOK_SECRET', 'webhook-secret')
    body = b'{"event":"payment.failed"}'
    sig = hmac.new(b'webhook-secret', body, hashlib.sha256).hexdigest()
    client = TestClient(app)
    assert client.post('/api/customer/payments/webhook', content=body).status_code == 400
    assert client.post('/api/customer/payments/webhook', content=body, headers={'X-Razorpay-Signature': sig}).json() == {'ignored': True}
    assert client.post('/api/customer/payments/webhook', content=body+b' ', headers={'X-Razorpay-Signature': sig}).status_code == 400


def test_customer_rewards_are_not_available_anonymously(configured):
    client = TestClient(app)
    for path in ['/api/customer/me', '/api/customer/rewards', '/api/customer/checkouts', '/api/customer/menu']:
        assert client.get(path).status_code == 401
    assert client.get('/api/online-orders').status_code == 401


def test_live_payments_cannot_run_against_disposable_test_database(configured, monkeypatch):
    monkeypatch.setenv('VR_RAZORPAY_MODE','live')
    monkeypatch.setenv('VR_RAZORPAY_KEY_ID','rzp_live_example')
    assert not customer_auth.config()['ordering_enabled']


def test_invalid_checkout_signature_never_calls_payment_provider(monkeypatch):
    @contextmanager
    def connection():
        yield None
    monkeypatch.setattr(online_orders,'connect',connection)
    monkeypatch.setattr(online_orders,'get_checkout',lambda *args:{'PaymentStatus':'PENDING','GatewayOrderId':'order_right'})
    monkeypatch.setattr(providers,'razorpay',lambda *args:pytest.fail('Invalid callback reached gateway'))
    with pytest.raises(HTTPException) as exc:
        online_orders.reconcile(str(uuid4()),{'CustomerId':1},'pay_wrong','0'*64,'order_wrong')
    assert exc.value.status_code==400
