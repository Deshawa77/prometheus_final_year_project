"""ReliefWeb (UN OCHA) - disaster records. FREE but needs an APPROVED appname.

Request one (free, reviewed by email): https://apidoc.reliefweb.int/  ->  set RELIEFWEB_APPNAME.
Since 1 Nov 2025 unapproved appnames are rejected; v1 is deprecated, this uses v2.
Records are curated disaster *events* (name, GLIDE, status alert/current/past, types, countries)
with no coordinates: use `iso3` (country grain) for joins. Content may belong to original sources;
respect their rights when reusing text (we keep only structured fields).
Field names follow apidoc.reliefweb.int/read/resources/disasters; verify with `prometheus fixture`.
"""
from __future__ import annotations

import os
from typing import Optional

from .base import (ConfigError, Connector, ParseError, RawBatch, Window, event_row, iso_z,
                   parse_iso)
from .hazards import classify_text

LIMIT = 1000
FIELDS = ["name", "status", "glide", "date.event", "date.created", "date.changed",
          "primary_country.iso3", "primary_country.name", "primary_type.name",
          "type.name", "country.iso3", "country.name"]


class ReliefWeb(Connector):
    source = "reliefweb"
    URL = "https://api.reliefweb.int/v2/disasters"
    min_interval = 1.0

    def __init__(self, http=None, appname: Optional[str] = None):
        super().__init__(http)
        self.appname = appname or os.environ.get("RELIEFWEB_APPNAME")
        self.http.add_secret(self.appname)

    def plan(self, window: Window) -> list[dict]:
        body = {"limit": LIMIT, "offset": 0, "fields": {"include": FIELDS},
                "filter": {"field": "date.event", "value": {
                    "from": iso_z(window.start, "%Y-%m-%dT%H:%M:%S+00:00"),
                    "to": iso_z(window.last_day, "%Y-%m-%dT%H:%M:%S+00:00")}},
                "sort": ["date.event:asc"]}
        return [{"body": body}]

    def fetch(self, params: dict) -> RawBatch:
        if not self.appname:
            raise ConfigError("ReliefWeb needs an approved appname: set RELIEFWEB_APPNAME")
        r = self.http.request("POST", self.URL, params={"appname": self.appname},
                              json_body=params["body"])
        return self._batch(params, r)

    def next_params(self, params: dict, batch: RawBatch) -> Optional[dict]:
        doc = self.json_doc(batch)
        body = params["body"]
        got, total = body["offset"] + doc.get("count", len(doc.get("data", []))), doc.get("totalCount", 0)
        return {"body": {**body, "offset": got}} if got < total else None

    def rows(self, batch: RawBatch) -> list[dict]:
        doc = self.json_doc(batch)
        if "data" not in doc:
            raise ParseError(f"reliefweb: no 'data'; got {list(doc)[:6]} (appname rejected?)")
        out = []
        for item in doc["data"]:
            f = item.get("fields", {})
            pc, pt = f.get("primary_country") or {}, f.get("primary_type") or {}
            date = f.get("date") or {}
            types = [t.get("name") for t in f.get("type", [])]
            out.append(event_row(
                source=self.source, source_event_id=str(item["id"]),
                hazard=classify_text(pt.get("name"), *types), event_type_raw=pt.get("name"),
                ts_event=parse_iso(date.get("event")), ts_known=parse_iso(date.get("created")),
                ts_updated=parse_iso(date.get("changed")), iso3=pc.get("iso3"),
                place=f.get("name"),
                attrs={"status": f.get("status"), "glide": f.get("glide"), "types": types,
                       "countries": [c.get("iso3") for c in f.get("country", [])]}))
        return out
