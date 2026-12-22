package local.stargate.app;

import android.content.Context;
import android.content.SharedPreferences;
import android.os.Build;
import android.webkit.CookieManager;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.Socket;
import java.net.URL;
import java.net.URLEncoder;
import java.security.KeyStore;
import java.security.MessageDigest;
import java.security.Principal;
import java.security.PrivateKey;
import java.security.cert.X509Certificate;

import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.KeyManager;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLEngine;
import javax.net.ssl.TrustManager;
import javax.net.ssl.TrustManagerFactory;
import javax.net.ssl.X509ExtendedKeyManager;
import javax.net.ssl.X509TrustManager;

/** The paired hub: its address, its certificate authority (the only one
 *  this app trusts for it), and HTTPS calls that show this phone's own
 *  certificate (mutual TLS) and its sign-in cookie. */
final class Hub {
    /** This app's version; the hub says its own when pairing and on every start. */
    static final String VERSION = "17.29";
    static final String UA = "Stargate-Android/" + VERSION + " (Android " + Build.VERSION.RELEASE + "; " + Build.MODEL + ")";
    static final String COOKIE = "stargate_session=";
    final Context ctx;
    final SharedPreferences p;

    Hub(Context c) {
        ctx = c.getApplicationContext();
        p = ctx.getSharedPreferences("hub", Context.MODE_PRIVATE);
    }

    String url() { return p.getString("url", ""); }
    boolean paired() { return !url().isEmpty() && Keys.has(Keys.DEVICE); }
    String host() { try { return new URL(url()).getHost(); } catch (Exception e) { return ""; } }

    X509Certificate ca() throws Exception { return Keys.parse(p.getString("ca", "")); }

    String cookie() {
        String all = CookieManager.getInstance().getCookie(url());
        if (all != null) {
            for (String part : all.split(";")) {
                part = part.trim();
                if (part.startsWith(COOKIE)) return part.substring(COOKIE.length());
            }
        }
        return "";
    }

    void setCookie(String value) {
        CookieManager cm = CookieManager.getInstance();
        cm.setCookie(url(), "stargate_session=" + value + "; Path=/; Secure; HttpOnly; SameSite=Strict");
        cm.flush();
    }

    // ------------------------------------------------------------ TLS
    static TrustManager[] trustOnly(X509Certificate ca) throws Exception {
        KeyStore ks = KeyStore.getInstance(KeyStore.getDefaultType());
        ks.load(null);
        ks.setCertificateEntry("hub-ca", ca);
        TrustManagerFactory f = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
        f.init(ks);
        return f.getTrustManagers();
    }

    /** Presents the keystore key `alias` when the hub asks for a certificate. */
    static KeyManager[] client(final String alias) throws Exception {
        final PrivateKey key = Keys.key(alias);
        final X509Certificate cert = Keys.cert(alias);
        if (key == null || cert == null) return null;
        return new KeyManager[] {new X509ExtendedKeyManager() {
            public String[] getClientAliases(String t, Principal[] i) { return new String[] {alias}; }
            public String chooseClientAlias(String[] t, Principal[] i, Socket s) { return alias; }
            public String chooseEngineClientAlias(String[] t, Principal[] i, SSLEngine e) { return alias; }
            public String[] getServerAliases(String t, Principal[] i) { return null; }
            public String chooseServerAlias(String t, Principal[] i, Socket s) { return null; }
            public X509Certificate[] getCertificateChain(String a) { return new X509Certificate[] {cert}; }
            public PrivateKey getPrivateKey(String a) { return key; }
        }};
    }

    SSLContext ssl(String alias) throws Exception {
        SSLContext c = SSLContext.getInstance("TLS");
        c.init(alias == null ? null : client(alias), trustOnly(ca()), null);
        return c;
    }

    // ------------------------------------------------------------ HTTP
    static final class HubError extends IOException {
        final int status;
        final JSONObject data;
        HubError(int status, JSONObject data) {
            super(data.optString("error", "The hub answered " + status));
            this.status = status;
            this.data = data;
        }
    }

