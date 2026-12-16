# Kaapi Katte customer portal

Customer address: **https://kaapikatte.vrenterprisesmdg.in/customer**.

The receipt QR points only to this page. A scan never signs someone in or exposes a customer's mobile number, balance or coupon. Customers verify their own Indian mobile number with a six-digit SMS code, then see only their own rewards and online orders.

## What is included

- SMS OTP login through MSG91, independent of staff accounts. Five-minute codes, five verification attempts, 60-second resend interval and server-side SMS limits: five sends per mobile/hour, 20 per IP/hour and 100 per cafe/day. Failed send attempts count towards these limits. There is no default, displayed or developer-bypass OTP.
- Customer reward progress, earned coupons, expiry and currently enabled offers. Coupons are currently redeemed by staff at the counter. They are displayed, but not applied to online payments; this is stated before online checkout.
- Vegetarian takeaway pickup menu, server-priced cart, pickup name/notes, reviewed item/tax/packing totals and Razorpay Standard Checkout. No delivery, cash-on-delivery or recurring payments.
- Capture verification, signed webhooks, customer payment-status recovery and duplicate-resistant billing. A browser success callback does not itself mark an order paid.
- Staff **Online pickup orders** queue, kitchen tickets and bill printing, plus Preparing → Ready → Collected status visible to the customer. No automatic SMS/WhatsApp ready notification is sent.

## 1. Update the Dell without enabling providers

Back up `VR_Kappi_Katte` first. Stop the cafe app window with Ctrl+C, or stop its scheduled task if installed:

```powershell
Stop-ScheduledTask -TaskName "VR Kappi Katte Billing"
cd D:\VRKappiKatteGit
git pull --ff-only origin main
.\SETUP-DELL.bat
```

Setup installs the QR dependency and runs additive migration **18_Customer_Portal.sql** (plus any earlier missing migrations). The menu, prices, accounts, existing bills and loyalty data remain. No SMS or payment is sent by setup. Provider settings remain disabled by default.

If the cafe runs as a separate least-privilege Windows/SQL user, the SQL administrator must run script **19_Grant_Customer_Portal_Runtime_Access.sql**, replacing its `RuntimeUser` placeholder with the exact existing database user. The earlier loyalty runtime grants in script 16 must also be present. A runtime account that owns the database does not need these grants.

Restart using the scheduled task OR the manual launcher, not both:

```powershell
Start-ScheduledTask -TaskName "VR Kappi Katte Billing"
# Or, if no scheduled task is installed:
.\START-VR-KAPPI-KATTE.bat
```

Refresh staff browser with Ctrl+F5. Printed bills show a 30 mm black-and-white QR when the HTTPS public origin is configured. Until SMS is configured, the customer page clearly says sign-in is being set up. Scan an actual printed receipt with a phone before using it in the shop.

## 2. Create the provider accounts yourself

**MSG91:** create an account, complete the sender/template approvals required in its dashboard, create an OTP template containing `##OTP##`, and obtain its server auth key and OTP template ID. Use the OTP product's template ID, not an unrelated SMS-flow ID. Add SMS credit/limits in that account as needed. This code does not create, purchase or activate an MSG91 account for you.

**Razorpay:** create the merchant account, complete the provider's business activation and required business/policy information, and obtain test API credentials first. Configure automatic capture in the Razorpay dashboard. This code does not open a merchant account or activate live payments for you.

Keep all auth keys, API secrets, webhook secrets and `.env` files on the Dell. Do not paste them into chat, screenshots, Git or the browser's JavaScript. The customer receives only Razorpay's public key ID when starting a checkout.

## 3. Prove the flow in an isolated test installation

Use a separate checkout/folder, a unique `VR_Kappi_Katte_Test_<name>` database, a different port (for example 18096) and a separate staging HTTPS hostname/Cloudflare route. Do not change the existing production tunnel route or test against production sales data. Supply a separate staging public origin and the provider test webhook URL for that installation.

Online ordering in `test` mode is restricted by code to `VR_Kappi_Katte_Test_*` databases. Live mode is restricted to `VR_Kappi_Katte`. A production cafe database cannot accept simulated test payments, and a disposable test database cannot accept live payments. MSG91 SMS may still be a charged real message when testing; the app never invents a successful delivery or verification.

In that installation's `.env`, preserve its SQL settings and configure:

```ini
VR_COOKIE_SECURE=yes
VR_PUBLIC_ORIGIN=https://YOUR-STAGING-HOSTNAME
VR_CUSTOMER_PORTAL_ENABLED=yes
VR_PORTAL_RESTAURANT_ID=1
VR_MSG91_AUTH_KEY=YOUR_MSG91_SERVER_AUTH_KEY
VR_MSG91_TEMPLATE_ID=YOUR_MSG91_OTP_TEMPLATE_ID
VR_ONLINE_ORDERING_ENABLED=yes
VR_RAZORPAY_MODE=test
VR_RAZORPAY_KEY_ID=YOUR_RZP_TEST_KEY_ID
VR_RAZORPAY_KEY_SECRET=YOUR_TEST_KEY_SECRET
VR_RAZORPAY_WEBHOOK_SECRET=YOUR_TEST_WEBHOOK_SECRET
VR_ONLINE_PACKING_CHARGE=0.00
VR_SHOP_ADDRESS=YOUR_ACTUAL_PICKUP_ADDRESS
VR_SHOP_PHONE=YOUR_CUSTOMER_CONTACT_NUMBER
```

