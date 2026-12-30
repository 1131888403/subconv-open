/* ================= 二维码（纯前端本地生成） =================
 * 依赖 vendor/qrcode.js（Kazuhiko Arase 的 qrcode-generator，MIT License）。
 * 二维码在本机生成，不把订阅链接（含密钥）发送给任何第三方服务。
 */
function qrTypeNumber(text){
  const s=String(text||'');
  if(typeof qrcode==='function' && s){
    try{
      const qr=qrcode(0,'M');
      qr.addData(s); qr.make();
      const ver=Math.round((qr.getModuleCount()-17)/4);
      if(ver>=1 && ver<=40) return ver;
    }catch(_e){}
  }
  const bytes=unescape(encodeURIComponent(s)).length;
  if(bytes<=14) return 1;
  if(bytes<=26) return 2;
  if(bytes<=42) return 3;
  if(bytes<=62) return 4;
  if(bytes<=84) return 5;
  if(bytes<=106) return 6;
  if(bytes<=152) return 8;
  if(bytes<=213) return 10;
  if(bytes<=330) return 13;
  return 40;
}
function qrCellSize(text){
  return qrTypeNumber(text);
}
function makeQRCanvas(text,px){
  if(typeof qrcode!=='function'||!text) return null;
  let qr;
  try{
    qr=qrcode(0,'M');
    if(!qr) return null;
    qr.addData(String(text)); qr.make();
  }catch(_e){
    return null;
  }
  const mod=qr.getModuleCount(), n=mod+8, s=Math.ceil((px||240)/n);
  if(n<=0||mod<=0) return null;
  const cv=document.createElement('canvas');
  cv.width=s*n; cv.height=s*n;
  const ctx=cv.getContext('2d');
  ctx.fillStyle='#ffffff'; ctx.fillRect(0,0,cv.width,cv.height);
  ctx.fillStyle='#0b0e1a';
  for(let r=0;r<mod;r++) for(let c=0;c<mod;c++) if(qr.isDark(r,c)) ctx.fillRect((c+4)*s,(r+4)*s,s,s);
  return cv;
}
function showQR(id,text){
  const wrap=document.getElementById(id);
  if(!wrap) return;
  wrap.innerHTML='';
  const cv=makeQRCanvas(text,240);
  if(!cv){ wrap.textContent='二维码生成失败'; wrap.style.display='block'; return; }
  wrap.appendChild(cv);
  wrap.style.display='flex';
}
function downQRBlob(text){
  const cv=makeQRCanvas(text,360);
  return cv && cv.toDataURL('image/png');
}
function downloadQR(note,text){
  const data=downQRBlob(text);
  if(!data){
    if(typeof setRelayFeedback==='function') setRelayFeedback('error','二维码生成失败（链接过长或不支持）');
    else { const m=$('msg'); if(m){m.className='msg err';m.textContent='二维码生成失败';} }
    return;
  }
  const a=document.createElement('a');
  a.href=data; a.download=(note||'subscription')+'-qrcode.png';
  document.body.appendChild(a); a.click(); setTimeout(()=>a.remove(),900);
}
function showRelayQR(){
  const url=($('relay-url')&&$('relay-url').value||'').trim();
  if(!url){
    if(typeof setRelayFeedback==='function') setRelayFeedback('notice','请先生成订阅链接');
    else { const m=$('msg'); if(m){m.className='msg warn';m.textContent='请先生成订阅链接';} }
    return;
  }
  showQR('relay-qr',url);
  const down=$('relay-qr-down'); if(down) down.style.display='inline-block';
}
function downloadRelayQR(){
  const url=($('relay-url')&&$('relay-url').value||'').trim();
  if(!url){
    if(typeof setRelayFeedback==='function') setRelayFeedback('notice','请先生成订阅链接');
    else { const m=$('msg'); if(m){m.className='msg warn';m.textContent='请先生成订阅链接';} }
    return;
  }
  downloadQR('subconv-subscription',url);
}