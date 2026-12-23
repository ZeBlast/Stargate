"""The worker for Text in photos and scans, a child process the hub starts on demand.

It holds what the hub never loads: onnxruntime, numpy and three small PaddleOCR
models (PP-OCRv4: one finds lines of text, one turns a line the right way up,
one reads it). A bad model file or a crash ends this process, never the hub.
It exits by itself after a while with nothing to do.

Messages are the same frames as smart search's worker (stargate_smart_worker):
  hello {}                    -> {"engine", "device", "model"}
  read  {"w", "h"} + w*h*3 RGB -> {"text", "lines"}
  quit
The text comes back one line of the picture per line, top to bottom."""
import math
import os
import queue
import sys
import threading

import stargate_smart_worker as frames

MODEL = "PP-OCRv4"
MAX_SIDE = 2048                                # the hub never sends a bigger picture
MAX_PAYLOAD = MAX_SIDE * MAX_SIDE * 3 + 1024

# the files in the models folder
DET = "ch_PP-OCRv4_det_infer.onnx"
CLS = "ch_ppocr_mobile_v2.0_cls_infer.onnx"
REC = "ch_PP-OCRv4_rec_infer.onnx"

# Finding lines (PaddleOCR's DB settings, as RapidOCR ships them). Pictures are
# scaled so their short side is at least DET_MIN and their long side at most DET_MAX.
DET_MIN = 736
DET_MAX = 1600
THRESH = 0.3          # a pixel is text if the model is at least this sure
BOX_THRESH = 0.5      # a line is kept if its box averages at least this
UNCLIP = 1.6          # the model's boxes are drawn tight; this grows them back
MAX_BOXES = 1000
# Reading lines.
REC_H = 48
REC_MIN_W = 320
REC_MAX_W = 2400      # a very long line is squeezed to this
REC_BATCH = 8
TEXT_SCORE = 0.5      # a line read with less certainty than this is dropped
CLS_W = 192
CLS_THRESH = 0.9


def regions(np, mask, pred):
    """Connected areas of a 2-D bool array (4-neighbour), worked out from its
    runs. For each: the mean of `pred` over its pixels, and the smallest
    rectangle around it along its own slant, as (centre, u, v, half-length
    along u, half-length along v), u being the direction of its long side
    within 45 degrees of level and v a quarter turn from it (downwards)."""
    h, w = mask.shape
    p = np.zeros((h, w + 2), np.int8)
    p[:, 1:-1] = mask
    d = np.diff(p, axis=1)
    ry, rx0 = np.nonzero(d == 1)
    _, rx1 = np.nonzero(d == -1)   # one past each run's end; same order as the starts
    n = len(ry)
    if not n:
        return []
    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    first = np.searchsorted(ry, np.arange(h + 1)).tolist()
    xs, xe = rx0.tolist(), rx1.tolist()
    for y in range(1, h):
        i, i1, j, j1 = first[y - 1], first[y], first[y], first[y + 1]
        while i < i1 and j < j1:
            if xs[i] < xe[j] and xs[j] < xe[i]:
                a, b = find(i), find(j)
                if a != b:
                    parent[b] = a
            if xe[i] < xe[j]:
                i += 1
            else:
                j += 1
    _, lab = np.unique(np.array([find(k) for k in range(n)]), return_inverse=True)
    m = int(lab.max()) + 1
    # pixel sums per run, then per region: count, x, y, x*x, y*y, x*y, pred
    y = ry.astype(np.float64)
    a, b = rx0.astype(np.float64), (rx1 - 1).astype(np.float64)
    cnt = b - a + 1
    sx = cnt * (a + b) / 2

    def s2(k):
        return k * (k + 1) * (2 * k + 1) / 6
    sxx = s2(b) - s2(a - 1)
    cum = np.zeros((h, w + 1), np.float64)
    cum[:, 1:] = pred.astype(np.float64).cumsum(1)
    sp = cum[ry, rx1] - cum[ry, rx0]

    def per(v):
        return np.bincount(lab, weights=v, minlength=m)
    N, X, Y = per(cnt), per(sx), per(cnt * y)
    XX, YY, XY, P = per(sxx), per(cnt * y * y), per(sx * y), per(sp)
    mx, my = X / N, Y / N
    cxx, cyy, cxy = XX / N - mx * mx, YY / N - my * my, XY / N - mx * my
    th = 0.5 * np.arctan2(2 * cxy, cxx - cyy)
    th = np.where(th > np.pi / 4, th - np.pi / 2, np.where(th <= -np.pi / 4, th + np.pi / 2, th))
    ux, uy = np.cos(th), np.sin(th)
    # the rectangle's extent: each run's two end pixels, projected on u and v
    lo_u, hi_u = np.full(m, np.inf), np.full(m, -np.inf)
    lo_v, hi_v = np.full(m, np.inf), np.full(m, -np.inf)
    for xx in (a, b):
        dx, dy = xx - mx[lab], y - my[lab]
        pu = dx * ux[lab] + dy * uy[lab]
        pv = -dx * uy[lab] + dy * ux[lab]
        np.minimum.at(lo_u, lab, pu)
        np.maximum.at(hi_u, lab, pu)
        np.minimum.at(lo_v, lab, pv)
        np.maximum.at(hi_v, lab, pv)
    out = []
    for k in range(m):
        cu, cv = (lo_u[k] + hi_u[k]) / 2, (lo_v[k] + hi_v[k]) / 2
        c = (mx[k] + cu * ux[k] - cv * uy[k] + 0.5, my[k] + cu * uy[k] + cv * ux[k] + 0.5)
        out.append((c, (ux[k], uy[k]), (-uy[k], ux[k]), (hi_u[k] - lo_u[k] + 1) / 2, (hi_v[k] - lo_v[k] + 1) / 2,
                    P[k] / N[k]))
    return out


