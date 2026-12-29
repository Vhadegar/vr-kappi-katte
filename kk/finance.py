"""Restaurant cash book, supplier expenses and quantity-based ingredient stock."""
import hashlib
import json
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from uuid import UUID

from fastapi import HTTPException

from kk.db import one, rows
from kk.security import require_role
from kk.service import amount, audit, cents, lock_restaurant

EXPENSE_CATEGORIES = {'Groceries', 'Alcohol', 'Beverages', 'Salaries', 'Utilities', 'Rent', 'Other'}
STOCK_CATEGORIES = {'Groceries', 'Ingredients', 'Alcohol', 'Beverages', 'Other'}
METHODS = {'CASH', 'UPI', 'CARD', 'BANK'}
UNITS = {'kg': ('mass', Decimal('1000')), 'g': ('mass', Decimal('1')),
         'litre': ('volume', Decimal('1000')), 'ml': ('volume', Decimal('1')),
         'pcs': ('count', Decimal('1'))}


def today(c):
    return one(c, "SELECT CONVERT(date,SYSUTCDATETIME() AT TIME ZONE 'UTC' AT TIME ZONE 'India Standard Time') AS d")['d']


def business_date(c, value):
    d = date.fromisoformat(value) if value else today(c)
    if d > today(c):
        raise ValueError('Future-dated cash, expense and stock entries are not allowed.')
    return d


def text(value, limit=500, required=False):
    value = str(value or '').strip()
    if len(value) > limit or (required and not value):
        raise ValueError('Enter the required description and keep it within the field length.')
    return value


def quantity(value, unit, base_unit):
    q = Decimal(str(value))
    if not q.is_finite() or not 0 <= q <= Decimal('1000000000'):
        raise ValueError('Enter a valid non-negative stock quantity.')
    if unit not in UNITS or base_unit not in UNITS or UNITS[unit][0] != UNITS[base_unit][0]:
        raise ValueError('Use compatible stock units: kg/g, litre/ml, or pcs.')
    q = q * UNITS[unit][1] / UNITS[base_unit][1]
    if q != q.quantize(Decimal('0.0001')) or (base_unit == 'pcs' and q != q.to_integral_value()):
        raise ValueError('Stock supports four decimal places; pieces must be whole numbers.')
    return q.quantize(Decimal('0.0001'))


def begin_request(c, user, payload):
    lock_restaurant(c, user)
    request_id = str(UUID(payload['request_id']))
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    old = one(c, 'SELECT PayloadHash FROM dbo.FinanceRequests WHERE RestaurantId=? AND RequestId=?', user['RestaurantId'], request_id)
    if old:
        if old['PayloadHash'] != digest:
            raise HTTPException(409, 'This request ID was already used for different data.')
        return False
    c.execute('INSERT dbo.FinanceRequests(RestaurantId,RequestId,PayloadHash) VALUES(?,?,?)', user['RestaurantId'], request_id, digest)
    return True


def stock_item(c, user, item_id):
    item = one(c, 'SELECT * FROM dbo.StockItems WHERE RestaurantId=? AND StockItemId=?', user['RestaurantId'], int(item_id))
    if not item:
        raise ValueError('Stock item not found.')
    return item


def balance(c, rid, item_id):
    return one(c, 'SELECT COALESCE(SUM(Quantity),0) AS q FROM dbo.StockMovements WHERE RestaurantId=? AND StockItemId=?', rid, item_id)['q']


def stock_movement(c, user, item_id, q, kind, day, reason, expense_id=None, order_id=None):
    if q:
        c.execute('''INSERT dbo.StockMovements(RestaurantId,StockItemId,BusinessDate,Quantity,Kind,ExpenseId,OrderId,Reason,CreatedBy)
            VALUES(?,?,?,?,?,?,?,?,?)''', user['RestaurantId'], item_id, day, q, kind, expense_id, order_id, reason, user['UserId'])


