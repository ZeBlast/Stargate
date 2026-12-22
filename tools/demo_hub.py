"""The demo hub behind the website preview.

    python demo_hub.py APP_CHECKOUT INFO_JSON [--smart-from HUB_FOLDER]

Every picture is drawn here (landscapes and flowers made of gradients and
shapes), so no real photo, name or device appears. With --smart-from, the
smart search files (HUB_FOLDER/.cache/smart) are copied in so searches can
look inside the pictures; nothing else is read from that folder. Writes
{"base", "home", "pin"} to INFO_JSON and runs until killed."""
import argparse
import io
import json
import math
import os
import random
import shutil
import subprocess
import sys
import time

ap = argparse.ArgumentParser()
ap.add_argument("app")
ap.add_argument("info")
ap.add_argument("--smart-from")
args = ap.parse_args()
tree, info = args.app, args.info
sys.path.insert(0, os.path.join(tree, "tests"))
import hubtest  # noqa: E402
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont  # noqa: E402

random.seed(7)
NOW, DAY = time.time(), 86400
HERE = os.path.dirname(os.path.abspath(__file__))

SKIES = {
    "dawn": [(40, 50, 110), (230, 140, 120), (255, 210, 150)],
    "day": [(60, 120, 210), (140, 190, 240), (215, 235, 250)],
    "dusk": [(30, 20, 70), (170, 60, 110), (250, 160, 80)],
    "night": [(5, 8, 25), (20, 30, 70), (50, 60, 110)],
    "mist": [(150, 165, 185), (195, 205, 215), (230, 232, 235)],
}


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def grad(stops, t):
    t = max(0.0, min(1.0, t)) * (len(stops) - 1)
    i = min(int(t), len(stops) - 2)
    return lerp(stops[i], stops[i + 1], t - i)


def landscape(kind, w=1600, h=1067, water=False, seed=0):
    rnd = random.Random(seed)
    sky = SKIES[kind]
    im = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(im)
    horizon = int(h * rnd.uniform(0.55, 0.7))
    for y in range(h):
        d.line([(0, y), (w, y)], fill=grad(sky, y / horizon))
    if kind == "night":
        for _ in range(260):
            x, y = rnd.randrange(w), rnd.randrange(horizon)
            r = rnd.choice([1, 1, 1, 2])
            d.ellipse([x - r, y - r, x + r, y + r], fill=(230, 235, 255))
    # sun or moon
    sx, sy = rnd.randint(int(w * 0.2), int(w * 0.8)), rnd.randint(int(horizon * 0.25), int(horizon * 0.8))
    sr = rnd.randint(40, 90)
    glow = Image.new("RGB", (w, h), (0, 0, 0))
    gd = ImageDraw.Draw(glow)
    sun = (255, 240, 200) if kind != "night" else (235, 235, 245)
    gd.ellipse([sx - sr * 3, sy - sr * 3, sx + sr * 3, sy + sr * 3], fill=tuple(int(c * 0.35) for c in sun))
    glow = glow.filter(ImageFilter.GaussianBlur(sr))
    im = ImageChops.screen(im, glow)
    d = ImageDraw.Draw(im)
    if kind not in ("mist",):
        d.ellipse([sx - sr, sy - sr, sx + sr, sy + sr], fill=sun)
    # mountain layers, far to near
    base = sky[1]
    layers = rnd.randint(3, 4)
    for k in range(layers):
        t = (k + 1) / layers
        col = lerp(lerp(sky[2], sky[0], 0.55), (14, 20, 32), 0.2 + 0.7 * t)
        top = horizon - int(h * rnd.uniform(0.12, 0.3) * (1 - t * 0.5))
        pts = [(0, h)]
        x, y = 0, top + rnd.randint(-40, 40)
        while x <= w:
            pts.append((x, y))
            x += rnd.randint(30, 90)
            y = max(int(h * 0.2), min(horizon + int(h * 0.05) * k, y + rnd.randint(-60, 60)))
        pts += [(w, y), (w, h)]
        d.polygon(pts, fill=col)
    if water:
        wy = horizon + int(h * 0.06)
        top = im.crop((0, wy - (h - wy), w, wy)).transpose(Image.FLIP_TOP_BOTTOM)
        water_im = Image.blend(top, Image.new("RGB", top.size, (20, 40, 70)), 0.45)
        im.paste(water_im.filter(ImageFilter.GaussianBlur(2)), (0, wy))
        d = ImageDraw.Draw(im)
        for _ in range(120):
            y = rnd.randint(wy, h)
            x = rnd.randrange(w)
            d.line([(x, y), (x + rnd.randint(20, 80), y)], fill=lerp(sky[2], (255, 255, 255), 0.3), width=1)
    if kind == "mist":
        im = Image.blend(im, Image.new("RGB", (w, h), (225, 228, 232)), 0.25)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=86)
    return buf.getvalue()


