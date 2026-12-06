"""Synthetic source extracts for three Texas counties.

Writes to data/raw/:
  counties.json         county reference
  hexagons.csv          H3 hexagons with locations, households, income, and our current footprint
  fcc_availability.csv  FCC Broadband Data Collection style availability by hexagon and provider

The geography is real (H3 cells over real county centers); every number is synthetic.
Each hexagon also carries a hidden "true demand" factor that is not written out.
It drives the simulated 12-month penetration of past builds, so the backtest
eval checks whether the score finds real signal rather than grading itself.
"""
from __future__ import annotations

import csv
import json
import math
import random
from pathlib import Path

import h3

from .config import H3_RESOLUTION, RAW_DIR

COUNTIES = [
    # fips, name, center lat, lon, towns in our footprint: (lat offset, lon offset, radius km)
    ("48085", "Collin", 33.19, -96.57, [(0.05, 0.02, 6.0), (-0.08, -0.10, 4.5), (0.12, -0.13, 3.0), (-0.11, 0.13, 3.5)]),
    ("48209", "Hays", 30.06, -98.03, [(-0.17, 0.10, 4.5), (0.02, -0.02, 3.5)]),
    ("48041", "Brazos", 30.66, -96.30, [(-0.03, 0.03, 5.5)]),
]
COUNTY_RADIUS_KM = 19.0

PROVIDERS = {
    "OURNET": ("Our Network", 40, "Cable", 1000, 50),
    "TELCO1": ("Incumbent Telco", 10, "Copper", 0, 0),       # speed varies by area
    "FIBER1": ("Regional Fiber Co", 50, "Fiber", 2000, 2000),
    "CABLE2": ("Cable Co B", 40, "Cable", 1000, 35),
    "FWA1": ("Fixed Wireless Co", 70, "Fixed Wireless", 100, 20),
    "SAT1": ("Satellite Co", 60, "Satellite", 220, 25),
}


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    return h3.great_circle_distance(a, b, unit="km")


def generate(out_dir: Path = RAW_DIR, seed: int = 21) -> dict[str, int]:
    rnd = random.Random(seed)
    out_dir.mkdir(parents=True, exist_ok=True)
    hex_rows, fcc_rows, demand = [], [], {}

    for fips, name, lat, lon, towns in COUNTIES:
        center = h3.latlng_to_cell(lat, lon, H3_RESOLUTION)
        town_pts = [(lat + dy, lon + dx, r) for dy, dx, r in towns]
        # Competitor pockets: a fiber overbuilder and a second cable company cover some areas.
        fiber_pockets = [(lat + rnd.uniform(-0.15, 0.15), lon + rnd.uniform(-0.15, 0.15), rnd.uniform(3, 6)) for _ in range(2)]
        cable2_pocket = (lat + rnd.uniform(-0.12, 0.12), lon + rnd.uniform(-0.12, 0.12), rnd.uniform(4, 7))
        for cell in h3.grid_disk(center, 22):
            c_lat, c_lon = h3.cell_to_latlng(cell)
            if _km((c_lat, c_lon), (lat, lon)) > COUNTY_RADIUS_KM:
                continue
            d_town = min(_km((c_lat, c_lon), (t[0], t[1])) - t[2] for t in town_pts)
            serviceable = d_town <= 0
            # Density falls off away from towns, with a few exurban clusters.
            density = max(0.0, 1.0 - max(d_town, 0) / 14) ** 1.6
            if rnd.random() < 0.06:
                density += rnd.uniform(0.3, 0.7)
            bsl = int(rnd.uniform(0.6, 1.4) * 320 * min(density, 1.3))
            if bsl < 3:
                bsl = rnd.randint(0, 6)
            income = round(rnd.uniform(48, 85) + 40 * density + rnd.gauss(0, 6), 1)
            demand[cell] = rnd.uniform(0.75, 1.25)          # hidden: true appetite for a new provider
            hex_rows.append({
                "hex_id": cell, "county_fips": fips, "state_code": "TX",
                "center_lat": round(c_lat, 6), "center_lon": round(c_lon, 6),
                "bsl_count": bsl, "households": int(bsl * rnd.uniform(0.86, 0.95)),
                "median_income_k": income, "is_serviceable": int(serviceable),
                "our_passings": int(bsl * rnd.uniform(0.92, 1.0)) if serviceable else 0,
            })
            if bsl == 0:
                continue

            def add(pid: str, down: int | None = None, up: int | None = None, share: float = 1.0):
                pname, tech, tname, d, u = PROVIDERS[pid]
                fcc_rows.append({"hex_id": cell, "provider_id": pid, "provider_name": pname,
                                 "technology_code": tech, "technology_name": tname,
                                 "max_down_mbps": down or d, "max_up_mbps": up or u,
                                 "locations_served": max(1, int(bsl * share)), "is_our_network": int(pid == "OURNET")})

            if serviceable:
                add("OURNET")
            add("SAT1")
            if rnd.random() < 0.85:
                copper = rnd.choice([10, 25, 25, 50, 100]) if density < 0.5 else rnd.choice([50, 100, 100])
                add("TELCO1", copper, max(1, copper // 10), rnd.uniform(0.6, 1.0))
            if rnd.random() < 0.45:
                add("FWA1", share=rnd.uniform(0.3, 0.9))
            if any(_km((c_lat, c_lon), (p[0], p[1])) < p[2] for p in fiber_pockets):
                add("FIBER1", share=rnd.uniform(0.5, 1.0))
            if _km((c_lat, c_lon), (cable2_pocket[0], cable2_pocket[1])) < cable2_pocket[2]:
                add("CABLE2", share=rnd.uniform(0.6, 1.0))

    with (out_dir / "hexagons.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(hex_rows[0]))
        w.writeheader()
        w.writerows(hex_rows)
    with (out_dir / "fcc_availability.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(fcc_rows[0]))
        w.writeheader()
        w.writerows(fcc_rows)
    (out_dir / "counties.json").write_text(json.dumps(
        [{"county_fips": c[0], "state_code": "TX", "county_name": c[1]} for c in COUNTIES], indent=2))
    (out_dir / "_hidden_demand.json").write_text(json.dumps(demand))  # used only by the outcome simulator
    return {"hexagons": len(hex_rows), "fcc_availability": len(fcc_rows)}


if __name__ == "__main__":
    print(generate())