def consume_order(c, user, oid):
    """Called under the same restaurant/order transaction as kitchen send or settlement."""
    demand = defaultdict(Decimal)
    lines = rows(c, 'SELECT OrderItemId,MenuItemId,Quantity,StockAccountedQuantity,SizeCode FROM dbo.OrderItems WHERE OrderId=?', oid)
    for line in lines:
        difference = line['Quantity'] - line['StockAccountedQuantity']
        if difference <= 0:
            continue
        ingredients = rows(c, 'SELECT StockItemId,Quantity FROM dbo.RecipeIngredients WHERE RestaurantId=? AND MenuItemId=?', user['RestaurantId'], line['MenuItemId'])
        for ingredient in ingredients:
            demand[ingredient['StockItemId']] += ingredient['Quantity'] * difference * (Decimal('0.5') if line.get('SizeCode')=='HALF' else 1)
    for item_id, required in demand.items():
        item = stock_item(c, user, item_id)
        available = balance(c, user['RestaurantId'], item_id)
        if required > available:
            raise ValueError(f"Insufficient {item['Name']}: need {required} {item['Unit']}, available {available}. Record a purchase or correct stock first.")
    day = today(c)
    for item_id, required in demand.items():
        stock_movement(c, user, item_id, -required, 'RECIPE', day, f'Ingredients used for order {oid}', order_id=oid)
    # Even unmapped lines are accounted at this point: later recipe edits never consume past sales.
    c.execute('UPDATE dbo.OrderItems SET StockAccountedQuantity=Quantity WHERE OrderId=?', oid)


def inventory(c, user):
    require_role(user, 'OWNER', 'ADMIN')
    lock_restaurant(c, user)
    items = rows(c, '''SELECT i.StockItemId AS id,i.Name AS name,i.Category AS category,i.Unit AS unit,
        i.MinimumQuantity AS minimum,COALESCE(m.Quantity,0) AS quantity
        FROM dbo.StockItems i LEFT JOIN (SELECT StockItemId,SUM(Quantity) AS Quantity FROM dbo.StockMovements
        WHERE RestaurantId=? GROUP BY StockItemId) m ON m.StockItemId=i.StockItemId
        WHERE i.RestaurantId=? ORDER BY i.Name''', user['RestaurantId'], user['RestaurantId'])
    for item in items:
        item['low'] = item['quantity'] <= item['minimum']
    recipe = rows(c, '''SELECT r.MenuItemId AS menu_id,r.StockItemId AS stock_id,r.Quantity AS quantity,
        s.Name AS stock_name,s.Unit AS unit FROM dbo.RecipeIngredients r JOIN dbo.StockItems s ON s.StockItemId=r.StockItemId
        WHERE r.RestaurantId=? ORDER BY r.MenuItemId,s.Name''', user['RestaurantId'])
    ledger = rows(c, '''SELECT TOP(100) m.StockMovementId AS id,m.BusinessDate AS day,s.Name AS name,s.Unit AS unit,
        m.Quantity AS quantity,m.Kind AS kind,m.Reason AS reason,m.OrderId AS order_id,m.ExpenseId AS expense_id
        FROM dbo.StockMovements m JOIN dbo.StockItems s ON s.StockItemId=m.StockItemId
        WHERE m.RestaurantId=? ORDER BY m.StockMovementId DESC''', user['RestaurantId'])
    menu = rows(c, 'SELECT MenuItemId AS id,Name AS name,Unit AS unit FROM dbo.MenuItems WHERE RestaurantId=? ORDER BY Name', user['RestaurantId'])
    mapped = {r['menu_id'] for r in recipe}
    return dict(items=items, recipes=recipe, ledger=ledger, menu=menu,
                unmapped=[m for m in menu if m['id'] not in mapped], today=today(c))


