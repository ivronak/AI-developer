#!/usr/bin/env python3
"""Darja 1 git broker (PROTOTYPE, not installed). One broker per Darja 1 project, run by root on the host.

The employee's Claude runs `git push / pull` as usual, but its git config rewrites https://github.com/ to http://127.0.0.1:<port>/ . This broker
answers on that port and forwards the git smart-HTTP protocol to GitHub, adding the owner's token ITSELF, so the token never enters the sandbox.
Rules (anything else is refused with 403):
  * only the project's own repo (--repo owner/name, case-insensitive);
  * only the 3 git endpoints: GET info/refs?service=git-upload-pack|git-receive-pack, POST git-upload-pack, POST git-receive-pack;
  * a push may only touch refs/heads/* and refs/tags/*, never DELETE a ref, a tag may only be created.
Known limit: a force-push cannot be seen in the request (only the server knows it), so protect the branch on GitHub if that matters.
Usage: git-broker.py --listen 127.0.0.1:PORT --repo owner/name [--creds /root/.git-credentials] [--upstream https://github.com] [--log FILE]"""
import argparse
import base64
import gzip
import http.client
import http.server
import re
import socketserver
import sys
import time
import urllib.parse

MAX_BODY = 200 * 1024 * 1024
ZERO = b"0" * 40
PATH_RE = re.compile(r"^/(?P<owner>[A-Za-z0-9_.-]+)/(?P<repo>[A-Za-z0-9_.-]+?)(?:\.git)?/(?P<end>info/refs|git-upload-pack|git-receive-pack)$")
REF_RE = re.compile(rb"^refs/(heads|tags)/[A-Za-z0-9._/@+-]{1,200}$")
FORWARD_REQ = ("content-type", "accept", "accept-encoding", "content-encoding", "git-protocol", "user-agent")
FORWARD_RESP = ("content-type", "cache-control", "content-encoding", "expires", "pragma")


def token(creds_path):
    """The owner's GitHub token from a git-credentials 'store' file (read on every request: a rotated token works at once)."""
    with open(creds_path) as f:
        for line in f:
            m = re.match(r"^https://[^:@/]+:([^@/]+)@github\.com", line.strip())
            if m:
                return urllib.parse.unquote(m.group(1))
    raise RuntimeError("no github token in the credentials file")


def parse_commands(body):
    """The ref update commands at the start of a git-receive-pack request -> [(old, new, ref)]. ValueError on anything unusual."""
    i, cmds = 0, []
    while True:
        if i + 4 > len(body):
            raise ValueError("short body")
        n = int(body[i:i + 4], 16)
        if n == 0:
            return cmds
        if n < 4 or i + n > len(body):
            raise ValueError("bad pkt-line")
        line = body[i + 4:i + n].split(b"\0")[0].rstrip(b"\n")
        i += n
        if line.startswith(b"shallow "):
            continue
        parts = line.split(b" ", 2)
        if len(parts) != 3 or len(parts[0]) != 40 or len(parts[1]) != 40:
            raise ValueError("unknown command line (push certificates are not allowed)")
        cmds.append((parts[0], parts[1], parts[2]))


