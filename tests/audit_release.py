#!/usr/bin/env python3
"""Read-only distribution hygiene audit; stdlib only.

Optional --deny-file accepts one literal per line from an OUTSIDE private
file; matched text is never printed. This is a conservative check, not a
proof of absence of secrets, licenses or personal information.
"""
import argparse
import ipaddress
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import tarfile
import zipfile

MAX_FILES=700
MAX_FILE=2_000_000
MAX_TOTAL=25_000_000
TEXT_EXT={".py",".js",".mjs",".cjs",".html",".css",".svg",".md",".txt",".json",".toml",".ini",".cfg",".yaml",".yml",".sh",".service"}
BLOCK_DIR={".git",".local",".ssh","__pycache__",".pytest_cache",".mypy_cache","node_modules","dist","build","backups","backup","logs","data","secrets"}
BLOCK_EXT={".db",".db-wal",".db-shm",".sqlite",".sqlite3",".sqlite-wal",".sqlite-shm",".sqlite3-wal",".sqlite3-shm",".pem",".key",".crt",".cer",".p12",".pfx",".log",".pyc",".pyo",".zip",".tar",".gz",".png",".jpg",".jpeg",".webp",".woff",".woff2",".ttf"}
ALLOWED_DOT={".gitignore",".gitattributes",".editorconfig",".env.example"}
NO_EXT={"LICENSE","NOTICE","COPYING","Makefile","Dockerfile"}
DOC_NETS=tuple(ipaddress.ip_network(x) for x in ("192.0.2.0/24","198.51.100.0/24","203.0.113.0/24","2001:db8::/32"))
DOC_HOST={"localhost","opensource.org","www.opensource.org","spdx.org","www.spdx.org","www.apache.org","apache.org","www.gnu.org","gnu.org","w3.org","www.w3.org"}
IGNORE_PROBES=(".env",".env.production",".local/private.txt","tmp.db","tmp.sqlite","tmp.sqlite3","tmp.sqlite3-wal","tmp.sqlite3-shm","private.pem","private.key","identity.p12","identity.pfx","local.log","__pycache__/file.pyc",".DS_Store","node_modules/file.js","dist/archive.tar.gz","build/result.txt")
IP4=re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])")
# Explicit full and compressed IPv6 patterns only, avoiding false-positive JS/CSS colons.
IP6=re.compile(r"(?<![\w:])(?:[0-9a-fA-F]{1,4}:){2,7}[0-9a-fA-F]{0,4}(?![\w:])|(?<![\w:])(?:[0-9a-fA-F]{1,4}:){0,6}:[0-9a-fA-F:]{1,39}(?![\w:])")
EMAIL=re.compile(r"(?<![\w.])[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,63}(?![\w.])")
URL=re.compile(r"https?://([A-Za-z0-9][A-Za-z0-9.-]*|\[[0-9a-fA-F:]+\])(?::\d+)?(?=[/\s'\")\]>;]|$)",re.I)
KEY_PATTERNS=(
 ("private-key",re.compile(r"-{5}BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-{5}")),
 ("API-key-like",re.compile(r"(?<![\w-])(?:sk-[A-Za-z0-9_-]{24,}|gh[pousr]_[A-Za-z0-9]{28,}|github_pat_[A-Za-z0-9_]{45,}|AKIA[0-9A-Z]{16}|xox[baprs]-[0-9A-Za-z-]{16,})")),
 ("JWT-like",re.compile(r"(?<![\w.-])eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]{12,}")),
 ("long-bearer",re.compile(r"\bBearer[ \t]+[A-Za-z0-9_.=-]{30,}(?![\w.=/-])")),
 ("absolute-home",re.compile(r"(?i)(?:/(?:Users|home)/[^/\s<>\x22\x27]+/|[A-Z]:\\Users\\[^\\\s<>\x22\x27]+\\)")),
)
def ip_safe(value):
    try:ip=ipaddress.ip_address(value.strip("[]"))
    except ValueError:return True
    return ip.is_loopback or ip.is_unspecified or any(ip.version==n.version and ip in n for n in DOC_NETS)
def host_safe(host):
    v=host.lower().strip("[]").rstrip(".")
    try:ipaddress.ip_address(v);return ip_safe(v)
    except ValueError:pass
    return (v in DOC_HOST or v in ("example.com","example.org","example.net","example.invalid","example.test")
            or v.endswith((".example",".example.com",".example.org",".example.net",".invalid",".test",".localhost")))
