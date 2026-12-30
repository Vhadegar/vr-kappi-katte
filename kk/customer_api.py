"""Public customer pages, private customer data and authenticated staff pickup queue."""
import io
import json
import os
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool
from kk import customer_auth, customer_orders, loyalty, online_orders, providers, security, service
from kk.db import ROOT, connect, one, rows

router = APIRouter()


def current_customer(request: Request):
    return customer_auth.linked_customer(request.cookies.get(customer_auth.COOKIE))


def current_staff(request: Request):
    return security.get_user(request.cookies.get('kk_session'))


def current_google(request: Request):
    return customer_auth.customer_session(request.cookies.get(customer_auth.COOKIE))


GoogleCustomer = Annotated[dict, Depends(current_google)]
Customer = Annotated[dict, Depends(current_customer)]
Staff = Annotated[dict, Depends(current_staff)]


@router.get('/customer')
@router.get('/customer/')
def customer_page():
    return FileResponse(ROOT / 'static' / 'customer.html', media_type='text/html')


@router.get('/customer/app.js')
def customer_script():
    return FileResponse(ROOT / 'static' / 'customer.js', media_type='text/javascript')


@router.get('/customer/style.css')
def customer_style():
    return FileResponse(ROOT / 'static' / 'customer.css', media_type='text/css')


@router.get('/customer/qr.svg')
def customer_qr():
    url = customer_auth.portal_url()
    if not url:
        raise HTTPException(503, 'Configure the cafe HTTPS origin before printing its customer QR code.')
    import qrcode
    from qrcode.image.svg import SvgPathFillImage
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=4)
    qr.add_data(url)
    qr.make(fit=True)
    output = io.BytesIO()
    qr.make_image(image_factory=SvgPathFillImage).save(output)
    return Response(output.getvalue(), media_type='image/svg+xml')


@router.get('/api/customer/config')
def public_config():
    return customer_auth.config()


@router.post('/api/customer/otp/send')
@router.post('/api/customer/otp/verify')
def retired_sms_login():
    raise HTTPException(410, 'SMS login was replaced by Google sign-in. Refresh the customer page.')


@router.post('/api/customer/google/start')
def google_start(request: Request, response: Response):
    nonce=customer_auth.start_google(request.client.host if request.client else 'unknown',request.cookies.get(customer_auth.NONCE_COOKIE))
    response.set_cookie(customer_auth.NONCE_COOKIE,nonce,max_age=600,httponly=True,secure=True,samesite='strict',path='/')
    return {'nonce':nonce,'client_id':customer_auth.config()['google_client_id']}


@router.post('/api/customer/google/login')
def google_login(payload: dict,request: Request,response: Response):
    token=customer_auth.google_login(payload.get('credential'),request.cookies.get(customer_auth.NONCE_COOKIE))
    response.set_cookie(customer_auth.COOKIE,token,max_age=7*86400,httponly=True,secure=True,samesite='strict',path='/')
    response.delete_cookie(customer_auth.NONCE_COOKIE,path='/')
    return {'ok':True}


@router.post('/api/customer/link-code')
def customer_link_code(customer: GoogleCustomer):
    from kk import customer_links
    with connect() as c:return customer_links.issue_code(c,customer)


@router.post('/api/customer/logout')
def customer_logout(request: Request, response: Response):
    customer_auth.logout(request.cookies.get(customer_auth.COOKIE))
    response.delete_cookie(customer_auth.COOKIE, path='/')
    return {'ok': True}


@router.get('/api/customer/me')
def customer_me(customer: GoogleCustomer):
    return {'name':customer['Name'],'phone':customer['Phone'],'email':customer['Email'],'linked':customer['CustomerId'] is not None}


@router.get('/api/customer/menu')
def customer_menu(customer: GoogleCustomer):
    with connect() as c:
        menu = rows(c, "SELECT MenuItemId AS id,Name AS name,Unit AS unit,Price AS price,HalfPrice AS half_price,TaxRate AS tax,CategoryCode AS category FROM dbo.MenuItems WHERE RestaurantId=? AND IsAvailable=1 AND Price>0 AND CategoryCode IN ('VEG','EGG','BEVERAGES') ORDER BY CategoryCode,Name", customer['RestaurantId'])
    return {'items': [dict(m, price=service.cents(m['price']),half_price=service.cents(m['half_price']) if m['half_price'] is not None else None) for m in menu]}


