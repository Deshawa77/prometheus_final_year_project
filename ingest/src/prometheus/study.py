"""Chapter 2.6 - the study design as code: ONE place that says what data this project covers.

Every choice here is a methodological decision you must be able to defend in the report;
the reasoning lives in docs/study-design.md. Change a value here, not in a script, then re-run
`prometheus ingest --study --source <name>`.
"""
from __future__ import annotations

# ---- period: 21 months, ending ~10 weeks before today so USGS/GDACS/FEMA revisions have settled
STUDY_START = "2025-01-01"
STUDY_END = "2026-10-01"          # exclusive
# NGDC is year-granular and used only for long-record validation, so it gets decades
WINDOW_OVERRIDES = {"ngdc": ("1990-01-01", "2027-01-01")}

MIN_MAGNITUDE = 4.5               # USGS completeness floor for cross-source analysis (Chapter 2.3)

HAZARDS_IN_SCOPE = ("earthquake", "tsunami", "volcano", "wildfire", "flood",
                    "tropical_cyclone", "drought", "severe_storm", "landslide")

# ---- weather: ~20 representative points, chosen near hazard-prone regions (not a global grid).
WEATHER_LOCATIONS = {
    "colombo": (6.93, 79.85), "mandalay": (21.97, 96.08), "yangon": (16.84, 96.17),
    "tokyo": (35.68, 139.69), "petropavlovsk": (53.04, 158.65), "jakarta": (-6.21, 106.85),
    "manila": (14.60, 120.98), "kathmandu": (27.72, 85.32), "dhaka": (23.81, 90.41),
    "mumbai": (19.08, 72.88), "karachi": (24.86, 67.01), "istanbul": (41.01, 28.98),
    "santiago": (-33.45, -70.67), "lima": (-12.05, -77.04), "mexico_city": (19.43, -99.13),
    "los_angeles": (34.05, -118.24), "miami": (25.76, -80.19), "houston": (29.76, -95.37),
    "wellington": (-41.29, 174.78), "reykjavik": (64.15, -21.94),
}

# ---- FIRMS areas (west,south,east,north). Detections are huge: keep boxes modest.
FIRMS_AREAS = {"sri_lanka": "79.4,5.8,82.0,9.9", "myanmar": "92,9,102,29", "california": "-124.5,32.5,-114,42"}
FIRMS_PRODUCT = "VIIRS_SNPP_SP"   # standard processing for the backfill; switch to *_NRT for live

# ---- GDELT: sample hourly (every 4th 15-minute file) to keep ~2-3 GB, and filter later in Chapter 6
GDELT_STRIDE = 4
GDELT_ROOT_CODES = {"14": "protest", "17": "coerce", "18": "assault", "19": "fight"}   # CAMEO roots
# GDELT ActionGeo_CountryCode is FIPS 10-4, NOT ISO. Crosswalk to ISO3 is a Chapter 6 task.
GDELT_COUNTRIES_FIPS = {"CE": "LKA", "BM": "MMR", "RS": "RUS", "JA": "JPN", "ID": "IDN", "RP": "PHL",
                        "NP": "NPL", "IN": "IND", "BG": "BGD", "PK": "PAK", "TU": "TUR", "CI": "CHL",
                        "PE": "PER", "MX": "MEX", "US": "USA", "NZ": "NZL", "IC": "ISL", "AF": "AFG"}

# ---- case studies (Chapter 2.6): illustrations, never proof. Two are verified against several
# independent sources; choose a third from your own data with `prometheus recon candidates`.
CASE_STUDIES = [
    {"name": "Myanmar (Sagaing) earthquake", "date": "2025-03-28", "magnitude": 7.7, "usgs_verify": True},
    {"name": "Kamchatka offshore earthquake", "date": "2025-07-29", "magnitude": 8.8, "usgs_verify": True},
]

# ---- per-source constructor options used by `prometheus ingest --study`
OPTIONS: dict[str, dict] = {
    "usgs": {"min_magnitude": MIN_MAGNITUDE},
    "open_meteo": {"locations": WEATHER_LOCATIONS},
    "gdelt": {"stride": GDELT_STRIDE},
    "firms": {"areas": FIRMS_AREAS, "product": FIRMS_PRODUCT},
    "nws_alerts": {},          # snapshot only: schedule it, it has no history
}


def window_for(source: str) -> tuple[str, str]:
    return WINDOW_OVERRIDES.get(source, (STUDY_START, STUDY_END))
