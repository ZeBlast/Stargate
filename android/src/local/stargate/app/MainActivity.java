package local.stargate.app;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ContentValues;
import android.content.DialogInterface;
import android.content.Intent;
import android.net.Uri;
import android.net.http.SslCertificate;
import android.net.http.SslError;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.MediaStore;
import android.graphics.Color;
import android.graphics.drawable.ColorDrawable;
import android.view.Menu;
import android.view.MenuItem;
import android.view.View;
import android.view.Window;
import android.webkit.ClientCertRequest;
import android.webkit.JavascriptInterface;
import android.webkit.DownloadListener;
import android.webkit.SslErrorHandler;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Toast;

import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.security.cert.CertificateFactory;
import java.security.cert.X509Certificate;

import javax.net.ssl.HttpsURLConnection;

/** The hub's own web app, in a WebView that trusts only your hub's
 *  certificate and answers its certificate request with this phone's key. */
public class MainActivity extends Activity {
    static final int PICK = 1;
    WebView web;
    Hub hub;
    ValueCallback<Uri[]> pending;
    // The hub's page has this phone's actions under More › This phone
    // (it says so through StargateApp.hello), so Android's title bar and ⋮
    // menu go. They come back for a page that doesn't say so (an older hub)
    // and for the "can't reach your hub" page.
    volatile String pageUrl = "";
    volatile boolean helloSeen;
    final android.os.Handler ui = new android.os.Handler(android.os.Looper.getMainLooper());
    final Runnable noHello = new Runnable() {
        public void run() {
            if (!helloSeen && isHub(pageUrl)) {
                showBar(true);
                hub.p.edit().putBoolean("page_menu", false).apply();
            }
        }
    };

    boolean isHub(String url) {
        String base = hub.url();
        return url != null && !base.isEmpty() && url.startsWith(base + "/");
    }

    void showBar(boolean on) {
        android.app.ActionBar bar = getActionBar();
        if (bar == null) return;
        if (on) bar.show();
        else bar.hide();
    }

    /** What the page may ask of the app (window.StargateApp). Only the hub's
     *  own page: anything else loaded here is ignored. */
    final class Phone {
        @JavascriptInterface
        public void hello(int version) {
            if (!isHub(pageUrl)) return;
            helloSeen = true;
            ui.post(new Runnable() {
                public void run() {
                    ui.removeCallbacks(noHello);
                    showBar(false);
                    hub.p.edit().putBoolean("page_menu", true).apply();
                }
            });
        }

        /** The page's background colour, for the status and navigation bars. */
        @JavascriptInterface
        public void theme(final String bg, final boolean dark) {
            if (!isHub(pageUrl)) return;
            final int color;
            try {
                color = Color.parseColor(bg);
            } catch (Exception e) {
                return;
            }
            ui.post(new Runnable() {
                public void run() { paintBars(color, dark); }
            });
        }

        @JavascriptInterface
        public void action(final String what) {
            if (!isHub(pageUrl)) return;
            ui.post(new Runnable() {
                public void run() { act(what); }
            });
        }

        /** For More › This phone: whether photo backup is on and what's been sent. */
        @JavascriptInterface
        public String info() {
            if (!isHub(pageUrl)) return "{}";
            try {
                return Sent.of(MainActivity.this).stats().put("backup", hub.p.getBoolean("backup", false))
                        .put("version", Hub.VERSION).toString();
            } catch (Exception e) {
                return "{}";
            }
        }
    }

    void paintBars(int color, boolean dark) {
        Window w = getWindow();
        w.setStatusBarColor(color);
        w.setNavigationBarColor(color);
        int flags = w.getDecorView().getSystemUiVisibility();
        int light = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
        w.getDecorView().setSystemUiVisibility(dark ? flags & ~light : flags | light);
        android.app.ActionBar bar = getActionBar();
        if (bar != null) bar.setBackgroundDrawable(new ColorDrawable(color));
        web.setBackgroundColor(color);
    }

