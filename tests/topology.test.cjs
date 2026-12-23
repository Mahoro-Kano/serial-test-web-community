'use strict';
// Dependency-free unit + optional Chromium browser smoke test. New synthetic
// graph only; no real services, credentials or external network requests.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),os=require('node:os'),http=require('node:http'),{spawn}=require('node:child_process');
const geo=require('../web/topology.js');
const wait=n=>new Promise(r=>setTimeout(r,n));
const edge=(id,source,target,type='request')=>({id,source,target,type});
function assertSafe(positions,routes,edges){
 for(const e of edges){
  const route=routes.get(e.id);assert(route&&route.length>=2,'missing path '+e.id);
  for(let i=1;i<route.length;i++)for(const [id,p] of positions){
   const pad=id===e.source||id===e.target?0:geo.PAD-1;
   assert(!geo.segmentRect(route[i-1],route[i],geo.box(p,pad)),e.id+' crosses '+id)
  }
 }
}
function geometry(){
 const world={width:1000,height:700,cols:3,rows:2};
 const p=new Map([['A',{x:170,y:355}],['B',{x:500,y:355}],['C',{x:840,y:355}],['D',{x:500,y:575}],['E',{x:170,y:140}],['F',{x:835,y:140}]]);
 assert([...p].every(([id,v])=>geo.isFree(id,v,p,world)));
 const es=[edge('x','A','C'),edge('y','A','C','response'),edge('z','C','A','receipt'),edge('d','D','E'),edge('e','E','F'),edge('f','F','D')];
 const r=geo.planRoutes(es,p,world);assertSafe(p,r,es);assert.equal(new Set([...r.values()].map(geo.dFor)).size,es.length);
 // At the middle x of the three original same-pair paths, every track is unique and well separated.
 const yAt=(pts,x)=>{for(let i=1;i<pts.length;i++){let a=pts[i-1],b=pts[i];if((x-a.x)*(x-b.x)<=0&&Math.abs(b.x-a.x)>1e-6)return a.y+(x-a.x)*(b.y-a.y)/(b.x-a.x)}throw Error('no x intersection')};
 const ys=['x','y','z'].map(id=>yAt(r.get(id),500)).sort((a,b)=>a-b);assert(ys[1]-ys[0]>=18&&ys[2]-ys[1]>=18,'parallel track separation');
 assert([...r.values()].some(route=>route.slice(1).some((v,i)=>Math.abs(v.x-route[i].x)>5&&Math.abs(v.y-route[i].y)>5)),'diagonal permitted');
 const mid=geo.nearestFree('A',p.get('B'),p,world);assert(geo.isFree('A',mid,p,world));assert(Math.hypot(mid.x-500,mid.y-355)>=geo.H+geo.SAFE-.01);
 p.set('A',mid);const r2=geo.planRoutes(es,p,world,r);assertSafe(p,r2,es);assert.notEqual(geo.dFor(r.get('x')),geo.dFor(r2.get('x')));
 const ids=Array.from({length:16},(_,i)=>'n'+i),w=geo.worldFor(ids.length),grid=geo.defaultPositions(ids,w),dense=ids.flatMap((id,i)=>i<15?[edge('e'+i,id,ids[(i+5)%16])]:[]);
 assert([...grid].every(([id,v])=>geo.isFree(id,v,grid,w)));
 const start=Date.now(),rr=geo.planRoutes(dense,grid,w);assertSafe(grid,rr,dense);const denseMs=Date.now()-start;
 const largeIds=Array.from({length:32},(_,i)=>'v'+i),largeWorld=geo.worldFor(32),largePositions=geo.defaultPositions(largeIds,largeWorld);
 const largeEdges=Array.from({length:80},(_,i)=>edge('l'+i,largeIds[i%32],largeIds[(i*7+17)%32]===largeIds[i%32]?largeIds[(i*7+18)%32]:largeIds[(i*7+17)%32]));
 const f0=Date.now(),full=geo.planRoutes(largeEdges,largePositions,largeWorld),fullMs=Date.now()-f0;assertSafe(largePositions,full,largeEdges);
 const where=largePositions.get('v0');largePositions.set('v0',geo.nearestFree('v0',{x:where.x+70,y:where.y+45},largePositions,largeWorld));
 const d0=Date.now(),inc=geo.planRoutes(largeEdges,largePositions,largeWorld,full),incMs=Date.now()-d0;assertSafe(largePositions,inc,largeEdges);assert([...inc].some(([id,r])=>full.get(id)===r),'incremental unchanged route reuse');
 console.log('stress: 32 nodes/80 paths, all safe, full '+fullMs+'ms, one drag '+incMs+'ms');
 console.log('geometry: '+es.length+' distinct paths, no inflated unrelated node intersections; dense '+dense.length+' paths in '+denseMs+'ms; drag safe, diagonals present');
}
function chromium(){
 if(process.env.SERIAL_CHROMIUM)return process.env.SERIAL_CHROMIUM;
 const cache=path.join(os.homedir(),'Library/Caches/ms-playwright');
 try{
  const names=fs.readdirSync(cache).filter(x=>x.startsWith('chromium_headless_shell-')).sort().reverse();
  for(const name of names){
   for(const suffix of ['chrome-headless-shell-mac-arm64/chrome-headless-shell','chrome-headless-shell-mac-x64/chrome-headless-shell','chrome-headless-shell-linux64/chrome-headless-shell']){
    const f=path.join(cache,name,suffix);if(fs.existsSync(f))return f
   }
  }
 }catch{}
 for(const x of ['/usr/bin/chromium','/usr/bin/chromium-browser','/usr/bin/google-chrome'])if(fs.existsSync(x))return x;
 return null
}
async function browser(exe){
 const profile=fs.mkdtempSync(path.join(os.tmpdir(),'serial-community-test-'));
 const child=spawn(exe,['--headless','--remote-debugging-pipe','--no-first-run','--disable-gpu','--no-sandbox','--user-data-dir='+profile,'about:blank'],{stdio:['ignore','ignore','ignore','pipe','pipe']});
 let session=null,seq=0,buffer='',errors=[],pending=new Map();
 child.stdio[4].on('data',data=>{buffer+=data.toString();let ix;
  while((ix=buffer.indexOf('\0'))>=0){
   let msg;try{msg=JSON.parse(buffer.slice(0,ix))}catch{}buffer=buffer.slice(ix+1);if(!msg)continue;
   if(msg.id&&pending.has(msg.id)){const p=pending.get(msg.id);pending.delete(msg.id);clearTimeout(p.timer);msg.error?p.reject(Error(msg.error.message)):p.resolve(msg.result)}
   else if(msg.method==='Runtime.exceptionThrown')errors.push(msg.params.exceptionDetails.text)
  }
 });
 const send=(method,params={},root=false)=>new Promise((resolve,reject)=>{
  const id=++seq,timer=setTimeout(()=>{pending.delete(id);reject(Error('CDP timeout '+method))},12000);
  pending.set(id,{resolve,reject,timer});child.stdio[3].write(JSON.stringify({id,method,params,...(!root&&session?{sessionId:session}:{})})+'\0')
 });
 const target=(await send('Target.getTargets',{},true)).targetInfos.find(t=>t.type==='page');
 session=(await send('Target.attachToTarget',{targetId:target.targetId,flatten:true},true)).sessionId;
 await send('Page.enable');await send('Runtime.enable');
 const ev=async expression=>{const r=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw Error(r.exceptionDetails.exception?.description||r.exceptionDetails.text);return r.result.value};
 const until=async expression=>{for(let i=0;i<100;i++){if(await ev(expression))return;await wait(50)}throw Error('condition failed '+expression)};
 const metrics=async(w,h,m=false)=>{await send('Emulation.setDeviceMetricsOverride',{width:w,height:h,deviceScaleFactor:1,mobile:m});await send('Emulation.setTouchEmulationEnabled',{enabled:m,maxTouchPoints:1})};
 const click=async selector=>{const pos=await ev(`(()=>{const el=document.querySelector(${JSON.stringify(selector)});el.scrollIntoView({block:'nearest',inline:'nearest'});const r=el.getBoundingClientRect();return{x:r.x+r.width/2,y:r.y+r.height/2}})()`);await send('Input.dispatchMouseEvent',{type:'mousePressed',x:pos.x,y:pos.y,button:'left',buttons:1,clickCount:1});await send('Input.dispatchMouseEvent',{type:'mouseReleased',x:pos.x,y:pos.y,button:'left',buttons:0,clickCount:1});await wait(90)};
 return {send,ev,until,metrics,click,errors,close:async()=>{child.kill();await Promise.race([new Promise(r=>child.once('close',r)),wait(1000)]);fs.rmSync(profile,{recursive:true,force:true})}}
}
async function ui(){
 const exe=chromium();if(!exe){console.log('browser test skipped: set SERIAL_CHROMIUM to local Chromium; geometry completed');return}
 const nodes=['A','B','C','D','E','F'].map((id,i)=>({id,label:'Demo '+id,kind:['client','gateway','compute','storage','compute','relay'][i]}));
 const edges=[edge('ac','A','C'),edge('ab','A','B','telemetry'),edge('bd','B','D'),edge('ce','C','E'),edge('ef','E','F'),edge('fa','F','A')];
 const snapshot={synthetic:true,nodes,edges,traces:[{id:'demo',label:'Fictional trace',events:[
  {source:'A',target:'C',type:'request',at_ms:0},{source:'C',target:'A',type:'response',at_ms:800,status:200},
  {source:'B',target:'B',type:'processing',at_ms:850},{source:'D',target:'F',type:'unmapped',at_ms:900}
 ]}]};
 const project=path.join(__dirname,'../web');
 const html=`<!doctype html><html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><link rel=stylesheet href=/topology.css><body style="margin:0;background:#111"><div id=host></div><script src=/topology.js></script><script>window.fixture=${JSON.stringify(snapshot)};window.instance=SerialTopology.mount(document.getElementById('host'),window.fixture)</script></body></html>`;
 let net=0;
 const server=http.createServer((req,res)=>{
  net++;const url=req.url;
  if(url==='/'){res.setHeader('Content-Type','text/html');res.end(html);return}
  if(url==='/topology.js'||url==='/topology.css'){res.setHeader('Content-Type',url.endsWith('js')?'text/javascript':'text/css');res.end(fs.readFileSync(path.join(project,url.slice(1))));return}
  res.writeHead(404);res.end()
 });
 await new Promise(r=>server.listen(0,'127.0.0.1',r));const b=await browser(exe);
 const action=x=>'[data-serial-action="'+x+'"]';
 async function seek(v){await b.ev(`(()=>{const e=document.querySelector('.st-playbar input');e.value=${JSON.stringify(v)};e.dispatchEvent(new Event('input',{bubbles:true}));return e.value})()`);await wait(60)}
 const packet=()=>b.ev(`(()=>{
  const shell=document.querySelector('.st-shell'),g=shell.querySelector(shell.dataset.view==='network'?'.st-canvas .st-packet':'.st-sequence .st-packet');
  if(!g||g.getAttribute('visibility')!=='visible')return {visible:false,index:+shell.dataset.stageIndex,progress:+shell.dataset.progress};
  const line=shell.dataset.view==='network'?shell.querySelector('.st-edge[data-edge-id="'+g.dataset.path+'"]'):shell.querySelector('.st-seq-path[data-seq-index="'+g.dataset.path+'"]');
  const at=new DOMPoint(0,0).matrixTransform(g.getScreenCTM());const frac=g.dataset.reverse==='true'?1-Number(g.dataset.progress):Number(g.dataset.progress);
  const exp=line.getPointAtLength(frac*line.getTotalLength()).matrixTransform(line.getScreenCTM());
  return {visible:true,x:at.x,y:at.y,error:Math.hypot(at.x-exp.x,at.y-exp.y),from:g.dataset.from,to:g.dataset.to,reverse:g.dataset.reverse==='true',index:+shell.dataset.stageIndex,progress:+shell.dataset.progress,length:line.getTotalLength(),d:line.getAttribute('d')};
 })()`);
 try{
  await b.metrics(1440,900);await b.send('Page.navigate',{url:'http://127.0.0.1:'+server.address().port+'/'});
  await b.until("document.querySelectorAll('.st-node').length===6");
  assert.equal(await b.ev("document.querySelectorAll('.st-edge').length"),edges.length);
  assert(await b.ev("document.querySelector('.st-notice').textContent.includes('合成示例')"));
  await seek(.3);let s=await packet();assert(s.visible&&s.error<.1&&s.from==='A'&&s.to==='C');assert(s.length>30);
  await b.click(action('next'));assert.equal((await packet()).index,1);await b.click(action('back'));assert.equal((await packet()).index,0);
  async function speedTo(v){await b.ev("document.querySelector('.st-playbar select').value='"+v+"'");await seek(.1);await b.click(action('play'));await wait(180);await b.click(action('play'));return (await packet()).progress-.1}
  const slow=await speedTo(.5),fast=await speedTo(2);assert(fast>slow*1.7 && slow>0,'speed changes playback progression');await seek(.3);
  await b.click(action('play'));await wait(210);const a=await packet();await wait(230);const c=await packet();assert(a.visible&&c.visible&&Math.hypot(c.x-a.x,c.y-a.y)>2);await b.click(action('play'));
  const frozen=await packet();await wait(300);const unchanged=await packet();assert.equal(frozen.progress,unchanged.progress);
  await seek(1.32);const rev=await packet();assert(rev.visible&&rev.reverse&&rev.from==='C'&&rev.to==='A'&&rev.error<.1);assert(await b.ev("document.querySelector('[data-edge-id=ac]').hasAttribute('marker-start')&&!document.querySelector('[data-edge-id=ac]').hasAttribute('marker-end')"));
  await b.ev("window.beforeNode=document.querySelector('[data-node-id=A]');window.beforeLine=document.querySelector('[data-edge-id=ac]');SerialTopology.mount(document.getElementById('host'),fixture);void 0");
  assert(await b.ev("window.beforeNode===document.querySelector('[data-node-id=A]')&&window.beforeLine===document.querySelector('[data-edge-id=ac]')"));
  assert.equal((await packet()).progress,rev.progress);
  // Paused real pointer drag: keep packet stage/progress and anchor to changed d.
  const pos=await b.ev("(()=>{const n=document.querySelector('[data-node-id=A]');n.scrollIntoView({block:'nearest',inline:'nearest'});const r=n.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}})()");
  await b.send('Input.dispatchMouseEvent',{type:'mousePressed',x:pos.x,y:pos.y,button:'left',buttons:1,clickCount:1});
  for(let i=1;i<=6;i++){await b.send('Input.dispatchMouseEvent',{type:'mouseMoved',x:pos.x+55*i/6,y:pos.y+42*i/6,button:'left',buttons:1});await wait(22)}
  await b.send('Input.dispatchMouseEvent',{type:'mouseReleased',x:pos.x+55,y:pos.y+42,button:'left',buttons:0,clickCount:1});await wait(120);
  const dragged=await packet();assert.equal(dragged.progress,rev.progress);assert(dragged.error<.1);assert.notEqual(dragged.d,rev.d);
  await b.click(action('sequence'));const temporal=await packet();assert(temporal.visible&&temporal.progress===dragged.progress&&temporal.error<.1);
  await b.click(action('network'));assert.equal((await packet()).d,dragged.d);
  await seek(2.4);assert(!(await packet()).visible);assert(await b.ev("document.querySelector('.st-detail').textContent.includes('本地处理')"));
  await seek(3.4);assert(!(await packet()).visible);assert(await b.ev("document.querySelector('.st-detail').textContent.includes('不补造')"));
  await seek(.65);await b.click(action('full'));await b.until("document.querySelector('.st-shell').classList.contains('st-full')");
  assert(await b.ev("(()=>{const r=document.querySelector('.st-shell').getBoundingClientRect();return r.width>=innerWidth-2&&r.height>=innerHeight-2})()"));
  assert.equal((await packet()).progress,.65);await b.click(action('full'));await b.until("!document.querySelector('.st-shell').classList.contains('st-full')");
  await b.metrics(390,844,true);await wait(80);
  const touch=await b.ev("(()=>{const n=document.querySelector('[data-node-id=B]');n.scrollIntoView({block:'center',inline:'center'});const r=n.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2,before:n.getAttribute('transform')}})()");
  await b.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[{x:touch.x,y:touch.y}]});
  for(let i=1;i<=5;i++){await b.send('Input.dispatchTouchEvent',{type:'touchMove',touchPoints:[{x:touch.x-28*i/5,y:touch.y+35*i/5}]});await wait(18)}
  await b.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});await wait(120);
  const after=await b.ev("document.querySelector('[data-node-id=B]').getAttribute('transform')");assert.notEqual(after,touch.before,'touch drag');
  assert.equal((await packet()).progress,.65);assert((await packet()).error<.1);
  assert.equal(b.errors.length,0);assert(net<=5,'unexpected network requests');
  console.log('browser: real SVG path center error <0.1px, forward/reverse motion, pause, repeated mount DOM identity, pointer and touch drag keep stage/progress, network/sequence and fullscreen exit, missing/local no fake packet')
 }finally{await b.close();server.close()}
}
geometry();ui().catch(e=>{console.error(e);process.exitCode=1});
