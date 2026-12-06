"""Search over planning-area comments left by market expansion, engineering,
permitting and construction teams.

BM25 keeps it local and deterministic; in production the same interface sits
on Bedrock embeddings stored in the cloud database, with a keyword leg.
"""
from __future__ import annotations

import re

from rank_bm25 import BM25Okapi

from . import db

TOKEN = re.compile(r"[a-z0-9]+")
STOP = {"the", "and", "a", "an", "in", "on", "of", "to", "for", "is", "are", "this", "that", "any", "with",
        "about", "here", "there", "what", "did", "anyone", "mention", "mentioned", "said", "comment", "comments",
        "note", "notes", "we", "our", "has", "have", "been"}
SUFFIXES = ("ments", "ment", "ers", "er", "ing", "ies", "es", "s")


def stem(word: str) -> str:
    """Light suffix stripping so 'developments', 'developer' and 'develop' match."""
    for s in SUFFIXES:
        if word.endswith(s) and len(word) - len(s) >= 3:
            return word[: -len(s)]
    return word


def tokenize(text: str) -> list[str]:
    return [stem(t) for t in TOKEN.findall(text.lower()) if t not in STOP]


def search_comments(con, text: str, planning_area_id: str | None = None, k: int = 5) -> list[dict]:
    sql = """SELECT c.*, p.county_fips FROM planning_area_comment c
             JOIN planning_area p ON p.planning_area_id = c.planning_area_id"""
    params: tuple = ()
    if planning_area_id:
        sql += " WHERE c.planning_area_id = ?"
        params = (planning_area_id,)
    rows = db.query(con, sql, params)
    if not rows:
        return []
    bm25 = BM25Okapi([tokenize(r["comment_text"]) for r in rows])
    scores = bm25.get_scores(tokenize(text))
    ranked = sorted(range(len(rows)), key=lambda i: scores[i], reverse=True)
    out = [dict(rows[i], score=round(float(scores[i]), 3)) for i in ranked if scores[i] > 0][:k]
    # With a planning area filter, return its notes even if nothing matched the words.
    return out or (sorted(rows, key=lambda r: r["created_ts"], reverse=True)[:k] if planning_area_id else [])
