package local.stargate.app;

import android.content.ContentResolver;
import android.database.Cursor;
import android.graphics.Bitmap;
import android.graphics.Point;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.os.ParcelFileDescriptor;
import android.os.StatFs;
import android.provider.DocumentsContract;
import android.provider.DocumentsContract.Document;
import android.util.Size;
import android.webkit.MimeTypeMap;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.FileInputStream;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.URLEncoder;
import java.security.MessageDigest;
import java.text.SimpleDateFormat;
import java.util.Arrays;
import java.util.Date;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Iterator;
import java.util.Locale;
import java.util.Map;

import javax.net.ssl.HttpsURLConnection;

/** Lets the hub browse the folders you picked on this phone, the same way it
 *  browses a linked computer: this phone keeps a connection open to the hub
 *  and answers its requests. It only ever READS: it lists, shows thumbnails,
 *  gives file details and sends copies. It opens no port on the phone. */
final class Agent {
    static final HashSet<String> IMAGES = new HashSet<String>(Arrays.asList(".jpg", ".jpeg", ".png", ".gif", ".webp",
            ".bmp", ".avif", ".heic", ".heif", ".svg", ".dng", ".cr2", ".cr3", ".nef", ".arw", ".raf", ".orf", ".rw2"));
    static final HashSet<String> VIDEOS = new HashSet<String>(Arrays.asList(".mp4", ".mov", ".webm", ".m4v", ".mkv"));
    static final HashSet<String> OPS = new HashSet<String>(Arrays.asList("list", "thumb", "preview", "meta", "file",
            "search", "hash", "index", "extract", "storage", "rehome"));

    final Hub hub;
    final ContentResolver cr;
    final Map<String, Uri> folders = new HashMap<String, Uri>();
    final Map<String, String> ids = new HashMap<String, String>();   // "folder/path" -> document id
    volatile boolean stop;
    volatile String status = "starting";

    Agent(Hub hub) throws Exception {
        this.hub = hub;
        this.cr = hub.ctx.getContentResolver();
        JSONObject f = new JSONObject(hub.p.getString("folders", "{}"));
        for (Iterator<String> it = f.keys(); it.hasNext(); ) {
            String k = it.next();
            folders.put(k, Uri.parse(f.getString(k)));
        }
    }

    String auth() { return "Link " + hub.p.getString("link_id", "") + "." + hub.p.getString("link_token", ""); }

    final Pollers pollers = new Pollers(3);

    /** One connection waits on the hub; spares open only while answering. */
    void start() {
        if (pollers.first()) spawn();
    }

    void spawn() {
        new Thread(new Runnable() { public void run() { loop(); } }, "stargate-agent").start();
    }

    void loop() {
        int backoff = 1;
        while (!stop) {
            try {
                JSONObject hello = new JSONObject().put("shares", new JSONArray(folders.keySet())).put("writable", new JSONArray());
                HttpsURLConnection c = hub.open("POST", "/link/poll", Keys.LINK, auth());
                c.setReadTimeout(45000);
                byte[] b = hello.toString().getBytes("UTF-8");
                c.setDoOutput(true);
                c.setRequestProperty("Content-Type", "application/json");
                c.setFixedLengthStreamingMode(b.length);
                c.getOutputStream().write(b);
                JSONObject req;
                try {
                    req = Hub.read(c);
                } finally {
                    c.disconnect();
                }
                status = "online";
                backoff = 1;
                if (req.has("rid")) {
                    if (pollers.took()) spawn();
                    try {
                        answer(req);
                    } finally {
                        pollers.done();
                    }
                } else if (pollers.idle()) {
                    return;
                }
            } catch (Hub.HubError e) {
                if (e.status == 401) {           // unlinked on the hub
                    status = "unlinked";
                    stop = true;
                    hub.p.edit().putBoolean("agent", false).apply();
                    return;
                }
                status = "offline";
                if (pollers.idle()) return;
                sleep(backoff);
                backoff = Math.min(backoff * 2, 30);
            } catch (Exception e) {
                status = "offline";
                if (pollers.idle()) return;
                sleep(backoff);
                backoff = Math.min(backoff * 2, 30);
            }
        }
    }

    static void sleep(int s) {
        try { Thread.sleep(s * 1000L); } catch (InterruptedException ignored) { }
    }

    // ------------------------------------------------------------ answering
    static final class Reply {
        JSONObject meta;
        byte[] body;
        InputStream stream;
        long length;
        Reply(JSONObject m, byte[] b) { meta = m; body = b; length = b.length; }
        Reply(JSONObject m, InputStream s, long n) { meta = m; stream = s; length = n; }
    }

    static Reply json(Object o) throws Exception {
        return new Reply(new JSONObject().put("status", 200), o.toString().getBytes("UTF-8"));
    }

