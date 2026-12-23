"""Self-hosted HTTP entry point using only the Python standard library.

No external probes, shell commands, user-selected URLs, or third-party content.
Use a trusted HTTPS reverse proxy for untrusted networks; default is loopback.
"""
from __future__ import annotations

import argparse
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import logging
import os
from pathlib import Path
import re
import secrets
import socket
import stat
import threading
import time
from urllib.parse import urlsplit

LOG = logging.getLogger("serialweb")
MAX_REPORT = 256 * 1024
MAX_CHECK = 1024
TOKEN_RE = re.compile(r"[A-Za-z0-9._~-]{32,256}\Z")
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/topology.js": ("topology.js", "text/javascript; charset=utf-8"),
    "/topology.css": ("topology.css", "text/css; charset=utf-8"),
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
}
WEB_ROOT = Path(__file__).resolve().parent.parent / "web"
CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data:; connect-src 'self'; font-src 'self'; object-src 'none'; "
       "base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
CHECK_NAMES = ("monitor", "storage")
CHECK_INTERVAL = 2.0


def _validate_token(value):
    if not isinstance(value, str) or not TOKEN_RE.fullmatch(value) or len(set(value)) < 12:
        raise ValueError("Each access token must contain 32–256 safe ASCII characters with sufficient variety.")
    return value


def _private_dir(path):
    path = Path(path).expanduser().absolute()
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    s = path.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_mode & 0o077:
        raise ValueError("State directory must be a private non-symlink directory (chmod 700).")
    return path


