"""Offline tests: no network, no Polars, no database. Run with pytest, or simply:
    python ingest/tests/connectors/test_connectors.py
"""
import hashlib
import io
import json
import pathlib
import sys
import tempfile
import zipfile
from datetime import datetime, timezone

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))                              # sample_payloads
sys.path.insert(0, str(HERE.parents[1] / "src"))           # prometheus package

import sample_payloads as S                                 # noqa: E402
from prometheus.connectors import (ConfigError, FatalHTTP, Http, ParseError, Retryable,  # noqa: E402
                                   Window, get_connector, ingest, land, ledger_recorder, REGISTRY)
from prometheus.connectors.base import RawBatch, EVENT_COLUMNS, OBS_COLUMNS  # noqa: E402

UTC = timezone.utc


# ------------------------------------------------------------------ fakes
class Resp:
    def __init__(self, status=200, content=b"", headers=None):
        self.status_code, self.content, self.headers = status, content, headers or {}


def J(obj, status=200):
    return Resp(status, json.dumps(obj).encode(), {"content-type": "application/json"})


class FakeClient:
    """Plays back queued responses/exceptions and records every call."""
    def __init__(self, *responses):
        self.queue, self.calls = list(responses), []

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        item = self.queue.pop(0) if len(self.queue) > 1 else self.queue[0]
        if isinstance(item, BaseException):
            raise item
        return item


def conn(name, *responses, **kw):
    http = Http(FakeClient(*responses), sleep=lambda s: None, rand=lambda: 1.0)
    return get_connector(name, http=http, **kw), http


W = Window.from_dates("2024-01-01", "2024-04-01")  # 91 days


def batch(c, content, **params):
    return RawBatch(c.source, params, datetime.now(UTC), 200, content, "")


def check_event_shape(rows):
    assert rows and all(tuple(r) == EVENT_COLUMNS for r in rows)
    for r in rows:
        json.loads(r["attrs"])                              # attrs always valid JSON
        for k in ("ts_event", "ts_end", "ts_known", "ts_updated"):
            assert r[k] is None or r[k].tzinfo is not None   # never naive datetimes


# ------------------------------------------------------------------ HTTP layer
def test_429_then_200_retries_once():
    http = Http(FakeClient(Resp(429, b"slow", {"Retry-After": "3"}), Resp(200, b"ok")), sleep=(slept := []).append)
    assert http.get("https://x").content == b"ok"
    assert len(http._client.calls) == 2 and slept == [3.0]


def test_backoff_grows_and_gives_up():
    http = Http(FakeClient(Resp(503)), max_attempts=4, sleep=(slept := []).append, rand=lambda: 1.0)
    try:
        http.get("https://x")
        raise AssertionError("should raise")
    except Retryable:
        pass
    assert slept == [1.0, 2.0, 4.0] and http.calls == 4


def test_transport_error_is_retried_but_404_is_fatal():
    http = Http(FakeClient(ConnectionError("boom"), Resp(404, b"nope")), sleep=lambda s: None)
    try:
        http.get("https://x")
        raise AssertionError("should raise")
    except FatalHTTP as e:
        assert e.status == 404 and http.calls == 2


def test_allow_status_returns_instead_of_raising():
    http = Http(FakeClient(Resp(404)), sleep=lambda s: None)
    assert http.get("https://x", allow_status=(404,)).status_code == 404


def test_secrets_are_scrubbed_from_errors():
    http = Http(FakeClient(Resp(403, b"bad key SECRET123")), secrets=("SECRET123",), sleep=lambda s: None)
    try:
        http.get("https://host/api/SECRET123/x")
    except FatalHTTP as e:
        assert "SECRET123" not in str(e) and "***" in str(e)


# ------------------------------------------------------------------ landing zone
def test_land_is_content_addressed_atomic_and_idempotent():
    with tempfile.TemporaryDirectory() as d:
        b = RawBatch("usgs", {}, datetime(2024, 1, 2, tzinfo=UTC), 200, b"hello", "")
        p1, sha = land(b, d)
        p2, _ = land(b, d)
        assert p1 == p2 and sha == hashlib.sha256(b"hello").hexdigest()
        assert pathlib.Path(p1).read_bytes() == b"hello"
        assert not list(pathlib.Path(d).rglob("*.tmp"))


