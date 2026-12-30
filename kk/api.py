import logging
import os
from typing import Annotated

import pyodbc
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from kk.db import ROOT, connect, one, rows
from kk import security, service, finance, receivables, menu_import

app = FastAPI(title='Kaapi Katte POS', docs_url=None, redoc_url=None, openapi_url=None)
log = logging.getLogger('kk')


@app.middleware('http')
async def request_security(request: Request, call_next):
    if request.method not in {'GET', 'HEAD', 'OPTIONS'}:
        origin = request.headers.get('origin')
        allowed = os.getenv('VR_PUBLIC_ORIGIN', '').rstrip('/') or str(request.base_url).rstrip('/')
        webhook=request.url.path=='/api/customer/payments/webhook'
        header='x-kaapi-customer' if request.url.path.startswith('/api/customer/') else 'x-kk-pos'
        if not webhook and (request.headers.get(header) != '1' or (origin and origin.rstrip('/') != allowed)):
            return JSONResponse({'error': 'Invalid request origin.'}, status_code=403)
        try:
            limit=menu_import.MAX_BYTES if request.url.path=='/api/menu-import/preview' else (512*1024 if request.url.path=='/api/menu-import/commit' else (262144 if webhook else 65536))
            if int(request.headers.get('content-length', '0')) > limit:
                return JSONResponse({'error': 'Request too large.'}, status_code=413)
        except ValueError:
            return JSONResponse({'error': 'Invalid request.'}, status_code=400)
    result = await call_next(request)
    result.headers['Cache-Control'] = 'public, max-age=604800, immutable' if request.url.path.startswith('/menu-images/') and result.status_code==200 else 'no-store'
    result.headers['X-Content-Type-Options'] = 'nosniff'
    result.headers['X-Frame-Options'] = 'DENY'
    result.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin' if request.url.path.startswith('/customer') else 'no-referrer'
    if request.url.path.startswith('/customer'):result.headers['Cross-Origin-Opener-Policy']='same-origin-allow-popups'
    return result


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return JSONResponse({'error': exc.detail}, status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse({'error': 'Check the required fields and their lengths.'}, status_code=422)


@app.exception_handler(ValueError)
@app.exception_handler(KeyError)
@app.exception_handler(TypeError)
@app.exception_handler(ArithmeticError)
async def invalid_value(request, exc):
    return JSONResponse({'error': str(exc) if isinstance(exc, ValueError) else 'Check the submitted values.'}, status_code=400)


@app.exception_handler(pyodbc.Error)
async def database_error(request, exc):
    log.exception('SQL Server request failed')
    # SQL details stay on the server. Uniqueness races and stale payments can be retried after refresh.
    return JSONResponse({'error': 'Database request failed. Refresh and retry; check the server window if it persists.'}, status_code=409 if isinstance(exc, pyodbc.IntegrityError) else 503)


class Credentials(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=128)


def current_user(request: Request):
    return security.get_user(request.cookies.get('kk_session'))


User = Annotated[dict, Depends(current_user)]


@app.get('/')
def index():
    return FileResponse(ROOT / 'static' / 'index.html')


@app.get('/app.js')
def javascript():
    return FileResponse(ROOT / 'static' / 'app.js', media_type='text/javascript')


@app.get('/style.css')
def stylesheet():
    return FileResponse(ROOT / 'static' / 'style.css', media_type='text/css')


@app.get('/finance.js')
def finance_javascript():
    return FileResponse(ROOT / 'static' / 'finance.js', media_type='text/javascript')


@app.get('/manifest.webmanifest')
def webmanifest():
    return FileResponse(ROOT / 'static' / 'manifest.webmanifest', media_type='application/manifest+json')


@app.get('/sw.js')
def service_worker():
    return FileResponse(ROOT / 'static' / 'sw.js', media_type='text/javascript',headers={'Service-Worker-Allowed':'/'})


@app.get('/install.js')
def install_script():
    return FileResponse(ROOT / 'static' / 'install.js', media_type='text/javascript')


@app.get('/offline.html')
def offline_page():
    return FileResponse(ROOT / 'static' / 'offline.html', media_type='text/html')


@app.get('/icons/{name}')
def app_icon(name: str):
    if name not in {'icon-180.png','icon-192.png','icon-512.png','shop-logo.png'}:
        raise HTTPException(404,'Icon not found.')
    return FileResponse(ROOT / 'static' / 'icons' / name, media_type='image/png')


@app.post('/api/login')
def login(payload: Credentials, response: Response):
    token = security.login(payload.username.strip(), payload.password)
    response.set_cookie('kk_session', token, httponly=True, samesite='strict', max_age=43200,
                        secure=os.getenv('VR_COOKIE_SECURE', 'no').lower() == 'yes')
    return {'ok': True}


@app.post('/api/logout')
def logout(request: Request, response: Response, user: User):
    with connect() as c:
        c.execute('DELETE FROM dbo.AppSessions WHERE TokenHash=?', security.token_hash(request.cookies['kk_session']))
    response.delete_cookie('kk_session')
    return {'ok': True}


@app.get('/api/state')
def state(user: User):
    with connect() as c:
        return service.state(c, user)


@app.post('/api/action')
def action(payload: dict, user: User):
    with connect() as c:
        result = service.mutate(c, user, payload) or {}
        result['state'] = service.state(c, user)
        return result


@app.get('/api/history')
def history(user: User):
    with connect() as c:
        return service.history(c, user)


@app.get('/api/summary')
def summary(user: User):
    with connect() as c:
        return service.summary(c, user)


@app.get('/api/users')
def users(user: User):
    with connect() as c:
        return service.users(c, user)


@app.post('/api/users')
def save_user(payload: dict, user: User):
    with connect() as c:
        service.save_user(c, user, payload)
        return service.users(c, user)


@app.get('/api/subscription')
def subscription(user: User):
    with connect() as c:
        result = {'subscription': service.subscription(c, user)}
        if user['RoleCode'] in {'OWNER', 'ADMIN'}:
            result['payments'] = rows(c, '''SELECT p.Amount,p.PeriodStart,p.PeriodEnd,p.Method,p.Reference,p.PaidAt
                FROM dbo.SubscriptionPayments p JOIN dbo.Subscriptions s ON s.SubscriptionId=p.SubscriptionId
                WHERE s.RestaurantId=? ORDER BY p.SubscriptionPaymentId DESC''', user['RestaurantId'])
        return result


@app.post('/api/subscription')
def manage_subscription(payload: dict, user: User):
    with connect() as c:
        service.manage_subscription(c, user, payload)
        return {'subscription': service.subscription(c, user)}


@app.get('/api/health')
def health(user: User):
    security.require_role(user, 'OWNER', 'ADMIN')
    with connect() as c:
        one(c, 'SELECT TOP(1) TokenHash FROM dbo.AppSessions')
    return {'ok': True, 'backend': 'SQL Server', 'framework': 'FastAPI'}


@app.get('/api/finance')
def finance_report(user: User, day: str | None = None):
    with connect() as c:
        return finance.cashflow(c, user, day)


@app.post('/api/cash')
def cash_entry(payload: dict, user: User):
    with connect() as c:
        finance.mutate_cash(c, user, payload)
        return {'ok': True}


@app.post('/api/expenses')
def expense_entry(payload: dict, user: User):
    with connect() as c:
        finance.mutate_expense(c, user, payload)
        return {'ok': True}


@app.post('/api/purchases')
def purchase_entry(payload: dict, user: User):
    with connect() as c:
        finance.mutate_purchase(c, user, payload)
        return {'ok': True}


@app.get('/purchases.js')
def purchases_javascript():
    return FileResponse(ROOT / 'static' / 'purchases.js', media_type='text/javascript')


@app.get('/purchase-math.js')
def purchase_math_javascript():
    return FileResponse(ROOT / 'static' / 'purchase-math.js', media_type='text/javascript')


@app.get('/api/inventory')
def inventory(user: User):
    with connect() as c:
        return finance.inventory(c, user)


@app.post('/api/inventory')
def stock_entry(payload: dict, user: User):
    with connect() as c:
        finance.mutate_stock(c, user, payload)
        return {'ok': True}


@app.get('/receivables.js')
def receivables_script():
    return FileResponse(ROOT / 'static' / 'receivables.js',media_type='text/javascript')

@app.get('/api/receivables')
def pending_bills(user: User):
    with connect() as c:return receivables.pending(c,user)

@app.get('/api/customers')
def customer_list(user: User,q: str=''):
    with connect() as c:return receivables.customers(c,user,q)

@app.post('/api/receivables/{oid}')
def receive_payment(oid: int,payload: dict,user: User):
    with connect() as c:
        bill=receivables.finalize_or_pay(c,user,oid,payload)
        return {'bill':bill,'state':service.state(c,user)}

@app.post('/api/receivables/{oid}/customer')
def customer_details(oid: int,payload: dict,user: User):
    with connect() as c:
        bill=receivables.update_customer(c,user,oid,payload)
        return {'bill':bill,'state':service.state(c,user)}


@app.get('/parcels.js')
def parcels_script():
    return FileResponse(ROOT / 'static' / 'parcels.js',media_type='text/javascript')


@app.get('/mobile.js')
def mobile_script():
    return FileResponse(ROOT / 'static' / 'mobile.js',media_type='text/javascript')


@app.get('/menu-import.js')
def menu_import_script():
    return FileResponse(ROOT/'static'/'menu-import.js',media_type='text/javascript')

@app.get('/api/menu-import/template')
def menu_import_template(user: User):
    security.require_role(user,'OWNER','ADMIN')
    return FileResponse(ROOT/'static'/'templates'/'VR-Kappi-Katte-Menu-Template.xlsx',filename='VR-Kappi-Katte-Menu-Template.xlsx')

@app.post('/api/menu-import/preview')
async def menu_import_preview(request: Request,user: User,mode: str='add'):
    security.require_role(user,'OWNER','ADMIN')
    raw=bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw)>menu_import.MAX_BYTES:raise HTTPException(413,'Workbook must be at most 2 MB.')
    from starlette.concurrency import run_in_threadpool
    return await run_in_threadpool(menu_import.preview,bytes(raw),user,mode)

