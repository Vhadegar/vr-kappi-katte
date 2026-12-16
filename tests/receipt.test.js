const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync('static/app.js','utf8');
const printFunction=source.slice(source.indexOf('function printOrder('),source.indexOf('\n',source.indexOf('function printOrder(')));
function receipt(kitchen){
 const area={innerHTML:''};let printed=false;
 const ctx={document:{documentElement:{style:{setProperty(){}}}},receiptWidth:()=>48,$:()=>area,esc:v=>String(v??'').replaceAll('<','&lt;'),rs:v=>'INR '+(v/100).toFixed(2),window:{print(){printed=true}}};
 vm.createContext(ctx);vm.runInContext(source.match(/function orderLabel[^\n]+/)[0],ctx);vm.runInContext(printFunction,ctx);
 ctx.printOrder({status:'paid',portal_url:'https://kaapikatte.vrenterprisesmdg.in/customer',order_type:'PARCEL',id:123,order_number:7,created:'2026-12-16T12:00:00Z',lines:[{name:'Filter Coffee',unit:'1 Cup',qty:12,price:2500},{name:'Instant Coffee',unit:'cup',qty:2,price:2000}],loyalty_earned:[{name:'Coffee club',stamps:10}],earned_coupons:[{name:'Coffee club',code:'KK-TEST',expires_on:'2027-01-16'}],subtotal:34000,discount:0,tax_total:0,total:34000,paid:34000,due:0},kitchen);
 assert.ok(printed);assert.match(area.innerHTML, /class="receipt-logo" src="\/icons\/shop-logo.png"/);return area.innerHTML;
}
test('receipt separates ordered quantity from serving unit and calculates line amounts',()=>{
 const html=receipt(false);
 assert.match(html,/<span class="receipt-unit">1 Cup<\/span><\/td><td class="receipt-qty">12<\/td>/);
 assert.match(html,/<td class="receipt-amount">INR 300.00<\/td>/);
 assert.match(html,/<td class="receipt-qty">2<\/td>/);
 assert.match(html,/<col class="receipt-qty-col">/);
 assert.ok(html.includes('Order #7'));
 assert.ok(html.includes('class="receipt-qr"'));
 assert.ok(html.includes('https://kaapikatte.vrenterprisesmdg.in/customer'));
 assert.ok(html.includes('Mobile OTP sign-in required'));
 assert.ok(!html.includes('Order 123'));
 assert.ok(html.includes('Coffee club: +10 stamps'));
 assert.ok(html.includes('KK-TEST'));
 assert.ok(html.includes('2027-01-16'));
});
test('kitchen ticket retains dedicated quantity column without amounts',()=>{
 const html=receipt(true);
 assert.match(html,/receipt-kitchen/);
 assert.match(html,/<td class="receipt-qty">12<\/td>/);
 assert.ok(!html.includes('receipt-amount-col'));
 assert.ok(!html.includes('INR 300.00'));
});

test('printing waits for both shop logo and customer QR to finish loading',async()=>{
 let logoReady,qrReady,printed=0;
 const images=[{decode:()=>new Promise(resolve=>{logoReady=resolve})},{decode:()=>new Promise(resolve=>{qrReady=resolve})}];
 const area={innerHTML:'',querySelectorAll:()=>images};
 const ctx={document:{documentElement:{style:{setProperty(){}}}},receiptWidth:()=>48,$:()=>area,esc:v=>String(v??''),rs:v=>'INR '+v,window:{print(){printed++}}};
 vm.createContext(ctx);vm.runInContext(source.match(/function orderLabel[^\n]+/)[0],ctx);vm.runInContext(printFunction,ctx);
 ctx.printOrder({status:'paid',order_type:'PARCEL',id:1,order_number:1,created:'2026-12-17T00:00:00Z',portal_url:'https://kaapikatte.vrenterprisesmdg.in/customer',lines:[],subtotal:0,discount:0,tax_total:0,total:0,paid:0,due:0});
 assert.equal(printed,0);
 logoReady();await new Promise(resolve=>setImmediate(resolve));assert.equal(printed,0);
 qrReady();await new Promise(resolve=>setImmediate(resolve));assert.equal(printed,1);
});
