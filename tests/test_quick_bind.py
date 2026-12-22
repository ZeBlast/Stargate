"""The hub's web listeners must not look up this computer's full network
name when they start. http.server.HTTPServer does (socket.getfqdn), and on a
Mac with slow reverse DNS that lookup kept the hub from starting for well over
half a minute."""

import socket
import unittest
from unittest import mock

from hubtest import APP  # noqa: F401  (puts the app folder on sys.path)

import stargate


def _no_lookup(*a, **k):
    raise AssertionError("the listener looked up this computer's network name")


class QuickBind(unittest.TestCase):
    def test_hub_listener_skips_the_name_lookup(self):
        with mock.patch.object(socket, "getfqdn", _no_lookup):
            srv = stargate.Server(("127.0.0.1", 0), stargate.Handler)
        try:
            self.assertEqual(srv.server_name, "127.0.0.1")
            self.assertEqual(srv.server_port, srv.socket.getsockname()[1])
            self.assertNotEqual(srv.server_port, 0)
        finally:
            srv.server_close()

    def test_control_page_skips_the_name_lookup(self):
        with open(APP + "/stargate_control.py", encoding="utf-8") as f:
            src = f.read()
        self.assertIn("socketserver.TCPServer.server_bind(self)", src)


if __name__ == "__main__":
    unittest.main()
