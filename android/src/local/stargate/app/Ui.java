package local.stargate.app;

import android.app.Activity;
import android.app.AlertDialog;
import android.graphics.Typeface;
import android.text.InputType;
import android.view.View;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;

/** Plain screens built in code (no extra libraries). */
final class Ui {
    final Activity a;
    final LinearLayout col;

    Ui(Activity a) {
        this.a = a;
        ScrollView sv = new ScrollView(a);
        sv.setFitsSystemWindows(true);
        col = new LinearLayout(a);
        col.setOrientation(LinearLayout.VERTICAL);
        int pad = dp(20);
        col.setPadding(pad, pad, pad, pad);
        sv.addView(col);
        a.setContentView(sv);
    }

    int dp(int v) { return Math.round(v * a.getResources().getDisplayMetrics().density); }

    TextView title(String s) {
        TextView t = text(s);
        t.setTextSize(24);
        t.setTypeface(Typeface.DEFAULT_BOLD);
        return t;
    }

    TextView heading(String s) {
        TextView t = text(s);
        t.setTextSize(17);
        t.setTypeface(Typeface.DEFAULT_BOLD);
        t.setPadding(0, dp(18), 0, dp(4));
        return t;
    }

    TextView text(String s) {
        TextView t = new TextView(a);
        t.setText(s);
        t.setTextSize(15);
        t.setPadding(0, dp(4), 0, dp(4));
        col.addView(t);
        return t;
    }

    TextView hint(String s) {
        TextView t = text(s);
        t.setTextSize(13);
        t.setAlpha(0.7f);
        return t;
    }

    Button button(String s, View.OnClickListener l) {
        Button b = new Button(a);
        b.setText(s);
        b.setAllCaps(false);
        b.setOnClickListener(l);
        col.addView(b);
        return b;
    }

    Switch toggle(String s, boolean on) {
        Switch w = new Switch(a);
        w.setText(s);
        w.setTextSize(15);
        w.setChecked(on);
        w.setPadding(0, dp(10), 0, dp(10));
        col.addView(w);
        return w;
    }

    EditText field(String hint, String value) {
        EditText e = new EditText(a);
        e.setHint(hint);
        e.setText(value);
        e.setSingleLine(true);
        col.addView(e);
        return e;
    }

    static void error(Activity a, String msg) {
        new AlertDialog.Builder(a).setTitle("Stargate").setMessage(msg).setPositiveButton("OK", null).show();
    }

    interface Pin { void got(String pin); }

    /** Owner actions on the hub ask for the PIN again. */
    static void askPin(Activity a, String why, final Pin cb) {
        final EditText e = new EditText(a);
        // The full keyboard. A PIN set on the hub can have letters and
        // symbols, and the number pad couldn't type them.
        e.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        new AlertDialog.Builder(a).setTitle("Type your PIN").setMessage(why).setView(e)
                .setPositiveButton("Confirm", new android.content.DialogInterface.OnClickListener() {
                    public void onClick(android.content.DialogInterface d, int w) { cb.got(e.getText().toString()); }
                }).setNegativeButton("Cancel", null).show();
    }
}
