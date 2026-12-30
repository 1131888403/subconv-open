// Filled by build.js only for an explicitly configured, same-origin HTTPS deployment.
const CONFIGURED_RELAY_ORIGIN = /*__RELAY_ORIGIN__*/ "";
const SELF_HOSTED_RELAY = CONFIGURED_RELAY_ORIGIN && globalThis.location?.origin === CONFIGURED_RELAY_ORIGIN
  ? CONFIGURED_RELAY_ORIGIN : '';
const RELAY_ID_RE = /^[A-Za-z0-9_-]{1,128}$/;
const DEFAULT_BROWSER_UA='clash-verge/v1.3.6';
const PUBLIC_PROXY_MODES=new Set(['auto','allorigins','codetabs','corslol','jina','custom']);
const SUBSCRIPTION_LIMIT=8*1024*1024;
const RELAY_SETUP_HINT='此页面未绑定自建 relay；公开版没有托管中转。请按照部署文档配置同源 HTTPS 站点。';
function dl(blob,name){
  const a=document.createElement('a'); const u=URL.createObjectURL(blob);
  a.href=u; a.download=name; document.body.appendChild(a); a.click();
  setTimeout(()=>{ URL.revokeObjectURL(u); a.remove(); },800);
}
function $(id){ return document.getElementById(id); }
let SUB_META={source:'browser',upload:0,download:0,total:0,expire:null,used:0,remaining:null,title:null};
function humanBytes(n){ if(n==null) return '未知'; const u=['B','KB','MB','GB','TB']; let x=Number(n)||0,i=0; while(x>=1024&&i<4){x/=1024;i++;} return (i?x.toFixed(2):Math.round(x))+' '+u[i]; }
function renderMeta(){
  const m=SUB_META, has=m.upload||m.download||m.total||m.expire;
  $('c-meta').style.display='block'; $('meta-source').textContent=has?'（订阅提供的信息）':'（未提供流量信息）';
  $('meta-stats').innerHTML=has ? `<span>上传 <b>${humanBytes(m.upload)}</b></span><span>下载 <b>${humanBytes(m.download)}</b></span><span>已用 <b>${humanBytes(m.used)}</b></span><span>剩余 <b>${humanBytes(m.remaining)}</b></span><span>到期 <b>${m.expire?new Date(m.expire*1000).toLocaleString():'未知'}</b></span>` : '<span>没有可用的订阅流量信息；仍可转换节点。</span>';
}
function parseUserinfo(v){
  const m={source:'Subscription-Userinfo',upload:0,download:0,total:0,expire:null};
  String(v||'').split(/[;,&]/).forEach(p=>{
    const [key,value]=p.trim().split('=');
    const k=key.trim().toLowerCase().replace(/-/g,'_'), n=Number(value);
    if(Number.isFinite(n)&&n>=0&&['expire','upload','download','total'].includes(k))m[k]=n;
  });
  m.used=m.upload+m.download; m.remaining=m.total?Math.max(0,m.total-m.used):null; return m;
}
function subscriptionUrl(text){
  let u;
  try{u=new URL(String(text||'').trim());}catch(_e){throw Error('请输入有效的 HTTP(S) 订阅链接。');}
  if(!['http:','https:'].includes(u.protocol)||!u.hostname||u.username||u.password)throw Error('订阅链接必须是 HTTP(S)，且不能包含内嵌用户名或密码。');
  return u;
}
function confirmPublicProxyMode(mode){
  if(!PUBLIC_PROXY_MODES.has(mode))return true;
  return typeof window.confirm==='function'&&window.confirm(
    '所选第三方代理将收到完整订阅链接，其中可能包含可访问你账户的凭据；它也可能保留该链接。\n\n只在信任该服务时继续。建议优先直连、用文件/粘贴，或使用自己的 relay。'
  );
}
function relayFetch(path,{body,signal}={}){
  if(!SELF_HOSTED_RELAY)throw Error(RELAY_SETUP_HINT);
  const options={cache:'no-store',credentials:'same-origin',mode:'same-origin',redirect:'error',referrerPolicy:'no-referrer',signal};
  if(body!==undefined)Object.assign(options,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  return fetch(SELF_HOSTED_RELAY+path,options);
}
async function readSubscriptionBody(res){
  if(Number(res.headers?.get('content-length'))>SUBSCRIPTION_LIMIT)throw Error('订阅大小超过 8 MiB。');
  if(!res.body?.getReader){
    const text=await res.text();
    if(new TextEncoder().encode(text).length>SUBSCRIPTION_LIMIT)throw Error('订阅大小超过 8 MiB。');
    return text;
  }
  const reader=res.body.getReader(), decoder=new TextDecoder(), parts=[];
  let size=0;
  try{
    while(true){
      const {done,value}=await reader.read();
      if(done)break;
      size+=value.byteLength;
      if(size>SUBSCRIPTION_LIMIT){await reader.cancel();throw Error('订阅大小超过 8 MiB。');}
      parts.push(decoder.decode(value,{stream:true}));
    }
    return parts.join('')+decoder.decode();
  }finally{reader.releaseLock();}
}
async function fetchRawSingleSource(rawUrl,uaStr,revision,mode){
  const url=subscriptionUrl(rawUrl).href, encoded=encodeURIComponent(url), ua=uaStr||DEFAULT_BROWSER_UA;
  const thirdParty={allorigins:'https://api.allorigins.win/raw?url='+encoded,codetabs:'https://api.codetabs.com/v1/proxy?quest='+encoded,corslol:'https://api.cors.lol/?url='+encoded,jina:'https://r.jina.ai/'+url};
  let endpoints;
  if(mode==='personal'){
    if(!SELF_HOSTED_RELAY)throw Error(RELAY_SETUP_HINT);
    endpoints=[null];
  }else if(mode==='auto'){
    endpoints=[url,...Object.values(thirdParty)];
  }else if(mode==='custom'){
    const template=$('i-proxy').value.trim();
    if(!template.includes('{url}'))throw Error('自定义代理必须使用 {url} 占位符。');
    const endpoint=subscriptionUrl(template.replaceAll('{url}',encoded).replaceAll('{ua}',encodeURIComponent(ua)));
    if(endpoint.protocol!=='https:')throw Error('自定义代理必须使用 HTTPS。');
    endpoints=[endpoint.href];
  }else if(Object.hasOwn(thirdParty,mode))endpoints=[thirdParty[mode]];
  else endpoints=[url];
  let last;
  for(const endpoint of endpoints){
    if(revision!==urlInputRevision)return null;
    const ctrl=new AbortController(), timer=setTimeout(()=>ctrl.abort(),mode==='personal'?45000:20000);
    try{
      const r=endpoint===null?await relayFetch('/my-fetch',{body:{url,ua},signal:ctrl.signal})
        :await fetch(endpoint,{signal:ctrl.signal,credentials:'omit',cache:'no-store',referrerPolicy:'no-referrer'});
      if(!r.ok)throw Error(r.status===401&&endpoint===null?'请先通过自建站的访问验证。':'HTTP '+r.status);
      const text=await readSubscriptionBody(r);
      if(revision!==urlInputRevision)return null;
      const parsed=parseSubscriptionText(text);
      if(!parsed.nodes.length)throw Error(parsed.warn||'响应内容无法解析为节点');
      const header=r.headers?.get('subscription-userinfo');
      return {text,meta:header?parseUserinfo(header):null};
    }catch(e){last=e.name==='AbortError'?Error('请求超时'):e;}
    finally{clearTimeout(timer);}
  }
  throw last||Error('无法抓取订阅');
}
function setRelayFeedback(kind,text){
  const el=$('relay-feedback');
  if(!el)return;
  el.hidden=!text; el.className='relay-feedback '+(kind||'notice'); el.textContent=text||'';
}
async function relayJson(path,body){
  const ctrl=new AbortController(), timer=setTimeout(()=>ctrl.abort(),30000);
  try{
    const r=await relayFetch(path,{body,signal:ctrl.signal});
    if(r.status===401)throw Error('请先通过自建站的访问验证。');
    if(r.status===404){const e=Error('没有找到中转链接或端点。');e.status=404;throw e;}
    if(!r.headers?.get('content-type')?.toLowerCase().startsWith('application/json'))throw Error('服务未返回 JSON，请检查自建站路由（HTTP '+r.status+'）。');
    const data=await r.json();
    if(!r.ok)throw Error(typeof data?.error==='string'?data.error:'HTTP '+r.status);
    return data;
  }catch(e){if(e.name==='AbortError')throw Error('请求超时，请检查自建中转。');throw e;}
  finally{clearTimeout(timer);}
}
function showRelayResult(url){
  $('relay-url').value=url;
  $('relay-result').hidden=false;
  $('relay-qr').innerHTML=''; $('relay-qr').style.display='none'; $('relay-qr-down').style.display='none';
  $('relay-result').scrollIntoView?.({behavior:'smooth',block:'nearest'});
}
function copyRelay(){
  const url=$('relay-url').value;
  if(url)copyText(url,ok=>setRelayFeedback(ok?'success':'notice',ok?'已复制订阅链接。':'复制失败，请从上方输入框手动复制。'));
}
function showNodes(){
  $('c-nodes').style.display='block';
  const rm=FILTER_APPLIED.removed?.length||0;
  $('cnt').textContent=NODES.length+' 个节点'+(rm?'（已删 '+rm+'）':'');
  $('nodes').innerHTML=NODES.map((n,i)=>`<div class="node"><div class="node-row"><div><b>${esc(n.name)}</b><small>${esc(n._orig&&n._orig!==n.name?n._orig+' · ':'')}${esc(n.protocol)} · ${esc(n.server)}:${esc(n.port)}</small></div><button type="button" class="node-x" title="删除此节点" onclick="toggleNodeHidden(${i})">✕</button></div></div>`).join('');
  $('c-filter').style.display=MASTER.length?'block':'none';
  renderFilterPanels();
}
let urlInputRevision=0;
function resetUrlResults(){
  LAST_PARSED_RELAY_SCOPE='';
  urlInputRevision++;
  if(typeof clearFilterDebounce==='function')clearFilterDebounce();
  NODES.length=0; MASTER.length=0;
  FILTER_APPLIED={kept:[],removed:[],groups:[],pinned:[]};
  SUB_META={source:'browser',upload:0,download:0,total:0,expire:null,used:0,remaining:null,title:null};
  for(const id of ['c-filter','c-nodes','c-meta'])$(id).style.display='none';
  for(const id of ['nodes','cnt','msg','outputs','gmsg'])$(id).textContent='';
  $('msg').className=$('gmsg').className='msg'; $('empty-out').style.display='block';
  if(!ACTIVE_RELAY_EDIT){$('relay-result').hidden=true;$('relay-url').value='';setRelayFeedback('','');}
  updateMergeBadge();
}
async function run(){
  if($('btn-run').disabled)return;
  const revision=++urlInputRevision, tab=currentTab();
  $('btn-run').disabled=true; $('loading').style.display='block'; $('msg').textContent='';
  SUB_META={source:'browser',upload:0,download:0,total:0,expire:null,used:0,remaining:null,title:null};
  try{
    let r;
    if(tab==='url'){
      const sources=getActiveSources(), mode=$('i-fetch').value;
      if(!sources.length)throw Error('请输入订阅 URL');
      if(!confirmPublicProxyMode(mode))throw Error('已取消；订阅链接未发送。');
      if(sources.length>=2){
        const merged=await fetchMergedSubscriptions(sources,revision,mode);
        if(!merged||revision!==urlInputRevision)return;
        r=merged.parsed;
      }else{
        const one=await fetchRawSingleSource(sources[0].url,sources[0].ua,revision,mode);
        if(!one||revision!==urlInputRevision)return;
        if(one.meta)SUB_META=one.meta;
        r=loadContent(one.text);
      }
    }else{
      let text;
      if(tab==='file'){
        const file=$('i-file').files[0];
        if(!file)throw Error('请选择文件');
        if(file.size>SUBSCRIPTION_LIMIT)throw Error('订阅大小超过 8 MiB。');
        text=await file.text();
      }else text=$('i-text').value;
      if(revision!==urlInputRevision)return;
      if(text.length>SUBSCRIPTION_LIMIT||new TextEncoder().encode(text).length>SUBSCRIPTION_LIMIT)throw Error('订阅大小超过 8 MiB。');
      r=loadContent(text);
    }
    if(!r.n&&!r.master)throw Error(r.warn||'无法解析订阅');
    LAST_PARSED_RELAY_SCOPE=relayParseScope();
    restoreRelayFilterSnapshot();
    r.n=NODES.length;
    const failed=r.failedSources||[];
    $('msg').className='msg '+(failed.length||!r.n?'warn':'ok');
    $('msg').textContent=`${r.format}，母本 ${r.master||r.n} 个节点；生效 ${r.n} 个`+(failed.length?'；'+failed.length+' 个订阅源失败（'+failed.map(s=>s.label).slice(0,3).join('、')+'）':'');
    showNodes(); renderMeta();
  }catch(e){if(revision===urlInputRevision){
    $('msg').className='msg err'; $('msg').textContent='错误：'+e.message;
  }}finally{$('btn-run').disabled=false;$('loading').style.display='none';}
}
function copyText(text,onResult){
  const done=ok=>{
    if(typeof onResult==='function')return onResult(ok);
    const g=$('gmsg'); g.className=ok?'msg ok':'msg warn';
    g.textContent=ok?'已复制到剪贴板':'复制失败，请从预览框手动复制';
  };
  if(navigator.clipboard?.writeText){navigator.clipboard.writeText(text).then(()=>done(true),()=>done(false));return;}
  const ta=document.createElement('textarea'); ta.value=String(text); ta.style.position='fixed'; ta.style.opacity='0';
  document.body.appendChild(ta);
  try{ta.select();done(Boolean(document.execCommand('copy')));}catch(_e){done(false);}finally{ta.remove();}
}
function addResult(out,label,name,type,data){
  const card=document.createElement('div'); card.className='result-card';
  const head=document.createElement('div'); head.className='result-head'; head.innerHTML='<span><b>'+label+'</b><small> · '+name+' · '+new Blob([data]).size+' B</small></span>';
  const actions=document.createElement('div'); actions.className='result-actions';
  const pre=document.createElement('pre'); pre.className='preview'; pre.textContent=data;
  [['⬇️ 下载',()=>dl(new Blob([data],{type}),name)],['📋 复制',()=>copyText(data)],['👁️ 预览',()=>pre.classList.toggle('show')]].forEach(([text,fn])=>{const b=document.createElement('button');b.type='button';b.className='btn btn-line mini';b.textContent=text;b.onclick=fn;actions.appendChild(b);});
  card.append(head,actions,pre); out.appendChild(card);
}
function gen(){
  const gmsg=$('gmsg'); if(!NODES.length){gmsg.className='msg err';gmsg.textContent='请先解析订阅并至少保留一个节点';return;}
  const selected=[...document.querySelectorAll('#fmts .choice.on')]; if(!selected.length){gmsg.className='msg warn';gmsg.textContent='请至少选择一种输出格式';return;}
  const opt={}; document.querySelectorAll('#opts .choice.on').forEach(x=>opt[x.dataset.o]=true); const out=$('outputs'); out.textContent='';
  const defs={clash:['Clash Meta','config.yaml','text/yaml'],singbox:['sing-box','config.json','application/json'],v2ray:['v2ray 订阅','v2ray.txt','text/plain'],surfboard:['Surge','surge.conf','text/plain'],qx:['Quantumult X','quantumult-x.conf','text/plain']};
  selected.forEach(x=>{const f=x.dataset.f,d=defs[f];let data=f==='clash'?buildClash(NODES,opt):f==='singbox'?buildSing(NODES,opt):f==='v2ray'?b64e(buildV2Ray(NODES,opt)):f==='surfboard'?buildSurge(NODES,opt):buildQX(NODES,opt);if(f==='clash'&&(SUB_META.upload||SUB_META.download||SUB_META.total||SUB_META.expire))data='# Subscription-Userinfo: upload='+SUB_META.upload+'; download='+SUB_META.download+'; total='+SUB_META.total+'; expire='+(SUB_META.expire||0)+'\n'+data;addResult(out,d[0],d[1],d[2],data);});
  addResult(out,'订阅信息','subscription-meta.json','application/json',JSON.stringify({...SUB_META,node_count:NODES.length},null,2));
  $('empty-out').style.display='none';gmsg.className='msg ok';gmsg.textContent='已生成 '+selected.length+' 个配置，可下载、复制或预览';$('result-card').scrollIntoView?.({behavior:'smooth',block:'start'});
}
function loadDemo(){
  switchTab('text');
  $('i-text').value='trojan://synthetic-demo@hk01.example.com:443#HK-Demo\nss://'+b64e('aes-128-gcm:synthetic-demo')+'@us.example.com:443#US-Demo';
  run();
}
function switchTab(t){
  if(currentTab()!==t)resetUrlResults();
  document.querySelectorAll('.tab').forEach(x=>x.classList.toggle('on',x.dataset.t===t));
  document.querySelectorAll('.pane').forEach(x=>x.classList.remove('on')); $('p-'+t).classList.add('on');
}
function applyNameTagSelection(mode,refresh=true){
  NAMETAG.mode=['off','host','ip','port'].includes(mode)?mode:'off'; NAMETAG.markDup=NAMETAG.mode!=='off';
  document.querySelectorAll('#nametag-mode .choice').forEach(btn=>{
    const on=btn.dataset.nt===NAMETAG.mode; btn.classList.toggle('on',on); btn.setAttribute('aria-pressed',String(on));
  });
  if(refresh)refreshNameTags();
}
window.addEventListener('DOMContentLoaded',()=>{
  document.querySelectorAll('.tab').forEach(x=>x.onclick=()=>switchTab(x.dataset.t));
  document.querySelectorAll('.choice').forEach(x=>{
    if(x.id==='merge-prefix-toggle')return;
    x.onclick=()=>{
      if(x.dataset.nt){applyNameTagSelection(x.dataset.nt);return;}
      if(x.dataset.fd){toggleDupDrop();return;}
      const on=!x.classList.contains('on');x.classList.toggle('on',on);x.setAttribute('aria-pressed',String(on));
    };
  });
  for(const id of ['i-url','i-url-name','i-text'])$(id).addEventListener('input',resetUrlResults);
  for(const id of ['i-ua','i-file'])$(id).addEventListener('change',resetUrlResults);
  $('i-proxy').addEventListener('input',resetUrlResults);
  $('i-fetch').onchange=()=>{
    const mode=$('i-fetch').value, custom=mode==='custom';
    $('i-proxy').style.display=$('custom-hint').style.display=custom?'block':'none';
    $('ua-hint').textContent=mode==='personal'?'仅自建服务器会转发这里选定的 UA。':'直连使用浏览器自身的 UA；第三方代理是否转发 UA 由其实现决定。';
    resetUrlResults();
  };
  $('i-fetch').querySelector('option[value="personal"]').disabled=!SELF_HOSTED_RELAY;
  $('public-relay-controls').hidden=!SELF_HOSTED_RELAY;
  $('relay-setup').hidden=!!SELF_HOSTED_RELAY;
  $('btn-converted-relay').disabled=!SELF_HOSTED_RELAY;
  renderMergeSources(); renderRelayHistory(); publicRenderEdit();
  const url=new URLSearchParams(location.search).get('url')||new URLSearchParams(location.search).get('sub');
  if(url&&url.length<=4096){try{$('i-url').value=subscriptionUrl(url).href;}catch(_e){}}
});
