package local.stargate.app;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.DocumentsContract;
import android.view.View;
import android.widget.CompoundButton;
import android.widget.EditText;
import android.widget.Switch;
import android.widget.Toast;

import org.json.JSONObject;

import java.util.ArrayList;
import java.util.Iterator;

/** The phone's own settings: backup, receiving, which folders the hub may
 *  see, Wake-on-LAN, and unpairing. */
public class SettingsActivity extends Activity {
    static final int PICK_FOLDER = 7;
    Hub hub;
    SharedPreferences p;

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        hub = new Hub(this);
        p = hub.p;
        build();
    }

    void build() {
        Ui ui = new Ui(this);
        ui.title("Phone settings");
        ui.hint("Paired with " + p.getString("name", "your hub") + " at " + hub.url());

        ui.heading("Photos and videos");
        Switch backup = ui.toggle("Back up new photos and videos to the hub", p.getBoolean("backup", false));
        ui.hint("Only on Wi-Fi that isn't metered, and only when the hub answers, so only at home. They go to the hub's "
                + p.getString("upload_share", "Phone uploads") + " folder, inside Camera, through its virus check. Photos keep "
                + "their details, including where they were taken if you allow that.");
        backup.setOnCheckedChangeListener(new CompoundButton.OnCheckedChangeListener() {
            public void onCheckedChanged(CompoundButton v, boolean on) {
                p.edit().putBoolean("backup", on).apply();
                if (on) askMediaPermissions();
                BackupJob.schedule(SettingsActivity.this);
            }
        });
        sentSummary(ui);
        Switch receive = ui.toggle("Save files sent to this phone in Downloads", p.getBoolean("receive", false));
        ui.hint("Files you send to this phone from the hub land in Downloads › Stargate, then leave the hub's inbox.");
        receive.setOnCheckedChangeListener(new CompoundButton.OnCheckedChangeListener() {
            public void onCheckedChanged(CompoundButton v, boolean on) {
                p.edit().putBoolean("receive", on).apply();
                BackupJob.schedule(SettingsActivity.this);
                if (on && Build.VERSION.SDK_INT >= 33) requestPermissions(new String[] {Manifest.permission.POST_NOTIFICATIONS}, 2);
            }
        });

        ui.heading("Let the hub browse this phone");
        ui.hint("Pick folders (Camera, Downloads, Documents…). The hub can list and copy them, never change them, and "
                + "only while this is on. Android shows a notification the whole time.");
        try {
            JSONObject f = new JSONObject(p.getString("folders", "{}"));
            for (Iterator<String> it = f.keys(); it.hasNext(); ) {
                final String name = it.next();
                ui.button("Stop sharing \"" + name + "\"", new View.OnClickListener() {
                    public void onClick(View v) { removeFolder(name); }
                });
            }
        } catch (Exception ignored) { }
        ui.button("Add a folder…", new View.OnClickListener() {
            public void onClick(View v) { startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE), PICK_FOLDER); }
        });
        Switch agent = ui.toggle("Share these folders with the hub now", p.getBoolean("agent", false));
        agent.setOnCheckedChangeListener(new CompoundButton.OnCheckedChangeListener() {
            public void onCheckedChanged(CompoundButton v, boolean on) {
                if (on) enableAgent((Switch) v);
                else {
                    p.edit().putBoolean("agent", false).apply();
                    AgentService.stop(SettingsActivity.this);
                }
            }
        });

        ui.heading("Wake the hub");
        final EditText mac = ui.field("Hub's network card address, e.g. 1a:2b:3c:4d:5e:6f", p.getString("mac", ""));
        ui.hint("Learned from the hub while it's on. The hub PC needs Wake-on-LAN turned on in its settings.");
        ui.button("Save and wake the hub now", new View.OnClickListener() {
            public void onClick(View v) {
                p.edit().putString("mac", mac.getText().toString().trim()).putBoolean("mac_custom", true).apply();
                Wol.wakeWithToast(SettingsActivity.this);
            }
        });

        ui.heading("Hub address");
        final EditText url = ui.field("https://192.168.1.20:8765", hub.url());
        ui.hint("Change this only if the hub's address on your Wi-Fi changed.");
        ui.button("Save address", new View.OnClickListener() {
            public void onClick(View v) {
                String u = url.getText().toString().trim().replaceAll("/+$", "");
                if (!u.startsWith("https://")) { Ui.error(SettingsActivity.this, "It starts with https://"); return; }
                p.edit().putString("url", u).apply();
                Toast.makeText(SettingsActivity.this, "Saved", Toast.LENGTH_SHORT).show();
            }
        });

        ui.heading("This phone");
        ui.button("Unpair this phone", new View.OnClickListener() {
            public void onClick(View v) {
                AgentService.stop(SettingsActivity.this);
                p.edit().putBoolean("backup", false).putBoolean("receive", false).apply();
                BackupJob.schedule(SettingsActivity.this);
                hub.unpair();
                Toast.makeText(SettingsActivity.this, "Unpaired. Remove it under Devices on the hub too.", Toast.LENGTH_LONG).show();
                startActivity(new Intent(SettingsActivity.this, SetupActivity.class).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TASK | Intent.FLAG_ACTIVITY_NEW_TASK));
            }
        });
    }

    /** What this phone has sent to the hub (Sent), the newest few by name. */
    void sentSummary(Ui ui) {
        Sent sent = Sent.of(this);
        JSONObject s = sent.stats();
        long n = s.optLong("uploaded"), had = s.optLong("skipped");
        if (n == 0) {
            ui.hint("Nothing sent from this phone yet. Each file is sent once: one this phone sent before, or one "
                    + "the hub already has anywhere in its folders, isn't sent again.");
            return;
        }
        ui.hint(n + (n == 1 ? " file" : " files") + " sent from this phone (" + size(s.optLong("bytes")) + ")"
                + (had > 0 ? ", " + had + " of them already on the hub and not sent again" : "")
                + ". Last: " + android.text.format.DateUtils.getRelativeTimeSpanString(s.optLong("last")) + ".");
        org.json.JSONArray recent = sent.recent(8);
        StringBuilder b = new StringBuilder();
        for (int i = 0; i < recent.length(); i++) {
            JSONObject r = recent.optJSONObject(i);
            boolean already = "already".equals(r.optString("outcome")) || "identical".equals(r.optString("outcome"));
            b.append(i > 0 ? "\n" : "").append(r.optString("name")).append("  ·  ")
                    .append(already ? "already on the hub" : size(r.optLong("size")));
        }
        ui.hint(b.toString());
        ui.button("Forget what was sent", new View.OnClickListener() {
            public void onClick(View v) {
                new android.app.AlertDialog.Builder(SettingsActivity.this).setTitle("Forget what was sent?")
                        .setMessage("This phone's record of what it sent is cleared. Nothing on the hub changes. Photo backup "
                                + "still asks the hub first, so files it has aren't sent again.")
                        .setPositiveButton("Forget", new android.content.DialogInterface.OnClickListener() {
                            public void onClick(android.content.DialogInterface d, int w) {
                                Sent.of(SettingsActivity.this).clear();
                                build();
                            }
                        }).setNegativeButton("Cancel", null).show();
            }
        });
    }

    static String size(long n) {
        if (n >= 1L << 30) return String.format(java.util.Locale.US, "%.1f GB", n / (double) (1L << 30));
        if (n >= 1L << 20) return String.format(java.util.Locale.US, "%.1f MB", n / (double) (1L << 20));
        return Math.max(1, n >> 10) + " KB";
    }

    void askMediaPermissions() {
        ArrayList<String> want = new ArrayList<String>();
        if (Build.VERSION.SDK_INT >= 33) {
            want.add(Manifest.permission.READ_MEDIA_IMAGES);
            want.add(Manifest.permission.READ_MEDIA_VIDEO);
        } else {
            want.add(Manifest.permission.READ_EXTERNAL_STORAGE);
        }
        if (Build.VERSION.SDK_INT >= 29) want.add(Manifest.permission.ACCESS_MEDIA_LOCATION);
        requestPermissions(want.toArray(new String[0]), 1);
    }

    /** The hub treats the phone's folders like a linked computer's: it needs
     *  the owner's PIN once, and the phone gets a second certificate for it. */
    void enableAgent(final Switch sw) {
        if (p.getString("link_id", "").length() > 0 && Keys.has(Keys.LINK)) {
            p.edit().putBoolean("agent", true).apply();
            AgentService.start(this);
            return;
        }
        sw.setChecked(false);
        Ui.askPin(this, "Letting the hub browse this phone is an owner action.", new Ui.Pin() {
            public void got(final String pin) {
                new Thread(new Runnable() {
                    public void run() {
                        String err = null;
                        try {
                            hub.json("POST", "/api/stepup", new JSONObject().put("pin", pin));
                            String csr = Keys.newCsr(Keys.LINK, "Stargate phone " + Build.MODEL);
                            JSONObject r = hub.json("POST", "/api/links/device", new JSONObject().put("csr", csr).put("name", Build.MODEL));
                            Keys.saveCert(Keys.LINK, r.getString("cert"));
                            p.edit().putString("link_id", r.getString("id")).putString("link_token", r.getString("token"))
                                    .putBoolean("agent", true).apply();
                        } catch (Exception e) {
                            err = e.getMessage();
                        }
                        final String fe = err;
                        runOnUiThread(new Runnable() {
                            public void run() {
                                if (fe != null) { Ui.error(SettingsActivity.this, "Couldn't turn this on: " + fe); return; }
                                AgentService.start(SettingsActivity.this);
                                build();
                            }
                        });
                    }
                }).start();
            }
        });
    }

    void removeFolder(String name) {
        try {
            JSONObject f = new JSONObject(p.getString("folders", "{}"));
            String uri = f.optString(name, null);
            f.remove(name);
            p.edit().putString("folders", f.toString()).apply();
            if (uri != null) getContentResolver().releasePersistableUriPermission(Uri.parse(uri), Intent.FLAG_GRANT_READ_URI_PERMISSION);
        } catch (Exception ignored) { }
        restartAgent();
        build();
    }

    void restartAgent() {
        if (p.getBoolean("agent", false)) {
            AgentService.stop(this);
            AgentService.start(this);
        }
    }

    @Override
    protected void onActivityResult(int req, int res, Intent data) {
        if (req != PICK_FOLDER || res != RESULT_OK || data == null || data.getData() == null) return;
        Uri tree = data.getData();
        getContentResolver().takePersistableUriPermission(tree, Intent.FLAG_GRANT_READ_URI_PERMISSION);
        String name = "Phone folder";
        Cursor c = getContentResolver().query(DocumentsContract.buildDocumentUriUsingTree(tree, DocumentsContract.getTreeDocumentId(tree)),
                new String[] {DocumentsContract.Document.COLUMN_DISPLAY_NAME}, null, null, null);
        if (c != null) {
            if (c.moveToFirst() && c.getString(0) != null) name = c.getString(0);
            c.close();
        }
        try {
            JSONObject f = new JSONObject(p.getString("folders", "{}"));
            String n = name;
            for (int i = 2; f.has(n); i++) n = name + " " + i;
            f.put(n, tree.toString());
            p.edit().putString("folders", f.toString()).apply();
        } catch (Exception ignored) { }
        restartAgent();
        build();
    }
}
