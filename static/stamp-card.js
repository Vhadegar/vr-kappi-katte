'use strict';
function stampCard(progress){
 const target=Math.max(1,Math.floor(Number(progress.target)||1)),earned=Math.max(0,Math.min(target,Math.floor(Number(progress.count)||0))),shown=Math.min(target,50);
 const cup='<svg viewBox="0 0 48 48" aria-hidden="true"><path d="M11 18h23v12a10 10 0 0 1-10 10h-3a10 10 0 0 1-10-10V18Zm23 3h3a6 6 0 0 1 0 12h-3M8 42h30M17 6c-5 5 5 5 0 10M25 4c-5 5 5 5 0 10" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round"/></svg>';
 return `<div class="coffee-stamp-card" role="group" aria-label="${earned} of ${target} paid items earned">${Array.from({length:shown},(_,i)=>`<div class="coffee-stamp ${i<earned?'revealed':'masked'}" aria-label="Item ${i+1}: ${i<earned?'earned':'not earned yet'}">${i<earned?cup:'<span class="stamp-mask" aria-hidden="true">?</span>'}<small>${i<earned?'Earned':'Locked'} · ${i+1}</small></div>`).join('')}</div>${target>shown?`<p class="fine">Showing ${shown} of ${target} spaces. ${earned} earned in this card.</p>`:''}<p class="stamp-explanation">Buy ${target} qualifying paid items to earn your reward. Each paid item reveals one space automatically. Masked spaces unlock after payment; scratching or tapping cannot add stamps.</p>`;
}

function stampLedger(progress,history=[]){
 const escape=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const total=Math.max(0,Math.floor(Number(progress.total)||0)),target=Math.max(1,Math.floor(Number(progress.target)||1)),completed=Math.floor(total/target),remaining=total%target;
 const bills=history.filter(h=>Number(h.offer_id)===Number(progress.offer_id));
 return `<p class="stamp-explanation"><strong>${total} total qualifying paid items = ${completed} completed reward card(s) + ${remaining} stamps on the next card.</strong><br>Each group of ${target} earns a coupon. Extra paid items carry forward; using a coupon does not erase purchase history.</p><details class="stamp-ledger"><summary>Why this stamp count? View earning bills</summary>${bills.map(h=>`<p><strong>Order #${escape(h.order_number)}: +${Number(h.quantity)||0} stamps</strong><br>${(h.items||[]).map(i=>`${escape(i.name)} · ${escape(i.unit)} × ${Number(i.qty)||0}`).join('<br>')}</p>`).join('')||'<p>No recent earning bills for this programme.</p>'}<small>Shows up to 50 recent earning bills. Every selected qualifying item counts, including buns or combos if added to this programme.</small></details>`;
}
