let installPrompt=null;
const installBanner=document.querySelector('#installBanner');
const installButton=document.querySelector('#installApp');
const standalone=window.matchMedia('(display-mode: standalone)').matches||navigator.standalone;
if('serviceWorker' in navigator&&window.isSecureContext){
  navigator.serviceWorker.register('/sw.js').catch(()=>{});
}
window.addEventListener('beforeinstallprompt',event=>{
  event.preventDefault();installPrompt=event;if(!standalone)installBanner.hidden=false;
});
window.addEventListener('appinstalled',()=>{installBanner.hidden=true;installPrompt=null});
installButton.addEventListener('click',async()=>{
  if(!installPrompt)return;
  installBanner.hidden=true;await installPrompt.prompt();await installPrompt.userChoice;installPrompt=null;
});
document.querySelector('#dismissInstall').addEventListener('click',()=>{installBanner.hidden=true});
