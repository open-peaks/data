#!/usr/bin/env python3
"""Validate every peak file against the Open Peaks schema.

    python3 tools/validate.py

Exits 1 and lists each problem when any file is invalid. Standard library only.
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP = {".git", ".github", "tools", "docs"}
CONTINENTS = {
    "africa": "Africa",
    "antarctica": "Antarctica",
    "asia": "Asia",
    "australia-oceania": "Australia/Oceania",
    "europe": "Europe",
    "north-america": "North America",
    "south-america": "South America",
}
FEET_PER_METER = 3.28084


def size_for(meters):
    if meters < 600:
        return "small"
    if meters < 4200:
        return "medium"
    return "large"


def check(path, feature):
    errors = []
    if feature.get("type") != "Feature":
        errors.append('type must be "Feature"')
    props = feature.get("properties")
    if not isinstance(props, dict):
        return errors + ["properties must be an object"]

    geometry = feature.get("geometry")
    located = geometry is not None
    if located:
        coords = geometry.get("coordinates") if isinstance(geometry, dict) else None
        if geometry.get("type") != "Point" or not isinstance(coords, list) or len(coords) != 2:
            errors.append("geometry must be null or a Point with [longitude, latitude]")
        elif not all(isinstance(c, (int, float)) for c in coords):
            errors.append("geometry.coordinates must be numbers (use geometry: null when unknown)")
        else:
            lon, lat = coords
            if not (-180 <= lon <= 180 and -90 <= lat <= 90):
                errors.append("coordinates out of range: %r" % coords)
            if props.get("longitude") != lon or props.get("latitude") != lat:
                errors.append("properties.latitude/longitude must match geometry.coordinates")
    elif "latitude" in props or "longitude" in props:
        errors.append("unlocated peaks must not carry latitude/longitude")

    if not isinstance(props.get("name"), str) or not props["name"].strip():
        errors.append("properties.name is required")
    meters, feet = props.get("meters"), props.get("feet")
    if meters is None and feet is None:
        pass  # elevation unknown
    elif not isinstance(meters, (int, float)) or not isinstance(feet, (int, float)):
        errors.append("properties.meters and properties.feet must both be numbers (or both absent)")
    else:
        if meters <= 0 or meters > 8850:
            errors.append("meters out of range: %r" % meters)
        if abs(meters * FEET_PER_METER - feet) > max(15, feet * 0.01):
            errors.append("feet (%r) does not match meters (%r)" % (feet, meters))
        if props.get("marker-size") != size_for(meters):
            errors.append("marker-size should be %s for %s m" % (size_for(meters), meters))
    if props.get("marker-symbol") != "triangle":
        errors.append('marker-symbol must be "triangle"')

    top = path.split("/")[0]
    if props.get("continent") != CONTINENTS.get(top):
        errors.append("continent %r does not match directory %r" % (props.get("continent"), top))
    for key in ("countries", "regions", "states"):
        if key in props and not (
            isinstance(props[key], list) and props[key] and all(isinstance(x, str) for x in props[key])
        ):
            errors.append("properties.%s must be a non-empty list of strings" % key)
    return errors


def main():
    problems = 0
    count = 0
    for dirpath, dirnames, filenames in os.walk(ROOT):
        if dirpath == ROOT:
            dirnames[:] = [d for d in dirnames if d not in SKIP]
        for name in sorted(filenames):
            if not name.endswith(".geojson") or name.startswith("_index"):
                continue
            path = os.path.relpath(os.path.join(dirpath, name), ROOT).replace(os.sep, "/")
            count += 1
            try:
                with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
                    feature = json.load(handle)
            except ValueError as error:
                print("%s: invalid JSON: %s" % (path, error))
                problems += 1
                continue
            for error in check(path, feature):
                print("%s: %s" % (path, error))
                problems += 1
    print("%d peak files checked, %d problems" % (count, problems))
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
