"""Tests against a small stand-in for the gateway (plain HTTP on a loopback port).

    python3 -m unittest discover -s tests
"""
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import insight_local as il

KNOWN = {"/SYS/LOAD/P": (1200, "G"), "/SYS/BATT1/V": (52660, "G"), "[7]/XW/LOAD/P": (600, "G"),
         "[8]/XW/LOAD/P": (0, "ID"), "[7]/XW/CHG/CFG_MAX_CHG_RATE": (80, "G"),
         "DEVLIST": ([{"name": "XW", "instance": 7, "isActive": "true"},
                      {"name": "XW", "instance": 8, "isActive": "false"},
                      {"name": "HVMPPT", "instance": 9, "isActive": "true"}], "G")}
COMBOX = b'x=["/XW/LOAD/P","/XW/CHG/CFG_MAX_CHG_RATE",\'/SYS/LOAD/P\',"/SCB/AP/PASSWORD","/not/a/name"];'


class Fake:
    def __init__(self):
        self.live = set()            # sessions the gateway still accepts
        self.logins = 0
        self.full = False            # True: answer 429 to a login
        self.requests = []           # (path, body, headers)
        self.sets = []
        self.otk = 0


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj=None, raw=None):
        body = raw if raw is not None else json.dumps(obj or {}).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _ok(self, obj):
        fk = self.server.fake
        fk.otk += 1
        obj["OTK"] = "key%d" % fk.otk
        self._send(200, obj)

    def do_GET(self):
        fk = self.server.fake
        fk.requests.append((self.path, None, dict(self.headers)))
        if self.headers.get("authToken") not in fk.live:
            return self._send(401)
        if self.path == "/combox.js":
            return self._send(200, raw=COMBOX)
        self._send(404)

    def do_POST(self):
        fk = self.server.fake
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        fk.requests.append((self.path, body, dict(self.headers)))
        if self.path == "/auth":
            if fk.full:
                return self._send(429)
            if "password=right" not in body:
                return self._send(200, {})
            fk.logins += 1
            tok = "sess%d" % fk.logins
            fk.live.add(tok)
            return self._send(200, {"session": tok})
        if self.headers.get("authToken") not in fk.live:
            return self._send(401)
        if self.path == "/vars":
            names = body[len("name="):].split(",")
            if "/FORBIDDEN/X/Y" in names:
                return self._send(403)
            vals = [{"name": n, "value": KNOWN[n][0], "quality": KNOWN[n][1]} for n in names if n in KNOWN]
            return self._ok({"values": vals, "count": len(vals)})
        if self.path == "/set":
            name, value = body.split("=", 1)
            fk.sets.append((name, value, self.headers.get("otk")))
            return self._ok({"results": [{"name": name, "result": 0}]})
        self._send(404)


class Base(unittest.TestCase):
    def setUp(self):
        self.fake = Fake()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.srv.fake = self.fake
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.tmp = tempfile.TemporaryDirectory()
        self.host = "127.0.0.1:%d" % self.srv.server_address[1]

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def gw(self, password="right", session="default"):
        return il.Gateway(self.host, password=password, session=session,
                          state_dir=self.tmp.name, scheme="http", timeout=5)

    def no_gap(self):
        try:
            os.remove(os.path.join(self.tmp.name, self.host.replace(":", "_") + ".login-try"))
        except OSError:
            pass


class Reading(Base):
    def test_read_values_and_quality(self):
        vals = self.gw().read(["/SYS/LOAD/P", "[8]/XW/LOAD/P"])
        self.assertEqual(vals["/SYS/LOAD/P"], il.Value(1200, "G"))
        self.assertEqual(il.good(vals["/SYS/LOAD/P"]), 1200.0)
        self.assertIsNone(il.good(vals["[8]/XW/LOAD/P"]))        # quality "ID": not a 0

    def test_unknown_name_is_left_out(self):
        vals = self.gw().read(["/SYS/NOPE/NOPE", "/SYS/LOAD/P"])
        self.assertEqual(list(vals), ["/SYS/LOAD/P"])
        self.assertIsNone(self.gw().get("/SYS/NOPE/NOPE"))

    def test_forty_names_a_request(self):
        self.gw().read(["/A/B/C%d" % i for i in range(95)])
        sizes = [len(b.split(",")) for p, b, h in self.fake.requests if p == "/vars"]
        self.assertEqual(sizes, [40, 40, 15])

    def test_devices_and_var(self):
        g = self.gw()
        self.assertEqual([d["instance"] for d in g.devices("XW")], [7, 8])
        self.assertEqual(len(g.devices()), 3)
        self.assertEqual(g.var(7, "/XW/LOAD/P"), "[7]/XW/LOAD/P")

    def test_names_and_backup(self):
        g = self.gw()
        self.assertEqual(g.names("/XW/"), ["/XW/CHG/CFG_MAX_CHG_RATE", "/XW/LOAD/P"])
        b = g.backup()
        self.assertEqual(b["devices"], {"XW:7": {"/XW/CHG/CFG_MAX_CHG_RATE": 80}, "XW:8": {}})
        self.assertNotIn("PASSWORD", json.dumps(b))


