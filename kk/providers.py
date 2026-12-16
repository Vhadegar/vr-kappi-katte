"""Fixed-origin HTTPS adapters. Secrets and OTPs are never returned or logged."""
import base64
import hashlib
import hmac
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

from fastapi import HTTPException


def json_request(url, method='GET', headers=None, data=None):
    payload = json.dumps(data).encode() if data is not None else None
    request = urllib.request.Request(url, data=payload, method=method,
        headers={'Content-Type': 'application/json', 'Accept': 'application/json', **(headers or {})})
    # No exception text from urllib: it can contain URLs with OTP query parameters.
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            result = json.loads(response.read(1048576))
        if not isinstance(result, dict):
            raise ValueError('Unexpected response')
        return result
    except (urllib.error.URLError, ValueError, TimeoutError, OSError):
        raise HTTPException(503, 'The service could not be reached. Please retry shortly.') from None


def send_otp(phone):
    query = urllib.parse.urlencode(dict(template_id=os.environ['VR_MSG91_TEMPLATE_ID'],
        mobile='91'+phone, otp_length=6, otp_expiry=5))
    result = json_request('https://control.msg91.com/api/v5/otp?'+query, 'POST',
                          {'authkey': os.environ['VR_MSG91_AUTH_KEY']}, {})
    if result.get('type') != 'success':
        raise HTTPException(503, 'Unable to send the SMS code. Please try later or contact the cafe.')


def verify_otp(phone, code):
    query = urllib.parse.urlencode(dict(mobile='91'+phone, otp=code))
    result = json_request('https://control.msg91.com/api/v5/otp/verify?'+query,
                          headers={'authkey': os.environ['VR_MSG91_AUTH_KEY']})
    return result.get('type') == 'success' and str(result.get('message', '')).strip().lower() in {
        'otp verified success', 'otp verified successfully'}


def razorpay(path, method='GET', data=None):
    if not re.fullmatch(r'(?:orders|payments)(?:/[A-Za-z0-9_]+)?(?:/payments)?', path):
        raise ValueError('Invalid gateway resource.')
    credentials = (os.environ['VR_RAZORPAY_KEY_ID']+':'+os.environ['VR_RAZORPAY_KEY_SECRET']).encode()
    return json_request('https://api.razorpay.com/v1/'+path, method,
        {'Authorization': 'Basic '+base64.b64encode(credentials).decode()}, data)


def valid_signature(secret, body, signature):
    if not secret or not isinstance(signature, str) or not re.fullmatch(r'[a-fA-F0-9]{64}', signature):
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.lower())


def captured_payment(payment, gateway_order, amount):
    """A checkout callback alone is never proof of a captured payment."""
    if (payment.get('status') != 'captured' or payment.get('captured') is not True or
        payment.get('order_id') != gateway_order or payment.get('currency') != 'INR' or
        type(payment.get('amount')) is not int or payment['amount'] != amount or
        payment.get('amount_refunded', 0) != 0 or not re.fullmatch(r'pay_[A-Za-z0-9]+', str(payment.get('id', '')))):
        raise HTTPException(409, 'Payment is not confirmed for this order. Refresh its status before paying again.')
    return payment
