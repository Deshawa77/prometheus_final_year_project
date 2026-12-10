# Source reconnaissance (Chapter 2 deliverable)

> Prospector's log. One section per source, each answering the guide's seven points. The **Documented** parts are written from vendor documentation and the connector code. The **Observed** blocks between `<!-- observed:... -->` markers are generated from your fixtures by `prometheus recon merge`; never hand-edit inside the markers. The **Your findings** lines are yours to fill after reading the observed block: they are what the report cites.
>
> Status legend: **[doc]** read in vendor documentation · **[payload]** seen in a real response · **[confirm]** believed correct, verify against your fixture · **[guide]** taken from the build guide.

Capture and fill (run from the repo root):
```
prometheus fixture --source all      # real samples + sidecars + MANIFEST.json  (Chapter 2.7)
prometheus recon all                 # profile, one plot per source, fill the observed blocks
```

## 0. Summary table

| # | Source | Role | Auth | History | Event clock | Knowledge/revision clock | Spatial grain |
|---|---|---|---|---|---|---|---|
| 1 | USGS | earthquakes | none | 1900-now | `time` (epoch ms UTC) | `updated` (epoch ms) | point + depth |
| 2 | GDACS | EQ, cyclone, flood, volcano, drought, wildfire alerts | none | years | `fromdate`/`todate` (no zone, assume UTC) | `datemodified` | point + country list |
| 3 | NASA EONET | wildfire, storm, volcano, flood, landslide, extremes | none | 2000s-now | geometry `date` (UTC) | `closed` | point or polygon |
| 4 | NASA FIRMS | satellite thermal anomalies | free MAP_KEY | 2000-now | `acq_date`+`acq_time` (UTC) | NRT -> SP reprocessing | point (375 m / 1 km pixel) |
| 5 | NOAA NGDC | historical tsunamis, eruptions, significant quakes | none | centuries | year/month/day parts (partial) | database releases | point |
| 6 | NWS alerts | US storm, flood, winter, heat, fire-weather alerts | contact User-Agent | **none (snapshot)** | `onset`/`effective` | `sent`, replaced via `references` | polygon or zones |
| 7 | OpenFEMA | US federal disaster declarations | none | 1953-now | `incidentBeginDate` | `declarationDate`, `lastRefresh` | state/county (FIPS) |
| 8 | ReliefWeb | humanitarian disaster records | approved appname | 1981-now | `date.event` | `date.created`, `date.changed` | country |
| 9 | Open-Meteo | weather drivers (hourly) | none (non-commercial) | 1940-now | hourly timestamps (GMT requested) | n/a (reanalysis, occasionally reprocessed) | grid cell nearest point |
| 10 | GDELT 2.0 Events | news-derived events | none | 2015-now | `SQLDATE` (day) | `DATEADDED` (15 min) | point / FIPS country |

---

## 1. USGS earthquake catalogue (`usgs`)

Request: `https://earthquake.usgs.gov/fdsnws/event/1/query?format=geojson&starttime=2024-01-01&endtime=2024-01-08&minmagnitude=2.5&orderby=time-asc`

**1. Fixture.** `ingest/tests/fixtures/usgs_01.json` (one week, M2.5+).

**2. Schema** [guide, doc]

| Field | Type | Unit / values | Nullable |
|---|---|---|---|
| `id` | string | stable event id | no |
| `properties.mag` | float | scale depends on `magType` (mww, mb, ml, ...) | yes |
| `properties.magType` | string | magnitude scale | yes |
| `properties.place` | string | human text, not parseable | yes |
| `properties.time` / `updated` | int | **milliseconds since epoch, UTC** | no |
| `properties.status` | string | `automatic` or `reviewed` | no |
| `properties.type` | string | `earthquake`, `quarry blast`, `explosion`, ... | no |
| `properties.alert` | string | PAGER `green`/`yellow`/`orange`/`red` | yes (usually null) |
| `properties.sig`, `tsunami`, `felt`, `mmi`, `cdi`, `net` | int/float/string | significance, tsunami flag, felt reports, intensities, network | mostly yes |
| `geometry.coordinates` | [lon, lat, depth_km] | **longitude first** | no |

