"""Command line: `python -m prometheus.cli ...` (or `prometheus ...` once registered).

  prometheus list
  prometheus ingest  --source gdacs --start 2024-01-01 --end 2024-04-01 [--opt key=value ...]
  prometheus ingest  --source usgs --study     # the agreed Chapter 2.6 window + options
  prometheus fixture --source all|<name>       # Chapter 2.7: real, small, reproducible fixtures
  prometheus recon   all|profile|plot|merge|candidates   # Chapter 2: profile, plot, fill docs

Register in ingest/pyproject.toml:   [project.scripts]  prometheus = "prometheus.cli:main"
(argparse instead of Typer on purpose: zero extra dependencies; port later if you like.)
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from .connectors import REGISTRY, Window, get_connector, ingest, ledger_recorder


def _opts(pairs: list[str]) -> dict:
    out = {}
    for p in pairs or []:
        k, _, v = p.partition("=")
        try:
            out[k] = json.loads(v)
        except ValueError:
            out[k] = v
    return out


def _run(args, max_requests=None):
    opts = _opts(args.opt)
    start, end = args.start, args.end
    if getattr(args, "study", False):                    # the agreed study design (Chapter 2.6)
        from . import study
        start, end = study.window_for(args.source)
        opts = {**study.OPTIONS.get(args.source, {}), **opts}
    conn = get_connector(args.source, **opts)
    window = Window.from_dates(start, end)
    data_dir = args.data_dir
    tally = dict(requests=0, landed=0, skipped=0, errors=0, rows=0)
    for res in ingest(conn, window, data_dir, ledger_recorder(data_dir), max_requests=max_requests):
        tally["requests"] += 1
        if res.error:
            tally["errors"] += 1
            print(f"  ERROR  {res.error}", file=sys.stderr)
        elif res.skipped:
            tally["skipped"] += 1
        else:
            tally["landed"] += 1
            tally["rows"] += len(res.rows or [])
        tag = "ERR" if res.error else "skip" if res.skipped else f"{res.status} {len(res.rows or [])} rows"
        print(f"  [{tag}] {json.dumps(res.params, default=str)[:110]}")
    print(f"{args.source}: {tally}")
    return tally


def _fixture(args) -> int:
    from .fixtures import FIXTURE_PLAN, capture
    sources = list(FIXTURE_PLAN) if args.source == "all" else [args.source]
    bad = 0
    for s in sources:
        res = capture(s, args.data_dir, args.fixtures_dir)
        ok = [r for r in res if "file" in r]
        errs = [r["error"] for r in res if "error" in r]
        if ok:
            kb = sum(r["bytes"] for r in ok) / 1024
            print(f"{s:11s} saved {len(ok)} file(s), {kb:,.0f} KB, {sum(r['rows'] for r in ok)} rows")
        for e in errs:
            needs_key = "Config" in e
            print(f"{s:11s} {'SKIPPED' if needs_key else 'FAILED '} {e[:140]}", file=sys.stderr)
            bad += 0 if needs_key else 1
        if not ok and not errs:
            print(f"{s:11s} nothing captured", file=sys.stderr)
            bad += 1
    return 1 if bad else 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "recon":
        from .recon import main as recon_main
        return recon_main(argv[1:])
    ap = argparse.ArgumentParser(prog="prometheus")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    sub.add_parser("recon", help="see: prometheus recon --help")
    pi = sub.add_parser("ingest")
    pi.add_argument("--source", required=True, choices=sorted(REGISTRY))
    pi.add_argument("--start", default="2024-01-01")
    pi.add_argument("--end", default="2024-02-01")
    pi.add_argument("--opt", action="append", help="constructor option, e.g. min_magnitude=5")
    pi.add_argument("--max-requests", type=int)
    pi.add_argument("--study", action="store_true", help="use the window and options from prometheus/study.py")
    pf = sub.add_parser("fixture")
    pf.add_argument("--source", required=True, choices=sorted(REGISTRY) + ["all"])
    pf.add_argument("--fixtures-dir", default="ingest/tests/fixtures")
    for p in (pi, pf):
        p.add_argument("--data-dir", default=os.environ.get("PROMETHEUS_DATA_DIR", "data"))
    args = ap.parse_args(argv)

    if args.cmd == "list":
        for k, (mod, cls) in REGISTRY.items():
            print(f"{k:12s} {mod}.{cls}")
        return 0
    if args.cmd == "ingest":
        return 1 if _run(args, args.max_requests)["errors"] else 0
    return _fixture(args)


if __name__ == "__main__":
    raise SystemExit(main())
