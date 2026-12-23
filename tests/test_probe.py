import contextlib
import io
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import http.client
import json
import ssl
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from serialweb import probe
from serialweb.server import MonitorServer
from serialweb.store import Store

TOKEN="ProbeTest_"+"abcdef0123456789"*2
VIEW="ViewerTest_"+"9876543210fedcba"*2

class MetricsTests(unittest.TestCase):
    def test_linux_counter_math_and_memory(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"stat"
            p.write_text("cpu 100 10 20 100 10 0 0 0 5 0\ncpu0 private\n")
            first=probe.cpu_counters(p);self.assertEqual(first,(240,110))
            p.write_text("cpu 150 10 40 130 20 0 0 0 5 0\n")
            second=probe.cpu_counters(p)
            self.assertEqual(probe.cpu_percent(first,second),63.64)
            self.assertIsNone(probe.cpu_percent(second,first))
            self.assertIsNone(probe.cpu_percent(first,first))
            p.write_text("MemTotal: 1000 kB\nMemAvailable: 250 kB\n")
            self.assertEqual(probe.memory_percent(p),75)
            p.write_text("MemTotal: 1000 kB\nMemFree: 250 kB\n")
            self.assertIsNone(probe.memory_percent(p))
    def test_mac_null_not_load(self):
        data=probe.collect("n-local","Host A",platform="darwin")
        self.assertEqual(set(data),{"v","nodes","edges","traces"})
        host=data["nodes"][0]
        self.assertIsNone(host["cpu"]);self.assertIsNone(host["memory"])
        self.assertTrue(0<=host["disk"]<=100)
        self.assertEqual(host["kind"],"host")
        self.assertEqual(set(host),{"id","label","kind","cpu","memory","disk","last_seen"})
        self.assertIsNone(probe.disk_percent("/unavailable-fs-example"))
        for name in ("hostname.private","foo@example.com","/home/private"):
            with self.assertRaises(ValueError):
                probe.collect("n-local",name,platform="darwin")
    def test_linux_missing_is_null(self):
        with patch("serialweb.probe.cpu_counters",return_value=None),patch("serialweb.probe.memory_percent",return_value=None),patch("serialweb.probe.disk_percent",return_value=None):
            node=probe.collect("n-node","Host A",platform="linux")["nodes"][0]
        self.assertEqual([node[x] for x in ("cpu","memory","disk")],[None,None,None])

class SecurityTests(unittest.TestCase):
    def test_endpoint_validation(self):
        self.assertEqual(probe.endpoint("http://localhost:8765"),("http","127.0.0.1",8765))
        self.assertEqual(probe.endpoint("http://[::1]:8765/"),("http","::1",8765))
        self.assertEqual(probe.endpoint("https://example.invalid"),("https","example.invalid",443))
        for u in ("http://192.0.2.1","http://example.invalid","ftp://127.0.0.1",
                  "https://user:secret@example.invalid","http://localhost/api/report",
                  "https://example.invalid?","http://localhost/?secret=x","http://localhost#",
                  "http://localhost:0","http://localhost:99999"," http://localhost","https://example.invalid/#x"):
            with self.assertRaises(ValueError):probe.endpoint(u)
    def test_stdin_report_strictness(self):
        self.assertEqual(probe.stdin_report(io.BytesIO(b'{"v":1}')),{"v":1})
        for raw in (b'',b'[]',b'{"v":1,"v":2}',b'{"x":NaN}',b'{"x":Infinity}',b'x'*(256*1024+1)):
            with self.assertRaises(ValueError):probe.stdin_report(io.BytesIO(raw))
    def test_private_token_file(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"token";p.write_text(TOKEN);p.chmod(0o600)
            self.assertEqual(probe.load_token(p,{}),TOKEN)
            self.assertEqual(probe.load_token(None,{"SERIAL_INGEST_TOKEN":TOKEN}),TOKEN)
            p.chmod(0o644)
            with self.assertRaises(ValueError):probe.load_token(p,{})
            p.chmod(0o600);other=Path(d)/"link";other.symlink_to(p)
            with self.assertRaises(OSError):probe.load_token(other,{})
    def test_redirect_no_proxy_and_tls_context(self):
        # Local redirect only: the destination is a fake host, never contacted.
        seen=[]
        class Redirect(BaseHTTPRequestHandler):
            def do_POST(self):
                seen.append(self.path)
                self.send_response(302);self.send_header("Location","https://example.invalid/private");self.end_headers()
            def log_message(self,*a):pass
        srv=HTTPServer(("127.0.0.1",0),Redirect)
        t=threading.Thread(target=srv.serve_forever,kwargs={"poll_interval":0.02});t.start()
        try:
            with patch.dict(os.environ,{"HTTP_PROXY":"http://127.0.0.1:1","HTTPS_PROXY":"http://127.0.0.1:1","ALL_PROXY":"http://127.0.0.1:1"}):
                ok=probe.submit(("http","127.0.0.1",srv.server_port),TOKEN,{"v":1})
            self.assertFalse(ok);self.assertEqual(seen,["/api/report"])
        finally:srv.shutdown();srv.server_close();t.join(2)
        # Mock connection constructor only; prove default cert and hostname validation.
        with patch("serialweb.probe.http.client.HTTPSConnection") as fake:
            fake.return_value.request.side_effect=ssl.SSLError("private")
            self.assertFalse(probe.submit(("https","example.invalid",443),TOKEN,{"v":1}))
            context=fake.call_args.kwargs["context"]
            self.assertEqual(context.verify_mode,ssl.CERT_REQUIRED)
            self.assertTrue(context.check_hostname)
        with patch("serialweb.probe.http.client.HTTPConnection") as fake:
            self.assertFalse(probe.submit(("http","192.0.2.1",80),TOKEN,{"v":1}))
            fake.assert_not_called()

class IntegrationTests(unittest.TestCase):
    def test_actual_local_server_and_snapshot(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);db=Store(root/"monitor.sqlite3")
            srv=MonitorServer(("127.0.0.1",0),db,VIEW,TOKEN,"live")
            t=threading.Thread(target=srv.serve_forever,kwargs={"poll_interval":.02});t.start()
            try:
                with patch.dict(os.environ,{"SERIAL_INGEST_TOKEN":TOKEN}),contextlib.redirect_stdout(io.StringIO()) as stdout,contextlib.redirect_stderr(io.StringIO()) as stderr:
                    result=probe.main(["--url",f"http://127.0.0.1:{srv.server_port}","--node","n-generic","--label","Host A","--once"])
                self.assertEqual(result,0);self.assertNotIn(TOKEN,stdout.getvalue()+stderr.getvalue())
                metadata={"v":1,"nodes":[{"id":"n-stream","label":"Host B","kind":"host","cpu":None,"memory":None,"disk":None,"last_seen":int(time.time())}],"edges":[],"traces":[]}
                fake_in=io.TextIOWrapper(io.BytesIO(json.dumps(metadata).encode()))
                with patch.dict(os.environ,{"SERIAL_INGEST_TOKEN":TOKEN}),patch("sys.stdin",fake_in),contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
                    result=probe.main(["--url",f"http://127.0.0.1:{srv.server_port}","--report-stdin"])
                self.assertEqual(result,0)
                con=http.client.HTTPConnection("127.0.0.1",srv.server_port,timeout=2)
                try:
                    con.request("GET","/api/snapshot",headers={"Authorization":"Bearer "+VIEW})
                    r=con.getresponse();self.assertEqual(r.status,200);rows=json.loads(r.read())["nodes"]
                finally:con.close()
                self.assertEqual(len(rows),2)
                by_id={n["id"]:n for n in rows};node=by_id["n-generic"]
                self.assertEqual(node["kind"],"host")
                self.assertTrue(node["online"])
                self.assertTrue(0<=node["disk"]<=100)
                self.assertIn("n-stream",by_id)
                if os.name=="posix" and __import__("sys").platform=="darwin":
                    self.assertIsNone(node["cpu"]);self.assertIsNone(node["memory"])
            finally:srv.shutdown();srv.server_close();t.join(2);db.close()

if __name__=="__main__":unittest.main()
