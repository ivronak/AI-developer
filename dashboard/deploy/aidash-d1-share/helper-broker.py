#!/usr/bin/env python3
"""Darja 1 helper broker (PROTOTYPE, not installed). One broker per Darja 1 project, run by ROOT on the host; the room's `aidash-term` and `crm`
commands (d1-helper shim) hand their argv and stdin/stdout/stderr descriptors to it over a unix socket (SCM_RIGHTS, SO_PEERCRED must be the room user).
The broker runs the real root helpers for ONE project only, adding the values the room must not choose:
  aidash-term preview|preview-clear|app-change|app-change-clear <slug> ...   slug is PINNED to the project's workspace folder name
  aidash-term site-ensure <host> [--php V]                                    host must be one of the project's own preview addresses (--hosts)
  crm show | backup-add | backup-update | backup-delete | backup-run | project-add   -> crm-helper.py with --crm-id, --servers, --actor, --backup-dir PINNED
  ops units | status <unit> | hup <unit> | restart <unit>                      the project's OWN live services only (--units, worked out by root, never by the room)
Everything else is refused (exit 255, message on stderr). One log line per call. No secret is ever returned: the helpers do not print any.
Usage: helper-broker.py --sock PATH --uid UID --slug SLUG --hosts a.beta.x.com,b.beta2.x.com --actor "Name" [--crm-id p_x] [--servers ip,ip]
        [--term-bin /usr/local/sbin/aidash-term] [--crm-dir D] [--crm-python P] [--crm-helper F] [--backup-dir D] [--env K=V ...] [--log FILE]"""
import argparse
import json
import os
import re
import socket
import struct
import subprocess
import sys
import threading
import time

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,60}$")
HOST_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}\.beta2?\.ivinfotech\.com$")
ENTRY_RE = re.compile(r"^bk_[a-z0-9_]{3,40}$")
CRM_CMDS = ("show", "backup-add", "backup-update", "backup-delete", "backup-run", "project-add")
TERM_CMDS = ("preview", "preview-clear", "app-change", "app-change-clear", "site-ensure")


class Refuse(Exception):
    pass


def check_args(rest):
    if len(rest) > 30 or any(not isinstance(x, str) or "\0" in x or len(x) > 2500 for x in rest):
        raise Refuse("too many or too long arguments")


def plan_ops(argv, cfg):
    """('oprun', command), ('hup', unit) or ('text', output) for `ops ...`. Only the units root listed for this project can be touched."""
    units = cfg.get("units") or []
    if not argv or argv[0] not in ("units", "status", "hup", "restart"):
        raise Refuse("ops units | status <service> | hup <service> | restart <service>")
    sub, rest = argv[0], argv[1:]
    check_args(rest)
    if sub == "units":
        if rest:
            raise Refuse("usage: ops units")
        return ("text", "\n".join(units) or "(this project has no service of its own on this server)")
    if len(rest) != 1 or rest[0] not in units:
        raise Refuse("that service is not one of this project's own services (ops units lists them)")
    unit = rest[0] + ".service"
    if sub == "status":
        return ("oprun", ["systemctl", "status", "--no-pager", "-n", "8", unit])
    if sub == "restart":
        return ("oprun", ["systemctl", "restart", unit])
    return ("hup", unit)                                             # reload without downtime: SIGHUP to the main process (gunicorn boots new workers)


def plan_term(argv, cfg):
    """['preview', slug, url, ...] -> the command list for the root helper. Raises Refuse."""
    if not argv or argv[0] not in TERM_CMDS:
        raise Refuse("this command is not available in the sandbox (preview, preview-clear, app-change, app-change-clear, site-ensure)")
    sub, rest = argv[0], argv[1:]
    check_args(rest)
    if sub == "site-ensure":
        if not rest or rest[0] not in cfg["hosts"]:
            raise Refuse("this address is not one of this project's preview addresses")
        if len(rest) not in (1, 3) or (len(rest) == 3 and (rest[1] != "--php" or not re.fullmatch(r"8\.[0-4]", rest[2]))):
            raise Refuse("usage: site-ensure <your preview address> [--php 8.0-8.4]")
    else:
        if not rest or rest[0] != cfg["slug"]:
            raise Refuse(f"the project name must be '{cfg['slug']}' (this sandbox belongs to that project only)")
        if sub == "preview" and (len(rest) not in (2, 3) or not rest[1].startswith("https://")):
            raise Refuse("usage: preview <project> <https address> [\"note\"]")
        if sub in ("preview-clear", "app-change-clear") and len(rest) != 1:
            raise Refuse(f"usage: {sub} <project>")
    return [cfg["term_bin"], sub, *rest]