**3. Time semantics.** Event time is `time`; revision clock is `updated`. USGS publishes no separate "first published" time, so `ts_known` must come from your own `raw_ingest.fetched_at` the first time an id is seen (see ADR 0001). Always UTC.

**4. Geography.** Point with depth in km. `place` is relative text ("50 km S of ...") and is not a join key.

**5. Update semantics.** Records are revised after publication (magnitude refined, `automatic` becomes `reviewed`) and occasionally deleted. The same `id` arriving again is an update, not a duplicate. `updatedafter` returns only changed events and is the basis of incremental ingestion (`USGS(by_updated=True)`). [doc]

**6. Limits and licence.** Per-query cap historically 20,000 events (constant `MAX_LIMIT` in `usgs.py`; re-verify against the docs page) [confirm]. No key. US public domain. Completeness varies by region: use a magnitude floor (4.5 globally) for cross-source work, or the "relationships" reflect seismometer coverage.

**7. Plot.** `docs/figures/usgs.png`: magnitude over time, coloured by depth.

<!-- observed:usgs:start -->
*Not generated yet: run `prometheus fixture --source usgs && prometheus recon all`.*
<!-- observed:usgs:end -->

**Your findings.** (revision lag you measured; share of non-earthquake types; magnitude floor you chose and why)

---

## 2. GDACS (`gdacs`)

Request: `https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH?eventlist=EQ;TC;FL;VO;DR;WF&fromdate=2024-01-01&todate=2024-01-08&alertlevel=Red&pagenumber=1`

**1. Fixture.** `gdacs_01..03.json` (Red, Orange, Green; one request each).

**2. Schema** [payload]: GeoJSON `features[]` with `geometry` Point `[lon, lat]` and a feature-level `bbox`. `properties`: `eventtype` (EQ, TC, FL, VO, DR, WF), `eventid` (int), `episodeid` (int), `name`, `glide`, `alertlevel` (Green/Orange/Red), `alertscore`, `episodealertlevel`, `iscurrent` (string "true"/"false"), `country`, `iso3`, `fromdate`, `todate`, `datemodified`, `source`, `affectedcountries[]` (`iso2`, `iso3`, `countryname`), `severitydata` (`severity` float, `severitytext`, `severityunit`), `url` (`report`, `details`, `geometry`). **Severity units differ by hazard**: seen `M` (earthquake), `km/h` (cyclone wind), `km2` (drought area). Never compare severity across hazards. `iso3` can be empty. [confirm units for FL, VO, WF]

**3. Time semantics.** Timestamps like `2026-10-22T14:33:40` carry **no zone**; treated as UTC [confirm against a known quake]. For EQ and VO `fromdate` is the event time; for TC, FL, DR, WF it is the start of a range ending at `todate`. `datemodified` is the revision clock.

**4. Geography.** One representative point per event plus a list of affected countries; the point is not the extent. Cyclones and floods cover areas.

**5. Update semantics.** An event has several *episodes* (advisories, updates); the list returns the latest. Alert levels escalate and de-escalate; long events (a drought seen with `fromdate` in 2022 and `datemodified` in 2026) overlap many windows by design. Upsert on `(eventtype, eventid)`, newest `datemodified` wins.

**6. Limits and licence.** 100 features per page; page with `pagenumber`. Query each alert level separately: third-party reports say combining levels returns one page of green events and drops red/orange [confirm]. No key. Credit GDACS (UN / European Commission). Be polite (the connector waits 0.5 s between calls).

**7. Plot.** `docs/figures/gdacs.png`: events by hazard over time, coloured by alert level.

