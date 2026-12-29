"""Mobile requests are reviewed by staff; ordinary billing remains the payment authority."""
import hashlib
import json
from decimal import Decimal
from uuid import UUID, uuid4
from fastapi import HTTPException
from kk import customer_auth, online_orders, service, order_offers, loyalty
from kk.db import connect, one, rows


def service_mode(value):
    if value not in {'WALK_IN', 'TAKEAWAY'}:
        raise ValueError('Choose Walk-in or Takeaway.')
    return value


def submit(customer, p):
    customer_auth.require_portal()
    mode = service_mode(p.get('service_mode'))
    key = str(UUID(str(p.get('request_id'))))
    payload = {k:p.get(k) for k in ('items','name','note','service_mode','stamp_offer_id','coupon_code')}
    digest = hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()
    with connect() as c:
        service.lock_restaurant(c,customer)
        old = one(c,'SELECT RequestId,PayloadHash FROM dbo.CustomerOrderRequests WHERE RestaurantId=? AND CustomerId=? AND ClientRequestId=?',customer['RestaurantId'],customer['CustomerId'],key)
        if old:
            if old['PayloadHash'] != digest:raise HTTPException(409,'This request was used for a different order.')
            return {'ok':True,'id':str(old['RequestId'])}
        if service.subscription(c,customer)['Status'] not in {'ACTIVE','GRACE'}:
            raise HTTPException(503,'The cafe is not accepting new orders right now.')
        count = one(c,"SELECT COUNT(*) AS n FROM dbo.CustomerOrderRequests WHERE RestaurantId=? AND CustomerId=? AND CreatedAt>DATEADD(hour,-1,SYSUTCDATETIME())",customer['RestaurantId'],customer['CustomerId'])['n']
        if count>=10:raise HTTPException(429,'Too many orders. Please speak to staff.')
        snap = online_orders.quote_cart(c,customer,p)
        if mode=='WALK_IN':
            snap['packing']=0
            snap['total']=snap['subtotal']+snap['tax']
        snap['service_mode']=mode
        snap['stamp_offer']=order_offers.validate_selection(c,customer,p.get('stamp_offer_id'),{i['id'] for i in snap['items']})
        snap['coupon_code']=order_offers.validate_coupon_request(c,customer,p.get('coupon_code'),snap['subtotal'])
        rid=str(uuid4())
        c.execute('INSERT dbo.CustomerOrderRequests(RequestId,RestaurantId,CustomerId,ClientRequestId,PayloadHash,Snapshot) VALUES(?,?,?,?,?,?)',rid,customer['RestaurantId'],customer['CustomerId'],key,digest,json.dumps(snap,ensure_ascii=False))
        return {'ok':True,'id':rid}


def request_view(row):
    snap=json.loads(row['Snapshot'])
    return dict(id=str(row['RequestId']),status=row['Status'],reason=row['Reason'],created_at=service.iso(row['CreatedAt']),
        name=snap['name'],note=snap['note'],items=snap['items'],amount=snap['total'],service_mode=snap['service_mode'],
        stamp_offer=snap.get('stamp_offer'),coupon_code=snap.get('coupon_code',''),order_id=row['OrderId'],revision=bytes(row['Version']).hex())


def requests(c,user,customer=False):
    query='SELECT TOP(100) * FROM dbo.CustomerOrderRequests WHERE RestaurantId=?'
    args=[user['RestaurantId']]
    if customer:
        query+=' AND CustomerId=?';args.append(user['CustomerId'])
    query+=(' ORDER BY CreatedAt DESC' if customer else " ORDER BY CASE WHEN Status='SUBMITTED' THEN 0 ELSE 1 END,CreatedAt DESC")
    return [request_view(r) for r in rows(c,query,*args)]


