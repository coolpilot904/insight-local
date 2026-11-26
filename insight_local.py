#!/usr/bin/env python3
"""insight_local - talk to a Schneider Electric Insight gateway over its local web API.

The gateway (InsightHome / InsightFacility / Conext Gateway) serves a web page
on the LAN. That page reads and writes everything through three small HTTP
calls. This module makes the same calls, so a script can read live power,
list devices, back up settings and (carefully) change them, with no cloud
account and no Modbus map.

Standard library only. One file: copy it next to your script or `pip install .`

    from insight_local import Gateway
    gw = Gateway("192.168.1.50", password="...")
    print(gw.get("/SYS/PV_TOTAL/P"))            # watts
    for d in gw.devices("XW"):
        print(d["instance"], gw.get(gw.var(d["instance"], "/XW/LOAD/P")))

The part that matters most is the login handling. The gateway allows only a
few logins at once and does not free one when a client goes away, so a script
that logs in on every run locks everybody out (HTTP 429), the web page
included. This module logs in once, keeps the login in a file, shares it
between processes, and replaces it only when the gateway itself says it is
dead. See docs/API.md.

Unofficial. Not affiliated with Schneider Electric. Writing settings to power
equipment can damage it or hurt someone: read docs/API.md before using set().
"""
import argparse
import contextlib
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.request
from collections import namedtuple

try:
    import fcntl
except ImportError:                      # Windows: no lock between processes
    fcntl = None

__version__ = "0.1.0"

MAX_NAMES = 40                           # names per /vars request (what we have run for months)
LOGIN_GAP_S = 60                         # at most one login attempt a minute, all processes together
PROBE = "/SYS/LOAD/P"                    # a cheap read to ask whether a login still lives

Value = namedtuple("Value", "value quality")


class InsightError(Exception):
    """Anything this module raises itself."""


class SessionsFull(InsightError):
    """HTTP 429: every login place on the gateway is taken. Wait; do not retry in a loop."""


class LoginFailed(InsightError):
    """The gateway did not give a login (wrong password, no password set, no answer)."""


class LoginThrottled(LoginFailed):
    """A login was tried less than LOGIN_GAP_S ago; not trying again yet."""


class Refused(InsightError):
    """401 / 403 on a request while the login itself is still good: it is the request that is refused."""

    def __init__(self, code, path):
        InsightError.__init__(self, "the gateway answered %d for %s" % (code, path))
        self.code = code


def good(v):
    """A Value's number when the gateway marks it good (quality "G"), else None.

    Never 0 for "unknown": a device that is off or not answering has another
    quality (we have seen "ID"), and its figure must not be used."""
    if not v or v.quality != "G" or isinstance(v.value, bool):
        return None
    try:
        f = float(v.value)
    except (TypeError, ValueError):
        return None
    return f if f == f and abs(f) != float("inf") else None


