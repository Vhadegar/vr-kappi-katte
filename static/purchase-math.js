// Decimal input -> integer cents, rounded half up like SQL/Python. No binary-float price multiplication.
function purchaseScaled(value, scale) {
  const s=String(value).trim();
  if(!/^(?:\d+(?:\.\d*)?|\.\d+)$/.test(s))return null;
  const [whole,fraction='']=s.split('.');
  if(fraction.length>scale)return null;
  return BigInt(whole||'0')*10n**BigInt(scale)+BigInt((fraction+'0'.repeat(scale)).slice(0,scale)||'0');
}
function purchaseLineCents(quantity, rate) {
  const q=purchaseScaled(quantity,4),r=purchaseScaled(rate,4);
  if(q===null||r===null)return null;
  const cents=Number((q*r+500000n)/1000000n);
  return Number.isSafeInteger(cents)?cents:null;
}
function purchaseMoneyCents(value) {
  const amount=purchaseScaled(value,2);
  if(amount===null)return null;
  const result=Number(amount);
  return Number.isSafeInteger(result)?result:null;
}
if(typeof module!=='undefined')module.exports={purchaseLineCents,purchaseMoneyCents};
