const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync('static/customer.js','utf8');
function nodes(){const map=new Map();return {get(selector){if(!map.has(selector))map.set(selector,{innerHTML:'old private coupons',textContent:'old customer',hidden:false,value:'old value'});return map.get(selector)}}}

test('a customer change clears old private content before making the account visible',async()=>{
 const dom=nodes();let pageFinished;
 const ctx={$:s=>dom.get(s),api:async path=>path==='me'?{name:'New customer',phone:'9999988888',linked:true}:{items:[]},renderLinkPanel:()=>{},showPage:()=>new Promise(resolve=>{pageFinished=resolve})};
 vm.createContext(ctx);vm.runInContext('var me=null,menu=[];',ctx);
 vm.runInContext(source.match(/async function useAccount[^\n]+/)[0],ctx);
 const pending=ctx.useAccount();await new Promise(resolve=>setImmediate(resolve));
 assert.equal(dom.get('#content').innerHTML,'');
 assert.equal(dom.get('#account').hidden,false);
 assert.equal(dom.get('#identity').textContent,'New customer');
 pageFinished();await pending;
});

test('logout clears customer details, rewards and cart from the page',async()=>{
 const dom=nodes();const ctx={$:s=>dom.get(s),api:async()=>({ok:true}),notice:()=>{},window:{},setupGoogle:async()=>{}};
 vm.createContext(ctx);vm.runInContext('var me={phone:"9876543210"},cart=new Map([[1,2]]),review={},checkoutRequest="old",challenge="old",retryUntil=99;',ctx);
 vm.runInContext(source.match(/function clearAccount[^\n]+/)[0],ctx);
 vm.runInContext(source.split('\n').find(line=>line.startsWith("$('#logout').onclick=")),ctx);
 await dom.get('#logout').onclick();
 assert.equal(ctx.me,null);assert.equal(ctx.cart.size,0);
 assert.equal(dom.get('#content').innerHTML,'');
 assert.equal(dom.get('#identity').textContent,'');
 assert.equal(dom.get('#linkPanel').innerHTML,'');
 assert.equal(dom.get('#googleButton').innerHTML,'');
 assert.equal(dom.get('#account').hidden,true);
});

test('counter history renders paid counter bills and their loyalty alongside mobile requests',()=>{
 const ctx={esc:v=>String(v??'').replace(/</g,'&lt;'),money:v=>'INR '+v,dateText:v=>v};
 vm.createContext(ctx);vm.runInContext(source.match(/function counterHistory[^\n]+/)[0],ctx);
 const html=ctx.counterHistory({requests:[{status:'SUBMITTED',service_mode:'WALK_IN',amount:2500,items:[{name:'Coffee',qty:1}],created_at:'today'}],bills:[{status:'paid',bill_number:'KK001',service_mode:'WALK_IN',total:2500,paid:2500,due:0,created:'today',lines:[{name:'Coffee',qty:1}],loyalty_earned:[{name:'Coffee offer',stamps:1}],earned_coupons:[{name:'Free coffee',code:'REWARD'}]}]});
 assert.ok(html.includes('WAITING FOR STAFF'));
 assert.ok(html.includes('KK001'));
 assert.ok(html.includes('PAID'));
 assert.ok(html.includes('Coffee offer: +1 stamps'));
 assert.ok(html.includes('REWARD'));
 assert.ok(!html.includes('Phone:'));
});

test('linked customers can add items for staff review when Razorpay is disabled',()=>{
 const dom=nodes();
 const ctx={menuPicture:()=>'<div class="menu-picture"></div>',$:s=>dom.get(s),esc:v=>v,money:v=>'INR '+v,renderCart:()=>{},document:{querySelectorAll:()=>[]},cart:new Map(),me:{linked:true},settings:{counter_ordering_enabled:true,ordering_enabled:false},menu:[{id:1,name:'Coffee',unit:'Cup',category:'BEVERAGES',price:2500}]};
 vm.createContext(ctx);for(const name of ['cartKey','customerSizeControls'])vm.runInContext(source.split('\n').find(l=>l.startsWith('function '+name+'(')),ctx);vm.runInContext(source.match(/function renderMenu[^\n]+/)[0],ctx);
 ctx.renderMenu();const html=dom.get('#content').innerHTML;
 assert.match(html,/data-plus="1"[^>]*>\+/);
 assert.ok(!html.match(/data-plus="1"[^>]*disabled/));
 assert.ok(html.includes('pay at the counter'));
 assert.ok(!html.includes('Online payment is not available'));
});

test('ordering selector separates earning programmes from eligible customer redemption codes',()=>{
 const ctx={esc:v=>String(v??''),rewardText:()=> 'Free coffee',menu:[{id:3,price:2500}]};
 vm.createContext(ctx);vm.runInContext(source.match(/function menuPrice[^\n]+/)[0],ctx);vm.runInContext(source.match(/function customerOfferFields[^\n]+/)[0],ctx);
 const html=ctx.customerOfferFields({today:'2026-12-29',offers:[{id:1,kind:'STAMPS',name:'Five coffees',target:5,item_ids:[3]},{id:2,kind:'STAMPS',name:'Other item scheme',target:10,item_ids:[9]},{id:4,kind:'FESTIVAL',name:'Festival',code:'FEST',minimum_spend:0}],coupons:[{offer_id:7,code:'OWN-COUPON',name:'Own earned reward',status:'AVAILABLE',expires_on:'2027-01-01',minimum_spend:0},{offer_id:8,code:'USED',status:'REDEEMED',expires_on:'2027-01-01',minimum_spend:0},{offer_id:9,code:'TOO-EXPENSIVE',status:'AVAILABLE',expires_on:'2027-01-01',minimum_spend:100}]},[{id:3,qty:1}]);
 assert.ok(html.includes('Five coffees · Buy 5'));
 assert.ok(html.includes('OWN-COUPON'));
 assert.ok(html.includes('FEST'));
 assert.ok(!html.includes('Other item scheme'));
 assert.ok(!html.includes('USED'));
 assert.ok(!html.includes('TOO-EXPENSIVE'));
 assert.ok(html.includes('name="stamp_offer_id"'));
 assert.ok(html.includes('name="coupon_code"'));
});


test('Full and Half Tea remain separate cart lines with their own prices',()=>{
 const ctx={cart:new Map([['1:FULL',1],['1:HALF',2]]),menu:[{id:1,price:1000,half_price:600}],esc:v=>v,money:v=>String(v),settings:{counter_ordering_enabled:true},me:{linked:true}};
 vm.createContext(ctx);for(const name of ['cartKey','cartItems','menuPrice','customerSizeControls'])vm.runInContext(source.split('\n').find(l=>l.startsWith('function '+name+'(')),ctx);
 const rows=JSON.parse(JSON.stringify(ctx.cartItems()));
 assert.deepEqual(rows,[{id:1,size:'FULL',qty:1},{id:1,size:'HALF',qty:2}]);
 assert.equal(ctx.menuPrice(ctx.menu[0],'HALF'),600);
 assert.match(ctx.customerSizeControls(ctx.menu[0],'HALF',600),/Half · 600/);
 assert.match(ctx.customerSizeControls(ctx.menu[0],'FULL',1000),/Full · 1000/);
});
