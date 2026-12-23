"""Getting smart search ready, and taking it all away again.

Everything goes in .cache/smart/ under Stargate's folder: the packages
(pip --target, hashes required, never into Python itself) in site/, the
model files in models/. Each model file is fetched from one pinned Hugging
Face commit and checked against the SHA-256 below before it's kept; until
then it's a .part file, removed if anything goes wrong or on the next start."""
import hashlib
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

import stargate_proc

# Xenova/siglip-base-patch16-224, ONNX export of google/siglip-base-patch16-224 (Apache-2.0).
MODEL_REV = "4649052661e53c7000355844105f8a1792088239"
HF = f"https://huggingface.co/Xenova/siglip-base-patch16-224/resolve/{MODEL_REV}/"
MODEL_FILES = {
    "vision_model_fp16.onnx": ("onnx/vision_model_fp16.onnx", 186142673,
                               "7287a8e9cbf4f2eedd66e8dc5cf584be03108f4e4a24331879ac6ef7ac7c878f"),
    "text_model.onnx": ("onnx/text_model.onnx", 441332132,
                        "3aa7fdbd20eaa8740cce17bf82913de641fcb632a768fed59f661cdcd0c32553"),
    "tokenizer.json": ("tokenizer.json", 2398744,
                       "4a17c975210be5ab4c36b47d8dae4eefb866dbfb1e676e394aad85dc30a3ae08"),
    # the processor's full-precision model: fetched only if the card can't be used
    "vision_model.onnx": ("onnx/vision_model.onnx", 371819850,
                          "f89d41bac7f4d4b87e010a467d93f98689d708916ed22f5a07f96fdfa26f475f"),
}
CARD_FILES = ("vision_model_fp16.onnx", "text_model.onnx", "tokenizer.json")
CPU_FILES = ("vision_model.onnx", "text_model.onnx", "tokenizer.json")
REQUIREMENTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "requirements-smart.txt")


class SetupError(Exception):
    """Something the setting can show as is."""


def smart_dir(home):
    return os.path.join(home, ".cache", "smart")


def models_dir(home):
    return os.path.join(smart_dir(home), "models")


def site_dir(home):
    return os.path.join(smart_dir(home), "site")


def clean_partials(home):
    d = models_dir(home)
    if os.path.isdir(d):
        for n in os.listdir(d):
            if n.endswith(".part"):
                try:
                    os.remove(os.path.join(d, n))
                except OSError:
                    pass
    tmp = site_dir(home) + ".part"
    if os.path.isdir(tmp):
        shutil.rmtree(tmp, ignore_errors=True)


def remove_all(home, wait=10.0, folder=None):
    """Delete everything (in `folder`, else .cache/smart). Windows keeps a DLL
    locked for a moment after the worker that loaded it has ended, so a file
    still in use is tried again for up to `wait` seconds; what's left after
    that goes at the next start."""
    d = folder or smart_dir(home)
    deadline = time.time() + wait
    while True:
        shutil.rmtree(d, ignore_errors=True)
        if not os.path.exists(d) or time.time() > deadline:
            return not os.path.exists(d)
        time.sleep(0.25)


def used_bytes(home):
    total = 0
    for d, _, names in os.walk(smart_dir(home)):
        for n in names:
            try:
                total += os.path.getsize(os.path.join(d, n))
            except OSError:
                pass
    return total


def ready(home, names=CARD_FILES, files=None):
    files = files or MODEL_FILES
    d = models_dir(home)
    for n in names:
        p = os.path.join(d, n)
        if not os.path.isfile(p) or os.path.getsize(p) != files[n][1]:
            return False
    return True


def packages_ready(home):
    return os.path.isdir(os.path.join(site_dir(home), "onnxruntime"))


def _mb(n):
    return f"{n / 1e6:,.0f} MB"


def download(home, names, progress, base_url=HF, files=None, stop=None, chunk=1 << 20, on_chunk=None):
    """Fetch the named model files that aren't here yet. Raises SetupError."""
    files = files or MODEL_FILES
    d = models_dir(home)
    os.makedirs(d, exist_ok=True)
    todo = [n for n in names if not ready(home, (n,), files)]
    total = sum(files[n][1] for n in todo)
    done = 0
    for n in todo:
        path, size, sha = files[n]
        final = os.path.join(d, n)
        part = final + ".part"
        h = hashlib.sha256()
        try:
            req = urllib.request.Request(base_url + path, headers={"User-Agent": "Stargate"})
            with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
                while True:
                    if stop is not None and stop.is_set():
                        raise SetupError("Stopped")
                    buf = r.read(chunk)
                    if not buf:
                        break
                    f.write(buf)
                    h.update(buf)
                    done += len(buf)
                    if on_chunk:
                        on_chunk(len(buf))
                    progress(f"Downloading the model: {_mb(done)} of {_mb(total)}")
            if os.path.getsize(part) != size or h.hexdigest() != sha:
                raise SetupError(f"The model file {n} didn't match what Stargate expects; nothing was kept")
            os.replace(part, final)
        except (urllib.error.URLError, OSError) as e:
            _drop(part)
            if isinstance(e, urllib.error.HTTPError):
                raise SetupError(f"Couldn't download the model ({e.code} from huggingface.co)") from e
            raise SetupError("No internet connection (couldn't reach huggingface.co)") from e
        except BaseException:
            _drop(part)
            raise


def _drop(p):
    try:
        os.remove(p)
    except OSError:
        pass


def install_packages(home, progress, pip=None, requirements=REQUIREMENTS, dest=None, size="about 140 MB"):
    """pip, with the hashes in `requirements` required, into a fresh folder
    that only becomes `dest` (smart search's site/) when it all worked.
    Raises SetupError."""
    pip = pip or [sys.executable, "-m", "pip"]
    final = dest or site_dir(home)
    tmp = final + ".part"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(os.path.dirname(final), exist_ok=True)
    progress(f"Installing the packages ({size})")
    try:
        r = stargate_proc.run(pip + ["install", "--target", tmp, "--no-deps", "--require-hashes", "--only-binary=:all:",
                                     "--disable-pip-version-check", "--no-input", "-q", "-r", requirements],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=1800)
    except (OSError, subprocess.SubprocessError) as e:
        shutil.rmtree(tmp, ignore_errors=True)
        raise SetupError(f"Couldn't run pip: {e}") from e
    if r.returncode != 0:
        shutil.rmtree(tmp, ignore_errors=True)
        out = r.stdout.decode("utf-8", "replace")
        if any(s in out for s in ("getaddrinfo", "Failed to establish a new connection", "NewConnectionError",
                                  "No such host", "Temporary failure in name resolution")):
            raise SetupError("No internet connection (couldn't reach the Python package index)")
        lines = [ln.strip() for ln in out.splitlines() if ln.strip() and "notice" not in ln]
        raise SetupError(f"Installing the packages failed: {(lines or ['pip gave no reason'])[-1][:300]}")
    shutil.rmtree(final, ignore_errors=True)
    os.replace(tmp, final)
