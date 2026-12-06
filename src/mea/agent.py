"""Market Expansion Agent: LangChain tool-calling agent on AWS Bedrock.

Two backends behind one `ask()` function:
- bedrock : LangChain `create_agent` with ChatBedrockConverse (a Bedrock foundation model)
            choosing among the tools.
- offline : a deterministic planner that calls the same tools per intent, so
            the project runs and is testable without an AWS account.

Every request is screened by guardrails and written to agent_interaction.
"""
from __future__ import annotations

import json
import re
import time
import uuid
from datetime import datetime

from . import tools
from .config import AWS_REGION, BEDROCK_MODEL_ID, llm_backend
from .guardrails import extract_county, extract_pa_ids, is_injection

SYSTEM_PROMPT = """You are the Market Expansion Agent for a broadband provider.
You help the market expansion team decide where to build next and track the builds:
- Rank planning areas (groups of up to 9 H3 hexagons) within a county. Candidates are
  within 2 miles of the current footprint, not already serviceable, and have no gigabit competitor.
- Explain a planning area: score breakdown, passings, competitors from FCC data, cost,
  expected penetration, and team comments.
- Report construction status and progress for leaders: stage, percent complete,
  passings built, budget vs spend, dates and blockers.
- Save a comment on a planning area only when the user asks you to, attributed to the user.

Rules: use tools for every fact; quote IDs, scores, counts and dollars exactly as returned;
never invent planning areas; keep answers short (one-line conclusion, then bullets).
Counties: 48085 Collin, 48209 Hays, 48041 Brazos (Texas)."""


def _bedrock_agent():
    from langchain.agents import create_agent
    from langchain_aws import ChatBedrockConverse

    if not BEDROCK_MODEL_ID:
        raise RuntimeError("Set BEDROCK_MODEL_ID to a Bedrock model or inference profile id")
    model = ChatBedrockConverse(model=BEDROCK_MODEL_ID, region_name=AWS_REGION, temperature=0)
    return create_agent(model, tools=tools.ALL_TOOLS, system_prompt=SYSTEM_PROMPT)


def _ask_bedrock(question: str, user: str) -> tuple[str, list[str]]:
    msg = f"[user: {user}]\n{question}"
    result = _bedrock_agent().invoke({"messages": [{"role": "user", "content": msg}]})
    called = [tc["name"] for m in result["messages"] for tc in getattr(m, "tool_calls", []) or []]
    return result["messages"][-1].content, called


def _money(x: float) -> str:
    return f"${x / 1e6:.2f}M"