def mutate_stock(c, user, p):
    require_role(user, 'OWNER', 'ADMIN')
    if not begin_request(c, user, p):
        return
    action = p['action']
    rid = user['RestaurantId']
    if action == 'item':
        name, category, unit = text(p['name'], 120, True), p['category'], p['unit']
        if category not in STOCK_CATEGORIES or unit not in UNITS:
            raise ValueError('Choose a valid category and stock unit.')
        minimum = quantity(p.get('minimum', 0), unit, unit)
        if p.get('id'):
            item = stock_item(c, user, p['id'])
            if unit != item['Unit']:
                raise ValueError('A stock item unit cannot be changed. Create a separate item for a different unit.')
            c.execute('UPDATE dbo.StockItems SET Name=?,Category=?,MinimumQuantity=? WHERE RestaurantId=? AND StockItemId=?', name, category, minimum, rid, item['StockItemId'])
        else:
            item_id = one(c, 'INSERT dbo.StockItems(RestaurantId,Name,Category,Unit,MinimumQuantity) OUTPUT INSERTED.StockItemId VALUES(?,?,?,?,?)', rid, name, category, unit, minimum)['StockItemId']
            opening = quantity(p.get('opening', 0), unit, unit)
            stock_movement(c, user, item_id, opening, 'OPENING', today(c), 'Initial stock count')
    elif action in {'usage', 'waste', 'adjust'}:
        item = stock_item(c, user, p['stock_id'])
        q = quantity(p['quantity'], p.get('unit', item['Unit']), item['Unit'])
        reason = text(p['reason'], required=True)
        current = balance(c, rid, item['StockItemId'])
        if action == 'adjust':
            q -= current  # Stocktake: new physical count, not another purchase or expense.
        else:
            if not q or q > current:
                raise ValueError('Usage/wastage must be positive and cannot exceed current stock.')
            q = -q
        stock_movement(c, user, item['StockItemId'], q, {'adjust': 'ADJUSTMENT', 'usage': 'USAGE', 'waste': 'WASTE'}[action], today(c), reason)
    elif action == 'recipe':
        menu_id = int(p['menu_id'])
        if not one(c, 'SELECT MenuItemId FROM dbo.MenuItems WHERE RestaurantId=? AND MenuItemId=?', rid, menu_id):
            raise ValueError('Menu item not found.')
        ingredients = p['ingredients']
        if not isinstance(ingredients, list) or len(ingredients) > 100:
            raise ValueError('A recipe supports up to 100 ingredients.')
        normalized, seen = [], set()
        for line in ingredients:
            item = stock_item(c, user, line['stock_id'])
            q = quantity(line['quantity'], line.get('unit', item['Unit']), item['Unit'])
            if q <= 0 or item['StockItemId'] in seen:
                raise ValueError('Use each ingredient once and enter a positive quantity per serving.')
            seen.add(item['StockItemId'])
            normalized.append((rid, menu_id, item['StockItemId'], q))
        c.execute('DELETE FROM dbo.RecipeIngredients WHERE RestaurantId=? AND MenuItemId=?', rid, menu_id)
        for line in normalized:
            c.execute('INSERT dbo.RecipeIngredients(RestaurantId,MenuItemId,StockItemId,Quantity) VALUES(?,?,?,?)', *line)
    else:
        raise ValueError('Unknown stock action.')
    audit(c, user, 'STOCK_' + action.upper(), 'STOCK', detail={k: v for k, v in p.items() if k != 'request_id'})


def expense_rows(c, rid, day):
    result = rows(c, '''SELECT e.ExpenseId AS id,e.BusinessDate AS day,e.Category AS category,e.Supplier AS supplier,
        e.Description AS description,e.Total AS total,e.IsVoided AS voided,e.EntryType AS entry_type,
        i.InvoiceNumber AS invoice_number,i.Subtotal AS subtotal,i.Discount AS discount,i.Charges AS charges,i.IsLegacy AS legacy,
        COALESCE(p.Paid,0) AS paid
        FROM dbo.Expenses e LEFT JOIN (SELECT ExpenseId,SUM(Amount) AS Paid FROM dbo.ExpensePayments
        WHERE RestaurantId=? AND BusinessDate<=? GROUP BY ExpenseId) p ON p.ExpenseId=e.ExpenseId
        LEFT JOIN dbo.PurchaseInvoices i ON i.ExpenseId=e.ExpenseId
        WHERE e.RestaurantId=? AND e.BusinessDate<=? ORDER BY e.ExpenseId DESC''', rid, day, rid, day)
    for expense in result:
        for field in ('total', 'paid'):
            expense[field] = cents(expense[field])
        expense['due'] = 0 if expense['voided'] else expense['total'] - expense['paid']
        for field in ('subtotal','discount','charges'):
            expense[field] = cents(expense[field]) if expense[field] is not None else None
    return result


