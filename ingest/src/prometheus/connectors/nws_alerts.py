"""US National Weather Service alerts (api.weather.gov). No key; a contact User-Agent is REQUIRED.

IMPORTANT: `/alerts/active` is a SNAPSHOT of what is active right now - there is no history
here. Run this connector on a schedule (every 10-15 min via your job queue) and your own raw
landing zone becomes the archive. Plan() therefore ignores the window's dates. Alerts are
US-only. Set PROMETHEUS_USER_AGENT="(yourdomain.tld, you@yourdomain.tld)" as NWS asks.
Geometry may be null (zone-based alerts); polygons get a vertex-mean centroid (approximate).
"""
from __future__ import annotations

from typing import Optional

from .base import (ConfigError, Connector, ParseError, RawBatch, Window, clean_params, event_row,
                   parse_iso)
from .hazards import classify_text


def _centroid(geom: Optional[dict]):
    if not geom or not geom.get("coordinates"):
        return None, None
    c = geom["coordinates"]
    if geom["type"] == "MultiPolygon":
        c = c[0]
    ring = c[0] if geom["type"] in ("Polygon", "MultiPolygon") else None
    if not ring:
        return None, None
    return sum(p[1] for p in ring) / len(ring), sum(p[0] for p in ring) / len(ring)


class NWSAlerts(Connector):
    source = "nws_alerts"
    URL = "https://api.weather.gov/alerts/active"
    min_interval = 1.0

    def __init__(self, http=None, areas: tuple[str, ...] = (), user_agent: Optional[str] = None):
        super().__init__(http)
        if user_agent:
            self.http.user_agent = user_agent
        self.areas = areas  # e.g. ("CA", "FL"); empty = nationwide

    def plan(self, window: Window) -> list[dict]:
        base = {"status": "actual"}
        return [{**base, "area": a} for a in self.areas] or [base]

    def fetch(self, params: dict) -> RawBatch:
        if "example.org" in self.http.user_agent or "set PROMETHEUS_USER_AGENT" in self.http.user_agent:
            raise ConfigError('NWS requires a contact User-Agent: PROMETHEUS_USER_AGENT="(yourdomain, you@mail)"')
        r = self.http.get(self.URL, params=clean_params(params), headers={"Accept": "application/geo+json"})
        return self._batch(params, r)

    def rows(self, batch: RawBatch) -> list[dict]:
        doc = self.json_doc(batch)
        if "features" not in doc:
            raise ParseError(f"nws: no 'features'; got {list(doc)[:6]}")
        out = []
        for f in doc["features"]:
            p = f.get("properties", {})
            lat, lon = _centroid(f.get("geometry"))
            out.append(event_row(
                source=self.source, source_event_id=p.get("id") or f.get("id"),
                hazard=classify_text(p.get("event")), event_type_raw=p.get("event"),
                ts_event=parse_iso(p.get("onset")) or parse_iso(p.get("effective")) or parse_iso(p.get("sent")),
                ts_end=parse_iso(p.get("ends")) or parse_iso(p.get("expires")),
                ts_known=parse_iso(p.get("sent")), lat=lat, lon=lon, iso3="USA",
                alert_level=(p.get("severity") or "").lower() or None, place=p.get("areaDesc"),
                attrs={"certainty": p.get("certainty"), "urgency": p.get("urgency"),
                       "messageType": p.get("messageType"), "sender": p.get("senderName"),
                       "snapshot_at": batch.fetched_at.isoformat()}))
        return out