    static Reply error(int st, String msg) {
        try {
            return new Reply(new JSONObject().put("status", st), new JSONObject().put("error", msg).toString().getBytes("UTF-8"));
        } catch (Exception e) {
            return new Reply(new JSONObject(), new byte[0]);
        }
    }

    void answer(JSONObject req) throws Exception {
        String op = req.optString("op");
        JSONObject args = req.optJSONObject("args");
        if (args == null) args = new JSONObject();
        Reply r;
        try {
            if (!OPS.contains(op)) r = error(403, "A phone's folders are read only, and that isn't available on a phone");
            else if (op.equals("list")) r = list(args);
            else if (op.equals("thumb")) r = thumb(args);
            else if (op.equals("meta")) r = meta(args);
            else if (op.equals("hash")) r = hash(args);
            else if (op.equals("index")) r = index();
            else if (op.equals("search")) r = search(args.optString("q"));
            else if (op.equals("extract")) r = json(new JSONObject());
            else if (op.equals("storage")) r = storage();
            else if (op.equals("rehome")) r = rehome(args.optString("url"));
            else r = file(args);  // file, preview
        } catch (SecurityException e) {
            r = error(403, "Not allowed");
        } catch (FileNotFoundException e) {
            r = error(404, "Not found on the phone");
        } catch (IOException e) {
            r = error(500, e.getMessage() == null ? "Couldn't read it" : e.getMessage());
        }
        send(req.getString("rid"), r);
    }

    void send(String rid, Reply r) throws Exception {
        HttpsURLConnection c = hub.open("POST", "/link/reply/" + rid, Keys.LINK, auth());
        c.setReadTimeout(3600 * 1000);
        c.setDoOutput(true);
        c.setRequestProperty("Content-Type", "application/octet-stream");
        c.setRequestProperty("X-Reply", URLEncoder.encode(r.meta.toString(), "UTF-8").replace("+", "%20"));
        c.setFixedLengthStreamingMode(r.length);
        OutputStream out = c.getOutputStream();
        try {
            if (r.body != null) out.write(r.body);
            else {
                byte[] buf = new byte[256 * 1024];
                long left = r.length;
                while (left > 0) {
                    int n = r.stream.read(buf, 0, (int) Math.min(buf.length, left));
                    if (n <= 0) break;
                    out.write(buf, 0, n);
                    left -= n;
                }
            }
        } finally {
            if (r.stream != null) r.stream.close();
            out.close();
        }
        try { Hub.read(c); } finally { c.disconnect(); }
    }

    // ------------------------------------------------------------ folders (Storage Access Framework)
    static final class Doc {
        Uri uri; String id, name, mime; boolean dir; long size, mtime;
    }

    static final String[] COLS = {Document.COLUMN_DOCUMENT_ID, Document.COLUMN_DISPLAY_NAME, Document.COLUMN_MIME_TYPE,
            Document.COLUMN_SIZE, Document.COLUMN_LAST_MODIFIED};

    static boolean hidden(String n) {
        String l = n.toLowerCase(Locale.ROOT);
        return n.startsWith(".") || l.equals("desktop.ini") || l.equals("thumbs.db") || l.endsWith(".part");
    }

    static String kind(String name) {
        int dot = name.lastIndexOf('.');
        String ext = dot < 0 ? "" : name.substring(dot).toLowerCase(Locale.ROOT);
        return IMAGES.contains(ext) ? "image" : VIDEOS.contains(ext) ? "video" : "file";
    }

    Doc row(Uri tree, Cursor c) {
        Doc d = new Doc();
        d.id = c.getString(0);
        d.name = c.getString(1);
        d.mime = c.getString(2);
        d.dir = Document.MIME_TYPE_DIR.equals(d.mime);
        d.size = c.isNull(3) ? 0 : c.getLong(3);
        d.mtime = c.isNull(4) ? 0 : c.getLong(4) / 1000;
        d.uri = DocumentsContract.buildDocumentUriUsingTree(tree, d.id);
        return d;
    }

    java.util.List<Doc> children(Uri tree, String docId) throws IOException {
        Cursor c = cr.query(DocumentsContract.buildChildDocumentsUriUsingTree(tree, docId), COLS, null, null, null);
        if (c == null) throw new FileNotFoundException();
        java.util.List<Doc> out = new java.util.ArrayList<Doc>();
        try {
            while (c.moveToNext()) {
                Doc d = row(tree, c);
                if (d.name != null && !hidden(d.name)) out.add(d);
            }
        } finally {
            c.close();
        }
        return out;
    }

