/* Anonymous, same-origin relay management. Nothing synchronizes local history. */
const PUBLIC_ANON_HISTORY_KEY='subconv_relay_history_v1_public';
const PUBLIC_ANON_HISTORY_MAX=30;
const PUBLIC_RELAY_MODES={full:'全量',filtered:'筛选',converted:'转换'};
const PUBLIC_RELAY_TARGETS=['clash','singbox','uri'];
const PUBLIC_RELAY_OPTIONS=['region','test','rule','lan'];
let PUBLIC_ANON_HISTORY=[];
let ACTIVE_RELAY_EDIT=null;
let LAST_PARSED_RELAY_SCOPE='';
function publicRelayUrl(raw){
  const u=subscriptionUrl(raw);
  if(!SELF_HOSTED_RELAY||u.origin!==SELF_HOSTED_RELAY||!/^\/sub\/[A-Za-z0-9_-]{1,128}$/.test(u.pathname))
    throw Error('仅支持当前自建站生成的 /sub/<id> 中转链接。');
  u.hash='';
  return u;
}
function publicNormalizeRecord(raw){
  try{
    const id=typeof raw?.id==='string'?raw.id:'';
    if(!RELAY_ID_RE.test(id))return null;
    const relayUrl=publicRelayUrl(raw.relayUrl);
    if(relayUrl.pathname!=='/sub/'+id)return null;
    relayUrl.search='';
    const sources=Array.isArray(raw.sources)&&raw.sources.length>=2?raw.sources.slice(0,MAX_MERGE_SOURCES).map(s=>({url:subscriptionUrl(s.url).href,name:sanitizeSourceNameJS(s.name),ua:String(s.ua||'').slice(0,128)})):null;
    return {
      id,relayUrl:relayUrl.href,manageToken:typeof raw.manageToken==='string'&&RELAY_ID_RE.test(raw.manageToken)?raw.manageToken:'',
      mode:Object.hasOwn(PUBLIC_RELAY_MODES,raw.mode)?raw.mode:'full',label:String(raw.label||'').trim().slice(0,40)||'订阅',
      url:raw.url?subscriptionUrl(raw.url).href:'',sources,prefix:raw.prefix!==false,ua:String(raw.ua||DEFAULT_BROWSER_UA).slice(0,128),
      tag:['off','host','ip','port'].includes(raw.tag)?raw.tag:'off',target:PUBLIC_RELAY_TARGETS.includes(raw.target)?raw.target:'',
      options:Object.fromEntries(PUBLIC_RELAY_OPTIONS.map(k=>[k,raw.options?.[k]===true])),
      filters:raw.filters&&typeof raw.filters==='object'?{kw:String(raw.filters.kw||'').slice(0,4096),drop_dup:raw.filters.drop_dup===true,
        hidden:(Array.isArray(raw.filters.hidden)?raw.filters.hidden:[]).slice(0,300).filter(x=>x&&typeof x==='object').map(x=>({protocol:String(x.protocol||''),server:String(x.server||''),port:String(x.port||''),name:String(x.name||'')}))}:null,
      updatedAt:Number(raw.updatedAt)||Date.now()
    };
  }catch(_e){return null;}
}
function publicLocalHistorySave(){
  try{localStorage.setItem(PUBLIC_ANON_HISTORY_KEY,JSON.stringify(PUBLIC_ANON_HISTORY));return true;}catch(_e){return false;}
}
function renderRelayHistory(){
  try{
    const data=JSON.parse(localStorage.getItem(PUBLIC_ANON_HISTORY_KEY)||'[]');
    PUBLIC_ANON_HISTORY=SELF_HOSTED_RELAY&&Array.isArray(data)?data.slice(0,PUBLIC_ANON_HISTORY_MAX).map(publicNormalizeRecord).filter(Boolean):[];
  }catch(_e){PUBLIC_ANON_HISTORY=[];}
  publicRenderHistory();
}
function findRelayHistory(id){return PUBLIC_ANON_HISTORY.find(x=>x.id===id)||null;}
function recordRelayHistory(raw){
  const item=publicNormalizeRecord(raw);
  if(!item)throw Error('服务器返回了无效的 relay 链接。');
  PUBLIC_ANON_HISTORY=[item,...PUBLIC_ANON_HISTORY.filter(x=>x.id!==item.id)].slice(0,PUBLIC_ANON_HISTORY_MAX);
  const persisted=publicLocalHistorySave(); publicRenderHistory();
  return {item,persisted};
}
function appendHistoryButton(parent,text,action,principal=false){
  const button=document.createElement('button'); button.type='button'; button.className='btn mini '+(principal?'btn-primary':'btn-line');
  button.textContent=text; button.addEventListener('click',()=>action(button)); parent.appendChild(button);
}
function publicRenderHistory(){
  const box=$('relay-history-list');
  if(!box)return;
  box.textContent='';
  $('relay-history-count').textContent=PUBLIC_ANON_HISTORY.length?PUBLIC_ANON_HISTORY.length+' 条':'';
  $('relay-history-clear').hidden=!PUBLIC_ANON_HISTORY.length;
  if(!PUBLIC_ANON_HISTORY.length){box.textContent='暂无记录；创建自建订阅后会显示在这里。';return;}
  for(const rec of PUBLIC_ANON_HISTORY){
    const card=document.createElement('div'), label=document.createElement('b'), actions=document.createElement('div');
    card.className='public-history-item'; actions.className='btn-row';
    label.textContent=rec.label+' · '+PUBLIC_RELAY_MODES[rec.mode]+' · '+rec.id.slice(0,6)+'…'; card.append(label,actions);
    appendHistoryButton(actions,'复制',()=>copyText(rec.relayUrl,ok=>setRelayFeedback(ok?'success':'notice',ok?'已复制订阅链接。':'复制失败。可点击「查看链接」手动复制。')));
    appendHistoryButton(actions,'查看链接',()=>showRelayResult(rec.relayUrl));
    appendHistoryButton(actions,'一键导入',()=>openQuickImportRelay(rec.relayUrl),true);
    appendHistoryButton(actions,'查状态',btn=>publicCheckStatus(rec.relayUrl,btn));
    if(rec.manageToken){
      appendHistoryButton(actions,'载入编辑',()=>publicLoadEdit(rec.id));
      appendHistoryButton(actions,'刷新缓存',btn=>publicRefreshRelay(rec.id,btn));
      appendHistoryButton(actions,'吊销',btn=>publicRevokeRelay(rec.id,btn));
    }
    appendHistoryButton(actions,'备注',()=>publicRename(rec.id));
    appendHistoryButton(actions,'移除本机记录',()=>publicRemoveHistory(rec.id));
    box.appendChild(card);
  }
}
function publicRename(id){
  const r=findRelayHistory(id);
  if(!r)return;
  const label=window.prompt('修改本机备注（不会发送到 relay）',r.label);
  if(label?.trim()){
    r.label=label.trim().slice(0,40);
    const saved=publicLocalHistorySave(); publicRenderHistory();
    setRelayFeedback(saved?'success':'notice',saved?'已修改本机备注。':'备注只在当前页生效，浏览器存储不可用。');
  }
}
function publicRemoveHistory(id,ask=true){
  const r=findRelayHistory(id);
  if(!r||ask&&!window.confirm(r.manageToken?'移除会丢失本机管理凭据，服务器链接仍有效。确定移除？':'仅移除本机记录，确定？'))return;
  PUBLIC_ANON_HISTORY=PUBLIC_ANON_HISTORY.filter(x=>x.id!==id);
  if(ACTIVE_RELAY_EDIT===id)publicExitEdit();
  const saved=publicLocalHistorySave(); publicRenderHistory();
  if(ask)setRelayFeedback(saved?'success':'notice',saved?'已移除本机记录。':'浏览器存储不可用，无法确认已永久移除。');
}
function clearRelayHistory(){
  if(!window.confirm('清空本机历史会丢失其中的管理凭据，不会吊销服务器上的 relay。确定清空？'))return;
  PUBLIC_ANON_HISTORY=[]; publicExitEdit();
  const saved=publicLocalHistorySave(); publicRenderHistory();
  setRelayFeedback(saved?'success':'notice',saved?'已清空本机历史。':'浏览器存储不可用，无法确认已永久清空。');
}
function publicRenderEdit(){
  const r=findRelayHistory(ACTIVE_RELAY_EDIT);
  $('relay-edit').hidden=!r;
  $('relay-edit-label').textContent=r?'正在编辑：'+r.label+'（保留原订阅链接）':'';
}
function publicExitEdit(){ACTIVE_RELAY_EDIT=null;publicRenderEdit();}
function publicLoadEdit(id){
  const r=findRelayHistory(id);
  if(!r?.manageToken)return;
  ACTIVE_RELAY_EDIT=id;
  switchTab('url'); resetUrlResults(); setMergeSourcesFromRecord(r);
  $('i-ua').value=r.ua; $('i-fetch').value='personal'; $('i-fetch').onchange?.();
  applyNameTagSelection(r.tag,false);
  if(r.target){
    const selected=r.target==='uri'?'v2ray':r.target;
    for(const button of document.querySelectorAll('#fmts .choice')){
      const on=button.dataset.f===selected;button.classList.toggle('on',on);button.setAttribute('aria-pressed',String(on));
    }
    for(const button of document.querySelectorAll('#opts .choice')){
      const on=r.options[button.dataset.o];button.classList.toggle('on',on);button.setAttribute('aria-pressed',String(!!on));
    }
  }
  $('relay-edit-mode').value=r.mode; publicRenderEdit(); showRelayResult(r.relayUrl);
  setRelayFeedback('notice','已载入原设置。到第①步修改来源；如需改变持久筛选，解析订阅后修改筛选，再保存。');
}
function relayParseScope(){
  return currentTab()==='url'?JSON.stringify(getMergePayload()):'';
}
function restoreRelayFilterSnapshot(){
  const rec=findRelayHistory(ACTIVE_RELAY_EDIT);
  if(!rec?.filters||currentTab()!=='url'||$('relay-edit-mode').value!=='filtered')return;
  FILTER.kw=rec.filters.kw; FILTER.dropDup=rec.filters.drop_dup;
  FILTER.hidden=Object.create(null); FILTER.pinned=Object.create(null);
  for(const item of rec.filters.hidden)FILTER.hidden[nodeKey(item)]=true;
  applyFilterAndTags();
}
function collectCurrentFilterPayload(){
  flushFilterInput();
  if((FILTER_APPLIED.pinned||[]).length)throw Error('持久筛选不支持逐个强制保留节点；可改用 !豁免词。');
  const kw=String(FILTER.kw||''), drop_dup=Boolean(FILTER.dropDup);
  if(/(?:^|[\s,，、;；])[!！]?re\//i.test(kw))throw Error('持久筛选不保存正则表达式；请使用关键词、协议或端口。');
  const hidden=MASTER.filter(n=>FILTER.hidden[nodeKey(n)]).map(n=>({protocol:n.protocol,server:n.server,port:String(n.port),name:n._orig||n.name}));
  const filters={kw,drop_dup,hidden};
  if(hidden.length>300||new TextEncoder().encode(JSON.stringify(filters)).length>15000)throw Error('筛选规则太多：最多 300 个手动删除项，请适当减少。');
  if(!kw.trim()&&!drop_dup&&!hidden.length)throw Error('请先设置至少一条筛选规则，或选择全量订阅。');
  return filters;
}
function publicRelayBody(mode,existing){
  if(!SELF_HOSTED_RELAY)throw Error(RELAY_SETUP_HINT);
  if(currentTab()!=='url')throw Error('请先切换到 URL 输入页并填写订阅来源。');
  const {sources,prefix}=getMergePayload();
  if(!sources.length)throw Error('请先在第①步填写订阅 URL。');
  const canonical=sources.map(s=>({...s,url:subscriptionUrl(s.url).href}));
  const body={url:canonical[0].url,ua:$('i-ua').value||DEFAULT_BROWSER_UA,tag:NAMETAG.mode||'off',
    sources:canonical.length>=2?canonical:[],prefix,target:'',options:{},filters:null};
  if(mode==='filtered'){
    const parsed=Boolean(MASTER.length&&LAST_PARSED_RELAY_SCOPE===relayParseScope());
    if(parsed)body.filters=collectCurrentFilterPayload();
    else if(existing?.mode==='filtered'&&existing.filters)body.filters=existing.filters;
    else throw Error('请先解析当前 URL 订阅，再设置要保存的筛选规则。');
  }else if(mode==='converted'){
    const selected=[...document.querySelectorAll('#fmts .choice.on')].map(button=>button.dataset.f);
    if(selected.length!==1||!['clash','singbox','v2ray'].includes(selected[0]))throw Error('请在第④步只选择一种 Clash、sing-box 或 v2ray 输出格式。');
    body.target=selected[0]==='v2ray'?'uri':selected[0];
    for(const button of document.querySelectorAll('#opts .choice.on'))body.options[button.dataset.o]=true;
  }
  return body;
}
async function publicSaveRelay(btn,mode,existing=null){
  let body;
  try{body=publicRelayBody(mode,existing);}catch(e){setRelayFeedback('notice',e.message);return;}
  btn.disabled=true; setRelayFeedback('pending',existing?'正在保存到自建 relay…':'正在创建自建订阅…');
  try{
    const data=await relayJson(existing?'/my-update':'/my-create',existing?{...body,id:existing.id,manage_token:existing.manageToken}:body);
    if(typeof data.id!=='string'||!RELAY_ID_RE.test(data.id)||(existing&&data.id!==existing.id))throw Error('服务器未返回有效的链接 ID。');
    const {item,persisted}=recordRelayHistory({...body,id:data.id,relayUrl:SELF_HOSTED_RELAY+'/sub/'+data.id,
      mode,manageToken:existing?.manageToken||data.manage_token,label:existing?.label||deriveSourceLabelJS(body.sources[0]||body.url,0),
      updatedAt:Number(data.updated)*1000||Date.now()});
    if(existing)publicRenderEdit();else publicExitEdit();
    showRelayResult(item.relayUrl);
    setRelayFeedback(persisted?'success':'notice',(existing?'已原地更新，订阅地址不变。':'已创建'+(body.sources.length?' '+body.sources.length+' 源聚合':'')+'订阅。')+
      (persisted?'已保存到本机历史。':'浏览器持久存储不可用，记录仅保留在当前页面。'));
  }catch(e){setRelayFeedback('error',(existing?'更新失败：':'创建失败：')+e.message);}
  finally{btn.disabled=false;}
}
function createRelay(btn){return publicSaveRelay(btn,'full');}
function createFilteredRelay(btn){return publicSaveRelay(btn,'filtered');}
function createConvertedRelay(btn){
  $('step-relay').scrollIntoView?.({behavior:'smooth',block:'start'});
  return publicSaveRelay(btn,'converted');
}
function updateActiveRelay(btn){
  const r=findRelayHistory(ACTIVE_RELAY_EDIT);
  if(r?.manageToken)return publicSaveRelay(btn,$('relay-edit-mode').value,r);
}
const RELAY_STATUS_LABELS={not_cached:'尚无缓存',fresh:'缓存有效',expired:'缓存已过期',stale:'使用上次有效缓存',error:'上游抓取失败',partial:'多源缓存状态不一致'};
const RELAY_JOB_LABELS={queued:'已排队',running:'进行中',done:'已完成',partial:'部分源刷新失败',failed:'失败',error:'失败'};
function publicCacheSummary(data){
  if(!Object.hasOwn(RELAY_STATUS_LABELS,data?.state))throw Error('服务未返回有效缓存状态，请检查版本和反向代理。');
  const ttl=Number(data.ttl_seconds), age=data.age_seconds==null?null:Number(data.age_seconds);
  const text=[RELAY_STATUS_LABELS[data.state]];
  if(Number.isFinite(ttl)&&ttl>=0)text.push('TTL '+Math.round(ttl/60)+' 分钟');
  if(Number.isFinite(age)&&age>=0)text.push('已缓存 '+Math.round(age/60)+' 分钟');
  if(data.merged&&Number.isInteger(data.source_count))text.push('有可用缓存 '+Number(data.sources_ok||0)+' / '+data.source_count+' 源');
  if(Object.hasOwn(RELAY_JOB_LABELS,data.refresh?.state))text.push('手动刷新：'+RELAY_JOB_LABELS[data.refresh.state]+(data.refresh.error_count?'（'+Number(data.refresh.error_count)+' 源失败）':''));
  return text.join('；');
}
async function publicCheckStatus(raw,btn){
  if(btn)btn.disabled=true;
  try{
    const u=publicRelayUrl(raw);
    setRelayFeedback('pending','正在读取缓存状态，不会回源…');
    const data=await relayJson('/substat/'+u.pathname.slice('/sub/'.length));
    setRelayFeedback('success',publicCacheSummary(data));
  }catch(e){setRelayFeedback('error','查询状态失败：'+e.message);}
  finally{if(btn)btn.disabled=false;}
}
function publicCheckStatusFromUrl(btn){return publicCheckStatus($('public-status-url').value,btn);}
function publicHistoryAddFromUrl(){
  try{
    const url=publicRelayUrl($('public-status-url').value),id=url.pathname.slice('/sub/'.length);
    if(findRelayHistory(id)){setRelayFeedback('notice','这条链接已经在本机历史中。');return;}
    const {persisted}=recordRelayHistory({id,relayUrl:url.href,label:'导入的中转链接'});
    setRelayFeedback(persisted?'success':'notice',persisted?'已保存到本机历史。导入链接不含管理凭据。':'已加入当前页面；浏览器持久存储不可用。');
  }catch(e){setRelayFeedback('error','保存链接失败：'+e.message);}
}
async function publicRefreshRelay(id,btn){
  const r=findRelayHistory(id);
  if(!r?.manageToken)return;
  btn.disabled=true;setRelayFeedback('pending','正在提交手动回源…');
  try{
    const data=await relayJson('/my-update',{id,manage_token:r.manageToken,action:'refresh'});
    if(!data.accepted)throw Error('服务未确认刷新请求。');
    setRelayFeedback('success',data.started?'已提交刷新；稍后点「查状态」查看结果。':'已有刷新任务；稍后点「查状态」查看结果。');
  }catch(e){setRelayFeedback('error','提交刷新失败：'+e.message);}
  finally{btn.disabled=false;}
}
async function publicRevokeRelay(id,btn){
  const r=findRelayHistory(id);
  if(!r?.manageToken||!window.confirm('吊销后客户端现有 /sub 链接将失效，且不可恢复。确定吊销？'))return;
  btn.disabled=true;
  try{
    const result=await relayJson('/my-update',{id,manage_token:r.manageToken,action:'delete'});
    if(result?.id!==id||result.deleted!==true)throw Error('服务端未确认吊销。');
    if($('relay-url').value===r.relayUrl){$('relay-result').hidden=true;$('relay-url').value='';}
    publicRemoveHistory(id,false);setRelayFeedback('success','订阅链接已失效。');
  }catch(e){setRelayFeedback('error','吊销失败，本机记录未移除：'+e.message);}
  finally{btn.disabled=false;}
}
