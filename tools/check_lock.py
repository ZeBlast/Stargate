"""Check requirements.txt against every platform Stargate runs on.

    python tools/check_lock.py            (needs internet access to pypi.org)

requirements.txt is installed with --require-hashes, so pip refuses to start
if ANY package it needs on that computer is missing from the file. A lock
made on one system can silently leave out packages that only another system
needs (qrcode needs colorama on Windows only). For Windows (x64, ARM64),
macOS (Apple silicon, Intel) and Linux (x86-64, ARM64), on Python 3.11 to
3.14, this checks that:
  1. every package needed (requirements.in and everything those need, with
     each dependency's own platform conditions applied) is pinned in
     requirements.txt with a condition that's true there, at a version the
     dependency accepts;
  2. each of those pins has a hashed wheel for that system whenever PyPI
     publishes one. Where the package itself publishes no wheel for a system
     (pip would have to compile it), that's printed as a NOTE, not a problem.
It reads only PyPI's public metadata for the pinned versions.
"""
import json
import os
import re
import sys
import urllib.request

try:
    from packaging.requirements import Requirement
    from packaging.tags import compatible_tags, cpython_tags, mac_platforms
    from packaging.utils import canonicalize_name, parse_wheel_filename
except ImportError:  # not installed: use the copy that comes with pip
    from pip._vendor.packaging.requirements import Requirement
    from pip._vendor.packaging.tags import compatible_tags, cpython_tags, mac_platforms
    from pip._vendor.packaging.utils import canonicalize_name, parse_wheel_filename

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PYTHONS = [(3, 11), (3, 12), (3, 13), (3, 14)]
LINUX = lambda arch: [f"manylinux_2_{n}_{arch}" for n in range(39, 16, -1)] + [f"manylinux2014_{arch}", "linux_" + arch]
SYSTEMS = {
    "Windows x64": ({"sys_platform": "win32", "platform_system": "Windows", "os_name": "nt", "platform_machine": "AMD64"}, ["win_amd64"]),
    "Windows ARM64": ({"sys_platform": "win32", "platform_system": "Windows", "os_name": "nt", "platform_machine": "ARM64"}, ["win_arm64"]),
    "macOS Apple silicon": ({"sys_platform": "darwin", "platform_system": "Darwin", "os_name": "posix", "platform_machine": "arm64"},
                            list(mac_platforms((14, 0), "arm64"))),
    "macOS Intel": ({"sys_platform": "darwin", "platform_system": "Darwin", "os_name": "posix", "platform_machine": "x86_64"},
                    list(mac_platforms((13, 0), "x86_64"))),
    "Linux x86-64": ({"sys_platform": "linux", "platform_system": "Linux", "os_name": "posix", "platform_machine": "x86_64"}, LINUX("x86_64")),
    "Linux ARM64": ({"sys_platform": "linux", "platform_system": "Linux", "os_name": "posix", "platform_machine": "aarch64"}, LINUX("aarch64")),
}


def parse_lock(path):
    """name -> (version, marker or None, set of sha256)."""
    with open(path) as f:
        text = re.sub(r"\\\n\s*", " ", f.read())
    pins = {}
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        hashes = set(re.findall(r"--hash=sha256:([0-9a-f]{64})", line))
        spec = re.sub(r"--hash=sha256:[0-9a-f]{64}", "", line).strip()
        req = Requirement(spec)
        (op, ver), = [(s.operator, s.version) for s in req.specifier]
        assert op == "==", spec
        pins[canonicalize_name(req.name)] = (ver, req.marker, hashes)
    return pins


def top_level(path):
    with open(path) as f:
        return [Requirement(x.split("#", 1)[0].strip()) for x in f if x.split("#", 1)[0].strip()]


def pypi(name, version):
    with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{version}/json", timeout=30) as r:
        d = json.load(r)
    return d["info"].get("requires_dist") or [], d["urls"]


def main():
    pins = parse_lock(os.path.join(HERE, "requirements.txt"))
    meta = {n: pypi(n, v) for n, (v, _, _) in pins.items()}
    problems, notes = [], []
    for system, (env0, platforms) in SYSTEMS.items():
        for py in PYTHONS:
            env = dict(env0, python_version=f"{py[0]}.{py[1]}", python_full_version=f"{py[0]}.{py[1]}.0",
                       implementation_name="cpython", platform_python_implementation="CPython", extra="")
            tags = set(cpython_tags(py, platforms=platforms)) | set(compatible_tags(py, platforms=platforms))
            todo, seen = list(top_level(os.path.join(HERE, "requirements.in"))), set()
            while todo:
                req = todo.pop()
                if req.marker and not req.marker.evaluate(env):
                    continue
                n = canonicalize_name(req.name)
                if n in seen:
                    continue
                seen.add(n)
                where = f"{system}, Python {py[0]}.{py[1]}"
                if n not in pins:
                    problems.append(f"{where}: {req.name} is needed but not in requirements.txt")
                    continue
                ver, marker, hashes = pins[n]
                if marker and not marker.evaluate(env):
                    problems.append(f"{where}: {req.name} is needed but its line's condition ({marker}) excludes it")
                if not req.specifier.contains(ver, prereleases=True):
                    problems.append(f"{where}: {req.name}=={ver} doesn't satisfy {req}")
                ok = False
                for u in meta[n][1]:
                    if u["digests"]["sha256"] not in hashes or not u["filename"].endswith(".whl"):
                        continue
                    if set(parse_wheel_filename(u["filename"])[3]) & tags:
                        ok = True
                        break
                if not ok:
                    if any(u["filename"].endswith(".whl") and set(parse_wheel_filename(u["filename"])[3]) & tags
                           for u in meta[n][1]):
                        problems.append(f"{where}: a wheel of {req.name}=={ver} for here exists but its hash isn't in requirements.txt")
                    else:  # nothing published for this system: pip would have to build it from source
                        notes.append(f"{where}: {req.name}=={ver} has no ready-made wheel for this system (pip would build it from source)")
                for r in meta[n][0]:
                    rq = Requirement(r)
                    if rq.marker and "extra" in str(rq.marker):
                        continue  # optional extras Stargate doesn't ask for
                    todo.append(rq)
            extra_pins = {n for n, (v, m, h) in pins.items() if n not in seen and not (m and not m.evaluate(env))}
            if extra_pins:
                problems.append(f"{system}, Python {py[0]}.{py[1]}: pinned but not needed: {sorted(extra_pins)}")
    for p in sorted(set(notes)):
        print("NOTE:", p)
    for p in sorted(set(problems)):
        print("PROBLEM:", p)
    print(f"Checked {len(pins)} pins on {len(SYSTEMS)} systems x {len(PYTHONS)} Python versions: "
          + ("no problems in requirements.txt." if not problems else f"{len(set(problems))} problem(s)."))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
