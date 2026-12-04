#!/usr/bin/env python3
"""Add peaks from a candidate list, after checking each one against terrain and borders.

    python3 tools/add_peaks.py candidates.json [--dry-run]

candidates.json is a list of objects:
    {"id": "Q123", "name": "Piton Kapor", "lat": -21.2, "lon": 55.7, "m": 2160,
     "countries": ["France"]}            # countries optional; "id" is only for reporting

A candidate is added only when the Copernicus GLO-30 model has a local summit of the listed height
close to the given coordinate: within 0.5 km, within 1.5 km when it is clearly closer than any other
match, or within 2 km when it is the only match. Wikidata coordinates for older entries are often
rounded to the arcminute, hence the allowance. The coordinate written is that summit, and it must lie
inside one of the stated countries. Candidates that fail are reported and not written. Existing peaks
(same place and similar height, or same place and name) are skipped. A candidate may carry an "ele"
list of alternative heights; each is tried in turn.

Writes new files under :continent/:country/:state?/ and rewrites nothing else. Run
tools/build_index.py and tools/validate.py afterwards. Needs numpy, rasterio and shapely.
"""
import collections
import json
import math
import os
import re
import sys
import unicodedata
import urllib.request
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verify_coordinates as vc  # noqa: E402

ROOT = vc.ROOT
CACHE = vc.CACHE
NE = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/"

# Spellings that mean the same country. The first entry is the canonical form.
GROUPS = [
    ["united states", "united states of america", "usa"], ["china", "peoples republic of china"],
    ["russia", "russian federation"], ["czech republic", "czechia"], ["macedonia", "north macedonia"],
    ["eswatini", "swaziland"], ["myanmar", "burma"], ["ivory coast", "cote divoire"],
    ["east timor", "timor leste"], ["democratic republic of the congo", "democratic republic of congo", "dr congo"],
    ["republic of the congo", "congo"], ["tanzania", "united republic of tanzania"],
    ["south korea", "republic of korea", "korea south"], ["north korea", "korea north"],
    ["cape verde", "cabo verde"], ["bahamas", "the bahamas"], ["gambia", "the gambia"],
    ["serbia", "republic of serbia"], ["united kingdom", "great britain"], ["turkey", "turkiye"],
    ["netherlands", "kingdom of the netherlands"], ["ireland", "republic of ireland"],
    ["vatican city", "vatican", "holy see"], ["brunei", "brunei darussalam"],
    ["laos", "lao pdr", "lao peoples democratic republic"], ["vietnam", "viet nam"],
    ["syria", "syrian arab republic"], ["iran", "islamic republic of iran"],
    ["moldova", "republic of moldova"], ["palestine", "state of palestine"],
]
# Natural Earth abbreviations and disputed-area names, folded into what the data already uses.
RENAME = {
    "Falkland Is.": "Falkland Islands", "Pitcairn Is.": "Pitcairn Islands", "U.S. Virgin Is.": "U.S. Virgin Islands",
    "Wallis and Futuna Is.": "Wallis and Futuna", "St-Martin": "Saint Martin", "eSwatini": "Eswatini",
    "Cabo Verde": "Cape Verde", "Timor-Leste": "East Timor", "The Bahamas": "Bahamas", "Indian Ocean Ter.": "Australia",
    "Northern Cyprus": "Cyprus", "Republic of Abkhazia": "Georgia", "South Ossetia": "Georgia",
    "Siachen Glacier": "India", "Tibet": "China",
}
CONT_FOLDER = {"Africa": "africa", "Antarctica": "antarctica", "Asia": "asia", "Europe": "europe",
               "North America": "north-america", "South America": "south-america", "Oceania": "australia-oceania"}
FOLDER_CONT = {"africa": "Africa", "antarctica": "Antarctica", "asia": "Asia", "australia-oceania": "Australia/Oceania",
               "europe": "Europe", "north-america": "North America", "south-america": "South America"}
OVERSEAS_CONT = {"Réunion": "africa", "Mayotte": "africa"}
FEET = 3.28084


def norm(s):
    s = unicodedata.normalize("NFKD", s.replace("\u2019", "'")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s.replace("'", "")).strip()


_GROUP = {norm(n): norm(g[0]) for g in GROUPS for n in g}


def key(s):
    n = norm(s)
    return _GROUP.get(n, n)


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", unicodedata.normalize("NFKD", s.replace("\u2019", "'")).encode("ascii", "ignore").decode().lower()).strip("-")


def size_for(m):
    return "small" if m < 600 else ("medium" if m < 4200 else "large")


def serialize(d):
    return json.dumps(d, indent=2, ensure_ascii=False) + "\n"


def hav_km(a, b):
    return vc.hav_km(a, b)


