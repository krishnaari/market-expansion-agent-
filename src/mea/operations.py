"""Synthetic operational data: construction projects, team comments and past build outcomes.

In production these come from the construction management system and the
planning tool where teams leave notes. Here they are generated after the
planning areas exist, so every record points at a real planning area.

Past build outcomes use the hidden demand factor from synth.py, so the
backtest eval measures whether the expected-penetration estimate tracks
reality instead of grading its own formula.
"""
from __future__ import annotations

import json
import random
from datetime import date, datetime, timedelta

from . import db
from .config import AS_OF, RAW_DIR

STAGES = ["approved", "design", "permitting", "make_ready", "construction", "activation"]
STAGE_PCT = {"approved": 5, "design": 15, "permitting": 30, "make_ready": 45, "construction": 70, "activation": 92, "complete": 100}
BLOCKERS = [
    "Waiting on county right-of-way permit",
    "Pole make-ready backlog with the electric utility",
    "Railroad crossing permit pending",
    "Contractor crew shortage this month",
    "HOA requires underground construction; redesign in progress",
    None, None, None,
]
PMS = ["A. Rivera", "J. Patel", "M. Chen", "S. Okafor", "L. Nguyen"]

COMMENT_TEMPLATES = [
    ("market_expansion", "Developer is building about {n} new homes here, phase one opens in Q{q}. Worth prioritizing."),
    ("market_expansion", "Door-knock survey: residents unhappy with current DSL speeds, strong interest in switching."),
    ("engineering", "Backbone can extend from the existing node along the frontage road; no river crossing needed."),
    ("engineering", "Rocky soil on the east side; boring costs likely 20 percent higher than estimate."),
    ("permitting", "City requires a traffic control plan for work on the main road; adds about three weeks."),
    ("construction", "Aerial route available on existing poles for most of the area, which keeps cost down."),
    ("market_expansion", "Fixed wireless provider is losing customers here after price increase."),
    ("engineering", "HOA prefers underground plant; plan for directional boring in the subdivision."),
    ("market_expansion", "School district and two clinics in this area asked for business service."),
    ("permitting", "County franchise agreement already covers this area, no new filing needed."),
]


def seed(con, seed: int = 5) -> dict[str, int]:
    rnd = random.Random(seed)
    for t in ["planning_area_comment", "construction_project", "build_outcome"]:
        con.execute(f"DELETE FROM {t}")
    areas = db.query(con, "SELECT * FROM planning_area ORDER BY county_fips, county_rank")
    hidden = json.loads((RAW_DIR / "_hidden_demand.json").read_text())
    area_hex = {}
    for r in db.query(con, "SELECT planning_area_id, hex_id FROM planning_area_hex"):
        area_hex.setdefault(r["planning_area_id"], []).append(r["hex_id"])

    projects, outcomes, comments = [], [], []
    by_county: dict[str, list[dict]] = {}
    for a in areas:
        by_county.setdefault(a["county_fips"], []).append(a)

    pid = 0
    for county_areas in by_county.values():
        # Top-ranked areas are in flight; a spread of others were built in a prior cycle.
        in_flight = county_areas[:6]
        prior = county_areas[6::3][:8]
        for a in in_flight:
            pid += 1
            stage = rnd.choice(STAGES)
            start = AS_OF - timedelta(days=rnd.randint(30, 240))
            target = start + timedelta(days=rnd.randint(240, 360))
            blocker = rnd.choice(BLOCKERS) if stage in ("permitting", "make_ready", "construction") else None
            slip = rnd.randint(20, 75) if blocker else rnd.randint(-10, 10)
            pct = STAGE_PCT[stage] + rnd.uniform(-4, 4)
            budget = a["est_build_cost_usd"] * rnd.uniform(0.95, 1.1)
            projects.append((f"CP-{pid:04d}", a["planning_area_id"], stage, round(max(pct, 1), 1), start.isoformat(),
                             target.isoformat(), (target + timedelta(days=slip)).isoformat(), a["total_bsl"],
                             int(a["total_bsl"] * max(pct - 40, 0) / 60) if stage in ("construction", "activation") else 0,
                             round(budget, 2), round(budget * pct / 100 * rnd.uniform(0.9, 1.25), 2), rnd.choice(PMS),
                             (datetime.combine(AS_OF, datetime.min.time()) - timedelta(days=rnd.randint(0, 9))).isoformat(sep=" "),
                             blocker))
        for a in prior:
            pid += 1
            done = AS_OF - timedelta(days=rnd.randint(380, 700))
            demand = sum(hidden[h] for h in area_hex[a["planning_area_id"]]) / len(area_hex[a["planning_area_id"]])
            pen = max(4.0, min(70.0, a["expected_penetration_pct"] * demand * rnd.uniform(0.85, 1.15)))
            built = int(a["total_bsl"] * rnd.uniform(0.95, 1.0))
            projects.append((f"CP-{pid:04d}", a["planning_area_id"], "complete", 100.0, (done - timedelta(days=300)).isoformat(),
                             (done + timedelta(days=rnd.randint(-20, 15))).isoformat(), done.isoformat(), a["total_bsl"], built,
                             round(a["est_build_cost_usd"], 2), round(a["est_build_cost_usd"] * rnd.uniform(0.92, 1.15), 2),
                             rnd.choice(PMS), datetime.combine(done, datetime.min.time()).isoformat(sep=" "), None))
            outcomes.append((a["planning_area_id"], done.isoformat(), built, int(built * pen / 100), round(pen, 2)))

        for a in county_areas[:12]:
            for _ in range(rnd.randint(1, 3)):
                role, text = rnd.choice(COMMENT_TEMPLATES)
                comments.append((f"CM-{len(comments) + 1:05d}", a["planning_area_id"], rnd.choice(PMS), role,
                                 (datetime.combine(AS_OF, datetime.min.time()) - timedelta(days=rnd.randint(1, 120))).isoformat(sep=" "),
                                 text.format(n=rnd.choice([120, 250, 400]), q=rnd.randint(1, 4)), "import"))

    con.executemany("INSERT INTO construction_project VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", projects)
    con.executemany("INSERT INTO build_outcome VALUES (?, ?, ?, ?, ?)", outcomes)
    con.executemany("INSERT INTO planning_area_comment VALUES (?, ?, ?, ?, ?, ?, ?)", comments)
    con.commit()
    return {"construction_project": len(projects), "build_outcome": len(outcomes), "planning_area_comment": len(comments)}
