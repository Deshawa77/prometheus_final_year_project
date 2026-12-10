"""Open-Meteo historical weather archive. No key; free tier is non-commercial.

Docs / terms: https://open-meteo.com/en/docs/historical-weather-api  (read the terms page
and cite it, per Chapter 2.4). Values are reanalysis interpolated to the grid cell nearest
the requested point, NOT station readings. Times are requested in GMT. Nulls are preserved.
The connector FAILS LOUDLY if the returned units differ from EXPECTED_UNITS.
"""
from __future__ import annotations

from datetime import timedelta

from .base import (Connector, ParseError, RawBatch, Window, clean_params, obs_row, parse_iso,
                   to_float)

EXPECTED_UNITS = {"temperature_2m": "°C", "precipitation": "mm", "wind_speed_10m": "km/h",
                  "wind_gusts_10m": "km/h", "pressure_msl": "hPa"}

# EXAMPLE points only. Replace with your study-region cell centres (Chapter 2.6): hazard-prone
# places make the weather<->disaster relationships you want to test actually observable.
DEFAULT_LOCATIONS = {
    "colombo": (6.93, 79.85), "tokyo": (35.68, 139.69), "jakarta": (-6.21, 106.85),
    "manila": (14.60, 120.98), "kathmandu": (27.72, 85.32), "istanbul": (41.01, 28.98),
    "santiago": (-33.45, -70.67), "los_angeles": (34.05, -118.24),
}


class OpenMeteo(Connector):
    source = "open_meteo"
    kind = "observations"
    URL = "https://archive-api.open-meteo.com/v1/archive"
    min_interval = 0.5   # be polite; the free tier is rate limited

    def __init__(self, http=None, locations: dict | None = None,
                 variables: tuple[str, ...] = tuple(EXPECTED_UNITS), chunk_days: int = 31):
        super().__init__(http)
        self.locations = locations or DEFAULT_LOCATIONS
        self.variables, self.chunk_days = tuple(variables), chunk_days
        unknown = set(self.variables) - set(EXPECTED_UNITS)
        if unknown:
            raise ValueError(f"add EXPECTED_UNITS entries for {sorted(unknown)}")

    def plan(self, window: Window) -> list[dict]:
        out = []
        for name, (lat, lon) in self.locations.items():
            for c in window.chunks(timedelta(days=self.chunk_days)):
                out.append({"latitude": lat, "longitude": lon,
                            "start_date": c.start.strftime("%Y-%m-%d"),
                            "end_date": c.last_day.strftime("%Y-%m-%d"),
                            "hourly": ",".join(self.variables), "timezone": "GMT", "_name": name})
        return out

    def fetch(self, params: dict) -> RawBatch:
        return self._batch(params, self.http.get(self.URL, params=clean_params(params)))

    def rows(self, batch: RawBatch) -> list[dict]:
        doc = self.json_doc(batch)
        if doc.get("error"):
            raise ParseError(f"open_meteo: API error: {doc.get('reason')}")
        try:
            hourly, units = doc["hourly"], doc["hourly_units"]
            times = hourly["time"]
        except KeyError as e:
            raise ParseError(f"open_meteo: missing key {e}") from e
        p = batch.params
        out = []
        for var in p["hourly"].split(","):
            if units.get(var) != EXPECTED_UNITS[var]:
                raise ParseError(f"open_meteo: unit for {var} is {units.get(var)!r}, "
                                 f"expected {EXPECTED_UNITS[var]!r}")
            vals = hourly.get(var)
            if vals is None or len(vals) != len(times):
                raise ParseError(f"open_meteo: {var} length mismatch")
            for t, v in zip(times, vals):
                out.append(obs_row(source=self.source, series=var, location=p.get("_name"),
                                   lat_req=p["latitude"], lon_req=p["longitude"],
                                   lat_grid=to_float(doc.get("latitude")),
                                   lon_grid=to_float(doc.get("longitude")),
                                   elevation_m=to_float(doc.get("elevation")),
                                   ts_utc=parse_iso(t), value=to_float(v), unit=units[var]))
        return out
