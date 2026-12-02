#!/usr/bin/env python3
"""Download Environment Agency oblique aerial flood photos for an area.

The EA publishes photos from its flood "Incident Response" flights as one large
zip per 5 km OS grid square and year (roughly 250 MB each), with no CORS, so the
web app can't fetch them directly. This script downloads each zip once, keeps the
photos inside the bounding box, shrinks them, and writes photos/photos.json for
index.html to read.

    python3 fetch_flood_photos.py                     # greater Oxford
    python3 fetch_flood_photos.py --bbox 51.70,-1.36,51.80,-1.15

Data: Environment Agency Oblique Aerial Photography, Open Government Licence v3.0.
Requires Pillow (pip install pillow).
"""
import argparse
import json
import os
import tempfile
import urllib.parse
import urllib.request
import zipfile
from collections import defaultdict
from pathlib import Path

from PIL import Image

CATALOGUE = ("https://environment.data.gov.uk/geoservices/datasets/"
             "9f0fa3fc-a860-4729-adc9-47fe53f658d0/wms")
CATALOGUE_LAYER = "Oblique_photography_index_catalogue"
ZIP_URL = ("https://environment.data.gov.uk/tiles/collections/survey/"
           "oblique_aerial_photography_tiles_incident_response/{year}/NaN/{os_ref}")

OUT = Path(__file__).resolve().parent / "photos"
FULL_SIZE = 1600
THUMB_SIZE = 360


def catalogue(bbox):
    """Photo index entries (aircraft position, date, heading) inside bbox."""
    params = urllib.parse.urlencode({
        "service": "WMS", "version": "1.3.0", "request": "GetMap",
        "layers": CATALOGUE_LAYER, "styles": "", "crs": "EPSG:4326",
        "bbox": bbox, "width": 3000, "height": 3000,
        "format": "application/json;type=geojson",
    })
    with urllib.request.urlopen(f"{CATALOGUE}?{params}", timeout=120) as res:
        features = json.load(res)["features"]
    return [f for f in features if f["properties"]["type"] == "Incident Response"]


def download(url, dest):
    with urllib.request.urlopen(url, timeout=600) as res, open(dest, "wb") as out:
        while chunk := res.read(1 << 20):
            out.write(chunk)


def save_resized(src, dest, size, quality):
    with Image.open(src) as im:
        im.thumbnail((size, size))
        im.convert("RGB").save(dest, "JPEG", quality=quality, optimize=True, progressive=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bbox", default="51.70,-1.36,51.80,-1.15",
                    help="min_lat,min_lon,max_lat,max_lon (default: greater Oxford)")
    args = ap.parse_args()

    photos = catalogue(args.bbox)
    by_zip = defaultdict(list)
    for f in photos:
        p = f["properties"]
        by_zip[(p["year"], p["os_ref"])].append(f)
    print(f"{len(photos)} photos in {len(by_zip)} zip files")

    index_path = OUT / "photos.json"
    index = {e["file"]: e for e in json.loads(index_path.read_text())} if index_path.exists() else {}

    for n, ((year, os_ref), feats) in enumerate(sorted(by_zip.items()), 1):
        wanted = {f["properties"]["filename"]: f for f in feats}
        if all(f"{year}/{name}" in index for name in wanted):
            print(f"[{n}/{len(by_zip)}] {year} {os_ref}: already done")
            continue
        print(f"[{n}/{len(by_zip)}] {year} {os_ref}: downloading…", flush=True)
        (OUT / year / "thumbs").mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(suffix=".zip")
        os.close(fd)
        try:
            download(ZIP_URL.format(year=year, os_ref=os_ref), tmp)
            with zipfile.ZipFile(tmp) as zf:
                members = {Path(m).name: m for m in zf.namelist() if m.lower().endswith(".jpg")}
                for name, f in wanted.items():
                    member = members.get(name)
                    if member is None:
                        print(f"    missing from zip: {name}")
                        continue
                    with zf.open(member) as src:
                        save_resized(src, OUT / year / name, FULL_SIZE, 80)
                    with zf.open(member) as src:
                        save_resized(src, OUT / year / "thumbs" / name, THUMB_SIZE, 75)
                    p = f["properties"]
                    lon, lat = f["geometry"]["coordinates"][:2]
                    index[f"{year}/{name}"] = {
                        "file": f"{year}/{name}",
                        "lat": round(lat, 6), "lon": round(lon, 6),
                        "date": p["dos"][:10], "time": p["time"][:5],
                        "heading": p["heading"], "flight": p["sortie"],
                    }
        finally:
            os.remove(tmp)
        index_path.write_text(json.dumps(sorted(index.values(), key=lambda e: (e["date"], e["time"])), indent=1))

    print(f"Done: {len(index)} photos indexed in {index_path}")


if __name__ == "__main__":
    main()
