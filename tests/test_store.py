import copy
import json
import math
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from serialweb.store import Store,MAX_TRACES,OFFLINE_SECONDS

NOW=1_800_000_000
def sample(t=NOW,load=20,trace="tr-abc"):
    return {"v":1,"nodes":[{"id":"n-a","label":"Generic device","kind":"client","cpu":None,"memory":None,"disk":None,"last_seen":t},
                            {"id":"n-b","label":"Generic service","kind":"service","cpu":load,"memory":55,"disk":40,"last_seen":t}],
            "edges":[{"id":"e-abc","source":"n-a","target":"n-b","type":"http"}],
            "traces":[{"id":trace,"label":"Generic request","events":[
                {"source":"n-a","target":"n-b","type":"request","at_ms":t*1000-100,"status":"pending","bytes":10},
                {"source":"n-b","target":"n-a","type":"response","at_ms":t*1000,"status":"ok","bytes":20}]}]}

class TestStore(unittest.TestCase):
    def setUp(self):
        self.clock=patch("serialweb.store.time.time",return_value=NOW);self.now=self.clock.start()
        self.s=Store(":memory:")
    def tearDown(self):
        self.s.close();self.clock.stop()
    def test_empty_no_metrics_invented(self):
        d=self.s.snapshot();self.assertEqual(d["mode"],"live");self.assertEqual(d["nodes"],[])
        self.assertTrue(all(x["requests"] is None and x["p95_ms"] is None for x in d["trends"]["24h"]))
    def test_demo_static_distinct(self):
        self.s.seed_demo();d=self.s.snapshot()
        self.assertEqual(d["mode"],"demo");self.assertEqual(len(d["nodes"]),5)
        self.assertGreater(len(d["traces"][0]["events"]),3)
        self.now.return_value=NOW+86400*30
        self.assertEqual(self.s.snapshot(),d)
        self.assertEqual(self.s.seed_demo()["mode"],"demo")
        with self.assertRaises(ValueError): self.s.ingest(sample())
    def test_basic_reopen_and_no_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"generic.sqlite";s=Store(path)
            self.assertEqual(s.ingest(sample())["accepted"],{"nodes":2,"edges":1,"traces":1})
            s.ingest(sample());d=s.snapshot();self.assertEqual(len(d["traces"]),1)
            counts=[b for b in d["trends"]["24h"] if b["requests"] is not None]
            self.assertEqual(len(counts),1);self.assertEqual(counts[0]["requests"],1)
            self.assertEqual(counts[0]["completed"],1);self.assertEqual(counts[0]["failed"],0)
            self.assertEqual(counts[0]["p95_ms"],100)
            self.assertIsNone(d["nodes"][0]["cpu"])
            with self.assertRaises(ValueError):s.seed_demo()
            s.close();s=Store(path);self.assertEqual(s.snapshot(),d);s.close()
    def test_strict_reject_and_transaction(self):
        for mutate in [
            lambda p:p["nodes"][0].update(ip="192.0.2.1"),
            lambda p:p["nodes"][0].update(label="user@example.com"),
            lambda p:p["nodes"][0].update(id="192.0.2.1"),
            lambda p:p["nodes"][0].update(cpu=float("nan")),
            lambda p:p["nodes"][0].update(cpu=True),
            lambda p:p["nodes"][0].update(cpu=101),
            lambda p:p["nodes"][0].update(last_seen=NOW+100),
            lambda p:p["nodes"][0].update(last_seen=NOW-86400*8),
            lambda p:p["edges"][0].update(target="n-missing"),
            lambda p:p["traces"][0]["events"][0].update(body="secret"),
            lambda p:p["traces"][0]["events"][0].update(bytes=-1),
            lambda p:p["traces"][0]["events"][0].update(status="secret"),
            lambda p:p["traces"][0]["events"][1].update(at_ms=NOW*1000-999),
            lambda p:p["traces"][0]["events"][0].update(type="response",status="ok"),
            lambda p:p["traces"][0]["events"][0].update(source="n-missing"),
            lambda p:p.update(v=True),
            lambda p:p.update(extra="secret"),
        ]:
            p=sample();mutate(p)
            with self.assertRaises(ValueError):self.s.ingest(p)
            self.assertEqual(self.s.snapshot()["nodes"],[])
        self.s.ingest(sample());base=self.s.snapshot()
        bad=sample(NOW+1);bad["nodes"][1]["cpu"]=99
        bad["edges"][0]["source"],bad["edges"][0]["target"]="n-b","n-a"
        self.now.return_value=NOW+1
        with self.assertRaises(ValueError):self.s.ingest(bad)
        self.assertEqual(self.s.snapshot(),base)
    def test_append_only(self):
        first=sample();first["traces"][0]["events"].pop()
        self.s.ingest(first);self.assertEqual(self.s.snapshot()["traces"][0]["events"],first["traces"][0]["events"])
        self.s.ingest(sample());self.assertEqual(len(self.s.snapshot()["traces"][0]["events"]),2)
        changed=sample();changed["traces"][0]["events"][0]["bytes"]=123
        with self.assertRaises(ValueError):self.s.ingest(changed)
        with self.assertRaises(ValueError):self.s.ingest(first)
    def test_sustained_alert_hysteresis_missing_and_recovery(self):
        self.s.ingest(sample(load=96))
        self.assertFalse(any(a["metric"]=="cpu" for a in self.s.snapshot()["alerts"]))
        # Duplicate does not count as a second reading.
        self.s.ingest(sample(load=96))
        self.assertFalse(any(a["metric"]=="cpu" for a in self.s.snapshot()["alerts"]))
        self.now.return_value=NOW+5; self.s.ingest(sample(NOW+5,load=97,trace="tr-second"))
        self.assertEqual(next(a for a in self.s.snapshot()["alerts"] if a["metric"]=="cpu")["severity"],"critical")
        self.now.return_value=NOW+10; self.s.ingest(sample(NOW+10,load=78,trace="tr-two"))
        self.assertEqual(next(a for a in self.s.snapshot()["alerts"] if a["metric"]=="cpu")["state"],"active")
        self.now.return_value=NOW+11;self.s.ingest(sample(NOW+11,load=None,trace="tr-three"))
        self.assertIsNone(next(a for a in self.s.snapshot()["alerts"] if a["metric"]=="cpu")["value"])
        self.now.return_value=NOW+OFFLINE_SECONDS+20
        self.assertTrue(all(not n["online"] for n in self.s.snapshot()["nodes"]))
        self.assertEqual(sum(a["metric"]=="missing" and a["state"]=="active" for a in self.s.snapshot()["alerts"]),2)
        self.s.ingest(sample(NOW+OFFLINE_SECONDS+20,load=50,trace="tr-four"))
        self.assertEqual(next(a for a in self.s.snapshot()["alerts"] if a["metric"]=="cpu")["state"],"active")
        self.now.return_value=NOW+OFFLINE_SECONDS+25
        self.s.ingest(sample(NOW+OFFLINE_SECONDS+25,load=53,trace="tr-five"))
        self.assertEqual(next(a for a in self.s.snapshot()["alerts"] if a["metric"]=="cpu")["state"],"recovered")
        self.assertTrue(all(n["online"] for n in self.s.snapshot()["nodes"]))
        self.assertEqual(sum(a["metric"]=="missing" and a["state"]=="recovered" for a in self.s.snapshot()["alerts"]),2)
    def test_elevated_threshold_mixed_and_stale(self):
        self.s.ingest(sample(load=82))
        self.now.return_value=NOW+100; self.s.ingest(sample(NOW+100,load=96,trace="tr-stale"))
        self.assertFalse(any(a["metric"]=="cpu" for a in self.s.snapshot()["alerts"]))
        self.now.return_value=NOW+105; self.s.ingest(sample(NOW+105,load=85,trace="tr-mixed"))
        self.assertEqual(next(a for a in self.s.snapshot()["alerts"] if a["metric"]=="cpu")["severity"],"warning")
        self.now.return_value=NOW+110; self.s.ingest(sample(NOW+110,load=96,trace="tr-up1"))
        self.assertEqual(next(a for a in self.s.snapshot()["alerts"] if a["metric"]=="cpu")["severity"],"warning")
        self.now.return_value=NOW+115; self.s.ingest(sample(NOW+115,load=99,trace="tr-up2"))
        self.assertEqual(next(a for a in self.s.snapshot()["alerts"] if a["metric"]=="cpu")["severity"],"critical")
    def test_resource_weighted_mean_and_null_gaps(self):
        base=NOW//3600*3600
        self.now.return_value=base+50
        self.s.ingest(sample(base+30,load=10,trace="tr-r1"))
        self.s.ingest(sample(base+30,load=10,trace="tr-r1")) # no duplicate weight
        self.now.return_value=base+60
        self.s.ingest(sample(base+60,load=30,trace="tr-r2"))
        self.now.return_value=base+1000
        self.s.ingest(sample(base+1000,load=90,trace="tr-r3"))
        self.now.return_value=base+1001
        self.s.ingest(sample(base+1001,load=None,trace="tr-r4"))
        r=self.s.snapshot()["resource_history"]
        observed=r["24h"]["n-b"][-1]
        self.assertEqual(observed["cpu_count"],3)
        self.assertEqual(observed["cpu"],round((10+30+90)/3,3))
        self.assertEqual(observed["memory_count"],4)
        self.assertIsNone(r["24h"]["n-b"][-2]["cpu"])
        self.assertIsNone(r["24h"]["n-a"][-1]["cpu"])
        self.assertEqual(r["24h"]["n-a"][-1]["cpu_count"],0)
        self.assertEqual(r["7d"]["n-b"][-1]["cpu_count"],3)
        self.assertEqual(r["7d"]["n-b"][-1]["cpu"],observed["cpu"])
        # Old aggregate is hidden and purged on subsequent ingest.
        self.now.return_value=base+7*86400+3600
        self.assertTrue(all(b["cpu"] is None for b in self.s.snapshot()["resource_history"]["24h"]["n-b"]))
        self.s.ingest(sample(base+7*86400+3600,load=15,trace="tr-r5"))
        self.assertEqual(self.s.snapshot()["resource_history"]["24h"]["n-b"][-1]["cpu_count"],1)
    def test_concurrent_same_report(self):
        errs=[]
        def proc():
            try:self.s.ingest(sample());self.s.snapshot()
            except Exception as e:errs.append(e)
        threads=[threading.Thread(target=proc) for _ in range(12)]
        for t in threads:t.start()
        for t in threads:t.join()
        self.assertEqual(errs,[]);self.assertEqual(len(self.s.snapshot()["nodes"]),2);self.assertEqual(len(self.s.snapshot()["traces"]),1)
    def test_bound_and_purge(self):
        with patch("serialweb.store.MAX_TRACES",3):
            for i in range(5):self.s.ingest(sample(trace="tr-"+str(i)))
            self.assertEqual(len(self.s.snapshot()["traces"]),3)
        self.now.return_value=NOW+7*86400+10
        self.assertEqual(self.s.snapshot()["traces"],[])
        p=sample(NOW+7*86400+10,trace="tr-fresh");self.s.ingest(p)
        self.assertEqual(len(self.s.snapshot()["traces"]),1)
    def test_invalid_packet_no_sensitive_error(self):
        p=sample();p["auth"]="private-credential"
        with self.assertRaisesRegex(ValueError,"^invalid monitoring metadata$"):self.s.ingest(p)

if __name__=="__main__":unittest.main()
