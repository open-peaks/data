# Open Peaks

**The open mountain database. 3,900 peaks, 130+ countries, 7 continents. One GeoJSON file per mountain, free to use.**

[![Validate](https://github.com/open-peaks/data/actions/workflows/validate.yml/badge.svg)](https://github.com/open-peaks/data/actions/workflows/validate.yml)

Everest to Elbert, Kilimanjaro to the Matterhorn. Open Peaks is plain GeoJSON in plain folders: no API key, no rate limit, no signup. Fetch it, map it, fork it, build on it.

| | |
|:--|:--|
| **3,944** peaks | **3,536** with verified coordinates |
| **132** countries and territories | **797** peaks above 4,000 m |
| **120** peaks above 7,000 m | **20** of the 8,000 m class and up |

## Get every peak in one request

```sh
curl -O https://raw.githubusercontent.com/open-peaks/data/master/_index.geojson
```

That is a standard GeoJSON `FeatureCollection`, so it drops straight into Mapbox, MapLibre, Leaflet, QGIS, geopandas, PostGIS, `geojson.io`, or anything else that reads the format.

**Ten highest peaks, with `jq`:**
```sh
curl -s https://raw.githubusercontent.com/open-peaks/data/master/_index.geojson \
  | jq -r '.features | sort_by(-(.properties.meters // 0)) | .[:10][] | "\(.properties.meters) m  \(.properties.name)"'
```

**Put them on a map, with Leaflet:**

```js
const url = "https://raw.githubusercontent.com/open-peaks/data/master/_index.geojson";
fetch(url).then(r => r.json()).then(peaks =>
  L.geoJSON(peaks, {
    onEachFeature: (f, layer) =>
      layer.bindPopup(`${f.properties.name}<br>${f.properties.meters} m`),
  }).addTo(map)
);
```

**Find the peaks near you, with Python:**

```python
import json, math, urllib.request

URL = "https://raw.githubusercontent.com/open-peaks/data/master/_index.geojson"
peaks = json.load(urllib.request.urlopen(URL))["features"]

def km(a, b):  # haversine distance between (lat, lon) pairs
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(b[1] - a[1]) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))

here = (39.7392, -104.9903)  # Denver
for f in sorted(peaks, key=lambda f: km(here, (f["properties"]["latitude"], f["properties"]["longitude"])))[:5]:
    print(f["properties"]["name"], f["properties"]["meters"], "m")
```

## One file per mountain

Every peak is its own small file, so a change to one mountain is a one-file diff.

```json
{
  "type": "Feature",
  "geometry": { "type": "Point", "coordinates": [86.9253, 27.9881] },
  "properties": {
    "feet": 29035,
    "meters": 8850,
    "latitude": 27.9881,
    "longitude": 86.9253,
    "name": "Mount Everest",
    "regions": ["Himalaya", "Central Nepal Himalaya"],
    "countries": ["Nepal", "China"],
    "continent": "Asia",
    "marker-size": "large",
    "marker-symbol": "triangle"
  }
}
```

`marker-size` and `marker-symbol` are [simplestyle](https://github.com/mapbox/simplestyle-spec) properties, so the files render with sensible markers on GitHub and geojson.io with no styling work.

## Find a peak by place

```
:continent/:country/:state?/:name.geojson
```

`north-america/united-states/colorado/mount-elbert.geojson`, `europe/switzerland/matterhorn.geojson`. The `:state` level appears for the United States and a few other countries.

Every folder also carries an `_index.geojson` with every peak beneath it, so you can pull exactly the slice you want:

- `europe/_index.geojson` is all of Europe
- `north-america/united-states/colorado/_index.geojson` is Colorado
- `_index.geojson` at the root is the whole planet

Indexes are rebuilt automatically whenever a peak changes.

## Data you can trust

- **Validated on every pull request.** `tools/validate.py` checks the schema, coordinate ranges, that feet agrees with meters, that `marker-size` matches the height, and that each peak sits under the right continent. A pull request that breaks any of it fails CI.
- **Indexes can never go stale.** CI refuses a pull request whose indexes are out of date, and a workflow rebuilds them on `master`.
- **Coordinates checked against Wikidata.** Most peak locations were cross-checked against Wikidata and OpenStreetMap by name, country, and elevation. Disagreements too large to settle automatically are listed in [`docs/coordinate-review.csv`](docs/coordinate-review.csv) for a human look. Some of those are namesakes, not errors.
- **Honest gaps.** About 400 peaks have no known location yet. Their `geometry` is `null` (valid GeoJSON) and they are left out of the indexes until someone adds coordinates. They are a good first contribution.

## Contribute

Add or fix a mountain with a pull request. Edit the peak's file (or add one in the right folder), then run:

```sh
python3 tools/validate.py       # check your changes
python3 tools/build_index.py    # refresh the indexes
```

Both scripts use only the Python standard library.

| field | description | required |
|:--|:--|:--|
| `type` | `"Feature"` | yes |
| `geometry` | `{"type": "Point", "coordinates": [longitude, latitude]}`, or `null` if the location is unknown | yes |
| `properties.name` | name of the mountain | yes |
| `properties.latitude` | latitude, must equal `coordinates[1]`; omit when `geometry` is `null` | with coordinates |
| `properties.longitude` | longitude, must equal `coordinates[0]`; omit when `geometry` is `null` | with coordinates |
| `properties.meters` | height in meters | yes |
| `properties.feet` | height in feet, within 1% of `meters` | yes |
| `properties.continent` | `Africa`, `Antarctica`, `Asia`, `Australia/Oceania`, `Europe`, `North America`, or `South America`, matching the top-level folder | yes |
| `properties.countries` | countries the mountain is in | recommended |
| `properties.regions` | ranges or regions the mountain is in | recommended |
| `properties.states` | states or provinces the mountain is in | optional |
| `properties.marker-symbol` | `"triangle"` | yes |
| `properties.marker-size` | by height, see below | yes |

| height | `marker-size` |
|:--|:--|
| under 600 m | `small` |
| 600 m to under 4,200 m | `medium` |
| 4,200 m and up | `large` |

## Sources and thanks

Peak data has been contributed by the community over the years. Coordinate verification in 2026 drew on [Wikidata](https://www.wikidata.org/) (CC0) and [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors (ODbL).

## Questions or complaints

Open a [GitHub issue](https://github.com/open-peaks/data/issues) or email [jason@waldrip.net](mailto:jason@waldrip.net).
