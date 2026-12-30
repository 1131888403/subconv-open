/* ============ 多订阅源合并（机场聚合） ============ */
/* 支持把最多 10 个机场订阅链接聚合解析、统一加来源前缀、跨机场筛选/去重/标注，
   并可生成一个持续更新的聚合中转链接（POST /my-create 与 POST /my-update）。 */

const MAX_MERGE_SOURCES = 10;
const MERGE_QUICK_UAS = [
  ['', '跟随主订阅 UA（默认）'],
  ['clash-verge/v1.3.6', 'Clash Verge'],
  ['ClashMeta/1.18.0', 'Clash Meta'],
  ['Mihomo/1.18.0', 'Mihomo'],
  ['sing-box/1.8.0', 'sing-box'],
  ['hiddify/1.1.0', 'Hiddify'],
  ['v2rayNG/1.8.0', 'v2rayNG'],
  ['v2rayN/6.0', 'v2rayN'],
  ['shadowrocket/1.0.0', 'Shadowrocket'],
  ['Surge/5.0', 'Surge'],
  ['Quantumult X/1.0', 'Quantumult X']
];

let EXTRA_SOURCES = [];
let MERGE_PREFIX = true;

function sanitizeSourceNameJS(name){
  return String(name||'').replace(/[\r\n\t\x00-\x1f\x7f]+/g,' ').trim().slice(0,32).trim();
}

