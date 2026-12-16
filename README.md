# Kaapi Katte Billing

Independent cafe edition built from the local KK Dhaba application. Python/FastAPI and SQL Server with Windows Authentication; a browser counter for desktop and mobile.

## Features

- Add/edit menu items, serving units, prices, tax rates and availability; Excel menu import with preview.
- Takeaway-only counter with independent orders, packing charges, kitchen tickets and printable bills.
- Cash, UPI and card receipt recording; partial payments, pending balances and customer details.
- Sales and collection reports, CSV exports, expenses, cash flow, purchases, stock and recipes.
- Staff, owner and administrator permissions, password protection and audit records.
- Installable browser interface, responsive mobile counter and 48/58/72 mm receipt layouts.

## Install on the Dell

Use a NEW folder such as D:\VRKappiKatte. Do not copy the KK Dhaba .env, data directory or database.

1. Install Python 3.11+, SQL Server and ODBC Driver 17 for SQL Server, as with KK Dhaba.
2. Run SETUP-DELL.bat under a Windows account allowed to create the new database. Edit .env if the SQL instance is not localhost.
3. Setup creates VR_Kappi_Katte and asks for passwords for vr_owner, vr_staff and vr_admin. No default passwords exist.
4. Run START-VR-KAPPI-KATTE.bat, then open http://localhost:8096.
5. Sign in as vr_admin and configure initial access under Monthly plan. The inherited subscription feature requires explicit access dates before new items can be ordered. No paid renewal is invented.
6. Sign in as vr_owner. Use Menu manager to add items or edit the sample menu. Sample prices are illustrative; items start disabled, with zero tax. Confirm and enable the actual menu.
7. Set printer width under Counter settings. The app opens directly to Takeaway billing; select New order to begin.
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
