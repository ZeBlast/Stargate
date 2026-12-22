"""Check smart search's real model by hand (the tests use a fake one).

  python tools/smart_check.py --constants
      reads SigLIP's logit scale and bias from the original checkpoint (only
      the header and 8 bytes, by range requests) and prints them.
  python tools/smart_check.py --models DIR --photos DIR [--site DIR] [--limit N] [--sheet OUT] [query ...]
      runs the worker's real engine on the graphics card and on the processor,
      prints photos per second, how far apart the two are, and the best
      matches per query with their scores. --sheet writes a contact sheet of
      each query's top 8 (for judging the threshold by eye).

Needs onnxruntime-directml, numpy and tokenizers: a separate venv or --site.
Nothing is sent anywhere except the --constants range requests."""
import glob
import json
import math
import os
import struct
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

CHECKPOINT = ("https://huggingface.co/google/siglip-base-patch16-224/resolve/"
              "7fd15f0689c79d79e38b1c2e2e2370a7bf2761ed/model.safetensors")
QUERIES = ["a dog", "a cat", "a beach", "food on a plate", "a car", "a screenshot of a video game",
           "people smiling", "a page of text", "snow", "a sunset", "a building at night", "a tree"]


def constants():
    def get(rng):
        r = urllib.request.Request(CHECKPOINT, headers={"Range": rng, "User-Agent": "stargate-check"})
        return urllib.request.urlopen(r, timeout=60).read()
    n = struct.unpack("<Q", get("bytes=0-7"))[0]
    hdr = json.loads(get(f"bytes=8-{8 + n - 1}"))
    out = {}
    for k in ("logit_scale", "logit_bias"):
        a, b = hdr[k]["data_offsets"]
        out[k] = struct.unpack("<f", get(f"bytes={8 + n + a}-{8 + n + b - 1}"))[0]
    print(f"logit_scale {out['logit_scale']:.6f} -> SCALE {math.exp(out['logit_scale']):.4f}")
    print(f"logit_bias  {out['logit_bias']:.6f} -> BIAS  {out['logit_bias']:.4f}")


def main(argv):
    if "--constants" in argv:
        return constants()
    opts = {"--models": None, "--photos": None, "--site": None, "--limit": "300", "--sheet": None}
    queries, it = [], iter(argv)
    for a in it:
        if a in opts:
            opts[a] = next(it)
        else:
            queries.append(a)
    if opts["--site"]:
        sys.path.insert(0, opts["--site"])
    import numpy as np
    import stargate_smart
    import stargate_smart_worker as W
    files = sorted(f for e in ("jpg", "jpeg", "png", "heic", "webp")
                   for f in glob.glob(os.path.join(opts["--photos"], "**", "*." + e), recursive=True))
    step = max(1, len(files) // int(opts["--limit"]))
    files = files[::step][:int(opts["--limit"])]
    t = time.perf_counter()
    pix, kept = [], []
    for f in files:
        try:
            pix.append(stargate_smart.pixels_of(stargate_smart.open_upright(f)))
            kept.append(f)
        except Exception as e:  # noqa: BLE001
            print("  skipped", f, e)
    print(f"{len(kept)} photos decoded in {time.perf_counter() - t:.1f} s")
    arr = np.frombuffer(b"".join(pix), dtype=np.uint8)
    out = {}
    for engine in ("card", "processor"):
        try:
            e = W.OnnxEngine(opts["--models"], engine)
        except Exception as ex:  # noqa: BLE001
            print(f"{engine}: couldn't start: {ex}")
            continue
        t = time.perf_counter()
        v = np.concatenate([e.images(arr[i * W.PIXELS:(i + 32) * W.PIXELS]) for i in range(0, len(kept), 32)])
        dt = time.perf_counter() - t
        out[engine] = (e, v / np.linalg.norm(v, axis=1, keepdims=True))
        print(f"{engine}: {e.device}: {len(kept) / dt:.0f} photos/s")
    if len(out) == 2:
        cos = np.sum(out["card"][1] * out["processor"][1], axis=1)
        print(f"card vs processor: mean cosine {cos.mean():.4f}, worst {cos.min():.4f}")
    e, V = out.get("card") or out["processor"]
    sheets = []
    for q in queries or QUERIES:
        t = e.text(q)
        t = t / np.linalg.norm(t)
        p = W.prob(np, V @ t)
        order = np.argsort(-p)
        print(f"\n{q!r}: above 0.001: {(p >= 0.001).sum()}, 0.01: {(p >= 0.01).sum()}, 0.05: {(p >= 0.05).sum()}, "
              f"0.1: {(p >= 0.1).sum()}, median {np.median(p):.2e}")
        for i in order[:5]:
            print(f"   {p[i]:.4f}  {os.path.relpath(kept[i], opts['--photos'])}")
        sheets.append((q, [(kept[i], float(p[i])) for i in order[:8]]))
    if opts["--sheet"]:
        from PIL import Image, ImageDraw
        cell = 160
        sheet = Image.new("RGB", (cell * 8, (cell + 18) * len(sheets)), (255, 255, 255))
        d = ImageDraw.Draw(sheet)
        for r, (q, top) in enumerate(sheets):
            y = r * (cell + 18)
            for c, (f, s) in enumerate(top):
                im = stargate_smart.open_upright(f).convert("RGB")
                im.thumbnail((cell, cell - 14))
                sheet.paste(im, (c * cell, y + 18))
                d.text((c * cell + 2, y + 4), f"{s:.3f}", fill=(200, 0, 0))
            d.text((2, y + 4 + (cell // 2)), q[:20], fill=(0, 0, 255))
        sheet.save(opts["--sheet"], quality=85)
        print("sheet:", opts["--sheet"])


if __name__ == "__main__":
    main(sys.argv[1:])
