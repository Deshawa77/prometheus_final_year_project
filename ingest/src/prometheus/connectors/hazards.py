"""Canonical hazard vocabulary and source-specific mappings.

Keep this file small and auditable (Chapter 6.5b of the guide): every source code
maps to one canonical `hazard` string; the original code always survives in
`event_type_raw` / `attrs`, so a wrong mapping is a one-line fix, not a re-ingest.
"""
from __future__ import annotations

HAZARDS = (
    "earthquake", "volcano", "tsunami", "wildfire", "flood", "tropical_cyclone",
    "drought", "severe_storm", "tornado", "winter_storm", "heat", "cold",
    "landslide", "fire_weather", "epidemic", "other",
)

# NASA EONET v3 category ids -> canonical
EONET = {
    "drought": "drought", "earthquakes": "earthquake", "floods": "flood",
    "landslides": "landslide", "severeStorms": "severe_storm", "snow": "winter_storm",
    "tempExtremes": "heat", "volcanoes": "volcano", "wildfires": "wildfire",
    # dustHaze, manmade, seaLakeIce, waterColor have no hazard analogue
}

# GDACS event types
GDACS = {
    "EQ": "earthquake", "TC": "tropical_cyclone", "FL": "flood",
    "VO": "volcano", "DR": "drought", "WF": "wildfire",
}

# Ordered substring rules for free-text type names (ReliefWeb, OpenFEMA, NWS).
# First match wins, so put the specific phrases before the general ones.
_TEXT_RULES = (
    ("tsunami", "tsunami"),
    ("tornado", "tornado"),
    ("flash flood", "flood"), ("flood", "flood"), ("dam/levee", "flood"),
    ("storm surge", "flood"), ("coastal storm", "severe_storm"),
    ("hurricane", "tropical_cyclone"), ("typhoon", "tropical_cyclone"),
    ("tropical", "tropical_cyclone"), ("cyclone", "tropical_cyclone"),
    ("earthquake", "earthquake"), ("volcan", "volcano"),
    ("red flag", "fire_weather"), ("fire weather", "fire_weather"),
    ("wild fire", "wildfire"), ("wildfire", "wildfire"), ("forest fire", "wildfire"),
    ("fire", "wildfire"),
    ("drought", "drought"),
    ("land slide", "landslide"), ("landslide", "landslide"),
    ("mud", "landslide"), ("avalanche", "landslide"),
    ("blizzard", "winter_storm"), ("winter", "winter_storm"), ("snow", "winter_storm"),
    ("ice storm", "winter_storm"), ("freez", "cold"),
    ("extreme cold", "cold"), ("cold wave", "cold"), ("wind chill", "cold"),
    ("heat", "heat"),
    ("thunderstorm", "severe_storm"), ("severe", "severe_storm"),
    ("storm", "severe_storm"), ("hail", "severe_storm"), ("wind", "severe_storm"),
    ("epidemic", "epidemic"), ("biological", "epidemic"), ("outbreak", "epidemic"),
)


def classify_text(*texts: str | None) -> str:
    """Map free-text hazard names to the canonical vocabulary ('other' if unknown)."""
    for text in texts:
        if not text:
            continue
        low = text.lower()
        for needle, hazard in _TEXT_RULES:
            if needle in low:
                return hazard
    return "other"
