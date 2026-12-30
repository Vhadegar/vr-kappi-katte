"""Immutable final bills, customer balances and dated payment receipts."""
import re
from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException

from kk.db import one, rows
from kk.service import amount, audit, cents, order, lock_restaurant
from kk.finance import begin_request, consume_order, today


def customers(c,user,query=''):
    query=str(query).strip()[:120]
    phone_query=re.sub(r'[\s()+.\-]','',query)
    if len(phone_query)==12 and phone_query.startswith('91'):phone_query=phone_query[2:]
    return rows(c,'''SELECT TOP(50) CustomerId AS id,Name AS name,Phone AS phone,Note AS note
        FROM dbo.Customers WHERE RestaurantId=? AND (Name LIKE ? OR Phone LIKE ?) ORDER BY UpdatedAt DESC,CustomerId DESC''',
        user['RestaurantId'],'%'+query+'%','%'+phone_query+'%')


def save_customer(c,user,oid,p,required=False):
    existing=one(c,'SELECT CustomerId,CustomerName,CustomerPhone,CustomerNote FROM dbo.Orders WHERE RestaurantId=? AND OrderId=?',user['RestaurantId'],oid)
    if not existing:raise ValueError('Order not found.')
    name=str(p.get('customer_name',existing['CustomerName']) or '').strip()
    raw=str(p.get('customer_phone',existing['CustomerPhone']) or '').strip()
    from kk.loyalty import phone_number
    phone=phone_number(raw)
    note=str(p.get('customer_note',existing['CustomerNote']) or '').strip()
    if len(name)>120 or len(note)>500 or (phone and (not phone.isascii() or not phone.isdigit() or not 7<=len(phone)<=15)):
        raise ValueError('Check customer name, notes and phone number (7–15 digits).')
    if required and not name:
        raise ValueError('Enter a customer name for an unpaid bill. If details are unavailable, explicitly record Unknown / walk-out.')
    if not name and phone:raise ValueError('Enter a customer name with the phone number.')
    if not name:
        if any(k in p for k in ('customer_name','customer_phone','customer_note')):
            c.execute("UPDATE dbo.Orders SET CustomerId=NULL,CustomerName='',CustomerPhone='',CustomerNote='' WHERE OrderId=?",oid)
        return
    selected=None
    if p.get('customer_id'):
        selected=one(c,'SELECT * FROM dbo.Customers WHERE CustomerId=? AND RestaurantId=?',int(p['customer_id']),user['RestaurantId'])
        if not selected:raise ValueError('Customer not found.')
    matches=rows(c,'SELECT * FROM dbo.Customers WHERE RestaurantId=? AND (Phone=? OR Phone=?)',user['RestaurantId'],phone,('91'+phone if len(phone)==10 else phone)) if phone else []
    if len(matches)>1:raise ValueError('Duplicate saved mobile numbers found. Ask the owner to resolve the customer records.')
    by_phone=matches[0] if matches else None
    if selected and by_phone and selected['CustomerId']!=by_phone['CustomerId']:
        raise ValueError('This phone belongs to another saved customer. Select that customer.')
    customer=selected or by_phone
    if not customer and existing['CustomerId'] and name==existing['CustomerName'] and phone==existing['CustomerPhone']:
        customer=one(c,'SELECT * FROM dbo.Customers WHERE RestaurantId=? AND CustomerId=?',user['RestaurantId'],existing['CustomerId'])
    if customer:
        if phone_number(customer['Phone']) != phone and (one(c,'SELECT TOP(1) CouponId FROM dbo.LoyaltyCoupons WHERE CustomerId=?',customer['CustomerId']) or one(c,'SELECT TOP(1) OrderId FROM dbo.LoyaltyEarnings WHERE CustomerId=?',customer['CustomerId']) or one(c,'SELECT GoogleAccountId FROM dbo.CustomerGoogleAccounts WHERE CustomerId=?',customer['CustomerId'])):
            raise ValueError('This customer has loyalty history or a linked Google account. Use their saved mobile number or create a separate customer.')
        cid=customer['CustomerId']
        c.execute('UPDATE dbo.Customers SET Name=?,Phone=?,Note=?,UpdatedAt=SYSUTCDATETIME() WHERE CustomerId=?',name,phone,note,cid)
    else:
        cid=one(c,'INSERT dbo.Customers(RestaurantId,Name,Phone,Note) OUTPUT INSERTED.CustomerId VALUES(?,?,?,?)',user['RestaurantId'],name,phone,note)['CustomerId']
    c.execute('UPDATE dbo.Orders SET CustomerId=?,CustomerName=?,CustomerPhone=?,CustomerNote=? WHERE OrderId=?',cid,name,phone,note,oid)


def pending(c,user):
    lock_restaurant(c,user)
    result=[order(c,r['OrderId'],user) for r in rows(c,"SELECT OrderId FROM dbo.Orders WHERE RestaurantId=? AND Status='PENDING' ORDER BY DueOn,OrderId",user['RestaurantId'])]
    return {'bills':result,'today':today(c),'total_due':sum(b['due'] for b in result)}


