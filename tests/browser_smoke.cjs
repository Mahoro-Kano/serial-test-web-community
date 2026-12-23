'use strict';
// Optional integration QA. Requires Node 22 and a locally available Chromium
// executable (CHROME_BIN). No browser executable/dependency is shipped.
const assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path'),net=require('node:net'),crypto=require('node:crypto'),{spawn}=require('node:child_process');
const root=path.resolve(__dirname,'..'),sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
let serial=0;
const openPort=()=>new Promise(resolve=>{const s=net.createServer().listen(0,'127.0.0.1',()=>{const p=s.address().port;s.close(()=>resolve(p))})});
function waitForExit(proc){return new Promise(resolve=>{if(proc.exitCode!==null||proc.signalCode!==null)resolve();else proc.once('exit',resolve)})}
async function browser(bin,dir){
 const child=spawn(bin,['--headless','--disable-gpu','--no-first-run','--disable-extensions','--remote-debugging-port=0','--user-data-dir='+dir,'about:blank'],{stdio:['ignore','ignore','pipe']});
 let port;const startup=await new Promise((resolve,reject)=>{let buf='';const timer=setTimeout(()=>reject(Error('Local browser startup timed out')),12000);child.stderr.on('data',data=>{buf+=data;const m=buf.match(/DevTools listening on ws:\/\/127\.0\.0\.1:(\d+)/);if(m){clearTimeout(timer);resolve(Number(m[1]))}});child.once('exit',()=>{clearTimeout(timer);reject(Error('Local browser exited'))})});port=startup;
 let target;for(let i=0;i<30;i++){try{target=(await(await fetch('http://127.0.0.1:'+port+'/json/list')).json()).find(x=>x.type==='page');if(target)break}catch{}await sleep(100)}
 assert(target?.webSocketDebuggerUrl);const ws=new WebSocket(target.webSocketDebuggerUrl),pending=new Map(),requests=[],exceptions=[];
 await new Promise((resolve,reject)=>{ws.addEventListener('open',resolve,{once:true});ws.addEventListener('error',reject,{once:true})});
 ws.addEventListener('message',ev=>{const m=JSON.parse(ev.data);if(m.id){const item=pending.get(m.id);if(!item)return;pending.delete(m.id);clearTimeout(item.timer);if(m.error)item.reject(Error('CDP '+item.method));else item.resolve(m.result)}else if(m.method==='Network.requestWillBeSent'){requests.push({url:m.params.request.url,method:m.params.request.method})}else if(m.method==='Runtime.exceptionThrown'){exceptions.push(m.method)}});
 function send(method,params={}){return new Promise((resolve,reject)=>{const id=++serial;pending.set(id,{resolve,reject,method,timer:setTimeout(()=>{pending.delete(id);reject(Error('CDP timed out: '+method))},15000)});ws.send(JSON.stringify({id,method,params}))})}
 async function evalPage(expression){const result=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(result.exceptionDetails)throw Error('Page evaluation failed');return result.result.value}
 async function until(expression,label){for(let i=0;i<120;i++){if(await evalPage(expression))return;await sleep(100)}throw Error('Timed out: '+label)}
 async function click(selector){await evalPage('(()=>{const e=document.querySelector('+JSON.stringify(selector)+');if(!e||e.disabled)throw Error("missing control");e.click()})()')}
 async function close(){ws.close();child.kill();await waitForExit(child)}
 await send('Page.enable');await send('Runtime.enable');await send('Network.enable');return {send,evalPage,until,click,close,requests,exceptions};
}
(async()=>{
 const bin=process.env.CHROME_BIN;if(!bin){console.log('SKIP optional browser integration: set CHROME_BIN to a local Chromium executable.');return}
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'serial-community-qa-')),port=await openPort(),view=crypto.randomBytes(24).toString('hex'),ingest=crypto.randomBytes(24).toString('hex'),origin='http://127.0.0.1:'+port;
 const state=path.join(dir,'state'),python=spawn(process.env.PYTHON||'python3',['-B','-m','serialweb','--demo','--port',String(port),'--state-dir',state],{cwd:root,env:{...process.env,SERIAL_VIEW_TOKEN:view,SERIAL_INGEST_TOKEN:ingest},stdio:['ignore','ignore','ignore']});
 let b,live;
 try{
  for(let i=0;i<80;i++){try{if((await fetch(origin)).ok)break}catch{}await sleep(100)}
  assert.equal((await fetch(origin+'/api/snapshot')).status,401);
  b=await browser(bin,path.join(dir,'chromium'));await b.send('Emulation.setDeviceMetricsOverride',{width:1366,height:900,deviceScaleFactor:1,mobile:false});
  await b.send('Page.navigate',{url:origin+'/'});await b.until("!!document.querySelector('#connect-form')",'initial page');
  assert.equal(b.requests.filter(r=>r.url.endsWith('/api/snapshot')).length,0);
  await b.evalPage("(()=>{document.querySelector('#token').value="+JSON.stringify(view)+";document.querySelector('#connect-form').requestSubmit()})()");
  await b.until("!document.querySelector('#dashboard').hidden",'authenticated demo');
  assert(await b.evalPage("document.querySelector('#mode').textContent.includes('演示')"));
  assert(await b.evalPage("document.querySelector('#host-grid').children.length>=5&&document.querySelectorAll('#topology-host [data-node-id]').length>=5&&document.querySelectorAll('#topology-host [data-edge-id]').length>=6"));
  assert(await b.evalPage("document.querySelector('#token').value===''"));
  await b.click('[data-section="alerts"]');assert(await b.evalPage("!document.querySelector('[data-view=alerts]').hidden"));
  await b.click('[data-section="trends"]');assert(await b.evalPage("document.querySelector('#trend-rows').children.length===24&&document.querySelector('#resource-rows').children.length===24"));
  assert(await b.evalPage("document.querySelector('#trend-rows').innerText.includes('缺样')"));
  await b.click('[data-range="7d"]');assert(await b.evalPage("document.querySelector('#trend-rows').children.length===7&&document.querySelector('#resource-rows').children.length===7&&document.querySelector('#resource-summary').innerText.includes('有效样本数')"));
  await b.click('[data-section="checks"]');const before=b.requests.filter(r=>r.url.endsWith('/api/checks/run')).length;
  await b.click('[data-check="monitor"]');assert(await b.evalPage("document.querySelector('#confirm-check').open"));assert.equal(b.requests.filter(r=>r.url.endsWith('/api/checks/run')).length,before);
  await b.click('#confirm-check button[value="cancel"]');await sleep(100);assert.equal(b.requests.filter(r=>r.url.endsWith('/api/checks/run')).length,before);
  await b.click('[data-check="monitor"]');await b.click('#confirm-run');
  await b.until("document.querySelector('#check-grid').innerText.includes('通过')",'confirmed local result');assert.equal(b.requests.filter(r=>r.url.endsWith('/api/checks/run')).length,before+1);
  // Memory-only token: the rendered password is cleared and browser storage
  // may hold layout data but can never contain the credential.
  assert(await b.evalPage("!JSON.stringify({...localStorage,...sessionStorage}).includes("+JSON.stringify(view)+")"));
  await b.send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
  await b.click('[data-section="trends"]');assert(await b.evalPage("document.documentElement.scrollWidth<=innerWidth+1"));
  await b.click('[data-section="network"]');assert(await b.evalPage("document.querySelectorAll('#topology-host [data-node-id]').length>=5"));
  await b.click('#logout');assert(await b.evalPage("document.querySelector('#dashboard').hidden&&!document.querySelector('#connection').hidden"));
  await b.send('Page.reload',{});await b.until("!document.querySelector('#connection').hidden&&document.querySelector('#dashboard').hidden",'reload requires token');
  const livePort=await openPort(),liveOrigin='http://127.0.0.1:'+livePort;
  live=spawn(process.env.PYTHON||'python3',['-B','-m','serialweb','--port',String(livePort),'--state-dir',path.join(dir,'live-state')],{cwd:root,env:{...process.env,SERIAL_VIEW_TOKEN:view,SERIAL_INGEST_TOKEN:ingest},stdio:['ignore','ignore','ignore']});
  for(let i=0;i<80;i++){try{if((await fetch(liveOrigin)).ok)break}catch{}await sleep(100)}
  await b.send('Page.navigate',{url:liveOrigin+'/'});await b.until("!!document.querySelector('#connect-form')",'live empty page');
  await b.evalPage("(()=>{document.querySelector('#token').value="+JSON.stringify(view)+";document.querySelector('#connect-form').requestSubmit()})()");
  await b.until("!document.querySelector('#dashboard').hidden",'live empty auth');
  assert(await b.evalPage("document.querySelector('#mode').textContent.includes('实时')&&document.querySelector('#node-count').textContent==='0'&&document.querySelector('#host-grid').innerText.includes('尚无节点')"));
  await b.click('[data-section="trends"]');assert(await b.evalPage("document.querySelector('#trend-rows').innerText.includes('缺样')&&document.querySelector('#resource-rows').innerText.includes('尚无')"));
  assert(b.requests.every(r=>r.url.startsWith(origin)||r.url.startsWith(liveOrigin)||r.url==='about:blank'||r.url.startsWith('data:')),'No external page requests');
  assert.equal(b.exceptions.length,0);
  console.log('PASS Community local demo/live-empty browser authentication, original topology host, alerts, true-denominator/gap trends, confirmed local check, mobile, logout and memory-only token; no external page requests.');
 }finally{if(b)await b.close();python.kill('SIGINT');await waitForExit(python);if(live){live.kill('SIGINT');await waitForExit(live)}fs.rmSync(dir,{recursive:true,force:true})}
})().catch(error=>{console.error(error.message);process.exitCode=1});
