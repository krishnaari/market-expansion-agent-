"""Central configuration. Everything is overridable with environment variables."""
from __future__ import annotations

import os
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SQL_DIR = ROOT / "sql"
RAW_DIR = Path(os.getenv("MEA_RAW_DIR", ROOT / "data" / "raw"))
# Local dev and CI use SQLite. In production point this at the cloud database
# (any PostgreSQL-compatible endpoint).
DB_PATH = Path(os.getenv("MEA_DB_PATH", ROOT / "data" / "market_expansion.db"))

H3_RESOLUTION = 8                 # about 0.74 sq km per hexagon
EXTENSION_MILES = 2.0             # look only this far beyond the current footprint
GIGABIT_MBPS = 1000               # a competitor at or above this speed excludes the hexagon
MAX_HEXES_PER_AREA = 9            # planning area size limit
AS_OF = date(2026, 12, 1)
MODEL_VERSION = "pa-score-v2.1"

# Build economics used for estimates (illustrative).
COST_PER_PASSING_BASE = 1150.0    # USD per passing inside a dense hexagon
COST_PER_MILE_EXTENSION = 42000.0  # USD per mile of backbone extension from the footprint

BEDROCK_MODEL_ID = os.getenv("BEDROCK_MODEL_ID", "")  # set to your Bedrock model or inference profile id
AWS_REGION = os.getenv("AWS_REGION", "us-east-1")


def llm_backend() -> str:
    """'bedrock' when explicitly enabled, otherwise the deterministic offline planner."""
    return os.getenv("MEA_LLM_BACKEND", "offline")
