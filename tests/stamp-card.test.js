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
