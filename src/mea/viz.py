"""Render a county map of hexagons and ranked planning areas as a standalone SVG."""
from __future__ import annotations

import math
from pathlib import Path

import h3

from . import db
from .config import GIGABIT_MBPS, ROOT

W, H, PAD = 900, 760, 30


def render_county(con, county_fips: str, out: Path | None = None, label_top: int = 5) -> Path:
    county = db.query(con, "SELECT * FROM county WHERE county_fips = ?", (county_fips,))[0]
    hexes = db.query(con, "SELECT hex_id, is_serviceable, bsl_count FROM hexagon WHERE county_fips = ?", (county_fips,))
    gig = {r["hex_id"] for r in db.query(con, "SELECT DISTINCT hex_id FROM fcc_availability WHERE is_our_network = 0 AND max_down_mbps >= ?", (GIGABIT_MBPS,))}
    pa_of = {r["hex_id"]: (r["planning_area_id"], r["county_rank"]) for r in db.query(con, """
        SELECT ph.hex_id, p.planning_area_id, p.county_rank FROM planning_area_hex ph
        JOIN planning_area p ON p.planning_area_id = ph.planning_area_id WHERE p.county_fips = ?""", (county_fips,))}
    n_areas = max((r for _, r in pa_of.values()), default=1)

    polys = {h["hex_id"]: h3.cell_to_boundary(h["hex_id"]) for h in hexes}
    lats = [p[0] for b in polys.values() for p in b]
    lons = [p[1] for b in polys.values() for p in b]
    kx = math.cos(math.radians(sum(lats) / len(lats)))
    sx = (W - 2 * PAD) / ((max(lons) - min(lons)) * kx)
    sy = (H - 2 * PAD - 70) / (max(lats) - min(lats))
    s = min(sx, sy)

    def xy(lat, lon):
        return PAD + (lon - min(lons)) * kx * s, 70 + PAD + (max(lats) - lat) * s

    def fill(h):
        if h["is_serviceable"]:
            return "#1d4ed8"
        if h["hex_id"] in pa_of:
            rank = pa_of[h["hex_id"]][1]
            t = 1 - (rank - 1) / max(n_areas - 1, 1)
            return f"rgb({int(255 - 10 * t)},{int(214 - 110 * t)},{int(170 - 150 * t)})"
        if h["hex_id"] in gig:
            return "#cbd5e1"
        return "#f1f5f9" if h["bsl_count"] else "#f8fafc"

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" font-family="Inter, Arial, sans-serif">',
             f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
             f'<text x="{PAD}" y="38" font-size="22" font-weight="700" fill="#0b1b33">{county["county_name"]} County, {county["state_code"]}: ranked planning areas</text>',
             f'<text x="{PAD}" y="62" font-size="13" fill="#4f5f78">H3 resolution 8 · synthetic data · darker orange = higher rank</text>']
    for h in hexes:
        pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in (xy(*p) for p in polys[h["hex_id"]]))
        parts.append(f'<polygon points="{pts}" fill="{fill(h)}" stroke="#ffffff" stroke-width="0.6"/>')
    centers: dict[str, list] = {}
    for hid, (pa, rank) in pa_of.items():
        if rank <= label_top:
            centers.setdefault(f"#{rank}", []).append(h3.cell_to_latlng(hid))
    for label, pts in centers.items():
        x, y = xy(sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="13" fill="#0b1b33"/>'
                     f'<text x="{x:.1f}" y="{y + 4:.1f}" font-size="11" font-weight="700" fill="#fff" text-anchor="middle">{label}</text>')
    legend = [("#1d4ed8", "Current footprint"), ("rgb(245,104,20)", "Top-ranked planning area"),
              ("rgb(255,214,170)", "Lower-ranked planning area"), ("#cbd5e1", "Gigabit competitor (excluded)"), ("#f1f5f9", "Other hexagons")]
    for i, (c, t) in enumerate(legend):
        y = H - PAD - (len(legend) - i) * 20
        parts.append(f'<rect x="{W - 250}" y="{y - 11}" width="14" height="14" fill="{c}" stroke="#94a3b8" stroke-width="0.5"/>'
                     f'<text x="{W - 230}" y="{y}" font-size="12" fill="#0b1b33">{t}</text>')
    parts.append("</svg>")
    out = out or ROOT / "docs" / f"map_{county['county_name'].lower()}.svg"
    out.parent.mkdir(exist_ok=True)
    out.write_text("\n".join(parts))
    return out