# ------------------------------------------------------------------ plan() is pure and bounded
def test_plans():
    assert len(get_connector("usgs").plan(W)) == 4                       # 30-day chunks over 91 days
    om = get_connector("open_meteo", locations={"a": (1, 2), "b": (3, 4)}).plan(W)
    assert len(om) == 2 * 3 and om[0]["end_date"] == "2024-01-31" and om[0]["timezone"] == "GMT"
    assert om[-1]["end_date"] == "2024-03-31"                            # half-open window
    gd = get_connector("gdelt").plan(Window.from_dates("2024-01-01", "2024-01-02"))
    assert len(gd) == 96 and gd[0]["stamp"] == "20240101000000"
    assert len(get_connector("gdelt", stride=4, max_files=10).plan(W)) == 10
    assert len(get_connector("gdacs").plan(W)) == 2 * 3                  # 2 chunks x 3 alert levels
    assert len(get_connector("firms").plan(W)) == 19                     # 91 days / 5-day chunks, 1 area
    assert get_connector("firms").plan(W)[-1]["day_range"] == 1
    assert get_connector("openfema").plan(W)[0]["$filter"].startswith("declarationDate ge '2024-01-01T00:00:00.000z'")
    assert get_connector("ngdc").plan(W)[0]["minYear"] == 2024 and len(get_connector("ngdc").plan(W)) == 3
    assert get_connector("nws_alerts", areas=("CA", "FL")).plan(W)[1]["area"] == "FL"


def test_registry_is_complete():
    assert len(REGISTRY) == 10
    for name in REGISTRY:
        get_connector(name)                                              # every connector constructs


# ------------------------------------------------------------------ parse() per source
def test_usgs_rows_and_pagination():
    c, _ = conn("usgs")
    rows = c.rows(batch(c, json.dumps(S.USGS_SAMPLE).encode()))
    check_event_shape(rows)
    q, blast = rows
    assert (q["lon"], q["lat"], q["depth_km"]) == (139.7, 35.6, 12.5)    # lon first!
    assert q["ts_event"] == datetime(2024, 1, 1, tzinfo=UTC) and q["hazard"] == "earthquake"
    assert blast["hazard"] == "other" and blast["event_type_raw"] == "quarry blast"
    full = {"limit": 2, "offset": 1}
    assert c.next_params(full, batch(c, json.dumps(S.USGS_SAMPLE).encode()))["offset"] == 3
    assert c.next_params({"limit": 5, "offset": 1}, batch(c, json.dumps(S.USGS_SAMPLE).encode())) is None


def test_open_meteo_rows_units_and_nulls():
    c, _ = conn("open_meteo")
    p = {"latitude": 35.68, "longitude": 139.69, "hourly": "temperature_2m,precipitation", "_name": "tokyo"}
    rows = c.rows(batch(c, json.dumps(S.OPEN_METEO_SAMPLE).encode(), **p))
    assert len(rows) == 4 and all(tuple(r) == OBS_COLUMNS for r in rows)
    t = [r for r in rows if r["series"] == "temperature_2m"]
    assert t[1]["value"] is None and t[0]["unit"] == "°C" and t[0]["ts_utc"].tzinfo is not None
    bad = json.loads(json.dumps(S.OPEN_METEO_SAMPLE)); bad["hourly_units"]["temperature_2m"] = "°F"
    try:
        c.rows(batch(c, json.dumps(bad).encode(), **p))
        raise AssertionError("unit change must fail loudly")
    except ParseError:
        pass


def test_gdelt_rows_and_failure_modes():
    c, _ = conn("gdelt")
    rows = c.rows(batch(c, S.gdelt_zip(), stamp="20240101001500"))
    assert len(rows) == 2 and rows[0]["EventRootCode"] == "14" and rows[0]["ActionGeo_Lat"] == "35.6"
    assert rows[0]["DATEADDED"] == "20240101001500" and set(rows[0]) >= {"SOURCEURL", "_file_stamp"}
    for bad in (S.gdelt_zip(n_cols=58), S.gdelt_zip()[:50], b"<html>error</html>"):
        try:
            c.rows(batch(c, bad, stamp="x"))
            raise AssertionError("expected ParseError")
        except ParseError:
            pass


