/* Serial Test Web Community — original, dependency-free animated topology.
 * The packet is an illustration of recorded stages, never a network capture.
 * Geometry and DOM are intentionally independent of any external service.
 */
(function(global){
 'use strict';
 const W=140,H=88,SAFE=46,PAD=14,STUB=22;
 const finite=(n)=>typeof n==='number'&&Number.isFinite(n);
 const clamp=(n,a,b)=>Math.max(a,Math.min(b,n));
 const dist=(a,b)=>Math.hypot(a.x-b.x,a.y-b.y);
 const point=(x,y)=>({x,y});
 const label=(s,max=80)=>String(s??'').replace(/[\u0000-\u001f\u007f]/g,' ').trim().slice(0,max);
 const validId=s=>typeof s==='string'&&/^[\w.-]{1,64}$/.test(s);
 const box=(p,pad=0)=>({l:p.x-W/2-pad,r:p.x+W/2+pad,t:p.y-H/2-pad,b:p.y+H/2+pad});
 const rectOverlap=(a,b)=>a.l<b.r&&a.r>b.l&&a.t<b.b&&a.b>b.t;
 function segmentRect(a,b,r){
  // Slab clipping against open rectangle: touching an outside corner is safe.
  const e=1e-6,rr={l:r.l+e,r:r.r-e,t:r.t+e,b:r.b-e};
  let lo=0,hi=1;
  for(const [p,d,min,max] of [[a.x,b.x-a.x,rr.l,rr.r],[a.y,b.y-a.y,rr.t,rr.b]]){
   if(Math.abs(d)<e){if(p<min||p>max)return false;continue}
   let x=(min-p)/d,y=(max-p)/d;if(x>y)[x,y]=[y,x];lo=Math.max(lo,x);hi=Math.min(hi,y);if(lo>hi)return false
  }
  return hi>=lo&&hi>=0&&lo<=1
 }
 const clear=(a,b,rects)=>rects.every(r=>!segmentRect(a,b,r));
 function pointSeg(p,a,b){
  const dx=b.x-a.x,dy=b.y-a.y,n=dx*dx+dy*dy;
  if(!n)return dist(p,a);
  const t=clamp(((p.x-a.x)*dx+(p.y-a.y)*dy)/n,0,1);
  return dist(p,{x:a.x+t*dx,y:a.y+t*dy})
 }
 function crosses(a,b,c,d){
  const ax=b.x-a.x,ay=b.y-a.y,bx=d.x-c.x,by=d.y-c.y,det=ax*by-ay*bx;
  if(Math.abs(det)<1e-8)return false;
  const dx=c.x-a.x,dy=c.y-a.y,t=(dx*by-dy*bx)/det,u=(dx*ay-dy*ax)/det;
  return t>1e-4&&t<.9999&&u>1e-4&&u<.9999
 }
 function crowd(a,b,occupied){
  const len=dist(a,b);if(len<2)return 0;
  const ux=(b.x-a.x)/len,uy=(b.y-a.y)/len;let penalty=0;
  for(const line of occupied){
   for(let i=1;i<line.length;i++){
    const c=line[i-1],d=line[i];
    if(Math.max(a.x,b.x)+20<Math.min(c.x,d.x)||Math.max(c.x,d.x)+20<Math.min(a.x,b.x)||Math.max(a.y,b.y)+20<Math.min(c.y,d.y)||Math.max(c.y,d.y)+20<Math.min(a.y,b.y))continue;
    const l=dist(c,d);if(l<2)continue;
    if(crosses(a,b,c,d))penalty+=36;
    const vx=(d.x-c.x)/l,vy=(d.y-c.y)/l;
    if(Math.abs(ux*vx+uy*vy)<.9)continue;
    const u=(c.x-a.x)*ux+(c.y-a.y)*uy,v=(d.x-a.x)*ux+(d.y-a.y)*uy;
    const overlap=Math.max(0,Math.min(len,Math.max(u,v))-Math.max(0,Math.min(u,v)));
    if(overlap<10)continue;
    const gap=Math.min(pointSeg(a,c,d),pointSeg(b,c,d),pointSeg(c,a,b),pointSeg(d,a,b));
    if(gap<19)penalty+=42+(19-gap)*overlap*.12
   }
  }
  return penalty
 }
 function compact(path){
  const out=[];
  for(const p of path){
   if(out.length&&dist(out.at(-1),p)<.01)continue;
   if(out.length>=2){const a=out.at(-2),b=out.at(-1),c=p;
    if(Math.abs((b.x-a.x)*(c.y-b.y)-(b.y-a.y)*(c.x-b.x))<.01&&((b.x-a.x)*(c.x-b.x)+(b.y-a.y)*(c.y-b.y))>=0)out.pop()
   }
   out.push(p)
  }
  return out
 }
 function routeBetween(start,end,rects,occupied,world){
  const good=p=>p.x>=5&&p.y>=5&&p.x<=world.width-5&&p.y<=world.height-5&&!rects.some(r=>p.x>r.l&&p.x<r.r&&p.y>r.t&&p.y<r.b);
  const score=pts=>{let cost=(pts.length-2)*9;for(let i=1;i<pts.length;i++){if(!clear(pts[i-1],pts[i],rects))return Infinity;cost+=dist(pts[i-1],pts[i])+crowd(pts[i-1],pts[i],occupied)}return cost};
  let best=null,bestCost=Infinity;
  const consider=pts=>{if(!pts.every(good))return;const cost=score(pts);if(cost<bestCost){bestCost=cost;best=pts}};
  consider([start,end]);
  if(best&&bestCost<=dist(start,end)+1e-6)return best;
  const len=dist(start,end)||1,ux=(end.x-start.x)/len,uy=(end.y-start.y)/len;
  // Offset corridor candidates separate adjacent routes and favor diagonals.
  for(const off of [22,-22,44,-44,72,-72,108,-108,152,-152]){
   const p={x:start.x+(end.x-start.x)*.25-uy*off,y:start.y+(end.y-start.y)*.25+ux*off};
   const q={x:start.x+(end.x-start.x)*.75-uy*off,y:start.y+(end.y-start.y)*.75+ux*off};
   consider([start,p,q,end]);
  }
  consider([start,point(end.x,start.y),end]);consider([start,point(start.x,end.y),end]);
  if(best)return compact(best);
  // Deterministic visibility graph around expanded node rectangles.
  const v=[start,end];
  for(const r of rects)for(const c of [point(r.l-3,r.t-3),point(r.r+3,r.t-3),point(r.r+3,r.b+3),point(r.l-3,r.b+3)])if(good(c))v.push(c);
  for(const c of [point(7,7),point(world.width-7,7),point(world.width-7,world.height-7),point(7,world.height-7)])if(good(c))v.push(c);
  const n=v.length,d=new Array(n).fill(Infinity),prev=new Array(n).fill(-1),used=new Set();d[0]=0;
  for(let loop=0;loop<n;loop++){
   let k=-1;for(let i=0;i<n;i++)if(!used.has(i)&&(k<0||d[i]<d[k]))k=i;
   if(k<0||!Number.isFinite(d[k]))break;if(k===1)break;used.add(k);
   for(let j=1;j<n;j++){
    if(j===k||used.has(j)||!clear(v[k],v[j],rects))continue;
    const cost=d[k]+dist(v[k],v[j])+crowd(v[k],v[j],occupied)+9;
    if(cost<d[j]){d[j]=cost;prev[j]=k}
   }
  }
  if(!Number.isFinite(d[1]))return null;
  let k=1,path=[];while(k>=0){path.unshift(v[k]);k=prev[k]}return compact(path)
 }
 function worldFor(n){
  const cols=n<=3?Math.max(2,n):n<=9?3:n<=16?4:5,rows=Math.max(2,Math.ceil(n/cols));
  return {width:Math.max(900,cols*250+80),height:Math.max(540,rows*192+75),cols,rows}
 }
 function defaultPositions(ids,world){
  const map=new Map(),gx=(world.width-60)/world.cols,gy=(world.height-52)/world.rows;
  ids.forEach((id,i)=>map.set(id,{x:30+gx*(i%world.cols+.5),y:26+gy*(Math.floor(i/world.cols)+.5)}));return map
 }
 function isFree(id,p,positions,world){
  if(!p||!finite(p.x)||!finite(p.y)||p.x<W/2+36||p.x>world.width-W/2-36||p.y<H/2+36||p.y>world.height-H/2-36)return false;
  const a=box(p,SAFE/2);
  return [...positions].every(([k,v])=>k===id||!rectOverlap(a,box(v,SAFE/2)))
 }
 function nearestFree(id,p,positions,world){
  const q=point(clamp(p.x,W/2+36,world.width-W/2-36),clamp(p.y,H/2+36,world.height-H/2-36));
  if(isFree(id,q,positions,world))return q;
  let best=null,bestD=Infinity;
  // Axis-aligned boundary candidates first, then a bounded radial grid.
  const candidates=[q];
  for(const [k,v] of positions)if(k!==id){
   for(const x of [v.x-W-SAFE,v.x+W+SAFE])candidates.push(point(x,q.y));
   for(const y of [v.y-H-SAFE,v.y+H+SAFE])candidates.push(point(q.x,y));
   for(const x of [v.x-W-SAFE,v.x+W+SAFE])for(const y of [v.y-H-SAFE,v.y+H+SAFE])candidates.push(point(x,y))
  }
  for(let r=24;r<=192;r+=24)for(let i=0;i<16;i++){const a=i*Math.PI/8;candidates.push(point(q.x+r*Math.cos(a),q.y+r*Math.sin(a)))}
  for(const c of candidates){const p2=point(clamp(c.x,W/2+36,world.width-W/2-36),clamp(c.y,H/2+36,world.height-H/2-36));const d=dist(p2,q);if(d<bestD&&isFree(id,p2,positions,world)){best=p2;bestD=d}}
  return best||positions.get(id)||null
 }
 function side(a,b){
  const dx=b.x-a.x,dy=b.y-a.y;
  return Math.abs(dx)/(W+SAFE)>=Math.abs(dy)/(H+SAFE)?(dx>=0?'r':'l'):(dy>=0?'b':'t')
 }
 function ports(edges,positions){
  const groups=new Map(),result=new Map();
  function add(edge,which,other){
   const id=edge[which],a=positions.get(id),b=positions.get(other);if(!a||!b)return;
   const dir=side(a,b),key=id+'|'+dir,list=groups.get(key)||[];
   list.push({edge,which,dir,a,sort:dir==='l'||dir==='r'?b.y:b.x});groups.set(key,list)
  }
  for(const e of edges){add(e,'source',e.target);add(e,'target',e.source)}
  for(const list of groups.values()){
   list.sort((a,b)=>a.sort-b.sort||a.edge.id.localeCompare(b.edge.id));
   for(let i=0;i<list.length;i++){
    const {edge,which,dir,a}=list[i],horizontal=dir==='l'||dir==='r',span=(horizontal?H:W)-24;
    const offset=list.length===1?0:(i/(list.length-1)-.5)*span;
    const x=horizontal?a.x+(dir==='r'?W/2:-W/2):a.x+offset;
    const y=horizontal?a.y+offset:a.y+(dir==='b'?H/2:-H/2);
    const nx=dir==='l'?-1:dir==='r'?1:0,ny=dir==='t'?-1:dir==='b'?1:0;
    const item=result.get(edge.id)||{};
    item[which]={anchor:point(x,y),stub:point(x+nx*STUB,y+ny*STUB)};result.set(edge.id,item)
   }
  }
  return result
 }
 function planRoutes(edges,positions,world,previous=null){
  const out=new Map(),used=[],ps=ports(edges,positions),rects=[...positions.values()].map(p=>box(p,PAD));
  // During a drag retain unaffected routes only if both calculated ports
  // stayed identical AND every segment still clears all moved obstacles.
  // This keeps large graphs responsive without sacrificing safety.
  if(previous){
   for(const e of edges){
    const old=previous.get(e.id),p=ps.get(e.id);if(!old||!p?.source||!p?.target||
       dist(old[0],p.source.anchor)>.01||dist(old.at(-1),p.target.anchor)>.01||
       pointSeg(p.source.stub,old[0],old[1])>.01||pointSeg(p.target.stub,old.at(-2),old.at(-1))>.01)continue;
    const obstacles=[...positions].filter(([id])=>id!==e.source&&id!==e.target).map(([,v])=>box(v,PAD));
    const endpointRects=[box(positions.get(e.source)),box(positions.get(e.target))];
    if(!old.slice(1).every((p,i)=>clear(old[i],p,obstacles)&&clear(old[i],p,endpointRects)))continue;
    out.set(e.id,old);used.push(old)
   }
  }
  for(const e of edges){
   if(out.has(e.id))continue;
   const p=ps.get(e.id);if(!p?.source||!p?.target||e.source===e.target)continue;
   const {anchor:a,stub:s}=p.source,{anchor:b,stub:t}=p.target;
   if(!clear(a,s,[...positions].filter(([id])=>id!==e.source).map(([,v])=>box(v,PAD)))||
      !clear(t,b,[...positions].filter(([id])=>id!==e.target).map(([,v])=>box(v,PAD))))continue;
   const middle=routeBetween(s,t,rects,used,world);
   if(!middle)continue;
   const path=compact([a,...middle,b]);out.set(e.id,path);used.push(path);
  }
  return out
 }
 const dFor=pts=>pts.map((p,i)=>(i?'L':'M')+p.x.toFixed(3)+' '+p.y.toFixed(3)).join(' ');
 const geom={W,H,SAFE,PAD,STUB,box,rectOverlap,segmentRect,pointSeg,clear,worldFor,defaultPositions,isFree,nearestFree,planRoutes,dFor,dist};
 if(typeof module!=='undefined'&&module.exports)module.exports=geom;
 if(typeof document==='undefined')return;
 const SVG='http://www.w3.org/2000/svg';
 const svg=(tag,attrs={})=>{const e=document.createElementNS(SVG,tag);for(const [k,v] of Object.entries(attrs))e.setAttribute(k,String(v));return e};
 const html=(tag,txt,cls)=>{const e=document.createElement(tag);if(txt!==undefined)e.textContent=txt;if(cls)e.className=cls;return e};
 const btn=(txt,op)=>{const e=html('button',txt);e.type='button';e.dataset.serialAction=op;return e};
 const typeColor=type=>/ack|receipt|confirm/i.test(type)?'receipt':/response|reply|return/i.test(type)?'response':/error|fail|cancel/i.test(type)?'error':/telemetry|monitor/i.test(type)?'telemetry':'request';
 function normalize(data){
  const seen=new Set(),nodes=[],edges=[],traces=[];
  for(const raw of Array.isArray(data?.nodes)?data.nodes:[]){
   if(nodes.length>=32||!validId(raw?.id)||seen.has(raw.id))continue;seen.add(raw.id);nodes.push({id:raw.id,label:label(raw.label||raw.name||raw.id),kind:label(raw.kind||'compute',24),state:label(raw.state||raw.status||'',24)})
  }
  const used=new Set();
  for(const raw of Array.isArray(data?.edges)?data.edges:[]){
   if(edges.length>=80||!seen.has(raw?.source)||!seen.has(raw?.target)||raw.source===raw.target)continue;
   const id=validId(raw.id)?raw.id:'edge-'+edges.length;if(used.has(id))continue;used.add(id);edges.push({id,source:raw.source,target:raw.target,type:label(raw.type||'connection',30)})
  }
  used.clear();
  for(const raw of Array.isArray(data?.traces)?data.traces:[]){
   if(traces.length>=32||!validId(raw?.id)||used.has(raw.id))continue;used.add(raw.id);
   const ev=[];
   for(const e of Array.isArray(raw.events)?raw.events:[]){
    if(ev.length>=256||!validId(e?.source)||!validId(e?.target))continue;
    const type=label(e.type||'record',36);ev.push({source:e.source,target:e.target,type,at_ms:finite(e.at_ms)?e.at_ms:null,status:finite(e.status)?e.status:label(e.status||'',48)||null,bytes:finite(e.bytes)&&e.bytes>=0?e.bytes:null,edge_id:validId(e.edge_id)?e.edge_id:null,observed:e.observed===true});
   }
   traces.push({id:raw.id,label:label(raw.label||raw.id),events:ev})
  }
  return {nodes,edges,traces,synthetic:data?.synthetic===true||data?.mode==='demo'||data?.mode==='synthetic'}
 }
 function drawIcon(kind,g){
  const ic=svg('g',{class:'st-icon',transform:'translate(-25 -28)',fill:'none','stroke-width':1.8,'stroke-linecap':'round','stroke-linejoin':'round',stroke:'currentColor'});
  const add=(tag,attrs)=>ic.append(svg(tag,attrs));
  if(/client|phone|mobile|app|device/i.test(kind)){
   add('rect',{x:14,y:0,width:22,height:35,rx:5});add('path',{d:'M18 6H32M22 29H28M19 13L24 17L31 10'})
  }else if(/store|database|storage|disk/i.test(kind)){
   add('ellipse',{cx:25,cy:7,rx:20,ry:7});add('path',{d:'M5 7V28C5 38 45 38 45 28V7M5 17C5 27 45 27 45 17M5 24C5 34 45 34 45 24'})
  }else if(/relay|gateway|worker|proxy|router|network|edge/i.test(kind)){
   add('path',{d:'M25 0L48 14L25 29L2 14Z M12 14H38 M32 8L38 14L32 20 M18 8L12 14L18 20'})
   add('circle',{cx:25,cy:14,r:3,fill:'currentColor'})
  }else{
   add('rect',{x:8,y:4,width:34,height:26,rx:5});add('rect',{x:16,y:10,width:18,height:14,rx:2});
   add('path',{d:'M14 0V4M22 0V4M30 0V4M38 0V4M14 30V34M22 30V34M30 30V34M38 30V34M3 12H8M3 22H8M42 12H47M42 22H47'})
   add('path',{d:'M21 17H29M25 13V21'})
  }
  g.append(ic)
 }
 const storageKey='serial-community-layout-v1';
 const instances=new WeakMap();let serial=0;
 function mount(root,snapshot){
  if(!root||root.nodeType!==1)throw TypeError('Topology host is required');
  let active=instances.get(root);if(active){active.update(snapshot);return active}
  const uid='st'+(++serial),shell=html('section',undefined,'st-shell');root.append(shell);
  shell.setAttribute('aria-label','网络拓扑和请求阶段');
  const header=html('header',undefined,'st-toolbar'),heading=html('div',undefined,'st-heading');
  heading.append(html('h2','网络拓扑'),html('p','阶段记录与示意动画 · 非抓包、非真实网络速度'));
  const controls=html('div',undefined,'st-actions'),network=btn('网络','network'),sequence=btn('时序','sequence'),fit=btn('适应','fit'),scale=btn('原始','scale'),resetLayout=btn('恢复默认布局','layout'),full=btn('全屏','full');
  controls.append(network,sequence,fit,scale,resetLayout,full);header.append(heading,controls);
  const notice=html('p',undefined,'st-notice');
  const main=html('div',undefined,'st-main'),left=html('section',undefined,'st-trace-pane'),selector=html('select');selector.setAttribute('aria-label','选择阶段记录');
  const timeline=html('div',undefined,'st-timeline');timeline.setAttribute('aria-label','阶段列表');
  left.append(html('label','请求记录'),selector,timeline);
  const center=html('section',undefined,'st-center'),mapScroll=html('div',undefined,'st-map-scroll'),canvas=svg('svg',{class:'st-canvas',role:'img','aria-label':'可拖动节点与实际连线拓扑'});
  const defs=svg('defs'),pattern=svg('pattern',{id:uid+'grid',width:30,height:30,patternUnits:'userSpaceOnUse'});pattern.append(svg('path',{d:'M 30 0 H 0 V 30',fill:'none',stroke:'currentColor','stroke-opacity':.095,'stroke-width':1}));defs.append(pattern);
  const marker=svg('marker',{id:uid+'arrow',viewBox:'0 0 10 10',refX:9,refY:5,markerWidth:6,markerHeight:6,orient:'auto-start-reverse'});marker.append(svg('path',{d:'M1 1L9 5L1 9Z',fill:'#a5dcec'}));defs.append(marker);
  const background=svg('rect',{x:0,y:0,fill:'url(#'+uid+'grid)'}),lines=svg('g',{class:'st-lines'}),nodeLayer=svg('g',{class:'st-nodes'}),packetLayer=svg('g',{class:'st-packets'});
  canvas.append(defs,background,lines,nodeLayer,packetLayer);mapScroll.append(canvas);
  const seqScroll=html('div',undefined,'st-sequence-scroll'),seqCanvas=svg('svg',{class:'st-sequence',role:'img','aria-label':'请求时序图'});seqScroll.append(seqCanvas);seqScroll.hidden=true;
  const legend=html('div',undefined,'st-legend');for(const [name,typ] of [['请求','request'],['响应','response'],['确认类型（若提供）','receipt'],['其他通信','telemetry']]){const e=html('span',name);e.dataset.serialColor=typ;legend.append(e)}
  const playbar=html('div',undefined,'st-playbar'),back=btn('上一步','back'),play=btn('播放','play'),forward=btn('下一步','next'),rewind=btn('回到开始','rewind'),speed=html('select');speed.setAttribute('aria-label','示意动画速度');
  for(const val of [.5,1,2,4]){const o=html('option',val+'×');o.value=String(val);if(val===1)o.selected=true;speed.append(o)}
  const page=html('span','— / —','st-stage-count'),seek=html('input');seek.type='range';seek.min='0';seek.max='0';seek.step='.001';seek.value='0';seek.setAttribute('aria-label','阶段进度');
  playbar.append(rewind,back,play,forward,speed,page,seek);center.append(mapScroll,seqScroll,legend,playbar);
  const aside=html('aside',undefined,'st-detail');aside.setAttribute('aria-label','阶段详情');main.append(left,center,aside);shell.append(header,notice,main);
  let model={nodes:[],edges:[],traces:[],synthetic:false},world=worldFor(0),positions=new Map(),routes=new Map(),nodeEls=new Map(),edgeEls=new Map(),saved={};
  try{const found=JSON.parse(global.localStorage.getItem(storageKey)||'{}');if(found&&typeof found==='object')saved=found}catch{}
  let view='network',zoom='fit',traceId=null,index=0,progress=0,playing=false,frame=0,last=null,routeFrame=0,drag=null,selectedNode=null,dataKey='',seqKey='',timelineKey='',seqPaths=new Map(),seqDots=new Map(),seqPacket=null;
  const packet=makePacket(packetLayer);let seqRows=[];
  function makePacket(layer){
   const g=svg('g',{class:'st-packet','data-serial-role':'packet',visibility:'hidden'}),halo=svg('circle',{r:9,fill:'none'}),body=svg('rect',{x:-38,y:-10,width:76,height:20,rx:7}),txt=svg('text',{'text-anchor':'middle',dy:3.5});g.append(halo,body,txt);layer.append(g);return {g,body,txt}
  }
  const selected=()=>model.traces.find(t=>t.id===traceId)||null;
  const event=()=>selected()?.events[index]||null;
  const evKey=e=>e?JSON.stringify([e.source,e.target,e.type,e.at_ms,e.status,e.bytes]):'';
  const nodeName=id=>model.nodes.find(n=>n.id===id)?.label||id;
  function persist(){
   const clean={};for(const [id,p] of positions)clean[id]={x:p.x,y:p.y};
   try{global.localStorage.setItem(storageKey,JSON.stringify(clean));saved=clean}catch{}
  }
  function relayout(reset=false){
   world=worldFor(model.nodes.length);const baseline=defaultPositions(model.nodes.map(n=>n.id),world),next=new Map();
   for(const n of model.nodes){
    const old=reset?null:(positions.get(n.id)||saved[n.id]);
    const desired=old&&finite(old.x)&&finite(old.y)?old:baseline.get(n.id);
    const p=nearestFree(n.id,desired,next,world)||nearestFree(n.id,baseline.get(n.id),next,world);
    if(p)next.set(n.id,p)
   }
   // A very dense saved custom layout may strand a new node. Revert to a
   // guaranteed separated default rather than place any collision.
   positions=next.size===model.nodes.length?next:baseline;
   canvas.setAttribute('viewBox','0 0 '+world.width+' '+world.height);
   background.setAttribute('width',world.width);background.setAttribute('height',world.height);sizeView();
  }
  function sizeView(){
   canvas.style.width=zoom==='actual'?world.width+'px':'100%';
   canvas.style.minWidth=zoom==='actual'?world.width+'px':(mapScroll.clientWidth>760?'0':'690px');
   canvas.style.aspectRatio=world.width+'/'+world.height;
  }
  function syncNodes(){
   const wanted=new Set(model.nodes.map(n=>n.id));
   for(const [id,g] of nodeEls)if(!wanted.has(id)){g.remove();nodeEls.delete(id)}
   for(const n of model.nodes){
    let g=nodeEls.get(n.id);
    if(!g){
     g=svg('g',{class:'st-node',tabindex:0,role:'button','data-node-id':n.id});nodeEls.set(n.id,g);nodeLayer.append(g);
     g.addEventListener('pointerdown',down);g.addEventListener('keydown',e=>{
      if(e.key==='Enter'||e.key===' '){e.preventDefault();selectedNode=n.id;paintDetail();return}
      const dirs={ArrowUp:[0,-16],ArrowDown:[0,16],ArrowLeft:[-16,0],ArrowRight:[16,0]};if(!dirs[e.key])return;e.preventDefault();const p=positions.get(n.id),q=nearestFree(n.id,point(p.x+dirs[e.key][0],p.y+dirs[e.key][1]),positions,world);if(q){positions.set(n.id,q);moveNode(n.id);queueRoutes();persist()}
     })
    }
    const key=n.kind+'|'+n.label+'|'+n.state;
    if(g.dataset.visual!==key){
     g.dataset.visual=key;g.dataset.kind=n.kind;g.setAttribute('aria-label',n.label+'，可拖动或用方向键移动');g.replaceChildren();
     g.append(svg('rect',{class:'st-node-face',x:-W/2,y:-H/2,width:W,height:H,rx:13}),svg('path',{class:'st-node-notch',d:'M -56 -43 H -36 M 36 43 H 56'}));
     drawIcon(n.kind,g);
     const tx=svg('text',{class:'st-node-label','text-anchor':'middle',y:25});tx.textContent=n.label.length>16?n.label.slice(0,15)+'…':n.label;g.append(tx);
     const title=svg('title');title.textContent=n.label+(n.state?' · '+n.state:'');g.append(title)
    }
    moveNode(n.id)
   }
  }
  function moveNode(id){const p=positions.get(id),g=nodeEls.get(id);if(p&&g)g.setAttribute('transform','translate('+p.x+' '+p.y+')')}
  function syncRoutes(incremental=false){
   routes=planRoutes(model.edges,positions,world,incremental?routes:null);
   const alive=new Set(routes.keys());
   for(const [id,g] of edgeEls)if(!alive.has(id)){g.remove();edgeEls.delete(id)}
   for(const e of model.edges){
    const r=routes.get(e.id);if(!r)continue;let line=edgeEls.get(e.id);
    if(!line){line=svg('path',{class:'st-edge','data-edge-id':e.id,fill:'none','marker-end':'url(#'+uid+'arrow)'});edgeEls.set(e.id,line);lines.append(line)}
    line.dataset.source=e.source;line.dataset.target=e.target;line.dataset.color=typeColor(e.type);line.setAttribute('d',dFor(r));
    const tt=svg('title');tt.textContent=nodeName(e.source)+' → '+nodeName(e.target)+' · '+e.type;line.replaceChildren(tt)
   }
   paint()
  }
  function queueRoutes(){if(routeFrame)return;routeFrame=global.requestAnimationFrame(()=>{routeFrame=0;syncRoutes(true)})}
  function cursor(e){
   const matrix=canvas.getScreenCTM();if(!matrix)return null;
   return new DOMPoint(e.clientX,e.clientY).matrixTransform(matrix.inverse());
  }
  function down(e){
   if(e.button!==0&&e.pointerType==='mouse')return;
   const id=e.currentTarget.dataset.nodeId,p=positions.get(id),q=cursor(e);if(!p||!q)return;
   drag={id,p:point(p.x,p.y),q:point(q.x,q.y),screen:point(e.clientX,e.clientY),pointer:e.pointerId,moved:false};
   try{canvas.setPointerCapture(e.pointerId)}catch{}
  }
  canvas.addEventListener('pointermove',e=>{
   if(!drag||e.pointerId!==drag.pointer)return;const q=cursor(e);if(!q)return;
   if(!drag.moved&&dist(drag.screen,{x:e.clientX,y:e.clientY})<6)return;
   if(!drag.moved){drag.moved=true;shell.classList.add('st-dragging')}
   const desired=point(drag.p.x+q.x-drag.q.x,drag.p.y+q.y-drag.q.y),p=nearestFree(drag.id,desired,positions,world);
   if(p&&dist(p,positions.get(drag.id))>.05){positions.set(drag.id,p);moveNode(drag.id);queueRoutes()}
  });
  function endDrag(e){
   if(!drag||e.pointerId!==drag.pointer)return;
   const ended=drag;drag=null;try{canvas.releasePointerCapture(e.pointerId)}catch{}
   if(ended.moved){persist();if(routeFrame){global.cancelAnimationFrame(routeFrame);routeFrame=0}syncRoutes(true)}
   else if(e.type==='pointerup'){selectedNode=ended.id;paintDetail()}
   shell.classList.remove('st-dragging')
  }
  canvas.addEventListener('pointerup',endDrag);canvas.addEventListener('pointercancel',endDrag);canvas.addEventListener('lostpointercapture',e=>{if(drag&&e.pointerId===drag.pointer){if(drag.moved)persist();drag=null;shell.classList.remove('st-dragging')}});
  function hidePacket(p){if(p)p.g.setAttribute('visibility','hidden')}
  function movePacket(p,line,amount,e,reverse){
   if(!p||!line||!e){hidePacket(p);return}
   try{
    const d=line.getTotalLength();if(!Number.isFinite(d)||d<=0){hidePacket(p);return}
    const fraction=reverse?1-amount:amount,pt=line.getPointAtLength(clamp(fraction,0,1)*d);
    p.g.setAttribute('transform','translate('+pt.x+' '+pt.y+')');p.g.setAttribute('visibility','visible');
    p.g.dataset.color=typeColor(e.type);p.g.dataset.from=e.source;p.g.dataset.to=e.target;p.g.dataset.progress=amount.toFixed(4);
    p.g.dataset.path=line.dataset.edgeId||line.dataset.seqIndex||'';p.g.dataset.reverse=String(reverse);
    const txt=label(e.type,15).toUpperCase();p.txt.textContent=txt;
    const width=Math.max(46,txt.length*7.3+15);p.body.setAttribute('width',width);p.body.setAttribute('x',-width/2)
   }catch{hidePacket(p)}
  }
  function routeFor(e){
   if(!e||e.source===e.target)return null;
   const possible=model.edges.filter(x=>routes.has(x.id)&&((x.source===e.source&&x.target===e.target)||(x.source===e.target&&x.target===e.source)));
   return possible.find(x=>x.id===e.edge_id)||possible.find(x=>x.source===e.source&&x.target===e.target)||possible[0]||null
  }
  function paint(){
   const e=event(),edge=routeFor(e);
   for(const [id,line] of edgeEls){
    const current=!!edge&&id===edge.id,reversed=current&&edge.source!==e.source;
    line.classList.toggle('st-edge-active',current);
    // For a reverse stage, the direction marker follows the same actual
    // centerline in the opposite direction; geometry/path DOM are unchanged.
    if(reversed){line.removeAttribute('marker-end');line.setAttribute('marker-start','url(#'+uid+'arrow)')}
    else{line.removeAttribute('marker-start');line.setAttribute('marker-end','url(#'+uid+'arrow)')}
   }
   for(const [id,g] of nodeEls)g.classList.toggle('st-node-active',!!e&&(id===e.source||id===e.target));
   if(view==='network'){movePacket(packet,edge?edgeEls.get(edge.id):null,progress,e,!!edge&&edge.source!==e.source);hidePacket(seqPacket)}
   else{hidePacket(packet);for(let i=0;i<seqRows.length;i++)seqRows[i].classList.toggle('st-seq-active',i===index);
    movePacket(seqPacket,seqPaths.get(index),progress,e,false)}
   shell.dataset.stageIndex=String(index);shell.dataset.progress=progress.toFixed(4);shell.dataset.playing=String(playing);shell.dataset.view=view;
   seek.value=String(selected()?.events.length?index+progress:0)
  }
  function renderSequence(){
   const t=selected(),ev=t?.events||[],key=JSON.stringify([t?.id,ev,model.nodes.map(n=>[n.id,n.label])]);if(seqKey===key)return;seqKey=key;
   seqCanvas.replaceChildren();seqPaths=new Map();seqRows=[];seqDots=new Map();
   const all=[...new Set(ev.flatMap(e=>[e.source,e.target]))];if(!all.length){seqPacket=null;seqCanvas.setAttribute('viewBox','0 0 600 180');return}
   const width=Math.max(780,all.length*152+75),height=Math.max(240,110+ev.length*53);
   seqCanvas.setAttribute('viewBox','0 0 '+width+' '+height);seqCanvas.style.width=width+'px';seqCanvas.style.height=height+'px';
   const de=svg('defs'),arrow=svg('marker',{id:uid+'seqArrow',viewBox:'0 0 10 10',refX:9,refY:5,markerWidth:6,markerHeight:6,orient:'auto-start-reverse'});arrow.append(svg('path',{d:'M1 1L9 5L1 9Z',fill:'#a5dcec'}));de.append(arrow);seqCanvas.append(de);
   const lanes=new Map();
   all.forEach((id,i)=>{const x=(i+.5)*width/all.length;lanes.set(id,x);
    const a=svg('text',{x,y:29,'text-anchor':'middle',class:'st-lane-title'});a.textContent=nodeName(id).slice(0,20);
    const l=svg('line',{x1:x,y1:42,x2:x,y2:height-20,class:'st-lifeline'});seqCanvas.append(l,a)});
   ev.forEach((e,i)=>{
    const y=74+i*53,g=svg('g',{class:'st-seq-row',role:'button',tabindex:0,'data-seq-index':i}),x1=lanes.get(e.source),x2=lanes.get(e.target);
    const band=svg('rect',{x:3,y:y-19,width:width-6,height:44,rx:5,class:'st-seq-band'});g.append(band);
    const text=svg('text',{x:17,y:y-3,class:'st-seq-index'});text.textContent=String(i+1);g.append(text);
    if(x1!==x2){
     const line=svg('path',{class:'st-seq-path',fill:'none',d:'M '+x1+' '+y+' L '+x2+' '+y,'marker-end':'url(#'+uid+'seqArrow)','data-seq-index':i});line.dataset.color=typeColor(e.type);g.append(line);seqPaths.set(i,line);
     const name=svg('text',{x:(x1+x2)/2,y:y-9,'text-anchor':'middle',class:'st-seq-label'});name.textContent=e.type.slice(0,30);g.append(name)
    }else{const local=svg('circle',{cx:x1,cy:y,r:6,class:'st-local-dot'}),name=svg('text',{x:x1+12,y:y+4,class:'st-seq-label'});name.textContent=e.type.slice(0,26);g.append(local,name);seqDots.set(i,local)}
    g.addEventListener('click',()=>jump(i));g.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();jump(i)}});seqRows.push(g);seqCanvas.append(g)
   });
   seqPacket=makePacket(seqCanvas)
  }
  function renderTimeline(){
   const t=selected(),ev=t?.events||[],key=JSON.stringify([t?.id,ev]);if(key===timelineKey)return;timelineKey=key;timeline.replaceChildren();
   ev.forEach((e,i)=>{const b=html('button');b.type='button';b.dataset.eventIndex=String(i);b.append(html('strong',(i+1)+'. '+e.type),html('small',nodeName(e.source)+(e.source===e.target?' · 本地点':' → '+nodeName(e.target))));b.onclick=()=>jump(i);timeline.append(b)});
   if(!ev.length)timeline.append(html('p','暂无阶段记录；不会补造后续。','st-dim'))
  }
  function paintDetail(){
   const e=event();aside.replaceChildren(html('h3','阶段详情'));
   if(selectedNode){const n=model.nodes.find(x=>x.id===selectedNode);if(n)aside.append(html('p','选中节点：'+n.label+(n.state?' · '+n.state:''),'st-node-note'))}
   if(!e){aside.append(html('p','请选择有记录的请求。','st-dim'));return}
   const actual=routeFor(e),rows=[['阶段',e.type],['来源',nodeName(e.source)],['目标',nodeName(e.target)],['记录时刻',e.at_ms===null?'未提供':e.at_ms>=1e12?new Date(e.at_ms).toISOString():e.at_ms+' ms'],
    ['状态',e.status??'未提供'],['字节',e.bytes===null?'未提供':e.bytes+' B'],['证据',model.synthetic?'合成示例，不是真实观测':e.observed?'输入标记为观测记录':'输入未标记观测来源（不推断）']];
   const dl=html('dl');for(const [k,v] of rows)dl.append(html('dt',k),html('dd',String(v)));aside.append(dl);
   aside.append(html('p',e.source===e.target?'本地处理阶段，不绘制传输包。':actual?'包沿当前实际可见边示意移动；动画速度不是测量耗时。':'输入阶段未对应当前拓扑的可见边，不补造线路或网络包。','st-dim'))
  }
  function refreshStage(){
   const count=selected()?.events.length||0;page.textContent=count?(index+1)+' / '+count:'— / —';seek.max=String(count);seek.disabled=!count;play.disabled=!count;rewind.disabled=!count;back.disabled=!count||index===0&&progress===0;forward.disabled=!count||index===count-1;
   for(const b of timeline.querySelectorAll('[data-event-index]'))b.setAttribute('aria-current',Number(b.dataset.eventIndex)===index?'step':'false');
   renderSequence();paintDetail();paint()
  }
  function setPlaying(v){
   playing=!!v&&(selected()?.events.length||0)>0;play.textContent=playing?'暂停':'播放';play.setAttribute('aria-pressed',String(playing));
   if(frame)global.cancelAnimationFrame(frame);frame=0;last=null;if(playing)frame=global.requestAnimationFrame(tick);paint()
  }
  function jump(i,p=0){
   setPlaying(false);index=clamp(i,0,Math.max(0,(selected()?.events.length||1)-1));progress=clamp(p,0,1);refreshStage()
  }
  function tick(t){
   if(!playing)return;
   if(last===null){last=t;frame=global.requestAnimationFrame(tick);return}
   const count=selected()?.events.length||0;progress+=Math.max(0,Math.min(90,t-last))*Number(speed.value)/1450;last=t;
   if(progress>=1){
    if(index>=count-1){progress=1;paint();setPlaying(false);return}
    progress-=1;index++;refreshStage()
   }else paint();
   frame=global.requestAnimationFrame(tick)
  }
  function selectTrace(id){
   if(id===traceId)return;traceId=id;selectedNode=null;timelineKey=seqKey='';index=0;progress=0;setPlaying(false);renderTimeline();renderSequence();refreshStage()
  }
  selector.onchange=()=>selectTrace(selector.value);
  play.onclick=()=>{if(playing){setPlaying(false);return}if(index===(selected()?.events.length||0)-1&&progress>=1){index=0;progress=0;refreshStage()}setPlaying(true)};
  back.onclick=()=>jump(index-1);forward.onclick=()=>jump(index+1);rewind.onclick=()=>jump(0);seek.oninput=()=>{const n=selected()?.events.length||0,v=Number(seek.value);if(n)jump(Math.min(n-1,Math.floor(v)),v>=n?1:v-Math.floor(v))};
  function setView(v){view=v;mapScroll.hidden=v!=='network';seqScroll.hidden=v!=='sequence';network.setAttribute('aria-pressed',String(v==='network'));sequence.setAttribute('aria-pressed',String(v==='sequence'));fit.hidden=scale.hidden=resetLayout.hidden=v!=='network';renderSequence();paint()}
  network.onclick=()=>setView('network');sequence.onclick=()=>setView('sequence');fit.onclick=()=>{zoom='fit';canvas.style.minWidth='0';canvas.style.width='100%'};scale.onclick=()=>{zoom='actual';sizeView()};
  resetLayout.onclick=()=>{relayout(true);syncNodes();syncRoutes();persist()};
  let overlay=false;
  function updateFull(){const f=document.fullscreenElement===shell||overlay;full.textContent=f?'退出全屏':'全屏';shell.classList.toggle('st-full',f);full.setAttribute('aria-pressed',String(f));sizeView()}
  async function toggleFull(){
   if(document.fullscreenElement===shell){await document.exitFullscreen().catch(()=>{});updateFull();return}
   if(overlay){overlay=false;updateFull();return}
   try{if(shell.requestFullscreen){await shell.requestFullscreen();updateFull();return}}catch{}
   overlay=true;updateFull()
  }
  const onFull=()=>updateFull(),onEscape=e=>{if(e.key==='Escape'&&overlay){overlay=false;updateFull()}};
  full.onclick=toggleFull;document.addEventListener('fullscreenchange',onFull);document.addEventListener('keydown',onEscape);
  function update(snap){
   const next=normalize(snap),oldEvent=evKey(event()),key=JSON.stringify([next.nodes,next.edges]);
   const oldTrace=traceId;model=next;
   if(key!==dataKey){dataKey=key;relayout();syncNodes();syncRoutes();timelineKey=seqKey=''}
   const nextTrace=model.traces.find(t=>t.id===oldTrace)||model.traces[0]||null;
   traceId=nextTrace?.id||null;
   const sk=JSON.stringify(model.traces.map(t=>[t.id,t.label]));if(selector.dataset.key!==sk){selector.dataset.key=sk;selector.replaceChildren();
    for(const t of model.traces){const opt=html('option',t.label);opt.value=t.id;selector.append(opt)}selector.disabled=!model.traces.length;if(!model.traces.length)selector.append(html('option','暂无请求记录'))}
   if(traceId)selector.value=traceId;
   if(oldTrace!==traceId){index=0;progress=0;setPlaying(false);timelineKey=seqKey=''}
   else if(nextTrace){const ix=evKey(nextTrace.events[index])===oldEvent?index:nextTrace.events.findIndex(e=>evKey(e)===oldEvent);if(ix>=0&&ix<nextTrace.events.length){index=ix}else{index=clamp(index,0,Math.max(0,nextTrace.events.length-1));progress=0;setPlaying(false)}}
   notice.textContent=model.synthetic?'合成示例 · 记录来自演示数据；不代表任何真实服务器或客户端。':'仅呈现输入记录；数据来源由输入确定。移动的数据包均为示意，不代表抓包、实际传输或到达确认。';
   renderTimeline();renderSequence();refreshStage()
  }
  const resize=()=>{if(zoom==='fit')sizeView()};global.addEventListener('resize',resize);
  const instance={update,dispose(){setPlaying(false);if(routeFrame)global.cancelAnimationFrame(routeFrame);global.removeEventListener('resize',resize);document.removeEventListener('fullscreenchange',onFull);document.removeEventListener('keydown',onEscape);if(document.fullscreenElement===shell)document.exitFullscreen().catch(()=>{});shell.remove();instances.delete(root)}};
  instances.set(root,instance);setView('network');update(snapshot);return instance
 }
 global.SerialTopology=Object.freeze({mount,geometry:geom});
})(typeof window!=='undefined'?window:globalThis);
