let cashBook = null, stockBook = null, cashDate = '';
const qtyText = n => Number(n).toLocaleString('en-IN', {maximumFractionDigits: 4});
const unitOptions = chosen => ['kg','g','litre','ml','pcs'].map(u=>`<option ${u===chosen?'selected':''}>${u}</option>`).join('');
const methodOptions = () => ['CASH','UPI','CARD','BANK'].map(m=>`<option>${m}</option>`).join('');
const stockOptions = () => (stockBook?.items||[]).map(i=>`<option value="${i.id}">${esc(i.name)} (${esc(i.unit)})</option>`).join('');

async function loadBook(target) {
  if (['finance','expenses','purchases'].includes(target)) {
    cashBook = await api('finance'+(cashDate?'?day='+cashDate:''));
    cashDate = cashBook.day;
  }
  if (['purchases','stock'].includes(target)) stockBook = await api('inventory');
}
async function openBook(target) { try {view=target;await loadBook(target);render()}catch(e){toast(e.message)} }
function dateToolbar(title) {
  return `<div class="section-heading"><h2>${title}</h2><form id="bookDateForm" class="date-picker"><label>Date<input name="day" type="date" required value="${esc(cashBook.day)}" max="${esc(cashBook.today)}"></label><button>View</button></form></div>`;
}
function bindDateToolbar() {
  $('#bookDateForm').onsubmit=async e=>{e.preventDefault();cashDate=e.target.elements.day.value;await openBook(view)};
}
function bindEntry(selector, endpoint, build) {
  const form=$(selector); if(!form)return;
  const request_id=newRequestId(); let sending=false;
  form.onsubmit=async e=>{
    e.preventDefault();if(sending)return;
    const error=form.querySelector('[role="alert"]');if(error)error.textContent='';
    sending=true;const button=form.querySelector('button[type="submit"]');if(button)button.disabled=true;
    try {
      const p=build(form);if(!p)return;
      await api(endpoint,{...p,request_id});await loadBook(view);render();toast('Saved');
    }catch(x){if(error)error.textContent=x.message;toast(x.message)}
    finally {sending=false;if(button)button.disabled=false}
  };
}
const values = form => Object.fromEntries(new FormData(form));
const errorLine = () => '<p class="form-error" role="alert"></p>';
function moneyStat(label, value, highlight=false) {
  return `<div class="stat ${highlight?'cash-highlight':''}"><span>${label}</span><strong>${rs(value)}</strong></div>`;
}