def test_eonet_rows():
    c, _ = conn("eonet")
    rows = c.rows(batch(c, json.dumps(S.EONET_SAMPLE).encode()))
    check_event_shape(rows)
    storm, fire = rows
    assert storm["hazard"] == "severe_storm" and storm["magnitude"] == 60.0 and storm["magnitude_unit"] == "kts"
    assert storm["ts_event"] == datetime(2024, 1, 1, tzinfo=UTC)         # geometries sorted by date
    assert json.loads(storm["attrs"])["n_geometries"] == 2 and storm["ts_end"] is not None
    assert fire["hazard"] == "wildfire" and fire["lat"] == 38.4 and fire["ts_end"] is None   # open event


def test_gdacs_rows_and_paging():
    c, _ = conn("gdacs")
    raw = json.dumps(S.GDACS_SAMPLE).encode()
    rows = c.rows(batch(c, raw))
    check_event_shape(rows)
    dr, tc, eq = rows
    assert [r["hazard"] for r in rows] == ["drought", "tropical_cyclone", "earthquake"]
    assert dr["source_event_id"] == "DR:1023877" and dr["ts_end"] is not None and eq["ts_end"] is None
    assert eq["magnitude"] == 7.0 and eq["magnitude_unit"] == "M" and tc["alert_level"] == "red"
    assert c.next_params({"pagenumber": 1}, batch(c, raw)) is None       # < 100 features


def test_reliefweb_requires_appname_and_parses():
    c, http = conn("reliefweb")
    c.appname = None
    try:
        c.fetch(c.plan(W)[0]); raise AssertionError("needs appname")
    except ConfigError:
        pass
    c2, http2 = conn("reliefweb", J(S.RELIEFWEB_SAMPLE), appname="my-app-xyz")
    b = c2.fetch(c2.plan(W)[0])
    assert "my-app-xyz" not in json.dumps(b.params)                      # secret never persisted
    method, url, kw = http2._client.calls[0]
    assert method == "POST" and kw["params"] == {"appname": "my-app-xyz"} and kw["json"]["limit"] == 1000
    rows = c2.rows(b)
    check_event_shape(rows)
    assert rows[0]["hazard"] == "flood" and rows[0]["iso3"] == "npl" and rows[1]["hazard"] == "earthquake"
    assert c2.next_params(c2.plan(W)[0], b) is None


def test_openfema_rows():
    c, _ = conn("openfema")
    rows = c.rows(batch(c, json.dumps(S.OPENFEMA_SAMPLE).encode()))
    check_event_shape(rows)
    assert rows[0]["hazard"] == "severe_storm" and rows[0]["iso3"] == "USA" and rows[1]["hazard"] == "tropical_cyclone"
    assert rows[0]["ts_known"] > rows[0]["ts_event"] and "Los Angeles" in rows[0]["place"]
    assert c.next_params({"$top": 2, "$skip": 0}, batch(c, json.dumps(S.OPENFEMA_SAMPLE).encode()))["$skip"] == 2


def test_nws_rows_and_contact_check():
    c, _ = conn("nws_alerts", J(S.NWS_SAMPLE))
    try:
        c.fetch({"status": "actual"}); raise AssertionError("placeholder UA must be rejected")
    except ConfigError:
        pass
    c.http.user_agent = "(example-lab.dev, me@example-lab.dev)"
    rows = c.rows(c.fetch({"status": "actual"}))
    check_event_shape(rows)
    tor, flood = rows
    assert tor["hazard"] == "tornado" and (tor["lat"], tor["lon"]) == (35.4, -96.6) and tor["alert_level"] == "extreme"
    assert tor["ts_event"] == datetime(2024, 5, 7, 1, 5, tzinfo=UTC)     # -05:00 converted to UTC
    assert flood["hazard"] == "flood" and flood["lat"] is None


