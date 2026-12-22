package local.stargate.app;

/** Base64 without android.util or java.util.Base64 (the latter needs API 26
 *  on Android, which we have, but this also runs in the desktop test). */
final class Base64Lite {
    private static final char[] A = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/".toCharArray();

    static String encode(byte[] d) {
        StringBuilder sb = new StringBuilder((d.length + 2) / 3 * 4);
        for (int i = 0; i < d.length; i += 3) {
            int b = (d[i] & 0xff) << 16 | (i + 1 < d.length ? (d[i + 1] & 0xff) << 8 : 0) | (i + 2 < d.length ? d[i + 2] & 0xff : 0);
            sb.append(A[b >> 18 & 63]).append(A[b >> 12 & 63]);
            sb.append(i + 1 < d.length ? A[b >> 6 & 63] : '=').append(i + 2 < d.length ? A[b & 63] : '=');
        }
        return sb.toString();
    }

    static byte[] decode(String s) {
        s = s.replaceAll("[^A-Za-z0-9+/]", "");
        int n = s.length() * 3 / 4;
        byte[] out = new byte[n];
        int o = 0, acc = 0, bits = 0;
        for (int i = 0; i < s.length(); i++) {
            acc = acc << 6 | "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/".indexOf(s.charAt(i));
            bits += 6;
            if (bits >= 8) { bits -= 8; if (o < n) out[o++] = (byte) (acc >> bits & 0xff); }
        }
        return o == n ? out : java.util.Arrays.copyOf(out, o);
    }
}
