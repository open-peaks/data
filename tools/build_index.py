#!/usr/bin/env python3
"""Rebuild every _index.geojson from the peak files.

Each directory gets an _index.geojson holding every located peak at or below it.
Peaks whose geometry is null are left out. Features are ordered by path so the
output is stable between runs.

    python3 tools/build_index.py          # rewrite indexes
    python3 tools/build_index.py --check  # exit 1 if any index is stale
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP = {".git", ".github", "tools", "docs"}


def peak_files():
    out = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        rel = os.path.relpath(dirpath, ROOT)
        if rel == ".":
            dirnames[:] = [d for d in dirnames if d not in SKIP]
            rel = ""
        for name in filenames:
            if name.endswith(".geojson") and not name.startswith("_index"):
                out.append(os.path.join(rel, name).replace(os.sep, "/"))
    return sorted(out, key=lambda p: p.split("/"))


def located(feature):
    geometry = feature.get("geometry")
    return bool(geometry) and geometry["coordinates"][0] is not None


def serialize(data):
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def build():
    features = {}
    for path in peak_files():
        with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
            features[path] = json.load(handle)
    directories = {""}
    for path in features:
        parts = path.split("/")[:-1]
        for i in range(len(parts) + 1):
            directories.add("/".join(parts[:i]))
    indexes = {}
    for directory in directories:
        prefix = directory + "/" if directory else ""
        members = [p for p in features if p.startswith(prefix) and located(features[p])]
        indexes[prefix + "_index.geojson"] = {
            "type": "FeatureCollection",
            "features": [features[p] for p in members],
        }
    return indexes


def main():
    check = "--check" in sys.argv[1:]
    stale = []
    for path, data in sorted(build().items()):
        target = os.path.join(ROOT, path)
        text = serialize(data)
        current = open(target, encoding="utf-8").read() if os.path.exists(target) else None
        if current != text:
            stale.append(path)
            if not check:
                with open(target, "w", encoding="utf-8") as handle:
                    handle.write(text)
    if check and stale:
        print("stale indexes (run python3 tools/build_index.py):")
        for path in stale:
            print("  " + path)
        sys.exit(1)
    print(("%d stale" if check else "%d rewritten") % len(stale))


if __name__ == "__main__":
    main()