def test_firms_rows_and_key_hygiene():
    c, http = conn("firms", Resp(200, S.FIRMS_SAMPLE.encode()), map_key="KEY999")
    p = c.plan(Window.from_dates("2024-01-01", "2024-01-03"))[0]
    b = c.fetch(p)
    assert "KEY999" not in json.dumps(b.params) and "KEY999" in http._client.calls[0][1]
    rows = c.rows(b)
    check_event_shape(rows)
    assert rows[0]["ts_event"] == datetime(2024, 1, 1, 0, 42, tzinfo=UTC) and rows[0]["magnitude"] == 4.5
    assert rows[0]["source_event_id"] != rows[1]["source_event_id"] and rows[0]["hazard"] == "wildfire"
    try:
        c.rows(batch(c, b"Invalid MAP_KEY.", source="x")); raise AssertionError("error page must fail")
    except ParseError:
        pass
    assert c.rows(batch(c, S.FIRMS_SAMPLE.split("\n")[0].encode() + b"\n", source="x")) == []   # header only = no detections


def test_ngdc_rows_and_paging():
    c, _ = conn("ngdc")
    p = {"_entity": "tsunamis/events", "page": 1, "itemsPerPage": 2}
    b = batch(c, json.dumps(S.NGDC_TSUNAMI).encode(), **p)
    rows = c.rows(b)
    check_event_shape(rows)
    assert rows[0]["hazard"] == "tsunami" and rows[0]["magnitude"] == 9.1 and rows[0]["ts_event"].year == 2011
    assert rows[1]["ts_event"] is None                                    # BCE year survives as None
    assert json.loads(rows[1]["attrs"])["year"] == -479
    assert c.next_params(p, b)["page"] == 2
    v = c.rows(batch(c, json.dumps(S.NGDC_VOLCANO).encode(), _entity="volcanoes", page=1, itemsPerPage=200))
    assert v[0]["hazard"] == "volcano" and v[0]["magnitude_unit"] == "VEI"


# ------------------------------------------------------------------ end-to-end ingest loop
def test_ingest_paginates_lands_records_and_survives_failures():
    page1 = json.loads(json.dumps(S.USGS_SAMPLE))
    c, http = conn("usgs", J(page1), J({"features": []}))
    c.limit = 2
    plan = c.plan(Window.from_dates("2024-01-01", "2024-01-15"))
    plan[0]["limit"] = 2
    c.plan = lambda w: plan                                               # one chunk, page size 2
    with tempfile.TemporaryDirectory() as d:
        res = list(ingest(c, Window.from_dates("2024-01-01", "2024-01-15"), d, ledger_recorder(d)))
        assert len(res) == 2 and [r.params["offset"] for r in res] == [1, 3]
        assert len(res[0].rows) == 2 and res[1].rows == [] and all(not r.error for r in res)
        ledger = [json.loads(x) for x in pathlib.Path(d, "raw", "_ledger.jsonl").read_text().splitlines()]
        assert [e["id"] for e in ledger] == [1, 2]
        for e in ledger:                                                  # rehash: sha must match file bytes
            assert hashlib.sha256(pathlib.Path(e["storage_uri"]).read_bytes()).hexdigest() == e["payload_sha256"]


def test_gdelt_ingest_skips_404_and_records_truncated_zip_without_crashing():
    good, bad = Resp(200, S.gdelt_zip()), Resp(200, S.gdelt_zip()[:40])
    http = Http(FakeClient(good, Resp(404), bad), sleep=lambda s: None)
    c = get_connector("gdelt", http=http)
    with tempfile.TemporaryDirectory() as d:
        win = Window(datetime(2024, 1, 1, tzinfo=UTC), datetime(2024, 1, 1, 0, 45, tzinfo=UTC))
        res = list(ingest(c, win, d))
        assert [bool(r.error) for r in res] == [False, False, True]
        assert res[1].skipped and res[2].uri is not None                  # bytes landed even though parse failed
        assert len(res[0].rows) == 2


def test_rerun_is_idempotent_on_disk():
    with tempfile.TemporaryDirectory() as d:
        for _ in range(2):
            c, _ = conn("usgs", J(S.USGS_SAMPLE))
            list(ingest(c, Window.from_dates("2024-01-01", "2024-01-10"), d))
        files = [p for p in pathlib.Path(d, "raw", "usgs").rglob("*") if p.is_file()]
        assert len(files) == 1                                            # identical bytes -> one file


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn(); print("PASS", name)
            except Exception as e:  # noqa: BLE001
                failed += 1; print("FAIL", name, "->", type(e).__name__, e)
    raise SystemExit(1 if failed else 0)
