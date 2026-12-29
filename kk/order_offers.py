"""Select earning programmes separately from redeeming an issued coupon."""
from fastapi import HTTPException
from kk import loyalty,service
from kk.db import one,rows
from kk.finance import today,begin_request


def validate_coupon_request(c,customer,raw,subtotal=None):
    code=str(raw or '').strip().upper()
    if not code:return ''
    if len(code)>36:raise ValueError('Invalid coupon code.')
    day=today(c)
    coupon=one(c,"SELECT CouponId,MinimumSpend FROM dbo.LoyaltyCoupons WHERE RestaurantId=? AND CustomerId=? AND Code=? AND Status='AVAILABLE' AND ExpiresOn>=?",customer['RestaurantId'],customer['CustomerId'],code,day)
    if coupon:
        if subtotal is not None and service.cents(coupon['MinimumSpend'])>subtotal:raise ValueError('This cart does not meet the coupon minimum spend.')
        return code
    offer=one(c,"SELECT OfferId,MinimumSpend FROM dbo.LoyaltyOffers WHERE RestaurantId=? AND Code=? AND Kind='FESTIVAL' AND IsDeleted=0 AND IsEnabled=1 AND StartsOn<=? AND EndsOn>=?",customer['RestaurantId'],code,day,day)
    if not offer:raise ValueError('This coupon is unavailable for this customer. Refresh available offers.')
    used=one(c,"SELECT Status FROM dbo.LoyaltyCoupons WHERE OfferId=? AND CustomerId=? AND (Status<>'AVAILABLE' OR ExpiresOn<?)",offer['OfferId'],customer['CustomerId'],day)
    if used:raise ValueError('This festival reward is already used or reserved.')
    if subtotal is not None and service.cents(offer['MinimumSpend'])>subtotal:raise ValueError('This cart does not meet the festival offer minimum spend.')
    return code


def validate_selection(c,user,raw,item_ids=None):
    if raw in (None,'','AUTO'):return None
    oid=loyalty.positive_integer(raw,2147483647)
    day=today(c)
    offer=one(c,"SELECT OfferId,Name,Target FROM dbo.LoyaltyOffers WHERE RestaurantId=? AND OfferId=? AND Kind='STAMPS' AND IsEnabled=1 AND IsDeleted=0 AND StartsOn<=? AND EndsOn>=?",user['RestaurantId'],oid,day,day)
    if not offer:raise ValueError('This stamp programme is inactive. Choose a currently available offer.')
    if item_ids is not None:
        qualifying={r['MenuItemId'] for r in rows(c,'SELECT MenuItemId FROM dbo.LoyaltyOfferItems WHERE RestaurantId=? AND OfferId=?',user['RestaurantId'],oid)}
        if not qualifying.intersection(item_ids):raise ValueError('Add a qualifying item for the selected stamp programme, or choose Automatic.')
    return {'id':offer['OfferId'],'name':offer['Name'],'target':offer['Target']}


def select(c,user,oid,p):
    service.lock_restaurant(c,user)
    if not begin_request(c,user,{**p,'operation':'select_order_offer','order_id':oid}):return service.order(c,oid,user)
    o=service.order(c,oid,user)
    if o['status']!='open' or o['revision']!=p.get('revision'):raise HTTPException(409,'Only an unchanged open order can select an offer.')
    if not o['customer_id'] or not o['customer_phone']:raise ValueError('Save the customer mobile number before choosing their offer.')
    ids={r['MenuItemId'] for r in rows(c,'SELECT MenuItemId FROM dbo.OrderItems WHERE OrderId=? AND RewardCouponId IS NULL AND UnitPrice>0',oid)}
    offer=validate_selection(c,user,p.get('offer_id'),ids)
    c.execute('UPDATE dbo.Orders SET LoyaltyOfferId=? WHERE OrderId=? AND RestaurantId=?',offer['id'] if offer else None,oid,user['RestaurantId'])
    service.audit(c,user,'SELECT_LOYALTY_OFFER','ORDER',oid,{'offer_id':offer['id'] if offer else None})
    return service.order(c,oid,user)


def diagnose(c,user,number):
    o=one(c,"SELECT o.*,b.Subtotal,b.Discount,b.BillNumber FROM dbo.Orders o LEFT JOIN dbo.Bills b ON b.OrderId=o.OrderId WHERE o.RestaurantId=? AND o.SuccessfulNumber=?",user['RestaurantId'],int(number))
    if not o:raise HTTPException(404,'Finalised order number not found in this cafe.')
    day=today(c);result=[]
    for f in rows(c,"SELECT * FROM dbo.LoyaltyOffers WHERE RestaurantId=? AND Kind='STAMPS' AND IsDeleted=0",user['RestaurantId']):
        earned=one(c,'SELECT Quantity FROM dbo.LoyaltyEarnings WHERE OfferId=? AND OrderId=?',f['OfferId'],o['OrderId'])
        n=one(c,"SELECT COALESCE(SUM(i.Quantity),0) AS n FROM dbo.OrderItems i JOIN dbo.LoyaltyOfferItems f ON f.MenuItemId=i.MenuItemId AND f.RestaurantId=i.RestaurantId WHERE i.OrderId=? AND f.OfferId=? AND i.UnitPrice>0 AND i.RewardCouponId IS NULL",o['OrderId'],f['OfferId'])['n']
        reason=''
        if earned:reason='Stamped: +'+str(earned['Quantity'])
        elif o['Status']!='PAID':reason='Bill is '+o['Status']+'; stamps require full payment.'
        elif not o['CustomerId'] or not o['CustomerPhone']:reason='Bill has no saved customer/mobile.'
        elif o['Subtotal'] is None or o['Subtotal']<=o['Discount']:reason='Item subtotal was free or fully discounted.'
        elif not n:reason='No paid qualifying menu items on this bill (free reward items do not count).'
        elif o['LoyaltyOfferId'] and o['LoyaltyOfferId']!=f['OfferId']:reason='A different stamp programme was selected.'
        else:
            paid_day=one(c,'SELECT MAX(p.ReceivedOn) AS d FROM dbo.Payments p JOIN dbo.Bills b ON b.BillId=p.BillId WHERE b.OrderId=?',o['OrderId'])['d']
            if paid_day and not f['StartsOn']<=paid_day<=f['EndsOn']:reason='Payment date is outside the offer dates currently saved.'
            elif f['CreatedAt']>o['OpenedAt'] and not o['LoyaltyOfferId']:reason='Offer was created after this order opened; legacy automatic earning excluded it.'
            else:reason='No earning recorded. An owner can preview Sync paid orders to recover eligible stamps.'
            if not f['IsEnabled'] or not f['StartsOn']<=day<=f['EndsOn']:reason+=' Offer is currently paused, not started or ended.'
        result.append(dict(name=f['Name'],target=f['Target'],qualifying_quantity=int(n),reason=reason))
    return dict(order_number=o['SuccessfulNumber'],bill_number=o['BillNumber'],status=o['Status'],customer_name=o['CustomerName'],offers=result)
