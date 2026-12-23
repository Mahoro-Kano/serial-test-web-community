"""Emit one real local HTTP exchange as anonymous metadata. No external network."""
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import secrets
import threading
import time


def measure():
    events = []
    lock = threading.Lock()
    def event(a, b, kind, status):
        with lock:
            events.append({"source": a, "target": b, "type": kind,
                           "at_ms": time.time_ns() // 1_000_000,
                           "status": status, "bytes": None})

    class EmptyEndpoint(BaseHTTPRequestHandler):
        def do_GET(self):
            event("n-endpoint", "n-endpoint", "processing", "ok")
            self.send_response(204)
            self.end_headers()
        def log_message(self, *args):
            pass

    with HTTPServer(("127.0.0.1", 0), EmptyEndpoint) as service:
        service.timeout = 3
        worker = threading.Thread(target=service.handle_request, daemon=True)
        worker.start()
        conn = HTTPConnection("127.0.0.1", service.server_port, timeout=3)
        try:
            event("n-producer", "n-endpoint", "request", "pending")
            conn.request("GET", "/")
            with conn.getresponse() as response:
                response.read()
                if response.status != 204:
                    raise RuntimeError("Unexpected local HTTP status")
            event("n-endpoint", "n-producer", "response", "ok")
        finally:
            conn.close()
            worker.join(timeout=4)
    stamp = int(time.time())
    nodes = [{"id": i, "label": label, "kind": kind, "last_seen": stamp,
              "cpu": None, "memory": None, "disk": None}
             for i, label, kind in (("n-producer", "Sample producer", "client"),
                                    ("n-endpoint", "Sample endpoint", "service"))]
    return {"v": 1, "nodes": nodes, "edges": [{
        "id": "e-roundtrip", "source": "n-producer", "target": "n-endpoint", "type": "http"}],
        "traces": [{"id": "tr-" + secrets.token_hex(8), "label": "Local example round trip",
                    "events": events}]}


if __name__ == "__main__":
    print(json.dumps(measure(), separators=(",", ":"), allow_nan=False))
