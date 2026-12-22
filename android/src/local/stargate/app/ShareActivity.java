package local.stargate.app;

import android.app.Activity;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;

import org.json.JSONObject;
import android.os.Bundle;
import android.provider.OpenableColumns;
import android.widget.Toast;

import java.io.InputStream;
import java.io.OutputStream;
import java.util.ArrayList;

import javax.net.ssl.HttpsURLConnection;

/** Share sheet: files and photos shared to Stargate are uploaded to the
 *  hub's upload folder (through its landing zone, like any upload); text goes
 *  to the shared clipboard. */
public class ShareActivity extends Activity {
    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        Intent in = getIntent();
        if (in.getStringExtra(Intent.EXTRA_TEXT) != null && in.getParcelableExtra(Intent.EXTRA_STREAM) == null) {
            startActivity(new Intent(this, ClipActivity.class).putExtra(Intent.EXTRA_TEXT, in.getStringExtra(Intent.EXTRA_TEXT)));
            finish();
            return;
        }
        final ArrayList<Uri> uris = new ArrayList<Uri>();
        if (Intent.ACTION_SEND_MULTIPLE.equals(in.getAction())) {
            ArrayList<Uri> l = in.getParcelableArrayListExtra(Intent.EXTRA_STREAM);
            if (l != null) uris.addAll(l);
        } else if (in.getParcelableExtra(Intent.EXTRA_STREAM) != null) {
            uris.add((Uri) in.getParcelableExtra(Intent.EXTRA_STREAM));
        }
        Toast.makeText(this, "Sending " + uris.size() + " to your hub…", Toast.LENGTH_SHORT).show();
        new Thread(new Runnable() {
            public void run() {
                int ok = 0, had = 0;
                String err = null;
                Hub hub = new Hub(ShareActivity.this);
                for (Uri u : uris) {
                    try {
                        JSONObject a = upload(hub, u, hub.p.getString("upload_share", "Phone uploads"), null, null, null, false);
                        if ("already".equals(a.optString("outcome")) || "identical".equals(a.optString("outcome"))) had++;
                        else ok++;
                    } catch (Exception e) {
                        err = e.getMessage();
                    }
                }
                String done = (ok > 0 || had == 0 ? "Sent " + ok + " to your hub" : "")
                        + (had > 0 ? (ok > 0 ? "; " : "") + had + (had == 1 ? " was" : " were") + " already there, not sent again" : "");
                final String msg = err == null ? done : done + ", " + (uris.size() - ok - had) + " failed: " + err;
                runOnUiThread(new Runnable() {
                    public void run() {
                        Toast.makeText(getApplicationContext(), msg, Toast.LENGTH_LONG).show();
                        finish();
                    }
                });
            }
        }).start();
    }

    /** To any folder of the hub, with what to do if a file of that name is
     *  there ("skip" for pipelines). Returns the hub's answer.
     *
     *  Nothing is sent twice. A file on this phone's record (Sent)
     *  isn't sent again when `auto` (photo backup, pipelines): deleted on
     *  the hub on purpose stays deleted. And before sending, the hub is asked
     *  whether it has the file already, anywhere in its folders (moved or
     *  renamed since counts): first by name and size only, and only if it
     *  might, by the file's fingerprint (read here, nothing sent). Then the
     *  answer's "outcome" is "already" and "name" where it is. */
    static JSONObject upload(Hub hub, Uri u, String share, String folder, Long mtimeMs, String policy, boolean auto) throws Exception {
        return upload(hub, u, share, folder, mtimeMs, policy, auto, true);
    }

    /** anywhere: a copy anywhere on the hub counts (photo backup, the share
     *  sheet). A pipeline puts its own copy in its own place, so for it only
     *  that place counts, and its record is kept per place. */
    static JSONObject upload(Hub hub, Uri u, String share, String folder, Long mtimeMs, String policy, boolean auto,
                             boolean anywhere) throws Exception {
        android.content.ContentResolver cr = hub.ctx.getContentResolver();
        String name = "upload";
        long size = -1, modified = 0;
        Cursor c = cr.query(u, new String[] {OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE}, null, null, null);
        if (c != null) {
            if (c.moveToFirst()) {
                name = c.getString(0);
                if (!c.isNull(1)) size = c.getLong(1);
            }
            c.close();
        }
        try {  // the photo library knows when a file last changed; other apps' files may not say
            Cursor m = cr.query(u, new String[] {android.provider.MediaStore.MediaColumns.DATE_MODIFIED}, null, null, null);
            if (m != null) {
                if (m.moveToFirst() && !m.isNull(0)) modified = m.getLong(0);
                m.close();
            }
        } catch (Exception ignored) { }
        Sent sent = Sent.of(hub.ctx);
        String where = folder == null ? "" : folder;
        String key = Sent.key(u.buildUpon().clearQuery().build().toString(), size, modified)
                + (anywhere ? "" : "|to " + share + "/" + where);
        if (auto && size >= 0 && sent.has(key)) {
            return new JSONObject().put("status", "delivered").put("outcome", "already").put("name", name);
        }
        String sha = null;
        if (size > 0 && !"replace".equals(policy)) {
            try {
                JSONObject ask = new JSONObject().put("share", share).put("path", where).put("name", name).put("size", size)
                        .put("anywhere", anywhere);
                if (hub.json("POST", "/api/upload/check", ask).optBoolean("maybe")) {
                    sha = sha256(cr, u);
                    JSONObject have = hub.json("POST", "/api/upload/check", ask.put("sha256", sha)).optJSONObject("have");
                    if (have != null) {
                        String at = have.optString("path");
                        sent.add(key, name, size, sha, have.optString("share"), at, "already");
                        return new JSONObject().put("status", "delivered").put("outcome", "already").put("name", at)
                                .put("share", have.optString("share"));
                    }
                }
            } catch (Hub.HubError e) {
                if (e.status != 404) throw e;  // an older hub can't say: send it as before
            }
        }
        HttpsURLConnection h = hub.open("PUT", "/api/upload", Keys.DEVICE, null);
        h.setReadTimeout(120000);
        h.setDoOutput(true);
        h.setRequestProperty("Content-Type", "application/octet-stream");
        h.setRequestProperty("X-Name", Hub.enc(name));
        h.setRequestProperty("X-Share", Hub.enc(share));
        if (policy != null) h.setRequestProperty("X-Policy", policy);
        if (folder != null) h.setRequestProperty("X-Path", Hub.enc(folder));
        if (mtimeMs != null) h.setRequestProperty("X-Mtime", String.valueOf(mtimeMs));
        if (sha != null) h.setRequestProperty("X-Content-SHA256", sha);  // the hub checks it arrived whole
        if (size >= 0) h.setFixedLengthStreamingMode(size);
        else h.setChunkedStreamingMode(256 * 1024);  // the hub needs a length: it will refuse, and we say so
        InputStream in = cr.openInputStream(u);
        OutputStream out = h.getOutputStream();
        byte[] buf = new byte[256 * 1024];
        try {
            for (int n; (n = in.read(buf)) > 0; ) out.write(buf, 0, n);
        } finally {
            in.close();
            out.close();
        }
        JSONObject answer = Hub.read(h);
        h.disconnect();
        if (answer.optBoolean("ok") && size >= 0) {
            String got = answer.optString("sha256", sha);
            sent.add(key, name, size, got, share, joinPath(where, answer.optString("name", name)), answer.optString("outcome", answer.optString("status")));
        }
        return answer;
    }

    static String joinPath(String a, String b) {
        return a == null || a.isEmpty() ? b : a + "/" + b;
    }

    /** The file's SHA-256, read here on the phone. */
    static String sha256(android.content.ContentResolver cr, Uri u) throws Exception {
        java.security.MessageDigest md = java.security.MessageDigest.getInstance("SHA-256");
        InputStream in = cr.openInputStream(u);
        if (in == null) throw new java.io.IOException("Can't read that file");
        byte[] buf = new byte[256 * 1024];
        try {
            for (int n; (n = in.read(buf)) > 0; ) md.update(buf, 0, n);
        } finally {
            in.close();
        }
        StringBuilder s = new StringBuilder();
        for (byte x : md.digest()) s.append(String.format(java.util.Locale.US, "%02x", x));
        return s.toString();
    }
}
