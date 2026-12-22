"""Mutual TLS: every paired device and linked computer has its own certificate.

The hub's own certificate authority (the one phones already trust for the
hub's address) also signs a client certificate for each paired device and
each linked computer. With "client_certs" on (the default), the hub asks for
that certificate during the TLS handshake, before any web page or API code
runs, so a stolen sign-in cookie or link token is useless on its own.

  * Revoking: removing a device or unlinking a computer deletes its
    certificate's fingerprint from state.json. Every connection is checked
    against that list right after the handshake, and the device's open
    connections are closed at once.
  * Getting a certificate: right after pairing (a 15-minute window), the
    browser downloads a password-protected .p12 file to install; the
    Android app and linked computers send a certificate request (CSR)
    instead, so their private key never leaves them.
  * Losing it: open a pairing window on the hub (Pair a phone, or
    python stargate.py --pair). While it's open the hub lets devices without
    a certificate reach the pairing and certificate pages only.

Nothing here talks to the network: it makes keys and certificates, and the
TLS contexts the servers use.
"""
import datetime
import hashlib
import re
import secrets
import socket
import ssl
import threading
import time

from cryptography import x509  # type: ignore
from cryptography.hazmat.primitives import hashes, serialization  # type: ignore
from cryptography.hazmat.primitives.asymmetric import ec, rsa  # type: ignore
from cryptography.hazmat.primitives.serialization import pkcs12  # type: ignore
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID  # type: ignore

DEVICE_DAYS = 730          # phones and browsers: installed by hand, so they last two years
LINK_DAYS = 365            # linked computers renew their own automatically
LINK_RENEW_DAYS = 60
ENROLL_GRACE = 15 * 60     # after pairing: time to download and install the certificate
TRANSITION_DAYS = 14       # devices paired before certificates existed get this long to install one
P12_TTL = 15 * 60          # how long a made .p12 file can be downloaded

# Names used in the certificate's common name. A space keeps the name from
# looking like a host name, so the hub CA's name constraints (which limit it
# to home-network host names) don't apply to it.
KINDS = {"device": "Stargate device", "link": "Stargate computer"}


def load_ca(cert_path, key_path):
    with open(cert_path, "rb") as f:
        ca = x509.load_pem_x509_certificate(f.read())
    with open(key_path, "rb") as f:
        key = serialization.load_pem_private_key(f.read(), None)
    return ca, key


def common_name(kind, name):
    name = re.sub(r"\s+", " ", re.sub(r"[^\w .'()-]", "", str(name or ""), flags=re.UNICODE)).strip() or "unnamed"
    return f"{KINDS[kind]} {name}"[:64]


def fingerprint(cert):
    """SHA-256 of the certificate (DER), lowercase hex."""
    der = cert if isinstance(cert, (bytes, bytearray)) else cert.public_bytes(serialization.Encoding.DER)
    return hashlib.sha256(der).hexdigest()


def record(cert):
    """What state.json keeps about a certificate (no secrets)."""
    return {"fp": fingerprint(cert), "exp": int(cert.not_valid_after_utc.timestamp()),
            "issued": int(time.time())}


def _issue(ca, ca_key, public_key, cn, days):
    now = datetime.datetime.now(datetime.timezone.utc)
    return (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Stargate (home network)"),
                                     x509.NameAttribute(NameOID.COMMON_NAME, cn)]))
            .issuer_name(ca.subject).public_key(public_key)
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(hours=1))
            .not_valid_after(now + datetime.timedelta(days=days))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False,
                                         key_encipherment=isinstance(public_key, rsa.RSAPublicKey),
                                         data_encipherment=False, key_agreement=False, key_cert_sign=False,
                                         crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(public_key), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256()))


def issue_identity(ca_cert_path, ca_key_path, kind, name, days=DEVICE_DAYS):
    """A new key and certificate, made on the hub (for browsers, which
    install a .p12 file). RSA-2048: every phone and browser can import it."""
    ca, ca_key = load_ca(ca_cert_path, ca_key_path)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key, _issue(ca, ca_key, key.public_key(), common_name(kind, name), days), ca


def sign_csr(ca_cert_path, ca_key_path, csr_pem, kind, name, days):
    """Sign a certificate request from the Android app or a linked computer.
    Only its public key is used: the hub picks the name, use and lifetime."""
    if isinstance(csr_pem, str):
        csr_pem = csr_pem.encode()
    if len(csr_pem) > 16384:
        raise ValueError("certificate request too large")
    csr = x509.load_pem_x509_csr(csr_pem)
    if not csr.is_signature_valid:
        raise ValueError("certificate request signature is wrong")
    pub = csr.public_key()
    if isinstance(pub, rsa.RSAPublicKey):
        if pub.key_size < 2048:
            raise ValueError("key too small")
    elif isinstance(pub, ec.EllipticCurvePublicKey):
        if pub.curve.name not in ("secp256r1", "secp384r1"):
            raise ValueError("unsupported key type")
    else:
        raise ValueError("unsupported key type")
    ca, ca_key = load_ca(ca_cert_path, ca_key_path)
    return _issue(ca, ca_key, pub, common_name(kind, name), days)


