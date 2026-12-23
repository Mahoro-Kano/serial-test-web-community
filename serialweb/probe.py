"""Opt-in anonymous host metrics producer (standard library only).

Linux: aggregate CPU counter delta and MemAvailable ratio. POSIX: filesystem
block occupancy. Unsupported or unavailable readings are null, never estimated.
No hostname, interface addresses, process names, usernames, file contents or
application data are collected. Choose a generic node identifier and label.
"""
from __future__ import annotations

import argparse
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import ssl
import stat
import sys
import time
from urllib.parse import urlsplit

TOKEN_RE = re.compile(r"[A-Za-z0-9._~-]{32,256}\Z")
NODE_RE = re.compile(r"n-[a-z0-9]{1,24}\Z")
MAX_REPLY = 4096
MAX_REPORT = 256 * 1024
TIMEOUT = 8
DEFAULT_INTERVAL = 15
MAX_BACKOFF = 60


def cpu_counters(path="/proc/stat"):
    try:
        # First aggregate line only; never inspect per-core or process records.
        with open(path, "r", encoding="ascii") as fp:
            line = fp.readline(4096).split()
        if len(line) < 9 or line[0] != "cpu":
            return None
        vals = [int(x) for x in line[1:9]]
        if min(vals) < 0:
            return None
        return sum(vals), vals[3] + vals[4]  # idle + iowait; guest is already included
    except (OSError, ValueError, UnicodeError):
        return None


def cpu_percent(first, second):
    if first is None or second is None:
        return None
    total = second[0] - first[0]
    idle = second[1] - first[1]
    if total <= 0 or not 0 <= idle <= total:
        return None
    return round((total - idle) / total * 100, 2)


def memory_percent(path="/proc/meminfo"):
    fields = {}
    try:
        with open(path, "r", encoding="ascii") as fp:
            # Aggregate kernel memory counters, read only two matching fields.
            for line in fp:
                words = line.split()
                if len(words) == 3 and words[0] in ("MemTotal:", "MemAvailable:") and words[2] == "kB":
                    fields[words[0]] = int(words[1])
                if len(fields) == 2:
                    break
        total = fields["MemTotal:"]
        available = fields["MemAvailable:"]
        if total <= 0 or not 0 <= available <= total:
            return None
        return round((total - available) / total * 100, 2)
    except (OSError, ValueError, KeyError, UnicodeError):
        return None


def disk_percent(path="/"):
    try:
        info = os.statvfs(path)
        # Total minus free blocks; includes reserve, not per-user df availability.
        total, free = info.f_blocks, info.f_bfree
        if total <= 0 or not 0 <= free <= total:
            return None
        return round((total - free) / total * 100, 2)
    except (AttributeError, OSError, ValueError):
        return None


def _valid_label(value):
    return (type(value) is str and 1 <= len(value) <= 40 and value == value.strip()
            and any(ch.isalpha() for ch in value)
            and all(ch.isalpha() or ch.isdecimal() or ch in " -" for ch in value))


def collect(node, label, *, disk_path="/", platform=None, wait=time.sleep):
    if not isinstance(node, str) or not NODE_RE.fullmatch(node) or not _valid_label(label):
        raise ValueError("Choose a nonidentifying generic node ID and label.")
    cpu = memory = None
    platform = sys.platform if platform is None else platform
    if platform.startswith("linux"):
        first = cpu_counters()
        if first is not None:
            wait(.25)
            cpu = cpu_percent(first, cpu_counters())
        memory = memory_percent()
    return {"v":1,"nodes":[{"id":node,"label":label,"kind":"host","cpu":cpu,"memory":memory,
                            "disk":disk_percent(disk_path),"last_seen":int(time.time())}],
            "edges":[],"traces":[]}