def det_size(w, h):
    r = 1.0
    if min(w, h) < DET_MIN:
        r = DET_MIN / min(w, h)
    if max(w, h) * r > DET_MAX:
        r = DET_MAX / max(w, h)
    return max(32, int(round(w * r / 32)) * 32), max(32, int(round(h * r / 32)) * 32)


def boxes_from(np, pred, w, h):
    """The model's text map (its own size) -> lines in the picture, each as
    its four corners (top left, bottom left, bottom right, top right)."""
    ph, pw = pred.shape
    mask = pred > THRESH
    grown = mask.copy()                  # a 2 x 2 dilation, as PaddleOCR does
    grown[:-1, :] |= mask[1:, :]
    g2 = grown.copy()
    g2[:, :-1] |= grown[:, 1:]
    sx, sy = w / pw, h / ph
    found = []
    for c, u, v, hu, hv, score in regions(np, g2, pred):
        if min(hu, hv) * 2 < 3 or score < BOX_THRESH:
            continue
        dist = (4 * hu * hv) * UNCLIP / (4 * (hu + hv))
        hu, hv = hu + dist, hv + dist
        if min(hu, hv) * 2 < 5:
            continue
        pts = []
        for su, sv in ((-1, -1), (-1, 1), (1, 1), (1, -1)):
            px = c[0] + su * hu * u[0] + sv * hv * v[0]
            py = c[1] + su * hu * u[1] + sv * hv * v[1]
            pts.append((min(max(px * sx, 0.0), float(w)), min(max(py * sy, 0.0), float(h))))
        found.append((score * hu * hv, pts))
    found.sort(key=lambda f: -f[0])  # past MAX_BOXES, the biggest and surest are kept
    return [pts for _, pts in found[:MAX_BOXES]]


def crop_line(im, pts):
    """The line inside four corners, straightened, as its own picture."""
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = pts
    cw = max(1, int(round(max(math.hypot(x3 - x0, y3 - y0), math.hypot(x2 - x1, y2 - y1)))))
    ch = max(1, int(round(max(math.hypot(x1 - x0, y1 - y0), math.hypot(x2 - x3, y2 - y3)))))
    return im.transform((cw, ch), 3, (x0, y0, x1, y1, x2, y2, x3, y3), 2)   # 3 = QUAD, 2 = bilinear