def payment(c, user, expense_id, paid, method, day, reference=''):
    if method not in METHODS or paid <= 0:
        raise ValueError('Enter a positive payment and valid payment method.')
    c.execute('''INSERT dbo.ExpensePayments(RestaurantId,ExpenseId,BusinessDate,Amount,Method,Reference,CreatedBy)
        VALUES(?,?,?,?,?,?,?)''', user['RestaurantId'], expense_id, day, paid, method, text(reference, 120), user['UserId'])


def mutate_expense(c, user, p):
    require_role(user, 'OWNER', 'ADMIN')
    if not begin_request(c, user, p):
        return
    rid = user['RestaurantId']
    action = p['action']
    day = business_date(c, p.get('day'))
    if action == 'expense':
        if p.get('stock_id'):
            # Compatibility for older one-item clients; the new Expenses screen never sends stock.
            create_purchase(c, user, p, day, legacy_single=True)
            return
        total, paid = amount(p['total']), amount(p.get('paid', 0))
        if total <= 0 or paid > total or p['category'] not in EXPENSE_CATEGORIES:
            raise ValueError('Check expense category, total and paid amount.')
        description, supplier = text(p['description'], required=True), text(p.get('supplier'), 120)
        eid = one(c, '''INSERT dbo.Expenses(RestaurantId,BusinessDate,Category,Supplier,Description,Total,CreatedBy)
            OUTPUT INSERTED.ExpenseId VALUES(?,?,?,?,?,?,?)''', rid, day, p['category'], supplier, description, total, user['UserId'])['ExpenseId']
        if paid:
            payment(c, user, eid, paid, str(p['method']).upper(), day, p.get('reference', ''))
    elif action == 'pay_expense':
        eid = int(p['expense_id'])
        expense = one(c, 'SELECT * FROM dbo.Expenses WHERE RestaurantId=? AND ExpenseId=?', rid, eid)
        if not expense or expense['IsVoided'] or day < expense['BusinessDate']:
            raise ValueError('Select a valid expense and payment date on or after its expense date.')
        paid = amount(p['amount'])
        previous = one(c, 'SELECT COALESCE(SUM(Amount),0) AS total FROM dbo.ExpensePayments WHERE RestaurantId=? AND ExpenseId=?', rid, eid)['total']
        if previous + paid > expense['Total']:
            raise ValueError('Payment exceeds the remaining supplier balance.')
        payment(c, user, eid, paid, str(p['method']).upper(), day, p.get('reference', ''))
    elif action == 'void_expense':
        eid = int(p['expense_id'])
        expense = one(c, 'SELECT * FROM dbo.Expenses WHERE RestaurantId=? AND ExpenseId=?', rid, eid)
        reason = text(p['reason'], required=True)
        if not expense or expense['IsVoided']:
            raise ValueError('Expense not found or already voided.')
        purchases = rows(c, "SELECT StockItemId,SUM(Quantity) AS q FROM dbo.StockMovements WHERE RestaurantId=? AND ExpenseId=? AND Kind='PURCHASE' GROUP BY StockItemId", rid, eid)
        for line in purchases:
            if balance(c, rid, line['StockItemId']) < line['q']:
                raise ValueError('Cannot void this purchase: not enough stock remains to reverse it. Reconcile stock first.')
            stock_movement(c, user, line['StockItemId'], -line['q'], 'VOID_PURCHASE', today(c), reason, expense_id=eid)
        c.execute('UPDATE dbo.Expenses SET IsVoided=1 WHERE RestaurantId=? AND ExpenseId=?', rid, eid)
    else:
        raise ValueError('Unknown expense action.')
    audit(c, user, action.upper(), 'EXPENSE', eid, {k: v for k, v in p.items() if k != 'request_id'})


