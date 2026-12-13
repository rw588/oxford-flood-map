#!/usr/bin/env python3
"""Build the walking/running and cycling network behind routes.html.

    python3 fetch_routes_data.py                      # around Oxford and Kidlington
    python3 fetch_routes_data.py --bbox 51.70,-1.43,51.88,-1.15

Downloads paths, tracks and roads from OpenStreetMap (via Overpass), plus Oxfordshire
County Council's public rights of way (OGL v3, via rowmaps.com) to fill gaps, plus
rivers, canals and green spaces, then writes data/network.json: a routing
graph where each edge is tagged with what it is like to run along.

Edge categories, nicest first:
  water  towpaths and riverside paths
  green  paths and tracks through parks, meadows, fields and woods
  trail  other off-road paths, tracks and bridleways
  path   paved paths and alleys away from main roads
  quiet  residential streets, lanes and service roads
  road   tertiary roads (C roads)
  busy   A and B roads, and pavements or cycle tracks running beside them
"""
import argparse
import json
import math
import re
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import date
from pathlib import Path

OUT = Path(__file__).resolve().parent / "data"
USER_AGENT = "oxford-flood-map/1.0 (+https://github.com/rw588/oxford-flood-map)"
OVERPASS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]
# Oxford Ionics, Unit 6A, Technology Drive, Oxford Technology Park, Kidlington OX5 1GN
START = {"name": "Oxford Ionics, Unit 6A", "address": "Technology Drive, Oxford Technology Park, Kidlington OX5 1GN",
         "lat": 51.82822, "lon": -1.31113}

CATS = ["water", "green", "trail", "path", "quiet", "road", "busy"]
BUSY_ROADS = {"trunk", "trunk_link", "primary", "primary_link", "secondary", "secondary_link"}
TERTIARY = {"tertiary", "tertiary_link"}
QUIET_ROADS = {"residential", "unclassified", "living_street", "service", "road"}
PATHS = {"path", "footway", "cycleway", "bridleway", "track", "steps", "pedestrian"}
UNPAVED = re.compile(r"unpaved|gravel|dirt|grass|ground|earth|mud|sand|compacted|woodchips|pebblestone|rock|wood")
YES = {"yes", "designated", "permissive", "official"}
NO = {"no", "private", "agricultural", "forestry", "delivery", "customers", "discouraged"}

# Flags stored per edge
FOOT, BIKE_FWD, BIKE_BACK, CYCLE_INFRA, LIT, UNPAVED_FLAG, PROW, PROW_BRIDLE = 1, 2, 4, 8, 16, 32, 64, 128

# Public rights of way. OSM tags them with designation=*; the council's own record (the
# basis of the rights of way on OS maps) fills in paths OSM is missing. Oxfordshire County
# Council supplies it under OGL v3; rowmaps.com republishes it as GeoJSON.
PROW_FOOT = {"public_footpath"}
PROW_RIDE = {"public_bridleway", "restricted_byway", "byway_open_to_all_traffic", "byway"}
COUNCIL_PROW = "https://www.rowmaps.com/jsons/ON/mutated{}.json"  # 1 footpaths, 2 bridleways, 3 restricted byways, 4 BOATs
PROW_NEAR_M = 25   # an OSM way within this of a council right of way is taken to be that path
PROW_GAP_M = 20    # council path further than this from any OSM path counts as missing from OSM
ATTACH_M = 40      # how far a missing path's ends may be joined onto the network

WATER_M, BUSY_M = 35, 20  # how close a path must run to water / a main road
SIMPLIFY_M = 3


def fetch(url, data=None, timeout=300):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return res.read()


def overpass(query):
    last = None
    for attempt in range(5):
        for url in OVERPASS:
            try:
                raw = fetch(url, data=urllib.parse.urlencode({"data": query}).encode())
                return json.loads(raw)["elements"]
            except Exception as err:  # busy servers return HTML errors, 429s or time out
                last = err
                print(f"    {url.split('/')[2]}: {str(err)[:80]}")
        time.sleep(20 * 2 ** attempt)
    raise RuntimeError(f"all Overpass servers failed: {last}")


