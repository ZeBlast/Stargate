package local.stargate.app;

/** How many connections the phone keeps open to the hub. While nothing is
 *  asked of it, one: each held poll is a radio wake-up, so fewer is kinder
 *  to the battery. When a request comes in and no other connection is left
 *  waiting, a spare opens (up to max), because the hub counts a phone with
 *  nothing waiting as gone after a few seconds, even mid-transfer. Spares
 *  close again once more than one connection is waiting. */
final class Pollers {
    final int max;
    int threads, busy;   // guarded by this

    Pollers(int max) { this.max = max; }

    /** The standing connection: true once, for the thread that should start it. */
    synchronized boolean first() {
        if (threads > 0) return false;
        threads++;
        return true;
    }

    /** A poll brought a request. True: start a spare (nobody else is waiting). */
    synchronized boolean took() {
        busy++;
        if (threads - busy > 0 || threads >= max) return false;
        threads++;
        return true;
    }

    /** That request is answered. */
    synchronized void done() { busy--; }

    /** A poll came back empty or failed. True: this thread should stop,
     *  since another connection is already waiting. */
    synchronized boolean idle() {
        if (threads - busy <= 1) return false;
        threads--;
        return true;
    }
}
