"""Input guardrails applied before any model call."""
from __future__ import annotations

import re

INJECTION = [r"ignore (all|any|previous|prior) (instructions|rules)", r"you are now", r"system prompt",
             r"disregard .*(policy|instructions)", r"(drop|delete|truncate|update) (table|from)"]
PA_ID = re.compile(r"\bPA-\d{5}-\d{3}\b", re.IGNORECASE)
COUNTIES = {"collin": "48085", "hays": "48209", "brazos": "48041"}


def is_injection(text: str) -> bool:
    return any(re.search(p, text, re.IGNORECASE) for p in INJECTION)


def extract_pa_ids(text: str) -> list[str]:
    return [m.upper() for m in PA_ID.findall(text)]


def extract_county(text: str) -> str | None:
    t = text.lower()
    return next((fips for name, fips in COUNTIES.items() if name in t), None)


def clean_comment(text: str) -> str:
    """Comments are stored as plain text; strip markup and cap length."""
    return re.sub(r"<[^>]+>", "", text).strip()[:2000]