# ---------------------------------------------------------------------------
# Geometry helpers (local flat-earth metres; fine over a city)
# ---------------------------------------------------------------------------
class Local:
    def __init__(self, lat0):
        self.kx = 111320 * math.cos(math.radians(lat0))
        self.ky = 110540

    def xy(self, lat, lon):
        return lon * self.kx, lat * self.ky


def haversine(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(h))


def seg_dist(p, a, b):
    (px, py), (ax, ay), (bx, by) = p, a, b
    dx, dy = bx - ax, by - ay
    t = 0 if dx == dy == 0 else max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


class SegmentIndex:
    """Grid of line segments (in local metres) for 'is this point within d of a line?'"""

    def __init__(self, cell=100):
        self.cell, self.grid = cell, defaultdict(list)

    def add(self, a, b):
        c = self.cell
        for i in range(int(min(a[0], b[0]) // c), int(max(a[0], b[0]) // c) + 1):
            for j in range(int(min(a[1], b[1]) // c), int(max(a[1], b[1]) // c) + 1):
                self.grid[(i, j)].append((a, b))

    def near(self, p, d):
        c = self.cell
        i, j = int(p[0] // c), int(p[1] // c)
        r = int(d // c) + 1
        for di in range(-r, r + 1):
            for dj in range(-r, r + 1):
                for a, b in self.grid.get((i + di, j + dj), ()):
                    if seg_dist(p, a, b) <= d:
                        return True
        return False


class PolygonIndex:
    """Even-odd point-in-polygon over all ring segments of each area (handles multipolygon holes)."""

    def __init__(self, cell=500):
        self.cell, self.grid, self.polys = cell, defaultdict(list), []

    def add(self, segments):
        xs = [x for s in segments for x in (s[0][0], s[1][0])]
        ys = [y for s in segments for y in (s[0][1], s[1][1])]
        k = len(self.polys)
        self.polys.append((min(xs), min(ys), max(xs), max(ys), segments))
        c = self.cell
        for i in range(int(min(xs) // c), int(max(xs) // c) + 1):
            for j in range(int(min(ys) // c), int(max(ys) // c) + 1):
                self.grid[(i, j)].append(k)

    def contains(self, p):
        x, y = p
        for k in self.grid.get((int(x // self.cell), int(y // self.cell)), ()):
            x0, y0, x1, y1, segs = self.polys[k]
            if not (x0 <= x <= x1 and y0 <= y <= y1):
                continue
            inside = False
            for (ax, ay), (bx, by) in segs:
                if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
                    inside = not inside
            if inside:
                return True
        return False


def samples(pts, step=25):
    """Points every ~step metres along a polyline (in local metres), including both ends."""
    out = [pts[0]]
    for a, b in zip(pts, pts[1:]):
        n = int(math.hypot(b[0] - a[0], b[1] - a[1]) // step)
        out += [(a[0] + (b[0] - a[0]) * k / (n + 1), a[1] + (b[1] - a[1]) * k / (n + 1)) for k in range(1, n + 1)]
        out.append(b)
    return out


def simplify(pts, tol):
    """Douglas-Peucker on local-metre points; returns indices to keep."""
    keep = {0, len(pts) - 1}
    stack = [(0, len(pts) - 1)]
    while stack:
        i, j = stack.pop()
        best, k = 0, None
        for m in range(i + 1, j):
            d = seg_dist(pts[m], pts[i], pts[j])
            if d > best:
                best, k = d, m
        if k is not None and best > tol:
            keep.add(k)
            stack += [(i, k), (k, j)]
    return sorted(keep)


# ---------------------------------------------------------------------------
# Access rules
# ---------------------------------------------------------------------------
def designation(t):
    return set(t.get("designation", "").split(";"))


def foot_ok(t):
    hw = t["highway"]
    if t.get("foot") in YES or designation(t) & (PROW_FOOT | PROW_RIDE):
        return True  # a public right of way is open on foot whatever the land's access tag says
    if t.get("foot") in NO or t.get("foot") == "use_sidepath" or t.get("access") in NO:
        return False
    if hw in {"trunk", "trunk_link"}:  # legal on foot but grim; only where there is a pavement
        return t.get("sidewalk", "no") not in {"no", "none", "separate"}
    return hw != "cycleway" or t.get("foot") != "no"


def bike_ok(t):
    hw, b = t["highway"], t.get("bicycle")
    if b in YES or (designation(t) & PROW_RIDE and b not in NO):
        return True  # bikes are allowed on bridleways and byways
    if b in NO or b in {"dismount", "use_sidepath"} or t.get("access") in NO:
        return False
    if hw in {"footway", "pedestrian", "steps"}:
        return False
    if hw == "path":
        return t.get("designation") in {"public_bridleway", "byway_open_to_all_traffic", "restricted_byway"}
    if hw in {"trunk", "trunk_link"}:  # dual carriageways like the A34; not counted as cyclable
        return False
    return True


def oneway_for_bike(t):
    if t.get("oneway:bicycle") == "no" or t.get("cycleway") in {"opposite", "opposite_lane", "opposite_track"}:
        return 0
    ow = t.get("oneway")
    if ow in {"yes", "1", "true"} or (t.get("junction") == "roundabout" and ow != "no"):
        return 1
    if ow == "-1":
        return -1
    return 0


def cycle_infra(t):
    if t["highway"] == "cycleway" or t.get("bicycle") == "designated":
        return True
    return any(t.get(k, "").startswith(("lane", "track")) for k in
               ("cycleway", "cycleway:both", "cycleway:left", "cycleway:right"))


# ---------------------------------------------------------------------------
# Download
# ---------------------------------------------------------------------------
HIGHWAYS = "|".join(sorted(BUSY_ROADS | TERTIARY | QUIET_ROADS | PATHS))
GREEN = {
    "leisure": "park|nature_reserve|common|recreation_ground|golf_course|garden",
    "landuse": "meadow|grass|farmland|recreation_ground|village_green|forest|allotments|orchard",
    "natural": "wood|grassland|scrub|heath|wetland",
}


def tiles(bbox, nlat=3, nlon=3):
    s, w, n, e = bbox
    for i in range(nlat):
        for j in range(nlon):
            yield (s + (n - s) * i / nlat, w + (e - w) * j / nlon,
                   s + (n - s) * (i + 1) / nlat, w + (e - w) * (j + 1) / nlon)


def download(bbox):
    ways = {}
    for k, t in enumerate(tiles(bbox)):
        b = ",".join(f"{x:.5f}" for x in t)
        els = overpass(f'[out:json][timeout:240];way["highway"~"^({HIGHWAYS})$"]({b});out body geom qt;')
        for el in els:
            ways[el["id"]] = el
        print(f"  roads and paths, tile {k + 1}/9: {len(els)} ways ({len(ways)} total)", flush=True)
        time.sleep(5)

    b = ",".join(f"{x:.5f}" for x in bbox)
    water = overpass(f'[out:json][timeout:240];way["waterway"~"^(river|canal)$"]({b});out geom qt;')
    print(f"  rivers and canals: {len(water)} ways", flush=True)
    time.sleep(5)
    parts = "".join(f'way["{k}"~"^({v})$"]({b});relation["{k}"~"^({v})$"]({b});' for k, v in GREEN.items())
    green = overpass(f"[out:json][timeout:240];({parts});out geom qt;")
    print(f"  parks, fields and woods: {len(green)} areas", flush=True)
    return list(ways.values()), water, green, council_prow(bbox)


def council_prow(bbox):
    """Council rights of way inside bbox: [(kind, [(lat, lon), ...]), ...]."""
    s, w, n, e = bbox
    out = []
    for k in range(1, 5):
        fc = json.loads(fetch(COUNCIL_PROW.format(k)))
        kind = fc.get("name", "")
        for f in fc["features"]:
            g = f["geometry"]
            for line in g["coordinates"] if g["type"] == "MultiLineString" else [g["coordinates"]]:
                pts = [(lat, lon) for lon, lat, *_ in line]
                if any(s <= la <= n and w <= lo <= e for la, lo in pts):
                    out.append((kind, pts))
    print(f"  council rights of way: {len(out)} lines", flush=True)
    return out


# ---------------------------------------------------------------------------
# Build the graph
# ---------------------------------------------------------------------------
def build(bbox, ways, water, green, prow):
    local = Local((bbox[0] + bbox[2]) / 2)
    prow_idx = SegmentIndex()
    for kind, line in prow:
        pts = [local.xy(*p) for p in line]
        for a, b in zip(pts, pts[1:]):
            prow_idx.add(a, b)

    water_idx, busy_idx, green_idx = SegmentIndex(), SegmentIndex(), PolygonIndex()
    for w in water:
        pts = [local.xy(p["lat"], p["lon"]) for p in w.get("geometry", [])]
        for a, b in zip(pts, pts[1:]):
            water_idx.add(a, b)
    for w in ways:
        if w["tags"]["highway"] in BUSY_ROADS:
            pts = [local.xy(p["lat"], p["lon"]) for p in w["geometry"]]
            for a, b in zip(pts, pts[1:]):
                busy_idx.add(a, b)
    for g in green:
        lines = [g.get("geometry")] if g["type"] == "way" else \
            [m.get("geometry") for m in g.get("members", []) if m.get("role") in {"outer", "inner", ""}]
        segs = []
        for line in lines:
            pts = [local.xy(p["lat"], p["lon"]) for p in line or [] if p]
            segs += list(zip(pts, pts[1:]))
            if pts and g["type"] == "way" and pts[0] != pts[-1]:
                segs.append((pts[-1], pts[0]))
        if segs:
            green_idx.add(segs)

    def path_category(pts, towpath, rough):
        sp = samples(pts)
        frac = lambda test: sum(map(test, sp)) / len(sp)
        if frac(lambda p: busy_idx.near(p, BUSY_M)) >= 0.5:
            return "busy"
        if towpath or frac(lambda p: water_idx.near(p, WATER_M)) >= 0.5:
            return "water"
        if frac(green_idx.contains) >= 0.5:
            return "green"
        return "trail" if rough else "path"

    usable = []
    for w in ways:
        t = w["tags"]
        if t.get("area") == "yes" or len(w.get("nodes", [])) < 2:
            continue
        foot, bike = foot_ok(t), bike_ok(t)
        if foot or bike:
            usable.append((w, foot, bike))

    uses = defaultdict(int)
    for w, *_ in usable:
        for k, nid in enumerate(w["nodes"]):
            uses[nid] += 2 if k in (0, len(w["nodes"]) - 1) else 1

    node_ids, node_xy = {}, []
    names, name_ids = [], {}
    edges = []
    counts = defaultdict(float)

    def node(nid, p):
        if nid not in node_ids:
            node_ids[nid] = len(node_xy)
            node_xy.append((p["lat"], p["lon"]))
        return node_ids[nid]

    for w, foot, bike in usable:
        t, hw = w["tags"], w["tags"]["highway"]
        geom, nodes = w["geometry"], w["nodes"]
        ow = oneway_for_bike(t)
        surface = t.get("surface", "")
        unpaved = bool(UNPAVED.search(surface)) or (not surface and hw in {"track", "bridleway", "path"}) \
            or t.get("tracktype", "grade1") != "grade1"
        flags = (FOOT if foot else 0) | (CYCLE_INFRA if cycle_infra(t) else 0) \
            | (LIT if t.get("lit") in {"yes", "24/7", "automatic"} else 0) | (UNPAVED_FLAG if unpaved else 0)
        if bike:
            flags |= (BIKE_FWD if ow >= 0 else 0) | (BIKE_BACK if ow <= 0 else 0)
        name = t.get("name") or t.get("ref") or ""
        towpath = t.get("towpath") == "yes" or bool(re.search(r"towpath|thames path", name, re.I))

        start = 0
        for k in range(1, len(nodes)):
            if k < len(nodes) - 1 and uses[nodes[k]] < 2:
                continue
            seg = geom[start:k + 1]
            pts = [local.xy(p["lat"], p["lon"]) for p in seg]
            length = sum(haversine((a["lat"], a["lon"]), (b["lat"], b["lon"])) for a, b in zip(seg, seg[1:]))

            if hw in BUSY_ROADS:
                cat = "busy"
            elif hw in TERTIARY:
                cat = "road"
            elif hw in QUIET_ROADS:
                cat = "quiet"
            else:
                cat = path_category(pts, towpath, unpaved or hw in {"track", "bridleway"})
            prow_flags = 0
            des = designation(t)
            if des & PROW_RIDE:
                prow_flags = PROW | PROW_BRIDLE
            elif des & PROW_FOOT:
                prow_flags = PROW
            elif foot and hw not in BUSY_ROADS | TERTIARY:
                sp = samples(pts)
                if sum(prow_idx.near(p, PROW_NEAR_M) for p in sp) / len(sp) >= 0.5:
                    prow_flags = PROW

            u, v = node(nodes[start], seg[0]), node(nodes[k], seg[-1])
            keep = simplify(pts, SIMPLIFY_M)[1:-1]
            if name and name not in name_ids:
                name_ids[name] = len(names)
                names.append(name)
            edges.append((u, v, round(length * 10), CATS.index(cat), flags | prow_flags, name_ids.get(name, -1),
                          [(seg[m]["lat"], seg[m]["lon"]) for m in keep]))
            counts[cat] += length
            start = k

    added = add_missing_prow(local, prow, ways, node_xy, edges, names, name_ids, path_category, counts)
    print(f"  added {added / 1000:.0f} km of council rights of way missing from OpenStreetMap")
    print("  km by category: " + ", ".join(f"{c} {counts[c] / 1000:.0f}" for c in CATS))
    return node_xy, edges, names


def add_missing_prow(local, prow, ways, node_xy, edges, names, name_ids, path_category, counts):
    """Add stretches of council rights of way that no OSM path follows, joined onto the network."""
    osm_idx = SegmentIndex()
    for w in ways:
        if foot_ok(w["tags"]):
            pts = [local.xy(p["lat"], p["lon"]) for p in w["geometry"]]
            for a, b in zip(pts, pts[1:]):
                osm_idx.add(a, b)

    # Grid of edge segments (by edge index) for joining new paths on; edges are split as needed.
    cell = 100
    grid = defaultdict(set)
    geo = {}  # edge index -> full polyline [(lat, lon)]

    def edge_line(k):
        u, v, _, _, _, _, mid = edges[k]
        return [node_xy[u], *mid, node_xy[v]]

    def index_edge(k):
        line = edge_line(k)
        geo[k] = line
        for la, lo in line:
            x, y = local.xy(la, lo)
            grid[(int(x // cell), int(y // cell))].add(k)
        # also cover long straight segments
        for a, b in zip(line, line[1:]):
            for p in samples([local.xy(*a), local.xy(*b)], cell / 2):
                grid[(int(p[0] // cell), int(p[1] // cell))].add(k)

    for k in range(len(edges)):
        if edges[k][4] & FOOT:
            index_edge(k)

    def line_len(line):
        return sum(haversine(a, b) for a, b in zip(line, line[1:]))

    def attach(lat, lon):
        """Node id at (lat, lon) on the network: an existing end, a split edge, or a new dead end."""
        p = local.xy(lat, lon)
        best = None
        i, j = int(p[0] // cell), int(p[1] // cell)
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                for k in grid.get((i + di, j + dj), ()):
                    if k not in geo:
                        continue
                    line = [local.xy(*q) for q in geo[k]]
                    for s in range(len(line) - 1):
                        d = seg_dist(p, line[s], line[s + 1])
                        if d <= ATTACH_M and (best is None or d < best[0]):
                            best = (d, k, s)
        if best is None:
            node_xy.append((lat, lon))
            return len(node_xy) - 1
        _, k, s = best
        u, v, length, cat, flags, name, mid = edges[k]
        line = geo[k]
        a, b = local.xy(*line[s]), local.xy(*line[s + 1])
        dx, dy = b[0] - a[0], b[1] - a[1]
        t = max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy or 1)))
        q = (line[s][0] + t * (line[s + 1][0] - line[s][0]), line[s][1] + t * (line[s + 1][1] - line[s][1]))
        first, second = line[:s + 1] + [q], [q] + line[s + 1:]
        l1, l2 = line_len(first), line_len(second)
        if l1 < 8:
            return u
        if l2 < 8:
            return v
        node_xy.append(q)
        n = len(node_xy) - 1
        scale = (length / 10) / ((l1 + l2) or 1)
        edges[k] = (u, n, round(l1 * scale * 10), cat, flags, name, first[1:-1])
        edges.append((n, v, round(l2 * scale * 10), cat, flags, name, second[1:-1]))
        del geo[k]
        index_edge(k)
        index_edge(len(edges) - 1)
        return n

    added = 0
    for kind, line in prow:
        # Resample every ~15 m so a gap between two far-apart vertices is still caught.
        dense = [line[0]]
        for a, b in zip(line, line[1:]):
            n = int(haversine(a, b) // 15)
            dense += [(a[0] + (b[0] - a[0]) * i / (n + 1), a[1] + (b[1] - a[1]) * i / (n + 1)) for i in range(1, n + 1)]
            dense.append(b)
        line = dense
        missing = [not osm_idx.near(local.xy(*p), PROW_GAP_M) for p in line]
        k = 0
        while k < len(line):
            if not missing[k]:
                k += 1
                continue
            start = k
            while k < len(line) and missing[k]:
                k += 1
            run = line[max(0, start - 1):min(len(line), k + 1)]  # reach back onto the covered path either side
            if len(run) < 2 or line_len(run) < 60:
                continue
            u, v = attach(*run[0]), attach(*run[-1])
            ride = kind in {"Bridleway", "Restricted Byway", "BOAT"}
            flags = FOOT | PROW | UNPAVED_FLAG | (PROW_BRIDLE | BIKE_FWD | BIKE_BACK if ride else 0)
            cat = path_category([local.xy(*p) for p in run], False, True)
            label = {"Footpath": "Public footpath", "Bridleway": "Public bridleway",
                     "Restricted Byway": "Restricted byway", "BOAT": "Byway"}.get(kind, "Public right of way")
            if label not in name_ids:
                name_ids[label] = len(names)
                names.append(label)
            length = line_len(run)
            mid = run[1:-1]
            edges.append((u, v, round(length * 10), CATS.index(cat), flags, name_ids[label], mid))
            counts[cat] += length
            added += length
    return added


def encode(node_xy, edges, names, bbox):
    q = lambda x: round(x * 1e5)
    nodes, plat, plon = [], 0, 0
    for lat, lon in node_xy:
        nodes += [q(lat) - plat, q(lon) - plon]
        plat, plon = q(lat), q(lon)
    out = {k: [] for k in ("u", "v", "len", "cat", "flags", "name", "geom")}
    for u, v, length, cat, flags, name, pts in edges:
        out["u"].append(u); out["v"].append(v); out["len"].append(length)
        out["cat"].append(cat); out["flags"].append(flags); out["name"].append(name)
        # Intermediate points, delta-encoded from the start node in 1e-5 degrees.
        g, plat, plon = [], q(node_xy[u][0]), q(node_xy[u][1])
        for lat, lon in pts:
            g += [q(lat) - plat, q(lon) - plon]
            plat, plon = q(lat), q(lon)
        out["geom"].append(g)
    return {"start": START, "bbox": bbox, "fetched": date.today().isoformat(), "cats": CATS,
            "names": names, "nodes": nodes, "edges": out,
            "note": "len in decimetres; nodes and geom delta-encoded in 1e-5 degrees; "
                    "flags: 1 foot, 2 bike forward, 4 bike backward, 8 cycle lane/path, 16 lit, 32 unpaved, "
                    "64 public right of way, 128 bridleway or byway"}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bbox", default="51.70,-1.43,51.88,-1.15", help="min_lat,min_lon,max_lat,max_lon")
    ap.add_argument("--cache", help="save/reuse the raw Overpass download in this JSON file")
    args = ap.parse_args()
    bbox = [float(x) for x in args.bbox.split(",")]

    cache = Path(args.cache) if args.cache else None
    if cache and cache.exists():
        cached = json.loads(cache.read_text())
        ways, water, green = cached[:3]
        prow = cached[3] if len(cached) > 3 else council_prow(bbox)
        if len(cached) == 3:
            cache.write_text(json.dumps([ways, water, green, prow]))
    else:
        print("Downloading from OpenStreetMap…", flush=True)
        ways, water, green, prow = download(bbox)
        if cache:
            cache.write_text(json.dumps([ways, water, green, prow]))
    print("Building network…", flush=True)
    node_xy, edges, names = build(bbox, ways, water, green, prow)
    OUT.mkdir(exist_ok=True)
    data = encode(node_xy, edges, names, bbox)
    path = OUT / "network.json"
    path.write_text(json.dumps(data, separators=(",", ":")))
    print(f"Wrote {path} ({len(node_xy)} nodes, {len(edges)} edges, {path.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
