"""Anonymous, bounded monitoring metadata store; Python stdlib only."""
import json
import math
import re
import sqlite3
import threading
import time

WINDOW=7*86400
OFFLINE_SECONDS=90
RESOURCE_BUCKET=900
RESOURCE_BUCKETS=7*86400//RESOURCE_BUCKET
ALERT_CONSECUTIVE=2
MAX_NODES=128
MAX_EDGES=512
MAX_TRACES=2000
MAX_EVENTS=32
MAX_BATCH=128
MAX_BYTES=1_000_000_000
KINDS=frozenset(("client","gateway","service","worker","storage","database","host"))
EDGE_TYPES=frozenset(("http","tls","tcp","queue","storage","other"))
EVENT_TYPES=frozenset(("request","processing","response","failure","connect","handshake","queue","storage"))
STATUSES=frozenset(("ok","failed","pending","unknown"))
METRICS=("cpu","memory","disk")
ID_RE={
    "n":re.compile(r"n-[a-z0-9]{1,24}"),
    "e":re.compile(r"e-[a-z0-9]{1,24}"),
    "tr":re.compile(r"tr-[a-z0-9]{1,24}"),
}
NODE_FIELDS={"id","label","kind","cpu","memory","disk","last_seen"}
EDGE_FIELDS={"id","source","target","type"}
TRACE_FIELDS={"id","label","events"}
EVENT_FIELDS={"source","target","type","at_ms","status","bytes"}

def _reject():
    raise ValueError("invalid monitoring metadata")

def _fields(obj,keys):
    if type(obj) is not dict or set(obj)!=keys:
        _reject()

def _id(value,prefix):
    if type(value) is not str or not ID_RE[prefix].fullmatch(value):
        _reject()
    return value

def _label(value):
    # Human-readable generic label only. No punctuation used in URLs, IPs,
    # accounts, path names, or addresses. Producers must not send private labels.
    if (type(value) is not str or not 1<=len(value)<=40 or value!=value.strip()
        or not any(ch.isalpha() for ch in value)
        or not all(ch.isalpha() or ch.isdecimal() or ch in " -" for ch in value)):
        _reject()
    return value

def _enum(value,values):
    if type(value) is not str or value not in values: _reject()
    return value

def _percent(value):
    if value is None: return None
    if type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=100:
        _reject()
    return float(value)

def _at(value,now,scale=1):
    if type(value) is not int or not (now-WINDOW)*scale<=value<=(now+5)*scale:
        _reject()
    return value

def _list(value,bound):
    if type(value) is not list or len(value)>bound: _reject()
    return value

def _unique(items):
    if len({x["id"] for x in items})!=len(items): _reject()

def _normalise(payload,now):
    _fields(payload,{"v","nodes","edges","traces"})
    if type(payload["v"]) is not int or payload["v"]!=1: _reject()
    nodes=[]; edges=[]; traces=[]
    for x in _list(payload["nodes"],MAX_BATCH):
        _fields(x,NODE_FIELDS)
        nodes.append({"id":_id(x["id"],"n"),"label":_label(x["label"]),"kind":_enum(x["kind"],KINDS),
                      **{k:_percent(x[k]) for k in METRICS},"last_seen":_at(x["last_seen"],now)})
    for x in _list(payload["edges"],MAX_BATCH):
        _fields(x,EDGE_FIELDS)
        e={"id":_id(x["id"],"e"),"source":_id(x["source"],"n"),"target":_id(x["target"],"n"),"type":_enum(x["type"],EDGE_TYPES)}
        if e["source"]==e["target"]: _reject()
        edges.append(e)
    for x in _list(payload["traces"],MAX_BATCH):
        _fields(x,TRACE_FIELDS)
        events=[]; prior=None
        for ev in _list(x["events"],MAX_EVENTS):
            _fields(ev,EVENT_FIELDS)
            n=ev["bytes"]
            if n is not None and (type(n) is not int or not 0<=n<=MAX_BYTES): _reject()
            stamp=_at(ev["at_ms"],now,1000)
            if prior is not None and stamp<prior: _reject()
            prior=stamp
            events.append({"source":_id(ev["source"],"n"),"target":_id(ev["target"],"n"),
                           "type":_enum(ev["type"],EVENT_TYPES),"at_ms":stamp,
                           "status":_enum(ev["status"],STATUSES),"bytes":n})
        if not events or events[0]["type"] in ("response","failure"): _reject()
        # A terminal event closes an observation; a subsequent retry is a new trace.
        if any(_terminal(ev,events[0]["source"]) for ev in events[:-1]): _reject()
        traces.append({"id":_id(x["id"],"tr"),"label":_label(x["label"]),"events":events})
    for arr in (nodes,edges,traces): _unique(arr)
    return nodes,edges,traces

