"""NOAA NCEI/WDS Natural Hazards (NGDC "hazel") - HISTORICAL significant events. No key. CC BY 4.0.

Tsunami events, significant volcanic eruptions, significant earthquakes (back centuries; fine
for validating methods on long records, useless for near-real-time). API:
https://www.ngdc.noaa.gov/hazel/hazard-service/api/v1/{tsunamis/events,volcanoes,earthquakes}
(OpenAPI spec: .../hazel/hazard-service/docs/api.json). Params used: minYear, maxYear, page,
itemsPerPage (max 200), order ('order' is REQUIRED for volcanoes). Year-granular windows.
Date parts can be null for old events; BCE years cannot be datetimes (ts_event = None, year in
attrs). Cite: NCEI/WDS Global Historical Tsunami / Significant Volcanic Eruptions / Significant
Earthquake databases (DOIs in the API docs). The full item is kept in `attrs`; the exact field
names (year, month, day, latitude, longitude, eqMagnitude, vei, ...) are from the spec's
conventions - confirm with `prometheus fixture --source ngdc` before building on them.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from .base import Connector, ParseError, RawBatch, Window, clean_params, event_row, to_float

ENTITIES = {"tsunamis/events": ("tsu", "tsunami", "M"), "volcanoes": ("vol", "volcano", "VEI"),
            "earthquakes": ("eq", "earthquake", "M")}
PAGE = 200


def _ts(item: dict) -> Optional[datetime]:
    y = item.get("year")
    if y is None or not 1 <= int(y) <= 9999:
        return None
    try:
        return datetime(int(y), int(item.get("month") or 1), int(item.get("day") or 1),
                        int(item.get("hour") or 0), int(item.get("minute") or 0),
                        int(item.get("second") or 0), tzinfo=timezone.utc)
    except ValueError:
        return datetime(int(y), 1, 1, tzinfo=timezone.utc)


class NGDC(Connector):
    source = "ngdc"
    BASE = "https://www.ngdc.noaa.gov/hazel/hazard-service/api/v1"
    min_interval = 0.5

    def __init__(self, http=None, entities: tuple[str, ...] = tuple(ENTITIES)):
        super().__init__(http)
        self.entities = entities

    def plan(self, window: Window) -> list[dict]:
        return [{"_entity": e, "minYear": window.start.year, "maxYear": window.last_day.year,
                 "page": 1, "itemsPerPage": PAGE, "order": "year:asc"} for e in self.entities]

    def fetch(self, params: dict) -> RawBatch:
        return self._batch(params, self.http.get(f"{self.BASE}/{params['_entity']}", params=clean_params(params)))

    def _items(self, batch: RawBatch) -> list:
        doc = self.json_doc(batch)
        if not isinstance(doc, dict) or "items" not in doc:
            raise ParseError(f"ngdc: no 'items'; got {list(doc)[:6] if isinstance(doc, dict) else type(doc).__name__}")
        return doc["items"]

    def next_params(self, params: dict, batch: RawBatch) -> Optional[dict]:
        return {**params, "page": params["page"] + 1} if len(self._items(batch)) >= params["itemsPerPage"] else None

    def rows(self, batch: RawBatch) -> list[dict]:
        short, hazard, unit = ENTITIES[batch.params["_entity"]]
        out = []
        for it in self._items(batch):
            mag = it.get("vei") if short == "vol" else it.get("eqMagnitude")
            out.append(event_row(
                source=self.source, source_event_id=f"{short}:{it['id']}", hazard=hazard,
                event_type_raw=batch.params["_entity"], ts_event=_ts(it),
                lat=to_float(it.get("latitude")), lon=to_float(it.get("longitude")),
                magnitude=to_float(mag), magnitude_unit=unit if mag is not None else None,
                place=it.get("locationName") or it.get("name") or it.get("location"),
                attrs=it))
        return out
