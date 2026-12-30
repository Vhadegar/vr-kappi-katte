const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const ctx={};vm.createContext(ctx);vm.runInContext(fs.readFileSync('static/stamp-card.js','utf8'),ctx);
test('one paid coffee reveals the first space and masks the remaining four',()=>{
 const html=ctx.stampCard({target:5,count:1});
 assert.equal((html.match(/coffee-stamp revealed/g)||[]).length,1);
 assert.equal((html.match(/coffee-stamp masked/g)||[]).length,4);
 assert.ok(html.includes('Item 1: earned'));
 assert.ok(html.includes('Item 5: not earned yet'));
 assert.ok(html.includes('Buy 5 qualifying paid items'));
 assert.ok(!html.includes('onclick'));
});
test('stamp cards clamp malformed values and limit large cards',()=>{
 assert.ok(ctx.stampCard({target:5,count:-2}).includes('0 of 5'));
 assert.equal((ctx.stampCard({target:10000,count:1}).match(/class="coffee-stamp /g)||[]).length,50);
});


test('stamp ledger explains complete cards and qualifying items behind remaining stamps',()=>{
 const html=ctx.stampLedger({offer_id:7,target:5,total:8},[{offer_id:7,order_number:3,quantity:6,items:[{name:'Filter Coffee',unit:'cup',qty:5},{name:'Bun Maska',unit:'piece',qty:1}]}]);
 assert.ok(html.includes('8 total qualifying paid items = 1 completed reward card(s) + 3 stamps'));
 assert.ok(html.includes('Order #3: +6 stamps'));
 assert.ok(html.includes('Filter Coffee · cup × 5'));
 assert.ok(html.includes('Bun Maska · piece × 1'));
});
