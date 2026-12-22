package local.stargate.app;

import android.content.ContentUris;
import android.content.Context;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.net.Uri;
import android.os.BatteryManager;
import android.os.Build;
import android.provider.MediaStore;

import org.json.JSONArray;
import org.json.JSONObject;

import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;
import java.util.Locale;

/** The hub's pipelines for this phone ("Phone photos come home").
 *  On home Wi-Fi the background job asks the hub what's due; the phone then
 *  sends its new photos and videos itself, over the same paired, encrypted
 *  connection (the phone opens no port). Each file goes through the hub's
 *  landing zone like any upload. A pipeline nobody has approved yet only
 *  reports what it would send (its dry run). Never deletes anything here. */
final class Pipelines {
    static final class Item {
        Uri uri;
        long id, size, when;
        String name, table;
    }

    static void run(BackupJob job, Hub hub, BackupJob stopFlag) throws Exception {
        JSONArray ps = hub.json("GET", "/api/pipelines/mine", null).optJSONArray("pipelines");
        if (ps == null) return;
        for (int i = 0; i < ps.length() && !stopFlag.stop; i++) {
            JSONObject p = ps.getJSONObject(i);
            boolean dry = p.optBoolean("dry");
            if (!dry && !p.optBoolean("due")) continue;  // cool-down since the last run
            if ("charging_or_30".equals(p.optString("when")) && !powerOk(job)) continue;
            runOne(job, hub, p, dry, stopFlag);
        }
    }

    static boolean powerOk(Context c) {
        BatteryManager bm = (BatteryManager) c.getSystemService(Context.BATTERY_SERVICE);
        if (bm == null) return true;
        return bm.isCharging() || bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY) >= 30;
    }

    static String key(String id, String table) { return "pl_" + id + "_" + table; }

    static void runOne(BackupJob job, Hub hub, JSONObject p, boolean dry, BackupJob stopFlag) throws Exception {
        String id = p.getString("id");
        SharedPreferences prefs = hub.p;
        long reset = p.optLong("reset");
        if (reset > prefs.getLong("pl_" + id + "_reset", 0)) {  // "start over" on the hub
            prefs.edit().remove(key(id, "img")).remove(key(id, "vid")).putLong("pl_" + id + "_reset", reset).apply();
        }
        boolean all = "all".equals(p.optString("from"));
        List<Item> items = new ArrayList<Item>();
        if (p.optBoolean("photos", true)) collect(job, prefs, id, "img", MediaStore.Images.Media.EXTERNAL_CONTENT_URI, all, items);
        if (p.optBoolean("videos", true)) collect(job, prefs, id, "vid", MediaStore.Video.Media.EXTERNAL_CONTENT_URI, all, items);
        long bytes = 0;
        for (Item it : items) bytes += Math.max(0, it.size);
        boolean byDate = "date".equals(p.optString("layout"));
        String base = p.optString("path");
        if (dry) {
            JSONArray list = new JSONArray();
            for (int i = 0; i < items.size() && i < 500; i++) {
                Item it = items.get(i);
                list.put(new JSONArray().put(join(byDate ? month(it.when) : "", it.name)).put(it.size));
            }
            hub.json("POST", "/api/pipelines/phone", new JSONObject().put("id", id).put("dry", true)
                    .put("files", items.size()).put("bytes", bytes).put("list", list));
            return;
        }
        if (items.isEmpty()) return;
        hub.json("POST", "/api/pipelines/phone", new JSONObject().put("id", id).put("start", true));
        String share = p.optString("share");
        String policy = p.optString("conflict", "skip");
        int copied = 0, skipped = 0, held = 0, failed = 0, inARow = 0;
        JSONArray errors = new JSONArray();
        for (Item it : items) {
            if (stopFlag.stop) break;
            Uri u = it.uri;
            if (Build.VERSION.SDK_INT >= 29 && job.checkSelfPermission(android.Manifest.permission.ACCESS_MEDIA_LOCATION)
                    == android.content.pm.PackageManager.PERMISSION_GRANTED)
                u = MediaStore.setRequireOriginal(u);  // keep the photo's location, as taken
            try {
                JSONObject a = ShareActivity.upload(hub, u, share, join(base, byDate ? month(it.when) : ""), it.when, policy, true, false);
                String st = a.optString("status"), outcome = a.optString("outcome");
                if ("delivered".equals(st)) {
                    // "already": the hub had it (anywhere), so it wasn't sent
                    if ("identical".equals(outcome) || "skipped".equals(outcome) || "already".equals(outcome)) skipped++;
                    else copied++;
                } else held++;  // waiting in the landing zone (or stopped by the virus check)
                prefs.edit().putLong(key(id, it.table), it.id).apply();  // next time, start after this one
                inARow = 0;
            } catch (Exception e) {
                failed++;
                if (errors.length() < 50) errors.put(it.name + ": " + e.getMessage());
                if (++inARow >= 5) break;  // the hub went away: try again next time
            }
        }
        hub.json("POST", "/api/pipelines/phone", new JSONObject().put("id", id).put("files", items.size()).put("bytes", bytes)
                .put("copied", copied).put("skipped", skipped).put("held", held).put("failed", failed).put("errors", errors)
                .put("since", System.currentTimeMillis() / 1000));
    }

    static void collect(Context c, SharedPreferences prefs, String id, String table, Uri content, boolean all, List<Item> out) {
        long last = prefs.getLong(key(id, table), -1);
        if (last < 0) {
            if (all) last = 0;
            else {  // "from now on": start after the newest one there now
                last = newest(c, content);
                prefs.edit().putLong(key(id, table), last).apply();
                return;
            }
        }
        Cursor cur = c.getContentResolver().query(content, new String[] {MediaStore.MediaColumns._ID,
                MediaStore.MediaColumns.DISPLAY_NAME, MediaStore.MediaColumns.SIZE, MediaStore.MediaColumns.DATE_MODIFIED,
                "datetaken"}, MediaStore.MediaColumns._ID + ">?", new String[] {String.valueOf(last)}, MediaStore.MediaColumns._ID);
        if (cur == null) return;
        try {
            while (cur.moveToNext()) {
                Item it = new Item();
                it.id = cur.getLong(0);
                it.name = cur.isNull(1) ? ("media-" + it.id) : cur.getString(1);
                it.size = cur.isNull(2) ? 0 : cur.getLong(2);
                it.when = !cur.isNull(4) ? cur.getLong(4) : cur.getLong(3) * 1000L;
                it.uri = ContentUris.withAppendedId(content, it.id);
                it.table = table;
                out.add(it);
            }
        } finally {
            cur.close();
        }
    }

    static long newest(Context c, Uri table) {
        Cursor cur = c.getContentResolver().query(table, new String[] {MediaStore.MediaColumns._ID}, null, null,
                MediaStore.MediaColumns._ID + " DESC");
        long v = 0;
        if (cur != null) {
            if (cur.moveToFirst() && !cur.isNull(0)) v = cur.getLong(0);
            cur.close();
        }
        return v;
    }

    static String month(long whenMs) {
        if (whenMs <= 0) return "Undated";
        return new SimpleDateFormat("yyyy/MM", Locale.US).format(new Date(whenMs));
    }

    static String join(String a, String b) {
        if (a == null || a.isEmpty()) return b == null ? "" : b;
        if (b == null || b.isEmpty()) return a;
        return a + "/" + b;
    }
}
