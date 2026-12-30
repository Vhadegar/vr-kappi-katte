"""Dated offers, paid-item stamps and single-use customer coupons.

All writes share the restaurant lock and the caller's SQL transaction.
Used offer earning terms stay fixed; name and dates can be edited. Deletion preserves history.
"""
import re
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from uuid import uuid4

from fastapi import HTTPException
from kk.db import one, rows
from kk.finance import begin_request, today
from kk.security import require_role
from kk.service import amount, audit, lock_restaurant, order


def phone_number(value):
    value = re.sub(r'[\s()+.\-]', '', str(value or ''))
    if len(value) == 12 and value.startswith('91'):
        value = value[2:]
    if value and (not value.isascii() or not value.isdigit() or not 7 <= len(value) <= 15):
        raise ValueError('Enter a valid mobile number (7–15 digits).')
    return value


def positive_integer(value, maximum=10000):
    if isinstance(value, bool) or not re.fullmatch(r'[1-9][0-9]*', str(value)):
        raise ValueError('Enter a positive whole number.')
    value = int(value)
    if value > maximum:
        raise ValueError(f'Use a number from 1 to {maximum}.')
    return value


def validate_offer(p):
    name = str(p.get('name', '')).strip()
    kind, reward = p.get('kind'), p.get('reward_kind')
    if not name or len(name) > 120 or kind not in {'STAMPS', 'FESTIVAL'}:
        raise ValueError('Enter an offer name and select its type.')
    if reward not in {'FREE_ITEM', 'FIXED', 'PERCENT'}:
        raise ValueError('Choose a free item, fixed discount or percentage discount.')
    starts, ends = date.fromisoformat(p['starts_on']), date.fromisoformat(p['ends_on'])
    if ends < starts:
        raise ValueError('Offer end date must be on or after its start date.')
    code = str(p.get('code', '')).strip().upper() if kind == 'FESTIVAL' else None
    if kind == 'FESTIVAL' and not re.fullmatch(r'[A-Z0-9][A-Z0-9_-]{2,29}', code):
        raise ValueError('Festival code must be 3–30 letters, digits, hyphens or underscores.')
    if not isinstance(p.get('item_ids', []), list):
        raise ValueError('Choose qualifying items from the menu list.')
    ids = sorted({positive_integer(i, 2147483647) for i in p.get('item_ids', [])})
    if len(ids) > 500 or (kind == 'STAMPS' and not ids):
        raise ValueError('Choose at least one qualifying menu item (up to 500).')
    target = positive_integer(p.get('target', 10)) if kind == 'STAMPS' else 1
    valid_days = positive_integer(p.get('valid_days', 30), 365)
    value = amount(p.get('reward_value', 0)) if reward != 'FREE_ITEM' else Decimal('0.00')
    if reward != 'FREE_ITEM' and (value <= 0 or (reward == 'PERCENT' and value > 100)):
        raise ValueError('Enter a positive discount; percentages cannot exceed 100.')
    item = positive_integer(p.get('reward_item_id'), 2147483647) if reward == 'FREE_ITEM' else None
    return dict(name=name, kind=kind, code=code, starts=starts, ends=ends, ids=ids,
                target=target, reward=reward, value=value, item=item,
                minimum=amount(p.get('minimum_spend', 0)), valid_days=valid_days)