@app.post('/api/menu-import/commit')
def menu_import_commit(payload: dict,user: User):
    with connect() as c:return menu_import.commit(c,user,payload)


@app.get('/loyalty.js')
def loyalty_script():
    return FileResponse(ROOT / 'static' / 'loyalty.js', media_type='text/javascript')


@app.get('/api/offers')
def offers(user: User):
    from kk import loyalty
    with connect() as c:
        return loyalty.offer_list(c, user)


@app.post('/api/offers')
def save_offer(payload: dict, user: User):
    from kk import loyalty
    with connect() as c:
        return loyalty.save_offer(c, user, payload)


@app.get('/api/loyalty')
def loyalty_customer(user: User, phone: str=''):
    from kk import loyalty
    with connect() as c:
        return loyalty.customer_book(c, user, phone)


@app.post('/api/orders/{oid}/coupon')
def order_coupon(oid: int, payload: dict, user: User):
    from kk import loyalty
    with connect() as c:
        bill = loyalty.apply_coupon(c, user, oid, payload)
        return {'bill': bill, 'state': service.state(c, user)}


from kk.customer_api import router as customer_router
app.include_router(customer_router)


@app.post('/api/loyalty/sync/preview')
def preview_loyalty_sync(payload: dict,user: User):
    from kk import loyalty_sync
    with connect() as c:return loyalty_sync.preview(c,user,payload)[0]


