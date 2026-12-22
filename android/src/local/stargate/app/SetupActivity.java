package local.stargate.app;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.View;
import android.widget.Button;
import android.widget.EditText;
import android.widget.TextView;

/** First run: pair with the hub. On the hub, open Pair a phone and choose
 *  "Pairing the Android app?", then scan that code with the phone's camera
 *  (it opens here) or paste the stargate:// link. */
public class SetupActivity extends Activity {
    EditText link;
    TextView status;
    Button go;

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        Hub hub = new Hub(this);
        Uri data = getIntent().getData();
        if (hub.paired() && data == null) {
            startActivity(new Intent(this, MainActivity.class));
            finish();
            return;
        }
        Ui ui = new Ui(this);
        ui.title("Stargate");
        ui.text("Pair this phone with your hub. On the hub, open Pair a phone and tap \"Pairing the Android app?\". "
                + "Scan that code with your camera, or copy its link here.");
        link = ui.field("stargate://pair?…", data != null ? data.toString() : "");
        go = ui.button("Pair", new View.OnClickListener() { public void onClick(View v) { confirm(); } });
        status = ui.hint("");
        ui.hint("Pairing makes this phone its own certificate: its private key stays in this phone's secure storage, "
                + "and only your hub's address and certificate are trusted. Nothing goes to any outside service.");
        // A stargate:// link (from a QR code, a web page, a message) never
        // pairs by itself: it only fills in the form and asks first.
        if (data != null) confirm();
    }

    /** "Pair with the hub at X?", with a warning when X isn't a home-network address. */
    void confirm() {
        final Uri u = Uri.parse(link.getText().toString().trim());
        if (!"stargate".equals(u.getScheme()) || u.getQueryParameter("t") == null || u.getQueryParameter("u") == null) {
            Ui.error(this, "That isn't the app's pairing link. On the hub's Pair a phone page, tap \"Pairing the Android app?\".");
            return;
        }
        Uri hubUri = Uri.parse(u.getQueryParameter("u"));
        String host = hubUri.getHost();
        String where = host + (hubUri.getPort() > 0 ? ":" + hubUri.getPort() : "");
        String msg = "This phone will trust the computer at " + where + " as your Stargate and send it your sign-in.";
        if (Hub.overlayHost(host))
            // A tailnet (Tailscale / Headscale) address is beyond the home network.
            msg += "\n\nWarning: " + host + " is a tailnet address (Tailscale or Headscale), outside your home network. "
                    + "Your hub uses the tailnet only for remote computers that dial in to it; a phone pairs with the hub "
                    + "at home, at an address like 192.168.x.x. Only pair if you made this code yourself, just now.";
        else if (!Hub.privateHost(host))
            msg += "\n\nWarning: " + host + " isn't an address on a home network. A hub is normally at an address like "
                    + "192.168.x.x. Only pair if you made this code yourself, on your own hub, just now.";
        new android.app.AlertDialog.Builder(this).setTitle("Pair with the hub at " + where + "?").setMessage(msg)
                .setPositiveButton("Pair", new android.content.DialogInterface.OnClickListener() {
                    public void onClick(android.content.DialogInterface d, int w) { pair(); }
                })
                .setNegativeButton("Cancel", null).setCancelable(true).show();
    }

    void pair() {
        final Uri u = Uri.parse(link.getText().toString().trim());
        if (!"stargate".equals(u.getScheme()) || u.getQueryParameter("t") == null) {
            Ui.error(this, "That isn't the app's pairing link. On the hub's Pair a phone page, tap \"Pairing the Android app?\".");
            return;
        }
        go.setEnabled(false);
        status.setText("Pairing…");
        new Thread(new Runnable() {
            public void run() {
                String err = null;
                try {
                    String hubUrl = u.getQueryParameter("u");
                    new Hub(SetupActivity.this).pair(hubUrl.replaceAll("/+$", ""), u.getQueryParameter("t"),
                            u.getQueryParameter("f"), Build.MODEL);
                } catch (Exception e) {
                    err = e.getMessage() == null ? e.toString() : e.getMessage();
                }
                final String fe = err;
                runOnUiThread(new Runnable() {
                    public void run() {
                        go.setEnabled(true);
                        if (fe != null) {
                            status.setText("");
                            Ui.error(SetupActivity.this, "Couldn't pair: " + fe);
                            return;
                        }
                        String warn = new Hub(SetupActivity.this).versionWarning();
                        if (warn != null) {
                            new android.app.AlertDialog.Builder(SetupActivity.this).setTitle("Paired, but versions differ")
                                    .setMessage(warn).setPositiveButton("OK", new android.content.DialogInterface.OnClickListener() {
                                        public void onClick(android.content.DialogInterface d, int w) {
                                            startActivity(new Intent(SetupActivity.this, MainActivity.class));
                                            finish();
                                        }
                                    }).setCancelable(false).show();
                            return;
                        }
                        startActivity(new Intent(SetupActivity.this, MainActivity.class));
                        finish();
                    }
                });
            }
        }).start();
    }
}