def flower(seed, w=1200, h=1200):
    rnd = random.Random(seed)
    bg = rnd.choice([(30, 60, 35), (45, 70, 40), (25, 45, 30)])
    im = Image.new("RGB", (w, h), bg)
    d = ImageDraw.Draw(im)
    for _ in range(40):
        x, y, r = rnd.randrange(w), rnd.randrange(h), rnd.randint(30, 120)
        d.ellipse([x - r, y - r, x + r, y + r], fill=lerp(bg, (90, 140, 70), rnd.random()))
    im = im.filter(ImageFilter.GaussianBlur(18))
    d = ImageDraw.Draw(im)
    petal = rnd.choice([(235, 90, 120), (250, 200, 60), (180, 110, 230), (250, 250, 245), (250, 130, 60)])
    cx, cy = w // 2 + rnd.randint(-120, 120), h // 2 + rnd.randint(-120, 120)
    n = rnd.randint(6, 12)
    for i in range(n):
        a = 2 * math.pi * i / n
        px, py = cx + math.cos(a) * 170, cy + math.sin(a) * 170
        d.ellipse([px - 120, py - 120, px + 120, py + 120], fill=lerp(petal, (255, 255, 255), 0.1 * (i % 2)))
    d.ellipse([cx - 90, cy - 90, cx + 90, cy + 90], fill=(240, 190, 50))
    buf = io.BytesIO()
    im.filter(ImageFilter.GaussianBlur(1)).save(buf, "JPEG", quality=86)
    return buf.getvalue()


files, times = {}, {}
kinds = list(SKIES)
plan = [
    ("Pictures/Holidays/Coast", "beach", 16, True),
    ("Pictures/Holidays/Mountains", "peak", 14, False),
    ("Pictures/Lake weekend", "lake", 10, True),
]
age = 3
for folder, stem, n, water in plan:
    for i in range(n):
        name = f"{folder}/{stem}-{i + 1:02d}.jpg"
        files[name] = landscape(kinds[(i + len(stem)) % len(kinds)], water=water and i % 3 != 2, seed=hash(name) & 0xffff)
        times[name] = NOW - (age + i * 0.4) * DAY
    age += 40
for i in range(14):
    name = f"Pictures/Garden/garden-{i + 1:02d}.jpg"
    files[name] = flower(i)
    times[name] = NOW - (130 + i * 6) * DAY
for i in range(10):
    name = f"Pictures/Sky/night-{i + 1:02d}.jpg"
    files[name] = landscape("night" if i % 2 == 0 else "dusk", seed=900 + i)
    times[name] = NOW - (220 + i * 9) * DAY


