"""The smart search worker, a child process the hub starts on demand.

It holds what the hub never loads: onnxruntime, numpy, the SigLIP models and
every photo's vector. A driver crash or a bad model file ends this process,
never the hub. It exits by itself after a while with nothing to do, which
gives the graphics card's memory back.

Messages both ways are frames: 8 bytes (header length, payload length, big
endian), a JSON header, then the payload.
  hello  {}                       -> {"engine", "device", "model"}
  images {"n"} + n*224*224*3 RGB  -> n*768 half-precision vectors
  search {"text", "ids", "min", "limit"} -> {"hits": [[id, score]...], "total"}
  quit
The worker reads smart.db (written only by the hub) to know the vectors."""
import json
import os
import queue
import sqlite3
import struct
import sys
import threading
import zlib

MODEL = "siglip-base-patch16-224"
SIZE = 224
DIM = 768
TOKENS = 64
PIXELS = SIZE * SIZE * 3
MAX_HEADER = 1 << 20
MAX_PAYLOAD = 64 * PIXELS + 1024

# SigLIP's own logit scale (exp of logit_scale) and bias, which turn a cosine
# into the model's match probability. Read 2026-12-09 from the original checkpoint,
# google/siglip-base-patch16-224 at 7fd15f0689c79d79e38b1c2e2e2370a7bf2761ed, model.safetensors:
# logit_scale = 4.764997 (exp = 117.3308), logit_bias = -12.932437 (tools/smart_check.py --constants).
SCALE = 117.3308
BIAS = -12.9324

# the files in the models folder
VISION_CARD = "vision_model_fp16.onnx"
VISION_CPU = "vision_model.onnx"
TEXT = "text_model.onnx"
TOKENIZER = "tokenizer.json"


def read_exact(f, n):
    buf = b""
    while len(buf) < n:
        chunk = f.read(n - len(buf))
        if not chunk:
            raise EOFError
        buf += chunk
    return buf


def read_frame(f, max_payload=None):
    """(header dict or the raw bytes if they weren't JSON, payload)."""
    hl, pl = struct.unpack(">II", read_exact(f, 8))
    if hl > MAX_HEADER or pl > (max_payload or MAX_PAYLOAD):
        raise ValueError("frame too large")
    head = read_exact(f, hl)
    payload = read_exact(f, pl)
    try:
        h = json.loads(head)
        if not isinstance(h, dict):
            raise ValueError
    except ValueError:
        h = head
    return h, payload


def write_frame(f, header, payload=b""):
    head = header if isinstance(header, bytes) else json.dumps(header).encode()
    f.write(struct.pack(">II", len(head), len(payload)) + head + payload)
    f.flush()


def prob(np, cos):
    return 1.0 / (1.0 + np.exp(-(SCALE * cos + BIAS)))


class FakeEngine:
    """For the tests: a photo's vector is its average colour; "red", "green"
    and "blue" point at those colours; other words point nowhere near."""

    def __init__(self, engine):
        import numpy as np
        self.np = np
        if engine == "card" and os.environ.get("STARGATE_SMART_FAKE_CRASH") == "card":
            raise RuntimeError("the graphics card isn't working (test)")
        self.engine = "fake"
        self.device = "test card" if engine == "card" else "processor"

    def images(self, pix):
        np = self.np
        a = pix.reshape(-1, SIZE * SIZE, 3).astype(np.float32).mean(axis=1) / 255.0
        v = np.zeros((len(a), DIM), dtype=np.float32)
        v[:, :3] = a - a.mean(axis=1, keepdims=True)
        v[:, 3:11] = 0.02
        return v

    def text(self, text):
        np = self.np
        v = np.zeros(DIM, dtype=np.float32)
        words = text.lower().split()
        for n, c in enumerate(("red", "green", "blue")):
            if c in words:
                v[n] = 1.0
                v[(n + 1) % 3] = v[(n + 2) % 3] = -0.5
        if not v.any():
            rng = np.random.default_rng(zlib.crc32(text.encode()))
            v[100:] = rng.standard_normal(DIM - 100)
        return v


