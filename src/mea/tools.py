"""Agent tools. Parameterized SQL only: the model never writes SQL.

All tools are read-only except add_planning_area_comment, which only inserts a
comment attributed to the named person and tagged source='agent'.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from langchain_core.tools import tool

from . import db
from .guardrails import clean_comment
from .retrieval import search_comments

_CON = None


def _con():
    global _CON
    if _CON is None:
        _CON = db.connect()
    return _CON


def use_connection(con) -> None:
    """Point the tools at a specific connection (tests, evals)."""
    global _CON
    _CON = con


@tool
def county_funnel(county_fips: str = "") -> list[dict]:
    """How the expansion filters narrow each county: total hexagons, serviceable
    hexagons, candidate hexagons and planning areas. Optional county_fips filter."""
    sql = "SELECT * FROM v_county_funnel"
    if county_fips:
        return db.query(_con(), sql + " WHERE county_fips = ?", (county_fips,))
    return db.query(_con(), sql + " ORDER BY county_name")


@tool
def rank_planning_areas(county_fips: str = "", top_n: int = 10, exclude_in_construction: bool = False) -> list[dict]:
    """Planning areas ranked by score (highest first) within a county, with passings,
    competition, cost, expected penetration and construction stage if one exists.
    Counties: 48085 Collin, 48209 Hays, 48041 Brazos."""
    sql = """SELECT planning_area_id, county_name, county_rank, score, hex_count, total_bsl,
                    best_competitor_mbps, competitor_count_max, avg_distance_mi,
                    est_build_cost_usd, est_cost_per_passing, expected_penetration_pct,
                    construction_stage
             FROM v_planning_area_ranked WHERE 1 = 1"""
    params: list = []
    if county_fips:
        sql += " AND county_fips = ?"
        params.append(county_fips)
    if exclude_in_construction:
        sql += " AND construction_stage IS NULL"
    sql += " ORDER BY score DESC LIMIT ?"
    params.append(max(1, min(int(top_n), 50)))
    return db.query(_con(), sql, tuple(params))


@tool
def get_planning_area(planning_area_id: str) -> dict:
    """Full detail for one planning area: score breakdown, hexagons, competitors
    in the area, construction status and the latest team comments."""
    con = _con()
    pa = db.query(con, "SELECT * FROM v_planning_area_ranked WHERE planning_area_id = ?", (planning_area_id.upper(),))
    if not pa:
        return {"error": f"unknown planning area {planning_area_id}"}
    pid = pa[0]["planning_area_id"]
    return {
        "planning_area": pa[0],
        "hexagons": [r["hex_id"] for r in db.query(con, "SELECT hex_id FROM planning_area_hex WHERE planning_area_id = ?", (pid,))],
        "competitors": db.query(con, """SELECT f.provider_name, f.technology_name, MAX(f.max_down_mbps) AS max_down_mbps,
                                               SUM(f.locations_served) AS locations_served
                                        FROM fcc_availability f JOIN planning_area_hex ph ON ph.hex_id = f.hex_id
                                        WHERE ph.planning_area_id = ? AND f.is_our_network = 0
                                        GROUP BY f.provider_name, f.technology_name ORDER BY max_down_mbps DESC""", (pid,)),
        "construction": (db.query(con, "SELECT * FROM construction_project WHERE planning_area_id = ?", (pid,)) or [None])[0],
        "comments": db.query(con, """SELECT author, author_role, created_ts, comment_text FROM planning_area_comment
                                     WHERE planning_area_id = ? ORDER BY created_ts DESC LIMIT 5""", (pid,)),
    }


@tool
def construction_status(county_fips: str = "", only_late_or_blocked: bool = False) -> dict:
    """Construction projects and portfolio rollup: stage, percent complete, passings
    built, budget vs spend, forecast vs target date and blockers."""
    con = _con()
    sql = """SELECT cp.project_id, cp.planning_area_id, c.county_name, cp.stage, cp.pct_complete,
                    cp.passings_planned, cp.passings_built, cp.budget_usd, cp.spend_to_date_usd,
                    cp.target_complete_date, cp.forecast_complete_date, cp.blocker, cp.project_manager
             FROM construction_project cp
             JOIN planning_area p ON p.planning_area_id = cp.planning_area_id
             JOIN county c ON c.county_fips = p.county_fips
             WHERE cp.stage <> 'complete'"""
    params: list = []
    if county_fips:
        sql += " AND p.county_fips = ?"
        params.append(county_fips)
    if only_late_or_blocked:
        sql += " AND (cp.forecast_complete_date > cp.target_complete_date OR cp.blocker IS NOT NULL)"
    projects = db.query(con, sql + " ORDER BY cp.forecast_complete_date", tuple(params))
    return {"active_projects": projects,
            "passings_planned": sum(p["passings_planned"] for p in projects),
            "passings_built": sum(p["passings_built"] for p in projects),
            "late_or_blocked": sum(1 for p in projects if p["blocker"] or p["forecast_complete_date"] > p["target_complete_date"])}


@tool
def search_planning_area_comments(query: str, planning_area_id: str = "", k: int = 5) -> list[dict]:
    """Search notes left by market expansion, engineering, permitting and construction
    teams. Optionally restrict to one planning area."""
    hits = search_comments(_con(), query, planning_area_id.upper() or None, k=max(1, min(int(k), 10)))
    return [{"planning_area_id": h["planning_area_id"], "author": h["author"], "author_role": h["author_role"],
             "created_ts": h["created_ts"], "comment_text": h["comment_text"]} for h in hits]


@tool
def add_planning_area_comment(planning_area_id: str, author: str, author_role: str, comment_text: str) -> dict:
    """Save a comment on a planning area so the team and the agent can see it later.
    Only call this when the user explicitly asks to record a note, and use their name."""
    con = _con()
    pid = planning_area_id.upper()
    if not db.query(con, "SELECT 1 AS ok FROM planning_area WHERE planning_area_id = ?", (pid,)):
        return {"error": f"unknown planning area {planning_area_id}"}
    text = clean_comment(comment_text)
    if not text or not author.strip():
        return {"error": "comment text and author are required"}
    cid = str(uuid.uuid4())
    con.execute("INSERT INTO planning_area_comment VALUES (?, ?, ?, ?, ?, ?, 'agent')",
                (cid, pid, author.strip()[:64], author_role[:32] or "market_expansion",
                 datetime.now().isoformat(sep=" ", timespec="seconds"), text))
    con.commit()
    return {"saved": True, "comment_id": cid, "planning_area_id": pid}


READ_TOOLS = [county_funnel, rank_planning_areas, get_planning_area, construction_status, search_planning_area_comments]
ALL_TOOLS = READ_TOOLS + [add_planning_area_comment]
