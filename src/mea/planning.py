"""Expansion filters, planning-area grouping and scoring.

For each county:
  1. Drop hexagons our network already serves.
  2. Keep hexagons within 2 miles of the current footprint (cheap to reach).
  3. Keep hexagons that have locations to serve.
  4. Drop hexagons where any competitor already offers gigabit service.
  5. Group the remaining hexagons into planning areas: connected clusters of
     up to 9 hexagons, seeded from the strongest hexagon first.
  6. Score each planning area 0-100 and rank it within its county.

Score weights (documented so market expansion leaders can challenge them):
  passings 30 · competitive gap 30 · proximity to footprint 20 · demand 20
"""
from __future__ import annotations

from collections import defaultdict

import h3

from . import db
from .config import (COST_PER_MILE_EXTENSION, COST_PER_PASSING_BASE, EXTENSION_MILES, GIGABIT_MBPS,
                     H3_RESOLUTION, MAX_HEXES_PER_AREA, MODEL_VERSION)

KM_PER_MILE = 1.609344
WEIGHTS = {"passings": 30, "competitive_gap": 30, "proximity": 20, "demand": 20}
AREA_PASSINGS_SCALE = 4000   # passings at which an area gets full marks
WIRED = {"Copper", "Cable", "Fiber", "Fixed Wireless"}


def _distance_to_footprint_mi(con, county_fips: str) -> dict[str, float]:
    """Distance from each non-serviceable hexagon center to the nearest footprint hexagon, in miles."""
    hexes = db.query(con, "SELECT hex_id, center_lat, center_lon, is_serviceable FROM hexagon WHERE county_fips = ?", (county_fips,))
    footprint = {h["hex_id"]: (h["center_lat"], h["center_lon"]) for h in hexes if h["is_serviceable"]}
    reach = int(EXTENSION_MILES * KM_PER_MILE / (2 * h3.average_hexagon_edge_length(H3_RESOLUTION, "km"))) + 2
    near: dict[str, float] = {}
    for fid, fpt in footprint.items():
        for cell in h3.grid_disk(fid, reach):
            if cell in footprint:
                continue
            d = h3.great_circle_distance(fpt, h3.cell_to_latlng(cell), unit="km") / KM_PER_MILE
            if d < near.get(cell, 99):
                near[cell] = d
    return near


def competitors(con) -> dict[str, list[dict]]:
    out = defaultdict(list)
    for r in db.query(con, "SELECT * FROM fcc_availability WHERE is_our_network = 0"):
        out[r["hex_id"]].append(r)
    return out


def filter_candidates(con, county_fips: str, comp: dict[str, list[dict]]) -> tuple[list[dict], dict[str, int]]:
    hexes = {h["hex_id"]: h for h in db.query(con, "SELECT * FROM hexagon WHERE county_fips = ?", (county_fips,))}
    funnel = {"total_hexagons": len(hexes)}
    not_served = [h for h in hexes.values() if not h["is_serviceable"]]
    funnel["not_serviceable"] = len(not_served)
    dist = _distance_to_footprint_mi(con, county_fips)
    near = [h for h in not_served if dist.get(h["hex_id"], 99) <= EXTENSION_MILES]
    funnel["within_2_miles"] = len(near)
    populated = [h for h in near if h["bsl_count"] >= 5]
    funnel["has_locations"] = len(populated)
    out = []
    for h in populated:
        c = comp.get(h["hex_id"], [])
        if any(x["max_down_mbps"] >= GIGABIT_MBPS for x in c):
            continue
        wired = [x for x in c if x["technology_name"] in WIRED]
        best = max(wired, key=lambda x: x["max_down_mbps"], default=None)
        out.append({**h, "distance_mi": round(dist[h["hex_id"]], 2), "competitor_count": len(wired),
                    "best_competitor_mbps": best["max_down_mbps"] if best else 0,
                    "best_competitor_tech": best["technology_name"] if best else None})
    funnel["no_gigabit_competitor"] = len(out)
    for h in out:
        h["components"] = components(h["bsl_count"], h["best_competitor_mbps"], h["competitor_count"],
                                     h["distance_mi"], h["median_income_k"])
        h["hex_score"] = round(sum(WEIGHTS[k] * v for k, v in h["components"].items()), 2)
    return out, funnel


def components(bsl: float, best_mbps: float, n_comp: float, dist_mi: float, income_k: float, scale: float = 300) -> dict[str, float]:
    return {
        "passings": min(bsl / scale, 1.0),
        "competitive_gap": max(0.0, 1 - best_mbps / GIGABIT_MBPS) * (1 - 0.15 * min(n_comp, 3)),
        "proximity": max(0.0, 1 - dist_mi / EXTENSION_MILES),
        "demand": min(max((income_k - 45) / 85, 0.0), 1.0),
    }


