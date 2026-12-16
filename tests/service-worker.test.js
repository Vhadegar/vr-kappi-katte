const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const listeners={},cached=[],deleted=[];
const context={URL,self:{location:{origin:'https://billing.ngrok.app'},addEventListener:(kind,fn)=>listeners[kind]=fn,skipWaiting:async()=>{},clients:{claim:async()=>{}}},
  caches:{open:async()=>({addAll:async urls=>cached.push(...urls)}),keys:async()=>['kk-install-old','other-app'],delete:async key=>deleted.push(key),match:async()=>({offline:true})},
  fetch:async(request,options)=>{assert.equal(options.cache,'no-store');throw Error('Network unavailable')}};
vm.runInNewContext(fs.readFileSync(require.resolve('../static/sw.js'),'utf8'),context);
(async()=>{
  let pending;listeners.install({waitUntil:p=>pending=p});await pending;
  assert(cached.includes('/offline.html')&&!cached.includes('/')&&!cached.some(url=>url.startsWith('/api/')));
  for(const [url,method,mode] of [['/api/state','GET','navigate'],['/api/action','POST','cors'],['/style.css','GET','cors']]){
    let intercepted=false;listeners.fetch({request:{url:'https://billing.ngrok.app'+url,method,mode},respondWith:()=>intercepted=true});assert.equal(intercepted,false);
  }
  let response;listeners.fetch({request:{url:'https://billing.ngrok.app/',method:'GET',mode:'navigate'},respondWith:p=>response=p});assert.equal((await response).offline,true);
  listeners.activate({waitUntil:p=>pending=p});await pending;assert.deepEqual(deleted,['kk-install-old']);
  console.log('PASS: install cache excludes billing pages/API and offline navigation cannot queue orders');
})().catch(error=>{console.error(error);process.exitCode=1});