<!-- observed:gdacs:start -->
*Not generated yet: run `prometheus fixture --source gdacs && prometheus recon all`.*
<!-- observed:gdacs:end -->

**Your findings.** (does paging work as assumed; which severity units appear for FL/VO/WF; confirm the no-zone timestamps are UTC)

---

## 3. NASA EONET v3 (`eonet`)

Request: `https://eonet.gsfc.nasa.gov/api/v3/events?status=all&start=2024-01-01&end=2024-01-07`

**1. Fixture.** `eonet_01.json`.

**2. Schema** [doc]: `events[]` with `id` ("EONET_xxxx"), `title`, `description` (nullable), `link`, `closed` (null while open, else ISO UTC), `categories[]` (`id`, `title`), `sources[]` (`id`, `url`), `geometry[]` (`date`, `type` Point or Polygon, `coordinates`, `magnitudeValue`, `magnitudeUnit`; magnitudes nullable). Category ids: `drought, dustHaze, earthquakes, floods, landslides, manmade, seaLakeIce, severeStorms, snow, tempExtremes, volcanoes, waterColor, wildfires`. Magnitude units vary (kts, hPa, acres, ...).

**3. Time semantics.** Geometry `date` is ISO 8601 UTC, usually 00:00:00Z unless the source supplied a time. `closed` marks the end. There is no separate publication time.

**4. Geography.** Point or polygon; storms and fires carry a *track* (many geometry points over time). The connector keeps the first position, the last position and the point count.

**5. Update semantics.** Open events gain geometries; `closed` is set later; ids are stable. The same id re-arrives with more geometry: upsert.

**6. Limits and licence.** No key. NASA states EONET is a metadata catalogue "not an official source for precise spatial or temporal data": say this in the report. No documented pagination: the connector chunks 30 days [confirm it never truncates].

**7. Plot.** `docs/figures/eonet.png`: events by category over time.

<!-- observed:eonet:start -->
*Not generated yet: run `prometheus fixture --source eonet && prometheus recon all`.*
<!-- observed:eonet:end -->

**Your findings.** (how many events per week; share with polygon geometry; categories you will map to hazards)

---

## 4. NASA FIRMS active fires (`firms`)

Request: `https://firms.modaps.eosdis.nasa.gov/api/area/csv/<MAP_KEY>/VIIRS_SNPP_SP/79.4,5.8,82.0,9.9/5/2024-01-01`

**1. Fixture.** `firms_01.csv` (Sri Lanka box, 5 days).

**2. Schema** [doc, confirm]: CSV with header. VIIRS: `latitude, longitude, bright_ti4 (K), scan, track (pixel size, km), acq_date, acq_time, satellite, instrument, confidence (l/n/h), version, bright_ti5 (K), frp (MW), daynight`. MODIS uses `brightness`, `bright_t31` and a numeric 0-100 `confidence`. `acq_time` is an HHMM integer **that loses leading zeros** ("42" means 00:42).

**3. Time semantics.** `acq_date` + zero-padded `acq_time`, UTC. This is the satellite overpass, not the fire's start.

**4. Geography.** Pixel-centre points (about 375 m for VIIRS, 1 km for MODIS). A detection is a hot pixel, not a fire: persistent industrial heat sources and gas flares repeat.

**5. Update semantics.** `*_NRT` products are provisional and are replaced by `*_SP` (standard processing) after reprocessing; detections can shift or vanish. Use SP for the backfill, NRT for live.

**6. Limits and licence.** Free MAP_KEY (email). Roughly 5,000 transactions per 10 minutes; `DAY_RANGE` documented 1 to 10 by NASA but reported as 5 by clients, the connector uses 5 [confirm]. Open data; cite NASA FIRMS. An invalid key returns a text body, not an HTTP error; the connector detects this.

**7. Plot.** `docs/figures/firms.png`: detections in the sample area coloured by fire radiative power.