class Gateway:
    def __init__(self, host=None, user=None, password=None, session="default",
                 state_dir=None, scheme="https", timeout=20, verify_tls=False):
        """host      address of the gateway (or INSIGHT_HOST)
        user      account name (or INSIGHT_USER; the web page's own is "Admin")
        password  its password (or INSIGHT_PASS). Only needed when a login must be made.
        session   a name for this login. Processes that use the same name share one
                  login. Use a different name for anything that WRITES while
                  something else is reading: the one-time keys for writes belong
                  to a login, and two writers on one login trip over each other.
        state_dir where the logins are kept (default ~/.insight_local, mode 700)
        verify_tls  the gateway's certificate is self-signed, so off by default
        """
        self.host = host or os.environ.get("INSIGHT_HOST") or ""
        if not self.host:
            raise InsightError("no gateway address: pass host= or set INSIGHT_HOST")
        self.user = user or os.environ.get("INSIGHT_USER") or "Admin"
        self.password = password if password is not None else os.environ.get("INSIGHT_PASS")
        self.session = re.sub(r"[^A-Za-z0-9_.-]", "_", session) or "default"
        self.scheme = scheme
        self.timeout = timeout
        self.state_dir = os.path.expanduser(state_dir or os.environ.get("INSIGHT_STATE_DIR") or "~/.insight_local")
        self._otk = None
        handlers = [urllib.request.ProxyHandler({})]         # a LAN device: never through a web proxy
        if scheme == "https":
            ctx = ssl.create_default_context()
            if not verify_tls:
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
            handlers.append(urllib.request.HTTPSHandler(context=ctx))
        self._opener = urllib.request.build_opener(*handlers)

    # ---------- the wire ----------
    def _http(self, method, path, body=None, token=None, raw=False):
        # The gateway wants this Content-Type although the bodies are name=value text.
        h = {"Content-Type": "application/json", "User-Agent": "insight-local/" + __version__}
        if token:
            h["authToken"] = token
        if self._otk:
            h["otk"] = self._otk
        req = urllib.request.Request("%s://%s%s" % (self.scheme, self.host, path),
                                     data=None if body is None else body.encode(), headers=h, method=method)
        with self._opener.open(req, timeout=self.timeout) as r:
            data = r.read()
        if raw:
            return data
        j = json.loads(data or b"{}")
        if isinstance(j, dict) and j.get("OTK"):
            self._otk = j["OTK"]                 # the one-time key for the next request on this login
        return j

    # ---------- the login, kept in a file ----------
    def _file(self, kind):
        host = re.sub(r"[^A-Za-z0-9_.-]", "_", self.host)
        name = host + ("." + self.session if kind == "token" else "") + "." + kind
        return os.path.join(self.state_dir, name)

    @contextlib.contextmanager
    def _locked(self):
        os.makedirs(self.state_dir, mode=0o700, exist_ok=True)
        f = open(self._file("lock"), "a")
        try:
            if fcntl:
                fcntl.flock(f, fcntl.LOCK_EX)
            yield
        finally:
            f.close()

    def _saved(self):
        try:
            with open(self._file("token")) as f:
                return f.read().strip() or None
        except OSError:
            return None

    def _save(self, token):
        os.makedirs(self.state_dir, mode=0o700, exist_ok=True)
        tmp = self._file("token") + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(token)
        os.replace(tmp, self._file("token"))

    def _login(self):
        """One login attempt. Call with the lock held."""
        mark = self._file("login-try")
        try:
            wait = LOGIN_GAP_S - (time.time() - os.path.getmtime(mark))
        except OSError:
            wait = 0
        if wait > 0:
            raise LoginThrottled("a login was tried %d s ago; next try in %d s" % (LOGIN_GAP_S - wait, wait))
        if not self.password:
            raise LoginFailed("a login is needed and there is no password: pass password= or set INSIGHT_PASS")
        with open(mark, "w"):
            pass
        try:
            j = self._http("POST", "/auth", "username=%s&password=%s&session=true" % (self.user, self.password))
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise SessionsFull("login refused: every login place on the gateway is taken (429)")
            raise LoginFailed("login refused: the gateway answered %d" % e.code)
        except (OSError, ValueError) as e:
            raise LoginFailed("login failed: %s" % (e,))
        token = j.get("session") if isinstance(j, dict) else None
        if not token:
            raise LoginFailed("login failed: the gateway gave no session (wrong user or password?)")
        self._save(token)
        return token

    def token(self):
        """This session's login: the saved one, or a new one if there is none."""
        tok = self._saved()
        if tok:
            return tok
        with self._locked():
            return self._saved() or self._login()

    def _renew(self, failed):
        """A login to use in place of one the gateway refused."""
        with self._locked():
            cur = self._saved()
            if cur and cur != failed:
                return cur                       # another process already replaced it
            return self._login()

    def _alive(self, token):
        """False only when the GATEWAY refuses this login. A timeout is not proof."""
        try:
            self._http("POST", "/vars", "name=" + PROBE, token)
            return True
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise SessionsFull("the gateway answered 429")
            return e.code not in (401, 403)
        except (OSError, ValueError):
            return True

    def request(self, path, body=None, method="POST", raw=False):
        """One call with the login on it. Logs in again once, and only when the
        gateway says the login is dead."""
        tok = self.token()
        try:
            return self._http(method, path, body, tok, raw)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise SessionsFull("the gateway answered 429 for %s" % path)
            if e.code not in (401, 403):
                raise
            code = e.code
        # 401 / 403: a dead login, or a request the gateway will not serve?
        if path == "/vars" and body == "name=" + PROBE:
            alive = False
        else:
            alive = self._alive(tok)
        if alive:
            raise Refused(code, path)
        tok = self._renew(tok)
        try:
            return self._http(method, path, body, tok, raw)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise SessionsFull("the gateway answered 429 for %s" % path)
            if e.code in (401, 403):
                raise Refused(e.code, path)
            raise

    # ---------- reading ----------
    @staticmethod
    def var(instance, name):
        """A device's own name for a variable: var(123456, "/XW/LOAD/P") -> "[123456]/XW/LOAD/P"."""
        return "[%s]%s" % (instance, name)

    def read(self, names):
        """{name: Value(value, quality)} for the names the gateway knows.

        A name it does not know is simply left out: no error. Asked for in
        requests of MAX_NAMES names."""
        if isinstance(names, str):
            names = [names]
        names = list(names)
        out = {}
        for i in range(0, len(names), MAX_NAMES):
            j = self.request("/vars", "name=" + ",".join(names[i:i + MAX_NAMES]))
            for v in (j.get("values") or []) if isinstance(j, dict) else []:
                if isinstance(v, dict) and v.get("name"):
                    out[v["name"]] = Value(v.get("value"), v.get("quality"))
        return out

    def get(self, name, default=None):
        """One value when the gateway marks it good, else `default`. Numbers and text alike."""
        v = self.read([name]).get(name)
        if not v or v.quality != "G" or v.value in ("", None):
            return default
        return v.value

    def devices(self, kind=None):
        """The gateway's device list: dicts with "name" (the kind: "XW", "HVMPPT", ...),
        "instance" (the number that goes in the brackets), "isActive", "busAddr",
        "attributes" and more. kind="XW" keeps only that kind."""
        v = self.read(["DEVLIST"]).get("DEVLIST")
        devs = v.value if v else []
        if isinstance(devs, str):
            devs = json.loads(devs)
        devs = [d for d in devs or [] if isinstance(d, dict)]
        return [d for d in devs if d.get("name") == kind] if kind else devs

    def names(self, prefix=None):
        """Every variable name the gateway's own web page knows, from its script
        (/combox.js). Device names come without the [instance] in front."""
        js = self.request("/combox.js", method="GET", raw=True).decode("utf-8", "replace")
        found = sorted(set(re.findall(r"[\"']((?:/[A-Z0-9_]+){3})[\"']", js)))
        return [n for n in found if n.startswith(prefix)] if prefix else found

    def backup(self, kinds=None):
        """Every setting (CFG_ name) of every device: {"taken": ..., "devices": {"XW:123456": {name: value}}}.

        The gateway's own (/SCB) names are left out on purpose: Wi-Fi and proxy
        passwords live there."""
        every = self.names()
        out = {"taken": time.strftime("%Y-%m-%d %H:%M:%S"), "devices": {}}
        for d in self.devices():
            kind, inst = d.get("name"), d.get("instance")
            if inst is None or (kinds and kind not in kinds):
                continue
            cfg = [n for n in every if n.startswith("/%s/" % kind) and "/CFG_" in n]
            if not cfg:
                continue
            vals = self.read([self.var(inst, n) for n in cfg])
            out["devices"]["%s:%s" % (kind, inst)] = {
                k.split("]", 1)[1]: v.value for k, v in sorted(vals.items())}
        return out

    # ---------- writing ----------
    def set(self, name, value):
        """Write one variable, the way the web page's Apply button does.

        Returns the gateway's answer: {"results": [{"name": ..., "result": 0}]}.
        result 0 means ACCEPTED, not applied: read the value back (accepted()
        and then read()). Some settings only take while the device is in
        Standby. See docs/API.md before using this on anything that matters."""
        if not self._otk:
            self.read([PROBE])                   # any answer carries the one-time key the write needs
        return self.request("/set", "%s=%s" % (name, value))

    @staticmethod
    def accepted(answer):
        res = answer.get("results") if isinstance(answer, dict) else None
        return bool(res) and all(isinstance(r, dict) and r.get("result") == 0 for r in res)

    def status(self):
        """Where this session's login is kept and since when. Never the login itself."""
        p = self._file("token")
        try:
            since = int(os.path.getmtime(p))
        except OSError:
            since = None
        return {"host": self.host, "session": self.session, "file": p, "logged_in_since": since}


