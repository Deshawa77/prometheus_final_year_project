"""OpenFEMA Disaster Declarations (US). No key, no registration. US public data.

Endpoint: https://www.fema.gov/api/open/v2/DisasterDeclarationsSummaries  (OData: $filter,
$top, $skip, $orderby). Default page 1,000, maximum 10,000 per call. History back to 1953.
One row per declaration x designated area (county). Clocks: incidentBeginDate (event),
declarationDate (when the system knew), lastRefresh (revision). Country is always USA.
Dates in $filter use the OData form 'YYYY-MM-DDT00:00:00.000z' (per OpenFEMA docs examples).
"""
from __future__ import annotations

from datetime import timedelta
from typing import Optional

from .base import (Connector, ParseError, RawBatch, Window, clean_params, event_row, parse_iso)
from .hazards import classify_text

TOP = 1000


class OpenFEMA(Connector):
    source = "openfema"
    URL = "https://www.fema.gov/api/open/v2/DisasterDeclarationsSummaries"
    min_interval = 0.5

    def __init__(self, http=None, chunk_days: int = 91, date_field: str = "declarationDate"):
        super().__init__(http)
        self.chunk_days, self.date_field = chunk_days, date_field  # use "lastRefresh" for incremental

    def plan(self, window: Window) -> list[dict]:
        f = lambda d: d.strftime("%Y-%m-%dT00:00:00.000z")
        return [{"$filter": f"{self.date_field} ge '{f(c.start)}' and {self.date_field} lt '{f(c.end)}'",
                 "$orderby": f"{self.date_field} asc,id asc", "$top": TOP, "$skip": 0}
                for c in window.chunks(timedelta(days=self.chunk_days))]

    def fetch(self, params: dict) -> RawBatch:
        return self._batch(params, self.http.get(self.URL, params=clean_params(params)))

    @staticmethod
    def _records(doc) -> list:
        lists = [v for v in doc.values() if isinstance(v, list)] if isinstance(doc, dict) else []
        if not lists:
            raise ParseError(f"openfema: no record list in response; keys={list(doc)[:6]}")
        return lists[0]

    def next_params(self, params: dict, batch: RawBatch) -> Optional[dict]:
        n = len(self._records(self.json_doc(batch)))
        return {**params, "$skip": params["$skip"] + n} if n >= params["$top"] else None

    def rows(self, batch: RawBatch) -> list[dict]:
        out = []
        for r in self._records(self.json_doc(batch)):
            area = ", ".join(x for x in (r.get("designatedArea"), r.get("state")) if x)
            out.append(event_row(
                source=self.source, source_event_id=r["id"],
                hazard=classify_text(r.get("incidentType")), event_type_raw=r.get("incidentType"),
                ts_event=parse_iso(r.get("incidentBeginDate")) or parse_iso(r.get("declarationDate")),
                ts_end=parse_iso(r.get("incidentEndDate")), ts_known=parse_iso(r.get("declarationDate")),
                ts_updated=parse_iso(r.get("lastRefresh")), iso3="USA", place=area,
                attrs={k: r.get(k) for k in ("disasterNumber", "declarationType", "declarationTitle",
                                             "fipsStateCode", "fipsCountyCode", "ihProgramDeclared",
                                             "iaProgramDeclared", "paProgramDeclared",
                                             "hmProgramDeclared")}))
        return out