function deriveSourceLabelJS(src, idx){
  const custom = sanitizeSourceNameJS(src && typeof src==='object' ? src.name : '');
  if(custom) return custom;
  const rawUrl = String((src && typeof src==='object' ? src.url : src) || '').trim();
  const m = /^https?:\/\/(?:[^/@]+@)?(\[[^\]]+\]|[^/?#:]+)/i.exec(rawUrl);
  const host = (m && m[1]) ? m[1].toLowerCase() : '';
  if(host){
    const bare = host.replace(/^\[|\]$/g,'');
    if(/^\d{1,3}(\.\d{1,3}){3}$/.test(bare) || (bare.indexOf(':')>=0 && /^[0-9a-f:]+$/i.test(bare))){
      return bare.slice(0,20);
    }
    const parts = host.split('.').filter(Boolean);
    const skip = {www:1,sub:1,api:1,cdn:1,dy:1,dl:1,link:1,subscribe:1};
    while(parts.length > 2 && skip[parts[0]]) parts.shift();
    const short = parts.length >= 2 ? parts[0] : host;
    if(short) return short.slice(0,20);
  }
  return '源' + ((idx||0) + 1);
}

function parseBatchSourceLines(text){
  const out = [];
  const seen = Object.create(null);
  String(text||'').split(/\r?\n/).forEach(raw=>{
    const line = raw.trim();
    if(!line || line.startsWith('#') || line.startsWith('//')) return;
    let name = '';
    let url = '';
    const pipe = /^([^|｜]+?)\s*[|｜]\s*(https?:\/\/\S+)$/i.exec(line);
    if(pipe){
      name = sanitizeSourceNameJS(pipe[1]);
      url = pipe[2].trim();
    }else{
      const sp = /^(.+?)\s+(https?:\/\/\S+)$/i.exec(line);
      if(sp && !/^https?:\/\//i.test(sp[1].trim())){
        name = sanitizeSourceNameJS(sp[1]);
        url = sp[2].trim();
      }else if(/^https?:\/\/\S+$/i.test(line)){
        url = line;
      }
    }
    if(!url || seen[url]) return;
    seen[url] = 1;
    out.push({ name, url, ua: '' });
  });
  return out;
}

function getActiveSources(){
  const mainUrl = (($('i-url') && $('i-url').value) || '').trim();
  const mainName = sanitizeSourceNameJS(($('i-url-name') && $('i-url-name').value) || '');
  const mainUa = (($('i-ua') && $('i-ua').value) || 'clash-verge/v1.3.6');
  const list = [];
  const seen = Object.create(null);
  if(mainUrl){
    seen[mainUrl] = 1;
    list.push({ url: mainUrl, name: mainName, ua: mainUa, isPrimary: true });
  }
  EXTRA_SOURCES.forEach(item=>{
    const u = String((item && item.url) || '').trim();
    if(!u || seen[u] || list.length >= MAX_MERGE_SOURCES) return;
    seen[u] = 1;
    list.push({
      url: u,
      name: sanitizeSourceNameJS(item.name),
      ua: String(item.ua || '').trim() || mainUa,
      isPrimary: false
    });
  });
  return list;
}

function isMergeMode(){
  return getActiveSources().length >= 2;
}

function getMergePayload(){
  const mainUa = (($('i-ua') && $('i-ua').value) || 'clash-verge/v1.3.6');
  const active = getActiveSources();
  return {
    sources: active.map(s=>{
      const o = { url: s.url };
      if(s.name) o.name = s.name;
      if(s.ua && s.ua !== mainUa) o.ua = s.ua;
      return o;
    }),
    prefix: !!MERGE_PREFIX
  };
}

function addExtraSource(item){
  if(EXTRA_SOURCES.length + 1 >= MAX_MERGE_SOURCES){
    const msg = $('merge-msg');
    if(msg){ msg.className='msg warn'; msg.textContent='最多支持同时聚合 '+MAX_MERGE_SOURCES+' 个订阅源。'; }
    return false;
  }
  EXTRA_SOURCES.push({
    name: sanitizeSourceNameJS(item && item.name),
    url: String((item && item.url) || '').trim(),
    ua: String((item && item.ua) || '').trim()
  });
  renderMergeSources();
  const idx = EXTRA_SOURCES.length - 1;
  const inp = $('ms-url-' + idx);
  if(inp && typeof inp.focus==='function') inp.focus();
  return true;
}

function removeExtraSource(idx){
  if(idx < 0 || idx >= EXTRA_SOURCES.length) return;
  EXTRA_SOURCES.splice(idx, 1);
  if(typeof resetUrlResults==='function') resetUrlResults();
  renderMergeSources();
}

function updateExtraSource(idx, field, val){
  if(!EXTRA_SOURCES[idx]) return;
  if(field==='name') EXTRA_SOURCES[idx].name = sanitizeSourceNameJS(val);
  else if(field==='url') EXTRA_SOURCES[idx].url = String(val||'').trim();
  else if(field==='ua') EXTRA_SOURCES[idx].ua = String(val||'').trim();
  updateMergeBadge();
  if(typeof resetUrlResults==='function') resetUrlResults();
}

function clearExtraSources(){
  EXTRA_SOURCES = [];
  const pName = $('i-url-name'); if(pName) pName.value = '';
  const msg = $('merge-msg'); if(msg){ msg.className='msg'; msg.textContent=''; }
  if(typeof resetUrlResults==='function') resetUrlResults();
  renderMergeSources();
}

function toggleMergePrefix(on){
  MERGE_PREFIX = !!on;
  const btn = $('merge-prefix-toggle');
  if(btn){
    if(btn.classList) btn.classList.toggle('on', MERGE_PREFIX);
    if(typeof btn.setAttribute==='function') btn.setAttribute('aria-pressed', String(MERGE_PREFIX));
  }
}

function toggleBatchImport(force){
  const box = $('batch-import-box');
  if(!box) return;
  const show = force !== undefined ? !!force : !!box.hidden;
  box.hidden = !show;
  if(show){
    const ta = $('batch-urls');
    if(ta && typeof ta.focus==='function') ta.focus();
  }
}

function applyBatchImport(){
  const ta = $('batch-urls');
  const raw = ta ? ta.value : '';
  const items = parseBatchSourceLines(raw);
  const msg = $('merge-msg');
  if(!items.length){
    if(msg){ msg.className='msg warn'; msg.textContent='未识别到有效的 http(s):// 订阅链接；请每行粘贴一个链接（可写成「机场名|https://...」）。'; }
    return 0;
  }
  const existing = Object.create(null);
  const mainEl = $('i-url');
  const mainNameEl = $('i-url-name');
  let mainUrl = mainEl ? mainEl.value.trim() : '';
  if(mainUrl) existing[mainUrl] = 1;
  EXTRA_SOURCES.forEach(s=>{ if(s.url) existing[s.url] = 1; });

  let added = 0;
  let skippedLimit = 0;
  items.forEach(item=>{
    if(existing[item.url]) return;
    if(!mainUrl){
      mainUrl = item.url;
      if(mainEl) mainEl.value = item.url;
      if(mainNameEl && item.name) mainNameEl.value = item.name;
      existing[item.url] = 1;
      added++;
      return;
    }
    if(1 + EXTRA_SOURCES.length >= MAX_MERGE_SOURCES){
      skippedLimit++;
      return;
    }
    EXTRA_SOURCES.push({ name: item.name, url: item.url, ua: '' });
    existing[item.url] = 1;
    added++;
  });

  if(ta) ta.value = '';
  toggleBatchImport(false);
  if(typeof resetUrlResults==='function') resetUrlResults();
  renderMergeSources();
  if(msg){
    msg.className = skippedLimit ? 'msg warn' : 'msg ok';
    msg.textContent = added
      ? ('已导入 '+added+' 个订阅源'+(skippedLimit?('（超出 '+MAX_MERGE_SOURCES+' 个上限已跳过 '+skippedLimit+' 条）'):'')+'，点击第③步「解析订阅」即可合并。')
      : '导入的链接已在列表中，无新增项。';
  }
  return added;
}

function setMergeSourcesFromRecord(rec){
  const mainEl = $('i-url');
  const mainNameEl = $('i-url-name');
  EXTRA_SOURCES = [];
  if(rec && Array.isArray(rec.sources) && rec.sources.length >= 2){
    const first = rec.sources[0] || {};
    if(mainEl) mainEl.value = String(first.url || rec.url || '');
    if(mainNameEl) mainNameEl.value = sanitizeSourceNameJS(first.name);
    EXTRA_SOURCES = rec.sources.slice(1, MAX_MERGE_SOURCES).map(s=>({
      name: sanitizeSourceNameJS(s && s.name),
      url: String((s && s.url) || '').trim(),
      ua: String((s && s.ua) || '').trim()
    }));
    MERGE_PREFIX = rec.prefix !== false;
  }else{
    if(mainEl) mainEl.value = (rec && rec.url) ? String(rec.url) : '';
    if(mainNameEl) mainNameEl.value = '';
    MERGE_PREFIX = true;
  }
  renderMergeSources();
}

function updateMergeBadge(){
  const badge = $('merge-count-badge');
  if(!badge) return;
  const active = getActiveSources();
  if(active.length >= 2){
    badge.hidden = false;
    badge.textContent = '聚合 ' + active.length + ' 源';
  }else if(EXTRA_SOURCES.length > 0){
    badge.hidden = false;
    badge.textContent = '已展开多源';
  }else{
    badge.hidden = true;
    badge.textContent = '';
  }
}

function renderMergeSources(){
  const hasExtra = EXTRA_SOURCES.length > 0;
  const pRow = $('primary-source-name-row');
  if(pRow) pRow.hidden = !hasExtra;
  const wrap = $('extra-sources-wrap');
  if(wrap) wrap.hidden = !hasExtra;
  const listEl = $('extra-sources-list');
  if(listEl){
    if(!hasExtra){
      listEl.innerHTML = '';
    }else{
      listEl.innerHTML = EXTRA_SOURCES.map((src, i)=>{
        const curUa = String(src.ua || '');
        const uaOpts = MERGE_QUICK_UAS.slice();
        if(curUa && !uaOpts.some(x=>x[0]===curUa)) uaOpts.push([curUa, curUa]);
        const optHtml = uaOpts.map(([v, lbl])=>'<option value="'+esc(v)+'"'+(v===curUa?' selected':'')+'>'+esc(lbl)+'</option>').join('');
        return '<div class="ms-row">'
          + '<div class="ms-row-top">'
          + '<span class="ms-idx">源 '+(i+2)+'</span>'
          + '<input type="text" class="ms-name" maxlength="32" value="'+esc(src.name||'')+'" placeholder="机场名（可选，如 备用）" oninput="updateExtraSource('+i+',\'name\',this.value)">'
          + '<button type="button" class="node-x ms-del" title="移除该订阅源" onclick="removeExtraSource('+i+')">✕</button>'
          + '</div>'
          + '<input type="url" id="ms-url-'+i+'" class="ms-url" value="'+esc(src.url||'')+'" placeholder="https://airport-'+(i+2)+'.example/sub/..." oninput="updateExtraSource('+i+',\'url\',this.value)">'
          + '<div class="ms-row-ua"><label>独立 UA</label><select class="ms-ua" onchange="updateExtraSource('+i+',\'ua\',this.value)">'+optHtml+'</select></div>'
          + '</div>';
      }).join('');
    }
  }
  toggleMergePrefix(MERGE_PREFIX);
  updateMergeBadge();
}

/* ---------- 多源并发抓取（供第③步 run() 调用） ---------- */
async function fetchMergedSubscriptions(sources, revision, mode){
  const total = sources.length;
  const results = new Array(total);
  let cursor = 0;
  let doneCount = 0;
  const loadingEl = $('loading');
  const setProgress = ()=>{
    if(loadingEl) loadingEl.innerHTML = '<div class="spin"></div>正在聚合抓取 '+doneCount+' / '+total+' 个订阅源…';
  };
  setProgress();

  async function worker(){
    while(cursor < total){
      const idx = cursor++;
      const src = sources[idx];
      const label = deriveSourceLabelJS(src, idx);
      try{
        const got = await fetchRawSingleSource(src.url, src.ua, revision, mode);
        if(!got) return;
        results[idx] = { label, url: src.url, ua: src.ua, ok: true, text: got.text, meta: got.meta, error: '' };
      }catch(e){
        results[idx] = { label, url: src.url, ua: src.ua, ok: false, text: '', meta: null, error: e.message || '抓取失败' };
      }finally{
        doneCount++;
        setProgress();
      }
    }
  }
  const workers = [];
  const conc = Math.min(4, total);
  for(let k = 0; k < conc; k++) workers.push(worker());
  await Promise.all(workers);
  if(revision !== undefined && revision !== urlInputRevision) return null;
  if(loadingEl) loadingEl.innerHTML = '<div class="spin"></div>处理中…';
  const parsed = loadMergedSubscriptions(results, { prefix: MERGE_PREFIX });
  return { results, parsed };
}