<!-- observed:firms:start -->
*Not generated yet: needs FIRMS_MAP_KEY, then `prometheus fixture --source firms && prometheus recon all`.*
<!-- observed:firms:end -->

**Your findings.** (detections per day in your box; day/night split; repeated pixels that look like industrial sources)

---

## 5. NOAA NCEI/WDS natural hazards (`ngdc`)

Request: `https://www.ngdc.noaa.gov/hazel/hazard-service/api/v1/tsunamis/events?minYear=1990&maxYear=2024&page=1&itemsPerPage=200&order=year:asc` (also `volcanoes`, `earthquakes`)

**1. Fixture.** `ngdc_01..03.json` (one page per entity).

**2. Schema.** Response envelope (`items`, paging) from the OpenAPI spec [doc]. Item field names (`id, year, month, day, hour, minute, second, latitude, longitude, country, locationName or name, eqMagnitude, vei, deaths, damage...`) are **[confirm]**: the connector keeps the whole item in `attrs`, so nothing is lost while you confirm.

**3. Time semantics.** Year/month/day/time parts, any of which can be null for old events; BCE years exist (cannot be datetimes). Assume UTC [confirm]. The connector sets `ts_event = None` when no valid date exists.

**4. Geography.** Point (latitude, longitude); `country` is a name string, not ISO.

**5. Update semantics.** A curated database revised in releases; not a live feed. Use it to validate methods on long records, not for monitoring.

**6. Limits and licence.** `itemsPerPage` at most 200; `order` is mandatory for volcanoes; year-granular windows. CC BY 4.0, cite the NCEI database DOI shown in the API docs.

**7. Plot.** `docs/figures/ngdc.png`: significant events per year by hazard.

<!-- observed:ngdc:start -->
*Not generated yet: run `prometheus fixture --source ngdc && prometheus recon all`.*
<!-- observed:ngdc:end -->

**Your findings.** (the true field names; share of events with partial dates; event-validity fields you will filter on)

---

## 6. NWS alerts (`nws_alerts`)

Request: `https://api.weather.gov/alerts/active?status=actual&area=CA` with `Accept: application/geo+json` and a contact `User-Agent`.

**1. Fixture.** `nws_alerts_01.json` (California snapshot).

**2. Schema** [doc]: GeoJSON `features[]`; `properties`: `id` (URN), `areaDesc`, `geocode` (SAME, UGC), `affectedZones[]`, `references[]`, `sent`, `effective`, `onset`, `expires`, `ends`, `status`, `messageType` (Alert/Update/Cancel), `category`, `severity` (Extreme/Severe/Moderate/Minor/Unknown), `certainty`, `urgency`, `event` (e.g. "Tornado Warning"), `senderName`, `headline`, `description`, `instruction`. `geometry` Polygon/MultiPolygon or **null**.

**3. Time semantics.** ISO 8601 **with local UTC offsets** (for example `-05:00`): always convert to UTC. `onset` can be null (use `effective`); `ends` is often null (use `expires`).

**4. Geography.** US only. Zone-based alerts have no polygon; use `affectedZones`. The connector's centroid is a vertex mean, an approximation.

**5. Update semantics.** `/alerts/active` is a **snapshot of now**; there is no history. Updates are new alerts that reference older ones. To get history you must poll and archive yourself (every 10-15 minutes) from the day you start.

**6. Limits and licence.** No key, but a descriptive contact `User-Agent` is required; the rate limit is not published (back off on errors). US Government open data.

**7. Plot.** `docs/figures/nws_alerts.png`: active alerts by event type.

<!-- observed:nws_alerts:start -->
*Not generated yet: set PROMETHEUS_USER_AGENT, then `prometheus fixture --source nws_alerts && prometheus recon all`.*
<!-- observed:nws_alerts:end -->

**Your findings.** (share of alerts with null geometry; offsets seen; how long alerts typically last)

---

## 7. OpenFEMA disaster declarations (`openfema`)

