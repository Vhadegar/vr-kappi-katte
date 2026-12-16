"""Customer-facing order sequence, separate from permanent SQL identities."""
from kk.db import one
from kk.service import lock_restaurant


def assign_successful_number(c, user, oid):
    lock_restaurant(c, user)
    current = one(c, 'SELECT SuccessfulNumber,Status FROM dbo.Orders WHERE RestaurantId=? AND OrderId=?', user['RestaurantId'], oid)
    if not current or current['Status'] not in {'PAID', 'PENDING'}:
        raise ValueError('Only a finalised bill receives a permanent order number.')
    if current['SuccessfulNumber'] is not None:
        return current['SuccessfulNumber']
    number = one(c, 'SELECT COALESCE(MAX(SuccessfulNumber),0)+1 AS n FROM dbo.Orders WHERE RestaurantId=?', user['RestaurantId'])['n']
    c.execute('UPDATE dbo.Orders SET SuccessfulNumber=? WHERE RestaurantId=? AND OrderId=?', number, user['RestaurantId'], oid)
    return number


def display_number(c, rid, oid):
    return one(c, """SELECT COALESCE(o.SuccessfulNumber,CASE WHEN o.Status='OPEN' THEN
        (SELECT COALESCE(MAX(n.SuccessfulNumber),0) FROM dbo.Orders n WHERE n.RestaurantId=o.RestaurantId)+
        (SELECT COUNT_BIG(*) FROM dbo.Orders n WHERE n.RestaurantId=o.RestaurantId AND n.Status='OPEN' AND n.OrderId<=o.OrderId)
        END) AS n FROM dbo.Orders o WHERE o.RestaurantId=? AND o.OrderId=?""", rid, oid)['n']
