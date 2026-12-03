#!/usr/bin/env python3
"""Download the open data behind neighbourhood.html and save it as static files.

    python3 fetch_neighbourhood_data.py                     # greater Oxford
    python3 fetch_neighbourhood_data.py --bbox 51.70,-1.36,51.80,-1.15

Writes to data/:
  housing.geojson  Census 2021 output areas with household tenure (ONS / Nomis)
  crime.json       Street-level crime for the last 12 months, counted on a ~250 m grid (data.police.uk)
  shops.geojson    Supermarkets, bakeries, markets and Asian food shops (OpenStreetMap via Overpass)
  meta.json        When each dataset was fetched and what period it covers

Saving the data, rather than querying these APIs from every visitor's browser,
keeps the site fast and the load on volunteer-run services (Overpass) low.
"""
import argparse
import json
import re
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import date
from pathlib import Path

OUT = Path(__file__).resolve().parent / "data"
USER_AGENT = "oxford-flood-map/1.0 (+https://github.com/rw588/oxford-flood-map)"

OA_BOUNDARIES = ("https://services1.arcgis.com/ESMARspQHYMw9BZ9/arcgis/rest/services/"
                 "OA_2021_EW_BGC_V2_RUC/FeatureServer/0/query")
NOMIS_TENURE = "https://www.nomisweb.co.uk/api/v01/dataset/NM_2072_1.data.csv"  # Census 2021 TS054
POLICE = "https://data.police.uk/api"
OVERPASS = [
    "https://overpass-api.de/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]

# Crime grid cell: 0.00225° lat x 0.0036° lon is roughly 250 m x 250 m at Oxford's latitude.
CELL_LAT, CELL_LON = 0.00225, 0.0036


def fetch(url, data=None, timeout=180):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return res.read()


# ---------------------------------------------------------------------------
# Census 2021 household tenure by output area
# ---------------------------------------------------------------------------
TENURE = {  # Nomis C2021_TENURE_9 codes
    "0": "households", "4": "council", "5": "housing_assoc", "1001": "owned",
    "1002": "shared", "1004": "private_rent",
}


def housing(bbox):
    s, w, n, e = bbox
    params = urllib.parse.urlencode({
        "where": "1=1", "geometry": f"{w},{s},{e},{n}", "geometryType": "esriGeometryEnvelope",
        "inSR": 4326, "spatialRel": "esriSpatialRelIntersects", "outFields": "OA21CD",
        "outSR": 4326, "geometryPrecision": 5, "f": "geojson",
    })
    areas = json.loads(fetch(f"{OA_BOUNDARIES}?{params}"))
    codes = [f["properties"]["OA21CD"] for f in areas["features"]]
    print(f"  {len(codes)} output areas")

    counts = defaultdict(dict)
    for i in range(0, len(codes), 150):
        params = urllib.parse.urlencode({
            "date": "latest", "geography": ",".join(codes[i:i + 150]),
            "c2021_tenure_9": ",".join(TENURE), "measures": 20100,
            "select": "geography_code,c2021_tenure_9,obs_value",
        })
        rows = fetch(f"{NOMIS_TENURE}?{params}").decode().splitlines()[1:]
        for row in rows:
            code, tenure, value = (c.strip('"') for c in row.split(","))
            counts[code][TENURE[tenure]] = int(value)

    for f in areas["features"]:
        f["properties"] = {"oa": f["properties"]["OA21CD"], **counts.get(f["properties"]["OA21CD"], {})}
    return areas


# ---------------------------------------------------------------------------
# Street-level crime, last 12 months, aggregated to a grid
# ---------------------------------------------------------------------------
def crime(bbox):
    s, w, n, e = bbox
    months = sorted(d["date"] for d in json.loads(fetch(f"{POLICE}/crimes-street-dates")))[-12:]
    poly = f"{s},{w}:{s},{e}:{n},{e}:{n},{w}"
    categories = {}
    cells = defaultdict(lambda: defaultdict(int))
    for month in months:
        body = urllib.parse.urlencode({"poly": poly, "date": month}).encode()
        for attempt in range(4):
            try:
                crimes = json.loads(fetch(f"{POLICE}/crimes-street/all-crime", data=body))
                break
            except Exception as err:  # the police API sometimes times out under load
                if attempt == 3:
                    raise
                print(f"    {month}: {err}, retrying")
                time.sleep(10 * (attempt + 1))
        print(f"  {month}: {len(crimes)} crimes")
        for c in crimes:
            cat = c["category"]
            categories.setdefault(cat, len(categories))
            lat, lon = float(c["location"]["latitude"]), float(c["location"]["longitude"])
            cells[(int((lat - s) // CELL_LAT), int((lon - w) // CELL_LON))][cat] += 1

    cat_list = sorted(categories)
    return {
        "months": [months[0], months[-1]],
        "origin": [s, w], "cell": [CELL_LAT, CELL_LON],
        "categories": cat_list,
        # [row, col, count per category in cat_list order]
        "cells": [[i, j, [counts.get(cat, 0) for cat in cat_list]] for (i, j), counts in sorted(cells.items())],
    }


# ---------------------------------------------------------------------------
# Shops from OpenStreetMap
# ---------------------------------------------------------------------------
# Rough price positioning of UK grocery chains, cheapest first (in line with
# Which?'s monthly cheapest-supermarket comparisons). Small-format stores of a
# chain (Express, Local, Simply Food) usually cost more than its big stores.
TIERS = [
    ("budget", r"aldi|lidl|food warehouse|iceland|asda|farmfoods|heron"),
    ("premium", r"waitrose|marks (&|and) spencer|\bm ?& ?s\b|whole ?foods|planet organic"),
    ("mid", r"tesco|sainsbury|co-?op|co-operative|morrisons"),
    ("convenience", r"londis|best-?one|premier|nisa|spar|today'?s|one stop|costcutter|budgens|mace|family shopper"),
]
SMALL_FORMAT = r"express|local|little waitrose|simply food|daily|metro"
ASIAN = re.compile(
    r"asia|orient|chinese|china|japan|korea|seoul|tokyo|thai|viet|indian|india\b|nepal|bangla|pakistan|"
    r"sri lank|tamil|desi|filipin|philippin|malay|indones|hong kong|wing yip|seewoo|hoo hing|h ?mart|"
    r"lung wah|jiamart|jing jing|taj\b", re.I)
ASIAN_CUISINE = re.compile(
    r"asian|chinese|japanese|korean|thai|vietnamese|indian|nepalese|bangladeshi|pakistani|sri_lankan|"
    r"filipino|malaysian|indonesian|taiwanese", re.I)


def overpass(query):
    last = None
    for attempt in range(3):
        for url in OVERPASS:
            try:
                raw = fetch(url, data=urllib.parse.urlencode({"data": query}).encode(), timeout=200)
                return json.loads(raw)["elements"]
            except Exception as err:  # busy servers return HTML errors or time out
                last = err
                print(f"    {url}: {err}")
        time.sleep(30 * (attempt + 1))
    raise RuntimeError(f"all Overpass servers failed: {last}")


def classify(tags):
    name = tags.get("name") or tags.get("brand") or ""
    brand = f"{tags.get('brand', '')} {name}"
    shop, amenity = tags.get("shop"), tags.get("amenity")
    cuisine = f"{tags.get('cuisine', '')} {tags.get('origin', '')}"
    if (ASIAN.search(name) or ASIAN_CUISINE.search(cuisine)) and shop in {
            "supermarket", "convenience", "deli", "greengrocer", "food", "butcher"}:
        return {"kind": "asian"}
    if amenity == "marketplace":
        return {"kind": "market"}
    if shop in {"bakery", "pastry"}:
        return {"kind": "bakery"}
    if shop in {"supermarket", "convenience"}:
        for tier, pattern in TIERS:
            if re.search(pattern, brand, re.I):
                small = shop == "convenience" or bool(re.search(SMALL_FORMAT, brand, re.I))
                return {"kind": "grocery", "tier": tier, "small": small and tier != "convenience"}
        return {"kind": "grocery", "tier": "independent" if shop == "convenience" else "other"}
    return None


def shops(bbox):
    s, w, n, e = bbox
    b = f"{s},{w},{n},{e}"
    query = (f'[out:json][timeout:120];('
             f'nwr["shop"~"^(supermarket|convenience|bakery|pastry|deli|greengrocer|food|butcher)$"]({b});'
             f'nwr["amenity"="marketplace"]({b}););out center tags;')
    features = []
    seen = []  # (name, lat, lon): OSM sometimes maps one shop as both a point and a building
    for el in overpass(query):
        tags = el.get("tags", {})
        info = classify(tags)
        if not info or not tags.get("name") and not tags.get("brand"):
            continue
        lat = el.get("lat") or el.get("center", {}).get("lat")
        lon = el.get("lon") or el.get("center", {}).get("lon")
        name = (tags.get("name") or tags.get("brand")).casefold()
        # Within ~60 m: 0.00055° lat, 0.0009° lon at Oxford's latitude.
        if any(n == name and abs(la - lat) < 0.00055 and abs(lo - lon) < 0.0009 for n, la, lo in seen):
            continue
        seen.append((name, lat, lon))
        addr =" ".join(filter(None, [tags.get("addr:housenumber"), tags.get("addr:street")]))
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [round(lon, 6), round(lat, 6)]},
            "properties": {
                **info, "name": tags.get("name") or tags.get("brand"),
                "address": addr or None, "postcode": tags.get("addr:postcode"),
                "hours": tags.get("opening_hours"), "website": tags.get("website") or tags.get("contact:website"),
                "cuisine": tags.get("cuisine"), "osm": f"{el['type']}/{el['id']}",
            },
        })
    return {"type": "FeatureCollection", "features": features}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bbox", default="51.70,-1.36,51.80,-1.15",
                    help="min_lat,min_lon,max_lat,max_lon (default: greater Oxford)")
    ap.add_argument("--only", choices=["housing", "crime", "shops"], help="refresh just one dataset")
    args = ap.parse_args()
    bbox = [float(x) for x in args.bbox.split(",")]

    OUT.mkdir(exist_ok=True)
    meta_path = OUT / "meta.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    jobs = {"housing": ("housing.geojson", housing), "crime": ("crime.json", crime), "shops": ("shops.geojson", shops)}
    for name, (filename, fn) in jobs.items():
        if args.only and name != args.only:
            continue
        print(f"{name}…", flush=True)
        result = fn(bbox)
        (OUT / filename).write_text(json.dumps(result, separators=(",", ":")))
        meta[name] = {"fetched": date.today().isoformat(), "bbox": bbox}
        if name == "crime":
            meta[name]["months"] = result["months"]
        meta_path.write_text(json.dumps(meta, indent=1))
    print("Done.")


if __name__ == "__main__":
    main()
