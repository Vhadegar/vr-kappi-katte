const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const ctx={};vm.createContext(ctx);vm.runInContext(fs.readFileSync('static/menu-visuals.js','utf8'),ctx);
test('menu imagery distinguishes vegetarian noodles, egg noodles and beverages',()=>{
 assert.equal(ctx.menuVisual({name:'Egg Maggi'}).image,'egg-maggi');
 assert.equal(ctx.menuVisual({name:'Corn Cheese Maggi'}).image,'maggi');
 assert.equal(ctx.menuVisual({name:'Filter Coffee'}).image,'coffee');
 assert.equal(ctx.menuVisual({name:'Half Tea'}).image,'tea');
 assert.equal(ctx.menuVisual({name:'Bun Maska + Coffee'}).image,'combo');
 assert.equal(ctx.menuVisual({name:'Cold Coffee'}).image,'cold-coffee');
 assert.equal(ctx.menuVisual({name:'Lemon Soda'}).image,'lemon');
});
test('generated markup uses only local images and falls back to the brand for unknown products',()=>{
 const picture=ctx.menuPicture({name:'Tea'});
 assert.match(picture,/src="\/menu-images\/tea.png\?v=1"/);
 assert.ok(picture.includes('loading="lazy"'));
 assert.ok(!picture.includes('http'));
 assert.ok(ctx.menuPicture({name:'Mineral Water'}).includes('/icons/shop-logo.png'));
});
