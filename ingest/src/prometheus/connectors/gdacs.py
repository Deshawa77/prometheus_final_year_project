"""GDACS - Global Disaster Alert and Coordination System (UN/EC). No key.

Endpoint: https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH  (GeoJSON, 100/page).
Hazards: EQ earthquake, TC tropical cyclone, FL flood, VO volcano, DR drought, WF wildfire
(tsunami info arrives inside EQ events). Alert level Green/Orange/Red.

Gotchas (observed in a live payload): long events (droughts, floods) overlap many windows ->
upsert on (eventtype, eventid); `datemodified` is the revision clock; timestamps carry no zone
and are treated as UTC; each alert level is queried SEPARATELY because third-party reports say
combining levels returns only one page of green events. Parameter names `eventlist`, `fromdate`,
`todate`, `alertlevel`, `pagenumber` are taken from the public endpoint + third-party docs:
run `prometheus fixture --source gdacs` once and check the paging behaves (see docs/sources.md).
"""
from __future__ import annotations

from datetime import timedelta
from typing import Optional

from .base import (Connector, ParseError, RawBatch, Window, clean_params, event_row, parse_iso,
                   to_float)
from .hazards import GDACS

PAGE = 100
LEVELS = ("Red", "Orange", "Green")
RANGE_TYPES = {"TC", "FL", "DR", "WF"}      # events with a meaningful end date


class GDACSConnector(Connector):
    source = "gdacs"
    URL = "https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH"
    min_interval = 0.5

    def __init__(self, http=None, chunk_days: int = 90, types: str = "EQ;TC;FL;VO;DR;WF"):
        super().__init__(http)
        self.chunk_days, self.types = chunk_days, types

    def plan(self, window: Window) -> list[dict]:
        return [{"eventlist": self.types, "fromdate": c.start.strftime("%Y-%m-%d"),
                 "todate": c.last_day.strftime("%Y-%m-%d"), "alertlevel": lvl, "pagenumber": 1}
                for c in window.chunks(timedelta(days=self.chunk_days)) for lvl in LEVELS]

    def fetch(self, params: dict) -> RawBatch:
        return self._batch(params, self.http.get(self.URL, params=clean_params(params)))

    def next_params(self, params: dict, batch: RawBatch) -> Optional[dict]:
        n = len(self.json_doc(batch).get("features", []))
        return {**params, "pagenumber": params["pagenumber"] + 1} if n >= PAGE else None

    def rows(self, batch: RawBatch) -> list[dict]:
        doc = self.json_doc(batch)
        if "features" not in doc:
            raise ParseError(f"gdacs: no 'features'; got {list(doc)[:6]}")
        out = []
        for f in doc["features"]:
            p = f.get("properties", {})
            et, coords = p.get("eventtype"), (f.get("geometry") or {}).get("coordinates") or [None, None]
            sev = p.get("severitydata") or {}
            out.append(event_row(
                source=self.source, source_event_id=f"{et}:{p.get('eventid')}",
                hazard=GDACS.get(et, "other"), event_type_raw=et,
                ts_event=parse_iso(p.get("fromdate")),
                ts_end=parse_iso(p.get("todate")) if et in RANGE_TYPES else None,
                ts_updated=parse_iso(p.get("datemodified")),
                lat=to_float(coords[1]), lon=to_float(coords[0]),
                magnitude=to_float(sev.get("severity")), magnitude_unit=sev.get("severityunit") or None,
                alert_level=(p.get("alertlevel") or "").lower() or None,
                iso3=p.get("iso3") or None, place=p.get("name") or p.get("country"),
                attrs={"episodeid": p.get("episodeid"), "alertscore": p.get("alertscore"),
                       "episodealertlevel": p.get("episodealertlevel"), "glide": p.get("glide") or None,
                       "origin": p.get("source"), "iscurrent": p.get("iscurrent"),
                       "severity_text": sev.get("severitytext"),
                       "affected_iso3": [a.get("iso3") for a in p.get("affectedcountries", [])],
                       "report": (p.get("url") or {}).get("report")}))
        return out
