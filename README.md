# Kaapi Katte Billing

Walk-in and takeaway orders use counter billing without tables. Linked customers can submit mobile orders for staff verification and counter payment without Razorpay. The customer portal includes their counter bill history and eligible loyalty earnings. See [Customer portal setup](CUSTOMER-PORTAL-SETUP.md#walk-in-takeaway-and-counter-payment) for updating the Dell with SQL migration 22.

Independent cafe edition built from the local KK Dhaba application. Python/FastAPI and SQL Server with Windows Authentication; a browser counter for desktop and mobile.

Owners can edit or archive offers; customer rewards use revealed/masked coffee stamp cards. Update setup applies SQL migration 24. Used offer earning terms remain fixed to preserve existing progress.

Customers and staff can select stamp programmes and available redemption codes during ordering. Setup migration 26 saves the earning selection on the order; coupon mobile requests are verified and paid at the counter. **Check order stamps** explains existing finalised bills without changing them.

Full/Half prices can be configured under one item. The supplied cafe-menu preview includes Tea Full ₹10/Half ₹6, single-size Filter Coffee, Egg Maggi, Corn Cheese Maggi and confirmed combos. Run setup migration 28, then Menu manager → Load cafe menu list to review/import.

## Features

- Add/edit menu items, serving units, prices, tax rates and availability; Excel menu import with preview.
- Walk-in and takeaway counter without tables, with independent orders, takeaway packing charges, kitchen tickets and printable bills.
- Cash, UPI and card receipt recording; partial payments, pending balances and customer details.
- Sales and collection reports, CSV exports, expenses, cash flow, purchases, stock and recipes.
- Staff, owner and administrator permissions, password protection and audit records.
- Installable browser interface, responsive mobile counter and 48/58/72 mm receipt layouts.
- Receipt QR, customer Google login, private rewards lookup and Razorpay pickup ordering (provider accounts/configuration required).

## Install on the Dell

Use a NEW folder such as D:\VRKappiKatte. Do not copy the KK Dhaba .env, data directory or database.

1. Install Python 3.11+, SQL Server and ODBC Driver 17 for SQL Server, as with KK Dhaba.
2. Run SETUP-DELL.bat under a Windows account allowed to create the new database. Edit .env if the SQL instance is not localhost.
3. Setup creates VR_Kappi_Katte and asks for passwords for vr_owner, vr_staff and vr_admin. No default passwords exist.
4. Run START-VR-KAPPI-KATTE.bat, then open http://localhost:8096.
5. Sign in as vr_admin and configure initial access under Monthly plan. The inherited subscription feature requires explicit access dates before new items can be ordered. No paid renewal is invented.
6. Sign in as vr_owner. Use Menu manager to add items or edit the sample menu. Sample prices are illustrative; items start disabled, with zero tax. Confirm and enable the actual menu.
7. Set printer width under Counter settings. The app opens directly to Counter billing; choose Walk-in or Takeaway to begin.
8. Test a kitchen ticket, takeaway bill, cash/UPI settlement and pending payment before live use.

## Bluetooth receipt printer

The default printable width is 48 mm, matching the requested Bluetooth paper-roll printer. Counter settings can save 48, 58 or 72 mm per browser. Receipts grow vertically with the order.

Pair the printer on the counter device and install its vendor driver or print service. Printing opens the browser/system print dialog. Select the printer, the appropriate roll size, 100% scale and disable browser headers/footers. Physical printing has not been tested. Bluetooth models that only accept raw ESC/POS require a compatible vendor print service or a later printer bridge; browser pairing alone does not provide silent/direct printing.

## Hosting and startup

Local port: 8096. START-LAN.bat permits access on a trusted private LAN. The database name guard rejects KK_Dhaba, protecting the other shop even if the wrong database name is supplied.

For background startup, run INSTALL-AUTOSTART.ps1 in Administrator PowerShell as the Windows account with SQL access. It creates the separate task `Kaapi Katte Billing` and logs to data/logs/autostart.log. The supervisor binds to loopback port 8096.

Remote HTTPS is NOT configured. kappikatte.example.com is a placeholder. Arrange a real hostname and a separate route to http://127.0.0.1:8096 in the Dell's existing shared tunnel. Do not replace the other shops' routes. Set VR_PUBLIC_ORIGIN and VR_COOKIE_SECURE=yes in .env before remote use. The optional fixed-tunnel scripts are inherited tools and need the actual hostname configured first.

## Git and backups

Source repository: https://github.com/Vhadegar/vr-kappi-katte (main branch). Clone on the Dell with `git clone https://github.com/Vhadegar/vr-kappi-katte.git D:\VRKappiKatte`. Commit source and deployment scripts; .env, runtime data, secrets and SQL backups are excluded by .gitignore. Git is not a sales-data backup.

Back up VR_Kappi_Katte separately using SQL Server backup jobs or outputs/sql/05_Backup_Template.sql. Review and set the server backup location. Keep a second copy off the Dell and verify restore procedures.

## Validation and limits

Run `python -m pytest -q` with requirements-dev.txt installed and `node --test tests/purchase-math.test.js tests/service-worker.test.js`.

SQL integration tests require an explicitly configured VR_Kappi_Katte_Test_* database; they skip without it. Unit/API tests do not establish that the Dell database, printer or tunnel works. This checkout has not been deployed to the Dell. Payments are recorded after receipt; no payment gateway is integrated. The inherited receipt format is not a complete statutory GST invoice implementation.

## Takeaway counter update

Table navigation and table-count settings are removed on desktop and mobile. Existing historical records remain in the database. No SQL migration is required. Pull main in the Git checkout, restart the cafe app and refresh the browser.

The shop name is Kaapi Katte (ಕಾಫಿ ಕಟ್ಟೆ). Menu creation and Excel imports accept only Veg and Beverages. Existing non-vegetarian/alcohol menu records are excluded from the counter; historical bill lines remain readable. Technical database and account names are retained for existing installations.

## Offers, loyalty stamps and coupons

Owners/admins use **Offers & loyalty → Create an offer**. Staff can look up customer rewards and redeem them, but cannot create or pause an offer.

- **Buy items → earn a coupon**: select exactly which menu items count (Filter Coffee, Instant Coffee, or any selected set), the target (for example 10 paid items), start/end dates, and coupon validity in days. Select a reward of one free menu item, a fixed rupee discount or a percentage discount. Minimum item subtotal is optional.
- **Festival offer**: choose a unique code, dates and the same reward types. Each saved customer can redeem that festival code once. A different festival needs a different code. Festival codes are not automatically applied to bills.
- Save customer name and mobile number using **Customer details** before settlement. India numbers entered as `+91 98765 43210` and `9876543210` use the same mobile identity. Existing duplicate customer records with these variants need an owner's review; the app does not silently merge customers.
- Only fully paid bills earn stamps, with positive-price qualifying item quantities. Free reward items, zero-price items and fully discounted item subtotals never earn stamps. Partial/pending bills earn only when fully collected, if the offer is enabled and within its dates at collection time. The order must have been opened after the offer was created. No old bills are retrospectively credited. Dates use India time on the SQL server; backdating a receipt does not backdate the loyalty offer window.
- Targets repeat: 23 paid items on a buy-10 programme earn two single-use coupons with three stamps towards the next coupon. Multiple enabled programmes can each award stamps if their selected items overlap.
- An earned coupon snapshots its original terms and expires on its saved expiry date, even if its programme is later paused or ends. Terms cannot be edited; pause the old programme and create a new one for different items, targets or rewards. New programmes start with zero stamps. Unfinished progress stays in the old programme and is not transferred.
- **Loyalty / coupons** on an open order shows progress, available coupons and festival codes. Apply one coupon per bill. A free-item coupon adds one separate zero-price item, which still participates in kitchen and stock handling. Fixed/percentage coupons apply to item subtotal, excluding packing; existing item-tax calculations apply. Percentage discounts recalculate when quantities change. Manual discounts cannot be stacked with coupons.
- Coupons are reserved immediately on the open order. They cannot be used at another counter while reserved. **Remove coupon** releases the reservation; the owner can also cancel the order. A kitchen-sent free item cannot be removed individually. An expired coupon or unmet minimum spend blocks finalisation until removed or the order is cancelled.
- Finalising a bill consumes its coupon, including when the bill is moved to pending. Subsequent payment receipts do not consume it again. Pausing a festival prevents new applications; an already reserved festival coupon is honoured until its expiry. Coupons are tied to the saved customer; remove a reservation before changing the customer. Mobile numbers with loyalty history cannot be reassigned through bill editing.
- Receipts show the applied coupon, free reward lines, stamps earned and new coupon codes. The customer lookup shows stamp history and coupon expiry, reservation and redemption status. There are no automated WhatsApp/SMS messages or payment-gateway integrations.

### Dell upgrade for offers

Back up `VR_Kappi_Katte` in SSMS first. Stop the cafe app (Ctrl+C), or stop its automatic task:

```powershell
Stop-ScheduledTask -TaskName "VR Kappi Katte Billing"
cd D:\VRKappiKatteGit
git pull --ff-only origin main
.\SETUP-DELL.bat
```

The stop command is only needed if the task is installed. Setup runs the additive `outputs/sql/15_Offers_Loyalty.sql` migration and preserves menu, prices, bills, passwords and plan settings. Run setup using a Windows/SQL account allowed to update the schema. Existing starter passwords are preserved. Alternatively, the SQL administrator can run script 15 directly in SSMS.

For a separate least-privilege runtime account, the administrator must also run script 16 after replacing `RuntimeUser` with the actual existing database user. Do not use another shop's database or a guessed Windows account name.

Then restart the scheduled task with `Start-ScheduledTask -TaskName "VR Kappi Katte Billing"`, or run `START-VR-KAPPI-KATTE.bat` manually. Use one method at a time. Refresh the browser with Ctrl+F5. Start with no enabled offers; the owner explicitly creates each scheme.

Before live use, verify on an isolated test database: pay for 10 qualifying items with a mobile number, look up the new coupon, redeem it on the next order and confirm it cannot be used again. Check a partial payment, cancellation, expiry and festival discount too. This release's SQL integration tests require `VR_RUN_SQL_TESTS=1` with a reachable SQL Server; they use uniquely named disposable `VR_Kappi_Katte_Test_*` databases and never the live cafe database.

The earlier sample-order reset SQL predates loyalty. Do not reuse it after enabling offers: earnings and coupons now reference orders. Use a separately reviewed reset if test loyalty data needs clearing.


## Successful order numbering

Visible order numbers advance only when a bill is finalised (paid, or explicitly moved to pending). Example: after successful order 10, a cancelled draft does not consume 11; the next draft shows 11. Cancelled history remains available without a successful order number. Permanent SQL OrderId values and all foreign-key links are retained.

Open-order numbers are provisional. If several orders are open, their draft numbers follow the current open-order list. Final numbers are assigned in finalisation order under the existing cafe transaction lock. Draft numbers can change when another draft is cancelled or finalised first; finalized numbers do not change. Collecting the balance of a pending bill does not take another number. Bill/invoice numbers remain their existing separate sequence.

Update with the cafe app/task stopped, back up the database, pull main, and run SETUP-DELL.bat (or run outputs/sql/17_Successful_Order_Numbers.sql in SSMS as the schema administrator). Restart the app/task and refresh the browser. Script 17 gives existing paid/pending orders consecutive successful numbers and preserves bills, customer details, coupons, menu, stock and accounts. It is repeatable and preserves already assigned successful numbers. No identity reseeding or transaction deletion is performed.

## Customer QR, Google login and pickup payments

See [CUSTOMER-PORTAL-SETUP.md](CUSTOMER-PORTAL-SETUP.md) for the additive database migration, Google/Razorpay setup, isolated test installation, webhook and activation steps. The customer URL is https://kaapikatte.vrenterprisesmdg.in/customer. Google sign-in and ordering stay disabled until explicitly configured. Coupon redemption remains at the cafe counter; the portal shows earned coupons and current offers.

Google login replaces SMS login. Customers generate a five-minute linking code; staff use Offers & loyalty → Link Google customer to attach the existing mobile record. See CUSTOMER-PORTAL-SETUP.md for the Google Client ID and migration 20/optional grants 21.