def _accept(found):
    if not found:
        return None
    d = found[0][0]
    if d <= 0.5 or (d <= 2.0 and len(found) == 1) or (d <= 1.5 and found[1][0] > 2.5 * d):
        return found[0]
    return None


def place(c):
    """Return (lat, lon) of the matching summit, or None. Tries each listed elevation in turn."""
    heights = [c["m"]] + [e for e in c.get("ele", []) if abs(e - c["m"]) > 1]
    for m in heights:
        s = _accept(vc.summits(c["lat"], c["lon"], m))
        if s and vc.in_country(s[2], s[3], c.get("countries")) is not False:
            return s[2], s[3], m
    return None


def _work(c):
    try:
        return place(c)
    except Exception:
        return None


def fetch(name):
    path = os.path.join(CACHE, name)
    if not os.path.exists(path):
        os.makedirs(CACHE, exist_ok=True)
        urllib.request.urlretrieve(NE + name, path)
    return json.load(open(path))["features"]


class World:
    """Existing dataset plus Natural Earth lookups."""

    def __init__(self):
        from shapely.geometry import shape
        self.spell = collections.defaultdict(collections.Counter)
        self.folder = collections.defaultdict(collections.Counter)
        self.pts = collections.defaultdict(list)
        self.existing = {}
        self.grid = collections.defaultdict(list)
        self.names = collections.defaultdict(list)
        for dp, dn, fn in os.walk(ROOT):
            dn[:] = [d for d in dn if d not in (".git", ".github", "tools", "docs")]
            for x in fn:
                if not x.endswith(".geojson") or x.startswith("_index"):
                    continue
                rel = os.path.relpath(os.path.join(dp, x), ROOT).replace(os.sep, "/")
                d = json.load(open(os.path.join(dp, x), encoding="utf-8"))
                pr, g = d["properties"], d.get("geometry")
                self.existing[rel] = (pr["name"], pr.get("meters"), g["coordinates"][1] if g else None, g["coordinates"][0] if g else None)
                self.names[norm(pr["name"])].append(rel)
                if g:
                    self.grid[(int(g["coordinates"][1] * 10), int(g["coordinates"][0] * 10))].append(rel)
                for c in pr.get("countries") or []:
                    self.spell[key(c)][c] += 1
                    self.folder[key(c)][rel.split("/")[0]] += 1
                    if g:
                        self.pts[key(c)].append((g["coordinates"][1], g["coordinates"][0], rel.split("/")[0]))
        self.countries = [(shape(f["geometry"]), f["properties"]) for f in fetch("ne_10m_admin_0_countries.geojson")]
        self.overseas = [(shape(f["geometry"]), f["properties"]) for f in fetch("ne_10m_admin_0_map_units.geojson")
                         if f["properties"]["ADMIN"] == "France" and f["properties"]["NAME"] != "France"]
        self.states = None

    def has(self, lat, lon, m, name):
        ci, cj = int(lat * 10), int(lon * 10)
        for a in range(-2, 3):
            for b in range(-2, 3):
                for rel in self.grid.get((ci + a, cj + b), []):
                    n, em, la, lo = self.existing[rel]
                    if hav_km((lat, lon), (la, lo)) <= 3.0 and (em is None or abs(em - m) <= max(30, 0.03 * em) or norm(n) == norm(name)):
                        return True
        return False

    def cell(self, lat, lon):
        from shapely.geometry import Point
        pt = Point(lon, lat)
        for g, p in self.countries:
            if g.contains(pt):
                return p
        best = None
        for g, p in self.countries:
            d = g.distance(pt)
            if d <= 0.1 and (best is None or d < best[0]):
                best = (d, p)
        return best[1] if best else None

    def overseas_at(self, lat, lon):
        from shapely.geometry import Point
        pt = Point(lon, lat)
        for g, p in self.overseas:
            if g.contains(pt):
                return p
        return None

    def state_at(self, lat, lon):
        from shapely.geometry import Point, shape
        if self.states is None:
            self.states = [(shape(f["geometry"]), f["properties"]["name"]) for f in fetch("ne_10m_admin_1_states_provinces.geojson")
                           if f["properties"].get("admin") == "United States of America"]
        pt = Point(lon, lat)
        for g, n in self.states:
            if g.contains(pt):
                return n
        for g, n in self.states:
            if g.distance(pt) <= 0.05:
                return n
        return None

    def spelling(self, c):
        c = RENAME.get(c, c).replace("\u2019", "'")
        k = key(c)
        return self.spell[k].most_common(1)[0][0] if self.spell.get(k) else c

    def continent(self, k, lat, lon, cell):
        if k == "russia":
            return "asia" if lon >= 60 else "europe"
        if k == "turkey":
            return "europe" if (lat > 40.8 and lon < 29.2) else "asia"
        if k == "indonesia":
            return "australia-oceania" if lon >= 130.5 else "asia"
        fixed = {"papua new guinea": "australia-oceania", "malaysia": "asia", "united states": "north-america",
                 "greenland": "north-america"}
        if k in fixed:
            return fixed[k]
        seen = self.folder.get(k)
        if seen and len(seen) == 1:
            return next(iter(seen))
        if seen:
            best = None
            for la, lo, f in self.pts.get(k, []):
                d = hav_km((lat, lon), (la, lo))
                if d <= 800 and (best is None or d < best[0]):
                    best = (d, f)
            return best[1] if best else seen.most_common(1)[0][0]
        return CONT_FOLDER.get(cell["CONTINENT"]) if cell else None


