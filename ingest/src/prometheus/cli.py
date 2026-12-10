"""Command line: `python -m prometheus.cli ...` (or `prometheus ...` once registered).

  prometheus list
  prometheus ingest  --source gdacs --start 2024-01-01 --end 2024-04-01 [--opt key=value ...]
  prometheus fixture --source ngdc         # fetch ONE small real sample into tests/fixtures/

Register in ingest/pyproject.toml:   [project.scripts]  prometheus = "prometheus.cli:main"
(argparse instead of Typer on purpose: zero extra dependencies; port later if you like.)
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import shutil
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


def _run(args, max_requests=None, quiet=False):
    conn = get_connector(args.source, **_opts(args.opt))
    window = Window.from_dates(args.start, args.end)
    data_dir = args.data_dir
    tally = dict(requests=0, landed=0, skipped=0, errors=0, rows=0)
    results = []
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
        if not quiet:
            tag = "ERR" if res.error else "skip" if res.skipped else f"{res.status} {len(res.rows or [])} rows"
            print(f"  [{tag}] {json.dumps(res.params, default=str)[:110]}")
        results.append(res)
    print(f"{args.source}: {tally}")
    return results, tally


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="prometheus")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    for name in ("ingest", "fixture"):
        p = sub.add_parser(name)
        p.add_argument("--source", required=True, choices=sorted(REGISTRY))
        p.add_argument("--start", default="2024-01-01")
        p.add_argument("--end", default="2024-01-08" if name == "fixture" else "2024-02-01")
        p.add_argument("--data-dir", default=os.environ.get("PROMETHEUS_DATA_DIR", "data"))
        p.add_argument("--opt", action="append", help="constructor option, e.g. min_magnitude=5")
        if name == "ingest":
            p.add_argument("--max-requests", type=int)
        else:
            p.add_argument("--fixtures-dir", default="ingest/tests/fixtures")
    args = ap.parse_args(argv)

    if args.cmd == "list":
        for k, (mod, cls) in REGISTRY.items():
            print(f"{k:12s} {mod}.{cls}")
        return 0
    if args.cmd == "ingest":
        _, tally = _run(args, args.max_requests)
        return 1 if tally["errors"] else 0

    # fixture: one real request, saved verbatim, with a parse smoke test (Chapter 2.7)
    results, tally = _run(args, max_requests=1, quiet=True)
    res = results[0] if results else None
    if not res or res.error or not res.uri:
        print("fixture failed - nothing saved", file=sys.stderr)
        return 1
    ext = {"gdelt": ".zip", "firms": ".csv"}.get(args.source, ".json")
    dest = pathlib.Path(args.fixtures_dir) / f"{args.source}_sample{ext}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(res.uri, dest)
    first = (res.rows or [{}])[0]
    print(f"saved {dest} ({dest.stat().st_size} bytes); parsed {len(res.rows or [])} rows")
    print("first row:", json.dumps(first, default=str)[:600])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
