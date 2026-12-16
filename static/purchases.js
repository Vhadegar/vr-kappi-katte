function supplierPaymentBox(kind) {
  const b=cashBook,due=b.supplier_due.filter(e=>(e.entry_type==='PURCHASE')===(kind==='PURCHASE'));
  return `<form id="supplierPaymentForm" class="box"><h2>Pay an outstanding ${kind==='PURCHASE'?'purchase invoice':'expense'}</h2><label>Bill<select name="expense_id" required><option value="">Choose bill</option>${due.map(e=>`<option value="${e.id}">#${e.id} ${esc(e.invoice_number||e.supplier||e.description)} · due ${rs(e.due)}</option>`).join('')}</select></label><label>Amount paid ₹<input name="amount" type="number" min="0.01" step="0.01" required></label><label>Payment method<select name="method">${methodOptions()}</select></label><label>Reference<input name="reference" maxlength="120"></label><p class="muted">Payment date: ${esc(b.day)}. This pays the existing bill; it does not receive stock again.</p>${errorLine()}<button type="submit" class="primary">Record supplier payment</button></form>`;
}
function billRegister(kind) {
  const b=cashBook,purchase=kind==='PURCHASE',entries=b.expenses.filter(e=>(e.entry_type==='PURCHASE')===purchase);
  return `<div class="box section-space"><h2>${purchase?'Purchase invoices':'Expenses'} dated ${esc(b.day)}</h2><div class="receipt-list"><table><thead><tr><th>${purchase?'Invoice / supplier':'Expense / payee'}</th><th>Description</th><th>Total</th><th>Paid by date</th><th>Due</th><th></th></tr></thead><tbody>${entries.map(e=>`<tr><td>#${e.id} ${esc(e.invoice_number||'')}<br>${esc(e.supplier)} ${e.voided?'<span class="status cancelled">VOID</span>':''}</td><td>${esc(e.description)}<br><small>${esc(e.category)}</small>${purchase?purchaseDetails(e):''}</td><td>${rs(e.total)}</td><td>${rs(e.paid)}</td><td>${rs(e.due)}</td><td>${e.voided?'':`<button data-void-expense="${e.id}" class="danger">Void incorrect entry</button>`}</td></tr>`).join('')||`<tr><td colspan="6">No ${purchase?'purchase invoices':'expenses'} on this date.</td></tr>`}</tbody></table></div></div>`;
}
function purchaseDetails(invoice) {
  const lines=cashBook.purchase_lines.filter(l=>l.expense_id===invoice.id);
  return `<details class="purchase-details"><summary>${lines.length} item${lines.length===1?'':'s'} · View details</summary><table><thead><tr><th>Item</th><th>Qty</th><th>Unit</th><th>Rate ₹</th><th>Amount</th></tr></thead><tbody>${lines.map(l=>`<tr><td>${esc(l.name)}</td><td>${qtyText(l.quantity)}</td><td>${esc(l.unit)}</td><td>${l.rate===null?'—':qtyText(l.rate)}</td><td>${l.amount===null?'—':rs(l.amount)}</td></tr>`).join('')}</tbody></table><p>Subtotal ${rs(invoice.subtotal||0)} · Discount ${rs(invoice.discount||0)} · Charges ${rs(invoice.charges||0)}</p>${invoice.legacy?'<small>Earlier purchase: original item rates were not recorded. The invoice total and stock received are retained.</small>':''}</details>`;
}
function paymentRegister(kind) {
  const payments=cashBook.expense_payments.filter(p=>(p.entry_type==='PURCHASE')===(kind==='PURCHASE'));
  return `<div class="box section-space"><h2>Payments on this date</h2><div class="receipt-list"><table><thead><tr><th>Bill</th><th>Supplier / description</th><th>Method</th><th>Paid</th></tr></thead><tbody>${payments.map(p=>`<tr><td>#${p.expense_id}</td><td>${esc(p.supplier)} · ${esc(p.description)}</td><td>${esc(p.method)}</td><td>${rs(p.amount)}</td></tr>`).join('')||'<tr><td colspan="4">No payments.</td></tr>'}</tbody></table></div></div>`;
}
function bindBillActions() {
  bindDateToolbar();bindEntry('#supplierPaymentForm','expenses',f=>({...values(f),action:'pay_expense',day:cashBook.day}));
  document.querySelectorAll('[data-void-expense]').forEach(button=>button.onclick=async()=>{const reason=prompt('Reason for correcting this entry (not an actual refund):');if(!reason||!confirm('Void this incorrect entry? Recorded payments will be excluded from cash reports and any stock received will be reversed. This corrects a mistake; it does not record an actual refund.'))return;try{await api('expenses',{action:'void_expense',expense_id:Number(button.dataset.voidExpense),reason,request_id:newRequestId()});await loadBook(view);render();toast('Incorrect entry voided')}catch(e){toast(e.message)}});
}
function purchaseRow() {
  return `<div class="purchase-row"><label>Stock item<select class="purchase-stock" required><option value="">Choose stock item</option>${stockOptions()}</select></label><label>Quantity<input class="purchase-quantity" type="number" min="0.0001" step="0.0001" value="1" required></label><label>Unit<select class="purchase-unit">${unitOptions('kg')}</select></label><label>Unit rate ₹<input class="purchase-rate" type="number" min="0" step="0.0001" required></label><div class="purchase-line-total"><small>Line total</small><strong>—</strong></div><button type="button" class="remove-purchase" aria-label="Remove purchase item">×</button></div>`;
}
function calculatePurchase() {
  const f=$('#purchaseForm');if(!f)return;
  let subtotal=0;
  document.querySelectorAll('.purchase-row').forEach(row=>{const amount=purchaseLineCents(row.querySelector('.purchase-quantity').value,row.querySelector('.purchase-rate').value);row.querySelector('.purchase-line-total strong').textContent=amount===null?'—':rs(amount);subtotal+=amount||0});
  const discount=purchaseMoneyCents(f.elements.discount.value)||0,charges=purchaseMoneyCents(f.elements.charges.value)||0,total=subtotal-discount+charges;
  $('#purchaseSubtotal').textContent=rs(subtotal);$('#purchaseGrand').textContent=rs(total);
  $('#purchaseDue').textContent=rs(total-(purchaseMoneyCents(f.elements.paid.value)||0));
  f.elements.paid.max=(Math.max(0,total)/100).toFixed(2);
}
function bindPurchaseRows() {
  document.querySelectorAll('.purchase-stock').forEach(select=>select.onchange=()=>{const item=stockBook.items.find(i=>i.id===Number(select.value));if(item)select.closest('.purchase-row').querySelector('.purchase-unit').value=item.unit;calculatePurchase()});
  document.querySelectorAll('.remove-purchase').forEach(button=>button.onclick=()=>{button.closest('.purchase-row').remove();calculatePurchase()});
}
function renderPurchases() {
  const b=cashBook;if(!b||!stockBook)return;
  const invoices=b.expenses.filter(e=>e.entry_type==='PURCHASE'&&!e.voided),payments=b.expense_payments.filter(p=>p.entry_type==='PURCHASE');
  $('#content').innerHTML=`${dateToolbar('Purchases')}<div class="stats finance-stats">${moneyStat('Invoice total · selected date',invoices.reduce((n,e)=>n+e.total,0))}${moneyStat('Purchase payments · selected date',payments.reduce((n,p)=>n+p.amount,0))}${moneyStat('Supplier balance due',b.supplier_due.filter(e=>e.entry_type==='PURCHASE').reduce((n,e)=>n+e.due,0))}</div>
  <form id="purchaseForm" class="box"><h2>New purchase invoice</h2><div class="two"><label>Supplier<input name="supplier" required maxlength="120" placeholder="SR Mart"></label><label>Invoice / bill number<input name="invoice_number" maxlength="80"></label></div><div class="two"><label>Category<select name="category">${['Groceries','Alcohol','Beverages','Other'].map(c=>`<option>${c}</option>`).join('')}</select></label><label>Notes / description<input name="description" maxlength="500" placeholder="Stock purchase"></label></div>
  <h3>Items received</h3><div id="purchaseRows">${purchaseRow()}</div><button type="button" id="addPurchaseRow">＋ Add another item</button><p class="muted">Add groceries, ingredients or bottles from your stock list. New stock items can be created in Stock & recipes. Rates are per selected unit and should include purchase tax, if any.</p><div class="two"><label>Invoice discount ₹<input name="discount" type="number" min="0" step="0.01" value="0" required></label><label>Additional charges ₹<input name="charges" type="number" min="0" step="0.01" value="0" required></label></div>
  <div class="purchase-summary"><p>Subtotal <strong id="purchaseSubtotal">₹0.00</strong></p><p>Invoice total <strong id="purchaseGrand">₹0.00</strong></p><p>Supplier balance <strong id="purchaseDue">₹0.00</strong></p></div><div class="two"><label>Paid now ₹<input name="paid" type="number" min="0" step="0.01" value="0" required></label><label>Payment method<select name="method">${methodOptions()}</select></label></div><label>Payment reference<input name="reference" maxlength="120"></label><p class="note">Invoice date: ${esc(b.day)}. Save once to receive every item and record one payment. Any unpaid amount remains due to this supplier.</p>${errorLine()}<button type="submit" class="primary">Save purchase invoice</button></form>
  <div class="section-space">${supplierPaymentBox('PURCHASE')}</div>${billRegister('PURCHASE')}${paymentRegister('PURCHASE')}`;
  bindBillActions();bindPurchaseRows();
  $('#addPurchaseRow').onclick=()=>{if(document.querySelectorAll('.purchase-row').length>=100){toast('Use up to 100 items per invoice.');return}$('#purchaseRows').insertAdjacentHTML('beforeend',purchaseRow());bindPurchaseRows();calculatePurchase()};
  $('#purchaseForm').oninput=calculatePurchase;
  bindEntry('#purchaseForm','purchases',f=>{const lines=Array.from(document.querySelectorAll('.purchase-row')).map(row=>({stock_id:Number(row.querySelector('.purchase-stock').value),quantity:row.querySelector('.purchase-quantity').value,unit:row.querySelector('.purchase-unit').value,rate:row.querySelector('.purchase-rate').value}));if(!lines.length)throw Error('Add at least one purchase item.');return {...values(f),day:b.day,items:lines}});
  calculatePurchase();
}