function renderCashflow() {
  const b=cashBook;if(!b)return;
  $('#content').innerHTML=`${dateToolbar('Cash flow')}<div class="stats finance-stats">
    ${moneyStat('Cash collected',b.collected.CASH||0)}${moneyStat('UPI collected',b.collected.UPI||0)}${moneyStat('Cash in hand · expected',b.cash_in_hand,true)}
    ${moneyStat('Card collected',b.collected.CARD||0)}${moneyStat('Online gateway receipts',b.collected.ONLINE||0)}${moneyStat('Cash expenses paid',b.spent.CASH||0)}${moneyStat('Pending table bills · live',b.pending_total)}
  </div><p class="note">Cash in hand is calculated from recorded entries; it is not a physical cash count. Enter the cash you had at the START of the selected day. ${b.counted_today?'An opening count is recorded for this day.':b.opening_source?'Opening cash carries forward from the count on '+esc(b.opening_source)+'.':'No opening cash count has been recorded; the calculation starts at zero.'}</p>
  <div class="finance-columns"><div class="box"><h2>Cash reconciliation</h2><div class="totals">
    <p><span>Opening cash</span><strong>${rs(b.opening_cash)}</strong></p>
    <p><span>+ Cash collected</span><strong>${rs(b.collected.CASH||0)}</strong></p>
    <p><span>+ Cash added</span><strong>${rs(b.added)}</strong></p>
    <p><span>− Cash expenses paid</span><strong>${rs(b.spent.CASH||0)}</strong></p>
    <p><span>− Cash withdrawn / banked</span><strong>${rs(b.withdrawn)}</strong></p>
    <p class="grand"><span>Expected cash in hand</span><span>${rs(b.cash_in_hand)}</span></p></div>
    <h3>UPI movement</h3><p>Collected: <strong>${rs(b.collected.UPI||0)}</strong></p><p>Expenses paid by UPI: <strong>${rs(b.spent.UPI||0)}</strong></p><p>Net UPI movement: <strong>${rs((b.collected.UPI||0)-(b.spent.UPI||0))}</strong></p><small>This is recorded movement for this date, not the balance of your bank account.</small>
  </div><form id="cashEntryForm" class="box"><h2>Opening cash / cash movement</h2><label>Entry type<select name="action"><option value="opening">Opening cash at start of day</option><option value="add">Cash added by owner</option><option value="withdraw">Cash withdrawn / deposited into bank</option></select></label><label>Amount ₹<input name="amount" type="number" min="0" step="0.01" required></label><label>Reason<input name="reason" maxlength="500" required placeholder="Opening float / owner addition / bank deposit"></label><p class="muted">Date: ${esc(b.day)}. Saving opening cash replaces this day's previous opening count and is recorded in the audit log.</p>${errorLine()}<button type="submit" class="primary">Save cash entry</button></form></div>
  <div class="box section-space"><h2>Unpaid bills · current</h2><p class="muted">Current balances of open tables and released pending bills, regardless of the report date.</p><div class="receipt-list"><table><thead><tr><th>Order</th><th>Table</th><th>Pending amount</th></tr></thead><tbody>${b.pending_orders.map(o=>`<tr><td>#${o.id} · ${esc(o.customer_name||'Walk-in')}</td><td>${o.order_type==='PARCEL'?'Parcel':o.table_no+' · '+(o.status==='PENDING'?'Released':'Occupied')}</td><td>${rs(o.total)}</td></tr>`).join('')||'<tr><td colspan="3">No pending table bills.</td></tr>'}</tbody></table></div></div>
  <div class="box section-space"><h2>Cash added / withdrawn</h2><div class="receipt-list"><table><thead><tr><th>Type</th><th>Amount</th><th>Reason</th></tr></thead><tbody>${b.cash_movements.map(m=>`<tr><td>${esc(m.kind)}</td><td>${rs(m.amount)}</td><td>${esc(m.reason)}</td></tr>`).join('')||'<tr><td colspan="3">No additional cash movements.</td></tr>'}</tbody></table></div></div>`;
  bindDateToolbar();bindEntry('#cashEntryForm','cash',f=>({...values(f),day:b.day}));
}

function renderExpenses() {
  const b=cashBook;if(!b)return;
  const payments=b.expense_payments.filter(p=>p.entry_type!=='PURCHASE');
  $('#content').innerHTML=`${dateToolbar('Expenses')}<div class="stats finance-stats">${moneyStat('Cash expense payments',payments.filter(p=>p.method==='CASH').reduce((n,p)=>n+p.amount,0))}${moneyStat('UPI expense payments',payments.filter(p=>p.method==='UPI').reduce((n,p)=>n+p.amount,0))}${moneyStat('Expense balance due',b.supplier_due.filter(e=>e.entry_type!=='PURCHASE').reduce((n,e)=>n+e.due,0))}</div><div class="finance-columns"><form id="expenseForm" class="box"><h2>Record expense</h2><div class="two"><label>Category<select name="category">${['Salaries','Utilities','Rent','Other','Groceries','Beverages'].map(c=>`<option>${c}</option>`).join('')}</select></label><label>Payee / supplier<input name="supplier" maxlength="120"></label></div><label>Description / reference<input name="description" required maxlength="500"></label><div class="two"><label>Total ₹<input name="total" type="number" min="0.01" step="0.01" required></label><label>Paid now ₹<input name="paid" type="number" min="0" step="0.01" value="0" required></label></div><label>Payment method<select name="method">${methodOptions()}</select></label><label>Payment reference<input name="reference" maxlength="120"></label><p class="muted">Date: ${esc(b.day)}. Use Purchases to receive stock and enter a supplier invoice with several items.</p>${errorLine()}<button type="submit" class="primary">Save expense</button></form>${supplierPaymentBox('EXPENSE')}</div>${billRegister('EXPENSE')}${paymentRegister('EXPENSE')}`;
  bindBillActions();bindEntry('#expenseForm','expenses',f=>({...values(f),action:'expense',day:b.day}));
}

function recipeRow(line={}) {
  return `<div class="recipe-row"><label>Ingredient<select class="recipe-stock"><option value="">Choose stock item</option>${stockBook.items.map(i=>`<option value="${i.id}" ${i.id===Number(line.stock_id)?'selected':''}>${esc(i.name)} (${esc(i.unit)})</option>`).join('')}</select></label><label>Qty per serving<input class="recipe-quantity" type="number" min="0.0001" step="0.0001" value="${esc(line.quantity||'')}"></label><label>Unit<select class="recipe-unit">${unitOptions(line.unit||'kg')}</select></label><button type="button" class="remove-recipe" aria-label="Remove ingredient">×</button></div>`;
}
function bindRecipeRows() {
  document.querySelectorAll('.remove-recipe').forEach(b=>b.onclick=()=>b.closest('.recipe-row').remove());
  document.querySelectorAll('.recipe-stock').forEach(s=>s.onchange=()=>{const i=stockBook.items.find(i=>i.id===Number(s.value));if(i)s.closest('.recipe-row').querySelector('.recipe-unit').value=i.unit});
}
function renderStock() {
  const s=stockBook;if(!s)return;
  $('#content').innerHTML=`<div class="section-heading"><h2>Groceries, ingredients & stock</h2><button id="goPurchase" class="primary">Record a purchase</button></div><p class="note">Receipts add stock. Recipes deduct ingredients when sent to the kitchen, or at settlement if no ticket was sent. Prepared items stay consumed if the order is cancelled. Use manual usage only for stock not already deducted by a recipe.</p>
  <div class="box"><div class="receipt-list"><table><thead><tr><th>Item</th><th>Category</th><th>In stock</th><th>Minimum</th><th>Status</th><th></th></tr></thead><tbody>${s.items.map(i=>`<tr><td>${esc(i.name)}</td><td>${esc(i.category)}</td><td><strong>${qtyText(i.quantity)} ${esc(i.unit)}</strong></td><td>${qtyText(i.minimum)}</td><td>${i.low?'<span class="status cancelled">Low stock</span>':'Available'}</td><td><button data-edit-stock="${i.id}">Edit</button></td></tr>`).join('')||'<tr><td colspan="6">Add your groceries and ingredients below.</td></tr>'}</tbody></table></div></div>
  <div class="finance-columns section-space"><form id="stockItemForm" class="box"><h2>Add / edit stock item</h2><input name="id" type="hidden"><label>Item name<input name="name" required maxlength="120" placeholder="Rice / milk / coffee powder / cooking oil"></label><div class="two"><label>Category<select name="category">${['Groceries','Ingredients','Beverages','Other'].map(c=>`<option>${c}</option>`).join('')}</select></label><label>Stock unit (fixed after creation)<select name="unit">${unitOptions('kg')}</select></label></div><div class="two"><label>Opening quantity (new item only)<input name="opening" type="number" min="0" step="0.0001" value="0"></label><label>Low-stock threshold<input name="minimum" type="number" min="0" step="0.0001" value="0" required></label></div>${errorLine()}<button type="submit" class="primary">Save stock item</button><button type="button" id="newStockItem">Clear / new item</button></form>
  <form id="stockMovementForm" class="box"><h2>Usage, wastage or physical count</h2><label>Item<select id="movementStock" name="stock_id" required><option value="">Choose item</option>${stockOptions()}</select></label><label>Entry type<select name="action"><option value="usage">Manual consumption (not in recipes)</option><option value="waste">Wastage</option><option value="adjust">Set current physical stock count</option></select></label><div class="two"><label>Quantity<input name="quantity" type="number" min="0" step="0.0001" required></label><label>Unit<select name="unit">${unitOptions('kg')}</select></label></div><label>Reason<input name="reason" maxlength="500" required></label><p class="muted">A physical count replaces the expected quantity with what you counted; the difference remains in the stock ledger. Stock corrections do not create expenses or cash payments.</p>${errorLine()}<button type="submit" class="primary">Record stock movement</button></form></div>
  <form id="recipeForm" class="box section-space"><h2>Recipe ingredients per menu serving</h2><label>Dish / serving<select id="recipeMenu" name="menu_id" required><option value="">Choose menu item</option>${s.menu.map(m=>`<option value="${m.id}">${esc(m.name)} (${esc(m.unit)})</option>`).join('')}</select></label><p class="muted">Example: one biryani uses 0.15 kg rice + 0.2 kg chicken. One 30 ml whisky serving uses 30 ml from whisky stock. Recipes apply to future kitchen sends, not previously accounted sales.</p><div id="recipeRows">${recipeRow()}</div><button type="button" id="addRecipeRow">＋ Ingredient</button>${errorLine()}<button type="submit" class="primary">Save recipe</button><p class="note">${s.unmapped.length} menu items have no recipe and will not deduct stock automatically: ${esc(s.unmapped.map(m=>m.name).join(', ')||'All menu items are mapped.')}</p></form>
  <div class="box section-space"><h2>Stock ledger · latest 100 movements</h2><div class="receipt-list"><table><thead><tr><th>Date</th><th>Item</th><th>Change</th><th>Type</th><th>Reason</th></tr></thead><tbody>${s.ledger.map(m=>`<tr><td>${esc(m.day)}</td><td>${esc(m.name)}</td><td>${qtyText(m.quantity)} ${esc(m.unit)}</td><td>${esc(m.kind)}</td><td>${esc(m.reason)}</td></tr>`).join('')||'<tr><td colspan="5">No stock movements recorded.</td></tr>'}</tbody></table></div></div>`;
  $('#goPurchase').onclick=()=>openBook('purchases');
  bindEntry('#stockItemForm','inventory',f=>({...values(f),action:'item'}));
  bindEntry('#stockMovementForm','inventory',f=>values(f));
  $('#newStockItem').onclick=()=>$('#stockItemForm').reset();
  document.querySelectorAll('[data-edit-stock]').forEach(b=>b.onclick=()=>{const i=s.items.find(i=>i.id===Number(b.dataset.editStock)),f=$('#stockItemForm');for(const key of ['id','name','category','unit','minimum'])f.elements[key].value=i[key];f.elements.opening.value=0;f.scrollIntoView({behavior:'smooth',block:'start'})});
  $('#movementStock').onchange=e=>{const i=s.items.find(i=>i.id===Number(e.target.value));if(i)$('#stockMovementForm').elements.unit.value=i.unit};
  $('#addRecipeRow').onclick=()=>{$('#recipeRows').insertAdjacentHTML('beforeend',recipeRow());bindRecipeRows()};
  $('#recipeMenu').onchange=e=>{const recipe=s.recipes.filter(r=>r.menu_id===Number(e.target.value));$('#recipeRows').innerHTML=(recipe.length?recipe:[{}]).map(recipeRow).join('');bindRecipeRows()};
  bindRecipeRows();
  bindEntry('#recipeForm','inventory',f=>{const ingredients=Array.from(document.querySelectorAll('.recipe-row')).filter(r=>r.querySelector('.recipe-stock').value).map(r=>({stock_id:Number(r.querySelector('.recipe-stock').value),quantity:r.querySelector('.recipe-quantity').value,unit:r.querySelector('.recipe-unit').value}));if(!ingredients.length&&!confirm('Save an empty recipe? This disables automatic stock deduction for this menu item.'))return null;return {action:'recipe',menu_id:Number(f.elements.menu_id.value),ingredients}});
}
