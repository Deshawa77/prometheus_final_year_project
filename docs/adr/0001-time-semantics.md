# ADR 0001: Time semantics and the knowledge clock

**Status:** accepted (2026-12). **Context:** Chapter 2.5 requires choosing which clock GDELT uses; the same question exists for every source.

## Decision
Every event row carries up to four instants, all UTC:

| Column | Meaning | Examples |
|---|---|---|
| `ts_event` | when it happened (start) | USGS `time`; GDELT `SQLDATE` at 00:00Z; FEMA `incidentBeginDate` |
| `ts_end` | when it ended, if it is a range | GDACS `todate` for cyclone/flood/drought; EONET `closed`; NWS `ends` |
| `ts_known` | when **our system could first have known it** | the source's publication time if it gives one (GDELT `DATEADDED`, NWS `sent`, FEMA `declarationDate`, ReliefWeb `date.created`); otherwise `raw_ingest.fetched_at` at first sight (USGS, EONET, FIRMS) |
| `ts_updated` | last revision | USGS `updated`, GDACS `datemodified`, FEMA `lastRefresh`, ReliefWeb `date.changed` |

**GDELT specifically:** `ts_event` = `SQLDATE` (day granularity), `ts_known` = `DATEADDED`. All discovery, forecasting and evaluation windows are built on `ts_known`.

## Why
A monitoring system can only use what it could have known at the time. Using the event clock leaks the future into the model (a report published on day 5 about day 1 would "predict" day 2). The event clock still answers *when did things happen* and is kept.

## Consequences
- Chapter 6 normalisers set `ts_known`; connectors leave it null where the source gives no publication time.
- Backtests and relationship discovery must join on `ts_known`. A test asserts no feature uses a record whose `ts_known` is after the prediction time.
- A fallback `ts_known = fetched_at` is only as early as your first fetch; backfilled history therefore has optimistic knowledge times. State this limitation in the report.

## Alternatives rejected
Event clock only (look-ahead leakage); store only `ts_known` (loses when things happened).
