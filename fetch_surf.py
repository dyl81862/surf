#!/usr/bin/env python3
"""Fetch tides, swell/wind forecast, and latest buoy reading for Mantoloking, NJ.
Writes forecast.json next to this script. Uses only the Python standard library.
Run once:            python3 fetch_surf.py
Run every 15 min:    python3 fetch_surf.py --loop
"""
import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

LAT, LON = 40.0215, -74.0644          # approximate Mantoloking point
TIDE_STATION = "8531680"              # Sandy Hook, NJ
BUOY = "44091"                        # Barnegat-area NDBC buoy
TZ = "America/New_York"
OUT = Path(__file__).with_name("forecast.json")
HEADERS = {"User-Agent": "surf-dashboard/1.0"}
KTS_PER_MS = 1.943844
FT_PER_M = 3.28084
LOOP_SECONDS = 15 * 60


def get_text(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", errors="replace")


def fetch_tides():
    today = datetime.now()
    params = {
        "product": "predictions",
        "station": TIDE_STATION,
        "begin_date": today.strftime("%Y%m%d"),
        "end_date": (today + timedelta(days=7)).strftime("%Y%m%d"),
        "datum": "MLLW",
        "interval": "hilo",
        "units": "english",
        "time_zone": "lst_ldt",
        "format": "json",
    }
    url = "https://api.tidesandcurrents.noaa.gov/api/prod/datagetter?" + urllib.parse.urlencode(params)
    data = json.loads(get_text(url))
    if "error" in data:
        raise RuntimeError(data["error"].get("message", "NOAA tide error"))
    return [
        {"time": p["t"], "height_ft": float(p["v"]), "type": "high" if p["type"] == "H" else "low"}
        for p in data.get("predictions", [])
    ]


def fetch_forecast():
    marine_url = "https://marine-api.open-meteo.com/v1/marine?" + urllib.parse.urlencode({
        "latitude": LAT, "longitude": LON,
        "hourly": "swell_wave_height,swell_wave_period,swell_wave_direction",
        "timezone": TZ, "forecast_days": 7,
    })
    wind_url = "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode({
        "latitude": LAT, "longitude": LON,
        "hourly": "wind_speed_10m,wind_direction_10m",
        "wind_speed_unit": "kn",
        "timezone": TZ, "forecast_days": 7,
    })
    marine = json.loads(get_text(marine_url))["hourly"]
    wind = json.loads(get_text(wind_url))["hourly"]

    # Both APIs return the same local hourly timestamps, so align them by time.
    rows = {}
    for i, t in enumerate(marine["time"]):
        rows[t] = {
            "time": t,
            "swell_height_ft": _ft(marine["swell_wave_height"][i]),
            "swell_period_s": marine["swell_wave_period"][i],
            "swell_direction_deg": marine["swell_wave_direction"][i],
        }
    for i, t in enumerate(wind["time"]):
        rows.setdefault(t, {"time": t})
        rows[t]["wind_speed_kt"] = wind["wind_speed_10m"][i]
        rows[t]["wind_direction_deg"] = wind["wind_direction_10m"][i]
    return [rows[k] for k in sorted(rows)]


def _ft(meters):
    return None if meters is None else round(meters * FT_PER_M, 2)


def fetch_buoy():
    text = get_text(f"https://www.ndbc.noaa.gov/data/realtime2/{BUOY}.txt")
    lines = [l for l in text.splitlines() if l.strip()]
    header = lines[0].lstrip("#").split()
    # The first line that doesn't start with "#" is the newest reading.
    data_line = next(l for l in lines if not l.startswith("#"))
    row = dict(zip(header, data_line.split()))

    def num(key):
        v = row.get(key, "MM")
        return None if v == "MM" else float(v)

    wspd = num("WSPD")
    wvht = num("WVHT")
    observed = datetime(int(row["YY"]), int(row["MM"]), int(row["DD"]),
                        int(row["hh"]), int(row["mm"]), tzinfo=timezone.utc)
    return {
        "observed_utc": observed.isoformat(),
        "wave_height_ft": None if wvht is None else round(wvht * FT_PER_M, 2),
        "dominant_period_s": num("DPD"),
        "wave_direction_deg": num("MWD"),
        "wind_speed_kt": None if wspd is None else round(wspd * KTS_PER_MS, 1),
        "wind_direction_deg": num("WDIR"),
    }


def run_once():
    result = {
        "generated": datetime.now().astimezone().isoformat(timespec="minutes"),
        "location": "Mantoloking, NJ",
        "sources": {"tide_station": TIDE_STATION, "buoy": BUOY},
        "errors": [],
    }
    for name, fn in [("tides", fetch_tides), ("forecast", fetch_forecast), ("buoy", fetch_buoy)]:
        try:
            result[name] = fn()
        except Exception as e:
            result[name] = None
            result["errors"].append(f"{name}: {e}")

    OUT.write_text(json.dumps(result, indent=2))
    status = "ok" if not result["errors"] else "errors: " + "; ".join(result["errors"])
    print(f"[{result['generated']}] wrote {OUT.name} ({status})")


if __name__ == "__main__":
    if "--loop" in sys.argv:
        while True:
            run_once()
            time.sleep(LOOP_SECONDS)
    else:
        run_once()
