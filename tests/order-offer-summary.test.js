const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/app.js','utf8');
const ctx={esc:v=>String(v??'').replaceAll('<','&lt;')};vm.createContext(ctx);
vm.runInContext(source.match(/function stampOfferSummary[^\n]+/)[0],ctx);
test('counter panel shows the saved programme name and target separately from a discount',()=>{
 const html=ctx.stampOfferSummary({status:'open',loyalty_offer_id:7,loyalty_offer:{id:7,name:'Coffee five',target:5}});
 assert.ok(html.includes('Selected stamp programme: Coffee five'));
 assert.ok(html.includes('Buy 5'));
 assert.ok(html.includes('after full payment'));
 assert.ok(html.includes('does not apply a discount'));
 assert.ok(source.includes('${stampOfferSummary(o)}'));
});
test('unselected orders clearly show Automatic and offer names are escaped',()=>{
 assert.ok(ctx.stampOfferSummary({}).includes('Stamp programme: Automatic'));
 assert.ok(ctx.stampOfferSummary({loyalty_offer:{name:'<img>',target:5},status:'open'}).includes('&lt;img>'));
});
