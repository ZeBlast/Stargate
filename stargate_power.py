"""Keep the hub PC awake while Stargate has work to do (optional, off by default).

Windows (and macOS, and most Linux desktops) put an idle PC to sleep after a while. A transfer
scheduled for "Tonight (1 AM)", a wormhole copying a few hundred photos, or an automatic backup to a
USB drive then stops halfway and only carries on when someone wakes the PC.

With the setting `keep_awake` on (This computer > Privacy and features > "Keep awake during
work"), the hub asks the operating system not to sleep by itself while there is work, and lets it
sleep again as soon as there isn't:

- Windows: SetThreadExecutionState(ES_SYSTEM_REQUIRED), repeated every 30 seconds. Each call resets
  the idle timer once; nothing stays set if the hub stops. The screen may still turn off.
- macOS: `caffeinate -i -w <hub pid>`, which ends by itself if the hub stops.
- Linux: `systemd-inhibit --what=sleep:idle`, wrapped round a tiny shell loop that ends when the
  hub stops.

It never stops sleep that someone asks for (closing a laptop lid, Start > Sleep), never wakes a PC
that is already asleep, and never changes the PC's power plan or settings.

"Work" is whatever the hub reports through `want(reason, on)`: transfers that are running, queued or
scheduled (including a wormhole's copies), wormhole runs waiting for a computer or drive, and an
automatic backup that is being written.
"""
import os
import subprocess
import sys
import threading
import time

import stargate_proc

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
REPEAT = 30  # seconds between Windows' idle-timer resets


class _Windows:
    name = "windows"

    def __init__(self):
        import ctypes
        self.call = ctypes.windll.kernel32.SetThreadExecutionState

    def start(self):
        self.poke()

    def poke(self):
        self.call(ES_SYSTEM_REQUIRED)  # not ES_CONTINUOUS: resets the idle timer once, leaves nothing set

    def stop(self):
        pass


class _Process:
    """macOS caffeinate / Linux systemd-inhibit: a helper process that holds the PC awake
    for as long as it runs, and ends by itself if the hub goes away."""

    def __init__(self, name, args):
        self.name, self.args, self.proc = name, args, None

    def start(self):
        if self.proc is None or self.proc.poll() is not None:
            self.proc = stargate_proc.Popen(self.args, stdin=subprocess.DEVNULL,
                                            stdout=subprocess.DEVNULL,
                                            stderr=subprocess.DEVNULL)

    def poke(self):
        self.start()  # started again if it ended for some reason

    def stop(self):
        p, self.proc = self.proc, None
        if p is not None and p.poll() is None:
            p.terminate()
            try:
                p.wait(5)
            except Exception:  # noqa: BLE001 - it's going anyway
                p.kill()


def _which(cmd):
    import shutil
    return shutil.which(cmd)


def platform_backend():
    """The way this PC can be kept awake, or None if there's none."""
    pid = str(os.getpid())
    try:
        if os.name == "nt":
            return _Windows()
        if sys.platform == "darwin" and _which("caffeinate"):
            return _Process("caffeinate", ["caffeinate", "-i", "-w", pid])
        if sys.platform.startswith("linux") and _which("systemd-inhibit"):
            loop = f"while kill -0 {pid} 2>/dev/null; do sleep 30; done"
            return _Process("systemd-inhibit", ["systemd-inhibit", "--what=sleep:idle", "--who=Stargate",
                                                "--why=Stargate is copying or backing up files", "--mode=block",
                                                "sh", "-c", loop])
    except Exception:  # noqa: BLE001 - no way to keep it awake here; the setting says so
        return None
    return None


RETRY_FIRST = 60      # seconds to wait after the OS refused, doubling...
RETRY_MAX = 30 * 60   # ...up to this


class KeepAwake:
    """Reasons the hub has work, and whether the PC is being kept awake for them.

    `enabled` follows the setting. Nothing is asked of the operating system unless it's on
    *and* there is at least one reason."""

    def __init__(self, backend=None, enabled=False, clock=time.monotonic):
        self.backend = backend if backend is not None else platform_backend()
        self.enabled = bool(enabled)
        self.reasons = set()
        self.active = False
        self.since = None
        self._poked = 0
        self._retry_at = None   # after a failure, don't ask the OS again until then
        self._wait = 0
        self._last_error = None
        self.clock = clock
        self.lock = threading.Lock()

    @property
    def supported(self):
        return self.backend is not None

    def set_enabled(self, on):
        with self.lock:
            self.enabled = bool(on)
            self._retry_at, self._wait = None, 0  # turning it on again tries straight away
            self._apply()

    def want(self, reason, on=True):
        with self.lock:
            (self.reasons.add if on else self.reasons.discard)(reason)
            self._apply()

    def hold(self, reason):
        """`with KEEP_AWAKE.hold("backup"):` for work with a clear start and end."""
        ka = self

        class _Hold:
            def __enter__(self):
                ka.want(reason, True)
                return ka

            def __exit__(self, *exc):
                ka.want(reason, False)
                return False
        return _Hold()

    def tick(self):
        """Called every few seconds: Windows needs its idle timer reset now and then."""
        with self.lock:
            self._apply()

    def _apply(self):
        need = self.enabled and bool(self.reasons) and self.backend is not None
        now = self.clock()
        if need and not self.active and self._retry_at is not None and now < self._retry_at:
            return  # it failed a moment ago; wait before asking the OS again
        try:
            if need and not self.active:
                self.backend.start()
                self.active, self.since, self._poked = True, time.time(), now
                self._retry_at, self._wait, self._last_error = None, 0, None
            elif need and now - self._poked >= REPEAT:
                self.backend.poke()
                self._poked = now
            elif not need and self.active:
                self.backend.stop()
                self.active, self.since = False, None
        except Exception as e:  # noqa: BLE001 - never stops the work it's meant to protect
            # Say it once (not every few seconds while the work runs), and
            # try again later, waiting longer each time, up to half an hour.
            if str(e) != self._last_error:
                print(f"  ! Keep awake: {e}")
                self._last_error = str(e)
            self._wait = min(max(self._wait * 2, RETRY_FIRST), RETRY_MAX)
            self._retry_at = now + self._wait
            self.active, self.since = False, None

    def status(self):
        with self.lock:
            return {"on": self.enabled, "supported": self.supported, "active": self.active,
                    "how": self.backend.name if self.backend is not None else None,
                    "reasons": sorted(self.reasons), "since": int(self.since) if self.since else None}

    def close(self):
        with self.lock:
            self.reasons.clear()
            self._apply()