def review(c,user,rid,p):
    service.lock_restaurant(c,user)
    row=one(c,'SELECT * FROM dbo.CustomerOrderRequests WHERE RestaurantId=? AND RequestId=?',user['RestaurantId'],str(UUID(rid)))
    if not row:raise HTTPException(404,'Customer order not found.')
    decision=p.get('decision')
    if decision not in {'ACCEPTED','REJECTED'}:raise ValueError('Choose accept or reject.')
    if row['Status']==decision:return {'ok':True,'order_id':row['OrderId']}
    if row['Status']!='SUBMITTED' or bytes(row['Version']).hex()!=p.get('revision'):
        raise HTTPException(409,'This request changed. Refresh before reviewing.')
    reason=str(p.get('reason','')).strip()
    if len(reason)>250 or (decision=='REJECTED' and len(reason)<3):raise ValueError('Enter a rejection reason (3–250 characters).')
    oid=None
    if decision=='ACCEPTED':
        snap=json.loads(row['Snapshot'])
        customer=one(c,'SELECT Name,Phone FROM dbo.Customers WHERE RestaurantId=? AND CustomerId=?',user['RestaurantId'],row['CustomerId'])
        # Recheck availability and prices before making an editable, unpaid counter order.
        fresh=online_orders.quote_cart(c,dict(user,Phone=customer['Phone']),snap)
        if snap['service_mode']=='WALK_IN':fresh['packing']=0;fresh['total']=fresh['subtotal']+fresh['tax']
        if fresh['items']!=[dict(i,size=i.get('size','STANDARD')) for i in snap['items']] or fresh['total']!=snap['total']:
            raise HTTPException(409,'Menu or prices changed. Reject this request and ask the customer to submit again.')
        bill=service.mutate(c,user,dict(action='new_parcel',request_id=str(row['RequestId']),service_mode=snap['service_mode'],
            customer_id=row['CustomerId'],customer_name=customer['Name'],customer_phone=customer['Phone']))['bill']
        oid=bill['id']
        selected=order_offers.validate_selection(c,user,(snap.get('stamp_offer') or {}).get('id'),{i['id'] for i in fresh['items']})
        c.execute('UPDATE dbo.Orders SET LoyaltyOfferId=? WHERE OrderId=?',selected['id'] if selected else None,oid)
        for item in fresh['items']:
            c.execute('''INSERT dbo.OrderItems(RestaurantId,OrderId,MenuItemId,ItemName,CategoryCode,Unit,UnitPrice,TaxRate,Quantity,SizeCode)
                VALUES(?,?,?,?,?,?,?,?,?,?)''',user['RestaurantId'],oid,item['id'],item['name'],item['category'],item['unit'],Decimal(item['price'])/100,Decimal(item['tax']),item['qty'],item.get('size','STANDARD'))
        c.execute('UPDATE dbo.Orders SET PackingCharge=?,Note=? WHERE OrderId=?',Decimal(fresh['packing'])/100,snap['note'],oid)
        if snap.get('coupon_code'):
            current=service.order(c,oid,user)
            loyalty.apply_coupon(c,user,oid,dict(code=snap['coupon_code'],revision=current['revision'],request_id=str(uuid4())))
    c.execute('UPDATE dbo.CustomerOrderRequests SET Status=?,OrderId=?,Reason=?,ReviewedBy=?,ReviewedAt=SYSUTCDATETIME() WHERE RequestId=?',decision,oid,reason,user['UserId'],str(row['RequestId']))
    service.audit(c,user,'REVIEW_CUSTOMER_ORDER','ORDER',oid,dict(request_id=rid,decision=decision,reason=reason))
    return {'ok':True,'order_id':oid}


def bills(c,customer):
    # Exact linked CustomerId only; never disclose bills by a supplied phone/name.
    ids=rows(c,"""SELECT TOP(100) o.OrderId FROM dbo.Orders o WHERE o.RestaurantId=? AND o.CustomerId=?
        AND NOT EXISTS(SELECT 1 FROM dbo.OnlineCheckouts x WHERE x.OrderId=o.OrderId)
        ORDER BY o.OrderId DESC""",customer['RestaurantId'],customer['CustomerId'])
    result=[]
    for r in ids:
        o=service.order(c,r['OrderId'],customer)
        result.append({k:o[k] for k in ('id','order_number','bill_number','service_mode','status','created','closed','lines','total','paid','due','loyalty_earned','earned_coupons')})
    return result