class OnnxEngine:
    """The real SigLIP models: images on the graphics card (DirectML, half
    precision) or the processor (full precision); text always on the processor."""

    def __init__(self, models, engine):
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer
        self.np = np
        self.tok = Tokenizer.from_file(os.path.join(models, TOKENIZER))
        self.tok.no_truncation()
        self.pad = self.tok.token_to_id("</s>")
        cpu = ort.SessionOptions()
        self.text_s = ort.InferenceSession(os.path.join(models, TEXT), cpu, providers=["CPUExecutionProvider"])
        so = ort.SessionOptions()
        if engine == "card":
            # Not strict: DirectML leaves a few small steps of this model to the
            # processor by itself (measured 2026-12-09: still 373 photos/s), and
            # refusing that makes the session fail outright.
            self.img = ort.InferenceSession(
                os.path.join(models, VISION_CARD), so,
                providers=[("DmlExecutionProvider", {"performance_preference": "high_performance",
                                                     "device_filter": "gpu"}), "CPUExecutionProvider"])
            if "DmlExecutionProvider" not in self.img.get_providers():
                raise RuntimeError("DirectML isn't available")
            self.device = adapter_name()
        else:
            self.img = ort.InferenceSession(os.path.join(models, VISION_CPU), so, providers=["CPUExecutionProvider"])
            self.device = "processor"
        self.engine = engine
        inp = self.img.get_inputs()[0]
        self.in_name = inp.name
        self.in_type = np.float16 if "float16" in inp.type else np.float32
        self.images(np.zeros((1, SIZE, SIZE, 3), dtype=np.uint8))  # one test batch: fails here, not later

    def images(self, pix):
        np = self.np
        x = pix.reshape(-1, SIZE, SIZE, 3).astype(np.float32) / 255.0
        x = ((x - 0.5) / 0.5).transpose(0, 3, 1, 2).astype(self.in_type)
        out = self.img.run(["pooler_output"], {self.in_name: np.ascontiguousarray(x)})[0]
        return out.astype(np.float32)

    def text(self, text):
        np = self.np
        ids = self.tok.encode(text.lower()).ids[:TOKENS]
        ids = np.array([ids + [self.pad] * (TOKENS - len(ids))], dtype=np.int64)
        return self.text_s.run(["pooler_output"], {"input_ids": ids})[0][0].astype(np.float32)


def adapter_name():
    """The name of the high-performance graphics adapter (the one DirectML's
    "high_performance" preference picks), from DXGI; "graphics card" if not known."""
    try:
        import ctypes
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]

        def guid(s):
            p = s.split("-")
            tail = bytes.fromhex(p[3] + p[4])
            return GUID(int(p[0], 16), int(p[1], 16), int(p[2], 16), (ctypes.c_ubyte * 8)(*tail))

        class DESC1(ctypes.Structure):
            _fields_ = [("Description", wintypes.WCHAR * 128), ("VendorId", wintypes.UINT), ("DeviceId", wintypes.UINT),
                        ("SubSysId", wintypes.UINT), ("Revision", wintypes.UINT), ("Ded", ctypes.c_size_t),
                        ("DedSys", ctypes.c_size_t), ("Shared", ctypes.c_size_t), ("Luid", ctypes.c_int64),
                        ("Flags", wintypes.UINT)]

        def method(obj, index, *argtypes):
            vt = ctypes.cast(ctypes.cast(obj, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
            return ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *argtypes)(vt[index])

        factory = ctypes.c_void_p()
        iid_factory6 = guid("c1b6694f-ff09-44a9-b03c-77900a0a1d17")
        ctypes.windll.dxgi.CreateDXGIFactory1(ctypes.byref(iid_factory6), ctypes.byref(factory))
        adapter = ctypes.c_void_p()
        iid_adapter1 = guid("29038f61-3839-4626-91fd-086879011a05")
        # IDXGIFactory6::EnumAdapterByGpuPreference(0, DXGI_GPU_PREFERENCE_HIGH_PERFORMANCE, ...)
        method(factory, 29, wintypes.UINT, ctypes.c_int, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p))(
            factory, 0, 2, ctypes.byref(iid_adapter1), ctypes.byref(adapter))
        d = DESC1()
        method(adapter, 10, ctypes.POINTER(DESC1))(adapter, ctypes.byref(d))  # IDXGIAdapter1::GetDesc1
        for o in (adapter, factory):
            method(o, 2)(o)  # Release
        return d.Description.strip() or "graphics card"
    except Exception:  # noqa: BLE001 - only a label
        return "graphics card"


