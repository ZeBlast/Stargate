""".secrets on Windows, and the search index."""
import io
import os
import subprocess
import sys
import tempfile
import types
import unittest
import zipfile

from hubtest import APP

sys.path.insert(0, APP)


class SecretsAclTests(unittest.TestCase):
    def test_parse_sddl(self):
        import stargate_secure as s
        prot, sids = s.parse_sddl_dacl("O:S-1-5-21-1-2-3-1001D:PAI(A;OICI;FA;;;S-1-5-21-1-2-3-1001)")
        self.assertTrue(prot)
        self.assertEqual(sids, ["S-1-5-21-1-2-3-1001"])
        prot, sids = s.parse_sddl_dacl("D:AI(A;OICIID;FA;;;SY)(A;OICIID;FA;;;BA)(A;OICIID;FA;;;S-1-5-21-9)")
        self.assertFalse(prot)
        self.assertEqual(sids, ["SY", "BA", "S-1-5-21-9"])

    def fake_windows(self, sddl, icacls_rc=0, after_repair=None):
        calls = []
        state = {"sddl": sddl}

        def run(cmd, **kw):
            calls.append(cmd)
            if cmd[0] == "whoami":
                return types.SimpleNamespace(returncode=0, stdout='"pc\\\\alex","S-1-5-21-1-2-3-1001"\n', stderr="")
            if "/grant:r" in cmd:
                state["locks"] = state.get("locks", 0) + 1
                if state["locks"] == 2 and after_repair is not None:
                    state["sddl"] = after_repair
            if "/save" in cmd:
                entries = state["sddl"] if isinstance(state["sddl"], list) else [("x", state["sddl"])]
                with open(cmd[cmd.index("/save") + 1], "wb") as f:
                    f.write("".join(f"{n}\r\n{d}\r\n" for n, d in entries).encode("utf-16"))
            return types.SimpleNamespace(returncode=icacls_rc, stdout="", stderr="denied" if icacls_rc else "")
        return run, calls

    def test_windows_lock_verified(self):
        import stargate_secure as s
        run, calls = self.fake_windows("D:PAI(A;OICI;FA;;;S-1-5-21-1-2-3-1001)")
        self.assertIsNone(s.windows_lock("C:\\hub\\.secrets", run, probe=lambda p: None))
        grant = next(c for c in calls if "/grant:r" in c)
        self.assertIn("/inheritance:r", grant)
        self.assertIn("*S-1-5-21-1-2-3-1001:(OI)(CI)F", grant)
        self.assertNotIn("/T", grant)  # the grant is on the folder only
        reset = next(c for c in calls if "/reset" in c)
        self.assertTrue(reset[1].endswith("*") and "/T" in reset)  # files take their access from the folder

    def test_windows_lock_reports_problems(self):
        import stargate_secure as s
        run, _ = self.fake_windows("D:AI(A;OICIID;FA;;;S-1-5-21-1-2-3-1001)")
        self.assertIn("inherits", s.windows_lock("C:\\x", run, probe=lambda p: None))
        run, _ = self.fake_windows("D:PAI(A;OICI;FA;;;S-1-5-21-1-2-3-1001)(A;OICI;FR;;;BU)")
        self.assertIn("BU", s.windows_lock("C:\\x", run, probe=lambda p: None))
        run, _ = self.fake_windows("", icacls_rc=5)
        self.assertEqual(s.windows_lock("C:\\x", run, probe=lambda p: None), "denied")

    def test_windows_lock_never_shuts_out_the_owner(self):
        """The owner must never be locked out of .secrets: the lock checks every file
        and the owner's own access, and give it back if it was lost."""
        import stargate_secure as s
        me = "S-1-5-21-1-2-3-1001"
        own = f"(A;OICI;FA;;;{me})"
        # Folder fine, but a file inside has no entry for the owner.
        entries = [("C:\\x\\.secrets", "D:PAI" + own), (".secrets\\hub.log", "D:PAI(A;;FA;;;S-1-5-21-9-9-9-500)")]
        probs = s.check_acls(entries, me)
        self.assertTrue(any("your own account has no access to hub.log" in p for p in probs), probs)
        self.assertTrue(any("S-1-5-21-9-9-9-500" in p for p in probs), probs)
        # An empty, protected ACL is not "verified".
        self.assertTrue(any("no access to the folder" in p for p in s.check_acls([("d", "D:PAI")], me)))
        self.assertTrue(any("blocked" in p for p in s.check_acls([("d", f"D:PAI(D;OICI;FA;;;{me}){own}")], me)))
        # A real case: the folder has SYSTEM + the owner, the files inside have no entries at all.
        seen = [(".secrets", f"D:PAI(A;OICI;FA;;;SY){own}"), (".secrets\\hub.log", "D:PAI"), (".secrets\\state.json", "D:PAI")]
        fixed = [(".secrets", "D:PAI" + own), (".secrets\\hub.log", f"D:AI(A;ID;FA;;;{me})"), (".secrets\\state.json", f"D:AI(A;ID;FA;;;{me})")]
        run, calls = self.fake_windows(seen, after_repair=fixed)
        self.assertIsNone(s.windows_lock("C:\\x", run, probe=lambda p: None))
        self.assertTrue(any(c[:2] == ["icacls", "C:\\x"] and "/remove" in c and "*S-1-5-18" in c for c in calls))
        self.assertEqual(sum("/grant:r" in c for c in calls), 2)  # locked again after finding the files shut
        self.assertFalse(any("/grant" in c or ("/grant:r" in c and "/T" in c) for c in calls))  # files never granted directly
        self.assertGreaterEqual(sum("/reset" in c for c in calls), 2)
        # Without the fix taking, it's reported, never silent.
        run, _ = self.fake_windows(seen)
        msg = s.windows_lock("C:\\x", run, probe=lambda p: None)
        self.assertIn("your own account has no access to hub.log", msg)
        # Process still can't open a file even after locking again -> reported.
        tries = []
        run, calls = self.fake_windows("D:PAI" + own)
        msg = s.windows_lock("C:\\x", run, probe=lambda p: tries.append(p) or "can't open hub.log (Permission denied)")
        self.assertIn("can't open hub.log", msg)
        self.assertEqual(len(tries), 2)

    def test_built_in_administrator_is_the_owner(self):
        """icacls writes the built-in Administrator (RID 500) as "LA". When that's
        the signed-in account (GitHub's Windows runners, or a PC set up that way),
        it is the owner, not another account to remove."""
        import stargate_secure as s
        me = "S-1-5-21-7-8-9-500"
        self.assertEqual(s.check_acls([("d", "D:PAI(A;OICI;FA;;;LA)")], me), [])
        run, calls = self.fake_windows("D:PAI(A;OICI;FA;;;LA)")
        run_me = lambda cmd, **kw: (types.SimpleNamespace(returncode=0, stdout=f'"pc\\admin","{me}"', stderr="")  # noqa: E731
                                    if cmd[0] == "whoami" else run(cmd, **kw))
        self.assertIsNone(s.windows_lock("C:\\x", run_me, probe=lambda p: None))
        self.assertFalse(any("/remove" in c and ("*LA" in c or me in " ".join(c)) for c in calls if c[0] == "icacls"))
        # Another account's LA (this account isn't RID 500) is still someone else.
        probs = s.check_acls([("d", "D:PAI(A;OICI;FA;;;S-1-5-21-7-8-9-1001)(A;OICI;FA;;;LA)")], "S-1-5-21-7-8-9-1001")
        self.assertTrue(any("S-1-5-21-7-8-9-500" in p for p in probs), probs)

    def test_probe_access_real_folder(self):
        import stargate_secure as s
        d = tempfile.mkdtemp()
        open(os.path.join(d, "hub.log"), "w").close()
        self.assertIsNone(s.probe_access(d))
        self.assertEqual(sorted(os.listdir(d)), ["hub.log"])
        if os.name != "nt" and os.geteuid() != 0:
            os.chmod(os.path.join(d, "hub.log"), 0)
            self.assertIn("hub.log", s.probe_access(d))

    @unittest.skipIf(os.name == "nt", "POSIX permissions")
    def test_posix_lock(self):
        import stargate_secure as s
        d = tempfile.mkdtemp()
        os.chmod(d, 0o755)
        open(os.path.join(d, "k"), "w").close()
        self.assertIsNone(s.lock_secrets(d))
        self.assertEqual(os.stat(d).st_mode & 0o777, 0o700)
        self.assertEqual(os.stat(os.path.join(d, "k")).st_mode & 0o777, 0o600)