    Doc resolve(JSONObject args) throws IOException {
        String share = args.optString("share");
        Uri tree = folders.get(share);
        if (tree == null) throw new SecurityException("Unknown folder");
        String rel = args.optString("path").replaceAll("^/+|/+$", "");
        String docId = DocumentsContract.getTreeDocumentId(tree);
        Doc cur = null;
        StringBuilder sofar = new StringBuilder(share);
        if (!rel.isEmpty()) {
            for (String seg : rel.split("/")) {
                if (seg.isEmpty() || seg.equals(".") || seg.equals("..") || hidden(seg)) throw new SecurityException("Bad path");
                sofar.append('/').append(seg);
                String known = ids.get(sofar.toString());
                if (known != null) { docId = known; continue; }
                String found = null;
                for (Doc d : children(tree, docId)) {
                    if (d.name.equals(seg)) { found = d.id; break; }
                }
                if (found == null) throw new FileNotFoundException();
                if (ids.size() > 5000) ids.clear();
                ids.put(sofar.toString(), found);
                docId = found;
            }
        }
        Cursor c = cr.query(DocumentsContract.buildDocumentUriUsingTree(tree, docId), COLS, null, null, null);
        if (c == null) throw new FileNotFoundException();
        try {
            if (!c.moveToFirst()) throw new FileNotFoundException();
            cur = row(tree, c);
        } finally {
            c.close();
        }
        if (rel.isEmpty()) cur.dir = true;
        return cur;
    }

    Reply list(JSONObject args) throws Exception {
        Doc d = resolve(args);
        if (!d.dir) throw new FileNotFoundException();
        Uri tree = folders.get(args.optString("share"));
        JSONArray out = new JSONArray();
        for (Doc e : children(tree, d.id)) {
            out.put(new JSONObject().put("name", e.name).put("dir", e.dir).put("size", e.dir ? 0 : e.size)
                    .put("mtime", e.mtime).put("kind", e.dir ? "dir" : kind(e.name)));
        }
        return json(new JSONObject().put("entries", out));
    }

