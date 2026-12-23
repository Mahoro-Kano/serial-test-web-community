import concurrent.futures
import http.client
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
import tempfile
import threading
import unittest

from serialweb.server import MonitorServer, prepare_state, MAX_REPORT

VIEW = "ViewTest_" + "0123456789abcdef" * 2
INGEST = "IngestTest_" + "FEDCBA9876543210" * 2

class FakeStore:
    def __init__(self):
        self.reports = []
        self.healthy = True
    def snapshot(self):
        return {"mode":"live","nodes":[],"edges":[],"traces":[],"alerts":[],"trends":[],"checks":[]}
    def ingest(self, value):
        if value != {"v":1}:
            raise ValueError("PRIVATE")
        self.reports.append(value)
        return {"ok":True}
    def health(self):
        return self.healthy

class StateTests(unittest.TestCase):
    def test_isolation_and_private_tokens(self):
        with tempfile.TemporaryDirectory() as temp:
            state, tokens, files = prepare_state(Path(temp)/"demo", "demo", {})
            self.assertEqual(state.stat().st_mode & 0o777,0o700)
            self.assertNotEqual(tokens["view"],tokens["ingest"])
            self.assertEqual(len(files),2)
            for kind,path in files:
                self.assertEqual(path.stat().st_mode&0o777,0o600)
                self.assertEqual(path.read_text().strip(),tokens[kind])
            self.assertEqual(prepare_state(state,"demo",{})[1],tokens)
            with self.assertRaises(ValueError):
                prepare_state(state,"live",{})
            separate, other, _ = prepare_state(Path(temp)/"live", "live", {})
            self.assertNotEqual(other,tokens)
    def test_refuses_weak_equal_public_and_symlink(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            with self.assertRaises(ValueError):
                prepare_state(root/"weak","demo",{"SERIAL_VIEW_TOKEN":"weak"})
            with self.assertRaises(ValueError):
                prepare_state(root/"equal","live",{"SERIAL_VIEW_TOKEN":VIEW,"SERIAL_INGEST_TOKEN":VIEW})
            public=root/"public";public.mkdir(mode=0o755);public.chmod(0o755)
            with self.assertRaises(ValueError):
                prepare_state(public,"live",{})
            linked=root/"link";linked.symlink_to(public)
            with self.assertRaises(ValueError):
                prepare_state(linked,"live",{})
            bad,tokens,files=prepare_state(root/"bad","live",{})
            (bad/"view-token").unlink();(bad/"view-token").symlink_to(bad/"mode")
            with self.assertRaises(OSError):
                prepare_state(bad,"live",{})

class ServerTests(unittest.TestCase):
    mode="live"
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        web=Path(self.tmp.name)
        (web/"index.html").write_text("<html>example</html>")
        (web/"app.js").write_text("console.log('ok')")
        (web/"style.css").write_text("body{}")
        (web/"topology.js").write_text("'use strict';")
        (web/"topology.css").write_text(".edge{}")
        (web/"sensitive.txt").write_text("PRIVATE")
        self.store=FakeStore()
        self.server=MonitorServer(("127.0.0.1",0),self.store,VIEW,INGEST,self.mode,web)
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={"poll_interval":0.02},daemon=True);self.thread.start()
        self.addCleanup(self.stop)
    def stop(self):
        self.server.shutdown();self.server.server_close();self.thread.join(2)
    def request(self,method,path,token=None,body=None,headers=None):
        conn=http.client.HTTPConnection("127.0.0.1",self.server.server_port,timeout=3)
        h=dict(headers or {})
        if token is not None:h["Authorization"]="Bearer "+token
        if body is not None and "Content-Type" not in h:h["Content-Type"]="application/json"
        try:
            conn.request(method,path,body,h);r=conn.getresponse()
            data=r.read()
            return r.status,dict(r.getheaders()),data
        finally:conn.close()
    def api(self,*args,**kwargs):
        status,headers,data=self.request(*args,**kwargs)
        return status,json.loads(data)
    def test_static_and_private_files(self):
        for path in ("/","/index.html","/app.js","/style.css","/topology.js","/topology.css"):
            status,headers,data=self.request("GET",path)
            self.assertEqual(status,200)
            self.assertIn("frame-ancestors 'none'",headers["Content-Security-Policy"])
            self.assertEqual(headers["Cache-Control"],"no-store")
        for path in ("/sensitive.txt","/../sensitive.txt","/%2esensitive.txt","/index.html?token=PRIVATE"):
            status,headers,data=self.request("GET",path)
            self.assertEqual(status,404);self.assertNotIn(b"PRIVATE",data)
        status,headers,data=self.request("HEAD","/index.html")
        self.assertEqual(status,200);self.assertEqual(data,b"")
    def test_auth_separation(self):
        self.assertEqual(self.api("GET","/api/snapshot")[0],401)
        self.assertEqual(self.api("GET","/api/snapshot",INGEST)[0],401)
        self.assertEqual(self.api("GET","/api/snapshot?token="+VIEW)[0],404)
        self.assertEqual(self.api("GET","/api/snapshot",VIEW)[1]["mode"],self.mode)
        self.assertEqual(self.api("POST","/api/report",VIEW,b'{"v":1}')[0],401)
        self.assertEqual(self.api("POST","/api/checks/run",INGEST,b'{"check":"storage"}')[0],401)
    def test_strict_ingest_and_origins(self):
        if self.mode=="demo":self.skipTest("live report test")
        url="/api/report"
        status,body=self.api("POST",url,INGEST,b'{"v":1}')
        self.assertEqual(status,200);self.assertEqual(self.store.reports,[{"v":1}])
        self.assertEqual(self.api("POST",url,INGEST,b'{"v":1}',{"Origin":"http://evil.invalid"})[0],403)
        self.assertEqual(self.api("POST",url,INGEST,b'{"v":1}',{"Sec-Fetch-Site":"cross-site"})[0],403)
        own="http://127.0.0.1:"+str(self.server.server_port)
        self.assertEqual(self.api("POST",url,INGEST,b'{"v":1}',{"Origin":own,"Sec-Fetch-Site":"same-origin"})[0],200)
        for malformed in (b'{"v":1,"v":1}',b'{"v":NaN}',b'[1]',b'{"v":2}',b'{"v":1}x'):
            status,body=self.api("POST",url,INGEST,malformed)
            self.assertEqual(status,400);self.assertNotIn("PRIVATE",str(body))
        self.assertEqual(self.api("POST",url,INGEST,b'{"v":1}',{"Content-Type":"text/plain"})[0],415)
        self.assertEqual(self.api("POST",url,INGEST,b"x"*(MAX_REPORT+1))[0],413)
        self.assertEqual(len(self.store.reports),2)
    def test_fixed_nonintrusive_checks(self):
        url="/api/checks/run"
        for forbidden in (b'{"check":"https://evil.invalid"}',b'{"check":"storage","url":"http://evil.invalid"}',b'{"check":[]}',b'{"check":{}}',b'{"check":null}',b'{"check":true}',b'{"check":"exec"}'):
            self.assertEqual(self.api("POST",url,VIEW,forbidden)[0],400)
        status,body=self.api("POST",url,VIEW,b'{"check":"storage"}')
        self.assertEqual(status,200);self.assertEqual(body["status"],"pass")
        self.assertEqual(body["scope"],"local_read_only")
        self.assertEqual(self.api("POST",url,VIEW,b'{"check":"storage"}')[0],429)
        self.assertEqual(self.api("POST",url,VIEW,b'{"check":"monitor"}')[0],200)
        snap=self.api("GET","/api/snapshot",VIEW)[1]
        self.assertEqual({row["check"] for row in snap["checks"]},{"monitor","storage"})
    def test_concurrent_check_limit(self):
        with concurrent.futures.ThreadPoolExecutor(6) as pool:
            statuses=list(pool.map(lambda _:self.api("POST","/api/checks/run",VIEW,b'{"check":"storage"}')[0],range(6)))
        self.assertEqual(statuses.count(200),1)
        self.assertEqual(statuses.count(429),5)
    def test_no_echo_errors_and_no_cors(self):
        status,headers,data=self.request("OPTIONS","/api/report",INGEST)
        self.assertEqual(status,501);self.assertNotIn("Access-Control-Allow-Origin",headers)
        status,headers,data=self.request("GET","/api/snapshot",VIEW,headers={"Origin":"https://evil.invalid"})
        self.assertEqual(status,403)
        self.assertNotIn(VIEW.encode(),data)

