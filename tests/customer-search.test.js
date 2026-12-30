const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/receivables.js','utf8');
const ctx={esc:v=>String(v??'').replaceAll('<','&lt;')};vm.createContext(ctx);vm.runInContext(source.match(/function customerSearchResults[^\n]+/)[0],ctx);
test('customer search renders selectable names and mobiles without the old dropdown',()=>{
 const html=ctx.customerSearchResults([{id:42,name:'Suma',phone:'9945751088'}]);
 assert.ok(html.includes('data-pick-customer="42"'));
 assert.ok(html.includes('Suma')&&html.includes('9945751088'));
 assert.ok(source.includes('customers?q='));
 assert.ok(!source.includes('<select name="contact">'));
});
test('empty customer search allows manual entry and names are escaped',()=>{
 assert.ok(ctx.customerSearchResults([]).includes('No saved customer matches'));
 assert.ok(ctx.customerSearchResults([{id:1,name:'<img>',phone:''}]).includes('&lt;img>'));
});


test('used offer name/date edits stay in place while earning changes request a revision',()=>{
 const offerSource=fs.readFileSync('static/loyalty.js','utf8');vm.runInContext(offerSource.match(/function offerTermsChanged[^\n]+/)[0],ctx);
 const old={kind:'STAMPS',target:5,item_ids:[3,4],reward_kind:'FREE_ITEM',reward_item_id:7,reward_value:0,minimum_spend:0,valid_days:10,code:null};
 assert.equal(ctx.offerTermsChanged(old,{...old,name:'New name',ends_on:'2027-02-01',target:'5',item_ids:[4,3]}),false);
 assert.equal(ctx.offerTermsChanged(old,{...old,target:10}),true);
 assert.equal(ctx.offerTermsChanged(old,{...old,item_ids:[3]}),true);
});
