"""Load source extracts (county reference, hexagons, FCC availability) into the cloud database."""
from __future__ import annotations

import csv
import json
from pathlib import Path

from . import db
from .config import RAW_DIR


class DataQualityError(ValueError):
    pass


def _rows(path: Path) -> list[dict]:
    with path.open() as f:
        return list(csv.DictReader(f))


def _insert(con, table: str, rows: list[dict]) -> None:
    cols = list(rows[0])
    con.executemany(f"INSERT OR REPLACE INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                    [[r[c] for c in cols] for r in rows])


def load_all(raw_dir: Path = RAW_DIR, con=None) -> dict[str, int]:
    own = con is None
    con = con or db.connect()
    db.create_schema(con)
    _insert(con, "county", json.loads((raw_dir / "counties.json").read_text()))

    hexes = _rows(raw_dir / "hexagons.csv")
    if any(int(h["bsl_count"]) < 0 for h in hexes):
        raise DataQualityError("negative location counts in hexagons extract")
    _insert(con, "hexagon", hexes)

    hex_ids = {h["hex_id"] for h in hexes}
    fcc = _rows(raw_dir / "fcc_availability.csv")
    bad = [r for r in fcc if r["hex_id"] not in hex_ids or int(r["max_down_mbps"]) <= 0]
    if len(bad) / len(fcc) > 0.01:
        raise DataQualityError(f"fcc_availability: {len(bad)} of {len(fcc)} rows failed checks")
    _insert(con, "fcc_availability", [r for r in fcc if r not in bad])
    con.commit()
    counts = {"county": 3, "hexagon": len(hexes), "fcc_availability": len(fcc) - len(bad)}
    if own:
        con.close()
    return counts
