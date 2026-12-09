#!/usr/bin/env python3
"""Score each forecast hour for Mantoloking surf.
Reads forecast.json, writes scored.json, and prints the forecast.
Uses only the Python standard library.
Run:  python score_surf.py
"""
import json
import math
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).parent
IN_FILE = HERE / "forecast.json"
OUT_FILE = HERE / "scored.json"

BEACH_FACING = 100                          # beach faces roughly east
OFFSHORE_FROM = (BEACH_FACING + 180) % 360  # wind from the land side (280)
COLORS = ["red", "orange", "yellow", "light green", "dark green"]
RATINGS = ["very poor / flat", "poor", "poor to fair", "fair", "good"]

# Thresholds you can tune after watching real days
SMALL_FT = 1.0          # face height below this is flat
MIN_FT = 2.0            # 2 ft and up is the target
MAX_FT = 10.0           # above this is big, scored lower
DEAD_LOW_FT = 0.7       # tide below this gets dumpy
HIGH_TIDE_FT = 4.0      # tide at or above this on small surf won't break
WEAK_SWELL_FT = 3.0     # face height below this counts as "small" for the high-tide rule
SHORT_PERIOD_S = 7      # swell periods below this don't organize well


def angle_diff(a, b):
    """Smallest difference between two compass directions, in degrees."""
    d = abs(a - b) % 360
    return min(d, 360 - d)


def estimate_face_ft(swell_ft, period):
    """Estimate breaking face height from swell height and period (Komar & Gaughan rule of thumb)."""
    if swell_ft is None or period is None or period <= 0:
        return None
    swell_m = swell_ft / 3.28084
    surf_m = 0.62 * (swell_m ** 0.8) * (period ** 0.4)
    return round(surf_m * 3.28084, 1)


def tide_at(t, events):
    """Estimate tide height in feet at time t, between high and low events."""
    for (t1, h1), (t2, h2) in zip(events, events[1:]):
        if t1 <= t <= t2:
            frac = (t - t1) / (t2 - t1)
            return h1 + (h2 - h1) * (1 - math.cos(math.pi * frac)) / 2
    return None


def score_hour(face_ft, period, swell_dir, wind_kt, wind_dir, tide_ft):
    """Return (score from 0 to 4, list of short reasons). face_ft is the estimated face height."""
    if face_ft is None or wind_kt is None or wind_dir is None:
        return None, ["missing data"]
    reasons = []

    # 1. Face height sets the starting score
    if face_ft < SMALL_FT:
        score = 0
        reasons.append("flat")
    elif face_ft < MIN_FT:
        score = 2
        reasons.append("small")
    elif face_ft <= MAX_FT:
        score = 3
    else:
        score = 2
        reasons.append("large")

    # 2. Period: short-period swell is weaker
    if period is not None and period < SHORT_PERIOD_S and face_ft >= SMALL_FT:
        score -= 1
        reasons.append("short period")

    # 3. Swell direction: an east-facing beach wants swell from roughly E/NE/SE
    if swell_dir is not None and angle_diff(swell_dir, BEACH_FACING) > 75:
        score -= 1
        reasons.append("swell direction blocked")

    # 4. Wind: offshore helps, onshore hurts
    if angle_diff(wind_dir, OFFSHORE_FROM) <= 45 and wind_kt <= 10:
        score += 1
        reasons.append("offshore")
    elif angle_diff(wind_dir, BEACH_FACING) <= 45 and wind_kt > 10:
        if wind_kt > 15:
            score -= 2
            reasons.append("strong onshore")
        else:
            score -= 1
            reasons.append("onshore")
    elif wind_kt > 15:
        score -= 1
        reasons.append("strong cross-shore")

    # 5. Tide
    if tide_ft is not None:
        if tide_ft < DEAD_LOW_FT:
            score -= 1
            reasons.append("dead low, dumpy")
        if tide_ft >= HIGH_TIDE_FT and face_ft < WEAK_SWELL_FT:
            score -= 1
            reasons.append("high tide, small, won't break")

    return max(0, min(4, score)), reasons


def fmt(x, digits=1):
    return "--" if x is None else f"{x:.{digits}f}"


def main():
    if not IN_FILE.exists():
        print("forecast.json not found. Run fetch_surf.py first.")
        return
    data = json.loads(IN_FILE.read_text())
    tides = data.get("tides") or []
    forecast = data.get("forecast") or []
    if not forecast:
        print("No forecast data in forecast.json. Run fetch_surf.py again.")
        return

    events = sorted(
        (datetime.strptime(p["time"], "%Y-%m-%d %H:%M"), p["height_ft"]) for p in tides
    )

    results = []
    for row in forecast:
        t = datetime.strptime(row["time"], "%Y-%m-%dT%H:%M")
        tide_ft = tide_at(t, events)
        swell_ft = row.get("swell_height_ft")
        period = row.get("swell_period_s")
        face_ft = estimate_face_ft(swell_ft, period)
        score, reasons = score_hour(
            face_ft,
            period,
            row.get("swell_direction_deg"),
            row.get("wind_speed_kt"),
            row.get("wind_direction_deg"),
            tide_ft,
        )
        results.append({
            "time": row["time"],
            "swell_ft": swell_ft,
            "face_ft": face_ft,
            "period_s": period,
            "wind_kt": row.get("wind_speed_kt"),
            "wind_from_deg": row.get("wind_direction_deg"),
            "tide_ft": None if tide_ft is None else round(tide_ft, 2),
            "score": score,
            "color": None if score is None else COLORS[score],
            "rating": None if score is None else RATINGS[score],
            "reasons": reasons,
        })

    OUT_FILE.write_text(json.dumps(results, indent=2))

    print(f"{'time':<18}{'face':>7}{'per':>6}{'wind':>7}{'from':>6}{'tide':>7}  color")
    for r in results:
        print(
            f"{r['time']:<18}"
            f"{fmt(r['face_ft']):>7}"
            f"{fmt(r['period_s'], 0):>6}"
            f"{fmt(r['wind_kt'], 0):>7}"
            f"{fmt(r['wind_from_deg'], 0):>6}"
            f"{fmt(r['tide_ft'], 1):>7}  "
            f"{r['color'] or '--'}  {', '.join(r['reasons'])}"
        )
    print(f"\nWrote {OUT_FILE.name} with {len(results)} hours.")


if __name__ == "__main__":
    main()
