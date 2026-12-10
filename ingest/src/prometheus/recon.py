"""Chapter 2 reconnaissance tooling: load fixtures -> profile -> plot -> fill docs/sources.md.

    prometheus recon all                 # profile + plot + merge for every fixture on disk
    prometheus recon profile|plot|merge  # one step
    prometheus recon candidates --min-mag 7   # case-study candidates from INGESTED USGS data

It automates the *mechanical* half of the seven-point method (schema, null rates, time ranges,
coordinate ranges, duplicates, revision lags, one plot). The *judgement* half - what a number
means, which clock to trust - is yours: read the generated blocks, then write the conclusions into
the hand-written parts of docs/sources.md. Profiling is pure stdlib; plotting needs matplotlib.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from .connectors import RawBatch, get_connector

UTC = timezone.utc
KINDS = {"open_meteo": "obs", "gdelt": "gdelt"}          # everything else is an event source


# =============================================================== loading
def fixture_batches(source: str, fixtures_dir: str = "ingest/tests/fixtures") -> list[RawBatch]:
    """Rebuild RawBatch objects from fixture files + their .params.json sidecars."""
    d = pathlib.Path(fixtures_dir)
    out = []
    for side in sorted(d.glob(f"{source}_*.params.json")):
        meta = json.loads(side.read_text())
        data = d / meta["file"]
        if data.exists():
            out.append(RawBatch(source, meta["params"], datetime.now(UTC), meta.get("http_status", 200),
                                data.read_bytes(), "", {"fixture": meta["file"]}))
    return out


def ledger_batches(source: str, data_dir: str = "data") -> list[RawBatch]:
    """Same, from the ingestion ledger (what you have actually ingested, not just fixtures)."""
    path = pathlib.Path(data_dir) / "raw" / "_ledger.jsonl"
    out = []
    if not path.exists():
        return out
    for line in path.read_text().splitlines():
        e = json.loads(line)
        if e["source_id"] == source and pathlib.Path(e["storage_uri"]).exists():
            out.append(RawBatch(source, e["requested_params"], datetime.now(UTC), e["http_status"],
                                pathlib.Path(e["storage_uri"]).read_bytes(), ""))
    return out


def rows_from(source: str, batches: list[RawBatch]) -> list[dict]:
    conn = get_connector(source)
    rows: list[dict] = []
    for b in batches:
        rows.extend(conn.rows(b))
    return rows


# =============================================================== statistics helpers
def _q(vals: list[float], p: float) -> float:
    s = sorted(vals)
    return s[int(round(p * (len(s) - 1)))]


def num_summary(vals: list[float]) -> Optional[dict]:
    vals = [v for v in vals if v is not None]
    if not vals:
        return None
    return {"n": len(vals), "min": min(vals), "p50": _q(vals, .5), "p95": _q(vals, .95),
            "max": max(vals), "mean": statistics.fmean(vals)}


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() if dt else None


def _hours(a: Optional[datetime], b: Optional[datetime]) -> Optional[float]:
    return None if a is None or b is None else (b - a).total_seconds() / 3600


# =============================================================== profiles
def profile_events(rows: list[dict]) -> dict:
    n = len(rows)
    if not n:
        return {"rows": 0}
    cols = list(rows[0])
    attrs = [json.loads(r["attrs"]) for r in rows]
    ids = Counter(r["source_event_id"] for r in rows)
    clocks = {}
    for c in ("ts_event", "ts_end", "ts_known", "ts_updated"):
        v = [r[c] for r in rows if r[c] is not None]
        clocks[c] = {"present": len(v) / n, "min": _iso(min(v)) if v else None, "max": _iso(max(v)) if v else None}
    lats = [r["lat"] for r in rows if r["lat"] is not None]
    lons = [r["lon"] for r in rows if r["lon"] is not None]
    return {
        "rows": n,
        "distinct_ids": len(ids), "repeated_ids": sum(1 for c in ids.values() if c > 1),
        "null_rate": {c: round(sum(1 for r in rows if r[c] is None) / n, 3) for c in cols if c != "attrs"},
        "clocks": clocks,
        "lat_range": [min(lats), max(lats)] if lats else None,
        "lon_range": [min(lons), max(lons)] if lons else None,
        "missing_coords": round(1 - min(len(lats), len(lons)) / n, 3),
        "hazards": dict(Counter(r["hazard"] for r in rows).most_common()),
        "raw_types": dict(Counter(r["event_type_raw"] for r in rows).most_common(10)),
        "magnitude_by_unit": {u or "(no unit)": num_summary([r["magnitude"] for r in rows if (r["magnitude_unit"] or None) == (u or None)])
                              for u in sorted({r["magnitude_unit"] or "" for r in rows}) if any(r["magnitude"] is not None and (r["magnitude_unit"] or "") == u for r in rows)},
        "depth_km": num_summary([r["depth_km"] for r in rows]),
        "alert_levels": dict(Counter(r["alert_level"] for r in rows if r["alert_level"])),
        "status_values": dict(Counter(a.get("status") for a in attrs if a.get("status"))),
        "lag_updated_after_event_h": num_summary([_hours(r["ts_event"], r["ts_updated"]) for r in rows]),
        "lag_known_after_event_h": num_summary([_hours(r["ts_event"], r["ts_known"]) for r in rows]),
        "duration_h": num_summary([_hours(r["ts_event"], r["ts_end"]) for r in rows]),
    }


def profile_obs(rows: list[dict]) -> dict:
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        groups[(r["series"], r["location"])].append(r)
    out = {}
    for (series, loc), g in groups.items():
        g.sort(key=lambda r: r["ts_utc"])
        ts = [r["ts_utc"] for r in g]
        steps = Counter(int((b - a).total_seconds()) for a, b in zip(ts, ts[1:]))
        mode = steps.most_common(1)[0][0] if steps else None
        vals = [r["value"] for r in g]
        out[f"{series} @ {loc}"] = {
            "unit": g[0]["unit"], "n": len(g), "null_rate": round(sum(v is None for v in vals) / len(g), 3),
            "range": [_iso(ts[0]), _iso(ts[-1])], "step_s": mode,
            "gaps": sum(c for s, c in steps.items() if mode and s > mode),
            "values": num_summary(vals),
            "grid_vs_requested": [g[0]["lat_req"], g[0]["lon_req"], g[0]["lat_grid"], g[0]["lon_grid"]]}
    return {"rows": len(rows), "series": out}


def profile_gdelt(rows: list[dict]) -> dict:
    n = len(rows)
    if not n:
        return {"rows": 0}
    lag = []
    for r in rows:
        try:
            a = datetime.strptime(r["SQLDATE"], "%Y%m%d")
            b = datetime.strptime(r["DATEADDED"][:8], "%Y%m%d")
            lag.append((b - a).days)
        except ValueError:
            pass
    urls = Counter(r["SOURCEURL"] for r in rows)
    floats = lambda k: [float(r[k]) for r in rows if r[k] not in ("", None)]
    return {
        "rows": n, "files": len({r["_file_stamp"] for r in rows}),
        "distinct_event_ids": len({r["GLOBALEVENTID"] for r in rows}),
        "missing_coords": round(sum(1 for r in rows if r["ActionGeo_Lat"] in ("", None)) / n, 3),
        "missing_country": round(sum(1 for r in rows if not r["ActionGeo_CountryCode"]) / n, 3),
        "countries": len({r["ActionGeo_CountryCode"] for r in rows if r["ActionGeo_CountryCode"]}),
        "root_codes": dict(Counter(r["EventRootCode"] for r in rows).most_common(10)),
        "quad_class": dict(sorted(Counter(r["QuadClass"] for r in rows).items())),
        "dateadded_minus_sqldate_days": num_summary(lag),
        "share_rows_with_repeated_source_url": round(sum(1 for r in rows if urls[r["SOURCEURL"]] > 1) / n, 3),
        "avg_tone": num_summary(floats("AvgTone")),
        "goldstein": num_summary(floats("GoldsteinScale")),
        "num_mentions": num_summary(floats("NumMentions")),
        "rows_per_file": dict(Counter(r["_file_stamp"] for r in rows)),
    }


def profile(source: str, rows: list[dict]) -> dict:
    kind = KINDS.get(source, "events")
    return {"obs": profile_obs, "gdelt": profile_gdelt, "events": profile_events}[kind](rows)


# =============================================================== markdown rendering
def _f(x: Any) -> str:
    if isinstance(x, float):
        return f"{x:,.3g}" if abs(x) < 1000 else f"{x:,.0f}"
    return str(x)


def _ns(s: Optional[dict]) -> str:
    return "n/a" if not s else f"min {_f(s['min'])} / median {_f(s['p50'])} / p95 {_f(s['p95'])} / max {_f(s['max'])} (n={s['n']})"


def render_markdown(source: str, p: dict, files: list[str]) -> str:
    stamp = datetime.now(UTC).strftime("%Y-%m-%d")
    out = [f"*Generated {stamp} from {', '.join(files) or 'no fixtures'} by `prometheus recon`. "
           f"Facts below are measured, not documented; re-run after re-capturing fixtures.*", ""]
    if not p.get("rows"):
        return "\n".join(out + ["- **No rows parsed.** Capture the fixture first (`prometheus fixture --source " + source + "`)."])
    kind = KINDS.get(source, "events")
    L = out.append
    if kind == "events":
        L(f"- **Rows:** {p['rows']} ({p['distinct_ids']} distinct ids; {p['repeated_ids']} ids repeated inside this sample)")
        for c, v in p["clocks"].items():
            L(f"- **{c}:** present in {v['present']:.0%} of rows; range {v['min']} to {v['max']}")
        L(f"- **Coordinates:** missing in {p['missing_coords']:.0%}; lat {p['lat_range']}, lon {p['lon_range']}")
        L(f"- **Hazards:** {p['hazards']}; raw types {p['raw_types']}")
        for unit, summ in p["magnitude_by_unit"].items():
            L(f"- **Magnitude/severity [{unit}]:** {_ns(summ)}  (units are never pooled)")
        if p["depth_km"]:
            L(f"- **Depth km:** {_ns(p['depth_km'])}")
        if p["alert_levels"]:
            L(f"- **Alert levels:** {p['alert_levels']}")
        if p["status_values"]:
            L(f"- **Record status values:** {p['status_values']} (reviewed vs automatic means later revision)")
        if p["lag_updated_after_event_h"]:
            L(f"- **Hours from event to last revision:** {_ns(p['lag_updated_after_event_h'])}")
        if p["lag_known_after_event_h"]:
            L(f"- **Hours from event to publication (ts_known):** {_ns(p['lag_known_after_event_h'])}")
        if p["duration_h"]:
            L(f"- **Event duration hours (ts_end - ts_event):** {_ns(p['duration_h'])}")
        nulls = {c: v for c, v in p["null_rate"].items() if v}
        L(f"- **Null rates (non-zero only):** {nulls or 'none'}")
    elif kind == "obs":
        L(f"- **Rows:** {p['rows']} across {len(p['series'])} series-locations")
        for k, s in p["series"].items():
            L(f"- **{k}** [{s['unit']}]: n={s['n']}, null {s['null_rate']:.1%}, step {s['step_s']} s, gaps {s['gaps']}, "
              f"range {s['range'][0]} to {s['range'][1]}; values {_ns(s['values'])}")
        first = next(iter(p["series"].values()))
        L(f"- **Requested vs grid cell (lat, lon):** {first['grid_vs_requested']}  (values are interpolated reanalysis, not a thermometer)")
    else:
        L(f"- **Rows:** {p['rows']} in {p['files']} sampled files ({p['distinct_event_ids']} distinct event ids)")
        L(f"- **Missing coordinates:** {p['missing_coords']:.1%}; missing country code {p['missing_country']:.1%}; {p['countries']} countries")
        L(f"- **DATEADDED minus SQLDATE (days):** {_ns(p['dateadded_minus_sqldate_days'])}  (0 = reported the same day; >0 = event attributed to an earlier date than it was added)")
        L(f"- **Share of rows whose SOURCEURL appears more than once:** {p['share_rows_with_repeated_source_url']:.1%} (duplication proxy)")
        L(f"- **Root codes (top 10):** {p['root_codes']}; **QuadClass:** {p['quad_class']}")
        L(f"- **AvgTone:** {_ns(p['avg_tone'])}; **Goldstein:** {_ns(p['goldstein'])}; **NumMentions:** {_ns(p['num_mentions'])}")
        L(f"- **Rows per sampled file:** {p['rows_per_file']}")
    return "\n".join(out)


# =============================================================== plots (one per source)
PLOTTERS: dict[str, Callable] = {}


def _plotter(name):
    def deco(fn):
        PLOTTERS[name] = fn
        return fn
    return deco


def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    return plt


def _empty(plt, title):
    fig, ax = plt.subplots(figsize=(8, 3))
    ax.text(.5, .5, "no rows", ha="center"), ax.set_title(title), ax.axis("off")
    return fig


@_plotter("usgs")
def _usgs(rows, plt):
    r = [x for x in rows if x["ts_event"] and x["magnitude"] is not None]
    fig, ax = plt.subplots(figsize=(9, 4))
    sc = ax.scatter([x["ts_event"] for x in r], [x["magnitude"] for x in r], s=8, alpha=.6,
                    c=[x["depth_km"] or 0 for x in r], cmap="viridis")
    fig.colorbar(sc, label="depth (km)")
    ax.set(title="USGS earthquakes: magnitude over time (colour = depth)", ylabel="magnitude")
    fig.autofmt_xdate()
    return fig


@_plotter("open_meteo")
def _om(rows, plt):
    locs = sorted({r["location"] for r in rows})
    loc = locs[0] if locs else None
    t = sorted((r for r in rows if r["location"] == loc and r["series"] == "temperature_2m"), key=lambda r: r["ts_utc"])
    p = sorted((r for r in rows if r["location"] == loc and r["series"] == "precipitation"), key=lambda r: r["ts_utc"])
    fig, (a, b) = plt.subplots(2, 1, figsize=(9, 5), sharex=True)
    a.plot([r["ts_utc"] for r in t], [r["value"] for r in t])
    a.set(title=f"Open-Meteo archive, {loc}: hourly temperature and precipitation (GMT, reanalysis grid cell)", ylabel="temperature_2m (°C)")
    b.bar([r["ts_utc"] for r in p], [r["value"] or 0 for r in p], width=1 / 24)
    b.set(ylabel="precipitation (mm)")
    fig.autofmt_xdate()
    return fig


@_plotter("gdelt")
def _gdelt(rows, plt):
    stamps = sorted({r["_file_stamp"] for r in rows})
    fig, ax = plt.subplots(figsize=(9, 4))
    bottom = [0] * len(stamps)
    for q, name in (("1", "verbal cooperation"), ("2", "material cooperation"), ("3", "verbal conflict"), ("4", "material conflict")):
        h = [sum(1 for r in rows if r["_file_stamp"] == s and r["QuadClass"] == q) for s in stamps]
        ax.bar(range(len(stamps)), h, bottom=bottom, label=name)
        bottom = [a + b for a, b in zip(bottom, h)]
    ax.set_xticks(range(len(stamps)), [s[4:8] + " " + s[8:10] + ":" + s[10:12] for s in stamps], rotation=30)
    ax.set(title="GDELT Events: rows per sampled 15-minute file, by QuadClass", ylabel="events")
    ax.legend()
    return fig


@_plotter("eonet")
def _eonet(rows, plt):
    cats = sorted({r["event_type_raw"] for r in rows})
    fig, ax = plt.subplots(figsize=(9, 4))
    ax.scatter([r["ts_event"] for r in rows], [cats.index(r["event_type_raw"]) for r in rows], s=25)
    ax.set_yticks(range(len(cats)), cats)
    ax.set(title="NASA EONET: events by category over time")
    fig.autofmt_xdate()
    return fig


@_plotter("gdacs")
def _gdacs(rows, plt):
    hz = sorted({r["hazard"] for r in rows})
    col = {"green": "tab:green", "orange": "tab:orange", "red": "tab:red"}
    fig, ax = plt.subplots(figsize=(9, 4))
    ax.scatter([r["ts_event"] for r in rows], [hz.index(r["hazard"]) for r in rows],
               c=[col.get(r["alert_level"], "grey") for r in rows], s=30)
    ax.set_yticks(range(len(hz)), hz)
    ax.set(title="GDACS: events by hazard over time (colour = alert level)")
    fig.autofmt_xdate()
    return fig


def _bar_counts(rows, key, title, plt, top=12):
    c = Counter(r[key] for r in rows).most_common(top)[::-1]
    fig, ax = plt.subplots(figsize=(8, max(3, .35 * len(c) + 1)))
    ax.barh([k or "?" for k, _ in c], [v for _, v in c])
    ax.set(title=title, xlabel="records")
    return fig


@_plotter("reliefweb")
def _rw(rows, plt):
    return _bar_counts(rows, "hazard", "ReliefWeb: disaster records by hazard type", plt)


@_plotter("openfema")
def _fema(rows, plt):
    return _bar_counts(rows, "hazard", "OpenFEMA: declarations (county rows) by hazard", plt)


@_plotter("nws_alerts")
def _nws(rows, plt):
    return _bar_counts(rows, "event_type_raw", "NWS: currently active alerts by event type (snapshot)", plt)


@_plotter("firms")
def _firms(rows, plt):
    fig, ax = plt.subplots(figsize=(6, 6))
    sc = ax.scatter([r["lon"] for r in rows], [r["lat"] for r in rows], c=[r["magnitude"] or 0 for r in rows], s=10, cmap="YlOrRd")
    fig.colorbar(sc, label="fire radiative power (MW)")
    ax.set(title="NASA FIRMS: fire detections in the sample area", xlabel="lon", ylabel="lat")
    return fig


@_plotter("ngdc")
def _ngdc(rows, plt):
    fig, ax = plt.subplots(figsize=(9, 4))
    hz = sorted({r["hazard"] for r in rows})
    years = lambda h: [(r["ts_event"].year if r["ts_event"] else json.loads(r["attrs"]).get("year")) for r in rows if r["hazard"] == h]
    ax.hist([[y for y in years(h) if y is not None] for h in hz], label=hz, stacked=True, bins=12)
    ax.set(title="NOAA NGDC: significant events by year (stacked by hazard)", xlabel="year", ylabel="events")
    ax.legend()
    return fig


def plot_source(source: str, rows: list[dict], out_path: str) -> str:
    plt = _plt()
    fig = PLOTTERS[source](rows, plt) if rows else _empty(plt, source)
    fig.tight_layout()
    pathlib.Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=130)
    plt.close(fig)
    return out_path


# =============================================================== docs merge
def merge_observed(doc_path: str, blocks: dict[str, str]) -> list[str]:
    """Replace text between <!-- observed:SRC:start --> and <!-- observed:SRC:end --> markers."""
    p = pathlib.Path(doc_path)
    text = p.read_text()
    missing = []
    for src, md in blocks.items():
        pat = re.compile(rf"(<!-- observed:{src}:start -->)(.*?)(<!-- observed:{src}:end -->)", re.S)
        if not pat.search(text):
            missing.append(src)
            continue
        text = pat.sub(lambda m: f"{m.group(1)}\n{md}\n{m.group(3)}", text)
    p.write_text(text)
    return missing


# =============================================================== CLI
def _sources_with_fixtures(fixtures_dir: str) -> list[str]:
    d = pathlib.Path(fixtures_dir)
    names = {f.name.rsplit("_", 1)[0] for f in d.glob("*.params.json")}
    return [s for s in get_all() if s in names]


def get_all() -> list[str]:
    from .connectors import REGISTRY
    return list(REGISTRY)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="prometheus recon")
    ap.add_argument("step", choices=["all", "profile", "plot", "merge", "candidates"])
    ap.add_argument("--fixtures-dir", default="ingest/tests/fixtures")
    ap.add_argument("--docs-dir", default="docs")
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--min-mag", type=float, default=7.0)
    a = ap.parse_args(argv)

    if a.step == "candidates":                         # Chapter 2.6: case studies chosen from YOUR data
        rows = [r for r in rows_from("usgs", ledger_batches("usgs", a.data_dir))
                if r["magnitude"] is not None and r["magnitude"] >= a.min_mag and r["hazard"] == "earthquake"]
        seen = {}
        for r in rows:                                  # same id may arrive twice: keep the newest revision
            if r["source_event_id"] not in seen or (r["ts_updated"] or r["ts_event"]) > (seen[r["source_event_id"]]["ts_updated"] or seen[r["source_event_id"]]["ts_event"]):
                seen[r["source_event_id"]] = r
        for r in sorted(seen.values(), key=lambda r: -r["magnitude"]):
            print(f"{r['ts_event']:%Y-%m-%d %H:%M}  M{r['magnitude']:.1f}  depth {r['depth_km']}  {r['place']}  [{r['source_event_id']}]")
        print(f"{len(seen)} candidates with M >= {a.min_mag}; verify each against USGS/news before using it as a case study.")
        return 0

    docs = pathlib.Path(a.docs_dir)
    blocks: dict[str, str] = {}
    sources = _sources_with_fixtures(a.fixtures_dir)
    if not sources:
        print("no fixtures found - run: prometheus fixture --source all", file=sys.stderr)
        return 1
    for s in sources:
        batches = fixture_batches(s, a.fixtures_dir)
        try:
            rows = rows_from(s, batches)
        except Exception as e:                                # parser disagrees with the real payload: THE finding
            print(f"{s:11s} PARSE FAILED on real fixture: {type(e).__name__}: {e}", file=sys.stderr)
            continue
        prof = profile(s, rows)
        files = [b.meta["fixture"] for b in batches]
        if a.step in ("all", "profile", "merge"):
            (docs / "generated").mkdir(parents=True, exist_ok=True)
            (docs / "generated" / f"{s}.json").write_text(json.dumps(prof, indent=2, default=str))
            blocks[s] = render_markdown(s, prof, files)
        if a.step in ("all", "plot"):
            plot_source(s, rows, str(docs / "figures" / f"{s}.png"))
        print(f"{s:11s} {prof.get('rows', 0):>7} rows" + ("  plot saved" if a.step in ("all", "plot") else ""))
    if a.step in ("all", "merge"):
        doc = docs / "sources.md"
        if doc.exists():
            miss = merge_observed(str(doc), blocks)
            print(f"merged {len(blocks) - len(miss)} observed blocks into {doc}" + (f"; no marker for {miss}" if miss else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
