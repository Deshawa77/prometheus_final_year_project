"""NASA FIRMS active-fire detections (MODIS/VIIRS). FREE MAP_KEY required (email only):
https://firms.modaps.eosdis.nasa.gov/api/map_key/  ->  set FIRMS_MAP_KEY.

Area API: /api/area/csv/<KEY>/<SOURCE>/<west,south,east,north>/<DAY_RANGE>/<YYYY-MM-DD>
Limit: 5,000 transactions per 10 minutes per key (multi-day requests may count as several).
The official page allows DAY_RANGE 1..10; third-party clients report 5, so we use 5 (DAY_RANGE).
Products: *_SP = standard processing (use for backfill; lags real time), *_NRT = near real time.
Rows are DETECTIONS (satellite thermal anomalies), not fires: aggregate to cell-day counts / FRP
sums in Chapter 6 or the volume will drown everything else. Pick `areas` deliberately: a global
5-day VIIRS pull is very large. The key is kept out of `params`, logs and error messages.
"""
from __future__ import annotations

import csv
import hashlib
import io
import os
from datetime import datetime, timedelta, timezone
from typing import Optional

from .base import ConfigError, Connector, ParseError, RawBatch, Window, event_row, to_float

DAY_RANGE = 5
DEFAULT_AREAS = {"south_asia": "60,5,100,35"}  # west,south,east,north - EDIT for your study region


class FIRMS(Connector):
    source = "firms"
    BASE = "https://firms.modaps.eosdis.nasa.gov/api/area/csv"
    min_interval = 0.5

    def __init__(self, http=None, map_key: Optional[str] = None, product: str = "VIIRS_SNPP_SP",
                 areas: Optional[dict] = None):
        super().__init__(http)
        self._key = map_key or os.environ.get("FIRMS_MAP_KEY")
        self.http.add_secret(self._key)
        self.product, self.areas = product, areas or DEFAULT_AREAS

    def plan(self, window: Window) -> list[dict]:
        return [{"source": self.product, "area": box, "day_range": (c.end - c.start).days,
                 "date": c.start.strftime("%Y-%m-%d"), "_area_name": name}
                for name, box in self.areas.items()
                for c in window.chunks(timedelta(days=DAY_RANGE))]

    def fetch(self, params: dict) -> RawBatch:
        if not self._key:
            raise ConfigError("FIRMS needs a free MAP_KEY: set FIRMS_MAP_KEY")
        url = f"{self.BASE}/{self._key}/{params['source']}/{params['area']}/{params['day_range']}/{params['date']}"
        return self._batch(params, self.http.get(url))

    def rows(self, batch: RawBatch) -> list[dict]:
        text = batch.content.decode("utf-8", "replace")
        if not text.lstrip().lower().startswith("latitude"):
            raise ParseError(f"firms: not a detections CSV; starts with {text[:80]!r}")
        out = []
        for r in csv.DictReader(io.StringIO(text)):
            hhmm = (r.get("acq_time") or "0").zfill(4)
            try:
                ts = datetime.strptime(f"{r['acq_date']} {hhmm}", "%Y-%m-%d %H%M").replace(tzinfo=timezone.utc)
            except (KeyError, ValueError):
                continue
            lat, lon = to_float(r.get("latitude")), to_float(r.get("longitude"))
            uid = hashlib.sha1(f"{batch.params.get('source')}|{lat}|{lon}|{ts.isoformat()}|{r.get('satellite')}".encode()).hexdigest()[:20]
            out.append(event_row(
                source=self.source, source_event_id=uid, hazard="wildfire",
                event_type_raw="thermal_anomaly", ts_event=ts, lat=lat, lon=lon,
                magnitude=to_float(r.get("frp")), magnitude_unit="MW",
                attrs={"satellite": r.get("satellite"), "instrument": r.get("instrument"),
                       "confidence": r.get("confidence"), "daynight": r.get("daynight"),
                       "brightness": r.get("bright_ti4") or r.get("brightness"),
                       "product": batch.params.get("source")}))
        return out