Confirm `VR_PORTAL_RESTAURANT_ID` using `SELECT RestaurantId,Name FROM dbo.Restaurants` on the intended database. It identifies this shop, not a customer or user account.

In Razorpay's matching **Test** dashboard, add the webhook:

```text
https://YOUR-STAGING-HOSTNAME/api/customer/payments/webhook
```

Subscribe to **payment.captured** and use the same random webhook secret saved in `.env`. Use a webhook secret distinct from the API key secret. The endpoint must be reachable by Razorpay over HTTPS without an interactive Cloudflare login or browser challenge. All other shop routes remain as they are. Verify delivery and the signature check with the Razorpay test dashboard.

Test a verified mobile login, another customer's data isolation, cart quantity changes, price/tax/packing review, successful capture, failed/cancelled payment, lost callback followed by status recovery, duplicate webhook and stock-shortfall recovery. Check pickup statuses from staff and customer devices. Use gateway test transactions, never real card/UPI credentials in test mode.

Automated tests: install `requirements-dev.txt`, then `python -m pytest -q`. SQL integration tests require `VR_RUN_SQL_TESTS=1`, appropriate database-creation permissions and a reachable SQL Server; they create uniquely named disposable test databases. Provider adapters are mocked in the automated suite: those tests never send SMS or charge money. Run `node --test tests/customer-session.test.js tests/receipt.test.js tests/purchase-math.test.js tests/service-worker.test.js` for receipt checks.

## 4. Enable production after testing

On the production Dell installation, keep:

```ini
VR_DATABASE=VR_Kappi_Katte
VR_HOST=127.0.0.1
VR_PORT=8096
VR_COOKIE_SECURE=yes
VR_PUBLIC_ORIGIN=https://kaapikatte.vrenterprisesmdg.in
```

Set the portal and ordering flags to `yes`, use **live** Razorpay keys with `VR_RAZORPAY_MODE=live`, enter the real pickup address/contact, and add this webhook in the **Live** dashboard:

```text
https://kaapikatte.vrenterprisesmdg.in/api/customer/payments/webhook
```

The existing Cloudflare route to `http://127.0.0.1:8096` covers these paths; a second production tunnel is unnecessary. Restart the cafe app/task after editing `.env` and test the actual public page from a phone. Provider account activation, SMS delivery, capture/webhook delivery and the physical QR scan still need verification on the Dell.

To offer only loyalty lookup first, enable `VR_CUSTOMER_PORTAL_ENABLED=yes` with working MSG91 settings and leave `VR_ONLINE_ORDERING_ENABLED=no`.

## Payment and operational behaviour

- Cart prices, taxes, availability and totals are taken from SQL on the server. Checkout quotes expire after 15 minutes. A late payment is retained as captured but needs an owner/admin to explicitly **Honor saved total**, or arrange a refund externally with Razorpay. The gateway payment's authoritative initiation timestamp determines whether it met the quote deadline.
- Open payment checkouts are not billed sales and do not take successful order numbers. A confirmed captured payment creates one immutable paid parcel bill, consumes stock once and awards eligible loyalty stamps through the existing billing logic. Stamps are credited when bill import succeeds under the then-enabled loyalty programmes; no historic bills are retroactively credited.
- Gateway receipts are recorded as **ONLINE**, distinct from counter Cash/UPI/Card. Reports show gross confirmed receipts, not Razorpay settlement balances or fees. The collection date is the first server-confirmed capture date, even if bill/stock import is retried later.
- If capture succeeds but stock/bill import fails, the captured receipt persists separately. The customer sees **Payment received · Shop confirming** and must not pay again. Staff see the cause in Online pickup orders, correct stock/setup, then use **Retry payment / bill sync**. This does not charge the customer again. Paid checkouts cannot be edited as open counter orders.
- Payment callbacks, webhooks and retries converge on the same checkout/payment. Missing browser callbacks are recoverable by **My orders → Check payment** or by the signed webhook. Configure and monitor the webhook before accepting orders.
- A pickup status transition is not proof of a physical collection or a message delivery. Staff must actually prepare and hand over the order. The customer page refreshes order status every 15 seconds while My orders is visible.
- There is no automated refund or chargeback reconciliation in this version. Refunds/disputes must be managed in Razorpay and reconciled by the owner; issuing a gateway refund does not reverse a paid bill, ingredient consumption or loyalty stamps automatically. Do not mark a refunded order as collected or create a second bill to conceal it.
- Failed/cancelled payment attempts remain as pending checkouts, not sales. Customers can recover status and resume an unexpired checkout. No card data, UPI PIN, SMS OTP value or provider secret is stored by this app. Customer session tokens are hashed in SQL, expire after seven days, and are bound to the verified mobile number.

Provider references: [MSG91 Send OTP](https://docs.msg91.com/en/otp/sendotp), [MSG91 Verify OTP](https://docs.msg91.com/otp/verify-otp), [Razorpay Standard Checkout](https://razorpay.com/docs/payments/payment-gateway/web-integration/standard/integration-steps/), [Razorpay webhook validation](https://razorpay.com/docs/webhooks/validate-test/).
