"""Mutual TLS: device and link certificates.

The hub listens on every address here and the "phone" connects from the
test machine's own non-loopback address, because connections from this
computer itself (loopback) don't need a certificate."""
import http.client
import json
import os
import socket
import ssl
import sys
import tempfile
import time
import unittest

from hubtest import APP, Hub, wait_for

sys.path.insert(0, APP)


def lan_addr():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))  # no packet is sent
        ip = s.getsockname()[0]
    finally:
        s.close()
    return None if ip.startswith("127.") else ip


LAN = lan_addr()


@unittest.skipUnless(LAN, "needs a non-loopback address")
class MutualTLS(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.h = Hub({"bind": "0.0.0.0"})
        cls.tmp = tempfile.mkdtemp(prefix="stargate-mtls-")

    @classmethod
    def tearDownClass(cls):
        cls.h.stop()

    # helpers -----------------------------------------------------------
    def close_windows(self):
        """No pairing window or link code open (the hub opens one at first start)."""
        path = os.path.join(self.h.home, ".secrets", "state.json")
        st = self.h.state()
        st["pairing"], st["link_codes"] = {}, {}
        for d in st["devices"].values():
            d.pop("enroll_until", None)
        # The hub reads this file while it runs: write it whole, then swap it in
        # (on Windows, retrying while the hub has it open for a moment).
        tmp = path + ".test.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f)
        for _ in range(50):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                time.sleep(0.05)
        else:
            os.replace(tmp, path)
        time.sleep(0.05)

    def lan(self, method, path, body=None, cert=None, cookie="", conn=None):
        ctx = self.h.ctx(*(cert or (None, None)), check_hostname=False)
        return self.h.request(method, path, body, cookie=cookie, ctx=ctx, addr=LAN, conn=conn)

    def owner(self):
        """The hub's own browser (loopback): signed in, PIN just typed."""
        return self.h.login()

    def pair_phone(self):
        self.owner()
        st, obj, _ = self.h.post("/api/pair/new")
        self.assertEqual(st, 200, obj)
        tok = obj["url"].rsplit("/", 1)[1]
        st, obj, r = self.lan("POST", "/api/pair/redeem", {"token": tok})
        self.assertEqual(st, 200, obj)
        return r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]

    def install(self, cookie, name, cert=None):
        """What the phone does: get the .p12, open it with the password."""
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.serialization import pkcs12
        st, obj, _ = self.lan("POST", "/api/cert/new", {}, cookie=cookie, cert=cert)
        self.assertEqual(st, 200, obj)
        r, data = self.h.request("GET", obj["url"], cookie=cookie, addr=LAN, raw=True,
                                 ctx=self.h.ctx(*(cert or (None, None)), check_hostname=False))
        self.assertEqual(r.status, 200)
        self.assertEqual(r.getheader("Content-Type"), "application/x-pkcs12")
        key, cert, extra = pkcs12.load_key_and_certificates(data, obj["password"].encode())
        cp, kp = os.path.join(self.tmp, name + ".crt"), os.path.join(self.tmp, name + ".key")
        with open(cp, "wb") as f:
            f.write(cert.public_bytes(serialization.Encoding.PEM))
        with open(kp, "wb") as f:
            f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()))
        return (cp, kp), cert

    def refused(self, cert=None):
        try:
            st, obj, _ = self.lan("GET", "/api/me", cert=cert)
        except (ssl.SSLError, ConnectionError, http.client.HTTPException, OSError):
            return True
        return False

    # tests -------------------------------------------------------------
    def test_1_no_certificate_no_connection(self):
        # just after start the hub may still be saving the window it opened:
        # close it again until it stays closed
        self.assertTrue(wait_for(lambda: self.close_windows() or self.refused(), timeout=15))
        # The hub's own computer still gets in without one.
        st, obj, _ = self.h.request("GET", "/api/me", cookie="")
        self.assertEqual(st, 200)
        self.assertEqual(obj["cert"]["required"], True)

    def test_2_pair_install_connect(self):
        self.close_windows()
        cookie = self.pair_phone()
        # Just paired: no certificate yet, so only pairing and certificate pages.
        st, obj, _ = self.lan("GET", "/api/me", cookie=cookie)
        self.assertTrue(obj["authed"])
        self.assertTrue(obj["cert"]["can_get"])
        self.assertFalse(obj["cert"]["present"])
        st, obj, _ = self.lan("GET", "/api/shares", cookie=cookie)
        self.assertEqual(st, 403)
        self.assertTrue(obj.get("cert"))
        cert, x = self.install(cookie, "phone")
        self.assertIn(" ", x.subject.rfc4514_string())  # a name, not a host name
        st, obj, _ = self.lan("GET", "/api/shares", cookie=cookie, cert=cert)
        self.assertEqual(st, 200, obj)
        st, obj, _ = self.lan("GET", "/api/me", cookie=cookie, cert=cert)
        self.assertTrue(obj["cert"]["present"])
        # Using it ends the enrolment window; without it the door is shut again.
        self.close_windows()
        self.assertTrue(self.refused())
        self.assertFalse(self.refused(cert))
        # A certificate alone isn't a sign-in: the cookie still is.
        st, obj, _ = self.lan("GET", "/api/shares", cookie="", cert=cert)
        self.assertEqual(st, 401)

    def test_3_logout_keeps_certificate_pin_brings_device_back(self):
        self.close_windows()
        cookie = self.pair_phone()
        cert, _ = self.install(cookie, "phone3")
        self.close_windows()
        dev = cookie.split(".", 1)[0]
        st, _, _ = self.lan("POST", "/api/logout", {}, cookie=cookie, cert=cert)
        self.assertEqual(st, 200)
        self.assertIn(dev, self.h.state()["devices"])
        st, obj, r = self.lan("POST", "/api/login", {"pin": "482913"}, cert=cert)
        self.assertEqual(st, 200, obj)
        new = r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]
        self.assertEqual(new.split(".", 1)[0], dev)  # the same device, not a new one

    def test_4_removing_a_device_cuts_it_off_at_once(self):
        self.close_windows()
        cookie = self.pair_phone()
        cert, _ = self.install(cookie, "phone4")
        self.close_windows()
        conn = http.client.HTTPSConnection(LAN, self.h.port, context=self.h.ctx(*cert, check_hostname=False), timeout=10)
        st, obj, _ = self.lan("GET", "/api/shares", cookie=cookie, conn=conn)
        self.assertEqual(st, 200)
        self.owner()
        st, obj, _ = self.h.post("/api/devices/revoke", {"id": cookie.split(".", 1)[0]})
        self.assertEqual(st, 200, obj)
        with self.assertRaises((ssl.SSLError, ConnectionError, http.client.HTTPException, OSError)):
            self.lan("GET", "/api/shares", cookie=cookie, conn=conn)  # the open connection was closed
        self.assertTrue(self.refused(cert))                          # and a new one is turned away

    def test_5_new_certificate_needs_pin_after_enrolment(self):
        self.close_windows()
        cookie = self.pair_phone()
        cert, _ = self.install(cookie, "phone5")
        self.close_windows()
        st, obj, _ = self.lan("POST", "/api/cert/new", {}, cookie=cookie, cert=cert)
        self.assertEqual(st, 403)
        self.assertTrue(obj.get("stepup"))
        st, obj, _ = self.lan("POST", "/api/stepup", {"pin": "482913"}, cookie=cookie, cert=cert)
        self.assertEqual(st, 200)
        cert2, _ = self.install(cookie, "phone5b", cert=cert)
        self.close_windows()
        st, _, _ = self.lan("GET", "/api/shares", cookie=cookie, cert=cert2)
        self.assertEqual(st, 200)
        # once the new one is in use, the old one stops working
        self.assertTrue(self.refused(cert))

    def test_6_app_sends_a_csr(self):
        import stargate_mtls
        from cryptography import x509
        self.close_windows()
        cookie = self.pair_phone()
        key_pem, csr = stargate_mtls.make_csr("ignored, the hub names it")
        st, obj, _ = self.lan("POST", "/api/cert/csr", {"csr": csr}, cookie=cookie)
        self.assertEqual(st, 200, obj)
        c = x509.load_pem_x509_certificate(obj["cert"].encode())
        self.assertIn("Stargate device", c.subject.rfc4514_string())
        cp, kp = os.path.join(self.tmp, "app.crt"), os.path.join(self.tmp, "app.key")
        open(cp, "w").write(obj["cert"])
        open(kp, "wb").write(key_pem)
        self.close_windows()
        st, _, _ = self.lan("GET", "/api/shares", cookie=cookie, cert=(cp, kp))
        self.assertEqual(st, 200)
        # a bad request is refused
        st, obj, _ = self.lan("POST", "/api/cert/csr", {"csr": "-----BEGIN CERTIFICATE REQUEST-----\nAAAA\n"},
                              cookie=cookie, cert=(cp, kp))
        self.assertEqual(st, 403)  # past enrolment: PIN first

    def test_8_guest_link_opens_only_the_guest_page(self):
        """A guest has no certificate. While a guest link is live the
        handshake lets certificate-less connections finish, but they reach
        only /g/; everything else still needs a certificate."""
        self.close_windows()
        self.assertTrue(self.refused())
        self.owner()
        st, link, _ = self.h.post("/api/guests/new", {"share": "Pictures", "path": "", "for": "1h"})
        self.assertEqual(st, 200, link)
        try:
            st, obj, r = self.lan("POST", "/g/api/open", {"t": link["url"].split("#t=")[1]})
            self.assertEqual(st, 200, obj)
            gck = r.getheader("Set-Cookie").split(";", 1)[0]
            ctx = self.h.ctx(check_hostname=False)
            st, obj, _ = self.h.request("POST", "/g/api/list", {"path": ""}, cookie="", headers={"Cookie": gck},
                                        ctx=ctx, addr=LAN)
            self.assertEqual(st, 200, obj)
            st, obj, _ = self.lan("GET", "/api/shares")
            self.assertEqual((st, obj.get("cert")), (403, True))
        finally:
            self.h.post("/api/guests/revoke", {"id": link["id"]})
        self.assertTrue(self.refused())

    def test_7_linked_computer_certificate(self):
        import stargate_mtls
        self.close_windows()
        self.owner()
        st, obj, _ = self.h.post("/api/links/new")
        self.assertEqual(st, 200, obj)
        import stargate_link
        _, code, _ = stargate_link.parse_link_code(obj["code"])
        key_pem, csr = stargate_mtls.make_csr()
        st, obj, _ = self.lan("POST", "/link/join", {"code": code, "name": "Laptop", "csr": csr})
        self.assertEqual(st, 200, obj)
        self.assertIn("BEGIN CERTIFICATE", obj["cert"])
        lid, tok = obj["id"], obj["token"]
        cp, kp = os.path.join(self.tmp, "link.crt"), os.path.join(self.tmp, "link.key")
        open(cp, "w").write(obj["cert"])
        open(kp, "wb").write(key_pem)
        self.close_windows()
        auth = {"Authorization": f"Link {lid}.{tok}"}
        ctx = self.h.ctx(cp, kp, check_hostname=False)
        st, obj, _ = self.h.request("POST", "/link/hello", b"", ctx=ctx, addr=LAN, headers=auth)
        self.assertEqual(st, 200, obj)
        # the token alone (no certificate) doesn't get through any more
        self.assertTrue(self.refused())
        # a device's certificate with the link's token is refused too
        cookie = self.pair_phone()
        dcert, _ = self.install(cookie, "phone7")
        st, obj, _ = self.h.request("POST", "/link/hello", b"", ctx=self.h.ctx(*dcert, check_hostname=False),
                                    addr=LAN, headers=auth)
        self.assertEqual(st, 401)
        # unlinking revokes the link's certificate
        self.owner()
        st, _, _ = self.h.post("/api/links/remove", {"id": lid})
        self.assertEqual(st, 200)
        self.close_windows()
        self.assertTrue(self.refused((cp, kp)))


