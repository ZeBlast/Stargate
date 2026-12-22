package local.stargate.app;

import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;

import java.io.ByteArrayInputStream;
import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.KeyStore;
import java.security.PrivateKey;
import java.security.cert.Certificate;
import java.security.cert.CertificateFactory;
import java.security.cert.X509Certificate;
import java.security.spec.ECGenParameterSpec;

/** This phone's private keys live in the Android keystore and never leave
 *  it: one for the app (DEVICE), one for letting the hub browse folders (LINK). */
final class Keys {
    static final String DEVICE = "stargate-device";
    static final String LINK = "stargate-link";

    private Keys() {}

    static KeyStore store() throws Exception {
        KeyStore ks = KeyStore.getInstance("AndroidKeyStore");
        ks.load(null);
        return ks;
    }

    /** A new key, and a certificate request for the hub to sign. */
    static String newCsr(String alias, String cn) throws Exception {
        KeyPairGenerator g = KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, "AndroidKeyStore");
        g.initialize(new KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_SIGN)
                .setAlgorithmParameterSpec(new ECGenParameterSpec("secp256r1"))
                .setDigests(KeyProperties.DIGEST_NONE, KeyProperties.DIGEST_SHA256,
                        KeyProperties.DIGEST_SHA384, KeyProperties.DIGEST_SHA512)
                .build());
        KeyPair kp = g.generateKeyPair();
        return Der.csr(kp.getPublic(), kp.getPrivate(), cn, "SHA256withECDSA");
    }

    /** Store the certificate the hub signed, next to its key. */
    static void saveCert(String alias, String pem) throws Exception {
        KeyStore ks = store();
        PrivateKey k = (PrivateKey) ks.getKey(alias, null);
        ks.setKeyEntry(alias, k, null, new Certificate[] {parse(pem)});
    }

    static PrivateKey key(String alias) throws Exception {
        return (PrivateKey) store().getKey(alias, null);
    }

    static X509Certificate cert(String alias) throws Exception {
        return (X509Certificate) store().getCertificate(alias);
    }

    static boolean has(String alias) {
        try {
            X509Certificate c = cert(alias);
            return c != null && !c.getSubjectX500Principal().equals(c.getIssuerX500Principal());
        } catch (Exception e) {
            return false;
        }
    }

    static void delete(String alias) {
        try { store().deleteEntry(alias); } catch (Exception ignored) { }
    }

    static X509Certificate parse(String pem) throws Exception {
        CertificateFactory cf = CertificateFactory.getInstance("X.509");
        return (X509Certificate) cf.generateCertificate(new ByteArrayInputStream(pem.getBytes("US-ASCII")));
    }
}
