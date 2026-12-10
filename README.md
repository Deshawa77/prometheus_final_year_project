# PROMETHEUS connector pack (10 free sources)

Drop-in for Chapter 5 of the build guide: same `Connector` shape (`plan` pure, `fetch` I/O, `rows`/`parse`
pure), content-addressed landing zone, retry/backoff, `raw_ingest`-shaped ledger. Unzip at the **repo root**.

## Where each file goes
```
prometheus/                                  <- your monorepo root (unzip here)
  ingest/src/prometheus/
    cli.py                                   NEW   (`python -m prometheus.cli ...`)
    connectors/                              NEW   do not mix with other modules
      __init__.py   registry: add a source = one line
      base.py       Window, RawBatch, Connector, Http (retries), land(), ingest()
      hazards.py    canonical hazard vocabulary + mappings (edit here, not in connectors)
      usgs.py  gdacs.py  eonet.py  firms.py  ngdc.py  nws_alerts.py
      openfema.py  reliefweb.py  open_meteo.py  gdelt.py
  ingest/tests/connectors/
      test_connectors.py   sample_payloads.py     21 offline tests
  ingest/tests/fixtures/                     filled by `prometheus fixture`
  docs/sources.md                            Chapter 2 table - extend it, cite it
  data/                                      gitignored: raw/<source>/<date>/<sha256> + raw/_ledger.jsonl
```
Do not overwrite your own `ingest/src/prometheus/__init__.py`; this pack does not ship one.

## Setup (3 edits)
1. `ingest/pyproject.toml`: dependencies `httpx` and `polars` (already in the guide); add
   `[project.scripts]` -> `prometheus = "prometheus.cli:main"`.
2. Append to `.env.example` (and your real `.env`):
   ```
   PROMETHEUS_DATA_DIR=data
   PROMETHEUS_USER_AGENT="(yourdomain.tld, you@yourdomain.tld)"   # required by NWS, polite for all
   FIRMS_MAP_KEY=            # free: https://firms.modaps.eosdis.nasa.gov/api/map_key/
   RELIEFWEB_APPNAME=        # free, approved by email: https://apidoc.reliefweb.int/
   ```
3. Run the tests: `python ingest/tests/connectors/test_connectors.py` (or `pytest ingest/tests/connectors`).

## First hour
```
prometheus list
prometheus fixture --source gdacs        # one real request -> ingest/tests/fixtures/gdacs_sample.json
prometheus fixture --source ngdc         # do this for ALL ten; diff against parsers (see docs/sources.md)
prometheus ingest --source usgs --start 2024-01-01 --end 2024-02-01
prometheus ingest --source gdacs --start 2024-01-01 --end 2024-04-01
prometheus ingest --source nws_alerts --start 2024-01-01 --end 2024-01-02   # snapshot; schedule it
```

## Contract with your database (the one coordination point)
`connector.rows(batch)` returns dicts with a fixed set of keys:
- events: `source, source_event_id, hazard, event_type_raw, ts_event, ts_end, ts_known, ts_updated, lat, lon,
  depth_km, magnitude, magnitude_unit, alert_level, iso3, place, attrs` (attrs = JSON string)
- observations (Open-Meteo): `source, series, location, lat_req, lon_req, lat_grid, lon_grid, elevation_m, ts_utc, value, unit`
- GDELT: raw string columns (cast in Chapter 6)

Your `event` table should therefore have (or put in `attrs`): `hazard`, `ts_end`, `ts_updated`, `alert_level`,
`iso3`, `magnitude_unit`, and a `UNIQUE (source_id, source_event_id)`. `hazard` maps to the guide's
`event_type`. Replace `ledger_recorder` with your Postgres
`INSERT INTO raw_ingest ... RETURNING id` and pass it as `record_raw` to `ingest()`; the ledger already
uses the `raw_ingest` column names. Cells (`cell_id`) are assigned in Chapter 6, not here.

## Deliberate deviations from the guide
- Retries are a small tested loop, not `tenacity` (same behaviour, injectable clock, no dependency).
- CLI is `argparse`, not Typer (no extra dependency).
- `rows()` returns plain dicts; `parse()` wraps them in a Polars DataFrame.
- Secrets (FIRMS key, ReliefWeb appname) never enter `params`/`raw_ingest` and are scrubbed from errors.

## Chapter 2
See `CHAPTER2.md` for the completed reconnaissance tooling (fixtures, recon, study design) and the two-day plan.
