let parcelCreateRequest=null;
async function newParcel(){
 if(busy)return;busy=true;
 try{
 if(!parcelCreateRequest)parcelCreateRequest=newRequestId();
 const r=await api('action',{action:'new_parcel',request_id:parcelCreateRequest});
 parcelCreateRequest=null;S=r.state;selectedParcel=r.bill.id;render();mobileOpenOrder();
 }catch(e){toast(e.message)}finally{busy=false}
}
function renderParcels(){
 const parcels=S.parcels||[];
 if(!parcels.some(o=>o.id===selectedParcel))selectedParcel=parcels[0]?.id??null;
 renderTables();
 const o=current();
 $('#content .stats').innerHTML=`<div class="stat"><span>Open takeaway orders</span><strong>${parcels.length}</strong></div><div class="stat"><span>Open order value</span><strong>${rs(parcels.reduce((sum,p)=>sum+p.total,0))}</strong></div><div class="stat"><span>Takeaway billing</span><button id="newParcel" class="primary">＋ New order</button></div>`;
 $('#newParcel').onclick=newParcel;
 $('#content .section-heading h2').textContent='Open orders';
 $('#content .legend').textContent='Takeaway counter';
 $('#content .tables').innerHTML=parcels.map(p=>`<button class="table ${p.id===selectedParcel?'selected':''}" data-parcel="${p.id}"><span class="number">${orderLabel(p)}</span><small>${esc(p.customer_name||'Walk-in')} · ${esc(p.opened_on)}</small><span class="amount">${rs(p.total)}</span></button>`).join('')||'<p class="muted">Start a new order to add items.</p>';
 document.querySelectorAll('[data-parcel]').forEach(b=>b.onclick=()=>{selectedParcel=+b.dataset.parcel;render();mobileOpenOrder()});
 $('#content .catalog h2').textContent=o?'Add to '+orderLabel(o):'Menu';
 $('#content .order-head h2').textContent=o?orderLabel(o):'New order';
 if(!o){$('#content .order-head small').textContent='Choose New order to begin';document.querySelectorAll('[data-item]').forEach(b=>b.disabled=true);return}
 $('#content .order-head small').textContent='Draft number · confirmed when the bill is finalised';
 $('#pendingBill').textContent='Partial payment / pending bill';
 $('#move').hidden=true;
 const packing=document.createElement('button');packing.className='wide';packing.textContent='Packing charge';$('#content .panel-actions').prepend(packing);
 packing.onclick=()=>{
 const d=document.createElement('dialog');d.innerHTML=`<form><h2>Packing charge</h2><label>Packing charge ₹<input name="charge" type="number" min="0" max="10000000" step="0.01" value="${o.packing_charge/100}" required></label><p class="muted">A separate fixed charge. Item tax and discounts do not apply to this amount.</p><footer><button type="button">Cancel</button><button class="primary">Save packing charge</button></footer></form>`;
 document.body.append(d);d.showModal();d.addEventListener('close',()=>d.remove());d.querySelector('[type=button]').onclick=()=>d.close();d.querySelector('form').onsubmit=async e=>{e.preventDefault();const r=await act('packing',{packing_charge:e.target.elements.charge.value});if(r)d.close()};
 };
}