Request: `https://www.fema.gov/api/open/v2/DisasterDeclarationsSummaries?$filter=declarationDate ge '2024-01-01T00:00:00.000z' and declarationDate lt '2024-04-01T00:00:00.000z'&$top=1000&$skip=0`

**1. Fixture.** `openfema_01.json` (one quarter).

**2. Schema** [doc, confirm]: `id` (uuid), `disasterNumber`, `declarationDate`, `declarationType` (DR major disaster, EM emergency, FM fire management), `declarationTitle`, `incidentType`, `state`, `fipsStateCode`, `fipsCountyCode`, `designatedArea`, `incidentBeginDate`, `incidentEndDate` (null while ongoing), `ihProgramDeclared`, `iaProgramDeclared`, `paProgramDeclared`, `hmProgramDeclared` (booleans), `lastRefresh`. Response is wrapped: `{metadata, DisasterDeclarationsSummaries: [...]}`.

**3. Time semantics.** ISO strings at midnight UTC (dates, not instants). Three clocks: incident begin (event), declaration (when it became official, days after the event), `lastRefresh` (revision).

**4. Geography.** State and county by FIPS; "Statewide" and tribal areas exist. No coordinates.

**5. Update semantics.** Declarations are amended and programs added later; new rows for added counties. One `disasterNumber` produces many rows (one per designated area).

**6. Limits and licence.** `$top` default 1,000, maximum 10,000; `$skip` paging; no key. Count disasters by `disasterNumber`, not by rows. Declarations are administrative: a proxy for impact, not a physical measure.

**7. Plot.** `docs/figures/openfema.png`: county rows by hazard.

<!-- observed:openfema:start -->
*Not generated yet: run `prometheus fixture --source openfema && prometheus recon all`.*
<!-- observed:openfema:end -->

**Your findings.** (rows per disaster number; days from incident begin to declaration; incident types you will map)

---

## 8. ReliefWeb disasters (`reliefweb`)

Request: `POST https://api.reliefweb.int/v2/disasters?appname=<yours>` with a JSON body (`limit`, `offset`, `fields.include`, `filter` on `date.event`, `sort`).

**1. Fixture.** `reliefweb_01.json` (needs an approved appname).

**2. Schema** [doc, confirm nested shapes]: `data[]` of `{id, fields}`; fields: `name`, `status` (alert / current / past), `glide`, `date` (`event`, `created`, `changed`), `primary_country` (`iso3`, `name`), `primary_type.name`, `type[].name`, `country[]` (`iso3`, `name`). Response also has `totalCount` and `count`.

**3. Time semantics.** ISO 8601 with offset. `date.event` is when it happened; `created` when the record was made; `changed` the last edit.

**4. Geography.** Country only. Join on ISO3 (GDACS and FEMA also carry ISO3; GDELT uses FIPS: see pitfalls).

**5. Update semantics.** Records are curated and edited; status moves alert, then current, then past. Upsert on id.

**6. Limits and licence.** An **approved appname** is mandatory (v1 retired); free. Up to 1,000 records per request; check the terms page for call limits [confirm]. Content may carry the rights of the original publishers: keep structured fields only and attribute ReliefWeb / UN OCHA.

**7. Plot.** `docs/figures/reliefweb.png`: records by hazard.

<!-- observed:reliefweb:start -->
*Not generated yet: needs RELIEFWEB_APPNAME, then `prometheus fixture --source reliefweb && prometheus recon all`.*
<!-- observed:reliefweb:end -->

**Your findings.** (do nested fields arrive as the parser expects; share without GLIDE; types you will map)

---

## 9. Open-Meteo historical archive (`open_meteo`)

Request: `https://archive-api.open-meteo.com/v1/archive?latitude=35.68&longitude=139.69&start_date=2024-01-01&end_date=2024-01-07&hourly=temperature_2m,precipitation,wind_speed_10m,wind_gusts_10m,pressure_msl&timezone=GMT`

