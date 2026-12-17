from contextlib import contextmanager
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from kk import customer_auth, customer_links, providers
from kk.api import app
from test_customer_portal import configured


@pytest.mark.parametrize('fault',[None,'signature','expired','audience','nonce'])
def test_real_google_sdk_verifies_signed_tokens(configured,monkeypatch,fault):
    import json,time
    from datetime import datetime,timedelta,timezone
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes,serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    from google.auth import jwt,crypt
    from google.auth.transport import requests
    key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'test-google-key')])
    now=datetime.now(timezone.utc)
    cert=x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1).not_valid_before(now-timedelta(days=1)).not_valid_after(now+timedelta(days=1)).sign(key,hashes.SHA256())
    class Response:
        status=200
        data=json.dumps({'test-key':cert.public_bytes(serialization.Encoding.PEM).decode()}).encode()
    monkeypatch.setattr(requests.Request,'__call__',lambda *args,**kwargs:Response())
    if fault=='signature':key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    private=key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption())
    payload={**claims(), 'iat':int(time.time())-120,'exp':int(time.time())+300}
    if fault=='expired':payload['exp']=int(time.time())-60
    if fault=='audience':payload['aud']='other-client'
    if fault=='nonce':payload['nonce']='wrong-nonce'
    token=jwt.encode(crypt.RSASigner.from_string(private,key_id='test-key'),payload).decode()
    if fault:
        with pytest.raises(HTTPException) as e:customer_auth.verify_google_credential(token,'test-nonce')
        assert e.value.status_code==401
    else:
        assert customer_auth.verify_google_credential(token,'test-nonce')['sub']=='stable-google-subject'


def claims(nonce='test-nonce', **changes):
    return {**dict(iss='https://accounts.google.com',aud='123-example.apps.googleusercontent.com',
        sub='stable-google-subject',email='customer@example.test',email_verified=True,name='Customer',nonce=nonce),**changes}


@pytest.mark.parametrize('changes',[{'iss':'https://evil.test'},{'aud':'another-client'},
    {'email_verified':False},{'nonce':'wrong-nonce'},{'sub':''},{'sub':42},{'email':''}])
def test_google_identity_requires_right_issuer_audience_verified_email_and_nonce(configured,changes):
    with pytest.raises(HTTPException) as e:customer_auth.validate_google_claims(claims(**changes),'test-nonce')
    assert e.value.status_code==401


def test_subject_is_the_identity_even_when_email_changes(configured):
    a=customer_auth.validate_google_claims(claims(),'test-nonce')
    b=customer_auth.validate_google_claims(claims(email='renamed@example.test'),'test-nonce')
    assert a['sub']==b['sub'] and a['email']!=b['email']


def test_used_google_nonce_is_rejected_before_token_verification(configured,monkeypatch):
    @contextmanager
    def connection():yield None
    monkeypatch.setattr(customer_auth,'connect',connection)
    monkeypatch.setattr(customer_auth,'lock_restaurant',lambda *args:None)
    monkeypatch.setattr(customer_auth,'_nonce',lambda *args:dict(Alive=1,Consumed=1,Attempts=1))
    monkeypatch.setattr(customer_auth,'verify_google_credential',lambda *args:pytest.fail('Replay verified'))
    with pytest.raises(HTTPException):customer_auth.google_login('fake.token.value','n'*32)


def test_invalid_google_token_still_consumes_a_committed_attempt(configured,monkeypatch):
    state={'attempts':0,'commits':0}
    class C:
        def execute(self,*args):state['attempts']+=1
    @contextmanager
    def connection():
        yield C()
        state['commits']+=1
    monkeypatch.setattr(customer_auth,'connect',connection)
    monkeypatch.setattr(customer_auth,'lock_restaurant',lambda *args:None)
    monkeypatch.setattr(customer_auth,'_nonce',lambda *args:dict(Alive=1,Consumed=0,Attempts=0))
    def invalid(*args):raise HTTPException(401,'Invalid credential')
    monkeypatch.setattr(customer_auth,'verify_google_credential',invalid)
    with pytest.raises(HTTPException):customer_auth.google_login('fake.token.value','n'*32)
    assert state=={'attempts':1,'commits':1}


