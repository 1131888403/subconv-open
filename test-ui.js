// Offline integration checks for the actual distribution, including both scripts.
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const read = name => fs.readFileSync(path.join(__dirname, name),'utf8');
const html = read('index.html');
const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m=>m[1]);
const version=read('VERSION').trim();
const origin='https://relay.example.test';
const sample='https://source.example.test/fixture';
const id='synthetic_relay-id';
const link=origin+'/sub/'+id;
const relaySource='const CONFIGURED_RELAY_ORIGIN = "";';
function createContext(bound, locationOrigin){
  const calls=[],items={},listeners=[],stored=new Map();
  function elem(){
    return {value:'',dataset:{},classList:{toggle(){},add(){},remove(){}},style:{},hidden:false,disabled:false,
      addEventListener(){}, setAttribute(){}, append(){},appendChild(){},scrollIntoView(){},
      querySelector:()=>elem(),querySelectorAll:()=>[],closest(){return null;}};
  }
  for(const [,name] of html.split('<script>')[0].matchAll(/\sid="([^"]+)"/g)){
    assert(!items[name],`duplicate element id: ${name}`);items[name]=elem();
  }
  const tab=elem();tab.dataset.t='url';
  const document={getElementById:name=>items[name]||null,createElement:elem,addEventListener(){},
    querySelector:s=>s==='.tab.on'?tab:null,querySelectorAll:()=>[]};
  const ctx={document,URL,URLSearchParams,TextDecoder,TextEncoder,Response,AbortController,console,
    location:{origin:locationOrigin,search:''},atob,btoa,escape,unescape,Blob,setTimeout,clearTimeout,
    localStorage:{getItem:k=>stored.get(k),setItem:(k,v)=>stored.set(k,v)},confirm:()=>false,
    addEventListener:(k,fn)=>{if(k==='DOMContentLoaded')listeners.push(fn);},
    fetch:async(url,opts={})=>{
      const u=new URL(url);assert.equal(u.origin,origin);assert.equal(u.search,'');
      const body=opts.body&&JSON.parse(opts.body);
      calls.push({path:u.pathname,method:opts.method||'GET',body,credentials:opts.credentials});
      if(u.pathname==='/health')return Response.json({ok:true,converter:true});
      if(u.pathname==='/my-fetch')return new Response('trojan://synthetic@server.example.test:443#Fixture');
      if(u.pathname==='/my-create')return Response.json({id,manage_token:'test_management_value'},{status:201});
      if(u.pathname==='/my-update')return Response.json({id,accepted:true,started:true,deleted:true});
      if(u.pathname==='/substat/'+id)return Response.json({state:'fresh',age_seconds:65,ttl_seconds:900});
      throw Error('unexpected route');
    }};
  ctx.window=ctx;vm.createContext(ctx);
  const evaluate=source=>vm.runInContext(source,ctx);
  scripts.forEach(source=>evaluate(bound?source.replace(relaySource,`const CONFIGURED_RELAY_ORIGIN = "${origin}";`):source));
  for(const listener of listeners)listener();
  return {ctx,calls,items,evaluate};
}
async function verify(){
  assert.equal(scripts.length,2);
  assert(!html.includes('__SUBCONV_VERSION__'));assert(html.includes(`aria-label="SubConv Version ${version}">v${version}</span>`));
  assert.equal(scripts[0].trim(),read('app.js').trim());
  assert(scripts[0].includes(relaySource),'only the unbound public distribution should be published');
  assert(!/<script[^>]+src=/i.test(html));
  for(const [bound,here] of [[false,origin],[true,'https://elsewhere.example.test']]){
    const {ctx,calls,items,evaluate}=createContext(bound,here);
    assert.equal(evaluate('SELF_HOSTED_RELAY'),'');
    assert.equal(items['public-relay-controls'].hidden,true);
    assert.equal(items['btn-converted-relay'].disabled,true);
    items['i-url'].value=sample;items['i-fetch'].value='auto';
    await ctx.run();assert.match(items.msg.textContent,/取消/);assert.equal(calls.length,0);
    for(const [,fn] of html.split('<script>')[0].matchAll(/on(?:click|change|input)="([A-Za-z_$][\w$]*)\(/g)){
      assert.equal(typeof ctx[fn],'function',`missing HTML handler ${fn}`);
    }
    assert.throws(()=>ctx.buildQuickImportLink(link,'bettbox'));
  }
  const {ctx,calls,items,evaluate}=createContext(true,origin);
  assert.equal(items['public-relay-controls'].hidden,false);
  assert.equal(calls[0].path,'/health');
  items['i-url'].value=sample;items['i-ua'].value='clash-verge/v1.3.6';items['i-fetch'].value='personal';
  await ctx.run();assert.equal(calls.at(-1).path,'/my-fetch');assert.equal(calls.at(-1).body.url,sample);
  assert.match(items.msg.textContent,/生效 1/);
  const button={disabled:false};await ctx.createRelay(button);
  assert.equal(items['relay-url'].value,link);assert.equal(calls.at(-1).method,'POST');
  assert.equal(calls.at(-1).path,'/my-create');assert.equal(calls.at(-1).credentials,'same-origin');
  assert.equal(ctx.findRelayHistory(id).manageToken,'test_management_value');
  ctx.renderRelayHistory();assert.equal(ctx.findRelayHistory(id).relayUrl,link);
  for(const [client,target,prefix] of [['bettbox','clash','bettbox://install-config'],['verge','clash','clash://install-config'],['v2rayng','uri','v2rayng://install-sub']]){
    const x=ctx.buildQuickImportLink(link+'?extra=1&target=singbox',client);
    assert(x.deepLink.startsWith(prefix+'?url='));const u=new URL(new URL(x.deepLink).searchParams.get('url'));
    assert.equal(u.searchParams.get('extra'),'1');assert.deepEqual(u.searchParams.getAll('target'),[target]);
    assert.equal(u.origin,origin);assert.equal(u.pathname,'/sub/'+id);
  }
  assert.throws(()=>ctx.buildQuickImportLink(sample,'verge'));
  assert.equal(ctx.publicNormalizeRecord({id,relayUrl:'https://other.example/sub/'+id}),null);
  ctx.openQuickImportRelay(link);assert(!items['quick-import-modal'].hidden);ctx.closeQuickImport();
  await ctx.publicCheckStatus(link,button);assert.equal(calls.at(-1).method,'GET');assert.equal(calls.at(-1).path,'/substat/'+id);
  assert.match(items['relay-feedback'].textContent,/15 分钟/);
  await ctx.publicRefreshRelay(id,button);assert.equal(calls.at(-1).body.action,'refresh');
  ctx.publicLoadEdit(id);assert.equal(items['i-url'].value,sample);
  await ctx.updateActiveRelay(button);assert.equal(calls.at(-1).path,'/my-update');
  assert.equal(calls.at(-1).body.manage_token,'test_management_value');
  assert.equal(items['relay-url'].value,link);
  ctx.addExtraSource({name:'Secondary',url:'https://second.example.test/fixture'});
  await ctx.run();assert.equal(evaluate('MASTER.length'),2);
  ctx.filterInputChanged('type:ss');await ctx.createFilteredRelay(button);
  assert.equal(calls.at(-1).body.filters.kw,'type:ss');assert.equal(calls.at(-1).body.sources.length,2);
  ctx.confirm=()=>true;await ctx.publicRevokeRelay(id,button);
  assert.equal(calls.at(-1).body.action,'delete');assert.equal(ctx.findRelayHistory(id),null);
  console.log('PASS: offline HTML, origin binding, proxy consent, merge/filter, relay lifecycle, status, refresh and 3 import schemes');
}
if(require.main===module)verify().catch(e=>{console.error(e);process.exitCode=1;});
module.exports=verify;
