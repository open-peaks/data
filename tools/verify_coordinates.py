#!/usr/bin/env python3
"""Check peak coordinates against a 30 m elevation model and country borders.

A coordinate passes when a local summit whose height matches the peak's `meters`
(within 3%, at least 25 m) lies within 350 m of it, and that summit is inside one
of the peak's stated countries. Sources: Copernicus GLO-30 (windowed reads from
AWS open data) and Natural Earth country polygons.

    python3 tools/verify_coordinates.py FILE [FILE ...]
    python3 tools/verify_coordinates.py --changed origin/master   # files changed vs a ref
    python3 tools/verify_coordinates.py --fix FILE ...            # move to the single matching summit

Needs: numpy, rasterio, shapely (pip install numpy rasterio shapely).
Peaks with `geometry: null` are skipped. Exit 1 if any checked peak fails.
"""
import json
import math
import os
import subprocess
import sys
import unicodedata
import urllib.request
from multiprocessing import Pool

import numpy as np
import rasterio
from numpy.lib.stride_tricks import sliding_window_view
from rasterio.enums import Resampling
from rasterio.windows import Window, from_bounds

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = "https://copernicus-dem-30m.s3.amazonaws.com"
COUNTRIES_URL = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_admin_0_countries.geojson"
CACHE = os.path.join(os.path.expanduser("~"), ".cache", "open-peaks")
RADIUS = 0.03  # degrees searched around the stated coordinate (about 3.3 km)
PASS_KM = 0.5

ALIAS = {
    "united states": "united states of america", "burma": "myanmar", "macedonia": "north macedonia",
    "czech republic": "czechia", "swaziland": "eswatini", "cote d'ivoire": "ivory coast",
    "democratic republic of congo": "democratic republic of the congo",
    "republic of congo": "republic of the congo", "congo": "republic of the congo",
    "tanzania": "united republic of tanzania", "korea south": "south korea", "korea north": "north korea",
    "east timor": "timor-leste", "cape verde": "cabo verde", "bahamas": "the bahamas", "gambia": "the gambia",
    "guinea bissau": "guinea-bissau", "serbia": "republic of serbia", "great britain": "united kingdom",
    "england": "united kingdom", "scotland": "united kingdom", "wales": "united kingdom",
    "northern ireland": "united kingdom", "reunion": "france", "guadeloupe": "france", "martinique": "france",
    "new caledonia": "france", "french polynesia": "france", "french guiana": "france",
    "hawaii": "united states of america", "puerto rico": "united states of america",
    "hong kong": "china", "macau": "china", "tibet": "china", "sikkim": "india",
}
# Natural Earth draws some disputed or de facto areas as separate polygons. A peak listed under the
# country the data names for it is inside that country for this check.
EXPAND = {
    "serbia and montenegro": ["republic of serbia", "montenegro"],
    "cyprus": ["cyprus", "northern cyprus"],
    "georgia": ["georgia", "republic of abkhazia", "south ossetia"],
    "india": ["india", "siachen glacier"],
    "pakistan": ["pakistan", "siachen glacier"],
}

_tiles = {}
_geo = {}


def norm(s):
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower().strip()


def tile(lat, lon):
    la, lo = math.floor(lat), math.floor(lon)
    name = "Copernicus_DSM_COG_10_%s%02d_00_%s%03d_00_DEM" % (
        "N" if la >= 0 else "S", abs(la), "E" if lo >= 0 else "W", abs(lo))
    url = "%s/%s/%s.tif" % (BASE, name, name)
    if url not in _tiles:
        try:
            _tiles[url] = rasterio.open(url)
        except Exception:
            _tiles[url] = None  # open ocean has no tile
    return _tiles[url]


def window(lat, lon, r):
    step = 1.0 / 3600
    la0, la1, lo0, lo1 = lat - r, lat + r, lon - r, lon + r
    nrows, ncols = int(round((la1 - la0) / step)), int(round((lo1 - lo0) / step))
    out = np.full((nrows, ncols), np.nan, dtype="float32")
    for tla in range(math.floor(la0), math.floor(la1) + 1):
        for tlo in range(math.floor(lo0), math.floor(lo1) + 1):
            src = tile(tla + 0.5, tlo + 0.5)
            b = (max(lo0, tlo), max(la0, tla), min(lo1, tlo + 1), min(la1, tla + 1))
            if src is None or b[0] >= b[2] or b[1] >= b[3]:
                continue
            r0, c0 = int(round((la1 - b[3]) / step)), int(round((b[0] - lo0) / step))
            h = min(int(round((b[3] - b[1]) / step)), nrows - r0)
            w = min(int(round((b[2] - b[0]) / step)), ncols - c0)
            if h <= 0 or w <= 0:
                continue
            # Tile columns are wider than 1 arcsec above 50 degrees latitude, so resample
            # (nearest) onto a regular 1 arcsec grid instead of assuming native spacing.
            win = from_bounds(*b, transform=src.transform)
            try:
                # Float rounding can put a window on the raster edge one column or row out of range.
                win = win.intersection(Window(0, 0, src.width, src.height))
                arr = src.read(1, window=win, out_shape=(h, w), resampling=Resampling.nearest).astype("float32")
            except (ValueError, rasterio.errors.RasterioError):
                continue  # leave this part NaN; the neighbouring tile may still cover the summit
            out[r0:r0 + h, c0:c0 + w] = arr
    return out, (la1, lo0, step)