def check_push(body):
    """'' when the push is allowed, else the reason it is refused."""
    try:
        cmds = parse_commands(body)
    except ValueError as e:
        return f"unreadable push request ({e})"
    if not cmds:
        return "no ref update in the push"
    for old, new, ref in cmds:
        if not REF_RE.match(ref) or b".." in ref:
            return "this ref cannot be pushed: " + ref.decode("latin-1")[:80]
        if new == ZERO:
            return "deleting a branch or tag is not allowed here: " + ref.decode("latin-1")[:80]
        if ref.startswith(b"refs/tags/") and old != ZERO:
            return "an existing tag cannot be moved: " + ref.decode("latin-1")[:80]
    return ""


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "d1-git-broker"

    def log_message(self, fmt, *args):          # no default stderr noise; our own log() is used
        pass

    def log(self, msg):
        line = time.strftime("%Y-%m-%d %H:%M:%S ") + f"[{self.server.repo}] {msg}\n"
        if self.server.logfile:
            with open(self.server.logfile, "a") as f:
                f.write(line)
        else:
            sys.stderr.write(line)

    def refuse(self, code, why):
        self.log(f"REFUSED {code} {self.command} {self.path.split('?')[0]}: {why}")
        data = (why + "\n").encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def read_body(self):
        te = (self.headers.get("Transfer-Encoding") or "").lower()
        if "chunked" in te:
            out = bytearray()
            while True:
                size = int(self.rfile.readline().split(b";")[0].strip() or b"0", 16)
                if size == 0:
                    while self.rfile.readline().strip():
                        pass
                    return bytes(out)
                out += self.rfile.read(size)
                self.rfile.readline()
                if len(out) > MAX_BODY:
                    raise ValueError("too big")
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            raise ValueError("too big")
        return self.rfile.read(n) if n else b""

    def handle_any(self):
        u = urllib.parse.urlsplit(self.path)
        m = PATH_RE.match(u.path)
        if not m:
            return self.refuse(403, "only the git protocol of the project's repository is allowed here")
        if f"{m['owner']}/{m['repo']}".lower() != self.server.repo.lower():
            return self.refuse(403, "this sandbox may only use its own project's repository")
        end, body = m["end"], b""
        if self.command == "GET":
            if end != "info/refs" or urllib.parse.parse_qs(u.query).get("service", [""])[0] not in ("git-upload-pack", "git-receive-pack"):
                return self.refuse(403, "not a git request")
        elif self.command == "POST":
            if end == "info/refs":
                return self.refuse(403, "not a git request")
            try:
                body = self.read_body()
            except (ValueError, OSError):
                return self.refuse(413, "request body too big or unreadable")
            if end == "git-receive-pack":
                raw = gzip.decompress(body) if (self.headers.get("Content-Encoding") or "").lower() == "gzip" else body
                why = check_push(raw)
                if why:
                    return self.refuse(403, why)
                refs = ",".join(f"{c[2].decode('latin-1')}" for c in parse_commands(raw))
                self.log(f"PUSH {refs}")
        else:
            return self.refuse(405, "method not allowed")
        try:
            tok = token(self.server.creds)
        except (OSError, RuntimeError):
            return self.refuse(502, "the broker has no GitHub token")
        up = urllib.parse.urlsplit(self.server.upstream)
        conn = http.client.HTTPSConnection(up.netloc, timeout=120) if up.scheme == "https" else http.client.HTTPConnection(up.netloc, timeout=120)
        headers = {k.title(): v for k, v in self.headers.items() if k.lower() in FORWARD_REQ}
        headers["Authorization"] = "Basic " + base64.b64encode(b"x-access-token:" + tok.encode()).decode()
        try:
            conn.request(self.command, self.path, body=body if self.command == "POST" else None, headers=headers)
            r = conn.getresponse()
        except (OSError, http.client.HTTPException) as e:
            return self.refuse(502, "GitHub could not be reached: " + e.__class__.__name__)
        self.log(f"{self.command} {end} -> {r.status}")
        self.send_response(r.status)
        for k, v in r.getheaders():
            if k.lower() in FORWARD_RESP:
                self.send_header(k, v)
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        while True:
            chunk = r.read(65536)
            if not chunk:
                break
            self.wfile.write(f"{len(chunk):x}\r\n".encode() + chunk + b"\r\n")
        self.wfile.write(b"0\r\n\r\n")
        conn.close()

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = handle_any


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--listen", required=True)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--creds", default="/root/.git-credentials")
    ap.add_argument("--upstream", default="https://github.com")
    ap.add_argument("--log", default="")
    a = ap.parse_args()
    host, port = a.listen.rsplit(":", 1)
    if host != "127.0.0.1" or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", a.repo):
        sys.exit("listen must be 127.0.0.1:PORT and repo must be owner/name")
    s = Server((host, int(port)), Handler)
    s.repo, s.creds, s.upstream, s.logfile = a.repo, a.creds, a.upstream, a.log
    s.serve_forever()


if __name__ == "__main__":
    main()
