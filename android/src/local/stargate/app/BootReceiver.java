package local.stargate.app;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

/** After a restart: background backup is kept by Android itself (persisted
 *  job); folder sharing comes back if it was on. */
public class BootReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context c, Intent i) {
        if (!Intent.ACTION_BOOT_COMPLETED.equals(i.getAction())) return;
        Hub hub = new Hub(c);
        if (!hub.paired()) return;
        BackupJob.schedule(c);
        if (hub.p.getBoolean("agent", false)) AgentService.start(c);
    }
}
