package local.stargate.app;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.IBinder;

/** Keeps the phone's folders reachable from the hub while you want that:
 *  a foreground service (Android shows its notification the whole time). */
public class AgentService extends Service {
    Agent agent;

    static void start(Context c) {
        Intent i = new Intent(c, AgentService.class);
        if (Build.VERSION.SDK_INT >= 26) c.startForegroundService(i);
        else c.startService(i);
    }

    static void stop(Context c) {
        c.stopService(new Intent(c, AgentService.class));
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int id) {
        NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
        nm.createNotificationChannel(new NotificationChannel("agent", "Folders shared with your hub", NotificationManager.IMPORTANCE_LOW));
        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, SettingsActivity.class), PendingIntent.FLAG_IMMUTABLE);
        Notification n = new Notification.Builder(this, "agent").setSmallIcon(R.drawable.ic_tile)
                .setContentTitle("Your hub can see the folders you chose")
                .setContentText("Read only. Tap to change or stop.").setContentIntent(open).setOngoing(true).build();
        if (Build.VERSION.SDK_INT >= 29) startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC);
        else startForeground(1, n);
        if (agent == null) {
            try {
                agent = new Agent(new Hub(this));
                agent.start();
            } catch (Exception e) {
                stopSelf();
            }
        }
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        if (agent != null) agent.stop = true;
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent i) { return null; }
}
