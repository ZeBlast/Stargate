"""The host check and away certificates."""
import os
import sys
import unittest

from hubtest import APP, Hub

sys.path.insert(0, APP)


class HostCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub()

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def test_own_addresses_allowed(self):
        h = self.hub
        for host in (f"127.0.0.1:{h.port}", f"localhost:{h.port}", f"[::1]:{h.port}"):
            self.assertEqual(h.request("GET", "/api/me", host=host)[0], 200, host)

    def test_other_ip_refused(self):
        h = self.hub
        for host in (f"192.0.2.99:{h.port}", f"10.9.9.9:{h.port}", "8.8.8.8", f"[2001:db8::1]:{h.port}"):
            self.assertEqual(h.request("GET", "/api/me", host=host)[0], 421, host)

    def test_other_name_refused(self):
        h = self.hub
        for host in ("evil.example", f"attacker.local:{h.port}", "127.0.0.1.evil.example"):
            self.assertEqual(h.request("GET", "/api/me", host=host)[0], 421, host)


class HostAllowedUnit(unittest.TestCase):
    def test_function(self):
        import stargate
        stargate.CFG = {"extra_hostnames": ["myhub.lan"], "bind": "0.0.0.0"}
        stargate._LOCAL_IPS.update(t=10 ** 12, ips=frozenset({"192.168.1.20"}))
        try:
            ok = stargate.host_allowed
            self.assertTrue(ok("192.168.1.20:8765"))
            self.assertTrue(ok("127.0.0.1"))
            self.assertTrue(ok("myhub.lan:8765"))
            self.assertTrue(ok("192.168.1.77:8765", local_ip="192.168.1.77"))  # the address the connection arrived on
            self.assertFalse(ok("192.168.1.1:8765"))  # the router, not us
            self.assertFalse(ok("192.168.1.77:8765", local_ip="192.168.1.20"))
            self.assertFalse(ok(None))
        finally:
            stargate._LOCAL_IPS.update(t=0)
            stargate.CFG = None


class AwayCertTests(unittest.TestCase):
    """The hub signs away-mode certificates only for away-mode addresses."""

    def test_sans_restricted(self):
        import ipaddress
        import tempfile
        import stargate
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import NameOID
        d = tempfile.mkdtemp()
        old = (stargate.SECRETS_DIR, stargate.CA_CERT, stargate.CA_KEY, stargate.SRV_CERT, stargate.SRV_KEY, stargate.CFG)
        stargate.SECRETS_DIR = d
        stargate.CA_CERT, stargate.CA_KEY = os.path.join(d, "ca.pem"), os.path.join(d, "ca-key.pem")
        stargate.SRV_CERT, stargate.SRV_KEY = os.path.join(d, "s.pem"), os.path.join(d, "sk.pem")
        stargate.CFG = {}
        try:
            stargate.ensure_certs()
            key = ec.generate_private_key(ec.SECP256R1())
            csr = (x509.CertificateSigningRequestBuilder()
                   .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "x")])).sign(key, hashes.SHA256()))
            pem = stargate.issue_away_cert(csr.public_bytes(serialization.Encoding.PEM).decode(), "Alex's Laptop", "192.168.1.50")
            cert = x509.load_pem_x509_certificates(pem.encode())[0]
            san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            ips = {str(i) for i in san.get_values_for_type(x509.IPAddress)}
            allowed = {"127.0.0.1", "192.168.1.50", "192.168.137.1"} | {f"172.20.10.{i}" for i in range(1, 15)}
            self.assertEqual(ips, allowed)
            self.assertNotIn("192.168.1.1", ips)
            self.assertEqual(set(san.get_values_for_type(x509.DNSName)), {"localhost", "alex-s-laptop.local"})
            days = (cert.not_valid_after_utc - cert.not_valid_before_utc).days
            self.assertLessEqual(days, 31)
            # A public address the laptop "connects from" isn't signed either.
            pem = stargate.issue_away_cert(csr.public_bytes(serialization.Encoding.PEM).decode(), "x", "8.8.8.8")
            cert = x509.load_pem_x509_certificates(pem.encode())[0]
            ips = {str(i) for i in cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
                   .get_values_for_type(x509.IPAddress)}
            self.assertNotIn("8.8.8.8", ips)
            self.assertTrue(all(ipaddress.ip_address(i).is_private for i in ips))
        finally:
            (stargate.SECRETS_DIR, stargate.CA_CERT, stargate.CA_KEY, stargate.SRV_CERT, stargate.SRV_KEY, stargate.CFG) = old


if __name__ == "__main__":
    unittest.main()