def checklist_pdf():
    """A real two-page PDF, so the viewer can show it."""
    pages = []
    for title, lines in [("Trip checklist", ["Passport and tickets", "Charger and cables", "Rain jacket",
                                             "Sun cream", "Snacks for the drive", "Spare memory card"]),
                         ("Day plan", ["08:00  Leave early", "11:30  Coast walk", "13:00  Lunch by the harbour",
                                       "16:00  Lake swim", "19:30  Sunset viewpoint"])]:
        im = Image.new("RGB", (1240, 1754), "white")
        d = ImageDraw.Draw(im)
        try:
            big, small = ImageFont.truetype("arial.ttf", 72), ImageFont.truetype("arial.ttf", 44)
        except OSError:
            big = small = ImageFont.load_default()
        d.text((120, 140), title, fill=(20, 30, 60), font=big)
        d.line([(120, 250), (1120, 250)], fill=(43, 127, 255), width=6)
        for i, line in enumerate(lines):
            d.rectangle([120, 330 + i * 110, 160, 370 + i * 110], outline=(90, 100, 130), width=4)
            d.text((200, 322 + i * 110), line, fill=(30, 35, 50), font=small)
        pages.append(im)
    buf = io.BytesIO()
    pages[0].save(buf, "PDF", save_all=True, append_images=pages[1:], resolution=150)
    return buf.getvalue()


def clouds_video():
    """A few seconds of drifting sky as WebM, drawn by Chrome (make_video.js); None if that can't run."""
    out = os.path.join(HERE, "out", "clouds.webm")
    try:
        subprocess.run(["node", os.path.join(HERE, "make_video.js"), out], check=True, timeout=120,
                       stdout=subprocess.DEVNULL)
        with open(out, "rb") as f:
            return f.read()
    except (OSError, subprocess.SubprocessError) as e:
        print("warning: no demo video:", e, flush=True)
        return None


docs = {"Documents/Recipes/bread.txt": "Flour, water, salt, yeast.\nMix, rest an hour, bake at 220 degrees.\n",
        "Documents/Notes/ideas.md": "# Ideas\n\n- plant tomatoes\n- fix the bike\n- photo book of the coast trip\n",
        "Documents/packing list.txt": "Boots\nWarm hat\nCamera\nTripod\nBook for the train\n",
        "Documents/Trip checklist.pdf": checklist_pdf()}
video = clouds_video()
if video:
    files["Pictures/Sky/clouds.webm"] = video
    times["Pictures/Sky/clouds.webm"] = NOW - 200 * DAY

hub = hubtest.Hub(scanner=True,  # a stand-in scanner, so the preview shows arrivals as checked
                     files=files, cfg={"name": "Home PC", "medium_backfill_delay": 1 if args.smart_from else 3600})
# Documents as its own folder, and no "Locked" test folder
docs_dir = os.path.join(hub.home, "shares", "Documents")
for rel, data in docs.items():
    p = os.path.join(docs_dir, *rel.split("/")[1:])
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode())
cfg_path = os.path.join(hub.home, "config.json")
with open(cfg_path) as f:
    conf = json.load(f)
conf["shares"] = {"Pictures": hub.shares["Pictures"], "Documents": docs_dir, "Phone uploads": hub.shares["Phone uploads"]}
conf["readonly_shares"] = []
if args.smart_from:
    src = os.path.join(args.smart_from, ".cache", "smart")
    if not os.path.isdir(src):
        sys.exit(f"no smart search files in {src}")
    shutil.copytree(src, os.path.join(hub.home, ".cache", "smart"), ignore=shutil.ignore_patterns("*.log"))
    conf["smart"] = True
with open(cfg_path, "w") as f:
    json.dump(conf, f)
hub.shares["Documents"] = docs_dir
for name, t in times.items():
    share, rel = name.split("/", 1)
    os.utime(os.path.join(hub.shares[share], *rel.split("/")), (t, t))
hub.crash_restart()
hub.login()
lap = hubtest.Laptop(hub, {"Projects": False}, name="Laptop",
                     files={f"Projects/Sketches/sketch-{i + 1:02d}.jpg": landscape(["dawn", "day", "dusk", "mist"][i % 4], water=i % 2 == 0, seed=500 + i) for i in range(6)})
out = {"base": f"https://127.0.0.1:{hub.port}", "home": hub.home, "pin": hubtest.PIN, "laptop_share": lap.share("Projects")}
with open(info, "w") as f:
    json.dump(out, f)
print("ready", out, flush=True)
try:
    while True:
        time.sleep(1)
finally:
    lap.stop()
    hub.stop()
