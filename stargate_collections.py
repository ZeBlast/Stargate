"""Favourites and albums.

Both are lists of references to files where they are (on the hub or on a
linked computer), never copies. They live in .secrets/collections.json on
the hub. Deleting an album deletes only the list. Each reference keeps the
file's SHA-256 fingerprint when the hub knows it, so a favourite or album
photo renamed or moved on the hub is found again through the fingerprint
cache.
"""
import json
import secrets
import threading
import time

MAX_ITEMS = 20_000


def ref_key(r):
    return (r.get("share"), r.get("path"))


class Collections:
    def __init__(self, path, write_json):
        self.path = path
        self.write_json = write_json
        self.lock = threading.RLock()
        self.data = self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = {}
        d.setdefault("favs", [])
        d.setdefault("albums", [])
        return d

    def _save(self):
        self.write_json(self.path, self.data, private=True)

    # favourites -----------------------------------------------------------
    def favs(self):
        with self.lock:
            return [dict(r) for r in self.data["favs"]]

    def set_fav(self, refs, on):
        with self.lock:
            have = {ref_key(r) for r in self.data["favs"]}
            if on:
                for r in refs:
                    if ref_key(r) not in have and len(self.data["favs"]) < MAX_ITEMS:
                        self.data["favs"].append({**r, "at": int(time.time())})
                        have.add(ref_key(r))
            else:
                drop = {ref_key(r) for r in refs}
                self.data["favs"] = [r for r in self.data["favs"] if ref_key(r) not in drop]
            self._save()

    # albums ---------------------------------------------------------------
    def albums(self):
        with self.lock:
            return [{k: a.get(k) for k in ("id", "name", "created", "cover")} | {"count": len(a["items"])}
                    for a in self.data["albums"]]

    def album(self, aid):
        with self.lock:
            a = next((a for a in self.data["albums"] if a["id"] == aid), None)
            return json.loads(json.dumps(a)) if a else None

    def new_album(self, name, refs=()):
        a = {"id": secrets.token_hex(6), "name": name, "created": int(time.time()), "items": []}
        with self.lock:
            self.data["albums"].append(a)
            self.add(a["id"], refs)
        return a["id"]

    def _get(self, aid):
        a = next((a for a in self.data["albums"] if a["id"] == aid), None)
        if not a:
            raise KeyError(aid)
        return a

    def add(self, aid, refs):
        with self.lock:
            a = self._get(aid)
            have = {ref_key(r) for r in a["items"]}
            for r in refs:
                if ref_key(r) not in have and len(a["items"]) < MAX_ITEMS:
                    a["items"].append({**r, "at": int(time.time())})
                    have.add(ref_key(r))
            if a["items"] and not a.get("cover"):
                a["cover"] = {"share": a["items"][0]["share"], "path": a["items"][0]["path"]}
            self._save()
            return len(a["items"])

    def remove(self, aid, refs):
        with self.lock:
            a = self._get(aid)
            drop = {ref_key(r) for r in refs}
            a["items"] = [r for r in a["items"] if ref_key(r) not in drop]
            if a.get("cover") and ref_key(a["cover"]) in drop:
                a["cover"] = {"share": a["items"][0]["share"], "path": a["items"][0]["path"]} if a["items"] else None
            self._save()

    def rename(self, aid, name):
        with self.lock:
            self._get(aid)["name"] = name
            self._save()

    def delete(self, aid):
        with self.lock:
            n = len(self.data["albums"])
            self.data["albums"] = [a for a in self.data["albums"] if a["id"] != aid]
            self._save()
            return len(self.data["albums"]) != n

    def set_sha(self, key, sha, size):
        """Note a file's fingerprint once it's known (hashed after starring)."""
        with self.lock:
            changed = False
            for lst in [self.data["favs"]] + [a["items"] for a in self.data["albums"]]:
                for r in lst:
                    if ref_key(r) == key and r.get("sha") != sha:
                        r["sha"], r["size"] = sha, size
                        changed = True
            if changed:
                self._save()

    def unhashed(self, share, path):
        """References at share/path, or inside it, whose fingerprint isn't known yet."""
        with self.lock:
            out = []
            for lst in [self.data["favs"]] + [a["items"] for a in self.data["albums"]]:
                for r in lst:
                    s, p = ref_key(r)
                    if s == share and (p == path or str(p).startswith(path + "/")) and not r.get("sha"):
                        out.append({"share": s, "path": p})
            return out

    # following renames ---------------------------------------------------
    def moved(self, old, new):
        """A file or folder referenced here now lives at new (share, path);
        for a folder, everything inside it moves along."""
        def fix(r):
            share, path = ref_key(r)
            if share != old[0]:
                return False
            if path == old[1]:
                r["share"], r["path"] = new
                return True
            if old[1] and path and path.startswith(old[1] + "/"):
                r["share"], r["path"] = new[0], new[1] + path[len(old[1]):]
                return True
            return False
        with self.lock:
            changed = False
            for lst in [self.data["favs"]] + [a["items"] for a in self.data["albums"]]:
                for r in lst:
                    changed = fix(r) or changed
            for a in self.data["albums"]:
                if a.get("cover"):
                    changed = fix(a["cover"]) or changed
            if changed:
                self._save()
