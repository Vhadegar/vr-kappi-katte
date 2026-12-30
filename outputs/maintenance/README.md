# Clear confirmed sample orders before shop opening

The user confirmed that every order/payment/loyalty reward is sample data. This maintenance operation is separate from SETUP-DELL and is never an automatic migration. Run once on the Dell before recording real sales.

From the actual cafe checkout in Administrator PowerShell:

```powershell
cd D:\VRKappiKatte
git pull --ff-only origin main
powershell -NoProfile -ExecutionPolicy Bypass -File .\RESET-SAMPLE-ORDERS.ps1
```

The runner verifies the scheduled task uses this checkout, stops that task, and stops a remaining port-8096 child only when its executable is this checkout's `.venv\Scripts\python.exe` and its command is the cafe app. It never stops the shared Cloudflare service, SQL Server, JRK Mart or another checkout. An unexpected listener blocks execution. SQL Windows Authentication uses the Dell user's existing account.

SQL creates a unique COPY_ONLY/CHECKSUM backup in SQL Server's default backup directory, then runs RESTORE VERIFYONLY before any deletion. The verified backup path is printed. If SQL backup permissions or the default directory are unavailable, reset fails with data unchanged and the cafe remains stopped for inspection. Any live Razorpay checkout (including pending) blocks the reset; payments cannot be presumed fictional just because a bill was used for testing. Non-recipe stock records referencing orders also block it for review.

Deletes all sample orders/lines, bills, order payments, kitchen tickets, mobile requests, test-mode gateway checkouts, loyalty earnings and coupons. Removing only order-linked RECIPE stock movements restores the pre-order stock ledger. Opening stock, purchases, non-order adjustments, expenses, cash opening entries, recipes, menu/prices/sizes, offers and plan settings remain. Customer records, permanent Google-mobile links and staff accounts/passwords remain. Sessions and unfinished sign-in/link codes are revoked to prevent stale browsers retrying sample operations; sign in again afterward.

Foreign keys stay enabled. Deletes run in one transaction with rollback on failure. An audit marker and old audit history are retained. Finance idempotency records remain, including purchase/expense requests. Visible order numbers restart at **1** because SuccessfulNumber is derived from remaining orders; BillId is reseeded so the next bill is **KK00000001**. Internal OrderIds and other internal IDs deliberately continue to avoid reusing old audit/request references. No completed bill or real payment is created by the reset.

On success the existing cafe task starts once. Refresh all browsers and sign in again. If no task exists, the runner leaves instructions to start the manual launcher once. If an error occurs it leaves the cafe stopped and prints the failure; no automatic retry can perform another reset. `scripts/reset_sample_orders.py` without `--execute` shows counts only. The SQL file itself defaults to preview, requires a verified backup for production, and is not part of database initialization.

Validation: the Python runner compiles and the PowerShell script is parsed locally. The opt-in SQL integration tests use only disposable `VR_Kappi_Katte_Test_*` databases and test preview, child-row cleanup, preserving configuration/customer links, restoring stock, identity restart and refusal of live gateway records. These tests require a reachable SQL Server. No production database was reset from this development workspace.