# ---------- command line ----------
def _show(vals, names):
    w = max([len(n) for n in names] + [4])
    for n in names:
        v = vals.get(n)
        print("%-*s  %s" % (w, n, "(not known to the gateway)" if v is None else "%s  [%s]" % (v.value, v.quality)))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="insight_local", description="Read and write a Schneider Insight gateway on the LAN.")
    ap.add_argument("--host", help="gateway address (or INSIGHT_HOST)")
    ap.add_argument("--user", help='account (or INSIGHT_USER, default "Admin")')
    ap.add_argument("--password-file", help="a file holding the password (or INSIGHT_PASS)")
    ap.add_argument("--session", default="cli", help='name of the login to use (default "cli")')
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("read", help="read variables")
    p.add_argument("names", nargs="+")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("watch", help="read variables again and again")
    p.add_argument("names", nargs="+")
    p.add_argument("--every", type=float, default=10, help="seconds between reads (default 10)")
    p = sub.add_parser("devices", help="list the devices on the gateway")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("names", help="list the variable names the gateway's page knows")
    p.add_argument("prefix", nargs="?", help="for example /XW/ or /SYS/BATT")
    p = sub.add_parser("backup", help="save every device setting as JSON")
    p.add_argument("file", nargs="?", help="where to write it (default: print)")
    p = sub.add_parser("set", help="write one variable (read docs/API.md first)")
    p.add_argument("name")
    p.add_argument("value")
    p.add_argument("--yes", action="store_true", help="really write it")
    sub.add_parser("status", help="show where the login is kept")
    a = ap.parse_args(argv)

    password = None
    if a.password_file:
        with open(os.path.expanduser(a.password_file)) as f:
            password = f.read().strip()
    try:
        gw = Gateway(a.host, a.user, password, session=a.session)
        if a.cmd == "read":
            vals = gw.read(a.names)
            if a.json:
                print(json.dumps({n: {"value": v.value, "quality": v.quality} for n, v in vals.items()}, indent=1))
            else:
                _show(vals, a.names)
        elif a.cmd == "watch":
            while True:
                try:
                    vals = gw.read(a.names)
                    print(time.strftime("%H:%M:%S"), "  ".join(
                        "%s=%s" % (n.rsplit("/", 2)[-2] + "/" + n.rsplit("/", 1)[-1],
                                   vals[n].value if n in vals else "?") for n in a.names), flush=True)
                except SessionsFull as e:
                    print(time.strftime("%H:%M:%S"), e, "- waiting", flush=True)
                    time.sleep(60)
                except (OSError, LoginThrottled) as e:
                    print(time.strftime("%H:%M:%S"), "no answer:", e, flush=True)
                time.sleep(max(1.0, a.every))
        elif a.cmd == "devices":
            devs = gw.devices()
            if a.json:
                print(json.dumps(devs, indent=1))
            else:
                for d in devs:
                    at = d.get("attributes") or {}
                    print("%-8s instance %-9s bus %s addr %-3s active %-5s %s" % (
                        d.get("name"), d.get("instance"), d.get("busID"), d.get("busAddr"),
                        d.get("isActive"), at.get("opMode", "")))
        elif a.cmd == "names":
            print("\n".join(gw.names(a.prefix)))
        elif a.cmd == "backup":
            text = json.dumps(gw.backup(), indent=1, sort_keys=True)
            if a.file:
                with open(a.file, "w") as f:
                    f.write(text + "\n")
                print("saved to", a.file)
            else:
                print(text)
        elif a.cmd == "set":
            before = gw.read([a.name]).get(a.name)
            print("now:    %s = %s" % (a.name, before.value if before else "(not known to the gateway)"))
            if not a.yes:
                print("would write %s. Nothing written: add --yes to do it." % a.value)
                return 0
            ans = gw.set(a.name, a.value)
            print("answer:", json.dumps(ans.get("results") if isinstance(ans, dict) else ans))
            time.sleep(2)
            after = gw.read([a.name]).get(a.name)
            print("after:  %s = %s" % (a.name, after.value if after else "?"))
            return 0 if Gateway.accepted(ans) else 1
        elif a.cmd == "status":
            st = gw.status()
            st["logged_in_since"] = (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st["logged_in_since"]))
                                     if st["logged_in_since"] else None)
            print(json.dumps(st, indent=1))
    except KeyboardInterrupt:
        return 130
    except (InsightError, OSError) as e:
        print("insight_local: %s" % e, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
