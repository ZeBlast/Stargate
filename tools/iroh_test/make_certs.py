"""Make a Stargate-style CA (same name constraints as ensure_certs) and relay certs."""
import datetime, ipaddress, sys, os
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
out = sys.argv[1]; os.makedirs(out, exist_ok=True)
PRIVATE_NETS = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "169.254.0.0/16",
                "100.64.0.0/10", "fc00::/7", "fe80::/10", "::1/128"]
now = datetime.datetime.now(datetime.timezone.utc)
def key_pem(k): return k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
def ca(constrained):
    k = ec.generate_private_key(ec.SECP256R1())
    n = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Stargate local CA test" if constrained else "Stargate friends CA test")])
    b = (x509.CertificateBuilder().subject_name(n).issuer_name(n).public_key(k.public_key())
         .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
         .not_valid_after(now + datetime.timedelta(days=3650))
         .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
         .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
         .add_extension(x509.SubjectKeyIdentifier.from_public_key(k.public_key()), critical=False))
    if constrained:
        b = b.add_extension(x509.NameConstraints(
            permitted_subtrees=[x509.DNSName(d) for d in ("localhost", "local")]
            + [x509.IPAddress(ipaddress.ip_network(x)) for x in PRIVATE_NETS], excluded_subtrees=None), critical=True)
    return k, b.sign(k, hashes.SHA256())
def leaf(cak, cac, ips, name):
    k = ec.generate_private_key(ec.SECP256R1())
    c = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Stargate")]))
         .issuer_name(cac.subject).public_key(k.public_key()).serial_number(x509.random_serial_number())
         .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=397))
         .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(i)) for i in ips]), critical=False)
         .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
         .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
         .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(cak.public_key()), critical=False)
         .sign(cak, hashes.SHA256()))
    open(f"{out}/{name}.key", "wb").write(key_pem(k))
    open(f"{out}/{name}.crt", "wb").write(c.public_bytes(serialization.Encoding.PEM) + cac.public_bytes(serialization.Encoding.PEM))
k1, c1 = ca(True); open(f"{out}/stargate-ca.pem", "wb").write(c1.public_bytes(serialization.Encoding.PEM))
leaf(k1, c1, ["127.0.0.1"], "relay-local")
leaf(k1, c1, ["127.0.0.1", "203.0.113.5"], "relay-public")   # public address: outside the CA's constraints
print("ok")
# A separate CA for a hub's relay: no name constraints, because a relay for
# friends sits at a public address. Friends pin this CA (relay_trust_roots).
k2, c2 = ca(False); open(f"{out}/relay-ca.pem", "wb").write(c2.public_bytes(serialization.Encoding.PEM))
leaf(k2, c2, ["198.51.100.1", "127.0.0.1"], "relay-own")
leaf(k1, c1, ["198.51.100.1"], "relay-phoneca")   # phone CA vouching for a public address: should be refused
print("relay certs ok")