class Matrix:
    """Every photo's vector, from smart.db, kept in half precision; rows added
    since the last look are read before each search."""

    def __init__(self, np, db):
        self.np, self.db = np, db
        self.ids = np.zeros(0, dtype=np.int64)
        self.vecs = np.zeros((0, DIM), dtype=np.float16)
        self.last = 0

    def refresh(self):
        np = self.np
        if not os.path.exists(self.db):
            return
        con = sqlite3.connect(f"file:{self.db}?mode=ro", uri=True)
        try:
            rows = con.execute("SELECT id, vec FROM vecs WHERE id > ? ORDER BY id", (self.last,)).fetchall()
        finally:
            con.close()
        rows = [(i, v) for i, v in rows if len(v) == DIM * 2]
        if rows:
            ids = np.fromiter((i for i, _ in rows), dtype=np.int64, count=len(rows))
            vecs = np.frombuffer(b"".join(v for _, v in rows), dtype="<f2").reshape(-1, DIM)
            self.ids = np.concatenate([self.ids, ids])
            self.vecs = np.concatenate([self.vecs, vecs])
            self.last = int(ids[-1])

    def search(self, t, ids, minimum, limit):
        np = self.np
        self.refresh()
        want = np.asarray(ids, dtype=np.int64)
        pos = np.searchsorted(self.ids, want)
        inside = pos < len(self.ids)
        pos, want = pos[inside], want[inside]
        pos = pos[self.ids[pos] == want]  # ids with no vector (yet) are left out
        if not len(pos):
            return [], 0
        cos = np.empty(len(pos), dtype=np.float32)
        step = 16384
        for s in range(0, len(pos), step):
            cos[s:s + step] = self.vecs[pos[s:s + step]].astype(np.float32) @ t
        p = prob(np, cos)
        good = np.nonzero(p >= minimum)[0]
        total = len(good)
        if total > limit:
            good = good[np.argpartition(-p[good], limit - 1)[:limit]]
        good = good[np.argsort(-p[good], kind="stable")]
        return [[int(self.ids[pos[g]]), round(float(p[g]), 4)] for g in good], total


    def similar(self, ids, times, minimum, window, neighbours):
        """Photos that look nearly the same and were taken close together
        (bursts, retakes, an edited copy): groups of ids, best-matching
        first. `times` is each photo's date (taken, else changed), in
        seconds; only photos within `window` seconds of each other, and at
        most `neighbours` apart in date order, are compared, so a big
        library costs one small matrix product per photo, not a square."""
        np = self.np
        self.refresh()
        want = np.asarray(ids, dtype=np.int64)
        when = np.asarray(times, dtype=np.int64)
        pos = np.searchsorted(self.ids, want)
        inside = pos < len(self.ids)
        pos, want, when = pos[inside], want[inside], when[inside]
        hit = self.ids[pos] == want
        pos, want, when = pos[hit], want[hit], when[hit]
        if len(pos) < 2:
            return []
        order = np.argsort(when, kind="stable")
        pos, want, when = pos[order], want[order], when[order]
        # Each set has an anchor (its earliest photo), and a photo joins a set
        # only if it matches that anchor too, so a slow pan whose neighbours
        # match but whose ends don't is never chained into one set.
        group = {}     # photo -> its set's anchor
        members = {}   # anchor -> [photos]
        score = {}     # anchor -> the weakest match with the anchor

        def vec(i):
            return self.vecs[pos[i]].astype(np.float32)
        n = len(pos)
        for i in range(n - 1):
            end = min(n, i + 1 + neighbours, int(np.searchsorted(when, when[i] + window, side="right")))
            if end <= i + 1:
                continue
            cos = self.vecs[pos[i + 1:end]].astype(np.float32) @ vec(i)
            for k in np.nonzero(cos >= minimum)[0]:
                j = i + 1 + int(k)
                if j in group:
                    continue
                a = group.setdefault(i, i)
                members.setdefault(a, [a])
                c = float(cos[k]) if a == i else float(vec(j) @ vec(a))
                if c < minimum:
                    continue
                group[j] = a
                members[a].append(j)
                score[a] = min(score.get(a, 1.0), c)
        out = [[[int(want[i]) for i in g], round(score[a], 4)] for a, g in members.items() if len(g) > 1]
        out.sort(key=lambda g: (-len(g[0]), -g[1]))
        return out


