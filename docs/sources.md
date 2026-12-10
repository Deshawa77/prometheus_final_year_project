# Source reconnaissance (Chapter 2 starter)

Ten free sources, grouped by role. "Verified" says what was checked against live documentation or a
real payload on 2026-12-07 versus taken from the build guide / vendor conventions. **Run
`prometheus fixture --source <name>` once per source and diff the real sample against the
parser** - that is the Chapter 2.2 step 1 and it closes every "not verified" below.

| # | Source (`--source`) | Role / hazards | Auth | History | Time clocks | Spatial grain |
|---|---|---|---|---|---|---|
| 1 | USGS (`usgs`) | earthquakes | none | 1900-now | `time` event, `updated` revision (epoch ms UTC) | point lon/lat/depth |
| 2 | GDACS (`gdacs`) | EQ, cyclone, flood, volcano, drought, wildfire alerts | none | years | `fromdate`/`todate` (no zone, treated UTC), `datemodified` | point + affected ISO3 list |
| 3 | NASA EONET (`eonet`) | wildfire, storm, volcano, flood, landslide, drought, extremes | none | ~2000s-now | geometry dates (usually 00:00Z), `closed` | point or polygon (centroid) |
| 4 | NASA FIRMS (`firms`) | satellite thermal anomalies (fire detections) | **free MAP_KEY** | 2000-now (SP) | `acq_date`+`acq_time` UTC | point |
| 5 | NOAA NGDC hazards (`ngdc`) | historical tsunamis, volcanic eruptions, significant quakes | none | centuries | year/month/day parts, often partial | point |
| 6 | NWS alerts (`nws_alerts`) | US storm, tornado, flood, winter, heat, fire-weather alerts | UA contact string | **snapshot only** | `sent`, `onset`, `ends` (offsets -> UTC) | polygon centroid or none |
| 7 | OpenFEMA (`openfema`) | US federal disaster declarations (all hazards) | none | 1953-now | `incidentBeginDate`, `declarationDate`, `lastRefresh` | state/county (no coords) |
| 8 | ReliefWeb (`reliefweb`) | humanitarian disaster records, incl. epidemics | **approved appname** | 1981-now | `date.event`, `date.created`, `date.changed` | country (ISO3) |
| 9 | Open-Meteo archive (`open_meteo`) | weather drivers: temp, rain, wind, gusts, pressure | none (non-commercial) | 1940-now | hourly, requested in GMT | grid cell nearest the point |
| 10 | GDELT 2.0 Events (`gdelt`) | news-derived events (conflict, protest, ...) | none | 2015-now | `SQLDATE` (day), `DATEADDED` (15 min) | point / country code |

## Verification status
| Source | Checked | Still to confirm with a real fixture |
|---|---|---|
| gdacs | **Real payload read** (every field the parser uses appeared) | `eventlist`/`alertlevel`/`pagenumber` parameter names and the 100-per-page behaviour |
| eonet | Docs read: endpoint, `status`, `start`/`end`, `category`, geometry fields | Whether very large windows truncate (we chunk at 30 days) |
| openfema | Docs read: v2 path, `$filter/$top/$skip/$orderby`, 1,000 default and 10,000 max page | Exact OData date literal accepted by `$filter` |
| nws_alerts | Docs read: endpoint, `status`/`area`/`point`, UA requirement | Nothing structural; history does **not** exist here |
| firms | Docs read: URL shape, sources, 5,000 tx / 10 min, key required | DAY_RANGE: official page says 1-10, third parties say 5 (we use 5) |
| ngdc | OpenAPI spec read: paths, `page`, `itemsPerPage<=200`, `order`, `minYear/maxYear` | **Item field names** (`eqMagnitude`, `vei`, `locationName`, ...) - full item is kept in `attrs` so nothing is lost |
| reliefweb | Docs read: v2, appname enforcement, disasters fields, POST body | JSON shape of nested fields (`date.event` -> `date: {event}`) |
| usgs, open_meteo | From the build guide | 20,000 cap and unit strings |
| gdelt | `lastupdate.txt` host and 15-min cadence confirmed | 61-column layout (the parser aborts loudly if it differs) |

## Limits, licences, attribution (cite these in the report)
- **USGS**: US public domain. **FEMA**: free, no registration, US Government Works. **NWS**: open data, send a real contact in the User-Agent; the rate limit is unpublished, back off ~5 s on errors.
- **EONET / FIRMS** (NASA): open; FIRMS key is free, 5,000 transactions / 10 min. NASA calls EONET metadata "not an official source for precise spatial or temporal data" - say so.
- **GDACS**: free public API; credit GDACS (UN/EC). **ReliefWeb**: anyone may use the API, content can belong to its original publishers; respect their rights. Approved appname is mandatory.
- **NGDC**: CC BY 4.0; cite the NCEI/WDS database DOI shown in the API docs.
- **Open-Meteo**: free tier is non-commercial with request limits; read and cite the terms page. **GDELT**: cite the GDELT Project.

## Things that will bite you (design for them now)
1. **Same event, many sources.** One earthquake can appear in USGS, GDACS, EONET, NGDC and ReliefWeb. Do NOT union rows as if independent: dedupe/link across sources (time + distance + magnitude) before counting, or every "relationship" is the same quake correlating with itself.
2. **Revisions.** USGS, GDACS, EONET, OpenFEMA and ReliefWeb all revise records. Upsert on `(source, source_event_id)` and keep the newer `ts_updated`.
3. **Overlapping windows.** Droughts, floods and open EONET events overlap many windows; the same id will arrive repeatedly by design.
4. **Reporting bias.** FIRMS, GDELT, NWS and FEMA measure detection or reporting, not only hazard. Normalise (per-day totals, per-country coverage) before comparing.
5. **Different grains.** Points (USGS, FIRMS), polygons (EONET, NWS), countries (ReliefWeb, GDACS ISO3, GDELT), counties (FEMA). Decide the common cell scheme in Chapter 6 before loading more than a month.
6. **Snapshot-only NWS.** No backfill exists; schedule it from week one or you will have no data for it.
