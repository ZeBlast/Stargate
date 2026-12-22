"""The vm-outbound deploy, checked here where a test can reach it:

  * `python3 -I stargate.py` imports Stargate's own modules;
  * the deploy files (setup-vm.sh, update.sh, the unit) say the right
    things, and their shell syntax is checked where `sh` exists;
  * a deposit of the same content under the same name is kept once, a
    different one gets " (2)", and the hub hears "delivered" either way;
  * every deposit outcome is one line on stdout (the journal), no names;
  * a linked computer whose settings are lost or replaced refuses to start
    instead of coming up as a listening hub.

What only the real VM can show (systemd, mounts, loop devices, ClamAV's
database) is in the deploy README's pilot checklist.
"""
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest

from hubtest import APP

sys.path.insert(0, APP)
import stargate_remote  # noqa: E402

DEPLOY = os.path.join(APP, "deploy", "vm-outbound")


def read(name):
    with open(os.path.join(DEPLOY, name), encoding="utf-8") as f:
        return f.read()


class FakeResponse:
    def __init__(self, data):
        self.status, self.buf = 200, io.BytesIO(data)

    def read(self, n=-1):
        return self.buf.read(n)


class FakeConn:
    def __init__(self, data):
        self.data = data

    def request(self, *a, **k):
        pass

    def getresponse(self):
        return FakeResponse(self.data)

    def close(self):
        pass


class FakeAgent:
    def __init__(self, data):
        self.data, self.conns = data, set()

    def conn(self, timeout=None):
        return FakeConn(self.data)

    def headers(self):
        return {}


class FlagEicar:
    def scan(self, path):
        with open(path, "rb") as f:
            return ("infected", "Test-Signature") if b"FLAG-ME" in f.read() else ("clean", "")


class DepositOutcomes(unittest.TestCase):
    """Deposits and their journal lines, through Profile.deposit with a stand-in for the channel."""

    def setUp(self):
        import stargate
        self.base = tempfile.mkdtemp(prefix="stargate-1721-")
        self.pub, self.inbox, self.landing = (os.path.join(self.base, n) for n in ("pub", "inbox", "landing"))
        for d in (self.pub, self.inbox, self.landing):
            os.makedirs(d)
        self.events = []
        cfg = {"_shares": {"Published": self.pub, "Inbox": self.inbox}, "landing_dir": self.landing,
               "remote": {"published": "Published", "inbox": "Inbox", "inbox_quota_gb": 0.01, "deposit_max_gb": 0.001}}
        self.h = types.SimpleNamespace(cfg=cfg, scanner=FlagEicar(), safe_filename=stargate.safe_filename,
                                       hidden=stargate.hidden_name, kind_of=stargate.kind_of,
                                       log_event=lambda who, ev, **k: self.events.append((ev, k)),
                                       PathError=stargate.PathError, Damaged=stargate.Damaged, resolve=stargate.resolve)
        self.p = stargate_remote.Profile(self.h, {"hub": "https://100.100.9.1:8767"})

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def deposit(self, name, data):
        out = io.StringIO()
        args = {"name": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "data": "x"}
        with contextlib.redirect_stdout(out):
            meta, body = self.p.deposit(FakeAgent(data), args)
        return json.loads(body)["deposit"], out.getvalue()

    def test_same_content_kept_once_different_content_gets_2(self):
        self.assertEqual(self.deposit("report-q3-secret.txt", b"same bytes")[0], "delivered")
        reply, line = self.deposit("report-q3-secret.txt", b"same bytes")
        self.assertEqual(reply, "delivered")  # never "identical": that would show what the Inbox holds
        self.assertIn("already there", line)
        self.assertEqual(sorted(os.listdir(self.inbox)), ["report-q3-secret.txt"])
        self.assertEqual(self.deposit("report-q3-secret.txt", b"other bytes")[0], "delivered")
        self.assertEqual(sorted(os.listdir(self.inbox)), ["report-q3-secret (2).txt", "report-q3-secret.txt"])
        self.assertEqual([e for e, _ in self.events], ["deposit.delivered", "deposit.identical", "deposit.delivered"])

    def test_every_outcome_is_one_journal_line_without_the_name(self):
        lines = []
        for data in (b"clean one", b"clean one", b"FLAG-ME please"):
            reply, out = self.deposit("holiday-plans.txt", data)
            lines.append(out)
        with self.assertRaises(OSError):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.p.deposit(FakeAgent(b""), {"name": "too-big.bin", "size": self.p.max_file + 1,
                                                "sha256": "0" * 64, "data": "x"})
        lines.append(out.getvalue())
        bad = b"declared one thing"
        with self.assertRaises(Exception):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.p.deposit(FakeAgent(b"sent another!!!!!!"), {"name": "liar.txt", "size": len(bad),
                                                                   "sha256": hashlib.sha256(bad).hexdigest(), "data": "x"})
        lines.append(out.getvalue())
        for want, got in zip(("delivered", "already there", "quarantined", "refused", "failed"), lines):
            self.assertEqual(got.count("\n"), 1, got)
            self.assertIn(want, got)
            for secret in ("holiday", "too-big", "liar"):
                self.assertNotIn(secret, got)
        self.assertEqual([n for n in os.listdir(self.inbox)], ["holiday-plans.txt"])
        self.assertTrue(any(n.endswith(".json") for n in os.listdir(self.p.quarantine)))


    def test_a_failure_with_a_path_in_it_doesnt_put_the_name_in_the_journal(self):
        import errno
        import stargate_jobs
        real = stargate_jobs.place_file

        def fails(tmp, folder, name, *a, **k):
            os.remove(tmp)
            raise PermissionError(errno.EACCES, "Permission denied", os.path.join(folder, name))
        stargate_jobs.place_file = fails
        try:
            data = b"some bytes"
            with self.assertRaises(PermissionError):
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    self.p.deposit(FakeAgent(data), {"name": "medical-records.pdf", "size": len(data),
                                                     "sha256": hashlib.sha256(data).hexdigest(), "data": "x"})
        finally:
            stargate_jobs.place_file = real
        line = out.getvalue()
        self.assertIn("failed", line)
        self.assertIn("EACCES", line)
        self.assertNotIn("medical", line)