def path_problem(name):
    # Handles both archive paths and Git relative paths. Backslashes can disguise traversal.
    if not isinstance(name,str) or "\x00" in name or "\\" in name:return "unsafe-name"
    p=PurePosixPath(name)
    if p.is_absolute() or not p.parts or ".." in p.parts:return "unsafe-name"
    if any(part.lower() in BLOCK_DIR for part in p.parts[:-1]):return "private-or-generated-directory"
    last=p.name
    low=last.lower()
    if low in (".ds_store","id_rsa","id_ed25519","known_hosts","authorized_keys","credentials","view-token.txt","api-key.txt"):return "private-or-generated-file"
    if low.startswith(".env") and low!=".env.example":return "dotenv"
    if low.endswith(tuple(BLOCK_EXT)):return "non-distributable-extension"
    if low.startswith(".") and low not in ALLOWED_DOT:return "hidden-file"
    if p.suffix.lower() not in TEXT_EXT and last not in NO_EXT and low not in ALLOWED_DOT:return "unsupported-file-type"
    return None
class Audit:
    def __init__(self,deny):
        self.deny=tuple(s.lower() for s in deny if s);self.issues=[];self.count=0;self.total=0
    def fail(self,name,why):
        # Never print underlying repository paths, contents or matched secrets.
        shown=str(name)
        if any(x in shown.lower() for x in self.deny):shown="<private-path>"
        self.issues.append((shown,why))
    def content(self,name,raw,*,path_check=True):
        self.count+=1;self.total+=len(raw)
        if self.count>MAX_FILES or self.total>MAX_TOTAL:self.fail(name,"size-or-count-limit");return
        if path_check:
            issue=path_problem(name)
            if issue:self.fail(name,issue);return
        if len(raw)>MAX_FILE:self.fail(name,"oversized-file");return
        try:body=raw.decode("utf-8")
        except UnicodeDecodeError:self.fail(name,"binary-content");return
        if "\x00" in body:self.fail(name,"binary-content");return
        low=body.lower()
        if any(x in low or x in name.lower() for x in self.deny):self.fail(name,"private-denylist")
        for reason,pattern in KEY_PATTERNS:
            if pattern.search(body):self.fail(name,reason)
        if any(not ip_safe(m.group()) for m in IP4.finditer(body)):self.fail(name,"non-documentation-IPv4")
        if any(not ip_safe(m.group()) for m in IP6.finditer(body)):self.fail(name,"non-documentation-IPv6")
        if any(not host_safe(m.group(1)) for m in URL.finditer(body)):self.fail(name,"non-documentation-url")
        for m in EMAIL.finditer(body):
            host=m.group().rsplit("@",1)[-1]
            if not host_safe(host) and not host.endswith(".noreply.github.com"):self.fail(name,"non-example-email");break
    def disk_file(self,root,file):
        name=file.relative_to(root).as_posix()
        try:st=file.lstat()
        except OSError:self.fail(name,"unreadable");return
        if not stat.S_ISREG(st.st_mode) or st.st_nlink>1:self.fail(name,"not-regular-file");return
        if st.st_size>MAX_FILE:self.fail(name,"oversized-file");return
        self.content(name,file.read_bytes())
    def tree(self,root):
        # Exclude only Git's internal storage. Ignore patterns must NOT hide sensitive
        # material in an explicit archive or published tree selected for scanning.
        for current,dirs,files in os.walk(root,followlinks=False):
            d=Path(current)
            if d==root and ".git" in dirs:dirs.remove(".git")
            for sub in list(dirs):
                p=d/sub
                if p.is_symlink():
                    self.fail(p.relative_to(root).as_posix(),"symlink-directory");dirs.remove(sub)
                elif sub in BLOCK_DIR:
                    self.fail(p.relative_to(root).as_posix(),"private-or-generated-directory");dirs.remove(sub)
            for name in files:self.disk_file(root,d/name)
    def archive(self,file):
        def validate_members(items):
            members=[]
            for name,size,regular,loader in items:
                if not regular:self.fail(name,"non-regular-archive-entry");continue
                normalized=PurePosixPath(name)
                if normalized.is_absolute() or ".." in normalized.parts or "\\" in name:
                    self.fail(name,"unsafe-archive-path");continue
                members.append((name,size,loader))
            # Packaged source often has a common enclosing folder.
            prefixes={PurePosixPath(n).parts[0] for n,_,_ in members if PurePosixPath(n).parts}
            prefix=next(iter(prefixes)) if len(prefixes)==1 and all(len(PurePosixPath(n).parts)>1 for n,_,_ in members) else None
            if prefix and (prefix in BLOCK_DIR or prefix.startswith(".")):prefix=None
            seen=set()
            for n,z,load in members:
                rel=PurePosixPath(n).relative_to(prefix).as_posix() if prefix else n
                if rel in seen:self.fail(rel,"duplicate-archive-entry");continue
                seen.add(rel)
                if z>MAX_FILE or self.total+z>MAX_TOTAL or self.count>=MAX_FILES:
                    self.fail(rel,"archive-size-limit");continue
                blob=load()
                if len(blob)!=z:self.fail(rel,"archive-length-mismatch");continue
                self.content(rel,blob)
        if zipfile.is_zipfile(file):
            with zipfile.ZipFile(file) as z:
                for i in z.infolist():
                    n=PurePosixPath(i.filename)
                    if n.is_absolute() or ".." in n.parts or "\\" in i.filename:self.fail(i.filename,"unsafe-archive-path")
                items=((i.filename,i.file_size,(i.external_attr>>16)&0o170000 not in (stat.S_IFLNK,stat.S_IFCHR,stat.S_IFBLK,stat.S_IFIFO),lambda i=i:z.read(i)) for i in z.infolist() if not i.is_dir())
                validate_members(items)
        elif tarfile.is_tarfile(file):
            with tarfile.open(file,"r:*") as t:
                for i in t.getmembers():
                    n=PurePosixPath(i.name)
                    if n.is_absolute() or ".." in n.parts or "\\" in i.name:self.fail(i.name,"unsafe-archive-path")
                validate_members((i.name,i.size,i.isfile(),lambda i=i:t.extractfile(i).read(MAX_FILE+1)) for i in t.getmembers() if not i.isdir())
        else:self.fail("<archive>","unsupported-archive")
    def git(self,root):
        # Read-only: no checkout, index changes, config modifications or external network.
        def run(*args,ok=(0,)):
            p=subprocess.run(["git","-C",str(root),*args],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=False,timeout=20)
            if p.returncode not in ok:raise RuntimeError("git read failed")
            return p.stdout
        entries=run("ls-files","--stage","-z").decode("utf-8").split("\x00")
        staged=[x for x in entries if x]
        if not staged:self.fail("<index>","nothing-staged")
        if len(staged)>MAX_FILES:self.fail("<index>","size-or-count-limit");return
        seen=set()
        for row in staged:
            head,name=row.split("\t",1);mode,oid,stage=head.split()
            if name in seen:self.fail(name,"duplicate-index-path");continue
            seen.add(name)
            if mode not in ("100644","100755") or stage!="0":self.fail(name,"non-regular-git-entry");continue
            if path_problem(name):self.fail(name,path_problem(name));continue
            if int(run("cat-file","-s",oid))>MAX_FILE:self.fail(name,"oversized-file");continue
            self.content(name,run("cat-file","blob",oid))
        for pattern in IGNORE_PROBES:
            p=subprocess.run(["git","-C",str(root),"check-ignore","--no-index","-q","--",pattern],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5)
            if p.returncode:self.fail(pattern,"ignore-rule-missing")
        # Audit all committed branches/tags including blobs removed by newer commits.
        commits=run("rev-list","--all").decode().splitlines()
        if len(commits)>12:self.fail("<history>","unexpected-history-length");return
        blobs=set()
        for commit in commits:
            metadata=run("show","-s","--format=%an%n%ae%n%cn%n%ce%n%B",commit)
            self.content("<commit-metadata>",metadata,path_check=False)
            entries=run("ls-tree","-rz",commit).split(b"\x00")
            for entry in entries:
                if not entry:continue
                head,name=entry.split(b"\t",1);mode,typ,oid=head.decode().split()
                rel=name.decode("utf-8")
                if typ!="blob" or mode not in ("100644","100755"):self.fail(rel,"non-regular-git-entry");continue
                key=(oid,rel)
                if key not in blobs:
                    blobs.add(key)
                    if int(run("cat-file","-s",oid))>MAX_FILE:self.fail(rel,"oversized-file");continue
                    self.content(rel,run("cat-file","blob",oid))
        print("git index paths:",len(staged),"; commits across refs:",len(commits),"; historical entries checked:",len(blobs))