def cash_changes(c, rid, start, end):
    collections = rows(c, '''SELECT p.Method,SUM(p.Amount) AS total FROM dbo.Payments p JOIN dbo.Bills b ON b.BillId=p.BillId
        WHERE b.RestaurantId=? AND p.ReceivedOn>=?
        AND p.ReceivedOn<=? GROUP BY p.Method''', rid, start, end)
    expenses = rows(c, '''SELECT p.Method,SUM(p.Amount) AS total FROM dbo.ExpensePayments p JOIN dbo.Expenses e ON e.ExpenseId=p.ExpenseId
        WHERE p.RestaurantId=? AND p.BusinessDate>=? AND p.BusinessDate<=? AND e.IsVoided=0 GROUP BY p.Method''', rid, start, end)
    movements = rows(c, 'SELECT Kind,SUM(Amount) AS total FROM dbo.CashMovements WHERE RestaurantId=? AND BusinessDate>=? AND BusinessDate<=? GROUP BY Kind', rid, start, end)
    collected = {r['Method']: cents(r['total']) for r in collections}
    spent = {r['Method']: cents(r['total']) for r in expenses}
    moved = {r['Kind']: cents(r['total']) for r in movements}
    return dict(collected=collected, spent=spent, added=moved.get('ADD', 0), withdrawn=moved.get('WITHDRAW', 0),
                cash_net=collected.get('CASH', 0)-spent.get('CASH', 0)+moved.get('ADD', 0)-moved.get('WITHDRAW', 0))


