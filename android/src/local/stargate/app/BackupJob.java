package local.stargate.app;

import android.Manifest;
import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.ContentUris;
import android.content.Context;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.net.Uri;
import android.os.Build;
import android.provider.MediaStore;

import org.json.JSONArray;
import org.json.JSONObject;

import javax.net.ssl.HttpsURLConnection;

/** Background work, only on an unmetered network (home Wi-Fi) and only
 *  when the hub answers:
 *   - photo backup: new photos and videos go to the hub's upload folder,
 *     "Camera" inside it, originals with their details (location included,
 *     if you allowed it) through the hub's landing zone;
 *   - receiving: files sent to this phone from the hub are saved in
 *     Downloads/Stargate and then taken out of the phone's inbox. */
public class BackupJob extends JobService {
    static final int PERIODIC = 1, ON_NEW_MEDIA = 2, NOW = 3, ARRIVE = 4;
    volatile boolean stop;

    static void schedule(Context c) {
        Hub hub = new Hub(c);
        SharedPreferences p = hub.p;
        JobScheduler js = (JobScheduler) c.getSystemService(Context.JOB_SCHEDULER_SERVICE);
        ComponentName me = new ComponentName(c, BackupJob.class);
        if (!hub.paired()) {
            js.cancel(PERIODIC);
            js.cancel(ON_NEW_MEDIA);
            js.cancel(ARRIVE);
            return;
        }
        // Every 30 minutes on home Wi-Fi: backup, receiving and the hub's
        // pipelines for this phone (a quick "anything for me?" when
        // there are none). Android may delay it to save battery.
        js.schedule(new JobInfo.Builder(PERIODIC, me).setRequiredNetworkType(JobInfo.NETWORK_TYPE_UNMETERED)
                .setPeriodic(30 * 60 * 1000L).setPersisted(true).build());
        scheduleArrival(c);
        if (!p.getBoolean("backup", false)) js.cancel(ON_NEW_MEDIA);
        if (p.getBoolean("backup", false)) {
            js.schedule(new JobInfo.Builder(ON_NEW_MEDIA, me).setRequiredNetworkType(JobInfo.NETWORK_TYPE_UNMETERED)
                    .addTriggerContentUri(new JobInfo.TriggerContentUri(MediaStore.Images.Media.EXTERNAL_CONTENT_URI,
                            JobInfo.TriggerContentUri.FLAG_NOTIFY_FOR_DESCENDANTS))
                    .addTriggerContentUri(new JobInfo.TriggerContentUri(MediaStore.Video.Media.EXTERNAL_CONTENT_URI,
                            JobInfo.TriggerContentUri.FLAG_NOTIFY_FOR_DESCENDANTS))
                    .setTriggerContentMaxDelay(10 * 60 * 1000L).build());
        }
    }