def main():
    p=argparse.ArgumentParser(description=__doc__)
    group=p.add_mutually_exclusive_group(required=True)
    group.add_argument("--tree",type=Path);group.add_argument("--archive",type=Path);group.add_argument("--git",type=Path)
    p.add_argument("--deny-file",type=Path)
    a=p.parse_args();deny=[]
    root=a.tree or a.git
    if a.deny_file:
        loc=a.deny_file.resolve()
        if root and (loc==root.resolve() or root.resolve() in loc.parents):
            p.error("deny-file must be outside audited repository")
        deny=[x.strip() for x in loc.read_text(encoding="utf-8").splitlines() if x.strip()]
    audit=Audit(deny)
    try:
        if a.tree:audit.tree(a.tree.resolve(strict=True))
        elif a.archive:audit.archive(a.archive.resolve(strict=True))
        else:audit.git(a.git.resolve(strict=True))
    except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired,zipfile.BadZipFile,tarfile.TarError):
        print("Audit could not read a file or repository safely; no content shown.",file=sys.stderr);return 2
    print("Audited",audit.count,"text files/metadata;",audit.total,"bytes")
    if audit.issues:
        for name,reason in sorted(set(audit.issues)):print("FAIL",repr(name),reason,file=sys.stderr)
        return 1
    print("PASS: no findings under configured conservative rules");return 0
if __name__=="__main__":raise SystemExit(main())