def cashflow(c, user, day=None):
    require_role(user, 'OWNER', 'ADMIN')
    lock_restaurant(c, user)
    day = business_date(c, day)
    rid = user['RestaurantId']
    opening = one(c, 'SELECT TOP(1) BusinessDate,Amount FROM dbo.CashOpenings WHERE RestaurantId=? AND BusinessDate<=? ORDER BY BusinessDate DESC', rid, day)
    current = cash_changes(c, rid, day, day)
    if opening:
        opening_cash = cents(opening['Amount'])
        if opening['BusinessDate'] < day:
            from datetime import timedelta
            opening_cash += cash_changes(c, rid, opening['BusinessDate'], day-timedelta(days=1))['cash_net']
    else:
        from datetime import timedelta
        opening_cash = cash_changes(c, rid, date(1, 1, 1), day-timedelta(days=1))['cash_net'] if day > date(1, 1, 1) else 0
    expenses = expense_rows(c, rid, day)
    pending=rows(c,"""SELECT o.OrderId AS id,t.TableNumber AS table_no,
        COALESCE(b.GrandTotal,v.GrandTotal+o.PackingCharge)-COALESCE(p.Paid,0) AS total,o.OpenedAt AS opened,
        o.OrderType AS order_type,o.Status AS status,o.CustomerName AS customer_name,o.CustomerPhone AS customer_phone
        FROM dbo.Orders o LEFT JOIN dbo.DiningTables t ON t.TableId=o.TableId JOIN dbo.vOrderTotals v ON v.OrderId=o.OrderId
        LEFT JOIN dbo.Bills b ON b.OrderId=o.OrderId
        OUTER APPLY(SELECT SUM(Amount) AS Paid FROM dbo.Payments WHERE BillId=b.BillId) p
        WHERE o.RestaurantId=? AND o.Status IN('OPEN','PENDING') ORDER BY o.OrderId""",rid)
    for item in pending:item['total']=cents(item['total'])
    paid_expenses = rows(c, '''SELECT p.BusinessDate AS day,p.ExpenseId AS expense_id,p.Amount AS amount,p.Method AS method,
        e.Description AS description,e.Supplier AS supplier,e.EntryType AS entry_type FROM dbo.ExpensePayments p JOIN dbo.Expenses e ON e.ExpenseId=p.ExpenseId
        WHERE p.RestaurantId=? AND p.BusinessDate=? AND e.IsVoided=0 ORDER BY p.ExpensePaymentId DESC''', rid, day)
    for p in paid_expenses:
        p['amount'] = cents(p['amount'])
    cash_moves = rows(c, 'SELECT Kind AS kind,Amount AS amount,Reason AS reason FROM dbo.CashMovements WHERE RestaurantId=? AND BusinessDate=? ORDER BY CashMovementId DESC', rid, day)
    for movement in cash_moves:
        movement['amount'] = cents(movement['amount'])
    purchase_lines = rows(c, '''SELECT l.ExpenseId AS expense_id,l.ItemName AS name,l.Quantity AS quantity,l.Unit AS unit,
        l.UnitRate AS rate,l.LineAmount AS amount FROM dbo.PurchaseLines l JOIN dbo.Expenses e ON e.ExpenseId=l.ExpenseId
        WHERE l.RestaurantId=? AND e.BusinessDate=? ORDER BY l.PurchaseLineId''',rid,day)
    for line in purchase_lines:
        line['amount'] = cents(line['amount']) if line['amount'] is not None else None
        line['rate'] = str(line['rate']) if line['rate'] is not None else None
    return dict(day=day, today=today(c), opening_cash=opening_cash, opening_source=opening['BusinessDate'] if opening else None,
                counted_today=bool(opening and opening['BusinessDate'] == day), cash_in_hand=opening_cash+current['cash_net'],
                **current, expenses=[e for e in expenses if e['day']==day],
                supplier_due=[e for e in expenses if e['due']>0], expense_payments=paid_expenses,
                pending_orders=pending, pending_total=sum(o['total'] for o in pending),
                cash_movements=cash_moves, purchase_lines=purchase_lines)


