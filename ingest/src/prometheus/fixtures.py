"""Chapter 2.7 - capture small REAL fixtures for every source, with provenance.

    prometheus fixture --source all          # or one source name

For each source this runs the normal connector (same code path as production ingestion) over a
small, fixed window, copies the untouched response bytes into ingest/tests/fixtures/ and writes:
  <source>_NN.<ext>                the raw bytes, byte-for-byte what the API returned
  <source>_NN.<ext>.params.json    the request parameters (secrets are never in them) + sha256
  MANIFEST.json                    index of every fixture: file, bytes, sha256, rows parsed, params
The sidecar is what lets `prometheus recon` re-parse a fixture offline later, exactly as it was
requested. Sources that need a key you do not have yet are reported as SKIPPED, not failed.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
from datetime import datetime, timezone
from typing import Any, Optional

from .connectors import Window, get_connector, ingest, ledger_recorder

EXT = {"gdelt": ".zip", "firms": ".csv"}

# One entry = one connector configuration. A list = several. Windows are deliberately tiny so every
# fixture stays small (the guide: "a few hundred kilobytes"); NGDC is year-granular, so it gets
# decades; GDELT is sampled (one 15-minute file every 6 hours of one day) because a week of it is
# gigabytes. Edit freely, then re-run: the capture replaces that source's old fixtures.
FIXTURE_PLAN: dict[str, Any] = {
    "usgs": dict(start="2024-01-01", end="2024-01-08",
                 opts={"min_magnitude": 2.5, "chunk_days": 7}, max_requests=1),
    "open_meteo": dict(start="2024-01-01", end="2024-01-08",
                       opts={"locations": {"colombo": (6.93, 79.85), "tokyo": (35.68, 139.69),
                                           "istanbul": (41.01, 28.98)}}, max_requests=3),
    "gdelt": dict(start="2024-01-01", end="2024-01-02", opts={"stride": 24}, max_requests=4),
    "eonet": dict(start="2024-01-01", end="2024-01-08", opts={}, max_requests=1),
    "gdacs": dict(start="2024-01-01", end="2024-01-08", opts={}, max_requests=3),   # Red/Orange/Green
    "reliefweb": dict(start="2023-01-01", end="2025-01-01", opts={}, max_requests=1),
    "openfema": dict(start="2024-01-01", end="2024-04-01", opts={}, max_requests=1),
    "nws_alerts": dict(start="2024-01-01", end="2024-01-02", opts={"areas": ["CA"]}, max_requests=1),
    "firms": dict(start="2024-01-01", end="2024-01-06",
                  opts={"areas": {"sri_lanka": "79.4,5.8,82.0,9.9"}}, max_requests=1),
    "ngdc": [dict(start="1990-01-01", end="2025-01-01", opts={"entities": [e]}, max_requests=1)
             for e in ("tsunamis/events", "volcanoes", "earthquakes")],
}


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def capture(source: str, data_dir: str = "data", fixtures_dir: str = "ingest/tests/fixtures",
            http: Any = None, plan: Optional[dict] = None) -> list[dict]:
    """Capture fixtures for one source. Returns one dict per fixture, or {'error': ...} entries."""
    jobs = (plan or FIXTURE_PLAN)[source]
    jobs = jobs if isinstance(jobs, list) else [jobs]
    out_dir = pathlib.Path(fixtures_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict] = []
    cleared, idx = False, 0
    for job in jobs:
        opts = dict(job.get("opts", {}))
        if http is not None:
            opts["http"] = http
        conn = get_connector(source, **opts)
        window = Window.from_dates(job["start"], job["end"])
        for res in ingest(conn, window, data_dir, ledger_recorder(data_dir),
                          max_requests=job.get("max_requests", 1)):
            if res.error or res.skipped or not res.uri:
                results.append({"source": source, "error": res.error or "skipped"})
                continue
            if not cleared:                                   # replace stale fixtures, only on success
                for old in out_dir.glob(f"{source}_*"):
                    old.unlink()
                cleared = True
            idx += 1
            raw = pathlib.Path(res.uri).read_bytes()
            dest = out_dir / f"{source}_{idx:02d}{EXT.get(source, '.json')}"
            dest.write_bytes(raw)
            meta = {"source": source, "file": dest.name, "bytes": len(raw), "sha256": _sha(raw),
                    "http_status": res.status, "rows": len(res.rows or []), "params": res.params,
                    "captured_at": datetime.now(timezone.utc).isoformat()}
            pathlib.Path(str(dest) + ".params.json").write_text(json.dumps(meta, indent=2, sort_keys=True, default=str))
            results.append(meta)
    ok = [r for r in results if "file" in r]
    if ok:
        mpath = out_dir / "MANIFEST.json"
        manifest = json.loads(mpath.read_text()) if mpath.exists() else {}
        manifest[source] = ok
        mpath.write_text(json.dumps(manifest, indent=2, sort_keys=True, default=str))
    return results
