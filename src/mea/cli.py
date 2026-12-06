"""Command line entry point.

  mea init                 generate synthetic sources, load the database, build and score planning areas
  mea plan                 rebuild planning areas after new data lands
  mea ask "question" [--user "A. Rivera"]
  mea eval                 run evals and enforce the quality gate
  mea map [--county 48085] write an SVG map of footprint, exclusions and ranked areas
"""
from __future__ import annotations

import argparse
import sys

from . import db, ingest, operations, planning, synth
from .agent import ask


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="mea", description="Market Expansion Agent")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    sub.add_parser("plan")
    a = sub.add_parser("ask")
    a.add_argument("question")
    a.add_argument("--user", default="market.expansion.user")
    a.add_argument("--role", default="market_expansion")
    sub.add_parser("eval")
    m = sub.add_parser("map")
    m.add_argument("--county", default="48085")
    args = p.parse_args(argv)

    if args.cmd == "init":
        from .config import DB_PATH
        DB_PATH.unlink(missing_ok=True)
        print("sources:", synth.generate())
        print("loaded:", ingest.load_all())
        with db.session() as con:
            print("funnel:", planning.build(con))
            print("operations:", operations.seed(con))
    elif args.cmd == "plan":
        with db.session() as con:
            print("funnel:", planning.build(con))
            print("operations:", operations.seed(con))
    elif args.cmd == "ask":
        out = ask(args.question, user=args.user, user_role=args.role)
        print(out["answer"])
        print(f"\n[tools: {', '.join(out['tools_called']) or 'none'} | backend: {out['backend']} | {out['latency_ms']} ms]")
    elif args.cmd == "map":
        from .viz import render_county
        with db.session() as con:
            print("wrote", render_county(con, args.county))
    elif args.cmd == "eval":
        from .evals.run import main as eval_main
        return eval_main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