def test_unlinked_google_signin_cannot_access_mobile_rewards_or_checkout(configured,monkeypatch):
    monkeypatch.setattr(customer_auth,'customer_session',lambda token:dict(CustomerId=None,Name='Google customer',Phone='',Email='person@example.test',RestaurantId=1,GoogleAccountId=4))
    client=TestClient(app,base_url='https://kaapikatte.vrenterprisesmdg.in',headers={'X-Kaapi-Customer':'1'})
    assert client.get('/api/customer/me').json()['linked'] is False
    for path in ['/api/customer/rewards','/api/customer/checkouts']:
        assert client.get(path).status_code==403
    assert client.post('/api/customer/checkout',json={'phone':'9876543210'}).status_code==403
    assert client.get('/api/customer-links?phone=9876543210').status_code==401


def test_sms_endpoints_are_retired_and_sms_credentials_do_not_enable_login(monkeypatch):
    monkeypatch.setenv('VR_CUSTOMER_PORTAL_ENABLED','yes')
    monkeypatch.setenv('VR_COOKIE_SECURE','yes')
    monkeypatch.setenv('VR_PUBLIC_ORIGIN','https://kaapi.test')
    monkeypatch.setenv('VR_MSG91_AUTH_KEY','old-sms-secret')
    monkeypatch.delenv('VR_GOOGLE_CLIENT_ID',raising=False)
    assert not customer_auth.config()['enabled']
    c=TestClient(app,headers={'X-Kaapi-Customer':'1'})
    assert c.post('/api/customer/otp/send',json={'phone':'9876543210'}).status_code==410
    assert c.post('/api/customer/otp/verify',json={'code':'123456'}).status_code==410
    assert not hasattr(providers,'send_otp') and not hasattr(providers,'verify_otp')


def test_staff_link_reuses_customer_id_without_rewriting_loyalty(monkeypatch):
    writes=[]
    class C:
        def execute(self,sql,*params):writes.append((sql,params))
    monkeypatch.setattr(customer_links,'lock_restaurant',lambda *args:None)
    monkeypatch.setattr(customer_links,'begin_request',lambda *args:True)
    monkeypatch.setattr(customer_links,'resolve',lambda *args:({'GoogleAccountId':8,'CodeHash':'hash'}, {'CustomerId':42}, '9876543210'))
    monkeypatch.setattr(customer_links,'audit',lambda *args:None)
    assert customer_links.link(C(),{'RestaurantId':1,'UserId':3},{'confirmed_mobile':True})=={'ok':True}
    assert writes[0][1][0]==42
    assert len(writes)==2
    assert all('Loyalty' not in sql and 'INSERT dbo.Customers' not in sql for sql,_ in writes)


def test_staff_link_requires_explicit_in_person_confirmation(monkeypatch):
    monkeypatch.setattr(customer_links,'lock_restaurant',lambda *args:None)
    with pytest.raises(ValueError,match='in person'):customer_links.link(None,{}, {'confirmed_mobile':False})


def test_mobile_already_bound_to_another_google_account_cannot_be_claimed(monkeypatch):
    def query(c,sql,*args):
        return {'Valid':1,'CustomerId':None,'GoogleAccountId':8} if 'CustomerLinkCodes' in sql else {'GoogleAccountId':9}
    monkeypatch.setattr(customer_links,'one',query)
    monkeypatch.setattr(customer_links,'rows',lambda *args:[{'CustomerId':42}])
    with pytest.raises(HTTPException) as e:customer_links.resolve(None,{'RestaurantId':1},{'code':'ABCD-EFGH','phone':'9876543210'})
    assert e.value.status_code==409


def test_staff_cannot_unlink_customer_account():
    with pytest.raises(HTTPException) as e:customer_links.unlink(None,{'RoleCode':'STAFF'}, {})
    assert e.value.status_code==403


@pytest.mark.parametrize('code',['123','AAAA-OOOO','1111-0000','<script>'])
def test_linking_codes_are_not_guessable_mobile_or_unvalidated_text(code):
    with pytest.raises(ValueError):customer_links.normal_code(code)


def test_google_page_has_no_sms_form_and_allows_google_popup_headers():
    c=TestClient(app)
    r=c.get('/customer')
    assert 'googleButton' in r.text and 'phoneForm' not in r.text and 'Send SMS' not in r.text
    assert r.headers['cross-origin-opener-policy']=='same-origin-allow-popups'
    assert r.headers['referrer-policy']=='strict-origin-when-cross-origin'
