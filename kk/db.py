import os
import re
from contextlib import contextmanager
from pathlib import Path

import pyodbc
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / '.env')


def database_name():
    name = os.getenv('VR_DATABASE', 'VR_Kappi_Katte')
    if name != 'VR_Kappi_Katte' and not re.fullmatch(r'VR_Kappi_Katte_Test_[A-Za-z0-9_]+', name):
        raise ValueError('VR_DATABASE must be VR_Kappi_Katte or VR_Kappi_Katte_Test_<suffix>.')
    return name


def quote(value):
    return '{' + value.replace('}', '}}') + '}'


def open_connection(master=False, autocommit=False):
    connection = ';'.join([
        'DRIVER=' + quote(os.getenv('VR_DRIVER', 'ODBC Driver 17 for SQL Server')),
        'SERVER=' + quote(os.getenv('VR_SERVER', 'localhost')),
        'DATABASE=' + quote('master' if master else database_name()),
        'Trusted_Connection=yes',
        'Encrypt=' + ('yes' if os.getenv('VR_ENCRYPT', 'yes').lower() == 'yes' else 'no'),
        'TrustServerCertificate=' + ('yes' if os.getenv('VR_TRUST_CERTIFICATE', 'yes').lower() == 'yes' else 'no'),
    ])
    c = pyodbc.connect(connection, timeout=10, autocommit=autocommit)
    c.timeout = 30
    return c


@contextmanager
def connect():
    c = open_connection()
    try:
        c.execute('SET XACT_ABORT ON; SET NOCOUNT ON;')
        yield c
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


def rows(c, sql, *params):
    cursor = c.cursor().execute(sql, *params)
    try:
        while cursor.description is None:
            if not cursor.nextset():
                return []
        names = [d[0] for d in cursor.description]
        return [dict(zip(names, r)) for r in cursor.fetchall()]
    finally:
        cursor.close()


def one(c, sql, *params):
    result = rows(c, sql, *params)
    return result[0] if result else None


def check_schema(c):
    info = one(c, "SELECT OBJECT_ID('dbo.AppSessions') AS Sessions,OBJECT_ID('dbo.StockItems') AS Stock,OBJECT_ID('dbo.FinanceRequests') AS Finance,OBJECT_ID('dbo.PurchaseInvoices') AS Purchases,OBJECT_ID('dbo.Customers') AS Customers,COL_LENGTH('dbo.Orders','OrderType') AS Parcel,OBJECT_ID('dbo.LoyaltyCoupons') AS Loyalty,COL_LENGTH('dbo.Orders','SuccessfulNumber') AS Numbering,OBJECT_ID('dbo.OnlineCheckouts') AS CustomerPortal,OBJECT_ID('dbo.CustomerGoogleAccounts') AS GoogleLogin,OBJECT_ID('dbo.CustomerOrderRequests') AS MobileOrders,COL_LENGTH('dbo.Orders','ServiceMode') AS ServiceMode,COL_LENGTH('dbo.LoyaltyOffers','IsDeleted') AS OfferEditing,COL_LENGTH('dbo.Orders','LoyaltyOfferId') AS OfferSelection,COL_LENGTH('dbo.MenuItems','HalfPrice') AS MenuSizes,COL_LENGTH('dbo.OrderItems','SizeCode') AS OrderSizes")
    if not info or not all(info.values()):
        raise ValueError('Database upgrade or permissions are incomplete. Ask the SQL administrator to run scripts 08,09,10,11,12,13,14,15,17,18,20,22,24,26,28 (and 01,02,03,06,07 for a new database).')


def initialize():
    """Explicit CLI operation, never performed by normal HTTP startup."""
    name = database_name()
    c = open_connection(master=True, autocommit=True)
    try:
        for filename in ['01_Create_VR_Kappi_Katte.sql', '02_Seed_VR_Kappi_Katte.sql',
                         '03_Billing_Procedures.sql', '06_FastAPI_Sessions.sql',
                         '08_Cashflow_Expenses_Inventory.sql', '10_Multi_Item_Purchases.sql', '12_Customers_Pending_Partial_Payments.sql', '14_Parcel_Orders.sql', '15_Offers_Loyalty.sql', '17_Successful_Order_Numbers.sql', '18_Customer_Portal.sql','20_Google_Customer_Login.sql','22_Counter_Mobile_Orders.sql','24_Offer_Editing.sql','26_Order_Offer_Selection.sql','28_Menu_Full_Half.sql','30_Coupon_Offer_End.sql']:
            source = (ROOT / 'outputs' / 'sql' / filename).read_text(encoding='utf-8-sig')
            source = source.replace('[VR_Kappi_Katte]', '[' + name + ']').replace("N'VR_Kappi_Katte'", "N'" + name + "'")
            for batch in re.split(r'^\s*GO\s*$', source, flags=re.MULTILINE | re.IGNORECASE):
                if batch.strip():
                    cursor = c.cursor()
                    try:
                        cursor.execute(batch)
                        while cursor.nextset():
                            pass
                    finally:
                        cursor.close()
    finally:
        c.close()