def serve(args, fin, fout):
    import numpy as np
    if os.environ.get("STARGATE_SMART_FAKE") == "1":
        make = lambda: FakeEngine(args["engine"])  # noqa: E731
    else:
        make = lambda: OnnxEngine(args["models"], args["engine"])  # noqa: E731
    engine, failed = None, None
    try:
        engine = make()
    except Exception as e:  # noqa: BLE001 - reported on hello; the hub decides what to do
        failed = f"{type(e).__name__}: {e}"
    matrix = Matrix(np, args["db"])
    frames = queue.Queue()

    def reader():
        try:
            while True:
                frames.put(read_frame(fin))
        except Exception as e:  # noqa: BLE001 - EOF (the hub went) or a broken frame
            frames.put(e)
    threading.Thread(target=reader, daemon=True).start()
    while True:
        try:
            item = frames.get(timeout=args["idle"])
        except queue.Empty:
            return 0  # nothing to do for a while: give the card's memory back
        if isinstance(item, Exception):
            return 0
        h, payload = item
        try:
            if not isinstance(h, dict):
                raise ValueError("not a message")
            op = h.get("op")
            if op == "quit":
                return 0
            if failed:
                raise RuntimeError(failed)
            if op == "hello":
                write_frame(fout, {"ok": True, "engine": engine.engine, "device": engine.device, "model": MODEL})
            elif op == "images":
                n = int(h.get("n", 0))
                if n < 1 or len(payload) != n * PIXELS:
                    raise ValueError(f"expected {n} photos of {PIXELS} bytes")
                if os.environ.get("STARGATE_SMART_FAKE_CRASH") == "images":
                    os._exit(3)
                v = engine.images(np.frombuffer(payload, dtype=np.uint8))
                v /= np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)
                write_frame(fout, {"ok": True, "n": n}, v.astype("<f2").tobytes())
            elif op == "search":
                if os.environ.get("STARGATE_SMART_FAKE_CRASH") == "search":
                    os._exit(3)
                t = engine.text(str(h.get("text", ""))[:1000])
                t = t / max(float(np.linalg.norm(t)), 1e-12)
                if "n_ids" in h:  # the ids come after the header, as little-endian int64
                    if len(payload) != 8 * int(h["n_ids"]):
                        raise ValueError("expected 8 bytes per id")
                    ids = np.frombuffer(payload, dtype="<i8")
                else:
                    ids = h.get("ids") or []
                hits, total = matrix.search(t, ids, float(h.get("min", 0.5)),
                                            max(1, int(h.get("limit", 60))))
                write_frame(fout, {"ok": True, "hits": hits, "total": total})
            elif op == "similar":
                n = int(h.get("n", 0))
                if n < 0 or len(payload) != 16 * n:
                    raise ValueError("expected 8 bytes per id and 8 per date")
                ids = np.frombuffer(payload[:8 * n], dtype="<i8")
                times = np.frombuffer(payload[8 * n:], dtype="<i8")
                groups = matrix.similar(ids, times, float(h.get("min", 0.93)), int(h.get("window", 900)),
                                        max(1, min(int(h.get("neighbours", 40)), 200)))
                write_frame(fout, {"ok": True, "groups": groups})
            else:
                raise ValueError(f"unknown request {op!r}")
        except Exception as e:  # noqa: BLE001 - one bad request gets an answer, not an exit
            write_frame(fout, {"ok": False, "error": f"{type(e).__name__}: {e}"})


def main(argv):
    args = {"db": None, "models": None, "engine": "card", "idle": 600.0, "site": None}
    it = iter(argv)
    for a in it:
        if a.startswith("--") and a[2:] in args:
            args[a[2:]] = next(it)
    args["idle"] = float(args["idle"])
    if args["site"]:
        sys.path.insert(0, args["site"])
    fout = sys.stdout.buffer
    sys.stdout = sys.stderr  # nothing a library prints may land in the frames
    return serve(args, sys.stdin.buffer, fout)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