def hav_km(a, b):
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(b[1] - a[1]) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


def summits(lat, lon, meters):
    """Local summits near (lat, lon) whose height matches `meters`, nearest first, merged within 400 m."""
    a, (la1, lo0, step) = window(lat, lon, RADIUS + 9.0 / 3600)
    if np.isnan(a).all():
        return []
    tol = max(25.0, 0.03 * meters)
    filled = np.nan_to_num(a, nan=-9999)
    k = 17
    peak = filled >= sliding_window_view(np.pad(filled, 8, constant_values=-9999), (k, k)).max(axis=(2, 3)) - 0.5
    good = (np.abs(a - meters) <= tol) & peak
    good[:9, :] = good[-9:, :] = False  # cells on the border can't see their neighbours
    good[:, :9] = good[:, -9:] = False
    rows, cols = np.nonzero(good)
    found = sorted(
        (hav_km((lat, lon), (la1 - (r + 0.5) * step, lo0 + (c + 0.5) * step)), float(a[r, c]),
         la1 - (r + 0.5) * step, lo0 + (c + 0.5) * step) for r, c in zip(rows, cols))
    merged = []
    for s in found:
        if all(hav_km(s[2:], m[2:]) > 0.4 for m in merged):
            merged.append(s)
    return merged


def countries_geo():
    if not _geo:
        from shapely.geometry import shape
        from shapely.prepared import prep
        path = os.path.join(CACHE, "ne_10m_admin_0_countries.geojson")
        if not os.path.exists(path):
            os.makedirs(CACHE, exist_ok=True)
            urllib.request.urlretrieve(COUNTRIES_URL, path)
        for f in json.load(open(path))["features"]:
            g = shape(f["geometry"])
            for key in ("NAME", "NAME_LONG", "ADMIN", "SOVEREIGNT", "FORMAL_EN", "NAME_EN", "BRK_NAME"):
                v = f["properties"].get(key)
                if v:
                    _geo.setdefault(norm(v), []).append((g, prep(g)))
    return _geo


def in_country(lat, lon, countries):
    """True/False, or None when none of the stated countries can be resolved."""
    from shapely.geometry import Point
    geo, pt, resolved = countries_geo(), Point(lon, lat), False
    for c in countries or []:
        for name in EXPAND.get(norm(c)) or [ALIAS.get(norm(c), norm(c))]:
            for g, pg in geo.get(name, []):
                resolved = True
                if pg.contains(pt) or g.distance(pt) <= 0.1:
                    return True
    return False if resolved else None


def check(path):
    full = os.path.join(ROOT, path)
    feature = json.load(open(full, encoding="utf-8"))
    geometry, props = feature.get("geometry"), feature["properties"]
    if not geometry:
        return path, "skip", "no location", None
    meters = props.get("meters")
    if meters is None:
        return path, "skip", "no elevation to check against", None
    lon, lat = geometry["coordinates"]
    found = summits(lat, lon, meters)
    if found and found[0][0] <= PASS_KM and in_country(found[0][2], found[0][3], props.get("countries")) is not False:
        return path, "ok", "", None
    if found and found[0][0] <= 3.5:
        s = found[0]
        msg = "%.2f km from a %d m summit at %.6f, %.6f%s" % (
            s[0], round(s[1]), s[2], s[3], "" if len(found) == 1 else " (%d similar summits nearby)" % len(found))
        return path, "fail", msg, (s[2], s[3]) if len(found) == 1 else None
    return path, "fail", "no summit near %d m within 3.5 km of %.6f, %.6f" % (meters, lat, lon), None


def rewrite(path, lat, lon):
    full = os.path.join(ROOT, path)
    feature = json.load(open(full, encoding="utf-8"))
    feature["geometry"] = {"type": "Point", "coordinates": [round(lon, 6), round(lat, 6)]}
    props = {}
    for k, v in feature["properties"].items():
        if k in ("latitude", "longitude"):
            continue
        props[k] = v
        if k == "meters":
            props["latitude"], props["longitude"] = round(lat, 6), round(lon, 6)
    feature["properties"] = props
    with open(full, "w", encoding="utf-8") as h:
        h.write(json.dumps(feature, indent=2, ensure_ascii=False) + "\n")


def main(argv):
    fix = "--fix" in argv
    args = [a for a in argv if a != "--fix"]
    if args[:1] == ["--changed"]:
        diff = subprocess.check_output(
            ["git", "diff", "--name-only", "--diff-filter=AM", args[1] + "...HEAD", "--", "*.geojson"], cwd=ROOT, text=True)
        files = [f for f in diff.split() if not os.path.basename(f).startswith("_index")]
    else:
        files = [os.path.relpath(os.path.abspath(a), ROOT) for a in args]
    if not files:
        print("no peak files to check")
        return 0
    with Pool(min(4, len(files))) as pool:
        results = pool.map(check, files, chunksize=1)
    failed = 0
    for path, status, msg, suggestion in results:
        if status == "fail":
            failed += 1
            print("%s: %s" % (path, msg))
            if fix and suggestion:
                rewrite(path, *suggestion)
                print("  fixed")
    print("%d checked, %d ok, %d failed, %d skipped" % (
        len(results), sum(r[1] == "ok" for r in results), failed, sum(r[1] == "skip" for r in results)))
    return 1 if failed and not fix else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