**1. Fixture.** `open_meteo_01..03.json` (Colombo, Tokyo, Istanbul).

**2. Schema** [guide, doc]: top level `latitude`, `longitude` (the **grid cell actually used**), `elevation`, `hourly_units` and `hourly` (parallel arrays: `time` plus one array per variable). Units default to °C, mm, km/h, hPa; **a unit parameter changes numbers silently**, so the connector verifies `hourly_units` and aborts on a mismatch. Nulls occur.

**3. Time semantics.** Requested in GMT; ISO strings without offset. Hourly steps; values are for the hour (precipitation is a sum over the preceding hour [confirm]).

**4. Geography.** Reanalysis interpolated to the grid cell nearest the requested point: **not a station reading**. Compare `requested` and `grid` coordinates in the observed block.

**5. Update semantics.** Historical reanalysis is stable, but the most recent days are not yet available and recent data may be reprocessed [confirm the lag]. Keep `end_date` a few days in the past.

**6. Limits and licence.** Free tier is non-commercial with request limits that change: read the terms page and cite it. Keep the number of coordinates small (20 in `study.py`). Preserve nulls; never convert to zero.

**7. Plot.** `docs/figures/open_meteo.png`: temperature and precipitation for the first location.

<!-- observed:open_meteo:start -->
*Not generated yet: run `prometheus fixture --source open_meteo && prometheus recon all`.*
<!-- observed:open_meteo:end -->

**Your findings.** (null rate; requested vs grid distance; the latest date the archive actually serves)

---

## 10. GDELT 2.0 Events (`gdelt`)

Request: `http://data.gdeltproject.org/gdeltv2/20240101000000.export.CSV.zip` (discover files from `lastupdate.txt` / `masterfilelist.txt`).

**1. Fixture.** `gdelt_01..04.zip` (four 15-minute files from one day, every 6 hours).

**2. Schema** [guide]: zipped, **tab-separated, no header, 61 columns** (the connector aborts loudly if the first line does not have 61). Kept: `GLOBALEVENTID`, `SQLDATE` (YYYYMMDD), `EventCode`, `EventBaseCode`, `EventRootCode`, `QuadClass` (1 verbal cooperation, 2 material cooperation, 3 verbal conflict, 4 material conflict), `GoldsteinScale` (-10 to +10), `NumMentions`, `NumSources`, `NumArticles`, `AvgTone`, `ActionGeo_CountryCode`, `ActionGeo_Lat`, `ActionGeo_Long`, `DATEADDED` (YYYYMMDDHHMMSS), `SOURCEURL`. All kept as strings; cast in Chapter 6. Column order lives once, in `gdelt.py` (`GDELT_COLUMNS`).

**3. Time semantics.** Two clocks: `SQLDATE` is the day GDELT attributes the event to; `DATEADDED` is when GDELT recorded it. A report published days later can carry an earlier `SQLDATE`. **Decision (ADR 0001): `DATEADDED` is the knowledge clock**, because a monitoring system can only use what it could have known.

**4. Geography.** Point coordinates from geocoding, often missing or wrong; `ActionGeo_CountryCode` is **FIPS 10-4, not ISO** (Sri Lanka is `CE`, Myanmar `BM`, Russia `RS`).

**5. Update semantics.** Append-only per 15-minute file; the same real-world event can appear as several records (different articles). A 404 for one slot happens: skip and log.

**6. Limits and licence.** No key. Volume is large: about 96 files per day; measure your fixture size and multiply (the study plans about 15,000 hourly-sampled files). Coverage grows over time and varies by country and language, so a rising count may be a rising GDELT: normalise by total daily records in Chapter 8. Cite the GDELT Project. Events only: no GKG, no DOC API.

**7. Plot.** `docs/figures/gdelt.png`: events per sampled file by QuadClass.

