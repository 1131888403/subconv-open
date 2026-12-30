/* One-click imports accept a relay subscription from this deployment only. */
let QUICK_IMPORT_RELAY_URL='';
const QUICK_IMPORT_CLIENTS=Object.freeze({
  bettbox:{label:'Bettbox',scheme:'bettbox',host:'install-config',target:'clash'},
  verge:{label:'Clash Verge Rev',scheme:'clash',host:'install-config',target:'clash'},
  v2rayng:{label:'v2rayNG',scheme:'v2rayng',host:'install-sub',target:'uri'}
});
function getQuickImportRelayUrl(rawUrl){return publicRelayUrl(rawUrl);}
function buildQuickImportLink(rawUrl,client){
  const app=QUICK_IMPORT_CLIENTS[String(client||'')];
  if(!Object.hasOwn(QUICK_IMPORT_CLIENTS,client))throw Error('请选择支持的客户端。');
  const relay=getQuickImportRelayUrl(rawUrl);relay.searchParams.set('target',app.target);
  return {client:app.label,subscriptionUrl:relay.href,deepLink:app.scheme+'://'+app.host+'?url='+encodeURIComponent(relay.href)};
}
function openQuickImportRelay(url){
  try{QUICK_IMPORT_RELAY_URL=getQuickImportRelayUrl(url).href;}
  catch(e){setRelayFeedback('notice','无法快速导入：'+e.message);return;}
  $('quick-import-status').textContent='链接仅指向你自己部署的 relay；确认目标客户端已安装。';
  $('quick-import-modal').hidden=false;
}
function closeQuickImport(){$('quick-import-modal').hidden=true;}
function launchQuickImport(client){
  try{
    const link=buildQuickImportLink(QUICK_IMPORT_RELAY_URL,client);
    $('quick-import-status').textContent='正在打开 '+link.client+'；未启动时可复制普通订阅链接再手动添加。';
    window.location.href=link.deepLink;
  }catch(e){$('quick-import-status').textContent=e.message;}
}
function copyQuickImportRelay(){copyText(QUICK_IMPORT_RELAY_URL,ok=>{$('quick-import-status').textContent=ok?'已复制普通订阅链接。':'复制失败，请从原链接框手动复制。';});}
window.addEventListener('DOMContentLoaded',()=>{
  const modal=$('quick-import-modal');
  modal.addEventListener('click',event=>{if(event.target===modal)closeQuickImport();});
  document.addEventListener('keydown',event=>{if(event.key==='Escape')closeQuickImport();});
});