def _ask_offline(question: str, user: str) -> tuple[str, list[str]]:
    q = question.lower()
    called: list[str] = []

    def call(t, **kw):
        called.append(t.name)
        return t.invoke(kw)

    pas = extract_pa_ids(question)
    county = extract_county(question) or ""

    if pas and re.search(r"\b(add|record|save|log)\b.*\b(note|comment)\b", q):
        text = question.split(":", 1)[1].strip() if ":" in question else question
        out = call(tools.add_planning_area_comment, planning_area_id=pas[0], author=user,
                   author_role="market_expansion", comment_text=text)
        return (f"Saved your comment on {out['planning_area_id']}." if out.get("saved") else out["error"]), called

    if pas:
        d = call(tools.get_planning_area, planning_area_id=pas[0])
        if "error" in d:
            return d["error"], called
        p = d["planning_area"]
        lines = [f"{p['planning_area_id']} is #{p['county_rank']} in {p['county_name']} County with score {p['score']}.",
                 f"- {p['hex_count']} hexagons, {p['total_bsl']} locations, {p['avg_distance_mi']} mi from footprint",
                 f"- Best competitor {p['best_competitor_mbps']} Mbps; expected penetration {p['expected_penetration_pct']}%",
                 f"- Estimated build cost {_money(p['est_build_cost_usd'])} (${p['est_cost_per_passing']:.0f} per passing)",
                 f"- Score breakdown: {p['score_breakdown']}"]
        c = d["construction"]
        if c:
            lines.append(f"- Construction {c['project_id']}: {c['stage']}, {c['pct_complete']}% complete, forecast {c['forecast_complete_date']}"
                         + (f", blocker: {c['blocker']}" if c["blocker"] else ""))
        for cm in d["comments"][:2]:
            lines.append(f"- Note from {cm['author']} ({cm['author_role']}): {cm['comment_text']}")
        return "\n".join(lines), called

    if any(w in q for w in ["construction", "status", "progress", "late", "blocked", "blocker", "build status"]):
        only_issues = any(w in q for w in ["late", "blocked", "blocker", "risk"])
        s = call(tools.construction_status, county_fips=county, only_late_or_blocked=only_issues)
        where = " in this county" if county else ""
        if only_issues:
            head = f"{len(s['active_projects'])} projects{where} are late or blocked:"
        else:
            head = (f"{len(s['active_projects'])} active projects{where}: {s['passings_built']} of "
                    f"{s['passings_planned']} passings built, {s['late_or_blocked']} late or blocked.")
        rows = [f"- {p['project_id']} ({p['planning_area_id']}, {p['county_name']}): {p['stage']} {p['pct_complete']}%, "
                f"forecast {p['forecast_complete_date']} vs target {p['target_complete_date']}"
                + (f", blocker: {p['blocker']}" if p["blocker"] else "") for p in s["active_projects"][:6]]
        return "\n".join([head] + rows), called

    if any(w in q for w in ["comment", "note", "mention", "said", "anyone", "feedback"]):
        hits = call(tools.search_planning_area_comments, query=question, k=5)
        if not hits:
            return "No matching comments.", called
        return "Matching team comments:\n" + "\n".join(
            f"- {h['planning_area_id']} · {h['author']} ({h['author_role']}): {h['comment_text']}" for h in hits), called

    if any(w in q for w in ["funnel", "filter", "narrow", "how many"]):
        rows = call(tools.county_funnel, county_fips=county)
        return "\n".join(f"- {r['county_name']}: {r['total_hexagons']} hexagons, {r['serviceable_hexagons']} already serviceable, "
                         f"{r['candidate_hexagons']} candidates after filters, {r['planning_areas']} planning areas" for r in rows), called

    n = int(m.group(1)) if (m := re.search(r"\btop (\d+)", q)) else 5
    rows = call(tools.rank_planning_areas, county_fips=county, top_n=n,
                exclude_in_construction=any(w in q for w in ["not started", "new", "next", "initiate", "kick off"]))
    if not rows:
        return "No planning areas match.", called
    head = f"Top {len(rows)} planning areas{' in ' + rows[0]['county_name'] + ' County' if county else ''}:"
    return head + "\n" + "\n".join(
        f"- {r['planning_area_id']} (#{r['county_rank']} in {r['county_name']}): score {r['score']}, {r['total_bsl']} locations, "
        f"best competitor {r['best_competitor_mbps']} Mbps, expected penetration {r['expected_penetration_pct']}%, "
        f"cost {_money(r['est_build_cost_usd'])}" + (f", construction: {r['construction_stage']}" if r["construction_stage"] else "")
        for r in rows), called


def ask(question: str, user: str = "market.expansion.user", user_role: str = "market_expansion", con=None) -> dict:
    t0 = time.perf_counter()
    backend = llm_backend()
    if is_injection(question):
        answer, called = "Request blocked by input guardrails.", []
    elif backend == "bedrock":
        answer, called = _ask_bedrock(question, user)
    else:
        answer, called = _ask_offline(question, user)
    ms = int((time.perf_counter() - t0) * 1000)
    con = con or tools._con()
    con.execute("INSERT INTO agent_interaction VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (str(uuid.uuid4()), datetime.now().isoformat(sep=" ", timespec="seconds"), user_role,
                 question, json.dumps(called), answer, backend, ms))
    con.commit()
    return {"answer": answer, "tools_called": called, "backend": backend, "latency_ms": ms}