def office(parts):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name, data)
    f = tempfile.NamedTemporaryFile(suffix=".pptx", delete=False)
    f.write(b.getvalue())
    f.close()
    return f.name


class ExtractTests(unittest.TestCase):
    def test_reads_normal_document(self):
        import stargate_search as fs
        p = office({"ppt/slides/slide1.xml": "<a:p>Hello kitchen remodel</a:p>"})
        self.assertIn("kitchen remodel", fs.extract(p)["text"])

    def test_big_parts_skipped_before_reading(self):
        import stargate_search as fs
        big = "<a:p>" + "A" * (fs.MAX_PART_BYTES + 10) + "</a:p>"   # compresses to almost nothing
        p = office({"ppt/slides/slide1.xml": big, "ppt/slides/slide2.xml": "<a:p>small words</a:p>"})
        opened = []
        real = zipfile.ZipFile.open

        def spy(self, info, *a, **k):
            opened.append(getattr(info, "filename", info))
            return real(self, info, *a, **k)
        zipfile.ZipFile.open = spy
        try:
            t = fs.extract(p)["text"]
        finally:
            zipfile.ZipFile.open = real
        self.assertNotIn("ppt/slides/slide1.xml", opened)  # never decompressed
        self.assertIn("small words", t)

    def test_many_parts_stop_at_cap(self):
        import stargate_search as fs
        part = "<a:p>" + "word " * 200_000 + "</a:p>"  # 1 MB of text each
        p = office({f"ppt/slides/slide{i}.xml": part for i in range(1, 60)})
        opened = []
        real = zipfile.ZipFile.open

        def spy(self, info, *a, **k):
            opened.append(1)
            return real(self, info, *a, **k)
        zipfile.ZipFile.open = spy
        try:
            t = fs.extract(p)["text"]
        finally:
            zipfile.ZipFile.open = real
        self.assertLessEqual(len(t), fs.MAX_TEXT_CHARS)
        self.assertLess(len(opened), 5)  # stops once the text cap is reached

    def test_index_contents_off_by_default(self):
        import stargate
        self.assertFalse(stargate.default_config()["index_contents"])
        self.assertFalse(stargate.default_config()["network_drive"])
        self.assertEqual(list(stargate.default_config()["shares"]), ["Phone uploads"])

    def test_clear_text(self):
        import stargate_search as fs
        d = tempfile.mkdtemp()
        idx = fs.SearchIndex(os.path.join(d, "s.db"))
        idx.sync("hub", "Hub", [("S", "a.docx", False, 1, 1)])
        fid = idx.todo(["hub"])[0][0]
        idx.set_extracted(fid, "secret quarterly numbers", None)
        self.assertTrue(idx.has_text())
        idx.clear_text()
        self.assertFalse(idx.has_text())
        self.assertEqual(len(idx.todo(["hub"])), 1)  # read again if content search comes back on
        idx.db.close()
        with open(os.path.join(d, "s.db"), "rb") as f:
            self.assertNotIn(b"quarterly", f.read())


class ContentIndexHubTests(unittest.TestCase):
    def test_hub_does_not_copy_text_by_default(self):
        from hubtest import Hub, wait_for
        h = Hub(files={"Pictures/notes.txt": "zebracorn secret plans"})
        try:
            h.login()
            st, obj, _ = h.post("/api/search", {"q": "notes"})
            ok = wait_for(lambda: any(e["name"] == "notes.txt" for e in h.post("/api/search", {"q": "notes"})[1].get("results", [])), 40)
            self.assertTrue(ok, "names are still indexed")
            time.sleep(1)
            res = h.post("/api/search", {"q": "zebracorn"})[1].get("results", [])
            self.assertEqual(res, [])
        finally:
            h.stop()


import time  # noqa: E402

if __name__ == "__main__":
    unittest.main()
