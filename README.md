# Oxford Flood Risk

An interactive map of flood risk in Oxford. Pick any spot and see how often it is expected to flood, when it has flooded before, and photos of those floods.

**Live site: https://rw588.github.io/oxford-flood-map/**

## What it shows

- **Flood risk as "once every *x* years".** The Environment Agency's national flood risk bands, drawn on a colour scale from *more often than 1 in 30 years* to *rarer than 1 in 1000 years*. You can switch between flooding from rivers and flooding from heavy rain (surface water). You can also hide the lower-risk bands.
- **Recorded floods.** Places that have actually flooded, filtered by year, with records going back to 1947.
- **Flood history for any location.** Click the map, or search for an address or postcode, to get:
  - the risk band for each flood source, with the yearly chance of flooding and the chance over a 25-year mortgage
  - a timeline of past floods, with dates, cause and how each was recorded
  - photos of each flood: Environment Agency aerial photos, ground photos from [Geograph](https://www.geograph.org.uk/), and a link to search the web for more
- **Aerial flood photos on the map.** 250 photos from the Environment Agency's flood flights over Oxford in November 2012 and January–February 2014. Each marker's arrow shows which way the camera faced.

### Neighbourhood page

A second tab, [`neighbourhood.html`](neighbourhood.html) ([live](https://rw588.github.io/oxford-flood-map/neighbourhood.html)), maps the rest of what you'd want to know about an area:

- **Council and social housing.** The share of households renting from the council, or from the council plus housing associations, for each Census 2021 output area (about 130 households each). There is no official map of council estates, so this is the closest open measure.
- **Crime.** Street-level crime from data.police.uk for the last 12 months, counted on a grid of roughly 250 m squares. You can filter by type, such as burglary, violence or bike theft. Busy areas like the city centre score high because of footfall.
- **Food shops.** Supermarkets coloured by price point:
  - **budget:** Aldi, Lidl, Iceland, Asda
  - **mid-range:** Tesco, Sainsbury's, Co-op, Morrisons
  - **premium:** Waitrose, M&S

  The map also shows convenience stores, bakeries, markets and Asian food shops, all from OpenStreetMap.
- **A report for any spot.** Clicking a spot shows the housing mix, the crimes within 500 m, and the nearest shop of each type with a walking time.

### Run & ride page

A third tab, [`routes.html`](routes.html) ([live](https://rw588.github.io/oxford-flood-map/routes.html)), is for choosing where to live if you want a nice run home from work at Oxford Ionics (Unit 6A, Oxford Technology Park, Kidlington). You can drag the start marker to use a different workplace.

- **Run home.** Every street is coloured by the length of the *nice* run home from work, not the shortest route. The nice route follows the surfaces you prefer:
  - towpaths and riverside paths
  - parks, meadows and fields
  - trails
  - paved paths
  - quiet streets
  - minor roads
  - main roads, and the pavements beside them

  You can also colour streets by how much of that run is off-road, or by how much longer it is than the direct way. The map starts as a smooth colour map for an overview of whole areas; switch to **Coloured streets** for street-by-street detail. Choose how far out of your way you'll go for a nicer run, then click any street to see the run home next to the direct route. **Longer run home** finds nice routes of a distance you choose, such as 12 km home via Port Meadow.
- **Cycle home.** The same map for cycling. You can take the quieter or the shortest route, and cycling is only counted where it's allowed.
- **Plan a run.** Suggests loops from work of the distance you ask for, or routes through waypoints you click, finishing at work or at your last point.

Every route shows its surface breakdown and exports as GPX.

The network includes every footpath, bridleway, track and cycleway in OpenStreetMap. It also includes Oxfordshire County Council's official public rights of way, which are what OS maps show:
- Council rights of way that OpenStreetMap is missing (about 47 km around Oxford) are added to the network.
- Rights of way that cross private land are kept.
- Rights of way are drawn with OS-style dashes, and each route reports how much of it is on them.

Routing runs in the browser on a graph built from OpenStreetMap by [`fetch_routes_data.py`](fetch_routes_data.py).

The flood risk figures are from an indicative national model, not an assessment of individual properties. For an official check, use GOV.UK's [Check your long term flood risk](https://check-long-term-flood-risk.service.gov.uk/) service, and see [live flood warnings](https://check-for-flooding.service.gov.uk/).

## Data sources

| Data | Source | Licence |
| --- | --- | --- |
| Risk of flooding from rivers and sea | [Environment Agency, NaFRA2](https://environment.data.gov.uk/dataset/96ab4342-82c1-4095-87f1-0082e8d84ef1) | [OGL v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/) |
| Risk of flooding from surface water | [Environment Agency, NaFRA2](https://environment.data.gov.uk/dataset/b5aaa28d-6eb9-460e-8d6f-43caa71fbe0e) | OGL v3.0 |
| Recorded flood outlines | [Environment Agency](https://environment.data.gov.uk/dataset/8c75e700-d465-11e4-8b5b-f0def148f590) | OGL v3.0 |
| Aerial flood photos (in `photos/`) | [Environment Agency oblique aerial photography](https://www.data.gov.uk/dataset/oblique-aerial-photography) | OGL v3.0 |
| Ground photos | [Geograph Britain and Ireland](https://www.geograph.org.uk/), loaded live | CC BY-SA 2.0, credited per photo |
| Map | [OpenStreetMap](https://www.openstreetmap.org/copyright) data. Tiles by [OpenStreetMap Deutschland](https://openstreetmap.de) and [OpenStreetMap France](https://openstreetmap.fr/) | ODbL |
| Household tenure (in `data/`) | [Census 2021 TS054](https://www.nomisweb.co.uk/datasets/c2021ts054) via Nomis; [output area boundaries](https://geoportal.statistics.gov.uk/), ONS | OGL v3.0 |
| Street-level crime (in `data/`) | [data.police.uk](https://data.police.uk/) | OGL v3.0 |
| Shops and markets (in `data/`) | [OpenStreetMap](https://www.openstreetmap.org/copyright) via the Overpass API | ODbL |
| Path, cycle and road network; rivers; parks and fields (in `data/network.json`) | [OpenStreetMap](https://www.openstreetmap.org/copyright) via the Overpass API | ODbL |
| Public rights of way (footpaths, bridleways, byways; merged into `data/network.json`) | [Oxfordshire County Council](https://publicrightsofway.oxfordshire.gov.uk/), via [rowmaps](https://www.rowmaps.com/datasets/ON/) | OGL v3.0 |
| Search | [postcodes.io](https://postcodes.io/) for postcodes, [Photon](https://photon.komoot.io/) for addresses | |

The method behind the risk bands is described in the [National assessment of flood and coastal erosion risk in England 2024](https://www.gov.uk/government/publications/national-assessment-of-flood-and-coastal-erosion-risk-in-england-2024).

## How it works

Everything is in one static page, [`index.html`](index.html), using [Leaflet](https://leafletjs.com/). There is no build step and no backend.

- Flood layers are WMS tiles from the Environment Agency, restyled in the browser with an SLD so they use this site's colour scale.
  - The EA server only draws features at scales larger than about 1:50,000, so zoomed-out tiles are requested at a higher resolution.
  - Tiles are never requested at exactly 256 px, because the server's tile cache would ignore the custom style.
- Clicking the map queries the EA layers at that point (WMS GetFeatureInfo). It then searches Geograph for nearby flood photos and matches photos to recorded floods by date.
- The EA aerial photos are published as one zip of about 250 MB per 5 km grid square, so the browser can't load them directly. [`fetch_flood_photos.py`](fetch_flood_photos.py) downloads them once, keeps the photos inside a bounding box, shrinks them, and writes `photos/photos.json`.

## Running locally

The page has to be served over http(s), because browsers block `fetch()` from `file://` pages. Any static file server will do:

```sh
python3 -m http.server 8000
# then open http://localhost:8000
```

To refresh the aerial photos, or to cover a different area (this needs Pillow, and downloads several GB):

```sh
pip install pillow
python3 fetch_flood_photos.py --bbox 51.70,-1.36,51.80,-1.15   # min_lat,min_lon,max_lat,max_lon
```

To refresh the neighbourhood data (Census tenure, the last 12 months of crime, and shops):

```sh
python3 fetch_neighbourhood_data.py            # everything
python3 fetch_neighbourhood_data.py --only crime   # just one dataset
```

To rebuild the running and cycling network (`--cache` keeps the raw download, so you can re-run the classification without downloading again):

```sh
python3 fetch_routes_data.py --cache osm_raw.json
```

## Licence

The code is released under the [MIT licence](LICENSE). Data and photos remain under their own licences, listed above.
