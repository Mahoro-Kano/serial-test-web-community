'use strict';
(() => {
 const q=s=>document.querySelector(s),all=s=>Array.from(document.querySelectorAll(s));
 const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=String(text);if(cls)n.className=cls;return n};
 const finite=v=>typeof v==='number'&&Number.isFinite(v);
 const whole=v=>Number.isSafeInteger(v)&&v>=0;
 const text=v=>typeof v==='string'&&v.length>0&&v.length<=100&&!/[\u0000-\u001f]/.test(v);
 const identifier=v=>text(v)&&/^[A-Za-z0-9_.:-]{1,80}$/.test(v);
 const pct=v=>v===null||finite(v)&&v>=0&&v<=100;
 const intOrNull=v=>v===null||whole(v);
 const enumOf=(v,list)=>list.includes(v);
 const guard=(value)=>{if(!value)throw new Error('invalid_response')};
 const fmt=v=>finite(v)?new Intl.NumberFormat('zh-CN',{maximumFractionDigits:2}).format(v):'未观测';
 const timestamp=v=>{if(v===null||v===undefined)return '未观测';const n=typeof v==='number'?(v<1e11?v*1000:v):v;const d=new Date(n);return Number.isFinite(d.getTime())?d.toLocaleString('zh-CN',{hour12:false}):'未观测'};
 const fraction=(n,d)=>whole(n)&&whole(d)&&d>0?fmt(n/d*100)+'%（'+n+'/'+d+'）':'未知（无分母）';
 const statusLabel={pass:'通过',fail:'未通过',unavailable:'暂未取得结果'};
 const metrics={cpu:'CPU 使用率',memory:'内存使用率',disk:'磁盘使用率',missing:'探针缺失'};
 const nodeKind={client:'客户端',gateway:'网关',service:'服务',worker:'工作节点',storage:'存储',database:'数据库',host:'主机'};
 const CHECKS={storage:'监控存储',monitor:'监控服务'};
 const kindList=Object.keys(nodeKind),edgeTypes=['http','tls','tcp','queue','storage','other'],eventTypes=['request','processing','response','failure','connect','handshake','queue','storage'],eventStatuses=['ok','failed','pending','unknown'];
 const boundedTime=v=>v===null||whole(v)&&v<=1e13||typeof v==='string'&&v.length<=32&&Number.isFinite(Date.parse(v));
 function projectCheck(row){
  guard(row&&Object.hasOwn(CHECKS,row.check)&&Object.hasOwn(statusLabel,row.status)&&whole(row.observed_at)&&whole(row.duration_ms)&&row.scope==='local_read_only');
  return {check:row.check,status:row.status,observed_at:row.observed_at,duration_ms:row.duration_ms,scope:row.scope};
 }
 function project(raw){
  guard(raw&&enumOf(raw.mode,['demo','live'])&&Array.isArray(raw.nodes)&&raw.nodes.length<=200&&Array.isArray(raw.edges)&&raw.edges.length<=512&&Array.isArray(raw.traces)&&raw.traces.length<=200&&Array.isArray(raw.alerts)&&raw.alerts.length<=1000&&raw.trends&&Array.isArray(raw.checks)&&raw.checks.length<=100);
  const ids=new Set(),edgeIds=new Set(),traceIds=new Set();
  const nodes=raw.nodes.map(n=>{
   guard(n&&identifier(n.id)&&!ids.has(n.id)&&text(n.label)&&enumOf(n.kind,kindList)&&[n.cpu,n.memory,n.disk].every(pct)&&boundedTime(n.last_seen)&&(n.online===null||typeof n.online==='boolean'));
   ids.add(n.id);return {id:n.id,label:n.label,kind:n.kind,cpu:n.cpu,memory:n.memory,disk:n.disk,last_seen:n.last_seen,online:n.online};
  });
  const edges=raw.edges.map(e=>{guard(e&&identifier(e.id)&&!edgeIds.has(e.id)&&ids.has(e.source)&&ids.has(e.target)&&enumOf(e.type,edgeTypes));edgeIds.add(e.id);return {id:e.id,source:e.source,target:e.target,type:e.type}});
  const traces=raw.traces.map(t=>{
   guard(t&&identifier(t.id)&&!traceIds.has(t.id)&&text(t.label)&&Array.isArray(t.events)&&t.events.length<=1000);traceIds.add(t.id);
   const events=t.events.map(e=>{guard(e&&ids.has(e.source)&&ids.has(e.target)&&enumOf(e.type,eventTypes)&&whole(e.at_ms)&&enumOf(e.status,eventStatuses)&&intOrNull(e.bytes));return {source:e.source,target:e.target,type:e.type,at_ms:e.at_ms,status:e.status,bytes:e.bytes}});
   return {id:t.id,label:t.label,events};
  });
  const alerts=raw.alerts.map(a=>{guard(a&&ids.has(a.node)&&Object.hasOwn(metrics,a.metric)&&enumOf(a.severity,['warning','critical'])&&enumOf(a.state,['active','recovered'])&&(a.value===null||finite(a.value)));return {node:a.node,metric:a.metric,severity:a.severity,state:a.state,value:a.value}});
  const trends={};
  for(const range of ['24h','7d']){
   guard(Array.isArray(raw.trends[range])&&raw.trends[range].length<=200);
   trends[range]=raw.trends[range].map(r=>{
    guard(r&&boundedTime(r.at)&&r.at!==null&&[r.requests,r.completed,r.failed].every(intOrNull)&&(r.p95_ms===null||finite(r.p95_ms)&&r.p95_ms>=0));
    const counts=[r.requests,r.completed,r.failed];guard(counts.every(v=>v===null)||counts.every(whole)&&r.completed+r.failed<=r.requests);
    return {at:r.at,requests:r.requests,completed:r.completed,failed:r.failed,p95_ms:r.p95_ms};
   });
  }
  const resource_history={};
  if(raw.resource_history!==undefined){
   guard(raw.resource_history&&typeof raw.resource_history==='object'&&!Array.isArray(raw.resource_history));
   for(const range of ['24h','7d']){
    const rs=raw.resource_history[range];guard(rs&&typeof rs==='object'&&!Array.isArray(rs));const safe=Object.create(null);
    for(const [node,rows] of Object.entries(rs)){
     guard(ids.has(node)&&Array.isArray(rows)&&rows.length<=200);
     safe[node]=rows.map(r=>{guard(r&&boundedTime(r.at)&&r.at!==null);const row={at:r.at};
      for(const k of ['cpu','memory','disk']){guard(pct(r[k])&&whole(r[k+'_count'])&&((r[k+'_count']===0)===(r[k]===null)));row[k]=r[k];row[k+'_count']=r[k+'_count']}
      return row;});
    }
    resource_history[range]=safe;
   }
  }
  return {mode:raw.mode,nodes,edges,traces,alerts,trends,resource_history,checks:raw.checks.map(projectCheck)};
 }

 // Viewer token lives only in this closure. It is never serialized, persisted,
 // included in a URL, passed to topology, or exposed as a global property.
 let token='',snapshot=null,controller=null,range='24h',view='network',paused=false,refreshing=false,checkBusy=false,selectedCheck=null,epoch=0,activeRequest=null,lastSnapshotAt=null;
 const connection=q('#connection'),dashboard=q('#dashboard'),notice=q('#notice'),mode=q('#mode'),host=q('#topology-host');
 const say=(msg,state='')=>{notice.textContent=msg;notice.dataset.state=state};
 function controls(){
  const connected=!!token;q('#refresh').disabled=!connected||refreshing||checkBusy;q('#pause').disabled=!connected;q('#pause').textContent=paused?'恢复刷新':'暂停刷新';q('#logout').hidden=!connected;q('#connect-button').disabled=refreshing;
  for(const b of all('[data-check]'))b.disabled=!connected||!snapshot||checkBusy||refreshing;
 }
 async function api(path,options={},signal){
  if(!token)throw new Error('not_authenticated');
  // All paths are fixed same-origin application endpoints.
  guard(path==='/api/snapshot'||path==='/api/checks/run');
  const headers={Authorization:'Bearer '+token,...(options.body?{'Content-Type':'application/json'}:{})};
  const r=await fetch(path,{method:options.method||'GET',headers,body:options.body,signal,cache:'no-store',credentials:'omit',redirect:'error',referrerPolicy:'no-referrer'});
  if(!r.ok){const err=new Error('request_failed');err.status=r.status;throw err;}
  return r.json();
 }
 function disconnect(reason){
  epoch++;if(activeRequest)activeRequest.abort();activeRequest=null;token='';snapshot=null;lastSnapshotAt=null;paused=false;refreshing=false;checkBusy=false;selectedCheck=null;
  if(controller&&typeof controller.dispose==='function')controller.dispose();controller=null;host.replaceChildren();for(const id of ['host-grid','alert-grid','trend-summary','trend-chart','trend-rows','resource-summary','resource-chart','resource-rows','check-grid'])q('#'+id).replaceChildren();
  if(q('#confirm-check').open)q('#confirm-check').close('cancel');dashboard.hidden=true;connection.hidden=false;q('#token').value='';q('#connection-error').textContent=reason||'';
  mode.textContent='未连接 · Disconnected';mode.dataset.state='unknown';say('连接后加载监控记录。页面不会凭空补造实测数据。');controls();
 }
 function showMode(d){
  mode.dataset.state=d.mode;mode.textContent=d.mode==='demo'?'演示 · Synthetic demo':'实时 · Live snapshot';
  q('#mode-note').textContent=d.mode==='demo'?'演示数据均为虚构，仅用于展示功能。请勿当作真实运行证据。':'显示服务端已保留的观测记录；数据缺失不是服务故障或健康的证明。';
 }
 function empty(parent,msg){parent.append(el('div',msg,'empty-card'))}
 function card(title){const box=el('article',undefined,'data-card');box.append(el('h3',title));return box}
 function tag(label,state){const v=el('span',label,'status-tag');v.dataset.state=state;return v}
 function renderHosts(d){
  const grid=q('#host-grid');grid.replaceChildren();
  if(!d.nodes.length){empty(grid,'尚无节点观测记录。请配置采集源或切换演示模式。');return}
  for(const n of d.nodes){
   const box=card(n.label);box.append(tag(nodeKind[n.kind]+' · '+(n.online===true?'已报告在线':n.online===false?'报告离线':'状态未观测'),n.online===true?'online':n.online===false?'offline':'unknown'));
   for(const k of ['cpu','memory','disk']){const line=el('div',undefined,'host-line'),meter=el('span',undefined,'meter');if(n[k]===null)meter.dataset.missing='true';else{const i=el('i');i.style.width=n[k]+'%';meter.append(i)}line.append(el('span',metrics[k]),meter,el('strong',n[k]===null?'—':fmt(n[k])+'%'));box.append(line)}
   box.append(el('p','最后观测：'+timestamp(n.last_seen)));grid.append(box);
  }
 }
 function renderAlerts(d){
  const grid=q('#alert-grid');grid.replaceChildren();
  if(!d.alerts.length){empty(grid,'暂无已记录预警。缺测并不等于服务器健康正常。');return}
  const name=id=>d.nodes.find(n=>n.id===id)?.label||'未识别节点';
  for(const a of d.alerts){
   const box=card(name(a.node));box.append(el('p',metrics[a.metric]),tag(a.state==='recovered'?'已记录恢复':a.severity==='critical'?'活动严重预警':'活动预警',a.state==='recovered'?'recovered':a.severity));
   const unit=a.metric==='missing'?'':'%';box.append(el('strong','观测值：'+(a.value===null?'未观测':fmt(a.value)+unit)));grid.append(box);
  }
 }
 function statsCard(label,value){const c=el('article');c.append(el('strong',value),el('span',label));return c}
 function chart(rows,{target='#trend-chart',field='requests',name='每个已观测时间段请求数',ceiling=null}={}){
  const wrap=q(target);wrap.replaceChildren();
  if(!rows.some(r=>finite(r[field]))){wrap.append(el('p','尚无实际观测时段；不绘制虚假的零值趋势。','empty-card'));return}
  const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg');svg.setAttribute('viewBox','0 0 760 190');svg.setAttribute('role','img');svg.setAttribute('aria-label',name+'；未观测区间为空');
  const max=ceiling||Math.max(1,...rows.filter(r=>finite(r[field])).map(r=>r[field])),x=i=>55+(rows.length<=1?325:i*650/(rows.length-1)),y=v=>151-124*v/max;
  function add(tag,attrs,text){const n=document.createElementNS(ns,tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,String(v));if(text!==undefined)n.textContent=text;svg.append(n);return n}
  for(const f of [0,.5,1]){add('line',{x1:55,x2:706,y1:y(max*f),y2:y(max*f),stroke:'#304257'});add('text',{x:5,y:y(max*f)+4},fmt(max*f))}
  let segment=[];const flush=()=>{if(segment.length>1)add('polyline',{points:segment.join(' '),fill:'none',stroke:'#68bce9','stroke-width':3});segment=[]};
  for(let i=0;i<rows.length;i++){const r=rows[i];if(!finite(r[field])){flush();continue}segment.push(x(i)+','+y(r[field]));const dot=add('circle',{cx:x(i),cy:y(r[field]),r:4,fill:'#8dddda'});const title=document.createElementNS(ns,'title');title.textContent=timestamp(r.at)+'：'+fmt(r[field]);dot.append(title)}flush();
  if(rows.length){add('text',{x:55,y:180},timestamp(rows[0].at).slice(0,16));add('text',{x:706,y:180,'text-anchor':'end'},timestamp(rows.at(-1).at).slice(0,16))}
  wrap.append(svg);
 }
 function renderResources(d){
  const selector=q('#resource-node'),metric=q('#resource-metric').value,prior=selector.value,available=d.resource_history?.[range]||{};
  selector.replaceChildren();for(const n of d.nodes){const option=el('option',n.label);option.value=n.id;selector.append(option)}if(d.nodes.some(n=>n.id===prior))selector.value=prior;
  const rows=available[selector.value]||[],valid=rows.filter(r=>r[metric+'_count']>0),count=valid.reduce((sum,r)=>sum+r[metric+'_count'],0),sum=valid.reduce((acc,r)=>acc+r[metric]*r[metric+'_count'],0);
  q('#resource-summary').replaceChildren(statsCard('有效样本数',rows.length?String(count):'—'),statsCard('已观测时段 / 总时段',rows.length?valid.length+'/'+rows.length:'—'),statsCard('样本加权均值',count?fmt(sum/count)+'%':'未观测'));
  chart(rows,{target:'#resource-chart',field:metric,name:metrics[metric]+' 的实测时段均值',ceiling:100});
  const body=q('#resource-rows');body.replaceChildren();for(const r of rows){const tr=el('tr');for(const v of [timestamp(r.at),r[metric]===null?'未观测':fmt(r[metric])+'%',r[metric+'_count']])tr.append(el('td',v));body.append(tr)}
  if(!rows.length){const tr=el('tr'),td=el('td','尚无此节点的资源历史观测；不代表没有业务或设备离线。');td.colSpan=3;tr.append(td);body.append(tr)}
 }
 function renderTrends(d){
  renderResources(d);const rows=d.trends[range],actual=rows.filter(r=>whole(r.requests)),sum=k=>actual.reduce((s,r)=>s+r[k],0);
  const summary=q('#trend-summary');summary.replaceChildren(statsCard('请求观测数',actual.length?String(sum('requests')):'—'),statsCard('已知终止分母',actual.length?String(sum('completed')+sum('failed')):'—'),statsCard('已观测失败率',fraction(sum('failed'),sum('completed')+sum('failed'))),statsCard('已观测时段 / 总时段',rows.length?actual.length+'/'+rows.length:'—'));
  chart(rows);const body=q('#trend-rows');body.replaceChildren();
  for(const r of rows){const present=whole(r.requests),den=present?r.completed+r.failed:null,tr=el('tr');for(const value of [timestamp(r.at),present?r.requests:'未观测',present?r.completed:'未观测',present?r.failed:'未观测',den??'未观测',present?fraction(r.failed,den):'未观测',r.p95_ms===null?'未观测':fmt(r.p95_ms)+' ms',present?'已记录（非完整覆盖）':'缺样'])tr.append(el('td',value));body.append(tr)}
  if(!rows.length){const tr=el('tr'),td=el('td','尚无已保留趋势记录，不能判断此期间是否发生业务。');td.colSpan=8;tr.append(td);body.append(tr)}
 }
 function renderChecks(d){
  const grid=q('#check-grid');grid.replaceChildren();
  if(!d.checks.length){empty(grid,'尚无已记录本机自检。不能据此推断服务正常。');return}
  for(const r of d.checks){const cardBox=card(CHECKS[r.check]);cardBox.append(tag(statusLabel[r.status],r.status==='fail'?'failed':r.status),el('p','观察时间：'+timestamp(r.observed_at)),el('p','本机耗时：'+fmt(r.duration_ms)+' ms'),el('p','范围：本机只读检查。不是外部网络或业务结果。'));grid.append(cardBox)}
 }
 function render(d){
  snapshot=d;dashboard.hidden=false;connection.hidden=true;showMode(d);q('#node-count').textContent=String(d.nodes.length);q('#alert-count').textContent=String(d.alerts.filter(a=>a.state==='active').length);q('#trace-count').textContent=String(d.traces.length);q('#observed-count').textContent=d.nodes.length?String(d.nodes.filter(n=>n.online===true).length):'—';
  renderHosts(d);renderAlerts(d);renderTrends(d);renderChecks(d);
  // Same topology host identity throughout snapshot changes, tabs and fullscreen.
  if(window.SerialTopology&&typeof window.SerialTopology.mount==='function'){
   if(controller&&typeof controller.update==='function')controller.update(d);else controller=window.SerialTopology.mount(host,d);
  }else {host.replaceChildren(el('p','拓扑组件未加载，资源和其他观测仍可查看。','empty-card'))}
  controls();
 }
 async function refresh(){
  if(!token||refreshing||checkBusy)return;
  const myEpoch=epoch;refreshing=true;controls();const abort=new AbortController();activeRequest=abort;
  const timeout=setTimeout(()=>abort.abort(),8000);say('正在读取当前监控快照…');
  try{
   const raw=await api('/api/snapshot',{},abort.signal),d=project(raw);if(myEpoch!==epoch)return;
   lastSnapshotAt=Date.now();render(d);say((d.mode==='demo'?'演示快照':'已读取观测快照')+' · '+timestamp(lastSnapshotAt)+(d.nodes.length||d.traces.length?'':' · 当前无节点或事务记录'), 'ready');
  }catch(err){
   if(myEpoch!==epoch)return;
   if(err.status===401||err.status===403){disconnect('凭据无效或没有查看权限，请重新输入令牌。');return}
   if(snapshot){mode.dataset.state='stale';mode.textContent='旧快照 · Stale';say('当前读取失败。下方保留 '+timestamp(lastSnapshotAt)+' 时的旧快照，不代表当前状态。','error')}
   else{say('读取监控中心失败或数据格式不匹配。请检查连接后重试。','error');q('#connection-error').textContent='暂未读取成功。你可以重新连接。'}
  }finally{clearTimeout(timeout);if(myEpoch===epoch){refreshing=false;activeRequest=null;controls()}}
 }
 function chooseSection(next){
  if(!['network','alerts','trends','checks'].includes(next))return;view=next;
  for(const b of all('[data-section]'))b.setAttribute('aria-pressed',String(b.dataset.section===view));
  for(const s of all('[data-view]'))s.hidden=s.dataset.view!==view;
  if(view==='network'&&controller&&typeof controller.update==='function'&&snapshot)controller.update(snapshot);
 }
 async function runCheck(check){
  if(checkBusy||!snapshot||!token||!Object.hasOwn(CHECKS,check))return;
  const myEpoch=epoch;checkBusy=true;controls();q('#check-status').textContent='正在执行已确认的本机只读检查…';
  const abort=new AbortController(),timeout=setTimeout(()=>abort.abort(),10000);
  try{
   const raw=await api('/api/checks/run',{method:'POST',body:JSON.stringify({check})},abort.signal);const result=projectCheck(raw);
   if(myEpoch!==epoch)return;guard(result.check===check);
   const checks=[result,...snapshot.checks.filter(c=>c.check!==check)];snapshot={...snapshot,checks};renderChecks(snapshot);
   q('#check-status').textContent=CHECKS[check]+'：'+statusLabel[result.status]+'。此结果只反映本次本机检查。';
  }catch(err){
   if(myEpoch!==epoch)return;
   if(err.status===401||err.status===403){disconnect('查看权限失效，请重新连接。');return}
   q('#check-status').textContent=err.status===429?'检查频率受限，请稍后手动重试。':'未能获得检查结果。不能据此判定目标失败。';
  }finally{clearTimeout(timeout);if(myEpoch===epoch){checkBusy=false;controls()}}
 }
 q('#connect-form').addEventListener('submit',event=>{
  event.preventDefault();if(refreshing)return;const value=q('#token').value.trim();q('#token').value='';if(!value||value.length>512){q('#connection-error').textContent='请输入有效查看令牌。';return}
  epoch++;token=value;q('#connection-error').textContent='';paused=false;refresh();
 });
 q('#refresh').addEventListener('click',refresh);q('#pause').addEventListener('click',()=>{paused=!paused;controls();if(!paused)refresh()});q('#logout').addEventListener('click',()=>disconnect());
 for(const b of all('[data-section]'))b.addEventListener('click',()=>chooseSection(b.dataset.section));
 q('#resource-node').addEventListener('change',()=>{if(snapshot)renderResources(snapshot)});q('#resource-metric').addEventListener('change',()=>{if(snapshot)renderResources(snapshot)});
 for(const b of all('[data-range]'))b.addEventListener('click',()=>{range=b.dataset.range;all('[data-range]').forEach(x=>x.setAttribute('aria-pressed',String(x.dataset.range===range)));if(snapshot)renderTrends(snapshot)});
 for(const b of all('[data-check]'))b.addEventListener('click',()=>{if(!snapshot||checkBusy||!token)return;selectedCheck=b.dataset.check;q('#confirm-description').textContent='准备执行：'+CHECKS[selectedCheck]+'。';q('#confirm-check').showModal()});
 q('#confirm-check').addEventListener('close',()=>{const check=selectedCheck;selectedCheck=null;if(q('#confirm-check').returnValue==='run'&&check)runCheck(check)});
 // Passive snapshot reads only, never a check. Stop when hidden or disconnected.
 setInterval(()=>{if(token&&snapshot&&!paused&&!document.hidden&&!checkBusy&&!q('#confirm-check').open)refresh()},10000);
 document.addEventListener('visibilitychange',()=>{if(!document.hidden&&token&&snapshot&&!paused&&!checkBusy&&!q('#confirm-check').open)refresh()});
 controls();
})();