def new_password():
    """Easy to type on a phone: four groups of four, no look-alike letters."""
    abc = "abcdefghjkmnpqrstuvwxyz23456789"
    return "-".join("".join(secrets.choice(abc) for _ in range(4)) for _ in range(4))


def to_p12(key, cert, ca, friendly, password):
    """A .p12 file in the older format (3DES, SHA-1 MAC) that Android,
    iPhone, Windows and macOS can all import. The password protects it in
    transit and in Downloads."""
    enc = (serialization.PrivateFormat.PKCS12.encryption_builder()
           .kdf_rounds(50000)
           .key_cert_algorithm(pkcs12.PBES.PBESv1SHA1And3KeyTripleDESCBC)
           .hmac_hash(hashes.SHA1())
           .build(password.encode()))
    return pkcs12.serialize_key_and_certificates(friendly.encode()[:64], key, cert, [ca], enc)


def make_csr(cn="Stargate computer"):
    """For a linked computer: a new key (kept on that computer) and a request
    for the hub to sign."""
    key = ec.generate_private_key(ec.SECP256R1())
    csr = (x509.CertificateSigningRequestBuilder()
           .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)]))
           .sign(key, hashes.SHA256()))
    key_pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())
    return key_pem, csr.public_bytes(serialization.Encoding.PEM).decode()


def cert_days_left(path):
    try:
        with open(path, "rb") as f:
            cert = x509.load_pem_x509_certificate(f.read())
    except (OSError, ValueError):
        return None
    return (cert.not_valid_after_utc - datetime.datetime.now(datetime.timezone.utc)).total_seconds() / 86400


def pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM).decode()


# ---------------------------------------------------------------- servers

def contexts(cert, key, client_ca=None):
    """The three TLS setups a server picks from for each connection:
    'none' (no client certificate asked), 'optional' (asked, checked if
    sent) and 'required' (no certificate, no connection)."""
    out = {}
    for mode, verify in (("none", ssl.CERT_NONE), ("optional", ssl.CERT_OPTIONAL), ("required", ssl.CERT_REQUIRED)):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(cert, key)
        if verify != ssl.CERT_NONE:
            if not client_ca:
                continue
            ctx.load_verify_locations(cafile=client_ca)
            ctx.verify_mode = verify
            # A new handshake (and certificate check) for every connection,
            # rather than resuming an earlier session.
            ctx.options |= ssl.OP_NO_TICKET
        out[mode] = ctx
    return out


def peer_fp(sock):
    try:
        der = sock.getpeercert(binary_form=True)
    except (ValueError, OSError, AttributeError):
        return None
    return fingerprint(der) if der else None


class Pending:
    """Made .p12 files, kept in memory only, for a short while."""

    def __init__(self, ttl=P12_TTL):
        self.ttl = ttl
        self.items = {}
        self.lock = threading.Lock()

    def put(self, owner, data, filename):
        nonce = secrets.token_urlsafe(18)
        with self.lock:
            now = time.time()
            self.items = {k: v for k, v in self.items.items() if v[3] > now and v[0] != owner}
            self.items[nonce] = (owner, data, filename, now + self.ttl)
        return nonce

    def get(self, nonce, owner):
        with self.lock:
            v = self.items.get(nonce)
            if not v or v[3] < time.time() or v[0] != owner:
                return None
            return v[1], v[2]

    def drop(self, owner):
        with self.lock:
            self.items = {k: v for k, v in self.items.items() if v[0] != owner}


class Connections:
    """Open connections by certificate, so removing a device closes them."""

    def __init__(self):
        self.lock = threading.Lock()
        self.by_fp = {}

    def add(self, fp, sock):
        if fp:
            with self.lock:
                self.by_fp.setdefault(fp, set()).add(sock)

    def remove(self, fp, sock):
        if fp:
            with self.lock:
                s = self.by_fp.get(fp)
                if s:
                    s.discard(sock)
                    if not s:
                        self.by_fp.pop(fp, None)

    def close(self, fps):
        with self.lock:
            socks = [s for fp in fps for s in self.by_fp.pop(fp, ())]
        for s in socks:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        return len(socks)
