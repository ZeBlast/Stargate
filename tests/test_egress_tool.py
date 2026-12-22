"""trace_egress cloud mode fails on any egress that isn't Google."""
import os
import socket
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import trace_egress as te  # noqa: E402


class CloudModeTests(unittest.TestCase):
    def test_google_names(self):
        for h in ("oauth2.googleapis.com", "www.googleapis.com", "accounts.google.com",
                  "doc-0s-bk-docs.googleusercontent.com"):
            self.assertTrue(te.is_google(h), h)
        for h in ("google.com.evil.example", "notgoogleapis.com", "example.com", "googleapis.com.example"):
            self.assertFalse(te.is_google(h), h)

    def test_classify(self):
        seen = [{"kind": "lookup", "target": "oauth2.googleapis.com"},
                {"kind": "answer", "target": "oauth2.googleapis.com", "ips": ["142.250.1.1"]},
                {"kind": "connect/tcp", "target": ["142.250.1.1", "443"]},
                {"kind": "connect/tcp", "target": ["192.168.1.20", "8765"]}]
        self.assertEqual(te.classify(seen, cloud=True), [])
        self.assertEqual(len(te.classify(seen, cloud=False)), 2)  # outside the network at all
        seen.append({"kind": "connect/tcp", "target": ["93.184.216.34", "443"]})
        self.assertEqual(te.classify(seen, cloud=True)[-1]["target"][0], "93.184.216.34")

    def test_proxy_refuses_anything_but_google(self):
        p = te.RecordingProxy()
        try:
            c = socket.create_connection(("127.0.0.1", p.port), timeout=5)
            c.sendall(b"CONNECT example.com:443 HTTP/1.1\r\nHost: example.com:443\r\n\r\n")
            self.assertIn(b"403", c.recv(100))
            c.close()
            self.assertEqual(p.refused, ["example.com:443"])
        finally:
            p.close()


if __name__ == "__main__":
    unittest.main()


class SignInWordsTests(unittest.TestCase):
    """The sign-in step says what each choice asks Google for, and where
    the tokens are kept, before Google's page opens."""

    def test_scopes_and_tokens_are_stated(self):
        from hubtest import Hub
        h = Hub()
        try:
            h.login()
            st, obj, _ = h.request("GET", "/api/cloud")
            self.assertEqual(st, 200, obj)
            self.assertEqual(obj["scopes"]["read"]["scope"], "drive.readonly")
            self.assertEqual(obj["scopes"]["write"]["scope"], "drive")
            self.assertIn("whole Drive", obj["scopes"]["write"]["why"])
            self.assertEqual(obj["tokens"]["encrypted"], os.name == "nt")
            if os.name != "nt":
                self.assertIn("plain file", obj["tokens"]["how"])
        finally:
            h.stop()
