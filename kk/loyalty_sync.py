"""Owner-approved recovery of missed stamps, without editing payments or sales."""
import hashlib
import json
from datetime import date
from fastapi import HTTPException
from kk import loyalty,service
from kk.db import one,rows
from kk.finance import begin_request,today
from kk.security import require_role


def preview(c,user,p):
    require_role(user,'OWNER','ADMIN')
    service.lock_restaurant(c,user)
    rid=user['RestaurantId']
    offer=one(c,"SELECT *,CONVERT(varchar(18),Version,1) AS revision FROM dbo.LoyaltyOffers WHERE RestaurantId=? AND OfferId=? AND Kind='STAMPS' AND IsDeleted=0",rid,int(p['offer_id']))
    day=today(c)
    if not offer or not offer['IsEnabled'] or not offer['StartsOn']<=day<=offer['EndsOn']:
        raise ValueError('Select an enabled stamp offer whose dates include today. Edit its dates first if needed.')
    phone=loyalty.phone_number(p.get('phone'))
    if not phone:raise ValueError('Enter the saved customer mobile number.')
    customers=rows(c,'SELECT CustomerId,Name FROM dbo.Customers WHERE RestaurantId=? AND (Phone=? OR Phone=?)',rid,phone,'91'+phone)
    if len(customers)!=1:raise ValueError('A single saved customer must match this mobile number. Review customer details first.')
    customer=customers[0]
    start,end=date.fromisoformat(p['starts_on']),date.fromisoformat(p['ends_on'])
    if not start<=end<=day or (end-start).days>366:
        raise ValueError('Choose a past payment-date range up to 366 days, ending no later than today.')
    # Recovery explicitly applies this offer's current terms to selected past dates.
    # Fully paid receipts and immutable bill/item snapshots determine eligibility.
    matches=rows(c,"""SELECT TOP(201) o.OrderId AS order_id,o.SuccessfulNumber AS order_number,
        b.BillNumber AS bill_number,p.PaidOn AS paid_on,SUM(i.Quantity) AS quantity
        FROM dbo.Orders o JOIN dbo.Bills b ON b.OrderId=o.OrderId AND b.RestaurantId=o.RestaurantId
        JOIN dbo.OrderItems i ON i.OrderId=o.OrderId
        JOIN dbo.LoyaltyOfferItems f ON f.MenuItemId=i.MenuItemId AND f.RestaurantId=o.RestaurantId AND f.OfferId=?
        CROSS APPLY(SELECT SUM(Amount) AS Received,MAX(ReceivedOn) AS PaidOn FROM dbo.Payments WHERE BillId=b.BillId)p
        WHERE o.RestaurantId=? AND o.CustomerId=? AND o.Status='PAID' AND o.CustomerPhone<>''
        AND b.Subtotal>b.Discount AND b.GrandTotal>0 AND p.Received>=b.GrandTotal
        AND p.PaidOn>=? AND p.PaidOn<=? AND i.UnitPrice>0 AND i.RewardCouponId IS NULL
        AND NOT EXISTS(SELECT 1 FROM dbo.LoyaltyEarnings e WHERE e.OfferId=? AND e.OrderId=o.OrderId)
        GROUP BY o.OrderId,o.SuccessfulNumber,b.BillNumber,p.PaidOn ORDER BY p.PaidOn,o.OrderId""",
        offer['OfferId'],rid,customer['CustomerId'],start,end,offer['OfferId'])
    if len(matches)>200:raise ValueError('More than 200 bills match. Choose a shorter date range.')
    previous=int(one(c,'SELECT COALESCE(SUM(Quantity),0) AS n FROM dbo.LoyaltyEarnings WHERE RestaurantId=? AND OfferId=? AND CustomerId=?',rid,offer['OfferId'],customer['CustomerId'])['n'])
    total=sum(int(r['quantity']) for r in matches)
    coupons=(previous+total)//offer['Target']-previous//offer['Target']
    if coupons>1000:raise ValueError('Too many rewards. Narrow the payment-date range.')
    result=dict(business_day=day,customer_id=customer['CustomerId'],customer_name=customer['Name'],offer_id=offer['OfferId'],offer_name=offer['Name'],target=offer['Target'],revision=offer['revision'],starts_on=start,ends_on=end,bills=matches,stamps=total,coupons=coupons,previous_stamps=previous)
    result['preview_hash']=hashlib.sha256(json.dumps(result,sort_keys=True,default=str).encode()).hexdigest()
    return result,offer


def apply(c,user,p):
    require_role(user,'OWNER','ADMIN')
    service.lock_restaurant(c,user)
    if p.get('confirmed') is not True:raise ValueError('Review and confirm the paid-order preview first.')
    if not begin_request(c,user,{**p,'operation':'recover_loyalty_stamps'}):return {'ok':True,'replayed':True}
    result,offer=preview(c,user,p)
    if result['preview_hash']!=p.get('preview_hash'):
        raise HTTPException(409,'Paid bills, stamps or offer terms changed. Preview again before syncing.')
    for bill in result['bills']:
        loyalty.credit_stamps(c,user,offer,bill['order_id'],result['customer_id'],int(bill['quantity']),today(c))
    service.audit(c,user,'SYNC_LOYALTY','CUSTOMER',result['customer_id'],dict(offer_id=offer['OfferId'],order_ids=[b['order_id'] for b in result['bills']],stamps=result['stamps'],coupons=result['coupons'],payment_dates=[str(result['starts_on']),str(result['ends_on'])]))
    return {'ok':True,'stamps':result['stamps'],'coupons':result['coupons']}