@router.get('/api/customer/rewards')
def customer_rewards(customer: Customer):
    with connect() as c:
        book = loyalty.customer_book(c, customer, customer['Phone'])
        if not book['customer'] or book['customer']['id'] != customer['CustomerId']:
            raise HTTPException(409, 'Please ask the cafe to review your saved customer record.')
        active = [o for o in loyalty.offer_list(c, customer)['offers'] if o['enabled'] and o['starts_on'] <= book['today'] <= o['ends_on']]
        names={m['id']:m['name'] for m in rows(c,'SELECT MenuItemId AS id,Name AS name FROM dbo.MenuItems WHERE RestaurantId=?',customer['RestaurantId'])}
        for offer in active:
            offer['item_names']=[names.get(mid,'Selected menu item') for mid in offer['item_ids']]
        for reward in book['coupons']+active:
            reward['reward_item_name']=names.get(reward.get('reward_item_id'),'')
        return {'history':book['history'],'progress': book['progress'], 'coupons': book['coupons'], 'offers': active, 'today': book['today']}


@router.post('/api/customer/checkout')
def customer_checkout(payload: dict, customer: Customer):
    return online_orders.create_checkout(customer, payload)


@router.get('/api/customer/checkouts')
def customer_checkouts(customer: Customer):
    with connect() as c:
        return {'orders': online_orders.customer_orders(customer),'requests':customer_orders.requests(c,customer,True),'bills':customer_orders.bills(c,customer)}


@router.post('/api/customer/checkouts/{cid}/verify')
def customer_verify_payment(cid: str, payload: dict, customer: Customer):
    return online_orders.reconcile(cid, customer, payload.get('razorpay_payment_id'),
        payload.get('razorpay_signature'), payload.get('razorpay_order_id'))


@router.post('/api/customer/checkouts/{cid}/refresh')
def customer_refresh_payment(cid: str, customer: Customer):
    return online_orders.reconcile(cid, customer)


def process_webhook(body, signature):
    if not providers.valid_signature(os.getenv('VR_RAZORPAY_WEBHOOK_SECRET', ''), body, signature):
        raise HTTPException(400, 'Invalid webhook signature.')
    try:
        event = json.loads(body)
        if not isinstance(event,dict):
            raise ValueError('Invalid event')
        if event.get('event') != 'payment.captured':
            return {'ignored': True}
        entity = event['payload']['payment']['entity']
        payment_id, gateway_order = entity['id'], entity['order_id']
    except (ValueError, KeyError, TypeError):
        raise HTTPException(400, 'Invalid webhook payload.') from None
    with connect() as c:
        checkout = one(c, 'SELECT CheckoutId FROM dbo.OnlineCheckouts WHERE GatewayOrderId=?', gateway_order)
    if not checkout:
        return {'ignored': True}
    # Fetch authoritative payment data. Webhook retries and checkout callbacks
    # converge on the same unique checkout/payment and atomic bill import.
    payment = providers.razorpay('payments/'+str(payment_id))
    online_orders.record_capture(str(checkout['CheckoutId']), payment)
    online_orders.import_capture(str(checkout['CheckoutId']))
    return {'ok': True}


@router.post('/api/customer/payments/webhook')
async def customer_payment_webhook(request: Request):
    body = await request.body()
    if len(body) > 262144:
        raise HTTPException(413, 'Webhook too large.')
    return await run_in_threadpool(process_webhook, body, request.headers.get('x-razorpay-signature', ''))


@router.get('/online-orders.js')
def online_orders_script():
    return FileResponse(ROOT / 'static' / 'online-orders.js', media_type='text/javascript')


@router.get('/api/online-orders')
def staff_online_orders(user: Staff):
    with connect() as c:
        return {'orders': online_orders.staff_orders(c, user),'requests':customer_orders.requests(c,user), 'config': customer_auth.config()}


@router.post('/api/online-orders/{cid}/status')
def staff_pickup(cid: str, payload: dict, user: Staff):
    with connect() as c:
        online_orders.set_pickup(c, user, cid, payload)
        return {'orders': online_orders.staff_orders(c, user),'requests':customer_orders.requests(c,user), 'config': customer_auth.config()}


