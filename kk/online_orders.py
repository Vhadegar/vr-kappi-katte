"""Server-priced pickup checkouts and reconciled, captured gateway receipts."""
import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from uuid import UUID, uuid4

from fastapi import HTTPException
from kk import customer_auth, providers, service, receivables, order_offers
from kk.db import connect, one, rows
from kk.finance import begin_request
from kk.loyalty import positive_integer


def checkout_id(raw):
    return str(UUID(str(raw)))


def quote_cart(c, customer, p):
    raw = p.get('items')
    if not isinstance(raw, list) or not 1 <= len(raw) <= 20:
        raise ValueError('Choose between 1 and 20 menu items.')
    from kk.menu_sizes import resolve
    requested={}
    for line in raw:
        if not isinstance(line,dict):raise ValueError('Check the selected items.')
        key=(positive_integer(line.get('id'),2147483647),str(line.get('size') or ''))
        requested[key]=requested.get(key,0)+positive_integer(line.get('qty'),20)
    if sum(requested.values())>50 or max(requested.values())>20:raise ValueError('Online orders allow up to 20 of each size and 50 items total.')
    quantities = {}
    for line in raw:
        if not isinstance(line, dict):raise ValueError('Check the selected items.')
        mid,qty=positive_integer(line.get('id'),2147483647),positive_integer(line.get('qty'),20)
        m=one(c,"SELECT * FROM dbo.MenuItems WHERE RestaurantId=? AND MenuItemId=? AND IsAvailable=1 AND CategoryCode IN ('VEG','EGG','BEVERAGES') AND Price>0",customer['RestaurantId'],mid)
        if not m:raise ValueError('An item is no longer available. Refresh the menu and review your cart.')
        sized=resolve(m,line.get('size'))
        key=(mid,sized['size'])
        if key not in quantities:quantities[key]=dict(menu=m,sized=sized,qty=0)
        quantities[key]['qty']+=qty
    if sum(i['qty'] for i in quantities.values())>50 or any(i['qty']>20 for i in quantities.values()):
        raise ValueError('Online orders allow up to 20 of each size and 50 items total.')
    name=str(p.get('name','')).strip()
    note=str(p.get('note','') or '').strip()
    if not 2<=len(name)<=120 or len(note)>250:raise ValueError('Enter a pickup name (2–120 characters) and notes up to 250 characters.')
    items,subtotal,tax=[],0,0
    for (mid,code),entry in sorted(quantities.items()):
        m,sized,qty=entry['menu'],entry['sized'],entry['qty']
        price=service.cents(sized['price'])
        subtotal+=price*qty
        tax+=int((Decimal(price*qty)*m['TaxRate']/100).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
        items.append(dict(id=mid,name=m['Name'],unit=sized['unit'],size=code,category=m['CategoryCode'],price=price,tax=str(m['TaxRate']),qty=qty))
    packing = service.cents(service.amount(os.getenv('VR_ONLINE_PACKING_CHARGE', '0')))
    if packing > 100000:
        raise HTTPException(503, 'Online packing charge needs the cafe owner to review it.')
    total = subtotal+tax+packing
    if not 100 <= total <= 1000000:
        raise ValueError('Online checkout totals must be between ₹1 and ₹10,000.')
    return dict(name=name, phone=customer['Phone'], note=note, items=items, subtotal=subtotal,
                tax=tax, packing=packing, total=total)


def actor(c, rid):
    user = one(c, 'SELECT UserId,RestaurantId,RoleCode FROM dbo.AppUsers WHERE RestaurantId=? AND Username=?', rid, 'kaapi_portal_'+str(rid))
    if not user:
        raise HTTPException(503, 'Online ordering setup is incomplete. Please contact the cafe.')
    return user


def checkout_view(row, include_gateway=False):
    snap = json.loads(row['Snapshot'])
    result = dict(id=str(row['CheckoutId']), amount=row['Amount'], items=snap['items'], name=snap['name'],
        subtotal=snap['subtotal'], tax=snap['tax'], packing=snap['packing'],
        payment_status=row['PaymentStatus'], pickup_status=row['PickupStatus'], created_at=service.iso(row['CreatedAt']),
        payment_reference=row['GatewayPaymentId'], order_number=row.get('SuccessfulNumber'),
        bill_number=row.get('BillNumber'), gateway_mode=row['GatewayMode'], expires_at=service.iso(row['ExpiresAt']),
        expired=bool(row.get('Expired')))
    if include_gateway:
        result.update(gateway_order_id=row['GatewayOrderId'], key_id=os.getenv('VR_RAZORPAY_KEY_ID', ''), currency='INR')
    return result


def get_checkout(c, cid, customer=None):
    row = one(c, '''SELECT x.*,CASE WHEN x.ExpiresAt<SYSUTCDATETIME() THEN 1 ELSE 0 END AS Expired,o.SuccessfulNumber,b.BillNumber FROM dbo.OnlineCheckouts x
        LEFT JOIN dbo.Orders o ON o.OrderId=x.OrderId LEFT JOIN dbo.Bills b ON b.OrderId=x.OrderId
        WHERE x.CheckoutId=?''', checkout_id(cid))
    if not row or (customer and (row['RestaurantId'] != customer['RestaurantId'] or row['CustomerId'] != customer['CustomerId'])):
        raise HTTPException(404, 'Checkout not found.')
    return row


def create_checkout(customer, p):
    customer_auth.require_portal(ordering=True)
    request_id = checkout_id(p.get('request_id'))
    payload = dict(items=p.get('items'), name=p.get('name'), note=p.get('note', ''),stamp_offer_id=p.get('stamp_offer_id'))
    if p.get('coupon_code'):raise ValueError('Send this coupon order to staff for counter payment; online coupon payment is not supported yet.')
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    with connect() as c:
        service.lock_restaurant(c, customer)
        previous = one(c, 'SELECT CheckoutId,PayloadHash FROM dbo.OnlineCheckouts WHERE RestaurantId=? AND CustomerId=? AND RequestId=?', customer['RestaurantId'], customer['CustomerId'], request_id)
        if previous:
            if previous['PayloadHash'] != digest:
                raise HTTPException(409, 'This checkout request was already used for a different cart.')
            old=get_checkout(c, previous['CheckoutId'], customer)
            if old['Expired'] and old['PaymentStatus']=='PENDING':
                raise HTTPException(409, 'That quote expired. Review your cart again for a fresh price.')
            return checkout_view(old, True)
        if service.subscription(c, customer)['Status'] not in {'ACTIVE', 'GRACE'}:
            raise HTTPException(503, 'The cafe is not accepting online orders right now.')
        count = one(c, 'SELECT COUNT(*) AS n FROM dbo.OnlineCheckouts WHERE RestaurantId=? AND CustomerId=? AND CreatedAt>DATEADD(hour,-1,SYSUTCDATETIME())', customer['RestaurantId'], customer['CustomerId'])['n']
        if count >= 10:
            raise HTTPException(429, 'Too many checkout attempts. Resume an existing checkout or try later.')
        snapshot, cid = quote_cart(c, customer, p), str(uuid4())
        snapshot['stamp_offer']=order_offers.validate_selection(c,customer,p.get('stamp_offer_id'),{i['id'] for i in snapshot['items']})
        # Gateway order is only exposed after this SQL transaction commits. An orphaned
        # provider order after a timeout cannot charge the customer by itself.
        gateway = providers.razorpay('orders', 'POST', dict(amount=snapshot['total'], currency='INR',
            receipt='KK'+UUID(cid).hex, partial_payment=False, notes={'checkout_id': cid}))
        if (not str(gateway.get('id', '')).startswith('order_') or gateway.get('amount') != snapshot['total'] or gateway.get('currency') != 'INR'):
            raise HTTPException(503, 'Payment checkout could not be prepared. Please retry.')
        c.execute('''INSERT dbo.OnlineCheckouts(CheckoutId,RestaurantId,CustomerId,RequestId,PayloadHash,
            Snapshot,Amount,GatewayOrderId,GatewayMode) VALUES(?,?,?,?,?,?,?,?,?)''', cid, customer['RestaurantId'],
            customer['CustomerId'], request_id, digest, json.dumps(snapshot, ensure_ascii=False), snapshot['total'],
            gateway['id'], os.getenv('VR_RAZORPAY_MODE', 'test'))
        return checkout_view(get_checkout(c, cid, customer), True)


def record_capture(cid, payment):
    with connect() as c:
        row = get_checkout(c, cid)
        service.lock_restaurant(c, {'RestaurantId': row['RestaurantId']})
        row = get_checkout(c, cid)
        providers.captured_payment(payment, row['GatewayOrderId'], row['Amount'])
        if type(payment.get('created_at')) is not int:
            raise HTTPException(409, 'Payment timestamp is unavailable. Please ask the cafe to review it.')
        created_at=datetime.fromtimestamp(payment['created_at'],timezone.utc).replace(tzinfo=None)
        if row['GatewayPaymentId'] and row['GatewayPaymentId'] != payment['id']:
            raise HTTPException(409, 'Another payment is already linked to this checkout. Ask the cafe to review it.')
        if row['PaymentStatus'] == 'PAID':
            return
        c.execute("UPDATE dbo.OnlineCheckouts SET PaymentStatus='CAPTURED',GatewayPaymentId=?,GatewayMethod=?,GatewayPaymentCreatedAt=?,CapturedAt=COALESCE(CapturedAt,SYSUTCDATETIME()),UpdatedAt=SYSUTCDATETIME() WHERE CheckoutId=?", payment['id'], str(payment.get('method', ''))[:30], created_at,checkout_id(cid))


def import_capture(cid):
    """Separate transaction: captured money remains visible if stock/bill import fails."""
    try:
        with connect() as c:
            row = get_checkout(c, cid)
            user = actor(c, row['RestaurantId'])
            service.lock_restaurant(c, user)
            row = get_checkout(c, cid)
            if row['PaymentStatus'] == 'PAID':
                return True
            if row['PaymentStatus'] != 'CAPTURED':
                return False
            if row['GatewayPaymentCreatedAt']>row['ExpiresAt'] and not row['HonorExpired']:
                raise ValueError('Quote expired before this payment was initiated. Owner must review and approve the saved total or arrange a refund with Razorpay.')
            snap = json.loads(row['Snapshot'])
            oid = one(c, '''INSERT dbo.Orders(RestaurantId,TableId,OpenedBy,OrderType,PackingCharge,Note,OpenedAt)
                OUTPUT INSERTED.OrderId VALUES(?,NULL,?,'PARCEL',?,?,?)''', user['RestaurantId'], user['UserId'],
                Decimal(snap['packing'])/100, 'Online pickup. '+snap['note'],row['CreatedAt'])['OrderId']
            c.execute('UPDATE dbo.Orders SET LoyaltyOfferId=? WHERE OrderId=?',(snap.get('stamp_offer') or {}).get('id'),oid)
            for item in snap['items']:
                c.execute('''INSERT dbo.OrderItems(RestaurantId,OrderId,MenuItemId,ItemName,CategoryCode,
                    Unit,UnitPrice,TaxRate,Quantity,SizeCode) VALUES(?,?,?,?,?,?,?,?,?,?)''', user['RestaurantId'], oid,
                    item['id'], item['name'], item['category'], item['unit'], Decimal(item['price'])/100,
                    Decimal(item['tax']), item['qty'],item.get('size','STANDARD'))
            receivables.save_customer(c, user, oid, {'customer_id': row['CustomerId'],
                'customer_name': snap['name'], 'customer_phone': snap['phone']})
            o = service.order(c, oid, user)
            if o['total'] != row['Amount']:
                raise ValueError('Saved checkout and bill totals differ. Owner review required.')
            receivables.finalize_or_pay(c, user, oid, dict(revision=o['revision'], payment='ONLINE',
                reference=row['GatewayPaymentId'], request_id=str(row['CheckoutId']),
                received_on=(row['CapturedAt']+timedelta(minutes=330)).date().isoformat()), full=True, verified_online=True)
            c.execute("UPDATE dbo.OnlineCheckouts SET PaymentStatus='PAID',OrderId=?,LastError='',UpdatedAt=SYSUTCDATETIME() WHERE CheckoutId=?", oid, checkout_id(cid))
            service.audit(c, user, 'ONLINE_PAYMENT', 'ORDER', oid, {'checkout': str(cid), 'gateway_payment': row['GatewayPaymentId']})
        return True
    except (ValueError, HTTPException) as exc:
        # No duplicate charge or lost captured receipt. Staff can reconcile once the
        # menu/stock issue is corrected; technical details stay out of the public API.
        with connect() as c:
            c.execute("UPDATE dbo.OnlineCheckouts SET LastError=?,UpdatedAt=SYSUTCDATETIME() WHERE CheckoutId=? AND PaymentStatus='CAPTURED'", str(exc.detail if isinstance(exc,HTTPException) else exc)[:500], checkout_id(cid))
        return False


def reconcile(cid, customer=None, supplied_payment=None, signature=None, supplied_order=None):
    with connect() as c:
        row = get_checkout(c, cid, customer)
    if row['PaymentStatus'] == 'PAID':
        return checkout_view(row)
    if supplied_payment:
        if supplied_order != row['GatewayOrderId'] or not providers.valid_signature(os.getenv('VR_RAZORPAY_KEY_SECRET', ''),
            (row['GatewayOrderId']+'|'+str(supplied_payment)).encode(), signature):
            raise HTTPException(400, 'Payment signature could not be verified.')
        payment = providers.razorpay('payments/'+str(supplied_payment))
    else:
        payments = providers.razorpay('orders/'+row['GatewayOrderId']+'/payments')
        candidates = [p for p in payments.get('items', []) if p.get('status') == 'captured']
        if not candidates:
            return checkout_view(row)
        payment = candidates[0]
    record_capture(cid, payment)
    import_capture(cid)
    with connect() as c:
        return checkout_view(get_checkout(c, cid, customer))


def customer_orders(customer):
    with connect() as c:
        ids = rows(c, 'SELECT TOP(50) CheckoutId FROM dbo.OnlineCheckouts WHERE RestaurantId=? AND CustomerId=? ORDER BY CreatedAt DESC', customer['RestaurantId'], customer['CustomerId'])
        return [checkout_view(get_checkout(c, i['CheckoutId'], customer), True) for i in ids]


def staff_orders(c, user):
    result = []
    for row in rows(c, "SELECT TOP(100) x.*,o.SuccessfulNumber,b.BillNumber FROM dbo.OnlineCheckouts x LEFT JOIN dbo.Orders o ON o.OrderId=x.OrderId LEFT JOIN dbo.Bills b ON b.OrderId=x.OrderId WHERE x.RestaurantId=? AND x.PaymentStatus IN('CAPTURED','PAID') ORDER BY CASE WHEN x.PickupStatus='COLLECTED' THEN 1 ELSE 0 END,x.CreatedAt DESC", user['RestaurantId']):
        entry = checkout_view(row)
        entry.update(phone=json.loads(row['Snapshot'])['phone'], error=row['LastError'], order_id=row['OrderId'],
                     revision=bytes(row['Version']).hex())
        result.append(entry)
    return result


def set_pickup(c, user, cid, p):
    service.lock_restaurant(c, user)
    if not begin_request(c, user, {**p, 'operation': 'online_pickup', 'checkout_id': str(cid)}):
        return
    row = get_checkout(c, cid)
    if row['RestaurantId'] != user['RestaurantId']:
        raise HTTPException(404, 'Online order not found.')
    transitions = {'NEW': 'PREPARING', 'PREPARING': 'READY', 'READY': 'COLLECTED'}
    if row['PaymentStatus'] != 'PAID' or bytes(row['Version']).hex() != p.get('revision') or transitions.get(row['PickupStatus']) != p.get('status'):
        raise HTTPException(409, 'Pickup status changed. Refresh and try again.')
    c.execute('UPDATE dbo.OnlineCheckouts SET PickupStatus=?,UpdatedAt=SYSUTCDATETIME() WHERE CheckoutId=?', p['status'], checkout_id(cid))
    service.audit(c, user, 'ONLINE_PICKUP', 'ORDER', row['OrderId'], {'status': p['status']})


def kitchen_ticket(c, user, cid):
    service.lock_restaurant(c, user)
    row = get_checkout(c, cid)
    if row['RestaurantId'] != user['RestaurantId'] or row['PaymentStatus'] != 'PAID':
        raise HTTPException(404, 'Paid online order not found.')
    o = service.order(c, row['OrderId'], user)
    pending = [dict(i, qty=i['qty']-i['sent']) for i in o['lines'] if i['qty'] > i['sent']]
    if not pending:
        raise HTTPException(409, 'Kitchen ticket already sent. No new items to send.')
    tid = one(c, 'INSERT dbo.KitchenTickets(RestaurantId,OrderId,CreatedBy) OUTPUT INSERTED.TicketId VALUES(?,?,?)', user['RestaurantId'], o['id'], user['UserId'])['TicketId']
    for line in pending:
        c.execute('INSERT dbo.KitchenTicketItems(TicketId,OrderId,OrderItemId,Quantity) VALUES(?,?,?,?)', tid, o['id'], line['id'], line['qty'])
    c.execute('UPDATE dbo.OrderItems SET SentQuantity=Quantity WHERE OrderId=?', o['id'])
    service.audit(c, user, 'ONLINE_KITCHEN', 'ORDER', o['id'], {'ticket': tid})
    return dict(o, lines=pending, ticket_id=tid)