class Logins(Base):
    def test_one_login_shared_by_every_process(self):
        self.gw().read(["/SYS/LOAD/P"])
        self.gw().read(["/SYS/LOAD/P"])          # a second "process": a new object, the same state_dir
        self.gw(password=None).read(["/SYS/LOAD/P"])      # no password needed once there is a login
        self.assertEqual(self.fake.logins, 1)

    def test_sessions_are_separate_logins(self):
        self.gw().read(["/SYS/LOAD/P"])
        self.no_gap()
        self.gw(session="writer").read(["/SYS/LOAD/P"])
        self.assertEqual(self.fake.logins, 2)

    def test_dead_login_is_replaced_once(self):
        g = self.gw()
        g.read(["/SYS/LOAD/P"])
        self.fake.live.clear()                   # the gateway ended it
        self.no_gap()
        self.assertEqual(g.read(["/SYS/BATT1/V"])["/SYS/BATT1/V"].value, 52660)
        self.assertEqual(self.fake.logins, 2)

    def test_refused_request_does_not_log_in_again(self):
        g = self.gw()
        g.read(["/SYS/LOAD/P"])
        self.no_gap()
        with self.assertRaises(il.Refused) as cm:
            g.read(["/FORBIDDEN/X/Y"])
        self.assertEqual(cm.exception.code, 403)
        self.assertEqual(self.fake.logins, 1)

    def test_full_gateway_raises_and_does_not_hammer(self):
        self.fake.full = True
        g = self.gw()
        with self.assertRaises(il.SessionsFull):
            g.read(["/SYS/LOAD/P"])
        with self.assertRaises(il.LoginThrottled):       # the next try waits its minute
            g.read(["/SYS/LOAD/P"])
        self.assertEqual(len([1 for p, b, h in self.fake.requests if p == "/auth"]), 1)

    def test_wrong_password(self):
        with self.assertRaises(il.LoginFailed):
            self.gw(password="wrong").read(["/SYS/LOAD/P"])

    def test_no_password_and_no_login(self):
        with self.assertRaises(il.LoginFailed):
            self.gw(password=None).read(["/SYS/LOAD/P"])
        self.assertEqual(self.fake.requests, [])

    def test_login_file_is_private(self):
        g = self.gw()
        g.read(["/SYS/LOAD/P"])
        self.assertEqual(os.stat(g.status()["file"]).st_mode & 0o777, 0o600)
        self.assertNotIn("sess1", json.dumps(g.status()))


class Writing(Base):
    def test_set_sends_the_one_time_key(self):
        g = self.gw()
        ans = g.set("[7]/XW/CHG/CFG_MAX_CHG_RATE", 70)
        self.assertTrue(il.Gateway.accepted(ans))
        name, value, otk = self.fake.sets[0]
        self.assertEqual((name, value), ("[7]/XW/CHG/CFG_MAX_CHG_RATE", "70"))
        self.assertTrue(otk and otk.startswith("key"))           # from the read made just before

    def test_cli_set_writes_nothing_without_yes(self):
        os.environ.update(INSIGHT_PASS="right", INSIGHT_STATE_DIR=self.tmp.name)
        try:
            real, il.Gateway = il.Gateway, lambda host, user, pw, session: real(
                host, user, pw, session=session, scheme="http", timeout=5)
            try:
                self.assertEqual(il.main(["--host", self.host, "set", "[7]/XW/CHG/CFG_MAX_CHG_RATE", "70"]), 0)
            finally:
                il.Gateway = real
        finally:
            del os.environ["INSIGHT_PASS"], os.environ["INSIGHT_STATE_DIR"]
        self.assertEqual(self.fake.sets, [])


if __name__ == "__main__":
    unittest.main()
