"""The hub must start when its output goes to a file in a non-UTF-8 code page.
On Windows the Stargate window starts the hub with its output in
.secrets/hub.log, which Python writes in the ANSI code page (cp1252); the
pairing QR code's block characters then crashed the hub at start, and the
window just showed "stopped"."""
import unittest

from hubtest import Hub


class HubStartsWithWindowsCodePage(unittest.TestCase):
    def test_hub_starts_and_prints_its_qr_code_in_cp1252(self):
        hub = Hub(env={"PYTHONIOENCODING": "cp1252", "STARGATE_APP_MANAGED": "1"})
        try:
            st, obj, _ = hub.request("GET", "/api/me")
            self.assertIn(st, (200, 401))
            log = hub.read_log()
            self.assertNotIn("UnicodeEncodeError", log)
            self.assertIn("█", log)  # the QR code itself, in UTF-8
        finally:
            hub.stop()


if __name__ == "__main__":
    unittest.main()
