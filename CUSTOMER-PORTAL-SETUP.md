# Kaapi Katte customer portal — Google login

Customer page: **https://kaapikatte.vrenterprisesmdg.in/customer**.

Google login replaces paid SMS OTP. The app no longer sends SMS or uses MSG91 credentials. The receipt QR contains only the portal URL. Google verifies the Google account; staff verify and link the mobile number in person. There is no automatic mobile-account claim by email, name or a typed phone number.

## Update the Dell

Back up `VR_Kappi_Katte`. Stop the cafe app window (Ctrl+C), or stop the scheduled task if installed:

```powershell
Stop-ScheduledTask -TaskName "VR Kappi Katte Billing"
cd D:\VRKappiKatteGit
git pull --ff-only origin main
.\SETUP-DELL.bat
```

Setup installs Google's token-verification library and applies additive migrations **20_Google_Customer_Login.sql** and **22_Counter_Mobile_Orders.sql**, plus earlier missing migrations. Existing menu, prices, customer IDs, stamps, coupons, bills and payments are preserved. Legacy SMS session tables are retained but no longer authenticate customer requests. Customers need to sign in with Google; staff passwords remain the same.

For a separate least-privilege runtime SQL account, the administrator should run script **21_Grant_Google_Login_Runtime_Access.sql**, replacing its placeholder with the actual existing database user. Earlier grants for billing, loyalty and online ordering must also be present. A runtime database owner does not need those grant scripts.

## Configure Google once

