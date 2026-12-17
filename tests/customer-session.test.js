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
 assert.ok(dom.get('#identity').textContent.includes('9999988888'));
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
