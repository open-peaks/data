# Open Peaks

**The open mountain database. More than 12,000 peaks in 200+ countries and territories, on all 7 continents. One GeoJSON file per mountain, in the public domain.**

[![Validate](https://github.com/open-peaks/data/actions/workflows/validate.yml/badge.svg)](https://github.com/open-peaks/data/actions/workflows/validate.yml)

Everest to Elbert, Kilimanjaro to the Matterhorn. Open Peaks is plain GeoJSON in plain folders: no API key, no rate limit, no signup. Fetch it, map it, fork it, build on it.

| | |
|:--|:--|
| **12,235** peaks | **11,812** with a location, **11,214** confirmed against terrain |
| **215** countries and territories | **1,374** peaks above 4,000 m |
| **220** peaks above 7,000 m | **20** of the 8,000 m class and up |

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

## Data you can trust, and where it isn't

- **Validated on every pull request.** `tools/validate.py` checks the schema, coordinate ranges, that feet agrees with meters, that `marker-size` matches the height, and that each peak sits under the right continent.
- **Locations are checked against terrain.** For each peak, `tools/verify_coordinates.py` looks for a summit within 500 m of the coordinate whose height matches `meters` (within 3%) and that lies inside one of the peak's stated countries. **11,214** peaks pass. The older peaks were checked in the 2026 refresh, which moved about 650 of them onto their true summit because their coordinates were rounded to the arcminute (up to 3 km off), had latitude and longitude swapped, or had a sign flipped. Every peak added since is placed on the summit that matched its listed height, a median of 50 m from Wikidata's coordinate. Passing means a summit of the right height is there, not that no neighbouring summit of similar height exists, so in dense ranges it is a strong check, not a proof.
- **Unverified peaks are listed.** **598** peaks with a location could not be confirmed, usually because several similar summits are nearby or no summit of the listed height was found, which often means the listed height is off. They are in [`docs/coordinate-review.csv`](docs/coordinate-review.csv) with the reason and, where one exists, a suggested location. They are not fixed automatically, because a wrong guess is worse than a known gap.
- **Some peaks have no location.** **423** peaks have `geometry: null` (valid GeoJSON) and are left out of the indexes until someone adds coordinates.
- **Coverage is much better, and still uneven.** The 2026 additions are the Wikidata mountains that have a height and coordinates and either a prominence of 300 m or more or an entry on a climbing site (Wikidata carries a Peakbagger, SummitPost, Camptocamp, Hikr, Peakware, Mountain Project, theCrag or Canadian Rockies Database ID for them), plus the highest peaks of countries that had fewer than five. Réunion went from 2 peaks to 67. About 1,050 candidates were left out because no summit of the listed height was found near their coordinate, which usually means Wikidata has the wrong height or place. Summits that no climbing site lists and that Wikidata gives no prominence for are mostly still missing. Adding peaks is the most useful contribution, and every added peak goes through the terrain check.
- **Indexes can never go stale.** CI refuses a pull request whose indexes are out of date, and a workflow rebuilds them on `master`.

## Contribute

Add or fix a mountain with a pull request. Edit the peak's file (or add one in the right folder), then run:

```sh
python3 tools/validate.py       # schema, ranges, feet vs meters, marker size
python3 tools/build_index.py    # refresh the indexes
pip install numpy rasterio shapely
python3 tools/verify_coordinates.py path/to/your-peak.geojson   # check the location against terrain
```

`validate.py` and `build_index.py` use only the Python standard library. `verify_coordinates.py` downloads a small window of elevation data and fails if no summit of the peak's listed height is near the coordinate. Add `--fix` to move a peak to the single matching summit when there is exactly one. CI runs the same check on every changed peak. To add many peaks at once, `tools/add_peaks.py candidates.json` runs each candidate through the same check, writes the ones that pass, and reports the rest.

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

## Licence

The data is dedicated to the public domain under [CC0 1.0](LICENSE). Use it for anything, commercial or not, with no attribution required. Coordinates and heights are facts, and this repository only contains facts about mountains that came from sources you can reuse freely.

## Sources and thanks

Peak data has been contributed by the community over the years. The 2026 additions and corrections drew on these open datasets:

- [Wikidata](https://www.wikidata.org/) (CC0) for the peaks added in 2026 and for candidate locations. Nothing from OpenStreetMap is in the data, so there is nothing to share-alike.
- [Copernicus GLO-30](https://spacedata.copernicus.eu/collections/copernicus-digital-elevation-model) 30 m elevation model, used to move each coordinate onto its true summit and to check it. Produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved.
- [Natural Earth](https://www.naturalearthdata.com/) (public domain) for country and state borders.

## Questions or complaints

Open a [GitHub issue](https://github.com/open-peaks/data/issues) or email [jason@waldrip.net](mailto:jason@waldrip.net).
