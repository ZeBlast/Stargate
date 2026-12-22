package local.stargate.app;

import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;
import java.security.PrivateKey;
import java.security.PublicKey;
import java.security.Signature;

/** Just enough DER to write a PKCS#10 certificate request (CSR), so the
 *  app's private key can stay in the Android keystore: the hub signs the
 *  request and sends back a certificate. */
final class Der {
    private Der() {}

    static byte[] tlv(int tag, byte[] content) {
        ByteArrayOutputStream o = new ByteArrayOutputStream();
        o.write(tag);
        int n = content.length;
        if (n < 128) {
            o.write(n);
        } else {
            int bytes = n > 0xffffff ? 4 : n > 0xffff ? 3 : n > 0xff ? 2 : 1;
            o.write(0x80 | bytes);
            for (int i = bytes - 1; i >= 0; i--) o.write((n >> (8 * i)) & 0xff);
        }
        o.write(content, 0, n);
        return o.toByteArray();
    }

    static byte[] cat(byte[]... parts) {
        ByteArrayOutputStream o = new ByteArrayOutputStream();
        for (byte[] p : parts) o.write(p, 0, p.length);
        return o.toByteArray();
    }

    static byte[] seq(byte[]... parts) { return tlv(0x30, cat(parts)); }

    static byte[] oid(int... arcs) {
        ByteArrayOutputStream o = new ByteArrayOutputStream();
        o.write(arcs[0] * 40 + arcs[1]);
        for (int i = 2; i < arcs.length; i++) {
            int v = arcs[i];
            int len = 0;
            for (int t = v; t > 0; t >>= 7) len++;
            if (len == 0) len = 1;
            for (int k = len - 1; k >= 0; k--) o.write(((v >> (7 * k)) & 0x7f) | (k > 0 ? 0x80 : 0));
        }
        return tlv(0x06, o.toByteArray());
    }

    static final byte[] CN = oid(2, 5, 4, 3);
    static final byte[] ECDSA_SHA256 = oid(1, 2, 840, 10045, 4, 3, 2);
    static final byte[] RSA_SHA256 = oid(1, 2, 840, 113549, 1, 1, 11);

    /** The request, PEM-encoded. sigAlg: "SHA256withECDSA" or "SHA256withRSA". */
    static String csr(PublicKey pub, PrivateKey key, String cn, String sigAlg) throws Exception {
        byte[] name = seq(tlv(0x31, seq(CN, tlv(0x0c, cn.getBytes(StandardCharsets.UTF_8)))));
        byte[] info = seq(tlv(0x02, new byte[] {0}), name, pub.getEncoded(), new byte[] {(byte) 0xa0, 0});
        Signature s = Signature.getInstance(sigAlg);
        s.initSign(key);
        s.update(info);
        byte[] sig = s.sign();
        boolean ec = sigAlg.endsWith("ECDSA");
        byte[] alg = ec ? seq(ECDSA_SHA256) : seq(RSA_SHA256, new byte[] {0x05, 0});
        byte[] der = seq(info, alg, tlv(0x03, cat(new byte[] {0}, sig)));
        return pem("CERTIFICATE REQUEST", der);
    }

    static String pem(String label, byte[] der) {
        String b64 = Base64Lite.encode(der);
        StringBuilder sb = new StringBuilder("-----BEGIN " + label + "-----\n");
        for (int i = 0; i < b64.length(); i += 64) sb.append(b64, i, Math.min(b64.length(), i + 64)).append('\n');
        return sb.append("-----END ").append(label).append("-----\n").toString();
    }
}