class DemoTests(ServerTests):
    mode="demo"
    def test_demo_cannot_ingest(self):
        self.assertEqual(self.api("POST","/api/report",INGEST,b'{"v":1}')[0],409)
        self.assertEqual(self.store.reports,[])

class RealCLI(unittest.TestCase):
    def test_real_demo_launch_and_live_mode(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for mode in ("demo","live"):
                state=root/mode
                with socket.socket() as ss:
                    ss.bind(("127.0.0.1",0));port=ss.getsockname()[1]
                cmd=[sys.executable,"-B","-m","serialweb","--port",str(port),"--state-dir",str(state)]
                if mode=="demo":cmd.append("--demo")
                env=dict(os.environ)
                for name in ("SERIAL_VIEW_TOKEN","SERIAL_INGEST_TOKEN"):env.pop(name,None)
                p=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env)
                try:
                    def send(method,path,token=None,payload=None):
                        conn=http.client.HTTPConnection("127.0.0.1",port,timeout=.5)
                        headers={}
                        if token:headers["Authorization"]="Bearer "+token
                        if payload:headers["Content-Type"]="application/json"
                        try:
                            conn.request(method,path,payload,headers);r=conn.getresponse()
                            return r.status,r.read()
                        finally:conn.close()
                    for _ in range(60):
                        if p.poll() is not None:self.fail("CLI failed to start")
                        try:
                            if send("GET","/")[0]==200:break
                        except OSError:pass
                        time.sleep(.05)
                    else:self.fail("CLI not reachable")
                    view=(state/"view-token").read_text().strip()
                    ingest=(state/"ingest-token").read_text().strip()
                    code,data=send("GET","/api/snapshot",view)
                    self.assertEqual(code,200);snap=json.loads(data);self.assertEqual(snap["mode"],mode)
                    self.assertEqual(bool(snap["nodes"]),mode=="demo")
                    report=json.dumps({"v":1,"nodes":[{"id":"n-test","label":"Test node","kind":"service","cpu":5,"memory":20,"disk":30,"last_seen":int(time.time())}],"edges":[],"traces":[]})
                    status,data=send("POST","/api/report",ingest,report)
                    self.assertEqual(status,409 if mode=="demo" else 200)
                    if mode=="live":
                        self.assertEqual(json.loads(send("GET","/api/snapshot",view)[1])["nodes"][0]["id"],"n-test")
                finally:
                    p.terminate();out,err=p.communicate(timeout=5)
                    if "view" in locals():
                        self.assertNotIn(view.encode(),out+err)
                        self.assertNotIn(ingest.encode(),out+err)

if __name__=="__main__":unittest.main()