class StartWithIsolatedPython(unittest.TestCase):
    """The unit runs `python3 -I`, which leaves the script's own folder out."""

    def test_own_modules_import_under_dash_I(self):
        r = subprocess.run([sys.executable, "-I", os.path.join(APP, "stargate.py"), "--help"],
                           cwd=tempfile.gettempdir(), capture_output=True, text=True, timeout=120)
        self.assertNotRegex(r.stderr, r"No module named '?stargate", r.stderr[-2000:])
        if r.returncode == 0:
            self.assertIn("--link", r.stdout)
        else:  # only a third-party package this Python keeps in user site-packages may be missing
            self.assertRegex(r.stderr, r"ModuleNotFoundError: No module named '(?!stargate)", r.stderr[-2000:])


class LinkedComputerFailsClosed(unittest.TestCase):
    """Lost or replaced settings never turn a linked computer into a hub."""

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="stargate-1721-home-")
        self.user = tempfile.mkdtemp(prefix="stargate-1721-user-")
        os.makedirs(os.path.join(self.home, ".secrets"))
        self.link_path = os.path.join(self.home, ".secrets", "link.json")
        self.cfg_path = os.path.join(self.home, "config.json")

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)
        shutil.rmtree(self.user, ignore_errors=True)

    def write(self, path, obj):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(obj, f)

    def run_app(self, *args, timeout=60):
        env = dict(os.environ, STARGATE_HOME=self.home, HOME=self.user, USERPROFILE=self.user,
                   STARGATE_PORT="1", STARGATE_DRIVE_PORT="1")
        try:
            return subprocess.run([sys.executable, os.path.join(APP, "stargate.py"), *args], env=env,
                                  capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired as e:
            return types.SimpleNamespace(returncode=None, stdout=e.stdout or "", stderr=e.stderr or "")

    def link(self, **extra):
        self.write(self.link_path, dict({"hub": "https://100.100.9.1:8767", "id": "abc", "token": "t",
                                         "ca_file": "hub-ca.pem"}, **extra))

    def test_missing_config_with_a_link_refuses_and_writes_nothing(self):
        self.link()
        r = self.run_app()
        self.assertNotIn(r.returncode, (0, None), r.stdout + r.stderr)
        self.assertIn("config.json is missing", r.stderr)
        self.assertFalse(os.path.exists(self.cfg_path))
        self.assertEqual(sorted(os.listdir(os.path.join(self.home, ".secrets"))), ["link.json"])

    def test_config_without_linked_mode_refuses_to_be_a_hub(self):
        self.link()
        self.write(self.cfg_path, {"name": "rebuilt", "https": True, "shares": {}})
        r = self.run_app()
        self.assertNotIn(r.returncode, (0, None), r.stdout + r.stderr)
        self.assertIn("won't start as a hub", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.home, ".secrets", "state.json")))

    def test_remote_link_without_the_profile_refuses_even_as_a_service(self):
        self.link(remote_profile="vm-outbound")
        self.write(self.cfg_path, {"name": "rebuilt", "mode": "linked", "shares": {}})
        for args in ((), ("--service",)):
            r = self.run_app(*args)
            self.assertNotIn(r.returncode, (0, None), (args, r.stdout + r.stderr))
            self.assertIn("linked as a remote computer", r.stderr)

    def test_profile_notes_itself_in_an_older_link(self):
        """An older link gets the note at its first start with the profile."""
        self.link()
        pub, inbox, landing = (os.path.join(self.home, n) for n in ("pub", "inbox", "landing"))
        for d in (pub, inbox, landing):
            os.makedirs(d)
        self.write(self.cfg_path, {"name": "vm", "mode": "linked", "remote_profile": "vm-outbound",
                                   "shares": {"Published": pub, "Inbox": inbox}, "landing_dir": landing,
                                   "scanner": "none", "require_scan": True,
                                   "remote": {"published": "Published", "inbox": "Inbox",
                                              "proxy": "http://127.0.0.1:9"}})
        self.run_app(timeout=20)  # on Linux it starts dialling a hub that isn't there; on Windows it stops
        with open(self.link_path, encoding="utf-8") as f:
            self.assertEqual(json.load(f).get("remote_profile"), "vm-outbound")