def lines_of(items):
    """[(corners, text)] -> lines, top to bottom, each left to right."""
    items = [((min(x for x, _ in p), min(y for _, y in p), max(x for x, _ in p), max(y for _, y in p)), t)
             for p, t in items]
    items = sorted(items, key=lambda it: ((it[0][1] + it[0][3]) / 2, it[0][0]))
    rows = []
    for box, text in items:
        cy, bh = (box[1] + box[3]) / 2, box[3] - box[1]
        for row in rows:
            if abs(row["cy"] - cy) < 0.5 * min(row["h"], bh):
                row["items"].append((box, text))
                break
        else:
            rows.append({"cy": cy, "h": bh, "items": [(box, text)]})
    rows.sort(key=lambda r: r["cy"])
    return [" ".join(t for _, t in sorted(r["items"], key=lambda it: it[0][0])) for r in rows]


class OnnxOcr:
    def __init__(self, models):
        import numpy as np
        import onnxruntime as ort
        self.np = np
        so = ort.SessionOptions()
        so.log_severity_level = 3
        so.intra_op_num_threads = max(1, min(4, (os.cpu_count() or 2) // 2))  # leaves the rest of the PC free
        prov = ["CPUExecutionProvider"]

        def session(name):
            return ort.InferenceSession(os.path.join(models, name), so, providers=prov)
        self.det, self.cls, self.rec = session(DET), session(CLS), session(REC)
        chars = self.rec.get_modelmeta().custom_metadata_map.get("character", "").split("\n")
        self.chars = [""] + chars + [" "]   # 0 is CTC's blank; the last is a space
        width = self.rec.get_outputs()[0].shape[-1]
        if isinstance(width, int) and width != len(self.chars):
            raise ValueError(f"the reading model knows {width} characters, its list has {len(self.chars)}")
        self.engine, self.device = "processor", "Processor"

    def _norm(self, im, w, h):
        np = self.np
        a = np.asarray(im.convert("RGB").resize((w, h), 2), dtype=np.float32)   # 2 = bilinear
        return ((a / 255.0 - 0.5) / 0.5).transpose(2, 0, 1)

    def detect(self, im):
        np = self.np
        w, h = im.size
        dw, dh = det_size(w, h)
        x = self._norm(im, dw, dh)[None]
        pred = self.det.run(None, {self.det.get_inputs()[0].name: x})[0][0, 0]
        return boxes_from(np, pred, w, h)

    def _batch(self, crops, height, width_of):
        np = self.np
        widths = [width_of(c) for c in crops]
        mw = max(widths)
        x = np.zeros((len(crops), 3, height, mw), np.float32)
        for k, (c, cw) in enumerate(zip(crops, widths)):
            x[k, :, :, :cw] = self._norm(c, cw, height)
        return x

    def upright(self, crops):
        """Turns lines the model sees as upside down (180 degrees)."""
        def width(c):
            return min(CLS_W, max(1, math.ceil(REC_H * c.size[0] / max(1, c.size[1]))))
        name = self.cls.get_inputs()[0].name
        for i in range(0, len(crops), REC_BATCH):
            part = crops[i:i + REC_BATCH]
            x = self._batch(part, REC_H, width)
            if x.shape[3] < CLS_W:
                x = self.np.pad(x, ((0, 0), (0, 0), (0, 0), (0, CLS_W - x.shape[3])))
            p = self.cls.run(None, {name: x})[0]
            for k, row in enumerate(p):
                if int(row.argmax()) == 1 and float(row[1]) > CLS_THRESH:
                    crops[i + k] = crops[i + k].rotate(180)
        return crops

    def recognise(self, crops):
        np = self.np
        order = sorted(range(len(crops)), key=lambda k: crops[k].size[0] / max(1, crops[k].size[1]))
        out = [("", 0.0)] * len(crops)
        name = self.rec.get_inputs()[0].name
        for i in range(0, len(order), REC_BATCH):
            ids = order[i:i + REC_BATCH]
            part = [crops[k] for k in ids]
            ratio = max(c.size[0] / max(1, c.size[1]) for c in part)
            mw = min(REC_MAX_W, max(REC_MIN_W, math.ceil(REC_H * ratio)))

            def width(c, mw=mw):
                return min(mw, max(1, math.ceil(REC_H * c.size[0] / max(1, c.size[1]))))
            x = self._batch(part, REC_H, width)
            if x.shape[3] < mw:
                x = np.pad(x, ((0, 0), (0, 0), (0, 0), (0, mw - x.shape[3])))
            p = self.rec.run(None, {name: x})[0]
            idx, conf = p.argmax(2), p.max(2)
            for k, (seq, cf) in enumerate(zip(idx, conf)):
                keep = seq != 0
                keep[1:] &= seq[1:] != seq[:-1]
                chars = [self.chars[c] for c in seq[keep].tolist() if c < len(self.chars)]
                out[ids[k]] = ("".join(chars), float(cf[keep].mean()) if keep.any() else 0.0)
        return out

    def read(self, im):
        """A Pillow RGB image -> its text, one line per line."""
        boxes = self.detect(im)
        if not boxes:
            return []
        crops = []
        for b in boxes:
            c = crop_line(im, b)
            if c.size[1] >= 1.5 * c.size[0]:
                c = c.transpose(2)   # ROTATE_90: a line written up the page
            crops.append(c)
        crops = self.upright(crops)
        read = self.recognise(crops)
        items = [(b, t.strip()) for b, (t, s) in zip(boxes, read) if s >= TEXT_SCORE and t.strip()]
        return lines_of(items)


class FakeOcr:
    """For tests (STARGATE_OCR_FAKE=1): a picture's words are chosen by its
    average colour, so they survive JPEG copies and resizing."""
    engine, device = "fake", "Test engine"
    WORDS = {(220, 20, 20): ["CORNER HARDWARE", "TOTAL 25.15"],
             (20, 200, 20): ["Flight QX7R2P", "Gate B42"],
             (128, 128, 128): ["LEASE AGREEMENT", "456 Oak Avenue"]}

    def __init__(self, models=None):
        pass

    def read(self, im):
        small = im.convert("RGB").resize((8, 8))
        px = list(small.getdata())
        avg = tuple(sum(p[i] for p in px) / len(px) for i in range(3))
        if sum((a - b) ** 2 for a, b in zip(avg, (250, 0, 250))) < 40 ** 2:
            raise RuntimeError("the model choked on this picture")  # as a real one can on an odd picture
        for c, words in self.WORDS.items():
            if sum((a - b) ** 2 for a, b in zip(avg, c)) < 40 ** 2:
                return list(words)
        return []


def serve(args, fin, fout):
    from PIL import Image
    fake = os.environ.get("STARGATE_OCR_FAKE") == "1"
    engine, failed = None, None
    try:
        engine = FakeOcr() if fake else OnnxOcr(args["models"])
    except Exception as e:  # noqa: BLE001 - reported on hello; the hub says why on the setting
        failed = f"{type(e).__name__}: {e}"
    q = queue.Queue()

    def reader():
        try:
            while True:
                q.put(frames.read_frame(fin, MAX_PAYLOAD))
        except Exception as e:  # noqa: BLE001 - EOF (the hub went) or a broken frame
            q.put(e)
    threading.Thread(target=reader, daemon=True).start()
    while True:
        try:
            item = q.get(timeout=args["idle"])
        except queue.Empty:
            return 0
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
                frames.write_frame(fout, {"ok": True, "engine": engine.engine, "device": engine.device, "model": MODEL})
            elif op == "read":
                w, hh = int(h.get("w", 0)), int(h.get("h", 0))
                if not (0 < w <= MAX_SIDE and 0 < hh <= MAX_SIDE) or len(payload) != w * hh * 3:
                    raise ValueError(f"expected a picture of {w} x {hh} RGB pixels, at most {MAX_SIDE} on a side")
                if os.environ.get("STARGATE_OCR_FAKE_CRASH") == "read":
                    os._exit(3)
                try:
                    lines = engine.read(Image.frombytes("RGB", (w, hh), payload))
                except Exception as e:  # noqa: BLE001 - this picture, not the engine: the hub moves on
                    frames.write_frame(fout, {"ok": False, "unreadable": True, "error": f"{type(e).__name__}: {e}"})
                    continue
                frames.write_frame(fout, {"ok": True, "text": "\n".join(lines), "lines": len(lines)})
            else:
                raise ValueError(f"unknown request {op!r}")
        except Exception as e:  # noqa: BLE001 - one bad request gets an answer, not an exit
            frames.write_frame(fout, {"ok": False, "error": f"{type(e).__name__}: {e}"})


def main(argv):
    args = {"models": None, "idle": 600.0, "site": None}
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
    code = main(sys.argv[1:])
    sys.stderr.flush()
    os._exit(code)  # at once: the thread still reading the hub's pipe can't hold up the exit
