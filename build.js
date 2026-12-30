const fs=require('fs');
const path=require('path');
const dir=__dirname;
const version=fs.readFileSync(path.join(dir,'VERSION'),'utf8').trim();
if(!/^\d+\.\d+\.\d+$/.test(version)) throw new Error('VERSION must be a semantic version');
const configuredOrigin=(process.env.SUBCONV_RELAY_ORIGIN||'').trim();
let relayOrigin='';
if(configuredOrigin){
  let u;
  try{u=new URL(configuredOrigin);}catch(_e){throw new Error('SUBCONV_RELAY_ORIGIN must be an HTTPS origin');}
  if(u.protocol!=='https:'||u.username||u.password||!['/',''].includes(u.pathname)||u.search||u.hash){
    throw new Error('SUBCONV_RELAY_ORIGIN must be an HTTPS origin without a path, credentials or query');
  }
  relayOrigin=u.origin;
}
const order=['1-util.js','2-parse-uri.js','3b-surge.js','7-nametag.js','9-filter.js','3-parse-format.js','4-gen-basic.js','5-gen-config.js','6-ui.js','8-qrcode.js','10-history.js','11-merge.js','13-quick-import.js'];
// vendor/qrcode.js：MIT 许可的 qrcode-generator（Kazuhiko Arase），前置内联为全局函数 qrcode
let js='/* == QR library: qrcode-generator (c) Kazuhiko Arase, MIT License == */\n'+fs.readFileSync(path.join(dir,'vendor','qrcode.js'),'utf8')+'\n// == /QR library ==\n';
js+=order.map(f=>fs.readFileSync(path.join(dir,'js',f),'utf8')).join('\n');
if(!js.includes('/*__RELAY_ORIGIN__*/')) throw new Error('Missing relay origin build marker');
js=js.replace('/*__RELAY_ORIGIN__*/ ""',()=>JSON.stringify(relayOrigin));
fs.writeFileSync(path.join(dir,'app.js'),js);
// 语法检查由调用方 node --check 完成
const tplPath=path.join(dir,'template.html');
if(fs.existsSync(tplPath)){
  let html=fs.readFileSync(tplPath,'utf8');
  if(!/\/\*__APP_JS__\*\//.test(html)) throw new Error('template.html 缺少 /*__APP_JS__*/ 占位符');
  html=html.replaceAll('__SUBCONV_VERSION__',version).replace('/*__APP_JS__*/', () => js);
  fs.writeFileSync(path.join(dir,'index.html'),html);
  console.log('built index.html', fs.statSync(path.join(dir,'index.html')).size, 'bytes');
}else{
  // 回退：替换现有 index.html 中的 <script> 块
  let html=fs.readFileSync(path.join(dir,'index.html'),'utf8');
  html=html.replace(/<script>[\s\S]*?<\/script>/, () => '<script>\n'+js+'\n</script>');
  fs.writeFileSync(path.join(dir,'index.html'),html);
  console.log('inlined into index.html', fs.statSync(path.join(dir,'index.html')).size, 'bytes');
}