@unittest.skipUnless(LAN, "needs a non-loopback address")
class DriveCertificates(MutualTLS):
    """The network drive asks for the same device certificate."""

    @classmethod
    def setUpClass(cls):
        cls.h = Hub({"bind": "0.0.0.0", "network_drive": True})
        cls.tmp = tempfile.mkdtemp(prefix="stargate-mtls-")

    def drive(self, cert=None):
        ctx = self.h.ctx(*(cert or (None, None)), check_hostname=False)
        c = http.client.HTTPSConnection(LAN, self.h.drive_port, context=ctx, timeout=10)
        c.request("PROPFIND", "/", headers={"Depth": "0", "Host": f"{LAN}:{self.h.drive_port}"})
        r = c.getresponse()
        r.read()
        return r.status

    def test_drive(self):
        def up():
            try:
                socket.create_connection(("127.0.0.1", self.h.drive_port), timeout=0.5).close()
                return True
            except OSError:
                return False
        wait_for(up)
        self.close_windows()
        with self.assertRaises((ssl.SSLError, ConnectionError, http.client.HTTPException, OSError)):
            self.drive()
        cookie = self.pair_phone()
        cert, _ = self.install(cookie, "laptop-drive")
        self.close_windows()
        self.assertEqual(self.drive(cert), 401)  # through to the drive password prompt
        self.owner()
        self.h.post("/api/devices/revoke", {"id": cookie.split(".", 1)[0]})
        with self.assertRaises((ssl.SSLError, ConnectionError, http.client.HTTPException, OSError)):
            self.drive(cert)


