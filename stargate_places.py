"""Place names for photos, worked out on the hub with no map service.

data/places.tsv.gz lists towns and cities with 1,000 people or more (from
GeoNames, CC BY 4.0) and country names. A photo's GPS position is matched
to the nearest town within about 50 km ("Sintra, Portugal"); further out,
to the country of the nearest one within about 250 km ("Portugal"); at sea
or in the wilds, to nothing. Nothing is sent anywhere: the list is read
from Stargate's own folder, once, when the first photo needs a name.
"""
import gzip
import math
import os
import threading

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "places.tsv.gz")
TOWN_KM = 50
COUNTRY_KM = 250


class Places:
    def __init__(self, path=DATA):
        self.path = path
        self.lock = threading.Lock()
        self.cells = None
        self.countries = {}

    def _load(self):
        cells, countries = {}, {}
        with gzip.open(self.path, "rt", encoding="utf-8") as f:
            for line in f:
                if line.startswith("#"):
                    continue
                line = line.rstrip("\n")
                if line.startswith("@"):
                    cc, _, name = line[1:].partition("\t")
                    countries[cc] = name
                    continue
                parts = line.split("\t")
                if len(parts) != 5:
                    continue
                try:
                    lat, lon = float(parts[0]), float(parts[1])
                except ValueError:
                    continue
                cells.setdefault((math.floor(lat), math.floor(lon)), []).append((lat, lon, parts[2], parts[4]))
        self.cells, self.countries = cells, countries

    def ready(self):
        with self.lock:
            if self.cells is None:
                try:
                    self._load()
                except (OSError, EOFError, ValueError):  # missing, cut short or garbled: no names
                    self.cells = {}
            return bool(self.cells)

    def nearest(self, lat, lon):
        """(km, name, country code) of the nearest town, or None."""
        if not self.ready():
            return None
        best = None
        coslat = max(0.05, math.cos(math.radians(lat)))
        reach = 1 + int(COUNTRY_KM / (111 * coslat))  # cells across in longitude
        up = 1 + int(COUNTRY_KM / 111)  # and in latitude
        for dy in range(-up, up + 1):
            for dx in range(-reach, reach + 1):
                cx = (math.floor(lon) + dx + 180) % 360 - 180
                for plat, plon, name, cc in self.cells.get((math.floor(lat) + dy, cx), ()):
                    dlon = (plon - lon + 180) % 360 - 180
                    km = 111.2 * math.hypot(plat - lat, dlon * coslat)
                    if best is None or km < best[0]:
                        best = (km, name, cc)
        return best

    def name_of(self, lat, lon):
        """The place a photo was taken, as people would say it, or None."""
        try:
            lat, lon = float(lat), float(lon)
        except (TypeError, ValueError):
            return None
        if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
            return None  # 0, 0 is a camera with no fix, not the Gulf of Guinea
        hit = self.nearest(lat, lon)
        if not hit:
            return None
        km, name, cc = hit
        country = self.countries.get(cc) or cc
        if km <= TOWN_KM:
            return f"{name}, {country}"
        if km <= COUNTRY_KM:
            return country
        return None


PLACES = Places()


def photo_gps(exif):
    """(lat, lon) in degrees from a Pillow Exif object, or None."""
    try:
        gps = exif.get_ifd(0x8825)
    except Exception:  # noqa: BLE001 - no GPS block, or a broken one
        return None
    if not gps or 2 not in gps or 4 not in gps:
        return None

    def deg(v, ref):
        d, m, s = (float(x) for x in v)
        out = d + m / 60 + s / 3600
        return -out if str(ref or "").upper() in ("S", "W") else out
    try:
        lat, lon = deg(gps[2], gps.get(1, "N")), deg(gps[4], gps.get(3, "E"))
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
        return None
    return round(lat, 5), round(lon, 5)