def discount_amount(kind, value, subtotal):
    subtotal = amount(subtotal)
    if kind == 'FREE_ITEM':
        return Decimal('0.00')
    value = amount(value)
    if kind not in {'FIXED', 'PERCENT'} or value <= 0 or (kind == 'PERCENT' and value > 100):
        raise ValueError('Invalid coupon discount.')
    result = value if kind == 'FIXED' else subtotal * value / 100
    return min(subtotal, result.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def offer_list(c, user):
    offers = rows(c, '''SELECT OfferId AS id,Name AS name,Kind AS kind,Code AS code,
        StartsOn AS starts_on,EndsOn AS ends_on,Target AS target,RewardKind AS reward_kind,
        RewardItemId AS reward_item_id,RewardValue AS reward_value,MinimumSpend AS minimum_spend,
        ValidDays AS valid_days,IsEnabled AS enabled,CreatedAt AS created_at,
        CONVERT(varchar(18),Version,1) AS revision,
        CASE WHEN EXISTS(SELECT 1 FROM dbo.LoyaltyEarnings e WHERE e.OfferId=LoyaltyOffers.OfferId)
          OR EXISTS(SELECT 1 FROM dbo.LoyaltyCoupons q WHERE q.OfferId=LoyaltyOffers.OfferId)
          OR EXISTS(SELECT 1 FROM dbo.Orders o WHERE o.LoyaltyOfferId=LoyaltyOffers.OfferId)
          OR EXISTS(SELECT 1 FROM dbo.CustomerOrderRequests r WHERE r.Status='SUBMITTED' AND r.RestaurantId=LoyaltyOffers.RestaurantId AND TRY_CONVERT(int,JSON_VALUE(r.Snapshot,'$.stamp_offer.id'))=LoyaltyOffers.OfferId)
          OR EXISTS(SELECT 1 FROM dbo.OnlineCheckouts x WHERE x.RestaurantId=LoyaltyOffers.RestaurantId AND TRY_CONVERT(int,JSON_VALUE(x.Snapshot,'$.stamp_offer.id'))=LoyaltyOffers.OfferId)
          THEN 1 ELSE 0 END AS has_activity
        FROM dbo.LoyaltyOffers WHERE RestaurantId=? AND IsDeleted=0 ORDER BY OfferId DESC''', user['RestaurantId'])
    items = rows(c, 'SELECT OfferId,MenuItemId FROM dbo.LoyaltyOfferItems WHERE RestaurantId=?', user['RestaurantId'])
    for offer in offers:
        offer['item_ids'] = [i['MenuItemId'] for i in items if i['OfferId'] == offer['id']]
    return {'offers': offers, 'today': today(c)}


def save_offer(c, user, p):
    require_role(user, 'OWNER', 'ADMIN')
    lock_restaurant(c, user)
    if not begin_request(c, user, {**p, 'operation': 'loyalty_offer'}):
        return offer_list(c, user)
    rid = user['RestaurantId']
    if p.get('action') in {'edit','delete'}:
        return edit_offer(c,user,p)
    if p.get('action') == 'toggle':
        offer = one(c, 'SELECT CONVERT(varchar(18),Version,1) AS revision FROM dbo.LoyaltyOffers WHERE RestaurantId=? AND OfferId=? AND IsDeleted=0', rid, int(p['id']))
        if not offer or offer['revision'] != p.get('revision'):
            raise HTTPException(409, 'Offer changed. Refresh and try again.')
        if not isinstance(p.get('enabled'), bool):
            raise ValueError('Select enabled or paused.')
        c.execute('UPDATE dbo.LoyaltyOffers SET IsEnabled=? WHERE RestaurantId=? AND OfferId=?', p['enabled'], rid, int(p['id']))
        audit(c, user, 'TOGGLE_OFFER', 'OFFER', int(p['id']), {'enabled': p['enabled']})
        return offer_list(c, user)
    v = validate_offer(p)
    if v['ends'] < today(c):
        raise ValueError('A new offer cannot already be expired.')
    for mid in set(v['ids'] + ([v['item']] if v['item'] else [])):
        item = one(c, "SELECT MenuItemId FROM dbo.MenuItems WHERE RestaurantId=? AND MenuItemId=? AND CategoryCode IN ('VEG','EGG','BEVERAGES')", rid, mid)
        if not item:
            raise ValueError('Choose items from this cafe menu.')
    if v['code'] and one(c, 'SELECT OfferId FROM dbo.LoyaltyOffers WHERE RestaurantId=? AND Code=?', rid, v['code']):
        raise ValueError('Festival code already exists. Choose a new code.')
    oid = one(c, '''INSERT dbo.LoyaltyOffers(RestaurantId,Name,Kind,Code,StartsOn,EndsOn,Target,
        RewardKind,RewardItemId,RewardValue,MinimumSpend,ValidDays,CreatedBy)
        OUTPUT INSERTED.OfferId VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)''', rid, v['name'], v['kind'],
        v['code'], v['starts'], v['ends'], v['target'], v['reward'], v['item'], v['value'],
        v['minimum'], v['valid_days'], user['UserId'])['OfferId']
    for mid in v['ids'] if v['kind'] == 'STAMPS' else []:
        c.execute('INSERT dbo.LoyaltyOfferItems(RestaurantId,OfferId,MenuItemId) VALUES(?,?,?)', rid, oid, mid)
    audit(c, user, 'CREATE_OFFER', 'OFFER', oid, {'name': v['name'], 'kind': v['kind']})
    return offer_list(c, user)


def edit_offer(c,user,p):
    rid,oid=user['RestaurantId'],int(p['id'])
    old=next((o for o in offer_list(c,user)['offers'] if o['id']==oid),None)
    if not old or old['revision']!=p.get('revision'):
        raise HTTPException(409,'Offer changed. Refresh and try again.')
    if p['action']=='delete':
        c.execute('UPDATE dbo.LoyaltyOffers SET IsDeleted=1,IsEnabled=0 WHERE RestaurantId=? AND OfferId=?',rid,oid)
        audit(c,user,'DELETE_OFFER','OFFER',oid,{'name':old['name'],'history_preserved':True})
        return offer_list(c,user)
    v=validate_offer(p)
    if v['kind']!=old['kind']:raise ValueError('Offer type cannot be changed. Create a new offer instead.')
    changed=(v['target']!=old['target'] or v['ids']!=sorted(old['item_ids']) or v['reward']!=old['reward_kind']
        or v['item']!=old['reward_item_id'] or v['value']!=Decimal(str(old['reward_value']))
        or v['minimum']!=Decimal(str(old['minimum_spend'])) or v['valid_days']!=old['valid_days'] or v['code']!=old['code'])
    if old['has_activity'] and changed:
        if p.get('confirm_revision') is not True:
            raise ValueError('This offer already has stamps, coupons or selected orders. Confirm a revised version to change its earning rules safely.')
        if v['kind']=='FESTIVAL' and v['code']==old['code']:
            raise ValueError('Use a new festival code for the revised offer. Existing coupons keep their original code.')
        old_ids={f['id'] for f in offer_list(c,user)['offers']}
        new_payload={**p,'action':'create','request_id':str(uuid4())}
        for key in ('id','revision','has_activity','confirm_revision'):new_payload.pop(key,None)
        result=save_offer(c,user,new_payload)
        new_id=next(f['id'] for f in result['offers'] if f['id'] not in old_ids)
        if v['kind']=='FESTIVAL':
            # Stop new claims while keeping already-issued festival coupons redeemable.
            c.execute('UPDATE dbo.LoyaltyOffers SET IsDeleted=1 WHERE RestaurantId=? AND OfferId=?',rid,oid)
        else:c.execute('UPDATE dbo.LoyaltyOffers SET IsEnabled=0 WHERE RestaurantId=? AND OfferId=?',rid,oid)
        audit(c,user,'REVISE_OFFER','OFFER',oid,{'new_offer_id':new_id,'previous_stamps_and_coupons_preserved':True})
        result=offer_list(c,user)
        result['revision_created']={'previous_offer_id':oid,'new_offer_id':new_id}
        return result
    for mid in set(v['ids']+([v['item']] if v['item'] else [])):
        if not one(c,"SELECT MenuItemId FROM dbo.MenuItems WHERE RestaurantId=? AND MenuItemId=? AND CategoryCode IN ('VEG','EGG','BEVERAGES')",rid,mid):
            raise ValueError('Choose items from this cafe menu.')
    if v['code'] and one(c,'SELECT OfferId FROM dbo.LoyaltyOffers WHERE RestaurantId=? AND Code=? AND OfferId<>?',rid,v['code'],oid):
        raise ValueError('Festival code already exists. Choose another code.')
    c.execute('''UPDATE dbo.LoyaltyOffers SET Name=?,StartsOn=?,EndsOn=?,Target=?,RewardKind=?,RewardItemId=?,RewardValue=?,MinimumSpend=?,ValidDays=?,Code=?
        WHERE RestaurantId=? AND OfferId=?''',v['name'],v['starts'],v['ends'],v['target'],v['reward'],v['item'],v['value'],v['minimum'],v['valid_days'],v['code'],rid,oid)
    if not old['has_activity']:
        c.execute('DELETE FROM dbo.LoyaltyOfferItems WHERE RestaurantId=? AND OfferId=?',rid,oid)
        for mid in v['ids'] if v['kind']=='STAMPS' else []:
            c.execute('INSERT dbo.LoyaltyOfferItems(RestaurantId,OfferId,MenuItemId) VALUES(?,?,?)',rid,oid,mid)
    c.execute("UPDATE dbo.LoyaltyCoupons SET ExpiresOn=? WHERE OfferId=? AND Status IN('AVAILABLE','RESERVED') AND ExpiresOn>?",v['ends'],oid,v['ends'])
    audit(c,user,'EDIT_OFFER','OFFER',oid,{'name':v['name'],'starts_on':v['starts'],'ends_on':v['ends']})
    return offer_list(c,user)


def coupon_view(c, rid, oid):
    return one(c, '''SELECT CouponId AS id,Code AS code,Name AS name,RewardKind AS reward_kind,
        Status AS status,ExpiresOn AS expires_on FROM dbo.LoyaltyCoupons
        WHERE RestaurantId=? AND (ReservedOrderId=? OR RedeemedOrderId=?)''', rid, oid, oid)


def customer_book(c, user, phone):
    phone = phone_number(phone)
    if not phone:
        raise ValueError('Enter a customer mobile number.')
    customers = rows(c, '''SELECT CustomerId AS id,Name AS name,Phone AS phone FROM dbo.Customers
        WHERE RestaurantId=? AND (Phone=? OR Phone=?)''', user['RestaurantId'], phone,
        '91' + phone if len(phone) == 10 else phone)
    if len(customers) > 1:
        raise ValueError('Duplicate saved mobile numbers found. Ask the owner to resolve the customer records.')
    data = offer_list(c, user)
    customer = customers[0] if customers else None
    progress, coupons, history = [], [], []
    if customer:
        for offer in data['offers']:
            if offer['kind'] != 'STAMPS':
                continue
            earned = one(c, 'SELECT COALESCE(SUM(Quantity),0) AS n FROM dbo.LoyaltyEarnings WHERE RestaurantId=? AND OfferId=? AND CustomerId=?', user['RestaurantId'], offer['id'], customer['id'])['n']
            progress.append(dict(offer_id=offer['id'], name=offer['name'], count=int(earned) % offer['target'],
                                 target=offer['target'], total=int(earned),completed_cards=int(earned)//offer['target'], ends_on=offer['ends_on'],
                                 enabled=offer['enabled'], starts_on=offer['starts_on'], active=bool(offer['enabled'] and offer['starts_on'] <= data['today'] <= offer['ends_on'])))
        coupons = rows(c, '''SELECT CouponId AS id,OfferId AS offer_id,Code AS code,Name AS name,RewardKind AS reward_kind,
            RewardItemId AS reward_item_id,RewardValue AS reward_value,MinimumSpend AS minimum_spend,
            ExpiresOn AS expires_on,Status AS status,ReservedOrderId AS reserved_order_id,
            RedeemedOrderId AS redeemed_order_id FROM dbo.LoyaltyCoupons
            WHERE RestaurantId=? AND CustomerId=? ORDER BY CouponId DESC''', user['RestaurantId'], customer['id'])
        from kk.order_numbers import display_number
        for coupon in coupons:
            coupon['reserved_order_number']=display_number(c,user['RestaurantId'],coupon['reserved_order_id']) if coupon['reserved_order_id'] else None
            coupon['redeemed_order_number']=display_number(c,user['RestaurantId'],coupon['redeemed_order_id']) if coupon['redeemed_order_id'] else None
        history = rows(c, '''SELECT TOP(50) o.SuccessfulNumber AS order_number,e.OfferId AS offer_id,e.OrderId AS order_id,e.Quantity AS quantity,e.EarnedAt AS earned_at,
            f.Name AS name FROM dbo.LoyaltyEarnings e JOIN dbo.LoyaltyOffers f ON f.OfferId=e.OfferId JOIN dbo.Orders o ON o.OrderId=e.OrderId
            WHERE e.RestaurantId=? AND e.CustomerId=? ORDER BY e.EarnedAt DESC,e.OrderId DESC''', user['RestaurantId'], customer['id'])
        detail_rows=rows(c,"""WITH LastEarnings AS (
            SELECT TOP(50) e.OfferId,e.OrderId FROM dbo.LoyaltyEarnings e
            WHERE e.RestaurantId=? AND e.CustomerId=? ORDER BY e.EarnedAt DESC,e.OrderId DESC)
            SELECT l.OfferId,l.OrderId,i.ItemName AS name,i.Unit AS unit,i.Quantity AS qty
            FROM LastEarnings l JOIN dbo.OrderItems i ON i.OrderId=l.OrderId
            JOIN dbo.LoyaltyOfferItems f ON f.OfferId=l.OfferId AND f.MenuItemId=i.MenuItemId AND f.RestaurantId=i.RestaurantId
            WHERE i.UnitPrice>0 AND i.RewardCouponId IS NULL ORDER BY l.OrderId DESC,i.OrderItemId""",user['RestaurantId'],customer['id'])
        for h in history:h['items']=[r for r in detail_rows if r['OrderId']==h['order_id'] and r['OfferId']==h['offer_id']]
    return dict(programmes=[f for f in data['offers'] if f['kind']=='STAMPS'],customer=customer, progress=progress, coupons=coupons, history=history, today=data['today'],
                festivals=[o for o in data['offers'] if o['kind'] == 'FESTIVAL' and o['enabled'] and o['starts_on'] <= data['today'] <= o['ends_on']])


def issue_coupon(c, user, offer, cid, number, expires, earned_order=None):
    if offer.get('EndsOn') is not None:expires=min(expires,offer['EndsOn'])
    return one(c, '''INSERT dbo.LoyaltyCoupons(RestaurantId,OfferId,CustomerId,RewardNumber,Code,Name,
        RewardKind,RewardItemId,RewardValue,MinimumSpend,ExpiresOn,EarnedOrderId)
        OUTPUT INSERTED.CouponId VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''', user['RestaurantId'], offer['OfferId'],
        cid, number, 'KK-' + uuid4().hex[:20].upper(), offer['Name'], offer['RewardKind'],
        offer['RewardItemId'], offer['RewardValue'], offer['MinimumSpend'], expires, earned_order)['CouponId']


def refresh_reserved(c, user, oid, finalize=False):
    coupon = one(c, 'SELECT * FROM dbo.LoyaltyCoupons WHERE RestaurantId=? AND ReservedOrderId=?', user['RestaurantId'], oid)
    if not coupon:
        return
    current = one(c, 'SELECT CustomerId,CustomerPhone FROM dbo.Orders WHERE RestaurantId=? AND OrderId=?', user['RestaurantId'], oid)
    if current['CustomerId'] != coupon['CustomerId'] or not current['CustomerPhone']:
        raise ValueError('Remove the coupon before changing its customer or mobile number.')
    subtotal = one(c, 'SELECT Subtotal FROM dbo.vOrderTotals WHERE OrderId=?', oid)['Subtotal']
    if finalize and (today(c) > coupon['ExpiresOn'] or subtotal < coupon['MinimumSpend']):
        raise ValueError('Coupon expired or minimum spend not met. Remove it before finalising.')
    if coupon['RewardKind'] != 'FREE_ITEM':
        discount = discount_amount(coupon['RewardKind'], coupon['RewardValue'], subtotal)
        c.execute('UPDATE dbo.Orders SET Discount=? WHERE OrderId=?', discount, oid)
    if finalize:
        c.execute("UPDATE dbo.LoyaltyCoupons SET Status='REDEEMED',ReservedOrderId=NULL,RedeemedOrderId=?,RedeemedAt=SYSUTCDATETIME() WHERE CouponId=?", oid, coupon['CouponId'])
        audit(c, user, 'REDEEM_COUPON', 'ORDER', oid, {'coupon_id': coupon['CouponId'], 'offer': coupon['Name']})


def release_coupon(c, user, oid, cancelling=False):
    coupon = one(c, 'SELECT * FROM dbo.LoyaltyCoupons WHERE RestaurantId=? AND ReservedOrderId=?', user['RestaurantId'], oid)
    if not coupon:
        return
    if not cancelling and one(c, 'SELECT OrderItemId FROM dbo.OrderItems WHERE OrderId=? AND RewardCouponId=? AND SentQuantity>0', oid, coupon['CouponId']):
        raise ValueError('The free item was sent to the kitchen. Ask the owner to cancel the order if necessary.')
    if not cancelling:
        c.execute('DELETE FROM dbo.OrderItems WHERE OrderId=? AND RewardCouponId=?', oid, coupon['CouponId'])
    if coupon['RewardKind'] != 'FREE_ITEM':
        c.execute('UPDATE dbo.Orders SET Discount=0 WHERE OrderId=?', oid)
    c.execute("UPDATE dbo.LoyaltyCoupons SET Status='AVAILABLE',ReservedOrderId=NULL WHERE CouponId=?", coupon['CouponId'])
    audit(c, user, 'RELEASE_COUPON', 'ORDER', oid, {'coupon_id': coupon['CouponId']})


def apply_coupon(c, user, oid, p):
    lock_restaurant(c, user)
    if not begin_request(c, user, {**p, 'operation': 'order_coupon', 'order_id': oid}):
        return order(c, oid, user)
    o = order(c, oid, user)
    if o['status'] != 'open' or o['revision'] != p.get('revision'):
        raise HTTPException(409, 'Order changed or is no longer open. Refresh and try again.')
    if p.get('action') == 'remove':
        release_coupon(c, user, oid)
    else:
        if coupon_view(c, user['RestaurantId'], oid) or o['discount']:
            raise ValueError('Only one coupon per bill; remove any existing coupon or manual discount first.')
        customer = one(c, 'SELECT CustomerId,CustomerPhone FROM dbo.Orders WHERE RestaurantId=? AND OrderId=?', user['RestaurantId'], oid)
        if not customer['CustomerId'] or not customer['CustomerPhone']:
            raise ValueError('Save the customer name and mobile number on this order first.')
        rid, cid, day = user['RestaurantId'], customer['CustomerId'], today(c)
        code = str(p.get('code', '')).strip().upper()
        coupon = one(c, 'SELECT * FROM dbo.LoyaltyCoupons WHERE RestaurantId=? AND CustomerId=? AND Code=?', rid, cid, code)
        if not coupon:
            offer = one(c, "SELECT * FROM dbo.LoyaltyOffers WHERE RestaurantId=? AND Kind='FESTIVAL' AND Code=? AND IsDeleted=0 AND IsEnabled=1 AND StartsOn<=? AND EndsOn>=?", rid, code, day, day)
            if not offer:
                raise ValueError('Coupon code not found or inactive. Enter the code (not the offer name), or use a listed coupon. Paid purchases earn stamps automatically; applying a coupon does not add stamps.')
            coupon = one(c, 'SELECT * FROM dbo.LoyaltyCoupons WHERE RestaurantId=? AND OfferId=? AND CustomerId=?', rid, offer['OfferId'], cid)
            if not coupon:
                coupon_id = issue_coupon(c, user, offer, cid, 1, offer['EndsOn'])
                coupon = one(c, 'SELECT * FROM dbo.LoyaltyCoupons WHERE CouponId=?', coupon_id)
        if not o['lines'] and coupon['RewardKind'] != 'FREE_ITEM':
            raise ValueError('Add items before applying a discount coupon.')
        if coupon['Status'] != 'AVAILABLE' or coupon['ExpiresOn'] < day:
            raise ValueError('This coupon is used, reserved on another order or expired.')
        if Decimal(o['subtotal']) / 100 < coupon['MinimumSpend']:
            raise ValueError(f"Minimum item subtotal for this coupon is ₹{coupon['MinimumSpend']}.")
        # Festival terms must remain active even when an earlier reservation was released.
        offer = one(c, 'SELECT Kind,IsEnabled,StartsOn,EndsOn FROM dbo.LoyaltyOffers WHERE OfferId=?', coupon['OfferId'])
        if offer['Kind'] == 'FESTIVAL' and not (offer['IsEnabled'] and offer['StartsOn'] <= day <= offer['EndsOn']):
            raise ValueError('Festival offer is not active.')
        if coupon['RewardKind'] == 'FREE_ITEM':
            from kk.service import subscription
            if subscription(c, user)['Status'] not in {'ACTIVE', 'GRACE'}:
                raise HTTPException(403, 'Renew the plan before adding a free item.')
            item = one(c, "SELECT * FROM dbo.MenuItems WHERE RestaurantId=? AND MenuItemId=? AND IsAvailable=1 AND CategoryCode IN ('VEG','EGG','BEVERAGES')", rid, coupon['RewardItemId'])
            if not item:
                raise ValueError('The reward item is unavailable. Ask the owner to enable it.')
            from kk.menu_sizes import resolve
            sized=resolve(item)
            c.execute('''INSERT dbo.OrderItems(RestaurantId,OrderId,MenuItemId,ItemName,CategoryCode,Unit,
                UnitPrice,TaxRate,Quantity,RewardCouponId,SizeCode) VALUES(?,?,?,?,?,?,0,?,1,?,?)''', rid, oid,
                item['MenuItemId'], item['Name'], item['CategoryCode'],sized['unit'], item['TaxRate'], coupon['CouponId'],sized['size'])
        c.execute("UPDATE dbo.LoyaltyCoupons SET Status='RESERVED',ReservedOrderId=? WHERE CouponId=?", oid, coupon['CouponId'])
        refresh_reserved(c, user, oid)
        audit(c, user, 'APPLY_COUPON', 'ORDER', oid, {'coupon_id': coupon['CouponId']})
    c.execute('UPDATE dbo.Orders SET Note=Note WHERE OrderId=?', oid)
    return order(c, oid, user)


def earn_paid_order(c, user, oid):
    """Called only within settlement transaction. Unique offer/order prevents repeat stamps."""
    o = one(c, "SELECT CustomerId,CustomerPhone,OpenedAt,Status,LoyaltyOfferId FROM dbo.Orders WHERE RestaurantId=? AND OrderId=?", user['RestaurantId'], oid)
    if o['Status'] != 'PAID' or not o['CustomerId'] or not o['CustomerPhone']:
        return
    bill = one(c, 'SELECT Subtotal,Discount FROM dbo.Bills WHERE RestaurantId=? AND OrderId=?', user['RestaurantId'], oid)
    if not bill or bill['Subtotal'] <= bill['Discount']:
        return  # Free/fully discounted item subtotals never earn stamps.
    day = today(c)
    for offer in rows(c, "SELECT * FROM dbo.LoyaltyOffers WHERE RestaurantId=? AND Kind='STAMPS' AND IsDeleted=0 AND IsEnabled=1 AND StartsOn<=? AND EndsOn>=? AND (CreatedAt<=? OR OfferId=?) AND (? IS NULL OR OfferId=?)", user['RestaurantId'], day, day, o['OpenedAt'],o.get('LoyaltyOfferId'),o.get('LoyaltyOfferId'),o.get('LoyaltyOfferId')):
        if one(c, 'SELECT OrderId FROM dbo.LoyaltyEarnings WHERE OfferId=? AND OrderId=?', offer['OfferId'], oid):
            continue
        count = one(c, '''SELECT COALESCE(SUM(i.Quantity),0) AS n FROM dbo.OrderItems i
            JOIN dbo.LoyaltyOfferItems f ON f.MenuItemId=i.MenuItemId AND f.RestaurantId=i.RestaurantId
            WHERE i.OrderId=? AND f.OfferId=? AND i.UnitPrice>0 AND i.RewardCouponId IS NULL''', oid, offer['OfferId'])['n']
        if not count:
            continue
        credit_stamps(c,user,offer,oid,o['CustomerId'],int(count),day)


def credit_stamps(c,user,offer,oid,cid,count,day):
    previous = int(one(c, 'SELECT COALESCE(SUM(Quantity),0) AS n FROM dbo.LoyaltyEarnings WHERE OfferId=? AND CustomerId=?', offer['OfferId'], cid)['n'])
    before, after = previous // offer['Target'], (previous + count) // offer['Target']
    if after - before > 1000:
        raise ValueError('Too many loyalty rewards on one bill. Ask the owner to review the offer target.')
    c.execute('INSERT dbo.LoyaltyEarnings(RestaurantId,OfferId,OrderId,CustomerId,Quantity) VALUES(?,?,?,?,?)', user['RestaurantId'], offer['OfferId'], oid, cid, count)
    for number in range(before + 1, after + 1):
        issue_coupon(c, user, offer, cid, number, day + timedelta(days=offer['ValidDays']), oid)
    audit(c, user, 'EARN_STAMPS', 'ORDER', oid, {'offer_id': offer['OfferId'], 'quantity': count, 'coupons': after - before})


def bill_rewards(c, rid, oid):
    earned = rows(c, '''SELECT f.Name AS name,e.Quantity AS stamps FROM dbo.LoyaltyEarnings e
        JOIN dbo.LoyaltyOffers f ON f.OfferId=e.OfferId WHERE e.RestaurantId=? AND e.OrderId=?''', rid, oid)
    coupons = rows(c, '''SELECT Code AS code,Name AS name,ExpiresOn AS expires_on FROM dbo.LoyaltyCoupons
        WHERE RestaurantId=? AND EarnedOrderId=? ORDER BY CouponId''', rid, oid)
    return earned, coupons