def update_customer(c,user,oid,p):
    payload={**p,'order_id':oid,'operation':'customer'}
    if not begin_request(c,user,payload):return order(c,oid,user)
    o=order(c,oid,user)
    if o['status'] not in {'open','pending'}:raise ValueError('Customer details can be changed on open or pending bills only.')
    if p.get('revision')!=o['revision']:raise HTTPException(409,'Order changed. Refresh and try again.')
    save_customer(c,user,oid,p,required=o['status']=='pending')
    from kk.loyalty import refresh_reserved, coupon_view
    refresh_reserved(c,user,oid)
    coupon=coupon_view(c,user['RestaurantId'],oid)
    if coupon:
        saved=one(c,'SELECT CustomerId FROM dbo.Orders WHERE OrderId=?',oid)
        linked=one(c,'SELECT CustomerId FROM dbo.LoyaltyCoupons WHERE CouponId=?',coupon['id'])
        if saved['CustomerId']!=linked['CustomerId']:raise ValueError('A coupon bill cannot be assigned to a different customer.')
    audit(c,user,'CUSTOMER_DETAILS','ORDER',oid)
    return order(c,oid,user)


def finalize_or_pay(c,user,oid,p,full=False,verified_online=False):
    payload={**p,'order_id':oid,'operation':'full_payment' if full else 'receivable'}
    if not begin_request(c,user,payload):return order(c,oid,user)
    o=order(c,oid,user)
    if o['status'] not in {'open','pending'}:raise HTTPException(409,'This bill is already paid or cancelled.')
    if p.get('revision')!=o['revision']:raise HTTPException(409,'Bill changed. Refresh before recording payment.')
    day=date.fromisoformat(p['received_on']) if p.get('received_on') else today(c)
    if day<date.fromisoformat(o['opened_on']) or day>today(c):
        raise ValueError('Payment date must be between the order date and today.')
    if day!=today(c) and user['RoleCode'] not in {'OWNER','ADMIN'} and not verified_online:
        raise HTTPException(403,'Only the owner or administrator can record a past payment date.')
    paid=amount(Decimal(o['due'])/100) if full else amount(p.get('amount',0))
    if cents(paid)>o['due']:raise ValueError('Payment exceeds the remaining bill balance.')
    is_pending=cents(paid)<o['due']
    save_customer(c,user,oid,p,required=is_pending)
    due_on=date.fromisoformat(p['due_on']) if p.get('due_on') else (date.fromisoformat(o['due_on']) if o['due_on'] else today(c))
    if due_on<date.fromisoformat(o['opened_on']):raise ValueError('Due date cannot be before the order date.')
    from kk.loyalty import refresh_reserved, coupon_view, earn_paid_order
    coupon=coupon_view(c,user['RestaurantId'],oid)
    if coupon:
        saved=one(c,'SELECT CustomerId FROM dbo.Orders WHERE OrderId=?',oid)
        linked=one(c,'SELECT CustomerId FROM dbo.LoyaltyCoupons WHERE CouponId=?',coupon['id'])
        if saved['CustomerId']!=linked['CustomerId']:raise ValueError('A coupon bill cannot be assigned to a different customer.')
    if o['status']=='open':
        refresh_reserved(c,user,oid,finalize=True)
        if not o['lines']:raise ValueError('Cannot finalise an empty order.')
        consume_order(c,user,oid)
        bill=one(c,'''INSERT dbo.Bills(RestaurantId,OrderId,Subtotal,Discount,TaxTotal,GrandTotal,IssuedBy,PackingCharge)
            OUTPUT INSERTED.BillId VALUES(?,?,?,?,?,?,?,?)''',user['RestaurantId'],oid,
            amount(Decimal(o['subtotal'])/100),amount(Decimal(o['discount'])/100),amount(Decimal(o['tax_total'])/100),amount(Decimal(o['total'])/100),user['UserId'],amount(Decimal(o['packing_charge'])/100))
        bid=bill['BillId']
    else:
        bid=one(c,'SELECT BillId FROM dbo.Bills WHERE RestaurantId=? AND OrderId=?',user['RestaurantId'],oid)['BillId']
    if paid>0 or (full and o['total']==0):
        method=str(p.get('payment','')).upper()
        if method not in ({'CASH','UPI','CARD','ONLINE'} if verified_online else {'CASH','UPI','CARD'}):raise ValueError('Select Cash, UPI or Card.')
        reference=str(p.get('reference','') or '').strip()
        if len(reference)>120:raise ValueError('Payment reference is too long.')
        c.execute('''INSERT dbo.Payments(BillId,Method,Amount,Reference,RequestId,ReceivedOn,RecordedBy)
            VALUES(?,?,?,?,?,?,?)''',bid,method,paid,reference,str(UUID(p['request_id'])),day,user['UserId'])
    status='PENDING' if is_pending else 'PAID'
    c.execute('''UPDATE dbo.Orders SET Status=?,ClosedBy=?,ClosedAt=SYSUTCDATETIME(),DueOn=?,
        PendingAt=CASE WHEN ?='PENDING' AND PendingAt IS NULL THEN SYSUTCDATETIME() ELSE PendingAt END WHERE OrderId=?''',status,user['UserId'],due_on,status,oid)
    from kk.order_numbers import assign_successful_number
    assign_successful_number(c,user,oid)
    if status=='PAID':earn_paid_order(c,user,oid)
    audit(c,user,'PENDING_BILL' if is_pending else 'PAID_BILL','ORDER',oid,{'received':paid,'method':p.get('payment'),'received_on':day,'remaining':o['due']-cents(paid),'table_released':True})
    return order(c,oid,user)