    HttpsURLConnection open(String method, String path, String alias, String auth) throws Exception {
        HttpsURLConnection c = (HttpsURLConnection) new URL(url() + path).openConnection();
        c.setSSLSocketFactory(ssl(alias).getSocketFactory());
        c.setRequestMethod(method);
        c.setConnectTimeout(8000);
        c.setReadTimeout(60000);
        c.setUseCaches(false);
        c.setInstanceFollowRedirects(false);
        c.setRequestProperty("User-Agent", UA);
        c.setRequestProperty("X-Stargate", "1");
        if (auth != null) c.setRequestProperty("Authorization", auth);
        else {
            String ck = cookie();
            if (!ck.isEmpty()) c.setRequestProperty("Cookie", "stargate_session=" + ck);
        }
        return c;
    }

    JSONObject json(String method, String path, JSONObject body) throws Exception {
        return json(method, path, body, Keys.DEVICE, null);
    }

    JSONObject json(String method, String path, JSONObject body, String alias, String auth) throws Exception {
        HttpsURLConnection c = open(method, path, alias, auth);
        try {
            if (body != null) {
                byte[] b = body.toString().getBytes("UTF-8");
                c.setDoOutput(true);
                c.setRequestProperty("Content-Type", "application/json");
                c.setFixedLengthStreamingMode(b.length);
                OutputStream o = c.getOutputStream();
                o.write(b);
                o.close();
            }
            return read(c);
        } finally {
            c.disconnect();
        }
    }

    static JSONObject read(HttpsURLConnection c) throws Exception {
        int st = c.getResponseCode();
        InputStream in = st >= 400 ? c.getErrorStream() : c.getInputStream();
        String text = in == null ? "" : new String(readAll(in), "UTF-8");
        JSONObject j = text.trim().startsWith("{") ? new JSONObject(text) : new JSONObject();
        if (st >= 400) throw new HubError(st, j);
        return j;
    }

    static byte[] readAll(InputStream in) throws IOException {
        ByteArrayOutputStream o = new ByteArrayOutputStream();
        byte[] buf = new byte[65536];
        for (int n; (n = in.read(buf)) > 0; ) o.write(buf, 0, n);
        in.close();
        return o.toByteArray();
    }

    static String enc(String s) {
        try { return URLEncoder.encode(s, "UTF-8").replace("+", "%20"); } catch (Exception e) { return s; }
    }

    static String sha256(byte[] b) throws Exception { return hex(MessageDigest.getInstance("SHA-256").digest(b)); }

    static String hex(byte[] b) {
        StringBuilder sb = new StringBuilder();
        for (byte x : b) sb.append(String.format("%02x", x & 0xff));
        return sb.toString();
    }

    // ------------------------------------------------------------ pairing
    /** stargate://pair?u=https://192.168.1.20:8765&t=TOKEN&f=FINGERPRINT */
    void pair(String hubUrl, String token, String fp, String name) throws Exception {
        if (!hubUrl.startsWith("https://") || fp == null || fp.length() < 32) throw new IOException("This isn't a Stargate pairing code for the app.");
        // 1. Fetch the hub's certificate authority and check it against the
        //    fingerprint in the code, so a look-alike on the network can't pose as the hub.
        HttpsURLConnection c = (HttpsURLConnection) new URL(hubUrl + "/ca.crt").openConnection();
        SSLContext any = SSLContext.getInstance("TLS");
        any.init(null, new TrustManager[] {new X509TrustManager() {
            public void checkClientTrusted(X509Certificate[] ch, String a) { }
            public void checkServerTrusted(X509Certificate[] ch, String a) { }
            public X509Certificate[] getAcceptedIssuers() { return new X509Certificate[0]; }
        }}, null);
        c.setSSLSocketFactory(any.getSocketFactory());
        c.setHostnameVerifier(new javax.net.ssl.HostnameVerifier() {
            public boolean verify(String h, javax.net.ssl.SSLSession s) { return true; }  // only for this one download, checked below
        });
        c.setConnectTimeout(8000);
        byte[] der = readAll(c.getInputStream());
        c.disconnect();
        if (!sha256(der).startsWith(fp.toLowerCase())) throw new IOException("The hub's certificate doesn't match the pairing code. Not pairing.");
        String pem = Der.pem("CERTIFICATE", der);
        p.edit().putString("url", hubUrl).putString("ca", pem).apply();
        // 2. From here on every call checks the hub's certificate properly.
        JSONObject r = new JSONObject().put("token", token);
        HttpsURLConnection rc = open("POST", "/api/pair/redeem", null, null);
        byte[] b = r.toString().getBytes("UTF-8");
        rc.setDoOutput(true);
        rc.setRequestProperty("Content-Type", "application/json");
        rc.getOutputStream().write(b);
        JSONObject redeemed = read(rc);
        p.edit().putString("hub_version", redeemed.optString("version", "")).putString("role", redeemed.optString("role", "full")).apply();
        String set = rc.getHeaderField("Set-Cookie");
        rc.disconnect();
        if (set == null || !set.startsWith("stargate_session=")) throw new IOException("The hub didn't sign this phone in.");
        setCookie(set.substring(COOKIE.length(), set.indexOf(';') > 0 ? set.indexOf(';') : set.length()));
        // 3. This phone's own certificate: key made here, hub signs the request.
        String csr = Keys.newCsr(Keys.DEVICE, "Stargate app " + name);
        JSONObject cert = json("POST", "/api/cert/csr", new JSONObject().put("csr", csr), null, null);
        Keys.saveCert(Keys.DEVICE, cert.getString("cert"));
        refreshInfo();
    }

