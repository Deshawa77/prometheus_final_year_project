"""USGS earthquake catalogue (FDSN event web service). No key. Public domain.

Docs: https://earthquake.usgs.gov/fdsnws/event/1/
Time semantics: `time` / `updated` are epoch milliseconds UTC. Coordinates are
[lon, lat, depth_km]. Events are REVISED after publication -> upsert on id, newer
`updated` wins. Completeness varies by region: use a magnitude floor (default M4.5).
"""
from __future__ import annotations

from datetime import timedelta
from typing import Optional

from .base import (Connector, RawBatch, Window, clean_params, event_row, from_ms, iso_z,
                   to_float)

MAX_LIMIT = 20_000   # FDSN per-query cap. The guide says to re-verify against the docs page.


class USGS(Connector):
    source = "usgs"
    URL = "https://earthquake.usgs.gov/fdsnws/event/1/query"

    def __init__(self, http=None, min_magnitude: float = 4.5, limit: int = MAX_LIMIT,
                 chunk_days: int = 30, by_updated: bool = False):
        super().__init__(http)
        self.min_magnitude, self.limit = min_magnitude, min(limit, MAX_LIMIT)
        self.chunk_days, self.by_updated = chunk_days, by_updated

    def _base(self) -> dict:
        return {"format": "geojson", "minmagnitude": self.min_magnitude,
                "orderby": "time-asc", "limit": self.limit, "offset": 1}

    def plan(self, window: Window) -> list[dict]:
        if self.by_updated:  # incremental: everything REVISED since the watermark
            return [{**self._base(), "updatedafter": iso_z(window.start)}]
        return [{**self._base(), "starttime": iso_z(c.start), "endtime": iso_z(c.end)}
                for c in window.chunks(timedelta(days=self.chunk_days))]

    def fetch(self, params: dict) -> RawBatch:
        return self._batch(params, self.http.get(self.URL, params=clean_params(params)))

    def next_params(self, params: dict, batch: RawBatch) -> Optional[dict]:
        n = len(self.json_doc(batch).get("features", []))
        return {**params, "offset": params["offset"] + n} if n >= params["limit"] else None

    def rows(self, batch: RawBatch) -> list[dict]:
        doc = self.json_doc(batch)
        if "features" not in doc:
            raise_keys(doc, "features")
        out = []
        for f in doc["features"]:
            p, g = f.get("properties", {}), (f.get("geometry") or {}).get("coordinates") or [None] * 3
            is_quake = p.get("type") == "earthquake"
            out.append(event_row(
                source=self.source, source_event_id=f["id"],
                hazard="earthquake" if is_quake else "other",
                event_type_raw=p.get("type"),
                ts_event=from_ms(p.get("time")), ts_updated=from_ms(p.get("updated")),
                lat=to_float(g[1]), lon=to_float(g[0]), depth_km=to_float(g[2]),
                magnitude=to_float(p.get("mag")), magnitude_unit=p.get("magType"),
                alert_level=p.get("alert"), place=p.get("place"),
                attrs={k: p.get(k) for k in ("status", "sig", "tsunami", "net", "felt", "mmi", "cdi")}))
        return out


def raise_keys(doc, expected: str):
    from .base import ParseError
    keys = list(doc)[:8] if isinstance(doc, dict) else type(doc).__name__
    raise ParseError(f"expected key {expected!r}; got {keys}")