@app.post('/api/loyalty/sync/apply')
def apply_loyalty_sync(payload: dict,user: User):
    from kk import loyalty_sync
    with connect() as c:return loyalty_sync.apply(c,user,payload)


@app.get('/api/build')
def build_info():
    return {'release':'colour-menu-kaapi-v5','features':['offer-edit-delete','coffee-stamp-card','paid-order-sync','order-offer-selection','order-stamp-diagnostics']}


@app.post('/api/orders/{oid}/stamp-offer')
def select_stamp_offer(oid: int,payload: dict,user: User):
    from kk import order_offers
    with connect() as c:
        bill=order_offers.select(c,user,oid,payload)
        return {'bill':bill,'state':service.state(c,user)}


@app.get('/api/loyalty/order-status')
def order_loyalty_status(user: User,number: int):
    from kk import order_offers
    with connect() as c:return order_offers.diagnose(c,user,number)


@app.post('/api/menu-import/cafe-draft')
def cafe_menu_draft(payload: dict,user: User):
    with connect() as c:return menu_import.cafe_draft(c,user,payload.get('mode','update'),payload.get('choices'))


@app.get('/menu-visuals.js')
def menu_visuals_script():
    return FileResponse(ROOT/'static'/'menu-visuals.js',media_type='text/javascript')


@app.get('/menu-visuals.css')
def menu_visuals_style():
    return FileResponse(ROOT/'static'/'menu-visuals.css',media_type='text/css')


@app.get('/menu-images/{name}')
def menu_product_image(name: str):
    if name not in {'coffee.png','tea.png','cold-coffee.png','lemon.png','bun.png','maggi.png','egg-maggi.png','combo.png'}:
        raise HTTPException(404,'Menu image not found.')
    return FileResponse(ROOT/'static'/'menu-images'/name,media_type='image/png')
