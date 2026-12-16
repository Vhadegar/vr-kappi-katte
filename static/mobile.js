/* Mobile-only presentation. Existing order actions and server validation are reused. */
const mobileScreen=matchMedia('(max-width:800px)');
let mobileOrderOpen=false,mobileMenuCategory='All',mobileMenuQuery='';
function mobileOpenOrder(){if(!mobileScreen.matches)return;mobileOrderOpen=true;renderMobile()}
function mobileCloseOrder(){mobileOrderOpen=false;renderMobile()}
function renderMobile(){
 document.querySelector('#mobileBillActions')?.remove();
 if(!mobileScreen.matches){document.body.classList.remove('mobile-order-open');document.querySelector('#mobileNav')?.remove();return}
 document.body.classList.toggle('mobile-order-open',mobileOrderOpen&&['tables','parcels'].includes(view));
 let nav=$('#mobileNav');if(!nav){nav=document.createElement('nav');nav.id='mobileNav';nav.setAttribute('aria-label','Mobile navigation');$('#app').append(nav)}
 nav.innerHTML=[['tables','▦','Tables'],['parcels','▤','Parcels'],['pending','₹','Pending'],['more','☰','More']].map(([key,icon,label])=>`<button data-mobile-view="${key}" class="${view===key?'active':''}"><span>${icon}</span>${label}</button>`).join('');
 nav.querySelectorAll('button').forEach(b=>b.onclick=()=>{mobileOrderOpen=false;if(b.dataset.mobileView==='more')mobileMore();else document.querySelector(`aside nav [data-view="${b.dataset.mobileView}"]`).click()});
 document.querySelectorAll('.mobile-order-toolbar,.mobile-add-items').forEach(e=>e.remove());
 const panel=$('#content .order-panel');
 if(panel&&['tables','parcels'].includes(view)){
 const toolbar=document.createElement('div');toolbar.className='mobile-order-toolbar';toolbar.innerHTML='<button aria-label="Back to orders">← Back</button><span>ORDER DETAILS</span>';toolbar.querySelector('button').onclick=mobileCloseOrder;panel.prepend(toolbar);
 const add=document.createElement('button');add.className='mobile-add-items primary';add.textContent='＋ Add items';add.onclick=mobileItemPicker;panel.querySelector('.order-head').after(add);
 }
 if(panel&&mobileOrderOpen&&['tables','parcels'].includes(view)&&current()?.lines.length){
 const o=current(),dock=document.createElement('div');dock.id='mobileBillActions';dock.setAttribute('aria-label','Bill actions');
 dock.innerHTML=`<div class="mobile-bill-summary"><div><small>Bill total</small><strong>${rs(o.total)}</strong></div><label>Payment<select aria-label="Mobile payment method"><option>Cash</option><option>UPI</option><option>Card</option></select></label></div><div class="mobile-bill-buttons"><button data-bill-action="print">Print bill</button><button data-bill-action="pendingBill">Move to pending</button><button data-bill-action="pay" class="primary">Settle bill</button></div>`;
 $('#app').append(dock);const method=dock.querySelector('select');method.value=$('#payment').value;method.onchange=()=>{$('#payment').value=method.value};
 dock.querySelectorAll('[data-bill-action]').forEach(b=>b.onclick=()=>{if(busy)return;$('#payment').value=method.value;$('#'+b.dataset.billAction).click()});
 }
 if($('#mobileItemPicker')?.open)mobilePickerResults();
}
function mobileMore(){
 const d=document.createElement('dialog');d.className='mobile-sheet';
 const buttons=Array.from(document.querySelectorAll('aside nav [data-view]')).filter(b=>!b.hidden);
 d.innerHTML=`<div class="mobile-sheet-head"><div><small>VR KAPPI KATTE</small><h2>More options</h2></div><button aria-label="Close menu">×</button></div><div class="mobile-more-list">${buttons.map((b,i)=>`<button data-more="${i}">${esc(b.textContent)}</button>`).join('')}</div><p class="muted">${esc(S.user.name)} · ${esc(S.user.role)}</p><button id="mobileSignOut">Sign out</button>`;
 document.body.append(d);d.showModal();d.addEventListener('close',()=>d.remove());d.querySelector('[aria-label="Close menu"]').onclick=()=>d.close();d.querySelectorAll('[data-more]').forEach(b=>b.onclick=()=>{d.close();buttons[+b.dataset.more].click()});d.querySelector('#mobileSignOut').onclick=()=>{d.close();$('#logout').click()};
}
function mobileItemPicker(){
 if(view==='parcels'&&!current()){toast('Start a new parcel order first.');return}
 if($('#mobileItemPicker'))return;
 const d=document.createElement('dialog');d.id='mobileItemPicker';d.className='mobile-sheet';
 d.innerHTML=`<div class="mobile-sheet-head"><div><small>BUILD YOUR ORDER</small><h2>Add items · ${view==='parcels'?'Parcel #'+current().id:'Table '+selected}</h2></div><button aria-label="Close item picker">×</button></div><input id="mobileMenuSearch" placeholder="Search dishes or drinks…" aria-label="Search items" value="${esc(mobileMenuQuery)}"><div class="tabs mobile-categories">${['All','Veg','Non-veg','Alcohol','Beverages'].map(c=>`<button data-mobile-cat="${c}" class="${mobileMenuCategory===c?'active':''}">${c}</button>`).join('')}</div><p id="mobilePickerNotice" class="form-error" role="alert" hidden></p><div id="mobileMenuResults"></div><footer class="mobile-picker-footer"><div id="mobileOrderSummary"></div><button class="primary" id="mobileDone">View order →</button></footer>`;
 document.body.append(d);d.showModal();d.addEventListener('close',()=>d.remove());d.querySelector('[aria-label="Close item picker"]').onclick=()=>d.close();d.querySelector('#mobileDone').onclick=()=>d.close();d.querySelector('#mobileMenuSearch').oninput=e=>{mobileMenuQuery=e.target.value;mobilePickerResults()};
 d.querySelectorAll('[data-mobile-cat]').forEach(b=>b.onclick=()=>{mobileMenuCategory=b.dataset.mobileCat;d.querySelectorAll('[data-mobile-cat]').forEach(x=>x.classList.toggle('active',x===b));mobilePickerResults()});mobilePickerResults();
}
function mobilePickerResults(){
 const target=$('#mobileMenuResults');if(!target)return;
 const o=current(),items=S.menu.filter(m=>m.active&&(mobileMenuCategory==='All'||m.category===mobileMenuCategory)&&m.name.toLowerCase().includes(mobileMenuQuery.toLowerCase()));
 target.innerHTML=items.map(m=>{const count=(o?.lines||[]).filter(l=>l.name===m.name&&l.price===m.price).reduce((n,l)=>n+l.qty,0);return `<div class="mobile-menu-item"><div><small class="cat">${esc(m.category)}</small><h3>${esc(m.name)}</h3><small>${esc(m.unit)}</small><strong>${rs(m.price)}</strong></div><button data-mobile-item="${m.id}" aria-label="Add ${esc(m.name)}" ${busy?'disabled':''}>${count?count+' · Add ＋':'Add ＋'}</button></div>`}).join('')||'<p class="empty">No matching items.</p>';
 $('#mobileOrderSummary').innerHTML=`<strong>${rs(o?.total||0)}</strong><small>${(o?.lines||[]).reduce((n,l)=>n+l.qty,0)} items in order</small>`;
 target.querySelectorAll('[data-mobile-item]').forEach(b=>b.onclick=async()=>{if(busy)return;target.querySelectorAll('button').forEach(x=>x.disabled=true);await act('add',{item:+b.dataset.mobileItem});mobilePickerResults()});
}
mobileScreen.addEventListener('change',()=>{mobileOrderOpen=false;$('#mobileItemPicker')?.close();render()});