def create_purchase(c, user, p, day, legacy_single=False):
    """One financial record/payment, multiple item receipts, in the caller's transaction."""
    supplier = text(p.get('supplier'),120,not legacy_single)
    invoice = text(p.get('invoice_number'),80)
    description = text(p.get('description') or 'Stock purchase',required=True)
    category = p.get('category','Groceries')
    if category not in EXPENSE_CATEGORIES:
        raise ValueError('Choose a valid purchase category.')
    entries = [p] if legacy_single else p['items']
    if not isinstance(entries,list) or not 1<=len(entries)<=100:
        raise ValueError('A purchase must contain between 1 and 100 items.')
    normalized = []
    subtotal = Decimal('0.00')
    for line in entries:
        item = stock_item(c,user,line['stock_id'])
        unit = line.get('unit',item['Unit'])
        entered = quantity(line['quantity'],unit,unit)
        base = quantity(line['quantity'],unit,item['Unit'])
        if not entered or not base:
            raise ValueError('Every purchase line needs a positive quantity.')
        if legacy_single:
            rate, value = None, amount(p['total'])
        else:
            rate = Decimal(str(line['rate']))
            if not rate.is_finite() or not 0<=rate<=10000000 or rate.as_tuple().exponent < -4:
                raise ValueError('Unit rate must be non-negative, with up to four decimal places.')
            value = (entered*rate).quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)
        subtotal += value
        normalized.append((item,entered,unit,base,rate,value))
    discount = amount(p.get('discount',0)) if not legacy_single else Decimal('0')
    charges = amount(p.get('charges',0)) if not legacy_single else Decimal('0')
    total = amount(subtotal-discount+charges)
    paid = amount(p.get('paid',0))
    if discount>subtotal or total<=0 or paid>total:
        raise ValueError('Check invoice discount, total and amount paid. Paid amount cannot exceed the invoice total.')
    if invoice and one(c,'''SELECT i.ExpenseId FROM dbo.PurchaseInvoices i JOIN dbo.Expenses e ON e.ExpenseId=i.ExpenseId
        WHERE i.RestaurantId=? AND i.InvoiceNumber=? AND e.Supplier=? AND e.IsVoided=0''',user['RestaurantId'],invoice,supplier):
        raise HTTPException(409,'This supplier invoice number is already recorded. Open the existing invoice to record further payments.')
    eid = one(c, '''INSERT dbo.Expenses(RestaurantId,BusinessDate,Category,Supplier,Description,Total,CreatedBy,EntryType)
        OUTPUT INSERTED.ExpenseId VALUES(?,?,?,?,?,?,?,'PURCHASE')''',user['RestaurantId'],day,category,supplier,description,total,user['UserId'])['ExpenseId']
    c.execute('INSERT dbo.PurchaseInvoices(ExpenseId,RestaurantId,InvoiceNumber,Subtotal,Discount,Charges) VALUES(?,?,?,?,?,?)',
              eid,user['RestaurantId'],invoice,subtotal,discount,charges)
    for item,entered,unit,base,rate,value in normalized:
        c.execute('''INSERT dbo.PurchaseLines(RestaurantId,ExpenseId,StockItemId,ItemName,Quantity,Unit,BaseQuantity,UnitRate,LineAmount)
            VALUES(?,?,?,?,?,?,?,?,?)''',user['RestaurantId'],eid,item['StockItemId'],item['Name'],entered,unit,base,rate,value)
        stock_movement(c,user,item['StockItemId'],base,'PURCHASE',day,description,expense_id=eid)
    if paid:
        payment(c,user,eid,paid,str(p['method']).upper(),day,p.get('reference',''))
    audit(c,user,'PURCHASE_INVOICE','EXPENSE',eid,{'supplier':supplier,'invoice':invoice,'items':len(normalized),'total':total,'paid':paid})


def mutate_purchase(c,user,p):
    require_role(user,'OWNER','ADMIN')
    if begin_request(c,user,p):
        create_purchase(c,user,p,business_date(c,p.get('day')))


def mutate_cash(c, user, p):
    require_role(user, 'OWNER', 'ADMIN')
    if not begin_request(c, user, p):
        return
    day = business_date(c, p.get('day'))
    value, reason = amount(p['amount']), text(p['reason'], required=True)
    rid = user['RestaurantId']
    if p['action'] == 'opening':
        old = one(c, 'SELECT Amount FROM dbo.CashOpenings WHERE RestaurantId=? AND BusinessDate=?', rid, day)
        if old:
            c.execute('UPDATE dbo.CashOpenings SET Amount=?,Reason=?,CreatedBy=?,UpdatedAt=SYSUTCDATETIME() WHERE RestaurantId=? AND BusinessDate=?', value, reason, user['UserId'], rid, day)
        else:
            c.execute('INSERT dbo.CashOpenings(RestaurantId,BusinessDate,Amount,Reason,CreatedBy) VALUES(?,?,?,?,?)', rid, day, value, reason, user['UserId'])
        audit(c, user, 'OPENING_CASH', 'RESTAURANT', rid, {'day': day, 'previous': old['Amount'] if old else None, 'amount': value, 'reason': reason})
    elif p['action'] in {'add', 'withdraw'}:
        if value <= 0:
            raise ValueError('Enter a positive cash amount.')
        c.execute('INSERT dbo.CashMovements(RestaurantId,BusinessDate,Kind,Amount,Reason,CreatedBy) VALUES(?,?,?,?,?,?)', rid, day, p['action'].upper(), value, reason, user['UserId'])
        audit(c, user, 'CASH_' + p['action'].upper(), 'RESTAURANT', rid, {'day': day, 'amount': value, 'reason': reason})
    else:
        raise ValueError('Choose opening cash, cash added or cash withdrawn.')