for _n in [n for n in dir(MutualTLS) if n.startswith("test_")]:
    setattr(DriveCertificates, _n, None)  # only the drive test runs in this class


class TransitionAndOff(unittest.TestCase):
    """Devices paired before certificates: 14 days to get one."""

    @unittest.skipUnless(LAN, "needs a non-loopback address")
    def test_older_devices_get_time(self):
        h = Hub({"bind": "0.0.0.0", "client_certs_since": int(time.time())})
        try:
            path = os.path.join(h.home, ".secrets", "state.json")
            st = h.state()
            st["pairing"] = {}
            st["devices"]["0ld0ld00"] = {"name": "Old phone", "token_hash": "x", "created": int(time.time()) - 86400,
                                          "last_seen": int(time.time()), "tok_at": int(time.time()), "ip": LAN}
            with open(path, "w") as f:
                json.dump(st, f)
            ctx = h.ctx(check_hostname=False)
            stc, obj, _ = h.request("GET", "/api/me", ctx=ctx, addr=LAN, cookie="")
            self.assertEqual(stc, 200)
            self.assertIn("transition_until", obj["cert"])
        finally:
            h.stop()

    @unittest.skipUnless(LAN, "needs a non-loopback address")
    def test_turned_off(self):
        h = Hub({"bind": "0.0.0.0", "client_certs": False})
        try:
            path = os.path.join(h.home, ".secrets", "state.json")
            st = h.state()
            st["pairing"] = {}
            with open(path, "w") as f:
                json.dump(st, f)
            stc, obj, _ = h.request("GET", "/api/me", ctx=h.ctx(check_hostname=False), addr=LAN, cookie="")
            self.assertEqual(stc, 200)
            self.assertFalse(obj["cert"]["required"])
        finally:
            h.stop()

    def test_loopback_exemption_can_be_turned_off(self):
        """By default this computer itself needs no certificate; with
        client_certs_loopback it does. Runs without a LAN address too."""
        h = Hub({"client_certs_loopback": True})
        try:
            path = os.path.join(h.home, ".secrets", "state.json")
            st = h.state()
            st["pairing"], st["link_codes"] = {}, {}
            with open(path, "w") as f:
                json.dump(st, f)
            def refused():  # once the hub has read the changed state (a slow runner takes a moment)
                try:
                    h.request("GET", "/api/me", cookie="")
                except (ssl.SSLError, ConnectionError, http.client.HTTPException, OSError):
                    return True
                return False
            self.assertTrue(wait_for(refused, timeout=15), "this computer still got in without a certificate")
        finally:
            h.stop()
        h = Hub()
        try:
            st, obj, _ = h.request("GET", "/api/me", cookie="")
            self.assertEqual(st, 200)
            self.assertTrue(obj["cert"]["local"])
        finally:
            h.stop()

    def test_p12_opens_with_its_password_only(self):
        import stargate_mtls
        from cryptography.hazmat.primitives.serialization import pkcs12
        d = tempfile.mkdtemp()
        import datetime
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import NameOID
        k = ec.generate_private_key(ec.SECP256R1())
        n = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test CA")])
        now = datetime.datetime.now(datetime.timezone.utc)
        ca = (x509.CertificateBuilder().subject_name(n).issuer_name(n).public_key(k.public_key())
              .serial_number(1).not_valid_before(now).not_valid_after(now + datetime.timedelta(days=9))
              .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True).sign(k, hashes.SHA256()))
        cp, kp = os.path.join(d, "ca.pem"), os.path.join(d, "ca-key.pem")
        open(cp, "wb").write(ca.public_bytes(serialization.Encoding.PEM))
        open(kp, "wb").write(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                             serialization.NoEncryption()))
        key, cert, ca2 = stargate_mtls.issue_identity(cp, kp, "device", "Alex's Pixel <script>")
        self.assertEqual(cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value,
                         "Stargate device Alex's Pixel script")
        pw = stargate_mtls.new_password()
        self.assertRegex(pw, r"^[a-z2-9]{4}(-[a-z2-9]{4}){3}$")
        data = stargate_mtls.to_p12(key, cert, ca2, "x", pw)
        self.assertIsNotNone(pkcs12.load_key_and_certificates(data, pw.encode())[0])
        with self.assertRaises(ValueError):
            pkcs12.load_key_and_certificates(data, b"wrong")


if __name__ == "__main__":
    unittest.main()