    /** The hub's name and network card address (for Wake-on-LAN), saved while it's on. */
    void refreshInfo() {
        try {
            JSONObject i = json("GET", "/api/hub/info", null);
            SharedPreferences.Editor e = p.edit().putString("name", i.optString("name"))
                    .putString("upload_share", i.optString("upload_share", "Phone uploads"))
                    .putString("hub_version", i.optString("version", ""))
                    .putString("role", i.optString("role", "full"));
            if (i.optJSONArray("macs") != null && i.getJSONArray("macs").length() > 0 && !p.getBoolean("mac_custom", false))
                e.putString("mac", i.getJSONArray("macs").getString(0));
            e.apply();
        } catch (Exception ignored) { }
    }

    /** A warning when the hub runs another major version, else null. */
    String versionWarning() {
        if (!p.contains("hub_version")) return null;  // not asked yet
        String theirs = p.getString("hub_version", "");
        if (theirs.isEmpty()) return "Your hub runs an older Stargate (before 14) than this app (" + VERSION + "). Update the hub, or install the app that came with it.";
        if (!theirs.split("\\.")[0].equals(VERSION.split("\\.")[0]))
            return "This app is Stargate " + VERSION + " but your hub runs " + theirs + ". Some things may not work until both are the same version.";
        return null;
    }

    /** Is this a home-network address (or this phone)? Names that aren't
     *  local (.local, .lan, .home.arpa) count as not private. */
    /** 100.64.0.0/10 and fd7a:115c:a1e0::/48, where Tailscale and Headscale put devices (the tailnet). */
    static boolean overlayHost(String host) {
        if (host == null) return false;
        String h = host.toLowerCase().replaceAll("^\\[|\\]$", "");
        java.util.regex.Matcher m = java.util.regex.Pattern.compile("^(\\d+)\\.(\\d+)\\.(\\d+)\\.(\\d+)$").matcher(h);
        if (m.matches()) {
            int a = Integer.parseInt(m.group(1)), b = Integer.parseInt(m.group(2));
            return a == 100 && b >= 64 && b <= 127;
        }
        return h.startsWith("fd7a:115c:a1e0:");
    }

    static boolean privateHost(String host) {
        if (host == null) return false;
        String h = host.toLowerCase().replaceAll("^\\[|\\]$", "");
        if (h.endsWith(".local") || h.endsWith(".lan") || h.endsWith(".home.arpa") || h.equals("localhost")) return true;
        java.util.regex.Matcher m = java.util.regex.Pattern.compile("^(\\d+)\\.(\\d+)\\.(\\d+)\\.(\\d+)$").matcher(h);
        if (m.matches()) {
            int a = Integer.parseInt(m.group(1)), b = Integer.parseInt(m.group(2));
            return a == 10 || a == 127 || (a == 172 && b >= 16 && b <= 31) || (a == 192 && b == 168)
                    || (a == 100 && b >= 64 && b <= 127) || (a == 169 && b == 254);
        }
        if (h.contains(":")) return h.equals("::1") || h.startsWith("fc") || h.startsWith("fd") || h.startsWith("fe8")
                || h.startsWith("fe9") || h.startsWith("fea") || h.startsWith("feb");
        return false;
    }

    void unpair() {
        Keys.delete(Keys.DEVICE);
        Keys.delete(Keys.LINK);
        CookieManager.getInstance().removeAllCookies(null);
        CookieManager.getInstance().flush();
        p.edit().clear().apply();
    }
}
