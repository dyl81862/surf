#!/usr/bin/env python3
"""Count NOAA GOES-19 GLM lightning flashes within 15 miles of Mantoloking
over the last 30 minutes. Writes lightning.json. Needs: pip install netCDF4
"""
import json
import math
import re
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

LAT, LON = 40.0215, -74.0644
RADIUS_KM = 15 * 1.60934
WINDOW_MIN = 30
MAX_FILES = 120
BUCKET = "https://noaa-goes19.s3.amazonaws.com"
OUT = Path(__file__).with_name("lightning.json")
NAME_RE = re.compile(r"_s(\d{4})(\d{3})(\d{2})(\d{2})(\d{2})")


def list_keys(dt):
    prefix = f"GLM-L2-LCFA/{dt:%Y}/{dt:%j}/{dt:%H}/"
    url = f"{BUCKET}/?list-type=2&prefix={prefix}"
    with urllib.request.urlopen(url, timeout=30) as r:
        root = ET.fromstring(r.read())
    ns = root.tag.split("}")[0] + "}" if "}" in root.tag else ""
    return [k.text for k in root.iter(f"{ns}Key")]


def key_time(key):
    m = NAME_RE.search(key.split("/")[-1])
    if not m:
        return None
    y, doy, h, mi, s = map(int, m.groups())
    return datetime(y, 1, 1, h, mi, s, tzinfo=timezone.utc) + timedelta(days=doy - 1)


def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def flash_points(path):
    import netCDF4
    ds = netCDF4.Dataset(path)
    try:
        lats = ds.variables["flash_lat"][:]
        lons = ds.variables["flash_lon"][:]
        lats = lats.filled(float("nan")) if hasattr(lats, "filled") else lats
        lons = lons.filled(float("nan")) if hasattr(lons, "filled") else lons
        return [(float(a), float(b)) for a, b in zip(lats, lons)
                if not (math.isnan(float(a)) or math.isnan(float(b)))]
    finally:
        ds.close()


def main():
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(minutes=WINDOW_MIN)
    result = {
        "generated": datetime.now().astimezone().isoformat(timespec="minutes"),
        "window_min": WINDOW_MIN,
        "radius_mi": 15,
        "count": 0,
        "strikes": [],
        "files": 0,
        "error": None,
    }
    try:
        hours = {cutoff.replace(minute=0, second=0, microsecond=0),
                 now.replace(minute=0, second=0, microsecond=0)}
        keys = []
        for dt in hours:
            keys += list_keys(dt)
        recent = sorted(
            (t, k) for k in keys for t in [key_time(k)] if t and t >= cutoff
        )[-MAX_FILES:]

        with tempfile.TemporaryDirectory() as tmp:
            local = Path(tmp) / "glm.nc"
            for _, k in recent:
                urllib.request.urlretrieve(f"{BUCKET}/{k}", local)
                for la, lo in flash_points(local):
                    if haversine_km(LAT, LON, la, lo) <= RADIUS_KM:
                        result["strikes"].append([round(la, 4), round(lo, 4)])
                result["files"] += 1
        result["count"] = len(result["strikes"])
    except Exception as e:
        result["error"] = str(e)

    OUT.write_text(json.dumps(result))
    status = "ok" if not result["error"] else "error: " + result["error"]
    print(f"wrote {OUT.name}: {result['count']} strikes from {result['files']} files ({status})")


if __name__ == "__main__":
    main()