    /** "When the phone comes home": a one-off job that waits for an unmetered
     *  network, at least 15 minutes after the last check. Leaving Wi-Fi and
     *  coming back starts it as soon as the phone is on Wi-Fi again. */
    static void scheduleArrival(Context c) {
        JobScheduler js = (JobScheduler) c.getSystemService(Context.JOB_SCHEDULER_SERVICE);
        js.schedule(new JobInfo.Builder(ARRIVE, new ComponentName(c, BackupJob.class))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_UNMETERED).setMinimumLatency(15 * 60 * 1000L)
                .setPersisted(true).build());
    }

    static void runNow(Context c) {
        JobScheduler js = (JobScheduler) c.getSystemService(Context.JOB_SCHEDULER_SERVICE);
        js.schedule(new JobInfo.Builder(NOW, new ComponentName(c, BackupJob.class))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_UNMETERED).setOverrideDeadline(60 * 1000L).build());
    }

    @Override
    public boolean onStartJob(final JobParameters params) {
        new Thread(new Runnable() {
            public void run() {
                try {
                    work();
                } catch (Exception ignored) {
                }
                if (params.getJobId() == ON_NEW_MEDIA) schedule(BackupJob.this);  // content-triggered jobs are one-shot
                if (params.getJobId() == ARRIVE) scheduleArrival(BackupJob.this);
                jobFinished(params, false);
            }
        }).start();
        return true;
    }

    @Override
    public boolean onStopJob(JobParameters params) {
        stop = true;
        return true;
    }

    void work() throws Exception {
        Hub hub = new Hub(this);
        if (!hub.paired()) return;
        hub.refreshInfo();
        hub.json("GET", "/api/hub/info", null);  // at home and the hub is on? (throws otherwise)
        if (hub.p.getBoolean("backup", false)) {
            backup(hub, MediaStore.Images.Media.EXTERNAL_CONTENT_URI, "last_image");
            backup(hub, MediaStore.Video.Media.EXTERNAL_CONTENT_URI, "last_video");
        }
        if (hub.p.getBoolean("receive", false)) receive(hub);
        if (!stop) Pipelines.run(this, hub, this);
    }

    void backup(Hub hub, Uri table, String key) throws Exception {
        long last = hub.p.getLong(key, -1);
        if (last < 0) {
            // First run: start from now. Older photos can be copied once with the hub's own tools.
            last = newest(table);
            hub.p.edit().putLong(key, last).apply();
            if (!hub.p.getBoolean("backup_all", false)) return;
            last = 0;
        }
        boolean folder = false;
        Cursor c = getContentResolver().query(table, new String[] {MediaStore.MediaColumns._ID, MediaStore.MediaColumns.DATE_MODIFIED,
                "datetaken"}, MediaStore.MediaColumns._ID + ">?", new String[] {String.valueOf(last)}, MediaStore.MediaColumns._ID);
        if (c == null) return;
        try {
            while (c.moveToNext() && !stop) {
                long id = c.getLong(0);
                Long when = !c.isNull(2) ? c.getLong(2) : c.getLong(1) * 1000L;
                Uri u = ContentUris.withAppendedId(table, id);
                if (Build.VERSION.SDK_INT >= 29 && checkSelfPermission(Manifest.permission.ACCESS_MEDIA_LOCATION) == PackageManager.PERMISSION_GRANTED)
                    u = MediaStore.setRequireOriginal(u);  // keep the photo's location, as taken
                if (!folder) {
                    try {
                        hub.json("POST", "/api/mkdir", new JSONObject().put("share", hub.p.getString("upload_share", "Phone uploads"))
                                .put("path", "").put("name", "Camera"));
                    } catch (Hub.HubError ignored) { }
                    folder = true;
                }
                // Not sent again if this phone sent it before, or the hub has it anywhere
                ShareActivity.upload(hub, u, hub.p.getString("upload_share", "Phone uploads"), "Camera", when, null, true);
                hub.p.edit().putLong(key, id).apply();
            }
        } finally {
            c.close();
        }
    }

    long newest(Uri table) {
        Cursor c = getContentResolver().query(table, new String[] {MediaStore.MediaColumns._ID}, null, null,
                MediaStore.MediaColumns._ID + " DESC");
        long v = 0;
        if (c != null) {
            if (c.moveToFirst() && !c.isNull(0)) v = c.getLong(0);
            c.close();
        }
        return v;
    }

    void receive(Hub hub) throws Exception {
        JSONArray files = hub.json("GET", "/api/inbox", null).getJSONArray("files");
        for (int i = 0; i < files.length() && !stop; i++) {
            JSONObject f = files.getJSONObject(i);
            String name = f.getString("name");
            HttpsURLConnection c = hub.open("GET", "/api/inbox/file?name=" + Hub.enc(name), Keys.DEVICE, null);
            c.setReadTimeout(120000);
            if (c.getResponseCode() != 200) {
                c.disconnect();
                continue;
            }
            String sha = MainActivity.save(this, c.getInputStream(), name, c.getContentType(), f.optLong("mtime") * 1000L);
            c.disconnect();
            hub.json("POST", "/api/inbox/done", new JSONObject().put("name", name).put("sha256", sha));
        }
    }
}
