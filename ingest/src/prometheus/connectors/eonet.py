"""NASA EONET v3 - curated natural events (wildfires, storms, volcanoes, floods, ...). No key.

Docs: https://eonet.gsfc.nasa.gov/docs/v3  (NASA says: reference/visualisation metadata, NOT an
official source for precise spatial/temporal data -> say so in your report).
One row per EVENT: ts_event = earliest geometry date, ts_end = `closed`, position = first
geometry; the last position and the number of geometry points go in `attrs` (storms and
fires accumulate points over time, so the same id re-arrives with more geometry: upsert).
Geometry dates are usually 00:00Z unless the source gave a time. Polygon -> vertex-mean centroid.
"""
from __future__ import annotations

from datetime import timedelta

from .base import (Connector, ParseError, RawBatch, Window, clean_params, event_row, parse_iso,
                   to_float)
from .hazards import EONET


def _centroid(geom: dict):
    coords = geom.get("coordinates")
    if geom.get("type") == "Point" and coords:
        return coords[1], coords[0]
    if geom.get("type") == "Polygon" and coords and coords[0]:
        ring = coords[0]
        return sum(p[1] for p in ring) / len(ring), sum(p[0] for p in ring) / len(ring)
    return None, None


class EONETConnector(Connector):
    source = "eonet"
    URL = "https://eonet.gsfc.nasa.gov/api/v3/events"

    def __init__(self, http=None, chunk_days: int = 30, categories: str | None = None):
        super().__init__(http)
        self.chunk_days, self.categories = chunk_days, categories

    def plan(self, window: Window) -> list[dict]:
        out = []
        for c in window.chunks(timedelta(days=self.chunk_days)):
            p = {"status": "all", "start": c.start.strftime("%Y-%m-%d"),
                 "end": c.last_day.strftime("%Y-%m-%d")}
            if self.categories:
                p["category"] = self.categories
            out.append(p)
        return out

    def fetch(self, params: dict) -> RawBatch:
        return self._batch(params, self.http.get(self.URL, params=clean_params(params)))

    def rows(self, batch: RawBatch) -> list[dict]:
        doc = self.json_doc(batch)
        if "events" not in doc:
            raise ParseError(f"eonet: no 'events' key; got {list(doc)[:6]}")
        out = []
        for e in doc["events"]:
            geoms = sorted(e.get("geometry") or [], key=lambda g: g.get("date") or "")
            if not geoms:
                continue
            first, last = geoms[0], geoms[-1]
            lat, lon = _centroid(first)
            lat2, lon2 = _centroid(last)
            cats = [c["id"] for c in e.get("categories", [])]
            mags = [g for g in geoms if g.get("magnitudeValue") is not None]
            peak = max(mags, key=lambda g: g["magnitudeValue"]) if mags else None
            out.append(event_row(
                source=self.source, source_event_id=e["id"],
                hazard=EONET.get(cats[0], "other") if cats else "other",
                event_type_raw=",".join(cats), ts_event=parse_iso(first.get("date")),
                ts_end=parse_iso(e.get("closed")), lat=to_float(lat), lon=to_float(lon),
                magnitude=to_float(peak["magnitudeValue"]) if peak else None,
                magnitude_unit=peak.get("magnitudeUnit") if peak else None, place=e.get("title"),
                attrs={"description": e.get("description"), "n_geometries": len(geoms),
                       "last_date": last.get("date"), "last_lat": lat2, "last_lon": lon2,
                       "sources": [s.get("id") for s in e.get("sources", [])], "link": e.get("link")}))
        return out