<!-- observed:gdelt:start -->
*Not generated yet: run `prometheus fixture --source gdelt && prometheus recon all`.*
<!-- observed:gdelt:end -->

**Your findings.** (rows per file; share with missing coordinates; the measured gap between the two clocks; MB per file for your download-size estimate)

---

## 11. Known pitfalls (assignment 3: at least six; here 16)

1. **Longitude first.** USGS, GDACS, EONET and GeoJSON in general are `[lon, lat]`; most humans and some libraries say lat, lon.
2. **Epoch milliseconds, not seconds.** USGS `time` and `updated`.
3. **Revised records.** USGS, GDACS, EONET, OpenFEMA, ReliefWeb change after publication. Same id twice is an update. Upsert; keep the newest revision clock.
4. **Headerless GDELT.** No header row; positions only; layout drift must fail loudly.
5. **FIPS is not ISO.** GDELT country codes are FIPS 10-4; GDACS, OpenFEMA, ReliefWeb use ISO3. Build a crosswalk before joining.
6. **Two clocks per record.** Event time versus knowledge time: GDELT `SQLDATE`/`DATEADDED`, FEMA incident/declaration, ReliefWeb event/created. Join on the knowledge clock for anything predictive.
7. **Same event, many sources.** One quake can appear in USGS, GDACS, EONET, NGDC and ReliefWeb. Link or dedupe across sources before counting, or a quake correlates with itself.
8. **Severity units are not comparable.** GDACS mixes M, km/h and km2; EONET mixes kts, hPa, acres. Never pool magnitudes across units.
9. **Local-time offsets.** NWS timestamps carry offsets; Open-Meteo and GDACS must be requested/treated as UTC.
10. **`acq_time` loses leading zeros.** FIRMS "42" is 00:42.
11. **A detection is not a fire.** FIRMS repeats industrial heat sources and counts overpasses, not fires.
12. **Grid, not station.** Open-Meteo values describe the grid cell, not the point.
13. **Snapshot-only NWS.** No backfill exists; archive from day one or you have none.
14. **Rows are not disasters.** OpenFEMA gives one row per county; count by `disasterNumber`.
15. **Reporting and coverage bias.** GDELT volume grows; FIRMS, FEMA and NWS measure detection or administration as much as hazard; USGS completeness varies by region.
16. **Partial and BCE dates.** NGDC events can lack month/day or lie before year 1.

## 12. Licences and citations (copy into the report's references)

USGS (public domain) · GDACS (credit UN/EC) · NASA EONET and FIRMS (cite NASA) · NOAA NCEI/WDS (CC BY 4.0, cite the database DOI) · NWS and OpenFEMA (US Government open data) · ReliefWeb (UN OCHA; content may carry original publishers' rights) · Open-Meteo (cite; non-commercial free tier) · GDELT Project (cite).

## 13. Checkpoint 2 self-test (answer without looking)

| Question | Answer |
|---|---|
| Time zone and unit of each source? | USGS UTC epoch ms, magnitude varies by `magType`, depth km. GDACS no-zone UTC, severity unit varies. EONET UTC ISO. FIRMS UTC date+HHMM, FRP MW, brightness K. NGDC partial UTC date parts. NWS ISO with offsets, convert. OpenFEMA midnight UTC dates. ReliefWeb ISO with offset. Open-Meteo GMT hourly, °C/mm/km/h/hPa. GDELT UTC `DATEADDED`, `SQLDATE` day. |
| How do you detect a revised record? | Same `(source, source_event_id)` arrives again with a newer revision clock (`updated`, `datemodified`, `lastRefresh`, `date.changed`) or different content hash; upsert, keep history if the schema versions rows. |
| Which clock for GDELT? | `DATEADDED` as the knowledge clock (ADR 0001); `SQLDATE` kept as the event day. |
| Could a teammate write a connector from this file? | If every **Your findings** line and observed block is filled and each **[confirm]** is resolved, yes. |