1. Open [Google Cloud Console](https://console.cloud.google.com/) and create/select the cafe project.
2. In Google Auth Platform, configure Branding as **Kaapi Katte**, with your real support email and authorised domain `vrenterprisesmdg.in`. Set the homepage to the customer page. Review the app's factual [customer privacy page](https://kaapikatte.vrenterprisesmdg.in/customer/privacy) before using it as your privacy-policy link.
3. Create an OAuth client of type **Web application**. Add this **Authorized JavaScript origin**, without a path:

   ```text
   https://kaapikatte.vrenterprisesmdg.in
   ```

4. Copy the **Client ID**, ending in `.apps.googleusercontent.com`. This integration uses a JavaScript callback, not a redirect URI or client secret.
5. While testing, allow your test users in the console. Before customer rollout, configure the appropriate external audience and complete any Google publishing/verification prompts. Only basic sign-in profile/email information is needed; no Gmail or Drive access.

[Google's official setup instructions](https://developers.google.com/identity/gsi/web/guides/get-google-api-clientid).

In the Dell `.env`, preserve its SQL settings and add:

```ini
VR_COOKIE_SECURE=yes
VR_PUBLIC_ORIGIN=https://kaapikatte.vrenterprisesmdg.in
VR_CUSTOMER_PORTAL_ENABLED=yes
VR_PORTAL_RESTAURANT_ID=1
VR_GOOGLE_CLIENT_ID=YOUR_WEB_CLIENT_ID.apps.googleusercontent.com
VR_ONLINE_ORDERING_ENABLED=no
```

Confirm the restaurant ID using `SELECT RestaurantId,Name FROM dbo.Restaurants` in this database. Existing `VR_MSG91_AUTH_KEY` and `VR_MSG91_TEMPLATE_ID` values are unused and may be removed. Google Client ID is public configuration; Google passwords and a Google OAuth client secret are not required by this app.

Restart using the task OR manual launcher, not both:

```powershell
Start-ScheduledTask -TaskName "VR Kappi Katte Billing"
# Or when automatic startup is not installed:
.\START-VR-KAPPI-KATTE.bat
```

Refresh with Ctrl+F5. No tunnel change is needed: the existing public hostname still routes to loopback port 8096.

## Link an existing mobile account at the counter

1. Customer scans the receipt QR and selects **Continue with Google**.
2. On the customer page, they select **Create linking code** and show it to staff. It expires after five minutes. A fresh code invalidates the older code.
3. Staff open **Offers & loyalty → Link Google customer**.
4. Staff enter the code and the customer's actual mobile number, then select **Preview link**.
5. Staff check the Google email/name and saved customer name/mobile with the customer, tick the in-person confirmation and select **Confirm account link**.
6. Customer selects **Staff linked it? Refresh my account**.

The existing `CustomerId` is linked; loyalty records are not moved, copied or reset. For a new mobile number, staff create a new customer record. Customers can browse the menu before linking, but rewards, order history and submitting orders require the staff-approved mobile link.

One mobile/customer record can be linked to one Google account. Staff cannot overwrite an existing link. The owner/admin may use **Check existing mobile link → Unlink after owner review**, with a reason, to correct a mistake. Unlinking signs that Google account out, preserves the mobile's history, and allows a fresh in-person link. It does not transfer rewards between different mobile numbers. Linked mobile numbers cannot be changed through bill editing.

## Walk-in, takeaway and counter payment

No table numbers are used. Staff counter billing has **Walk-in** and **Takeaway** new-order buttons. Walk-in means the customer has the food/drink at the shop, standing or sitting; it has no packing charge. Takeaway allows a packing charge. Existing orders default to takeaway; no past bills or balances are changed.

A linked customer chooses their items, Walk-in or Takeaway, then **Send order to staff · Pay at counter**. This works with `VR_ONLINE_ORDERING_ENABLED=no` and requires no Razorpay account. The request is unpaid and earns no stamps. Its estimate is calculated from SQL menu prices; customer-entered totals are ignored.

Staff open **Mobile orders**, choose **Verify & accept** (or reject with a reason), then **Open counter order / collect payment**. Acceptance creates one editable unpaid counter order, preserving the linked CustomerId. Prices and availability are rechecked; changed quotes must be rejected and resubmitted. Staff may apply counter coupons and collect Cash/UPI/Card using the normal bill flow. Approval retries cannot create a second order. A pending request count appears in the staff navigation and refreshes with counter state; keep the staff app open. This is polling, not SMS or background push.

**My orders** includes the latest 100 mobile requests and 100 ordinary counter bills saved to the linked CustomerId, including previous counter sales. Gateway checkouts are shown separately without duplicating their bills. Customer order/reward pages refresh every 15 seconds while visible. Eligible fully paid bills earn configured stamps exactly once, regardless of whether staff or the customer started the order. Partial payments, cancelled bills, free items and nonqualifying menu items do not earn stamps. Staff must select the saved customer or enter their correct mobile before payment: anonymous walk-in sales cannot be matched to a Google account automatically. This change does not invent rewards for old anonymous bills or apply newly created offers to past sales.

Back up SQL and run `SETUP-DELL.bat` after pulling this update to apply migration **22**. For an existing least-privilege runtime SQL user, the administrator can apply optional **23_Grant_Mobile_Order_Runtime_Access.sql** with the actual database user substituted. Restart only the cafe app/task. Google and the Cloudflare tunnel keep their existing configuration.

## Rewards and pickup orders

Customers see their own stamp progress, coupons and active offers. Coupon redemption is currently performed by staff at the counter; online checkout does not apply coupons. SMS/WhatsApp notifications are not sent.

The optional Razorpay pickup integration remains separate from staff-reviewed counter orders and login. To enable it after testing, configure the real pickup address/contact and:

```ini
VR_ONLINE_ORDERING_ENABLED=yes
VR_RAZORPAY_MODE=live
VR_RAZORPAY_KEY_ID=YOUR_RZP_LIVE_KEY_ID
VR_RAZORPAY_KEY_SECRET=YOUR_LIVE_KEY_SECRET
VR_RAZORPAY_WEBHOOK_SECRET=YOUR_LIVE_WEBHOOK_SECRET
VR_ONLINE_PACKING_CHARGE=0.00
VR_SHOP_ADDRESS=YOUR_ACTUAL_PICKUP_ADDRESS
VR_SHOP_PHONE=YOUR_CUSTOMER_CONTACT_NUMBER
```

Complete Razorpay merchant activation, configure automatic capture, and subscribe to **payment.captured** at:

```text
https://kaapikatte.vrenterprisesmdg.in/api/customer/payments/webhook
```

Use a webhook secret different from the API key secret. Provider secrets stay in `.env`, not chat, screenshots, Git or browser JavaScript. Google login does not remove payment gateway charges.

For gateway testing use a separate checkout, a unique `VR_Kappi_Katte_Test_*` database, a different port, a separate staging HTTPS hostname/Cloudflare route and its authorised Google origin. Test keys are restricted to isolated test databases; live keys to `VR_Kappi_Katte`. Do not switch the production tunnel to a test app. Use the matching test/live webhook secret and URL.

## Payment behaviour and limits

- Server SQL menu data determines prices, item tax, availability and packing. The customer reviews totals before payment. Quotes expire after 15 minutes; a late captured payment requires owner approval of the saved total or an externally arranged refund.
- Only a server-confirmed captured Razorpay payment produces a paid bill. Browser callbacks and webhook retries converge on the same checkout/payment, so they cannot create duplicate bills or duplicate loyalty stamps.
- If payment capture succeeds but bill/stock import fails, the receipt stays recorded as **Payment received · Shop confirming**. Staff see the cause under **Online pickup orders**, correct the issue, then select **Retry payment / bill sync**. This does not charge again.
- Staff mark paid orders Preparing → Ready → Collected; customers see the status, refreshed while My orders is open. Kitchen tickets consume no additional stock after settlement.
- Online receipts are labelled **ONLINE** separately from counter Cash/UPI/Card. Collection reports use the first server-confirmed capture date and show gross receipts, not settlement balances or gateway fees.
- There is no automated refund/chargeback reconciliation. Manage refunds in Razorpay and reconcile them with the owner; refunds do not automatically reverse a paid bill, stock usage or loyalty stamps.
- Google sessions expire after seven days and use hashed opaque tokens in SQL. Google ID tokens are verified on the server for signature, audience, issuer and expiry, with a single-use browser-bound nonce. A sign-in request allows five verification attempts. No Google password, payment card details or UPI PIN is stored.
- Linking codes are stored only as hashes. Each account can request up to ten codes/hour with a 30-second interval. Staff approvals and owner unlink operations are audited. Account links are never inferred from Google email or user-supplied mobile input.

## Validate before customer rollout

Test actual Google login and popup behaviour on desktop and phone, then staff linking to an existing customer with stamps/coupons. Verify that another Google account cannot claim the same mobile, unlinked accounts cannot read rewards/orders, and owner unlinking signs the prior account out. Scan an actual printed QR.

Install `requirements-dev.txt`, then run `python -m pytest -q` and `node --test tests/customer-session.test.js tests/receipt.test.js tests/purchase-math.test.js tests/service-worker.test.js`. SQL tests require `VR_RUN_SQL_TESTS=1` and a reachable server; they create disposable isolated databases. External identity/payment adapters are mocked in SQL tests; real Google login, gateway capture and webhook delivery still need end-to-end testing with configured accounts.

Provider references: [Google token verification](https://developers.google.com/identity/gsi/web/guides/verify-google-id-token), [Razorpay integration](https://razorpay.com/docs/payments/payment-gateway/web-integration/standard/integration-steps/), [Razorpay webhook verification](https://razorpay.com/docs/webhooks/validate-test/).

## Edit offers and coffee stamp cards

After pulling this update, back up SQL, stop the cafe app and run `SETUP-DELL.bat` to apply additive migration **24_Offer_Editing.sql**. A least-privilege runtime user also needs the updated optional **16_Grant_Offers_Runtime_Access.sql** (with its existing database user name substituted); editing an unused offer replaces its qualifying-item rows.

Owners/admins see **Edit** and **Delete** on each offer. Edit the name and dates, or change an unused offer's target to **5**, choose **Filter Coffee**, and choose its reward. Once any customer has stamps or a coupon, earning/reward terms are locked; use a new offer to change those terms. Name/date changes preserve the offer's CustomerId-based progress and existing coupon terms. New offers default to five qualifying paid items and an end date 30 days after today. Editing an old offer does not automatically extend its dates: choose the dates explicitly. Paused offers must also be enabled to earn.

Delete is an archive: it hides and disables the offer without deleting stamps, coupons or billing records. Earned stamp coupons keep their saved terms and expiry; festival codes stop working. Deleted festival codes remain reserved and cannot be reused for a different scheme.

Customer My rewards and staff reward lookup both show a coffee stamp card. After the first eligible paid coffee on a five-item scheme, one space is revealed and four remain masked. Spaces are unlocked from verified SQL earnings, never by clicking or scratching the browser. After five paid items, a coupon is earned and the next card starts at zero. Large targets show at most 50 visual spaces plus the numeric count. Existing inactive offers still show their dates; extending dates does not retrospectively award stamps for earlier excluded sales. The previously reported missing stamp still requires checking the affected paid bill and offer timing.

## Recover missing stamps and verify the running checkout

If Edit/Delete or the five-coffee card is missing, verify the running installation before changing data. A Dell may have both `D:\VRKappiKatte` and `D:\VRKappiKatteGit`; the scheduled task and port 8096 may still use an older copy. Run `CHECK-INSTALLATION.ps1` from the updated Git checkout. It is read-only: it prints the current commit, task working directory, listener executable/command and local `/api/build` marker. It does not kill processes, change the tunnel or print `.env`. A current build reports `loyalty-sync-2026-12-v1`; a 404 means the responding server does not have this endpoint. Inspect the task folder and update the actual checkout; do not copy an older `.env` over the production configuration. Stop the existing cafe task before setup, then start only that task. Do not start the manual launcher as well. This workspace cannot verify the Dell's production process remotely.

Owners/admins can open **Offers & loyalty → Sync paid orders**. First Edit the stamp offer to target five, select Filter Coffee, set dates including today and enable it. Enter the customer's saved mobile, choose that offer and select the **payment-date** range covering the old purchase. Preview shows only this customer's PAID bills with sufficient recorded payments, paid qualifying item quantities and a positive paid item subtotal. Pending/cancelled bills, free reward lines, fully discounted subtotals and bills already credited for that same offer are excluded. If no bills qualify, check My orders/Bills & sales for the actual PAID bill, customer and menu item identity.

This is an explicit recovery action: it applies the selected offer's current earning rules to the owner's chosen past dates, even if the order predates the offer's creation. It does not silently change historical sales or credit all customers. Select at most 366 days and 200 matching bills per preview; narrow the dates for larger histories. Review the list and tick the approval box before **Confirm & sync stamps**. The server rechecks the preview and serializes updates, skips existing offer/order earnings, audits the recovery and handles retries without duplicate stamps. Any newly earned coupon starts its saved validity period today. Refresh customer rewards after success. No new bill, payment or stock movement is created. No additional SQL migration is required beyond migration 24.

Do not enter the offer name such as Coffee in the coupon field. Paid purchases earn stamps; coupons are redeemed using their code. Festival offers now have **Use festival code** buttons in staff reward lookup. Earned coupons appear after reaching the target, for example after five qualifying paid coffees. Applying a festival free-coffee coupon does not award a paid-coffee stamp.

## Choose offers while ordering

This release requires additive SQL migration **26_Order_Offer_Selection.sql**. Stop the cafe task, back up the database, pull in the task's actual working folder, run `SETUP-DELL.bat`, then start the task once and refresh both pages. `/api/build` now reports `order-offers-2026-12-v2`. No new optional SQL grants are needed beyond the existing order read/update permissions.

The linked customer's cart has two selectors: **Earn stamps** (active programmes matching at least one paid item in the cart) and **Redeem a coupon / festival offer** (their available unexpired codes meeting the current item-subtotal minimum). Automatic earning remains the default for legacy compatibility. Selecting a programme stores its ID on the order and earns only that programme when the bill is fully paid and the programme is active. An explicit selection can be made on an older open draft even if the programme was created after the draft; this removes the legacy automatic-earning creation-time exclusion for that deliberate selection. It does not retroactively stamp already paid orders.

Staff counter billing has **Choose customer offers / coupons**. Save the customer mobile, add items, select the programme and save it. Earned coupons and festival codes have redemption buttons. Stamps and coupon redemption are separate: one coupon per bill, no stamp on a free reward line or fully discounted item subtotal. A programme's earning terms are locked once selected on an order/mobile request/checkout, or once stamps/coupons exist, so its target cannot change silently after a customer chooses it. Name/dates remain editable; a new scheme is needed to change protected rules.

Mobile order requests carry the programme and requested coupon to the staff queue. Acceptance rechecks the programme, menu, availability, coupon ownership, expiry and minimum spend; it reserves/applies the requested coupon to the counter order transactionally. If a coupon was redeemed on another order or became invalid, approval fails without creating a partial bill. Staff can reject the request and ask for a new one. The mobile request amount is the pre-coupon estimate; the accepted counter bill is the final verified total. Coupon/free-item orders use **Send order to staff · Pay at counter**. Razorpay checkout supports selecting a stamp programme, but coupon payment is rejected until a full discounted gateway-quote flow is implemented.

For existing Order #3, open **Offers & loyalty → Check order stamps**, enter **3**, and review the saved bill status, customer, qualifying quantity and explanation for each scheme. This is read-only and never awards stamps. If a fully paid eligible purchase was excluded by old offer dates or the creation-time rule, use the existing owner **Sync paid orders** preview/confirmation. The current screenshot's target remains ten; set an unused offer to five explicitly or create a new five-coffee programme if its terms are protected. A screenshot alone does not verify the production bill's exact cause.

## Full/Half sizes and supplied cafe menu

After stopping the cafe task and backing up SQL, pull the update and run `SETUP-DELL.bat` to apply additive migration **28_Menu_Full_Half.sql**. Restart only the existing task and refresh both browsers. Existing menu items and order lines stay single-sized until a Half price is configured. Existing paid bills retain their stored prices/units. The migration also adds an explicit **Egg** category; alcohol and general meat categories remain excluded.

In **Menu manager → Load cafe menu list**, preview the 27 transcribed/confirmed items and confirm import. This imports Tea Full ₹10 / Half ₹6; Filter Coffee one size ₹25; Egg Maggi ₹45; Corn Cheese Maggi ₹60; Nutella and Peanut Butter Bun Maska ₹40 each; the non-alcoholic named drinks ₹50; and the four confirmed combos. Existing single matching names/aliases keep their ID, saved unit and tax rate; duplicate matches stop the preview for owner review. New rows use the app's default tax 0 until reviewed. Existing menu items not in the list are not removed. Existing single-price Excel imports remain supported and do not silently clear a Half price. See `outputs/menu/MENU-REVIEW.md` and `kaapi-katte-menu.json` for the exact list and prices.

An optional **Half price** field under the same menu item enables Full/Half. Staff tap Tea and choose Full or Half; the customer card offers quantity controls for both sizes. Both can be ordered together, priced by SQL and stored as separate order lines. Size labels are carried to staff requests, kitchen tickets, receipts and customer history. Gateway quotes use the same server calculation; Half prices cannot be supplied by the client. Old pending requests may need resubmission if the menu's serving configuration changed.

Recipe quantities represent the Full/base serving. Half servings consume half the configured base ingredients; already accounted quantities are not consumed twice. Free-item coupons for an item with sizes default to a Full serving. Existing loyalty rules count each qualifying paid serving as one stamp, including Half Tea if Tea is selected in the programme; there are no fractional stamps. Combos are separate items with their own recipe and must be explicitly selected to qualify for loyalty.

### Multiple existing menu matches

The cafe list loader deduplicates alias lookups by MenuItemId. If multiple actual records still match (for example Filter Coffee with unit cup and another with unit 1 Cup), preview shows a **Choose existing Filter Coffee** selector instead of stopping with a generic error. Each choice includes the saved unit/price, availability, order-line count and loyalty-link count. Choose the intended existing record and select **Preview cafe menu** again. Confirm is unavailable while conflicts remain. The selected record keeps its ID, name, unit and tax; the other records and all past order/loyalty links are left alone. The import does not merge historical records or automatically pause duplicates. The normal menu-revision check still rejects a stale import if the menu changes after preview. No new SQL migration is needed for this correction.

## Customer search, stamp arithmetic and revising used offers

The billing customer dialog now searches saved customers by partial name or mobile through `/api/customers?q=...`, rather than restricting selection to a dropdown of the latest 50. Typing is debounced; older responses cannot replace newer results or update a closed dialog. Choose a result to fill the name/mobile/notes and hidden customer ID. Manual entry still works. Indian +91 numbers and spaces are normalised for searching. No database change is required for search.

Stamp cards are based on qualifying **item quantities**, not order count. For a target of five: five paid qualifying items earn one coupon and reset the current card to zero; two earlier items plus five more earn one coupon with **two** carried-forward stamps; eight items give one coupon plus three stamps. Ten items in one purchase earn two coupons and zero remainder. Coupon redemption does not reset the purchase ledger. Customer and staff reward pages now include **Why this stamp count? View earning bills**, showing total items, completed cards and each recent bill's qualifying item names, units and quantities. This helps detect an extra bun, combo or recovered bill; it does not delete legitimate earned stamps. Shows up to 50 recent earning bills, while the total includes the full ledger.

Offer editing now enables earning fields for owners/admins. Name/date edits update the existing scheme. Changing earning/reward terms after the scheme was used prompts for a **revised offer**: a new scheme starts at zero, the previous scheme is paused, and its existing stamps/coupons remain available under their saved terms. Existing open orders using the previous scheme must reselect the new programme before payment; pending mobile requests may need resubmission. Used festival offers require a new festival code for revised terms. Offer type remains fixed; create a separate offer to change Stamp/Festival type. Unused schemes still edit in place. This avoids silently recalculating issued rewards against a changed target.

Run setup after pulling to apply **30_Coupon_Offer_End.sql**. It caps expiry on existing AVAILABLE/RESERVED coupons at their offer's end date; redeemed coupons, earnings and sales are unchanged. New coupons expire on the earlier of their validity date and offer end. Shortening an offer end also shortens unused coupon expiry; extending dates does not extend an already saved coupon validity date. Existing coupons remain listed while the customer starts a new stamp card, until redeemed or expired.

Customer search now behaves as an autocomplete attached to the search input: no recent names or mobiles are fetched/shown on opening an empty dialog. Results appear only after a non-empty typed query and disappear on clearing, selection, Escape or leaving the field/popup. Arrow keys and Enter support keyboard selection. It does not change how the selected customer is saved. This display correction needs only a pull/restart and browser refresh, with no SQL setup.

## Colourful menu and corrected logo

This appearance update needs only a pull/restart and hard refresh; no SQL migration or menu re-import is required. The supplied brown/gold logo now reads **Kaapi Katte** and is shared by staff login/sidebar, customer page and printed invoices. Staff and customer menu cards use local illustrative food-family pictures, category colours and responsive cards, with existing Full/Half quantity controls preserved. Related bun/noodle/drink flavours share representative images; unknown custom items fall back to the corrected logo. Product images are lazy-loaded and cached separately from private/API pages; billing data remains no-store. The exact artwork paths and built-in generation prompts are recorded in `outputs/IMAGE-ASSETS.md`.
