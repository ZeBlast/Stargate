"""Check Text in photos' real models by hand (the tests use a fake engine).

  python tools/ocr_check.py --models DIR [--site DIR] picture-or-pdf ...
      reads each picture (or each scanned page of a PDF) with the worker's
      real engine and prints the lines it found and how long it took.
  python tools/ocr_check.py --download HOME
      fetches the pinned models into HOME/.cache/ocr/models, as turning the
      setting on does, and checks them.

Needs onnxruntime and numpy (requirements-ocr.txt): a separate venv or --site.
Nothing is sent anywhere except the --download request to PyPI's file host."""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))


def main(argv):
    args, files = {"models": None, "site": None, "download": None}, []
    it = iter(argv)
    for a in it:
        if a.startswith("--") and a[2:] in args:
            args[a[2:]] = next(it)
        else:
            files.append(a)
    if args["site"]:
        sys.path.insert(0, args["site"])
    import stargate_ocr
    if args["download"]:
        stargate_ocr.download_models(args["download"], print)
        print("Models ready in", stargate_ocr.models_dir(args["download"]))
        return 0
    if not args["models"] or not files:
        print(__doc__)
        return 2
    from PIL import Image
    import stargate_ocr_worker as W
    t = time.time()
    engine = W.OnnxOcr(args["models"])
    print(f"Models loaded in {time.time() - t:.2f} s")
    for f in files:
        pages = stargate_ocr.scanned_pages(f) if f.lower().endswith(".pdf") else [f]
        for n, page in enumerate(pages, 1):
            w, h, data = stargate_ocr.pixels(page)
            t = time.time()
            lines = engine.read(Image.frombytes("RGB", (w, h), data))
            label = f"{f} page {n}" if f.lower().endswith(".pdf") else f
            print(f"== {label} ({w} x {h}, {time.time() - t:.2f} s)")
            print("\n".join(lines) or "(no words)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