    /** The phone's own actions, from the page's menu or Android's. */
    void act(String what) {
        if ("clipboard".equals(what)) startActivity(new Intent(this, ClipActivity.class));
        else if ("wake".equals(what)) Wol.wakeWithToast(this);
        else if ("backup".equals(what)) {
            BackupJob.runNow(this);
            Toast.makeText(this, "Backing up new photos and videos…", Toast.LENGTH_SHORT).show();
        } else if ("reload".equals(what)) web.loadUrl(hub.url() + "/");
        else if ("settings".equals(what)) startActivity(new Intent(this, SettingsActivity.class));
        else if ("cache".equals(what)) {
            long n = clearViewCache(this, web);
            Toast.makeText(this, "Removed " + (n >= 1 << 20 ? (n >> 20) + " MB" : (n >> 10) + " KB")
                    + " that viewing left on this phone. Saved files in Downloads › Stargate aren't touched.", Toast.LENGTH_LONG).show();
        }
    }

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        hub = new Hub(this);
        if (!hub.paired()) {
            startActivity(new Intent(this, SetupActivity.class));
            finish();
            return;
        }
        web = new WebView(this);
        setContentView(web);
        if (hub.p.getBoolean("page_menu", false)) showBar(false);  // the page had the menu last time: no jump
        web.addJavascriptInterface(new Phone(), "StargateApp");
        // Nothing viewing left behind survives a restart. The
        // WebView's cache (app-private storage, only thumbnails: everything
        // else is sent "no-store") and the app's cache folder start empty.
        clearViewCache(this, web);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setUserAgentString(s.getUserAgentString() + " " + Hub.UA);
        web.setWebViewClient(new HubClient());
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> cb, FileChooserParams p) {
                pending = cb;
                Intent i = p.createIntent();
                i.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, p.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE);
                startActivityForResult(i, PICK);
                return true;
            }
        });
        web.setDownloadListener(new DownloadListener() {
            public void onDownloadStart(String url, String ua, String disposition, String mime, long length) {
                download(url, URLUtil.guessFileName(url, disposition, mime), mime);
            }
        });
        pageUrl = hub.url() + "/";  // the page may say hello before onPageStarted is heard
        web.loadUrl(hub.url() + "/");
        new Thread(new Runnable() {
            public void run() {
                hub.refreshInfo();
                final String warn = hub.versionWarning();  // checked on every start
                if (warn != null) runOnUiThread(new Runnable() {
                    public void run() { Toast.makeText(MainActivity.this, warn, Toast.LENGTH_LONG).show(); }
                });
            }
        }).start();
        BackupJob.schedule(this);
        BackupJob.runNow(this);  // opening the app runs this phone's pipelines straight away (on Wi-Fi)
        if (getSharedPreferences("hub", MODE_PRIVATE).getBoolean("agent", false)) AgentService.start(this);
    }

    class HubClient extends WebViewClient {
        @Override
        public void onReceivedClientCertRequest(WebView v, ClientCertRequest r) {
            try {
                if (r.getHost().equals(hub.host())) {
                    r.proceed(Keys.key(Keys.DEVICE), new X509Certificate[] {Keys.cert(Keys.DEVICE)});
                    return;
                }
            } catch (Exception ignored) { }
            r.ignore();
        }

        /** The hub's certificate is signed by its own authority, which Android
         *  doesn't know. Accept it only if that authority is the one saved at
         *  pairing, the dates are good and the address matched. */
        @Override
        public void onReceivedSslError(WebView v, SslErrorHandler h, SslError e) {
            try {
                if (e.hasError(SslError.SSL_IDMISMATCH) || e.hasError(SslError.SSL_EXPIRED)
                        || e.hasError(SslError.SSL_NOTYETVALID) || !Uri.parse(e.getUrl()).getHost().equals(hub.host())) {
                    h.cancel();
                    return;
                }
                X509Certificate leaf = x509(e.getCertificate());
                leaf.checkValidity();
                leaf.verify(hub.ca().getPublicKey());
                h.proceed();
            } catch (Exception ex) {
                h.cancel();
            }
        }

        @Override
        public void onPageStarted(WebView v, String url, android.graphics.Bitmap icon) {
            pageUrl = url == null ? "" : url;
            helloSeen = false;
            ui.removeCallbacks(noHello);
        }

        @Override
        public void onPageFinished(WebView v, String url) {
            pageUrl = url == null ? "" : url;
            // a page that hasn't said hello by now hasn't got the phone's menu
            if (isHub(url) && !helloSeen) ui.postDelayed(noHello, 4000);
        }

        @Override
        public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
            Uri u = r.getUrl();
            if (hub.host().equals(u.getHost())) return false;
            try { startActivity(new Intent(Intent.ACTION_VIEW, u)); } catch (Exception ignored) { }
            return true;
        }

        @Override
        public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError err) {
            if (!r.isForMainFrame()) return;
            CharSequence d = err.getDescription();
            String msg = d != null && d.toString().contains("CLIENT_AUTH")
                    ? "The hub turned this phone away. If it was removed under Devices, pair it again."
                    : "Can't reach your hub. Is it on, and is this phone on your home Wi-Fi?";
            showBar(true);  // the page's menu isn't here, so Android's is (Wake the hub, Reload)
            v.loadDataWithBaseURL(null, "<meta name=viewport content='width=device-width'><meta name=color-scheme content='light dark'>"
                    + "<style>body{font:16px sans-serif;padding:24px;background:#eef1fa;color:#0b1230}"
                    + "@media (prefers-color-scheme:dark){body{background:#04060f;color:#e8efff}}</style><body>"
                    + "<h2>Stargate</h2><p>" + msg + "</p><p>Use the menu at the top (⋮) to wake the hub or try again.</p>", "text/html", "utf-8", null);
        }
    }

    static X509Certificate x509(SslCertificate c) throws Exception {
        if (Build.VERSION.SDK_INT >= 29) return c.getX509Certificate();
        byte[] der = SslCertificate.saveState(c).getByteArray("x509-certificate");
        return (X509Certificate) CertificateFactory.getInstance("X.509").generateCertificate(new ByteArrayInputStream(der));
    }

    /** Empty this app's private cache (the WebView's HTTP
     *  cache lives there) and say how much it held. Saved files (Downloads ›
     *  Stargate) are elsewhere and never touched. */
    static long clearViewCache(android.content.Context ctx, WebView w) {
        File dir = ctx.getCacheDir();
        long n = treeBytes(dir);
        if (w != null) w.clearCache(true);
        File[] kids = dir.listFiles();
        if (kids != null) for (File k : kids) deleteTree(k);
        return n;
    }

    static long treeBytes(File f) {
        if (f == null) return 0;
        if (f.isFile()) return f.length();
        long n = 0;
        File[] kids = f.listFiles();
        if (kids != null) for (File k : kids) n += treeBytes(k);
        return n;
    }

    static void deleteTree(File f) {
        File[] kids = f.isDirectory() ? f.listFiles() : null;
        if (kids != null) for (File k : kids) deleteTree(k);
        f.delete();
    }

    /** Downloads need this phone's certificate and sign-in, which the system
     *  download manager doesn't have, so the app saves them itself. */
    void download(final String url, final String name, final String mime) {
        Toast.makeText(this, "Downloading " + name, Toast.LENGTH_SHORT).show();
        new Thread(new Runnable() {
            public void run() {
                String msg;
                try {
                    String path = Uri.parse(url).getEncodedPath() + (Uri.parse(url).getEncodedQuery() != null ? "?" + Uri.parse(url).getEncodedQuery() : "");
                    HttpsURLConnection c = hub.open("GET", path, Keys.DEVICE, null);
                    c.setReadTimeout(120000);
                    if (c.getResponseCode() != 200) throw new Exception("the hub answered " + c.getResponseCode());
                    save(MainActivity.this, c.getInputStream(), name, mime, null);
                    c.disconnect();
                    msg = "Saved " + name + " in Downloads";
                } catch (Exception e) {
                    msg = "Couldn't download " + name + ": " + e.getMessage();
                }
                final String m = msg;
                runOnUiThread(new Runnable() { public void run() { Toast.makeText(MainActivity.this, m, Toast.LENGTH_LONG).show(); } });
            }
        }).start();
    }

    /** Write a stream into Downloads/Stargate. Returns its SHA-256. */
    static String save(android.content.Context ctx, InputStream in, String name, String mime, Long mtimeMs) throws Exception {
        java.security.MessageDigest md = java.security.MessageDigest.getInstance("SHA-256");
        OutputStream out;
        Uri item = null;
        if (Build.VERSION.SDK_INT >= 29) {
            ContentValues v = new ContentValues();
            v.put(MediaStore.MediaColumns.DISPLAY_NAME, name);
            if (mime != null) v.put(MediaStore.MediaColumns.MIME_TYPE, mime);
            v.put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/Stargate");
            v.put(MediaStore.MediaColumns.IS_PENDING, 1);
            item = ctx.getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, v);
            out = ctx.getContentResolver().openOutputStream(item);
        } else {
            File dir = new File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS), "Stargate");
            dir.mkdirs();
            out = new FileOutputStream(new File(dir, name));
        }
        try {
            byte[] buf = new byte[256 * 1024];
            for (int n; (n = in.read(buf)) > 0; ) {
                out.write(buf, 0, n);
                md.update(buf, 0, n);
            }
        } finally {
            out.close();
            in.close();
        }
        if (item != null) {
            ContentValues v = new ContentValues();
            v.put(MediaStore.MediaColumns.IS_PENDING, 0);
            ctx.getContentResolver().update(item, v, null, null);
        }
        return Hub.hex(md.digest());
    }

    @Override
    protected void onActivityResult(int req, int res, Intent data) {
        if (req == PICK && pending != null) {
            pending.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(res, data));
            pending = null;
        }
    }

    @Override
    public void onBackPressed() {
        if (web != null && web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }

    @Override
    public boolean onCreateOptionsMenu(Menu m) {
        m.add(0, 1, 0, "Send clipboard");
        m.add(0, 2, 0, "Wake the hub");
        m.add(0, 3, 0, "Back up now");
        m.add(0, 4, 0, "Reload");
        m.add(0, 5, 0, "Phone settings");
        m.add(0, 6, 0, "Clear cache");
        return true;
    }

    @Override
    public boolean onOptionsItemSelected(MenuItem i) {
        String[] acts = {null, "clipboard", "wake", "backup", "reload", "settings", "cache"};
        int id = i.getItemId();
        if (id >= 1 && id < acts.length) {
            act(acts[id]);
            return true;
        }
        return super.onOptionsItemSelected(i);
    }
}