def load_token(file=None, environ=None):
    env = os.environ if environ is None else environ
    if file is None and "SERIAL_INGEST_TOKEN" in env:
        token = env["SERIAL_INGEST_TOKEN"]
    else:
        path = Path(file or (Path.home()/".serialweb"/"live"/"ingest-token")).expanduser()
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as fp:
            info = os.fstat(fp.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
                raise ValueError("Token file must be private and regular (chmod 600).")
            raw = fp.read(1025)
        if len(raw)>1024:
            raise ValueError("Token file is oversized.")
        token = raw.decode("ascii").strip()
    if not isinstance(token,str) or not TOKEN_RE.fullmatch(token) or len(set(token))<12:
        raise ValueError("Invalid ingest credential.")
    return token


def endpoint(url):
    """Return pinned transport destination. Reject paths, userinfo, query, redirects."""
    if not isinstance(url,str) or len(url)>512 or any(ord(c)<33 or ord(c)>126 for c in url):
        raise ValueError("Use an HTTP(S) monitor origin, without path, query or credentials.")
    try:
        raw = urlsplit(url)
        host=raw.hostname
        port=raw.port
        if (raw.scheme not in ("http","https") or not host or raw.username is not None or
                raw.password is not None or raw.path not in ("","/") or raw.query or raw.fragment or
                "?" in url or "#" in url or (port is not None and not 1<=port<=65535)):
            raise ValueError
        if raw.scheme=="http":
            if host.lower()=="localhost":
                host="127.0.0.1"  # no DNS resolution for cleartext
            if not ipaddress.ip_address(host).is_loopback:
                raise ValueError
        return raw.scheme,host,port or (443 if raw.scheme=="https" else 80)
    except ValueError:
        raise ValueError("Use verified HTTPS, or HTTP with a literal loopback address or localhost only.") from None


def submit(destination, token, report):
    """One direct authenticated request. No proxies, redirects or insecure TLS."""
    scheme,host,port = destination
    conn = None
    try:
        if not isinstance(token,str) or not TOKEN_RE.fullmatch(token):
            return False
        # Fail closed if called without the CLI endpoint validator.
        if scheme=="http":
            if not ipaddress.ip_address(host).is_loopback:
                return False
            conn=http.client.HTTPConnection(host,port,timeout=TIMEOUT)
        elif scheme=="https":
            conn=http.client.HTTPSConnection(host,port,timeout=TIMEOUT,context=ssl.create_default_context())
        else:
            return False
        body=json.dumps(report,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode("utf-8")
        if len(body)>MAX_REPORT:
            return False
        conn.request("POST","/api/report",body=body,headers={"Content-Type":"application/json","Authorization":"Bearer "+token})
        response=conn.getresponse()
        # Any 3xx fails; the credential is never forwarded. Avoid buffering errors.
        if response.status != 200:
            return False
        raw=response.read(MAX_REPLY+1)
        if len(raw)>MAX_REPLY:
            return False
        ack=json.loads(raw.decode("utf-8"))
        return isinstance(ack,dict) and ack.get("ok") is True
    except (OSError,ValueError,http.client.HTTPException,UnicodeError,RecursionError):
        return False
    finally:
        if conn is not None:
            conn.close()


def stdin_report(stream):
    """Read one bounded strict JSON object; never echo its contents on errors."""
    def pairs(entries):
        result={}
        for k,v in entries:
            if k in result:raise ValueError("duplicate key")
            result[k]=v
        return result
    def reject(_):
        raise ValueError("non-finite value")
    try:
        raw=stream.read(MAX_REPORT+1)
        if not isinstance(raw,bytes) or not 0<len(raw)<=MAX_REPORT:raise ValueError("invalid size")
        obj=json.loads(raw.decode("utf-8"),object_pairs_hook=pairs,parse_constant=reject)
        if type(obj) is not dict:raise ValueError("JSON object required")
        return obj
    except (ValueError,UnicodeError,OSError,RecursionError):
        raise ValueError("Input must be one bounded strict JSON object.") from None


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url",default="http://127.0.0.1:8765",help="Monitor origin. HTTP allowed only on loopback.")
    parser.add_argument("--node",help="Generic ID n-[a-z0-9]{1,24}; never use a hostname or account.")
    parser.add_argument("--label",help="Generic display label such as Host A.")
    action=parser.add_mutually_exclusive_group()
    action.add_argument("--once",action="store_true",help="Sample once, exit nonzero if not acknowledged.")
    action.add_argument("--report-stdin",action="store_true",help="One-shot submit a bounded JSON metadata object from stdin; no resource collection.")
    parser.add_argument("--interval",type=int,help="Polling seconds, 5–60 (default 15; resource loop only).")
    parser.add_argument("--token-file",type=Path,help="Private credential file; otherwise use env or default local state.")
    parser.add_argument("--disk-path",default="/",help="Filesystem mount path sampled locally; never sent.")
    args=parser.parse_args(argv)
    try:
        if args.report_stdin:
            if args.node is not None or args.label is not None or args.interval is not None:
                raise ValueError
        else:
            if not isinstance(args.node,str) or not NODE_RE.fullmatch(args.node) or not _valid_label(args.label):
                raise ValueError
            if args.once and args.interval is not None:raise ValueError
        args.interval = DEFAULT_INTERVAL if args.interval is None else args.interval
        if not 5<=args.interval<=60:raise ValueError
        dest=endpoint(args.url)
        secret=load_token(args.token_file)
    except (ValueError,OSError,UnicodeError):
        print("Probe configuration invalid. Check generic node/label, HTTPS or loopback URL, interval, and private credential.",file=sys.stderr)
        return 2
    if args.report_stdin:
        try:
            report=stdin_report(sys.stdin.buffer)
        except (ValueError,AttributeError):
            print("Invalid input: provide one strict JSON metadata object (maximum 256 KiB).",file=sys.stderr)
            return 2
        if submit(dest,secret,report):
            print("Anonymous metadata acknowledged.",flush=True)
            return 0
        print("Metadata not acknowledged; verify monitor availability, credential and schema.",file=sys.stderr)
        return 1
    failures=0
    try:
        while True:
            ok=submit(dest,secret,collect(args.node,args.label,disk_path=args.disk_path))
            if ok:
                if failures or args.once:
                    print("Anonymous host metrics acknowledged.",flush=True)
                failures=0
                if args.once:return 0
                delay=args.interval
            else:
                failures+=1
                if failures==1 or failures%10==0 or args.once:
                    print("Metrics not acknowledged; verify monitor availability and credential.",file=sys.stderr,flush=True)
                if args.once:return 1
                delay=min(MAX_BACKOFF,args.interval*(2**min(failures,4)))
            time.sleep(delay)
    except KeyboardInterrupt:
        return 0


if __name__=="__main__":
    raise SystemExit(main())
