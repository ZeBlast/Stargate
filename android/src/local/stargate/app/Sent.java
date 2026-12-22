package local.stargate.app;

import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteOpenHelper;

import org.json.JSONArray;
import org.json.JSONObject;

/** Every file this phone has sent to the hub (photo backup, the
 *  share sheet, pipelines), kept in the app's own private storage. A photo
 *  on record isn't sent again, and Phone settings can say what's been
 *  sent. A file counts by what it is on the phone (its address in the
 *  photo library, size and date): edit a photo and it's a new file. */
final class Sent extends SQLiteOpenHelper {
    private static Sent one;

    static synchronized Sent of(Context c) {
        if (one == null) one = new Sent(c.getApplicationContext());
        return one;
    }

    private Sent(Context c) {
        super(c, "sent.db", null, 1);
    }

    @Override
    public void onCreate(SQLiteDatabase db) {
        db.execSQL("CREATE TABLE sent (key TEXT PRIMARY KEY, name TEXT, size INTEGER, sha TEXT, share TEXT,"
                + " path TEXT, outcome TEXT, at INTEGER)");
        db.execSQL("CREATE INDEX sent_at ON sent(at)");
    }

    @Override
    public void onUpgrade(SQLiteDatabase db, int from, int to) { }

    /** What a file on the phone is: its address and what it is now. */
    static String key(String uri, long size, long modified) {
        return uri + "|" + size + "|" + modified;
    }

    boolean has(String key) {
        Cursor c = getReadableDatabase().rawQuery("SELECT 1 FROM sent WHERE key=?", new String[] {key});
        try {
            return c.moveToFirst();
        } finally {
            c.close();
        }
    }

    /** outcome: what the hub did ("placed", "identical", "kept_both"...) or
     *  "already" when the hub had it and nothing was sent. */
    void add(String key, String name, long size, String sha, String share, String path, String outcome) {
        ContentValues v = new ContentValues();
        v.put("key", key);
        v.put("name", name);
        v.put("size", size);
        v.put("sha", sha);
        v.put("share", share);
        v.put("path", path);
        v.put("outcome", outcome);
        v.put("at", System.currentTimeMillis());
        getWritableDatabase().insertWithOnConflict("sent", null, v, SQLiteDatabase.CONFLICT_REPLACE);
    }

    /** {"uploaded": files, "bytes": their size, "last": when (ms), "skipped": already on the hub} */
    JSONObject stats() {
        JSONObject o = new JSONObject();
        Cursor c = getReadableDatabase().rawQuery("SELECT COUNT(*), COALESCE(SUM(size), 0), COALESCE(MAX(at), 0),"
                + " SUM(CASE WHEN outcome IN ('already', 'identical') THEN 1 ELSE 0 END) FROM sent", null);
        try {
            if (c.moveToFirst()) {
                o.put("uploaded", c.getLong(0));
                o.put("bytes", c.getLong(1));
                o.put("last", c.getLong(2));
                o.put("skipped", c.isNull(3) ? 0 : c.getLong(3));
            }
        } catch (Exception ignored) {
        } finally {
            c.close();
        }
        return o;
    }

    /** The newest `n`, for Phone settings. */
    JSONArray recent(int n) {
        JSONArray out = new JSONArray();
        Cursor c = getReadableDatabase().rawQuery("SELECT name, size, path, outcome, at FROM sent ORDER BY at DESC LIMIT ?",
                new String[] {String.valueOf(n)});
        try {
            while (c.moveToNext()) {
                JSONObject o = new JSONObject();
                o.put("name", c.getString(0));
                o.put("size", c.getLong(1));
                o.put("path", c.getString(2));
                o.put("outcome", c.getString(3));
                o.put("at", c.getLong(4));
                out.put(o);
            }
        } catch (Exception ignored) {
        } finally {
            c.close();
        }
        return out;
    }

    void clear() {
        getWritableDatabase().delete("sent", null, null);
    }
}