def expected_penetration(best_mbps: float, n_comp: float, income_k: float) -> float:
    """Expected share of passings that subscribe within 12 months."""
    p = 0.46 - 0.05 * min(n_comp, 3) - 0.14 * (best_mbps / GIGABIT_MBPS) + 0.06 * min(max((income_k - 45) / 85, 0), 1)
    return round(max(min(p, 0.6), 0.08) * 100, 2)


def group_planning_areas(cands: list[dict]) -> list[list[dict]]:
    by_id = {c["hex_id"]: c for c in cands}
    assigned: set[str] = set()
    areas = []
    for seed in sorted(cands, key=lambda c: c["hex_score"], reverse=True):
        if seed["hex_id"] in assigned:
            continue
        area, frontier = [seed], {seed["hex_id"]}
        assigned.add(seed["hex_id"])
        while len(area) < MAX_HEXES_PER_AREA:
            options = {n for f in frontier for n in h3.grid_ring(f, 1) if n in by_id and n not in assigned}
            if not options:
                break
            nxt = max(options, key=lambda n: by_id[n]["hex_score"])
            area.append(by_id[nxt])
            assigned.add(nxt)
            frontier.add(nxt)
        areas.append(area)
    return areas


def build(con) -> dict[str, dict[str, int]]:
    for t in ["planning_area_comment", "construction_project", "build_outcome", "planning_area_hex", "planning_area", "hex_candidate"]:
        con.execute(f"DELETE FROM {t}")
    comp = competitors(con)
    funnels = {}
    for county in db.query(con, "SELECT * FROM county ORDER BY county_fips"):
        cands, funnel = filter_candidates(con, county["county_fips"], comp)
        con.executemany("INSERT INTO hex_candidate VALUES (?, ?, ?, ?, ?, ?)",
                        [(c["hex_id"], c["distance_mi"], c["competitor_count"], c["best_competitor_mbps"],
                          c["best_competitor_tech"], c["hex_score"]) for c in cands])
        areas = []
        for i, hexes in enumerate(group_planning_areas(cands), 1):
            bsl = sum(h["bsl_count"] for h in hexes)
            hh = sum(h["households"] for h in hexes)
            dist = sum(h["distance_mi"] for h in hexes) / len(hexes)
            best = max(h["best_competitor_mbps"] for h in hexes)
            ncomp = max(h["competitor_count"] for h in hexes)
            income = sum(h["median_income_k"] * h["households"] for h in hexes) / max(hh, 1)
            # Penetration depends on the competition most households actually face,
            # so use household-weighted averages rather than the worst hexagon.
            w_mbps = sum(h["best_competitor_mbps"] * h["households"] for h in hexes) / max(hh, 1)
            w_comp = sum(h["competitor_count"] * h["households"] for h in hexes) / max(hh, 1)
            comp_scores = components(bsl, best, ncomp, dist, income, scale=AREA_PASSINGS_SCALE)
            score = round(sum(WEIGHTS[k] * v for k, v in comp_scores.items()), 2)
            cost = bsl * COST_PER_PASSING_BASE * (1 + 0.6 * dist / EXTENSION_MILES) + dist * COST_PER_MILE_EXTENSION
            areas.append({
                "planning_area_id": f"PA-{county['county_fips']}-{i:03d}", "county_fips": county["county_fips"],
                "hex_count": len(hexes), "total_bsl": bsl, "total_households": hh, "avg_distance_mi": round(dist, 2),
                "competitor_count_max": ncomp, "best_competitor_mbps": best,
                "est_build_cost_usd": round(cost, 2), "est_cost_per_passing": round(cost / max(bsl, 1), 2),
                "expected_penetration_pct": expected_penetration(w_mbps, w_comp, income), "score": score,
                "score_breakdown": "; ".join(f"{k} {WEIGHTS[k] * v:.1f}/{WEIGHTS[k]}" for k, v in comp_scores.items()),
                "model_version": MODEL_VERSION, "hexes": [h["hex_id"] for h in hexes],
            })
        areas.sort(key=lambda a: a["score"], reverse=True)
        for rank, a in enumerate(areas, 1):
            a["county_rank"] = rank
            cols = [k for k in a if k != "hexes"]
            con.execute(f"INSERT INTO planning_area ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", [a[k] for k in cols])
            con.executemany("INSERT INTO planning_area_hex VALUES (?, ?)", [(a["planning_area_id"], h) for h in a["hexes"]])
        funnel["planning_areas"] = len(areas)
        funnels[county["county_name"]] = funnel
    con.commit()
    return funnels
