package local.stargate.app;

import android.app.Activity;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.os.Bundle;
import android.widget.Toast;

import org.json.JSONObject;

/** "Send clipboard": a see-through screen, because Android lets an app read
 *  the clipboard only while it's in front. Reads it, sends it to the hub's
 *  shared clipboard, and closes. Used by the menu, the quick-settings tile
 *  and the share sheet (text shared to Stargate arrives as EXTRA_TEXT). */
public class ClipActivity extends Activity {
    boolean sent;

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        String shared = getIntent().getStringExtra(android.content.Intent.EXTRA_TEXT);
        if (shared != null) {
            sent = true;
            send(shared);
        }
    }

    @Override
    public void onWindowFocusChanged(boolean focus) {
        super.onWindowFocusChanged(focus);
        if (!focus || sent) return;
        sent = true;
        ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
        ClipData c = cm.getPrimaryClip();
        CharSequence t = c != null && c.getItemCount() > 0 ? c.getItemAt(0).coerceToText(this) : null;
        if (t == null || t.toString().trim().isEmpty()) {
            done("The clipboard is empty");
            return;
        }
        if (c.getDescription() != null && c.getDescription().getExtras() != null
                && c.getDescription().getExtras().getBoolean("android.content.extra.IS_SENSITIVE")) {
            done("Not sent: the app that copied this marked it as private (a password?)");
            return;
        }
        send(t.toString());
    }

    void send(final String text) {
        new Thread(new Runnable() {
            public void run() {
                String msg;
                try {
                    new Hub(ClipActivity.this).json("POST", "/api/clip/put", new JSONObject().put("text", text));
                    msg = "Sent to your devices";
                } catch (Exception e) {
                    msg = "Couldn't send: " + e.getMessage();
                }
                done(msg);
            }
        }).start();
    }

    void done(final String msg) {
        runOnUiThread(new Runnable() {
            public void run() {
                Toast.makeText(getApplicationContext(), msg, Toast.LENGTH_SHORT).show();
                finish();
            }
        });
    }
}
