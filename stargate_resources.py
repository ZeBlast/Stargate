"""How much memory and processor time this copy of Stargate is using.

A small sampler (one reading every 10 seconds, the last hour kept in memory)
so the Storage page can show real numbers for the hub and for every linked
computer, idle and busy, instead of guesses. Standard library only:

  Windows  GetProcessMemoryInfo (working set) through ctypes
  Linux    /proc/self/statm (resident set)
  macOS    `ps -o rss=` once a minute (resident set), else the peak from getrusage

CPU is the share of one processor core used since the last reading
(process time / wall time), so 100 % means one core fully busy.
"""
import os
import sys
import threading
import time

EVERY = 10
KEEP = 360  # one hour
WARM = 60   # the first minute (starting up, first look at the folders) counts as busy


def rss_bytes():
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class PMC(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
            pmc = PMC()
            pmc.cb = ctypes.sizeof(PMC)
            k32 = ctypes.windll.kernel32
            psapi = ctypes.windll.psapi
            psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
            if psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
                return int(pmc.WorkingSetSize)
            return None
        if os.path.exists("/proc/self/statm"):
            with open("/proc/self/statm") as f:
                return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
        import stargate_proc
        r = stargate_proc.run(["ps", "-o", "rss=", "-p", str(os.getpid())], capture_output=True, text=True, timeout=5)
        return int(r.stdout.strip()) * 1024
    except Exception:
        try:
            import resource
            peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            return peak if sys.platform == "darwin" else peak * 1024
        except Exception:
            return None


class Sampler:
    """busy() says whether the app is doing real work right now (a transfer,
    a virus scan, indexing), so readings can be split into idle and busy."""

    def __init__(self, busy=None, every=None):
        self.busy = busy or (lambda: False)
        self.every = every or max(1, int(os.environ.get("STARGATE_RESOURCE_SECONDS") or EVERY))
        self.samples = []  # (time, rss bytes, cpu %, busy)
        self.lock = threading.Lock()
        self.started = time.time()
        self._last = (time.monotonic(), time.process_time())
        self._mac_next = 0
        self._mac_rss = None
        self.extra = None  # the hub adds its background queue's depth

    def read(self):
        now_m, now_p = time.monotonic(), time.process_time()
        last_m, last_p = self._last
        self._last = (now_m, now_p)
        cpu = 100.0 * (now_p - last_p) / max(1e-6, now_m - last_m)
        if sys.platform == "darwin":
            if time.time() >= self._mac_next:
                self._mac_rss, self._mac_next = rss_bytes(), time.time() + 60
            rss = self._mac_rss
        else:
            rss = rss_bytes()
        try:
            busy = bool(self.busy()) or time.time() - self.started < WARM
        except Exception:
            busy = False
        s = (time.time(), rss, round(cpu, 2), busy)
        with self.lock:
            self.samples.append(s)
            del self.samples[:-KEEP]
        return s

    def start(self):
        def loop():
            while True:
                time.sleep(self.every)
                self.read()
        threading.Thread(target=loop, name="stargate-resources", daemon=True).start()
        return self

    def summary(self):
        with self.lock:
            ss = list(self.samples)
        out = {"pid": os.getpid(), "since": int(self.started), "samples": len(ss), "every": self.every,
               "threads": threading.active_count(), "python": sys.version.split()[0], "platform": sys.platform}
        if self.extra:
            try:
                out.update(self.extra())
            except Exception:  # noqa: BLE001
                pass
        if not ss:
            return out
        cur = ss[-1]
        out["now"] = {"rss": cur[1], "cpu": cur[2], "busy": cur[3]}
        for label, part in (("idle", [s for s in ss if not s[3]]), ("busy", [s for s in ss if s[3]])):
            if not part:
                continue
            cpus = sorted(s[2] for s in part)
            rss = sorted(s[1] for s in part if s[1])
            out[label] = {"cpu_avg": round(sum(cpus) / len(cpus), 2), "cpu_peak": cpus[-1],
                          "rss_median": rss[len(rss) // 2] if rss else None, "rss_peak": rss[-1] if rss else None,
                          "samples": len(part)}
        out["spark"] = [[int(s[0]), s[1], s[2], int(s[3])] for s in ss[-60:]]
        return out