class DeployFiles(unittest.TestCase):
    """What the shipped deploy files say. The real proof is the
    VM (systemd, mounts, ClamAV): see the deploy README's pilot checklist."""

    def test_unit(self):
        unit = read("stargate-vm.service")
        directives = [l.strip() for l in unit.splitlines() if l.strip() and not l.lstrip().startswith("#")]
        self.assertNotIn("ProcSubset=pid", directives)
        self.assertIn("ProtectProc=invisible", directives)
        self.assertIn("RequiresMountsFor=/srv/stargate/published /srv/stargate-inbox", directives)
        self.assertIn("ExecStart=/opt/stargate-venv/bin/python3 -I /opt/stargate/stargate.py", directives)
        self.assertIn("IPAddressDeny=any", directives)

    def test_setup(self):
        s = read("setup-vm.sh")
        code = "\n".join(l for l in s.splitlines() if not l.lstrip().startswith("#"))
        self.assertLess(code.index("apt-get update"), code.index("apt-get install"))
        self.assertNotRegex(code, r"(?m)^\s*apt-get install")                                # only via apt_install
        self.assertIn("--require-hashes -r \"$APPDIR/requirements.txt\"", code)
        self.assertIn("chmod -R a+rX,go-w /opt/stargate", code)
        self.assertIn("getent ahosts", code)
        self.assertIn("IPAddressAllow=%s\\n' \"$PROXY_IPS\"", code)
        self.assertNotIn("IPAddressAllow=%s\\n' \"$PROXY_HOST\"", code)
        self.assertIn("losetup -f", code)
        self.assertIn("INBOX_PLAIN", code)
        self.assertIn("bind,noexec,nosuid,nodev", code)
        self.assertIn("/var/lib/clamav/*.cvd", code)
        self.assertIn("clamdscan --no-summary --fdpass", code)
        self.assertNotIn("EICAR-STANDARD", code)  # split in two, so the script itself isn't flagged
        self.assertNotRegex(code, r"(?<!/bin/)python3 -I /opt/stargate/stargate\.py")        # the venv's Python
        self.assertIn("$VENV/bin/python3 -I /opt/stargate/stargate.py", code)

    def test_update(self):
        u = read("update.sh")
        self.assertIn('chmod -R a+rX,go-w "$new"', u)
        self.assertLess(u.index('chmod -R a+rX,go-w "$new"'), u.index('mv "$new" "$DEST"'))
        self.assertIn("--require-hashes", u)

    def test_docs_match_the_code(self):
        readme = read("README.md")
        self.assertNotRegex(readme, r"(?<!stargate-venv/bin/)python3 -I /opt/stargate/stargate\.py")
        self.assertIn("kept once", readme)
        self.assertIn("activity.jsonl", readme)
        self.assertIn("journalctl -u", readme)
        self.assertNotRegex(stargate_remote.__doc__, r'put in the Inbox with a " \(2\)" suffix if the name\s+is taken')

    def test_unix_line_endings(self):
        """Edited on Windows, a script can pick up CRLF, and then sh and systemd
        on the VM choke on it ("$'\\r': command not found")."""
        for name in ("setup-vm.sh", "update.sh", "stargate-vm.service"):
            with open(os.path.join(DEPLOY, name), "rb") as f:
                self.assertNotIn(b"\r", f.read(), name)

    @unittest.skipUnless(shutil.which("sh"), "needs sh")
    def test_shell_syntax(self):
        for name in ("setup-vm.sh", "update.sh"):
            r = subprocess.run(["sh", "-n", os.path.join(DEPLOY, name)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, (name, r.stderr))


if __name__ == "__main__":
    unittest.main()
