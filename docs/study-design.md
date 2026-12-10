# Study design (Chapter 2.6)

Choosing the data window is a methodological decision, not a convenience. This file records the choices in `ingest/src/prometheus/study.py` and why. Change the code first, then this text.

## Period
**2025-01-01 to 2026-10-01 (exclusive), 21 months.** The guide asks for 12 to 24 months ending a couple of months before today; this ends about ten weeks before 11 December 2026, so USGS, GDACS, FEMA and ReliefWeb revisions have mostly settled. It contains the two largest earthquakes of 2025, which gives you strong case studies. Long enough to see seasonality once, short enough to ingest in a weekend.

## Event families in scope
Earthquakes (USGS, floor M4.5 for cross-source analysis), plus the hazard families the other sources add: tsunami, volcano, wildfire, flood, tropical cyclone, drought, severe storm, landslide (GDACS, EONET, FIRMS, ReliefWeb, OpenFEMA). NGDC is used only for long-record validation (1990 onward), outside the main window. NWS alerts have no history: they start accumulating the day you schedule them, so use them for the live demo, not the evaluation window.

## Spatial design
Cells are fixed in Chapter 6; until then: **country level** for GDELT, GDACS, ReliefWeb and OpenFEMA (ISO3, with a FIPS crosswalk for GDELT), **20 representative coordinates** for weather (`WEATHER_LOCATIONS`, placed near hazard-prone regions rather than as a global grid), and **three modest FIRMS boxes** (Sri Lanka, Myanmar, California) because fire detections are by far the largest hazard dataset.

## GDELT filter and sampling
Root codes **14 protest, 17 coerce, 18 assault, 19 fight** (CAMEO), justified as the unrest categories a disaster could plausibly drive or follow; 18 and 19 are the violent end. Eighteen countries (`GDELT_COUNTRIES_FIPS`) chosen around the case studies and hazard-prone regions. The connector downloads **every 4th 15-minute file** (hourly sampling). That is a deliberate, documented sample: all later GDELT quantities are normalised by total daily records, so the sampling thins counts but does not bias the ratios, as long as the same stride is used throughout.

## Case studies (illustrations, not proof)
1. **Myanmar (Sagaing) earthquake, 2025-03-28, M7.7** - the deadliest quake of 2025 (thousands killed).
2. **Kamchatka offshore earthquake, 2025-07-29, M8.8** - tied for sixth largest ever recorded; tsunami warnings followed.
3. A third from your data: run `prometheus recon candidates --min-mag 7` after ingesting USGS, pick one, verify it against the USGS event page.

State in the report that case studies are qualitative checks chosen after seeing the data and so cannot validate the method.

## Scale (planned requests, from the connectors' `plan()`)
| Source | Requests | Note |
|---|---|---|
| gdelt | about 15,300 | hourly sample; **measure one fixture file and multiply for the download size**; run overnight |
| open_meteo | 420 | 20 locations x 21 monthly chunks |
| firms | 384 | 3 boxes x 5-day chunks; needs MAP_KEY |
| usgs, gdacs, eonet | 22 / 24 / 22 | |
| openfema, reliefweb, ngdc, nws_alerts | 8 / 1 / 3 / 1 | ngdc pages add a few; reliefweb pages follow `totalCount` |
| **total** | **about 16,200** | GDELT is 95% of it |

## Known biases to state in the report
USGS completeness varies by region; GDELT coverage grows and varies by language; FIRMS counts overpasses and persistent heat sources; FEMA and NWS cover the US only and record administrative or warning activity; Open-Meteo is reanalysis on a grid. The design reduces these (magnitude floor, normalisation, country-level joins) but does not remove them.
