"""GDELT 2.0 Events (15-minute export files). No key. Cite the GDELT Project (gdeltproject.org).

Files: http://data.gdeltproject.org/gdeltv2/<YYYYMMDDHHMMSS>.export.CSV.zip, one every 15 min,
tab-separated, NO header, 61 columns. Volume is large: start with a short window, and use
`stride` / `max_files` to thin it. A 404 for one file is "skip and log", not a crash.
Two clocks: SQLDATE (event date, day granularity) vs DATEADDED (when GDELT knew). For a
monitoring system, DATEADDED is the honest one. Rows stay STRINGS; cast in Chapter 6.
"""
from __future__ import annotations

import io
import zipfile
from datetime import timedelta
from typing import Optional

from .base import Connector, ParseError, RawBatch, Window

GDELT_COLUMNS = (
    "GLOBALEVENTID SQLDATE MonthYear Year FractionDate "
    "Actor1Code Actor1Name Actor1CountryCode Actor1KnownGroupCode Actor1EthnicCode "
    "Actor1Religion1Code Actor1Religion2Code Actor1Type1Code Actor1Type2Code Actor1Type3Code "
    "Actor2Code Actor2Name Actor2CountryCode Actor2KnownGroupCode Actor2EthnicCode "
    "Actor2Religion1Code Actor2Religion2Code Actor2Type1Code Actor2Type2Code Actor2Type3Code "
    "IsRootEvent EventCode EventBaseCode EventRootCode QuadClass GoldsteinScale "
    "NumMentions NumSources NumArticles AvgTone "
    "Actor1Geo_Type Actor1Geo_FullName Actor1Geo_CountryCode Actor1Geo_ADM1Code Actor1Geo_ADM2Code "
    "Actor1Geo_Lat Actor1Geo_Long Actor1Geo_FeatureID "
    "Actor2Geo_Type Actor2Geo_FullName Actor2Geo_CountryCode Actor2Geo_ADM1Code Actor2Geo_ADM2Code "
    "Actor2Geo_Lat Actor2Geo_Long Actor2Geo_FeatureID "
    "ActionGeo_Type ActionGeo_FullName ActionGeo_CountryCode ActionGeo_ADM1Code ActionGeo_ADM2Code "
    "ActionGeo_Lat ActionGeo_Long ActionGeo_FeatureID DATEADDED SOURCEURL"
).split()
assert len(GDELT_COLUMNS) == 61

KEEP = ("GLOBALEVENTID", "SQLDATE", "EventCode", "EventBaseCode", "EventRootCode", "QuadClass",
        "GoldsteinScale", "NumMentions", "NumSources", "NumArticles", "AvgTone",
        "ActionGeo_CountryCode", "ActionGeo_Lat", "ActionGeo_Long", "DATEADDED", "SOURCEURL")
_IDX = {c: GDELT_COLUMNS.index(c) for c in KEEP}


class GDELT(Connector):
    source = "gdelt"
    kind = "gdelt"
    BASE = "http://data.gdeltproject.org/gdeltv2"
    skip_statuses = (404,)
    min_interval = 0.2

    def __init__(self, http=None, stride: int = 1, max_files: Optional[int] = None):
        super().__init__(http)
        self.stride, self.max_files = max(1, stride), max_files
        self.stats = {"lines": 0, "malformed": 0}

    def plan(self, window: Window) -> list[dict]:
        t = window.start.replace(minute=window.start.minute // 15 * 15, second=0, microsecond=0)
        if t < window.start:
            t += timedelta(minutes=15)
        stamps = []
        while t < window.end:
            stamps.append({"stamp": t.strftime("%Y%m%d%H%M%S")})
            t += timedelta(minutes=15)
        stamps = stamps[::self.stride]
        return stamps[:self.max_files] if self.max_files else stamps

    def fetch(self, params: dict) -> RawBatch:
        url = f"{self.BASE}/{params['stamp']}.export.CSV.zip"
        return self._batch(params, self.http.get(url, allow_status=self.skip_statuses))

    def rows(self, batch: RawBatch) -> list[dict]:
        if batch.status in self.skip_statuses:
            return []
        try:
            with zipfile.ZipFile(io.BytesIO(batch.content)) as z:
                text = z.read(z.namelist()[0]).decode("utf-8", "replace")
        except (zipfile.BadZipFile, IndexError, KeyError, EOFError) as e:
            raise ParseError(f"gdelt {batch.params.get('stamp')}: bad zip ({e})") from e
        out, self.stats = [], {"lines": 0, "malformed": 0}
        for i, line in enumerate(text.splitlines()):
            if not line:
                continue
            f = line.split("\t")
            self.stats["lines"] += 1
            if len(f) != len(GDELT_COLUMNS):
                if i == 0:  # layout drift: fail loudly rather than mis-assign columns
                    raise ParseError(f"gdelt: expected {len(GDELT_COLUMNS)} columns, got {len(f)}")
                self.stats["malformed"] += 1
                continue
            row = {c: f[_IDX[c]] for c in KEEP}
            row["_file_stamp"] = batch.params.get("stamp")
            out.append(row)
        return out