def _terminal(ev,origin):
    if ev["type"]=="failure" and ev["status"]=="failed": return "failed"
    if ev["type"]=="response" and ev["target"]==origin and ev["status"] in ("ok","failed"): return "completed" if ev["status"]=="ok" else "failed"
    return None

def _packed(value):
    return json.dumps(value,separators=(",",":"),ensure_ascii=False,allow_nan=False)

class Store:
    """Single thread-safe store instance per SQLite path. Explicit seed_demo only."""
    def __init__(self,path):
        self._lock=threading.RLock()
        self._db=sqlite3.connect(str(path),check_same_thread=False,timeout=3)
        self._db.row_factory=sqlite3.Row
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.execute("PRAGMA busy_timeout=3000")
        self._db.executescript("""
          CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
          INSERT OR IGNORE INTO meta VALUES('mode','live');
          CREATE TABLE IF NOT EXISTS nodes(id TEXT PRIMARY KEY,label TEXT NOT NULL,kind TEXT NOT NULL,
            cpu REAL,memory REAL,disk REAL,last_seen INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS edges(id TEXT PRIMARY KEY,source TEXT NOT NULL REFERENCES nodes(id),
            target TEXT NOT NULL REFERENCES nodes(id),type TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS traces(id TEXT PRIMARY KEY,label TEXT NOT NULL,start_ms INTEGER NOT NULL,
            end_ms INTEGER NOT NULL,events TEXT NOT NULL);
          CREATE INDEX IF NOT EXISTS trace_time ON traces(end_ms,id);
          CREATE TABLE IF NOT EXISTS alert_state(node TEXT NOT NULL REFERENCES nodes(id),metric TEXT NOT NULL,
            severity TEXT NOT NULL,state TEXT NOT NULL,value REAL,updated_at INTEGER NOT NULL,
            PRIMARY KEY(node,metric));
          CREATE TABLE IF NOT EXISTS resource_buckets(node TEXT NOT NULL REFERENCES nodes(id),at INTEGER NOT NULL,
            cpu_sum REAL NOT NULL,cpu_count INTEGER NOT NULL,memory_sum REAL NOT NULL,memory_count INTEGER NOT NULL,
            disk_sum REAL NOT NULL,disk_count INTEGER NOT NULL,PRIMARY KEY(node,at));
          CREATE INDEX IF NOT EXISTS resource_time ON resource_buckets(at);
          CREATE TABLE IF NOT EXISTS alert_evidence(node TEXT NOT NULL REFERENCES nodes(id),metric TEXT NOT NULL,
            candidate TEXT NOT NULL,observations INTEGER NOT NULL,last_seen INTEGER NOT NULL,
            PRIMARY KEY(node,metric));
        """)
        self._db.commit()

    def _mode(self):
        return self._db.execute("SELECT value FROM meta WHERE key='mode'").fetchone()[0]

    def health(self):
        with self._lock:
            return self._db.execute("SELECT 1").fetchone()[0]==1

    def close(self):
        with self._lock:
            self._db.close()

    def ingest(self,payload):
        now=int(time.time())
        nodes,edges,traces=_normalise(payload,now)
        with self._lock,self._db:
            if self._mode()!="live": raise ValueError("demo store does not accept live ingestion")
            self._apply(nodes,edges,traces,now)
        return {"ok":True,"accepted":{"nodes":len(nodes),"edges":len(edges),"traces":len(traces)}}

    def _apply(self,nodes,edges,traces,now):
        existing={x["id"]:dict(x) for x in self._db.execute("SELECT * FROM nodes")}
        node_ids=set(existing)|{n["id"] for n in nodes}
        if len(node_ids)>MAX_NODES: _reject()
        for e in edges:
            if e["source"] not in node_ids or e["target"] not in node_ids: _reject()
        for t in traces:
            if any(e["source"] not in node_ids or e["target"] not in node_ids for e in t["events"]): _reject()
        if len({x["id"] for x in self._db.execute("SELECT id FROM edges")}|{e["id"] for e in edges})>MAX_EDGES: _reject()
        for n in nodes:
            old=existing.get(n["id"])
            if old and n["last_seen"]<old["last_seen"]: continue
            if old and n["last_seen"]==old["last_seen"] and old!=n: _reject()
            if old==n: continue
            self._db.execute("""INSERT INTO nodes(id,label,kind,cpu,memory,disk,last_seen) VALUES(:id,:label,:kind,:cpu,:memory,:disk,:last_seen)
                 ON CONFLICT(id) DO UPDATE SET label=excluded.label,kind=excluded.kind,cpu=excluded.cpu,
                 memory=excluded.memory,disk=excluded.disk,last_seen=excluded.last_seen""",n)
            self._update_resource(n)
            self._update_alerts(n,old)
        for e in edges:
            prior=self._db.execute("SELECT * FROM edges WHERE id=?",(e["id"],)).fetchone()
            if prior and dict(prior)!=e: _reject()
            self._db.execute("INSERT OR IGNORE INTO edges VALUES(:id,:source,:target,:type)",e)
        self._db.execute("DELETE FROM traces WHERE end_ms<?",((now-WINDOW)*1000,))
        for t in traces:
            old=self._db.execute("SELECT label,events FROM traces WHERE id=?",(t["id"],)).fetchone()
            ev=t["events"]
            if old:
                prev=json.loads(old["events"])
                if old["label"]!=t["label"] or len(ev)<len(prev) or ev[:len(prev)]!=prev:
                    _reject()
                if _terminal(prev[-1],prev[0]["source"]) and len(ev)>len(prev): _reject()
            self._db.execute("""INSERT INTO traces VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE
                 SET end_ms=excluded.end_ms,events=excluded.events""",
                (t["id"],t["label"],ev[0]["at_ms"],ev[-1]["at_ms"],_packed(ev)))
        self._db.execute("""DELETE FROM traces WHERE id IN
              (SELECT id FROM traces ORDER BY end_ms DESC,id DESC LIMIT -1 OFFSET ?)""",(MAX_TRACES,))
        self._db.execute("DELETE FROM alert_state WHERE state='recovered' AND updated_at<?",(now-86400,))
        latest=self._db.execute("SELECT COALESCE(MAX(at),0) FROM resource_buckets").fetchone()[0]
        first=max(now//RESOURCE_BUCKET*RESOURCE_BUCKET,latest)-(RESOURCE_BUCKETS-1)*RESOURCE_BUCKET
        self._db.execute("DELETE FROM resource_buckets WHERE at<?",(first,))

    def _update_resource(self,node):
        values=[]
        for metric in METRICS:
            v=node[metric]
            values.extend((0.0 if v is None else v,0 if v is None else 1))
        at=node["last_seen"]//RESOURCE_BUCKET*RESOURCE_BUCKET
        self._db.execute("""INSERT INTO resource_buckets VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(node,at) DO UPDATE SET
            cpu_sum=resource_buckets.cpu_sum+excluded.cpu_sum,cpu_count=resource_buckets.cpu_count+excluded.cpu_count,
            memory_sum=resource_buckets.memory_sum+excluded.memory_sum,memory_count=resource_buckets.memory_count+excluded.memory_count,
            disk_sum=resource_buckets.disk_sum+excluded.disk_sum,disk_count=resource_buckets.disk_count+excluded.disk_count""",
            (node["id"],at,*values))

    def _update_alerts(self,node,old):
        stamp=node["last_seen"]
        for metric in METRICS:
            value=node[metric]
            prev=self._db.execute("SELECT * FROM alert_state WHERE node=? AND metric=?",(node["id"],metric)).fetchone()
            # Missing metric never clears active alert or contributes evidence.
            if prev and prev["state"]=="active":
                self._db.execute("UPDATE alert_state SET value=?,updated_at=? WHERE node=? AND metric=?",
                                 (value,stamp,node["id"],metric))
            if value is None:
                candidate=None
            elif value>=95: candidate="critical"
            elif value>=80: candidate="warning"
            elif value<75 and prev and prev["state"]=="active": candidate="recovered"
            else: candidate=None
            # Equal active level & hysteresis band sustain current state;
            # a contradictory or absent sample resets candidate evidence.
            same=(prev is not None and prev["state"]=="active" and candidate==prev["severity"])
            if candidate is None or same:
                self._db.execute("DELETE FROM alert_evidence WHERE node=? AND metric=?",(node["id"],metric))
                continue
            evidence=self._db.execute("SELECT * FROM alert_evidence WHERE node=? AND metric=?",(node["id"],metric)).fetchone()
            count=1
            actual_candidate=candidate
            if evidence and 0<stamp-evidence["last_seen"]<=OFFLINE_SECONDS:
                if evidence["candidate"]==candidate:
                    count=evidence["observations"]+1
                elif (prev is None or prev["state"]!="active") and candidate in ("warning","critical") and evidence["candidate"] in ("warning","critical"):
                    # Both elevated samples support WARNING even if severity differs;
                    # critical still requires two consecutive critical observations.
                    count=evidence["observations"]+1
                    candidate="warning"
            if count<ALERT_CONSECUTIVE:
                self._db.execute("""INSERT INTO alert_evidence VALUES(?,?,?,?,?) ON CONFLICT(node,metric) DO UPDATE
                    SET candidate=excluded.candidate,observations=excluded.observations,last_seen=excluded.last_seen""",
                    (node["id"],metric,candidate,count,stamp))
                continue
            state="recovered" if candidate=="recovered" else "active"
            severity=prev["severity"] if state=="recovered" else candidate
            self._db.execute("""INSERT INTO alert_state VALUES(?,?,?,?,?,?) ON CONFLICT(node,metric) DO UPDATE
                 SET severity=excluded.severity,state=excluded.state,value=excluded.value,updated_at=excluded.updated_at""",
                 (node["id"],metric,severity,state,value,stamp))
            self._db.execute("DELETE FROM alert_evidence WHERE node=? AND metric=?",(node["id"],metric))
            if candidate=="warning" and actual_candidate=="critical":
                self._db.execute("INSERT INTO alert_evidence VALUES(?,?,?,?,?)",(node["id"],metric,"critical",1,stamp))
        if old and node["last_seen"]-old["last_seen"]>OFFLINE_SECONDS:
            self._db.execute("""INSERT INTO alert_state VALUES(?, 'missing','warning','recovered',NULL,?)
                ON CONFLICT(node,metric) DO UPDATE SET severity='warning',state='recovered',value=NULL,updated_at=excluded.updated_at""",
                (node["id"],node["last_seen"]))

    def seed_demo(self):
        now=int(time.time())
        with self._lock,self._db:
            if self._mode()=="demo": return {"ok":True,"mode":"demo"}
            if self._db.execute("SELECT count(*) FROM nodes").fetchone()[0]:
                raise ValueError("live store already contains metadata")
            self._db.execute("UPDATE meta SET value='demo' WHERE key='mode'")
            nodes,edges,traces=_normalise(_demo(now),now)
            previous=[{**n,"last_seen":n["last_seen"]-30} for n in nodes]
            self._apply(previous,[],[],now)
            self._apply(nodes,edges,traces,now)
            # Explicit synthetic history, not fabricated live data or extrapolated from snapshots.
            for n in nodes:
                for i in range(1,28):
                    stamp=now-i*21600
                    self._update_resource({**n,"last_seen":stamp,
                      **{m:None if n[m] is None else max(0,min(100,n[m]+((i*7+j*3)%19)-9))
                         for j,m in enumerate(METRICS)}})
        return {"ok":True,"mode":"demo"}

    def snapshot(self):
        now=int(time.time())
        with self._lock:
            # Acquire one SQLite read snapshot even if a second process writes.
            self._db.execute("BEGIN")
            try:
                mode=self._mode()
                nodes=[dict(n) for n in self._db.execute("SELECT * FROM nodes ORDER BY id")]
                edges=[dict(e) for e in self._db.execute("SELECT * FROM edges ORDER BY id")]
                # Freeze demo's timeline at its original synthetic clock.
                if mode=="demo" and nodes:
                    now=max(n["last_seen"] for n in nodes)
                rows=list(self._db.execute("SELECT id,label,events FROM traces WHERE end_ms>=? ORDER BY end_ms DESC,id",
                    ((now-WINDOW)*1000,)))
                resource=list(self._db.execute("SELECT * FROM resource_buckets WHERE at>=? ORDER BY node,at",
                    (now//RESOURCE_BUCKET*RESOURCE_BUCKET-(RESOURCE_BUCKETS-1)*RESOURCE_BUCKET,)))
                alerts=[dict(a) for a in self._db.execute("""SELECT node,metric,severity,state,value FROM alert_state
                    WHERE (state='active' OR updated_at>=?) ORDER BY node,metric""",(now-86400,))]
            finally: self._db.rollback()
        for n in nodes:
            n["online"]=now-n["last_seen"]<=OFFLINE_SECONDS
            if not n["online"]:
                alerts=[a for a in alerts if not (a["node"]==n["id"] and a["metric"]=="missing")]
                alerts.append({"node":n["id"],"metric":"missing","severity":"warning","state":"active","value":None})
        alltraces=[{"id":r["id"],"label":r["label"],"events":json.loads(r["events"])} for r in rows]
        return {"mode":mode,"nodes":nodes,"edges":edges,"traces":alltraces[:100],
                "alerts":sorted(alerts,key=lambda a:(a["node"],a["metric"])),
                "trends":{"24h":_trend(alltraces,now,3600,24),"7d":_trend(alltraces,now,86400,7)},
                "resource_history":{"24h":_resources(resource,nodes,now,3600,24),
                                    "7d":_resources(resource,nodes,now,86400,7)},"checks":[]}

def _trend(traces,now,width,count):
    base=now//width*width
    buckets={base-i*width:{"at":base-i*width,"requests":None,"completed":None,"failed":None,
                           "p95_ms":None,"_duration":[]} for i in range(count)}
    for trace in traces:
        events=trace["events"]
        stamp=events[0]["at_ms"]//1000
        b=buckets.get(stamp//width*width)
        if b is None: continue
        if b["requests"] is None:
            b.update(requests=0,completed=0,failed=0)
        b["requests"]+=1
        terminal=_terminal(events[-1],events[0]["source"])
        if terminal:
            b[terminal]+=1
            b["_duration"].append(events[-1]["at_ms"]-events[0]["at_ms"])
    for b in buckets.values():
        times=sorted(b.pop("_duration"))
        if times: b["p95_ms"]=times[max(0,math.ceil(.95*len(times))-1)]
    return [buckets[k] for k in sorted(buckets)]

def _resources(rows,nodes,now,width,count):
    base=now//width*width
    result={}
    for n in nodes:
        result[n["id"]]={base-i*width:{"at":base-i*width,**{m+"_count":0 for m in METRICS},
                                       **{m+"_sum":0.0 for m in METRICS}} for i in range(count)}
    for r in rows:
        bins=result.get(r["node"])
        if bins is None: continue
        b=bins.get(r["at"]//width*width)
        if b is None: continue
        for metric in METRICS:
            for suffix in ("_sum","_count"): b[metric+suffix]+=r[metric+suffix]
    out={}
    for id,bins in result.items():
        data=[]
        for at in sorted(bins):
            b=bins[at]
            for metric in METRICS:
                total=b.pop(metric+"_sum")
                n=b[metric+"_count"]
                b[metric]=round(total/n,3) if n else None
            data.append(b)
        out[id]=data
    return out

def _demo(now):
    def node(id,label,kind,cpu,memory,disk,age=0):
        return dict(id=id,label=label,kind=kind,cpu=cpu,memory=memory,disk=disk,last_seen=now-age)
    nodes=[node("n-device","Demo device","client",None,None,None,3),
           node("n-gate","Demo gateway","gateway",26,43,19,1),
           node("n-app","Demo application","service",44,67,38),
           node("n-work","Demo worker","worker",91,73,54,2),
           node("n-store","Demo storage","storage",12,35,63,140)]
    edges=[dict(id="e-"+str(i+1),source=a,target=b,type=k) for i,(a,b,k) in enumerate([
        ("n-device","n-gate","tls"),("n-gate","n-app","http"),("n-app","n-work","queue"),
        ("n-work","n-store","storage"),("n-app","n-gate","http"),("n-gate","n-device","tls")])]
    traces=[]
    for i,age in enumerate((5,3605,7205,11000,86420,180000,259300,345800,432100,519000)):
        t=(now-age)*1000; failed=i in (3,7)
        seq=[("n-device","n-gate","request",0,"pending",128),
             ("n-gate","n-app","request",45,"ok",128),
             ("n-app","n-work","queue",95,"pending",90),
             ("n-work","n-work","processing",200,"ok",None),
             ("n-work","n-app","response",315 if not failed else 380,"pending",256),
             ("n-app","n-gate","response",360 if not failed else 425,"pending",256),
             ("n-gate","n-device","failure" if failed else "response",410 if not failed else 480,"failed" if failed else "ok",320)]
        traces.append({"id":"tr-demo"+str(i),"label":"Demo request "+str(i+1),
            "events":[dict(source=a,target=b,type=k,at_ms=t+d,status=s,bytes=n) for a,b,k,d,s,n in seq]})
    return {"v":1,"nodes":nodes,"edges":edges,"traces":traces}