def linked_id(cfg):
    """The CRM id of the project: the link file written by `project-add` (when it exists and is valid) or the id the dashboard gave."""
    if cfg.get("link_file"):
        try:
            with open(cfg["link_file"]) as f:
                v = json.load(f).get("crm_id")
            if isinstance(v, str) and re.fullmatch(r"p_[a-z0-9]{4,12}", v):
                return v
        except (OSError, ValueError, AttributeError):
            pass
    return cfg["crm_id"]


def plan_crm(argv, cfg):
    if not argv or argv[0] not in CRM_CMDS:
        raise Refuse("crm commands: " + ", ".join(CRM_CMDS))
    sub, rest = argv[0], argv[1:]
    check_args(rest)
    if not cfg["crm_dir"]:
        raise Refuse("IV CRM is not set up for this sandbox")
    cfg = dict(cfg, crm_id=linked_id(cfg))
    if sub == "backup-run":
        if len(rest) != 1 or not ENTRY_RE.match(rest[0]):
            raise Refuse("usage: crm backup-run <entry id>")
        if not cfg["crm_id"]:
            raise Refuse("this project is not linked to IV CRM yet")
        return ("run", [cfg["crm_python"], "run_backup_bg.py", cfg["crm_id"], rest[0]])
    pin = [cfg["crm_python"], cfg["crm_helper"], "--crm-dir", cfg["crm_dir"], "--crm-id", cfg["crm_id"], "--actor", cfg["actor"],
           "--servers", cfg["servers"], "--backup-dir", cfg["backup_dir"], "--folders", cfg.get("folders", ""), "--dbs", cfg.get("dbs", "")] + (["--link-file", cfg["link_file"]] if cfg.get("link_file") else []) + [sub, *rest]
    return ("helper", pin)


