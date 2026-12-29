import json
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from uuid import UUID

from fastapi import HTTPException

from kk.db import one, rows
from kk.security import require_role, hash_password

CATEGORIES = {'Veg': 'VEG','Egg':'EGG', 'Beverages': 'BEVERAGES'}
LABELS = {'NON_VEG': 'Non-veg', 'ALCOHOL': 'Alcohol', **{v: k for k, v in CATEGORIES.items()}}


def amount(value):
    d = Decimal(str(value))
    if not d.is_finite() or not 0 <= d <= 10_000_000 or d.as_tuple().exponent < -2:
        raise ValueError('Enter a valid non-negative amount with up to two decimal places.')
    return d.quantize(Decimal('0.01'))


def cents(value):
    return int((Decimal(value) * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def iso(value):
    return value.replace(tzinfo=timezone.utc).isoformat() if value else None


def lock_restaurant(c, user):
    if not one(c, 'SELECT RestaurantId FROM dbo.Restaurants WITH(UPDLOCK,HOLDLOCK) WHERE RestaurantId=?', user['RestaurantId']):
        raise ValueError('Restaurant not found.')


def audit(c, user, action, entity, entity_id=None, detail=None):
    c.execute('''INSERT dbo.AuditLog(RestaurantId,ActorId,Action,EntityType,EntityId,Detail)
        VALUES(?,?,?,?,?,?)''', user['RestaurantId'], user['UserId'], action, entity, entity_id,
        json.dumps(detail, default=str) if detail is not None else None)


def subscription(c, user):
    result = one(c, 'SELECT * FROM dbo.vSubscriptionStatus WHERE RestaurantId=?', user['RestaurantId'])
    return result or {'Status': 'NOT_CONFIGURED'}


def order(c, oid, user):
    o = one(c, """SELECT o.*,
        COALESCE(o.SuccessfulNumber,CASE WHEN o.Status='OPEN' THEN
          (SELECT COALESCE(MAX(n.SuccessfulNumber),0) FROM dbo.Orders n WHERE n.RestaurantId=o.RestaurantId)+
          (SELECT COUNT_BIG(*) FROM dbo.Orders n WHERE n.RestaurantId=o.RestaurantId AND n.Status='OPEN' AND n.OrderId<=o.OrderId)
        END) AS DisplayNumber,t.TableNumber,b.BillId,b.BillNumber,b.Subtotal AS FinalSubtotal,
        b.PackingCharge AS FinalPacking,b.Discount AS FinalDiscount,b.TaxTotal AS FinalTax,b.GrandTotal AS FinalTotal,
        lf.Name AS LoyaltyOfferName,lf.Target AS LoyaltyOfferTarget,
        CONVERT(date,DATEADD(minute,330,o.OpenedAt)) AS OpenedOn,
        DATEDIFF(day,DATEADD(minute,330,o.OpenedAt),DATEADD(minute,330,SYSUTCDATETIME())) AS AgeDays
        FROM dbo.Orders o LEFT JOIN dbo.DiningTables t ON t.TableId=o.TableId
        LEFT JOIN dbo.Bills b ON b.OrderId=o.OrderId
        LEFT JOIN dbo.LoyaltyOffers lf ON lf.OfferId=o.LoyaltyOfferId AND lf.RestaurantId=o.RestaurantId WHERE o.OrderId=? AND o.RestaurantId=?""",oid,user['RestaurantId'])
    if not o:raise ValueError('Order not found.')
    lines=[dict(menu_item_id=i['MenuItemId'],id=i['OrderItemId'],name=i['ItemName'],unit=i['Unit'],size=i['SizeCode'],category=LABELS[i['CategoryCode']],reward_coupon_id=i['RewardCouponId'],price=cents(i['UnitPrice']),tax=str(i['TaxRate']),qty=i['Quantity'],sent=i['SentQuantity']) for i in rows(c,'SELECT * FROM dbo.OrderItems WHERE OrderId=? ORDER BY OrderItemId',oid)]
    receipts=[dict(id=r['PaymentId'],amount=cents(r['Amount']),method=r['Method'],received_on=r['ReceivedOn'].isoformat(),recorded_at=iso(r['PaidAt']),reference=r['Reference']) for r in rows(c,'SELECT * FROM dbo.Payments WHERE BillId=? ORDER BY PaymentId',o['BillId'])] if o['BillId'] else []
    total=one(c,'SELECT * FROM dbo.vOrderTotals WHERE OrderId=?',oid)
    frozen=o['BillId'] is not None
    grand=cents(o['FinalTotal'] if frozen else total['GrandTotal']+o['PackingCharge'])
    paid=sum(r['amount'] for r in receipts)
    methods={r['method'] for r in receipts}
    from kk.loyalty import coupon_view, bill_rewards
    earned,coupons=bill_rewards(c,user['RestaurantId'],oid)
    from kk.customer_auth import portal_url
    return dict(loyalty_offer=({'id':o['LoyaltyOfferId'],'name':o['LoyaltyOfferName'],'target':o['LoyaltyOfferTarget']} if o['LoyaltyOfferId'] else None),loyalty_offer_id=o['LoyaltyOfferId'],service_mode=o['ServiceMode'],portal_url=portal_url(),order_number=o['DisplayNumber'],loyalty_earned=earned,earned_coupons=coupons,coupon=coupon_view(c,user['RestaurantId'],oid),order_type=o['OrderType'],packing_charge=cents(o['FinalPacking'] if frozen else o['PackingCharge']),id=oid,table_no=o['TableNumber'],status=o['Status'].lower(),created=iso(o['OpenedAt']),closed=iso(o['ClosedAt']),
        note=o['CancellationReason'] or o['Note'] or '',revision=bytes(o['Version']).hex(),lines=lines,
        customer_id=o['CustomerId'],customer_name=o['CustomerName'],customer_phone=o['CustomerPhone'],customer_note=o['CustomerNote'],
        opened_on=o['OpenedOn'].isoformat(),age_days=o['AgeDays'],due_on=o['DueOn'].isoformat() if o['DueOn'] else None,
        payment=next(iter(methods)) if len(methods)==1 else 'Mixed' if methods else None,payments=receipts,paid=paid,
        due=max(0,grand-paid) if o['Status']!='CANCELLED' else 0,bill_number=o['BillNumber'],
        subtotal=cents(o['FinalSubtotal'] if frozen else total['Subtotal']),discount=cents(o['FinalDiscount'] if frozen else total['Discount']),
        tax_total=cents(o['FinalTax'] if frozen else total['TaxTotal']),total=grand)


def state(c, user):
    menu = [dict(id=i['MenuItemId'], name=i['Name'], unit=i['Unit'], category=LABELS[i['CategoryCode']],
                 price=cents(i['Price']),half_price=cents(i['HalfPrice']) if i['HalfPrice'] is not None else None, tax=str(i['TaxRate']), active=bool(i['IsAvailable']))
            for i in rows(c, "SELECT * FROM dbo.MenuItems WHERE RestaurantId=? AND CategoryCode IN ('VEG','EGG','BEVERAGES') ORDER BY CategoryCode,Name", user['RestaurantId'])]
    tables = one(c, 'SELECT COUNT(*) AS n FROM dbo.DiningTables WHERE RestaurantId=? AND IsActive=1', user['RestaurantId'])['n']
    ids = rows(c, "SELECT OrderId FROM dbo.Orders WHERE RestaurantId=? AND Status='OPEN'", user['RestaurantId'])
    all_orders=[order(c,r['OrderId'],user) for r in ids]
    return dict(mobile_requests=one(c,"SELECT COUNT(*) AS n FROM dbo.CustomerOrderRequests WHERE RestaurantId=? AND Status='SUBMITTED'",user['RestaurantId'])['n'],menu=menu, tables=tables, orders=[o for o in all_orders if o['order_type']=='DINE_IN'],parcels=[o for o in all_orders if o['order_type']=='PARCEL'],
                user=dict(username=user['Username'], name=user['DisplayName'].replace('VR Kappi Katte', 'Kaapi Katte'), role=user['RoleCode']),
                subscription=subscription(c, user))


def history(c, user):
    require_role(user, 'OWNER', 'ADMIN')
    return [order(c, r['OrderId'], user) for r in rows(c,
        "SELECT TOP(1000) OrderId FROM dbo.Orders WHERE RestaurantId=? AND Status<>'OPEN' ORDER BY OrderId DESC", user['RestaurantId'])]


def summary(c, user):
    require_role(user, 'OWNER', 'ADMIN')
    # Date boundary is determined at the restaurant, not by the phone's timezone or register limit.
    data=rows(c,"""SELECT p.Method,SUM(p.Amount) AS Total FROM dbo.Bills b JOIN dbo.Payments p ON p.BillId=b.BillId
        WHERE b.RestaurantId=? AND p.ReceivedOn=CONVERT(date,DATEADD(minute,330,SYSUTCDATETIME())) GROUP BY p.Method""",user['RestaurantId'])
    count=one(c,"""SELECT COUNT(DISTINCT p.BillId) AS n FROM dbo.Payments p JOIN dbo.Bills b ON b.BillId=p.BillId
        WHERE b.RestaurantId=? AND p.ReceivedOn=CONVERT(date,DATEADD(minute,330,SYSUTCDATETIME()))""",user['RestaurantId'])['n']
    return dict(total=sum(cents(r['Total']) for r in data),bills=count,methods={r['Method']:cents(r['Total']) for r in data})


def mutate(c, user, p):
    action = p['action']
    if action not in {'add', 'qty', 'kot', 'pay', 'move', 'details', 'cancel', 'menu', 'tables', 'new_parcel', 'packing'}:
        raise ValueError('Unknown action.')
    if action in {'menu', 'tables', 'details', 'cancel'}:
        require_role(user, 'OWNER', 'ADMIN')
    lock_restaurant(c, user)
    rid = user['RestaurantId']
    if action == 'menu':
        name = str(p['name']).strip()
        cat = CATEGORIES[p['category']]
        price, tax = amount(p['price']), amount(p['tax'])
        from kk.menu_sizes import half_price
        half=half_price(p.get('half_price'),price)
        unit = str(p.get('unit', 'portion')).strip()
        if not name or len(name) > 100 or not unit or len(unit)>30 or tax > 100 or not isinstance(p.get('active', True), bool):
            raise ValueError('Check item name, availability and tax rate (0–100%).')
        if p.get('id'):
            previous=one(c,'SELECT MenuItemId,HalfPrice FROM dbo.MenuItems WHERE MenuItemId=? AND RestaurantId=?',int(p['id']),rid)
            if not previous:
                raise ValueError('Menu item not found.')
            if 'half_price' not in p:half=half_price(previous.get('HalfPrice'),price)
            c.execute('UPDATE dbo.MenuItems SET Name=?,CategoryCode=?,Unit=?,Price=?,TaxRate=?,IsAvailable=?,HalfPrice=? WHERE MenuItemId=? AND RestaurantId=?',
                      name, cat, unit, price, tax, p.get('active', True),half, int(p['id']), rid)
        else:
            c.execute('INSERT dbo.MenuItems(RestaurantId,Name,CategoryCode,Unit,Price,TaxRate,IsAvailable,HalfPrice) VALUES(?,?,?,?,?,?,?,?)',
                      rid, name, cat, unit, price, tax, p.get('active', True),half)
        audit(c, user, 'EDIT_MENU', 'MENU', detail={'name': name})
        return None
    if action == 'tables':
        count = int(p['count'])
        if not 1 <= count <= 100:
            raise ValueError('Use 1 to 100 tables.')
        if one(c, "SELECT o.OrderId FROM dbo.Orders o JOIN dbo.DiningTables t ON t.TableId=o.TableId WHERE o.RestaurantId=? AND o.Status='OPEN' AND t.TableNumber>?", rid, count):
            raise ValueError('Settle occupied tables before reducing the count.')
        c.execute('UPDATE dbo.DiningTables SET IsActive=CASE WHEN TableNumber<=? THEN 1 ELSE 0 END WHERE RestaurantId=?', count, rid)
        for n in range(1, count + 1):
            if not one(c, 'SELECT TableId FROM dbo.DiningTables WHERE RestaurantId=? AND TableNumber=?', rid, n):
                c.execute('INSERT dbo.DiningTables(RestaurantId,TableNumber,Label) VALUES(?,?,?)', rid, n, f'Table {n}')
        audit(c, user, 'SET_TABLES', 'RESTAURANT', rid, {'count': count})
        return None

    if action == 'new_parcel':
        from kk.customer_orders import service_mode
        mode=service_mode(p.get('service_mode','TAKEAWAY'))
        from kk.finance import begin_request
        from kk.receivables import save_customer
        payload={**p,'operation':'new_parcel'}
        if not begin_request(c,user,payload):
            previous=one(c,"SELECT EntityId FROM dbo.AuditLog WHERE RestaurantId=? AND Action='NEW_PARCEL' AND Detail=?",rid,str(UUID(p['request_id'])))
            if not previous:raise ValueError('Parcel request not found.')
            return {'bill':order(c,previous['EntityId'],user)}
        if subscription(c,user)['Status'] not in {'ACTIVE','GRACE'}:
            raise HTTPException(403,'Renew the plan before starting a parcel order.')
        oid=one(c,"INSERT dbo.Orders(RestaurantId,TableId,OpenedBy,OrderType) OUTPUT INSERTED.OrderId VALUES(?,NULL,?,'PARCEL')",rid,user['UserId'])['OrderId']
        c.execute('UPDATE dbo.Orders SET ServiceMode=? WHERE OrderId=?',mode,oid)
        save_customer(c,user,oid,p)
        c.execute("INSERT dbo.AuditLog(RestaurantId,ActorId,Action,EntityType,EntityId,Detail) VALUES(?,?,'NEW_PARCEL','ORDER',?,?)",rid,user['UserId'],oid,str(UUID(p['request_id'])))
        return {'bill':order(c,oid,user)}

    if action == 'pay':
        from kk.receivables import finalize_or_pay
        return {'bill':finalize_or_pay(c,user,int(p['order_id']),p,full=True)}

    parcel=p.get('order_type')=='PARCEL'
    if parcel:
        existing=one(c,"SELECT OrderId FROM dbo.Orders WHERE RestaurantId=? AND OrderId=? AND OrderType='PARCEL' AND Status='OPEN'",rid,int(p['order_id']))
        table=None
    else:
        table=one(c,'SELECT TableId FROM dbo.DiningTables WHERE RestaurantId=? AND TableNumber=? AND IsActive=1',rid,int(p['table']))
        if not table:raise ValueError('Invalid or inactive table.')
        existing=one(c,"SELECT OrderId FROM dbo.Orders WITH(UPDLOCK,HOLDLOCK) WHERE RestaurantId=? AND TableId=? AND Status='OPEN'",rid,table['TableId'])
    if action=='add' and subscription(c,user)['Status'] not in {'ACTIVE','GRACE'}:
        raise HTTPException(403,'New items are paused. Ask the application administrator to configure or renew the plan.')
    if existing:
        oid=existing['OrderId']
        o=order(c,oid,user)
        if p.get('order_id')!=oid or p.get('revision')!=o['revision']:
            raise HTTPException(409,'Order changed on another screen. Refresh and try again.')
    elif not parcel and action=='add' and p.get('order_id') is None:
        oid=one(c,'INSERT dbo.Orders(RestaurantId,TableId,OpenedBy) OUTPUT INSERTED.OrderId VALUES(?,?,?)',rid,table['TableId'],user['UserId'])['OrderId']
        o=order(c,oid,user)
    else:raise HTTPException(409,'This order is no longer open. Refresh the order.')
    if parcel and action=='move':raise ValueError('Parcel orders do not occupy tables.')

    if action == 'add':
        m = one(c, 'SELECT * FROM dbo.MenuItems WHERE MenuItemId=? AND RestaurantId=? AND IsAvailable=1', int(p['item']), rid)
        if not m or m['CategoryCode'] not in CATEGORIES.values():
            raise ValueError('Item is unavailable. This cafe serves vegetarian items, egg items and non-alcoholic beverages only.')
        from kk.menu_sizes import resolve
        sized=resolve(m,p.get('size'))
        line = one(c, '''SELECT OrderItemId,Quantity FROM dbo.OrderItems WHERE OrderId=? AND MenuItemId=?
            AND RewardCouponId IS NULL AND SizeCode=? AND UnitPrice=? AND TaxRate=? AND ItemName=? AND CategoryCode=? AND Unit=?''', oid, m['MenuItemId'],sized['size'],sized['price'], m['TaxRate'], m['Name'], m['CategoryCode'],sized['unit'])
        if line:
            if line['Quantity'] >= 999:
                raise ValueError('Maximum quantity is 999.')
            c.execute('UPDATE dbo.OrderItems SET Quantity=Quantity+1 WHERE OrderItemId=?', line['OrderItemId'])
        else:
            c.execute('''INSERT dbo.OrderItems(RestaurantId,OrderId,MenuItemId,ItemName,CategoryCode,Unit,UnitPrice,TaxRate,Quantity,SizeCode)
                VALUES(?,?,?,?,?,?,?,?,1,?)''', rid, oid, m['MenuItemId'], m['Name'], m['CategoryCode'],sized['unit'],sized['price'], m['TaxRate'],sized['size'])
    elif action == 'qty':
        line = one(c, 'SELECT * FROM dbo.OrderItems WHERE OrderItemId=? AND OrderId=?', int(p['line']), oid)
        if line and line['RewardCouponId'] is not None:
            raise ValueError('Use Remove coupon to change a free reward item.')
        qty = int(p['qty'])
        if not line or not 0 <= qty <= 999:
            raise ValueError('Invalid quantity.')
        if qty < line['SentQuantity']:
            raise ValueError('Kitchen items were already sent. Ask the owner to cancel the order if necessary.')
        if qty > line['Quantity'] and subscription(c, user)['Status'] not in {'ACTIVE', 'GRACE'}:
            raise HTTPException(403, 'Renew the plan before adding items.')
        if qty:
            c.execute('UPDATE dbo.OrderItems SET Quantity=? WHERE OrderItemId=?', qty, line['OrderItemId'])
        else:
            c.execute('DELETE FROM dbo.OrderItems WHERE OrderItemId=?', line['OrderItemId'])
    elif action == 'packing':
        if not parcel or o['service_mode']=='WALK_IN':raise ValueError('Packing charges are for takeaway orders only.')
        c.execute('UPDATE dbo.Orders SET PackingCharge=? WHERE OrderId=?',amount(p['packing_charge']),oid)
    elif action == 'details':
        from kk.loyalty import coupon_view
        if coupon_view(c,rid,oid):
            raise ValueError('Remove the coupon before applying a manual discount.')
        discount = amount(p.get('discount', 0))
        if cents(discount) > o['subtotal']:
            raise ValueError('Discount exceeds subtotal.')
        c.execute('UPDATE dbo.Orders SET Discount=?,Note=? WHERE OrderId=?', discount, str(p.get('note', ''))[:500], oid)
    elif action == 'kot':
        pending = [dict(i, qty=i['qty'] - i['sent']) for i in o['lines'] if i['qty'] > i['sent']]
        if not pending:
            raise ValueError('No new items to send.')
        from kk.finance import consume_order
        consume_order(c, user, oid)
        tid = one(c, 'INSERT dbo.KitchenTickets(RestaurantId,OrderId,CreatedBy) OUTPUT INSERTED.TicketId VALUES(?,?,?)', rid, oid, user['UserId'])['TicketId']
        for line in pending:
            c.execute('INSERT dbo.KitchenTicketItems(TicketId,OrderId,OrderItemId,Quantity) VALUES(?,?,?,?)', tid, oid, line['id'], line['qty'])
        c.execute('UPDATE dbo.OrderItems SET SentQuantity=Quantity WHERE OrderId=?', oid)
        c.execute('UPDATE dbo.Orders SET Note=Note WHERE OrderId=?', oid)
        audit(c, user, 'SEND_KITCHEN', 'ORDER', oid, {'ticket': tid})
        return {'ticket': dict(o, lines=pending, ticket_id=tid)}
    elif action == 'cancel':
        reason = str(p.get('reason', '')).strip()
        if not reason:
            raise ValueError('A cancellation reason is required.')
        from kk.loyalty import release_coupon
        release_coupon(c,user,oid,cancelling=True)
        c.execute("UPDATE dbo.Orders SET Status='CANCELLED',CancellationReason=?,ClosedBy=?,ClosedAt=SYSUTCDATETIME() WHERE OrderId=?", reason[:500], user['UserId'], oid)
    elif action == 'move':
        dest = one(c, 'SELECT TableId FROM dbo.DiningTables WHERE RestaurantId=? AND TableNumber=? AND IsActive=1', rid, int(p['destination']))
        if not dest or one(c, "SELECT OrderId FROM dbo.Orders WHERE RestaurantId=? AND TableId=? AND Status='OPEN'", rid, dest['TableId']):
            raise ValueError('Choose a free table.')
        c.execute('UPDATE dbo.Orders SET TableId=? WHERE OrderId=?', dest['TableId'], oid)
    if action != 'cancel':
        from kk.loyalty import refresh_reserved
        refresh_reserved(c,user,oid)
    total = one(c, 'SELECT Subtotal,Discount FROM dbo.vOrderTotals WHERE OrderId=?', oid)
    if total['Discount'] > total['Subtotal']:
        raise ValueError('Reduce the discount before removing items.')
    c.execute('UPDATE dbo.Orders SET Note=Note WHERE OrderId=?', oid)
    audit(c, user, action.upper(), 'ORDER', oid)
    return {'bill': order(c, oid, user)}


def users(c, user):
    require_role(user, 'OWNER', 'ADMIN')
    return rows(c, "SELECT UserId,Username,DisplayName,RoleCode,IsActive FROM dbo.AppUsers WHERE RestaurantId=? AND RoleCode<>'ADMIN' ORDER BY UserId", user['RestaurantId'])


def save_user(c, user, p):
    require_role(user, 'OWNER', 'ADMIN')
    lock_restaurant(c, user)
    username, name = str(p['username']).strip(), str(p['name']).strip()
    role = p.get('role', 'STAFF')
    if not username or len(username) > 80 or not name or len(name) > 120:
        raise ValueError('Enter a username and display name.')
    if role not in ({'STAFF', 'OWNER'} if user['RoleCode'] == 'ADMIN' else {'STAFF'}):
        raise HTTPException(403, 'Owner accounts can manage staff only.')
    existing = one(c, 'SELECT * FROM dbo.AppUsers WHERE Username=?', username)
    if existing and (existing['RestaurantId'] != user['RestaurantId'] or existing['RoleCode'] != role):
        raise HTTPException(403, 'This account cannot be changed here.')
    active = p.get('active', True)
    if not isinstance(active, bool):
        raise ValueError('Invalid account status.')
    password = p.get('password')
    digest = hash_password(password) if password else (existing['PasswordHash'] if existing else None)
    if active and not digest:
        raise ValueError('Set a password to activate this account.')
    if existing:
        uid = existing['UserId']
        c.execute('UPDATE dbo.AppUsers SET DisplayName=?,IsActive=?,PasswordHash=?,FailedLoginCount=0,LockedUntil=NULL WHERE UserId=?', name, active, digest, uid)
        c.execute('DELETE FROM dbo.AppSessions WHERE UserId=?', uid)
    else:
        uid = one(c, '''INSERT dbo.AppUsers(RestaurantId,Username,DisplayName,RoleCode,PasswordHash,IsActive)
            OUTPUT INSERTED.UserId VALUES(?,?,?,?,?,?)''', user['RestaurantId'], username, name, role, digest, active)['UserId']
    audit(c, user, 'MANAGE_USER', 'USER', uid, {'username': username, 'active': active, 'role': role})


def manage_subscription(c, user, p):
    require_role(user, 'ADMIN')
    lock_restaurant(c, user)
    rid = user['RestaurantId']
    existing = one(c, 'SELECT * FROM dbo.Subscriptions WHERE RestaurantId=?', rid)
    if p['action'] == 'configure':
        if existing:
            raise ValueError('Plan already configured. Use renewal or change terms.')
        start, end = date.fromisoformat(p['starts_on']), date.fromisoformat(p['paid_through'])
        fee, grace = amount(p['monthly_fee']), int(p.get('grace_days', 7))
        if end < start or not 0 <= grace <= 90:
            raise ValueError('Check access dates and grace days.')
        plan = one(c, "SELECT PlanId FROM dbo.Plans WHERE PlanCode='STANDARD_MONTHLY'")
        c.execute('''INSERT dbo.Subscriptions(RestaurantId,PlanId,AgreedMonthlyFee,GraceDays,StartsOn,PaidThrough)
            VALUES(?,?,?,?,?,?)''', rid, plan['PlanId'], fee, grace, start, end)
        # Configuring access grants a trial/initial period; it does not assert a payment was received.
    elif p['action'] == 'renew':
        if not existing:
            raise ValueError('Configure the plan first.')
        one(c, '''EXEC dbo.RecordSubscriptionRenewal @SubscriptionId=?,@AdminId=?,@Amount=?,
            @PeriodEnd=?,@Method=?,@RequestId=?,@Reference=?''', existing['SubscriptionId'], user['UserId'],
            amount(p['amount']), date.fromisoformat(p['period_end']), str(p['method']).upper(), str(UUID(p['request_id'])), str(p.get('reference', ''))[:120])
    elif p['action'] == 'terms':
        if not existing:
            raise ValueError('Configure the plan first.')
        grace = int(p['grace_days'])
        if not 0 <= grace <= 90 or not isinstance(p['suspended'], bool):
            raise ValueError('Invalid grace period or suspension status.')
        c.execute('UPDATE dbo.Subscriptions SET AgreedMonthlyFee=?,GraceDays=?,IsSuspended=? WHERE RestaurantId=?',
                  amount(p['monthly_fee']), grace, p['suspended'], rid)
    else:
        raise ValueError('Unknown subscription action.')
    audit(c, user, 'MANAGE_SUBSCRIPTION', 'RESTAURANT', rid, {k: v for k, v in p.items() if k != 'request_id'})