def _read_private(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as fp:
        s = os.fstat(fp.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_mode & 0o077:
            raise ValueError("State marker and token files must be regular, private files (chmod 600).")
        data = fp.read(1025)
    if len(data) > 1024:
        raise ValueError("Private configuration file is oversized.")
    return data.decode("ascii").strip()


def _create_private(path, text):
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        return _read_private(path)
    with os.fdopen(fd, "w", encoding="ascii") as fp:
        fp.write(text + "\n")
        fp.flush()
        os.fsync(fp.fileno())
    return text


def prepare_state(path, mode, environ=None):
    """Create independent state and local token files; never print their contents."""
    env = os.environ if environ is None else environ
    state = _private_dir(path)
    marker = state / "mode"
    if _create_private(marker, mode) != mode:
        raise ValueError("State directory belongs to a different mode. Choose another directory.")
    tokens = {}
    local_files = []
    for kind in ("view", "ingest"):
        supplied = env.get("SERIAL_" + kind.upper() + "_TOKEN")
        if supplied is not None:
            tokens[kind] = _validate_token(supplied)
        else:
            file = state / (kind + "-token")
            tokens[kind] = _validate_token(_create_private(file, secrets.token_urlsafe(36)))
            local_files.append((kind, file))
    if hmac.compare_digest(tokens["view"], tokens["ingest"]):
        raise ValueError("View and ingest tokens must be different.")
    return state, tokens, local_files


def _is_loopback(host):
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _strict_json(data):
    def pairs(entries):
        d = {}
        for k, v in entries:
            if k in d:
                raise ValueError("duplicate JSON keys")
            d[k] = v
        return d
    def reject_constant(_):
        raise ValueError("nonfinite JSON")
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=pairs, parse_constant=reject_constant)
    except (UnicodeError, ValueError, RecursionError):
        raise ValueError("invalid JSON") from None


class MonitorServer(ThreadingHTTPServer):
    """HTTP server with at most 24 concurrent handlers and a bounded socket timeout."""
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 32

    def __init__(self, addr, store, view_token, ingest_token, mode, web_root=WEB_ROOT):
        self.store, self.mode = store, mode
        self.view_token = _validate_token(view_token)
        self.ingest_token = _validate_token(ingest_token)
        if hmac.compare_digest(self.view_token, self.ingest_token):
            raise ValueError("View and ingest tokens must differ.")
        self.web_root = Path(web_root).resolve()
        self.check_lock = threading.Lock()
        self.checks = {}
        self.check_times = {}
        self.slots = threading.BoundedSemaphore(24)
        super().__init__(addr, Handler)

    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(8)
        return sock, address

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def handle_error(self, request, client_address):
        LOG.warning("HTTP handler interrupted")  # never raw peer/header/path/error

    def run_check(self, name):
        with self.check_lock:
            now = time.monotonic()
            if now - self.check_times.get(name, -1e10) < CHECK_INTERVAL:
                return None
            self.check_times[name] = now
        start = time.monotonic()
        try:
            if name == "monitor":
                ok = True  # local process handled this authenticated request
            else:
                # Store.snapshot is a local read only transaction. No caller URL/task code.
                healthy = getattr(self.store, "health", None)
                ok = bool(healthy()) if callable(healthy) else isinstance(self.store.snapshot(), dict)
            result = "pass" if ok else "fail"
        except Exception:
            result = "unavailable"
        row = {"check": name, "status": result, "observed_at": int(time.time()),
               "duration_ms": round((time.monotonic() - start) * 1000),
               "scope": "local_read_only"}
        with self.check_lock:
            self.checks[name] = row
        return row

    def snapshot(self):
        data = dict(self.store.snapshot())
        data["mode"] = self.mode
        with self.check_lock:
            data["checks"] = [dict(self.checks[k]) for k in CHECK_NAMES if k in self.checks]
        return data


class Handler(BaseHTTPRequestHandler):
    # Connection close prevents malformed or oversized request bodies from being
    # parsed as a following pipelined request.
    protocol_version = "HTTP/1.0"
    server_version = "SerialTestWeb"
    sys_version = ""

    def log_message(self, fmt, *args):
        pass

    def log_error(self, fmt, *args):
        pass

    def log_request(self, code="-", size="-"):
        pass

    def _send(self, status, body, content_type, head=False):
        self.close_connection = True
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Connection", "close")
        if status == 401:
            self.send_header("WWW-Authenticate", 'Bearer realm="serialweb"')
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def _json(self, status, value, head=False):
        self._send(status, json.dumps(value, ensure_ascii=False, allow_nan=False,
                                      separators=(",", ":")).encode("utf-8"),
                   "application/json; charset=utf-8", head)

    def _error(self, status, code, head=False):
        self._json(status, {"ok": False, "error": code}, head)

    def send_error(self, code, message=None, explain=None):
        # BaseHTTP parser errors/method names may contain user-controlled strings.
        try:
            self._error(code, "bad_request" if code == 400 else "not_supported")
        except (OSError, AttributeError):
            pass

    def _authenticated(self, expected):
        headers = self.headers.get_all("Authorization") or []
        if len(headers) != 1:
            return False
        match = re.fullmatch(r"Bearer ([A-Za-z0-9._~-]{32,256})", headers[0], flags=re.I)
        return bool(match and hmac.compare_digest(match.group(1), expected))

    def _same_origin(self):
        origin = self.headers.get_all("Origin") or []
        fetch = self.headers.get_all("Sec-Fetch-Site") or []
        if len(fetch) > 1 or (fetch and fetch[0].lower() not in ("same-origin", "none")):
            return False
        if not origin:
            return True  # native clients don't emit Origin
        hosts = self.headers.get_all("Host") or []
        if len(origin) != 1 or len(hosts) != 1:
            return False
        try:
            o = urlsplit(origin[0])
            return (o.scheme in ("http", "https") and o.netloc.lower() == hosts[0].lower()
                    and not o.path and not o.query and not o.fragment and o.username is None)
        except ValueError:
            return False

    def _body(self, limit):
        lengths = self.headers.get_all("Content-Length") or []
        ctype = self.headers.get_all("Content-Type") or []
        if self.headers.get("Transfer-Encoding") is not None or len(lengths) != 1:
            self._error(400, "invalid_content_length")
            return None
        if len(ctype) != 1 or ctype[0].split(";", 1)[0].strip().lower() != "application/json":
            self._error(415, "json_required")
            return None
        if not re.fullmatch(r"[0-9]{1,9}", lengths[0]):
            self._error(400, "invalid_content_length")
            return None
        size = int(lengths[0])
        if size > limit:
            self._error(413, "payload_too_large")
            return None
        if size <= 0:
            self._error(400, "invalid_json")
            return None
        try:
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise ValueError("short body")
            body = _strict_json(raw)
            if not isinstance(body, dict):
                raise ValueError("object required")
            return body
        except (OSError, ValueError):
            self._error(400, "invalid_json")
            return None

    def do_HEAD(self):
        self._get(True)

    def do_GET(self):
        self._get()

    def _get(self, head=False):
        # Exact paths only: no query tokens, traversals, arbitrary files or redirects.
        if self.path == "/api/snapshot":
            if not self._same_origin():
                return self._error(403, "origin_denied", head)
            if not self._authenticated(self.server.view_token):
                return self._error(401, "authentication_required", head)
            try:
                return self._json(200, self.server.snapshot(), head)
            except Exception:
                return self._error(503, "snapshot_unavailable", head)
        asset = ASSETS.get(self.path)
        if asset is None:
            return self._error(404, "not_found", head)
        file = self.server.web_root / asset[0]
        try:
            if file.is_symlink() or not file.is_file() or file.stat().st_size > 2 * 1024 * 1024:
                return self._error(404, "not_found", head)
            return self._send(200, file.read_bytes(), asset[1], head)
        except OSError:
            return self._error(404, "not_found", head)

    def do_POST(self):
        if self.path not in ("/api/report", "/api/checks/run"):
            return self._error(404, "not_found")
        if not self._same_origin():
            return self._error(403, "origin_denied")
        expected = self.server.ingest_token if self.path == "/api/report" else self.server.view_token
        if not self._authenticated(expected):
            return self._error(401, "authentication_required")
        if self.path == "/api/report" and self.server.mode != "live":
            return self._error(409, "demo_read_only")
        body = self._body(MAX_REPORT if self.path == "/api/report" else MAX_CHECK)
        if body is None:
            return
        if self.path == "/api/checks/run":
            if set(body) != {"check"} or type(body["check"]) is not str or body["check"] not in CHECK_NAMES:
                return self._error(400, "unknown_check")
            result = self.server.run_check(body["check"])
            if result is None:
                return self._error(429, "check_rate_limited")
            return self._json(200, result)
        try:
            return self._json(200, self.server.store.ingest(body))
        except ValueError:
            return self._error(400, "invalid_report")
        except Exception:
            return self._error(503, "report_unavailable")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="Isolated synthetic demo; cannot accept live reports.")
    parser.add_argument("--host", default="127.0.0.1", help="Explicitly opt in to non-loopback binding.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--state-dir", type=Path, help="Private state dir, never share demo/live state.")
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    mode = "demo" if args.demo else "live"
    path = args.state_dir or Path.home() / ".serialweb" / mode
    srv = None
    try:
        state, tokens, files = prepare_state(path, mode)
        from .store import Store
        db = state / "monitor.sqlite3"
        # refuse symlink DB even if path points to another mode or private content
        if db.is_symlink():
            raise ValueError("Database cannot be a symlink.")
        os.umask(0o077)
        store = Store(db)
        if args.demo:
            store.seed_demo()
        elif store.snapshot().get("mode") == "demo":
            raise ValueError("Demo database cannot be opened in live mode.")
        srv = MonitorServer((args.host, args.port), store, tokens["view"], tokens["ingest"], mode)
    except (ValueError, OSError, ImportError):
        # Never echo env values or untrusted exception data.
        print("Unable to start Serial Test Web. Check private state directory, port, token configuration, and mode.", file=os.sys.stderr)
        return 1
    print(f"Serial Test Web ({mode}) listening at {args.host}:{args.port}.", flush=True)
    for kind, location in files:
        print(f"Local {kind} token: read the private file {location}", flush=True)
    if not _is_loopback(args.host):
        print("WARNING: built-in HTTP is not encrypted. Use a trusted HTTPS reverse proxy/firewall for non-local access.", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
        close = getattr(store, "close", None)
        if callable(close):
            close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