def describe(world, c, lat, lon):
    """Return (continent_folder, country_names, state) or a skip reason string."""
    cell = world.cell(lat, lon)
    unit = world.overseas_at(lat, lon)
    if unit is not None:
        name = unicodedata.normalize("NFKD", unit["NAME"]).encode("ascii", "ignore").decode()
        cont = OVERSEAS_CONT.get(unit["NAME"]) or CONT_FOLDER.get(unit["CONTINENT"])
        return (cont, [name], None) if cont else "no continent for overseas unit"
    names = []
    for n in c.get("countries") or []:
        n = world.spelling(n)
        if n not in names:
            names.append(n)
    if cell is not None:
        cn = world.spelling(cell["NAME"] if cell["NAME"] in RENAME else cell["ADMIN"])
        have = {key(x) for x in names}
        if key(cn) not in have and key(world.spelling(cell["NAME"])) not in have:
            names.insert(0, cn)
    if not names:
        return "no country"
    primary = names[0]
    if cell is not None:
        for n in names:
            if key(n) in (key(cell["ADMIN"]), key(cell["NAME"]), key(world.spelling(cell["NAME"]))):
                primary = n
                break
    if key(primary) == "france" and not (-12 <= lon <= 45 and lat >= 30):
        return "French overseas place that Natural Earth does not resolve"
    cont = world.continent(key(primary), lat, lon, cell)
    if not cont:
        return "no continent"
    state = world.state_at(lat, lon) if key(primary) == "united states" else None
    if state == "Hawaii":
        cont = "australia-oceania"
    return cont, [primary] + [n for n in names if n != primary], state


def main(argv):
    dry = "--dry-run" in argv
    args = [a for a in argv if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 2
    cands = json.load(open(args[0], encoding="utf-8"))
    world = World()
    fresh = [c for c in cands if not world.has(c["lat"], c["lon"], c["m"], c["name"])]
    print("%d candidates, %d already in the data" % (len(cands), len(cands) - len(fresh)), flush=True)
    with Pool(min(6, os.cpu_count() or 2)) as pool:
        placed = pool.map(_work, fresh, chunksize=8)
    report = collections.Counter()
    written, used = [], set()
    for c, p in zip(fresh, placed):
        if p is None:
            report["failed the terrain or country check"] += 1
            continue
        lat, lon, matched = p
        info = describe(world, c, lat, lon)
        if isinstance(info, str):
            report[info] += 1
            continue
        cont, countries, state = info
        name = (c["name"].strip()[:1].upper() + c["name"].strip()[1:])
        base = slug(name)
        if not base:
            report["name has no Latin letters"] += 1
            continue
        parts = [cont, slug(countries[0])] + ([slug(state)] if state else [])
        rel = "/".join(parts + [base + ".geojson"])
        if rel in used or rel in world.existing:
            rel = "/".join(parts + ["%s-%d.geojson" % (base, round(matched))])
            if rel in used or rel in world.existing:
                report["file name already taken"] += 1
                continue
        used.add(rel)
        m = int(round(matched))
        props = {"feet": int(round(m * FEET)), "meters": m, "latitude": round(lat, 6), "longitude": round(lon, 6),
                 "name": name, "countries": countries}
        if state:
            props["states"] = [state]
        props.update({"continent": FOLDER_CONT[cont], "marker-size": size_for(m), "marker-symbol": "triangle"})
        feature = {"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(lon, 6), round(lat, 6)]}, "properties": props}
        if not dry:
            os.makedirs(os.path.join(ROOT, os.path.dirname(rel)), exist_ok=True)
            with open(os.path.join(ROOT, rel), "w", encoding="utf-8") as h:
                h.write(serialize(feature))
        written.append({"path": rel, "id": c.get("id"), "m": m})
    print("%s %d peaks" % ("would write" if dry else "wrote", len(written)))
    for why, n in report.most_common():
        print("  skipped %d: %s" % (n, why))
    json.dump({"written": written, "skipped": dict(report)}, open(os.path.join(os.environ.get("TMPDIR", "/tmp"), "add_peaks_report.json"), "w"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