class Broker:
    def __init__(self, a):
        if not SLUG_RE.match(a.slug) or not all(HOST_RE.match(h) for h in a.hosts.split(",") if h):
            sys.exit("bad --slug or --hosts")
        self.cfg = {"slug": a.slug, "hosts": [h for h in a.hosts.split(",") if h], "term_bin": a.term_bin, "crm_dir": a.crm_dir, "crm_id": a.crm_id,
                    "crm_python": a.crm_python, "crm_helper": a.crm_helper, "units": [u for u in a.units.split(",") if re.fullmatch(r"[A-Za-z0-9@_.-]{1,80}", u)], "actor": a.actor, "servers": a.servers, "backup_dir": a.backup_dir, "link_file": a.link_file,
                    "folders": a.folders, "dbs": a.dbs}
        self.sock_path, self.uid, self.logfile = a.sock, a.uid, a.log
        self.env = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "HOME": "/root", "LANG": "C.UTF-8"}
        for kv in a.env:
            k, _, v = kv.partition("=")
            self.env[k] = v

    def log(self, msg):
        line = time.strftime("%Y-%m-%d %H:%M:%S ") + f"[{self.cfg['slug']}] {msg}\n"
        if self.logfile:
            with open(self.logfile, "a") as f:
                f.write(line)
        else:
            sys.stderr.write(line)

    def serve(self):
        try:
            os.unlink(self.sock_path)
        except OSError:
            pass
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.bind(self.sock_path)
        os.chmod(self.sock_path, 0o666)
        s.listen(16)
        while True:
            c, _ = s.accept()
            threading.Thread(target=self.handle, args=(c,), daemon=True).start()

    def handle(self, c):
        fds = []
        try:
            _, uid, _ = struct.unpack("3i", c.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")))
            msg, fds, _, _ = socket.recv_fds(c, 262144, 3)
            if uid != self.uid or len(fds) != 3:
                self.log(f"REFUSED peer uid {uid}")
                return self.reply(c, 255)
            req = json.loads(msg.decode())
            svc, argv = req.get("svc"), req.get("argv")
            if svc not in ("term", "crm", "ops") or not isinstance(argv, list) or not all(isinstance(x, str) for x in argv):
                return self.reply(c, 255)
            try:
                if svc == "term":
                    kind, cmd = "term", plan_term(argv, self.cfg)
                elif svc == "ops":
                    kind, cmd = plan_ops(argv, self.cfg)
                    if kind == "text":
                        os.write(fds[1], (cmd + "\n").encode())
                        self.log(f"RUN ops {' '.join(argv)[:160]!r}")
                        return self.reply(c, 0)
                    if kind == "hup":
                        pid = subprocess.run(["systemctl", "show", cmd, "-p", "MainPID", "--value"], stdout=subprocess.PIPE, text=True, env=self.env).stdout.strip()
                        if not pid.isdigit() or int(pid) <= 1:
                            raise Refuse("that service is not running")
                        kind, cmd = "oprun", ["kill", "-HUP", pid]
                else:
                    kind, cmd = plan_crm(argv, self.cfg)
            except Refuse as e:
                self.log(f"REFUSED {svc} {argv[:3]!r}: {e}")
                os.write(fds[2], f"{ {'term': 'aidash-term', 'crm': 'crm', 'ops': 'ops'}[svc] } (sandbox): {e}\n".encode())
                return self.reply(c, 255)
            self.log(f"RUN {svc} {' '.join(argv)[:160]!r}")
            cwd = self.cfg["crm_dir"] if kind == "run" else "/"
            p = subprocess.Popen(cmd, stdin=fds[0], stdout=fds[1], stderr=fds[2], close_fds=True, env=self.env, cwd=cwd)
            for fd in fds:
                os.close(fd)
            fds = []
            threading.Thread(target=self.watch, args=(c, p), daemon=True).start()
            rc = p.wait()
            self.log(f"DONE {svc} {argv[0]} exit {rc}")
            self.reply(c, rc)
        except Exception as e:
            self.log(f"ERROR {e.__class__.__name__}: {e}")
            try:
                self.reply(c, 255)
            except OSError:
                pass
        finally:
            for fd in fds:
                try:
                    os.close(fd)
                except OSError:
                    pass
            c.close()

    @staticmethod
    def watch(c, p):
        # a CRM write must never be cut in the middle: only the READ-only and the helper commands may be stopped when the room goes away
        try:
            while p.poll() is None:
                if c.recv(1, socket.MSG_PEEK | socket.MSG_DONTWAIT) == b"":
                    return                      # the room is gone: let the command finish by itself (it holds a transaction / a lock)
                time.sleep(1)
        except (BlockingIOError, OSError):
            pass

    @staticmethod
    def reply(c, rc):
        c.sendall((json.dumps({"exit": rc}) + "\n").encode())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sock", required=True)
    ap.add_argument("--uid", type=int, required=True)
    ap.add_argument("--slug", required=True)
    ap.add_argument("--hosts", default="")
    ap.add_argument("--actor", required=True)
    ap.add_argument("--crm-id", default="")
    ap.add_argument("--servers", default="")
    ap.add_argument("--folders", default="", help="the project's own site folders (for crm backup entries)")
    ap.add_argument("--dbs", default="", help="the project's own database names")
    ap.add_argument("--term-bin", default="/usr/local/sbin/aidash-term")
    ap.add_argument("--crm-dir", default="")
    ap.add_argument("--crm-python", default="")
    ap.add_argument("--crm-helper", default="/usr/local/sbin/aidash-crm-helper")
    ap.add_argument("--backup-dir", default="/root/db-backups")
    ap.add_argument("--link-file", default="", help="written by crm project-add; when it exists its crm_id replaces --crm-id")
    ap.add_argument("--units", default="", help="the project's own live services (worked out by root)")
    ap.add_argument("--env", action="append", default=[])
    ap.add_argument("--log", default="")
    Broker(ap.parse_args()).serve()


if __name__ == "__main__":
    main()