@router.post('/api/online-orders/{cid}/refresh')
def staff_reconcile(cid: str, user: Staff):
    with connect() as c:
        row = online_orders.get_checkout(c, cid)
        if row['RestaurantId'] != user['RestaurantId']:
            raise HTTPException(404, 'Checkout not found.')
    online_orders.reconcile(cid)
    with connect() as c:
        return {'orders': online_orders.staff_orders(c, user),'requests':customer_orders.requests(c,user), 'config': customer_auth.config()}


@router.post('/api/online-orders/{cid}/approve-expired')
def staff_approve_expired(cid: str, payload: dict, user: Staff):
    security.require_role(user,'OWNER','ADMIN')
    from kk.finance import begin_request
    with connect() as c:
        service.lock_restaurant(c,user)
        row=online_orders.get_checkout(c,cid)
        if row['RestaurantId']!=user['RestaurantId']:
            raise HTTPException(404,'Checkout not found.')
        if begin_request(c,user,{**payload,'operation':'approve_expired_checkout','checkout_id':cid}):
            if row['PaymentStatus']!='CAPTURED' or row['GatewayPaymentCreatedAt']<=row['ExpiresAt']:
                raise HTTPException(409,'This checkout does not require expired-quote approval.')
            c.execute('UPDATE dbo.OnlineCheckouts SET HonorExpired=1 WHERE CheckoutId=?',online_orders.checkout_id(cid))
            service.audit(c,user,'HONOR_EXPIRED_QUOTE','ONLINE_CHECKOUT',detail={'checkout_id':cid,'amount':row['Amount']})
    online_orders.reconcile(cid)
    with connect() as c:
        return {'orders': online_orders.staff_orders(c,user),'requests':customer_orders.requests(c,user),'config':customer_auth.config()}


@router.get('/api/online-orders/{cid}/bill')
def staff_online_bill(cid: str, user: Staff):
    with connect() as c:
        row = online_orders.get_checkout(c, cid)
        if row['RestaurantId'] != user['RestaurantId'] or not row['OrderId']:
            raise HTTPException(404, 'Bill not found.')
        return service.order(c, row['OrderId'], user)


@router.post('/api/online-orders/{cid}/kitchen')
def staff_online_kitchen(cid: str, user: Staff):
    with connect() as c:
        return online_orders.kitchen_ticket(c, user, cid)


@router.post('/api/customer-links/preview')
def preview_customer_link(payload: dict,user: Staff):
    from kk import customer_links
    with connect() as c:return customer_links.preview(c,user,payload)


@router.post('/api/customer-links/link')
def staff_link_customer(payload: dict,user: Staff):
    from kk import customer_links
    with connect() as c:return customer_links.link(c,user,payload)


@router.get('/api/customer-links')
def staff_lookup_customer_link(user: Staff,phone: str=''):
    from kk import customer_links
    with connect() as c:return {'account':customer_links.lookup(c,user,phone)}


@router.post('/api/customer-links/unlink')
def staff_unlink_customer(payload: dict,user: Staff):
    from kk import customer_links
    with connect() as c:return customer_links.unlink(c,user,payload)


@router.get('/customer-links.js')
def customer_links_script():
    return FileResponse(ROOT/'static'/'customer-links.js',media_type='text/javascript')


@router.get('/customer/privacy')
def customer_privacy():
    return FileResponse(ROOT/'static'/'customer-privacy.html',media_type='text/html')


@router.post('/api/customer/order-requests')
def submit_counter_order(payload: dict,customer: Customer):
    return customer_orders.submit(customer,payload)


@router.post('/api/customer-order-requests/{rid}/review')
def review_counter_order(rid: str,payload: dict,user: Staff):
    with connect() as c:return customer_orders.review(c,user,rid,payload)


@router.get('/stamp-card.js')
def stamp_card_script():
    return FileResponse(ROOT/'static'/'stamp-card.js',media_type='text/javascript')


@router.get('/stamp-card.css')
def stamp_card_style():
    return FileResponse(ROOT/'static'/'stamp-card.css',media_type='text/css')


@router.get('/api/customer/order-offers')
def customer_order_offers(customer: Customer):
    return customer_rewards(customer)
