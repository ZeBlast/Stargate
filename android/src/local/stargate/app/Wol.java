package local.stargate.app;

import android.app.Activity;
import android.content.Context;
import android.net.DhcpInfo;
import android.net.wifi.WifiManager;
import android.widget.Toast;

import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetAddress;

/** Wake-on-LAN: the "magic packet" (6 x 0xFF, then the hub's network card
 *  address 16 times) sent as a broadcast on the home network. The hub PC
 *  must have Wake-on-LAN turned on (BIOS/UEFI and network card settings). */
final class Wol {
    private Wol() {}

    static byte[] packet(String mac) {
        String[] h = mac.trim().split("[:-]");
        if (h.length != 6) throw new IllegalArgumentException("A network card address looks like 1a:2b:3c:4d:5e:6f");
        byte[] m = new byte[6];
        for (int i = 0; i < 6; i++) m[i] = (byte) Integer.parseInt(h[i], 16);
        byte[] p = new byte[6 + 16 * 6];
        for (int i = 0; i < 6; i++) p[i] = (byte) 0xff;
        for (int i = 6; i < p.length; i += 6) System.arraycopy(m, 0, p, i, 6);
        return p;
    }

    static void send(Context c, String mac) throws Exception {
        byte[] p = packet(mac);
        DatagramSocket s = new DatagramSocket();
        try {
            s.setBroadcast(true);
            for (InetAddress a : targets(c)) {
                for (int port : new int[] {9, 7}) s.send(new DatagramPacket(p, p.length, a, port));
            }
        } finally {
            s.close();
        }
    }

    static InetAddress[] targets(Context c) throws Exception {
        InetAddress all = InetAddress.getByName("255.255.255.255");
        WifiManager w = (WifiManager) c.getApplicationContext().getSystemService(Context.WIFI_SERVICE);
        DhcpInfo d = w == null ? null : w.getDhcpInfo();
        if (d == null || d.ipAddress == 0) return new InetAddress[] {all};
        int b = (d.ipAddress & d.netmask) | ~d.netmask;  // this network's broadcast address
        byte[] q = new byte[4];
        for (int k = 0; k < 4; k++) q[k] = (byte) ((b >> (k * 8)) & 0xff);
        return new InetAddress[] {InetAddress.getByAddress(q), all};
    }

    static void wakeWithToast(final Activity a) {
        final String mac = new Hub(a).p.getString("mac", "");
        if (mac.isEmpty()) {
            Ui.error(a, "The app learns the hub's network card address while the hub is on. Open the app once while it's on, "
                    + "or type the address under Phone settings.");
            return;
        }
        new Thread(new Runnable() {
            public void run() {
                String msg;
                try {
                    send(a, mac);
                    msg = "Wake-up sent. The hub can take a minute to start.";
                } catch (Exception e) {
                    msg = "Couldn't send the wake-up: " + e.getMessage();
                }
                final String m = msg;
                a.runOnUiThread(new Runnable() { public void run() { Toast.makeText(a, m, Toast.LENGTH_LONG).show(); } });
            }
        }).start();
    }
}