    Reply meta(JSONObject args) throws Exception {
        Doc d = resolve(args);
        if (d.dir) throw new FileNotFoundException();
        SimpleDateFormat f = new SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.ROOT);
        JSONArray rows = new JSONArray()
                .put(new JSONArray().put("Name").put(d.name))
                .put(new JSONArray().put("Size").put(String.format(Locale.ROOT, "%,d bytes", d.size)))
                .put(new JSONArray().put("Modified").put(f.format(new Date(d.mtime * 1000))))
                .put(new JSONArray().put("Type").put(d.mime == null ? "" : d.mime));
        JSONArray groups = new JSONArray().put(new JSONObject().put("title", "File (on the phone)").put("rows", rows));
        return json(new JSONObject().put("groups", groups).put("has_private", JSONObject.NULL).put("purgeable", false));
    }

    String mime(Doc d) {
        if (d.mime != null && !d.mime.isEmpty()) return d.mime;
        int dot = d.name.lastIndexOf('.');
        String m = dot < 0 ? null : MimeTypeMap.getSingleton().getMimeTypeFromExtension(d.name.substring(dot + 1).toLowerCase(Locale.ROOT));
        return m == null ? "application/octet-stream" : m;
    }

    Reply file(JSONObject args) throws Exception {
        Doc d = resolve(args);
        if (d.dir) throw new FileNotFoundException();
        long size = d.size, start = 0, end = size - 1;
        int status = 200;
        String rng = args.optString("range", "");
        if (rng.startsWith("bytes=") && size > 0 && !args.isNull("range")) {
            String[] ab = rng.substring(6).split(",")[0].split("-", -1);
            try {
                if (ab[0].isEmpty()) start = Math.max(0, size - Long.parseLong(ab[1]));
                else {
                    start = Long.parseLong(ab[0]);
                    end = ab.length > 1 && !ab[1].isEmpty() ? Math.min(Long.parseLong(ab[1]), size - 1) : size - 1;
                }
                if (start > end || start >= size) throw new NumberFormatException();
                status = 206;
            } catch (NumberFormatException e) {
                return new Reply(new JSONObject().put("status", 416).put("size", size), new byte[0]);
            }
        }
        long length = size == 0 ? 0 : end - start + 1;
        if (args.optBoolean("head")) length = 0;
        JSONObject meta = new JSONObject().put("status", status).put("ctype", mime(d)).put("size", size).put("start", start)
                .put("end", end).put("etag", "\"" + Long.toHexString(d.mtime) + "-" + Long.toHexString(size) + "\"").put("name", d.name);
        ParcelFileDescriptor pfd = cr.openFileDescriptor(d.uri, "r");
        FileInputStream in = new ParcelFileDescriptor.AutoCloseInputStream(pfd);
        if (start > 0) in.getChannel().position(start);
        return new Reply(meta, in, length);
    }

    Reply thumb(JSONObject args) throws Exception {
        Doc d = resolve(args);
        if (d.dir) throw new FileNotFoundException();
        Bitmap bm = null;
        try {
            if (Build.VERSION.SDK_INT >= 29) bm = cr.loadThumbnail(d.uri, new Size(400, 400), null);
            else bm = DocumentsContract.getDocumentThumbnail(cr, d.uri, new Point(400, 400), null);
        } catch (Exception ignored) { }
        if (bm == null) return file(args.put("range", JSONObject.NULL));
        ByteArrayOutputStream o = new ByteArrayOutputStream();
        bm.compress(Bitmap.CompressFormat.JPEG, 78, o);
        byte[] b = o.toByteArray();
        return new Reply(new JSONObject().put("status", 200).put("ctype", "image/jpeg").put("size", b.length), b);
    }

    Reply hash(JSONObject args) throws Exception {
        Doc d = resolve(args);
        if (d.dir) throw new FileNotFoundException();
        MessageDigest md = MessageDigest.getInstance("SHA-256");
        InputStream in = cr.openInputStream(d.uri);
        byte[] buf = new byte[256 * 1024];
        try {
            for (int n; (n = in.read(buf)) > 0; ) md.update(buf, 0, n);
        } finally {
            in.close();
        }
        return json(new JSONObject().put("sha256", Hub.hex(md.digest())).put("size", d.size));
    }

    interface Visit { boolean file(String share, String parent, Doc d) throws Exception; }

    void walk(Visit v) throws Exception {
        for (Map.Entry<String, Uri> e : folders.entrySet()) {
            java.util.ArrayDeque<Object[]> q = new java.util.ArrayDeque<Object[]>();
            q.add(new Object[] {DocumentsContract.getTreeDocumentId(e.getValue()), ""});
            while (!q.isEmpty()) {
                Object[] top = q.poll();
                for (Doc d : children(e.getValue(), (String) top[0])) {
                    String rel = ((String) top[1]).isEmpty() ? d.name : top[1] + "/" + d.name;
                    if (!v.file(e.getKey(), (String) top[1], d)) return;
                    if (d.dir) q.add(new Object[] {d.id, rel});
                }
            }
        }
    }

    Reply index() throws Exception {
        final JSONArray out = new JSONArray();
        walk(new Visit() {
            public boolean file(String share, String parent, Doc d) {
                if (!d.dir) out.put(new JSONArray().put(share).put(parent.isEmpty() ? d.name : parent + "/" + d.name).put(d.size).put(d.mtime));
                return out.length() < 100000;
            }
        });
        return json(new JSONObject().put("files", out).put("truncated", out.length() >= 100000));
    }

    Reply search(String q) throws Exception {
        final String[] terms = q.trim().toLowerCase(Locale.ROOT).split("\\s+");
        final JSONArray out = new JSONArray();
        final long deadline = System.currentTimeMillis() + 5000;
        if (q.trim().isEmpty()) return json(new JSONObject().put("results", out).put("truncated", false));
        walk(new Visit() {
            public boolean file(String share, String parent, Doc d) throws Exception {
                String low = d.name.toLowerCase(Locale.ROOT);
                boolean all = true;
                for (String t : terms) all &= low.contains(t);
                if (all) out.put(new JSONObject().put("name", d.name).put("share", share).put("parent", parent).put("dir", d.dir)
                        .put("size", d.dir ? 0 : d.size).put("mtime", d.mtime).put("kind", d.dir ? "dir" : kind(d.name)));
                return out.length() < 150 && System.currentTimeMillis() < deadline;
            }
        });
        return json(new JSONObject().put("results", out).put("truncated", out.length() >= 150));
    }

    Reply storage() throws Exception {
        StatFs s = new StatFs(Environment.getExternalStorageDirectory().getPath());
        long total = s.getTotalBytes(), free = s.getAvailableBytes();
        JSONArray shares = new JSONArray(folders.keySet());
        JSONObject on = new JSONObject();
        for (String n : folders.keySet()) on.put(n, "phone");
        JSONObject disk = new JSONObject().put("id", "phone").put("label", "Phone storage").put("total", total)
                .put("used", total - free).put("free", free).put("shares", shares);
        return json(new JSONObject().put("disks", new JSONArray().put(disk)).put("share_disk", on)
                .put("limits", new JSONArray()).put("min_free", 0));
    }

    Reply rehome(String url) throws Exception {
        // The hub moved to another computer (same certificate authority): follow it on the home network only.
        Uri u = Uri.parse(url);
        if ("https".equals(u.getScheme()) && u.getHost() != null && u.getHost().matches("^(10|192\\.168|172\\.(1[6-9]|2\\d|3[01]))\\..*")) {
            hub.p.edit().putString("url", url.replaceAll("/+$", "")).apply();
        }
        return json(new JSONObject().put("ok", true));
    }
}
