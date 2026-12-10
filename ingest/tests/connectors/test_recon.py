"""Offline tests for fixture capture, profiling, plotting and docs merge (Chapter 2 tooling).
Run:  python ingest/tests/connectors/test_recon.py     (needs matplotlib for the plot test)
"""
import hashlib
import json
import pathlib
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "src"))

import sample_payloads as S                                          # noqa: E402
from test_connectors import FakeClient, J, Resp                      # noqa: E402
from prometheus import recon                                         # noqa: E402
from prometheus.connectors import Http                               # noqa: E402
from prometheus.fixtures import capture                              # noqa: E402

OM_HOURLY = "temperature_2m,precipitation,wind_speed_10m,wind_gusts_10m,pressure_msl"
SAMPLES = {   # source -> list of (bytes, params, extension)
    "usgs": [(json.dumps(S.USGS_SAMPLE).encode(), {}, ".json")],
    "open_meteo": [(json.dumps(S.OPEN_METEO_SAMPLE).encode(),
                    {"latitude": 35.68, "longitude": 139.69, "hourly": OM_HOURLY, "_name": "tokyo"}, ".json")],
    "gdelt": [(S.gdelt_zip(), {"stamp": "20240101001500"}, ".zip")],
    "eonet": [(json.dumps(S.EONET_SAMPLE).encode(), {}, ".json")],
    "gdacs": [(json.dumps(S.GDACS_SAMPLE).encode(), {}, ".json")],
    "reliefweb": [(json.dumps(S.RELIEFWEB_SAMPLE).encode(), {}, ".json")],
    "openfema": [(json.dumps(S.OPENFEMA_SAMPLE).encode(), {}, ".json")],
    "nws_alerts": [(json.dumps(S.NWS_SAMPLE).encode(), {}, ".json")],
    "firms": [(S.FIRMS_SAMPLE.encode(), {"source": "VIIRS_SNPP_SP"}, ".csv")],
    "ngdc": [(json.dumps(S.NGDC_TSUNAMI).encode(), {"_entity": "tsunamis/events"}, ".json"),
             (json.dumps(S.NGDC_VOLCANO).encode(), {"_entity": "volcanoes"}, ".json")],
}


def write_fixtures(d):
    for src, items in SAMPLES.items():
        for i, (raw, params, ext) in enumerate(items, 1):
            f = pathlib.Path(d) / f"{src}_{i:02d}{ext}"
            f.write_bytes(raw)
            meta = {"source": src, "file": f.name, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
                    "http_status": 200, "rows": 0, "params": params}
            pathlib.Path(str(f) + ".params.json").write_text(json.dumps(meta))


def test_every_source_profiles_renders_and_plots():
    with tempfile.TemporaryDirectory() as d:
        write_fixtures(d)
        assert set(recon._sources_with_fixtures(d)) == set(SAMPLES)
        for src in SAMPLES:
            batches = recon.fixture_batches(src, d)
            assert len(batches) == len(SAMPLES[src])
            rows = recon.rows_from(src, batches)
            prof = recon.profile(src, rows)
            assert prof["rows"] == len(rows) > 0
            md = recon.render_markdown(src, prof, [b.meta["fixture"] for b in batches])
            assert "Rows:" in md and "Generated" in md
            json.dumps(prof, default=str)                                   # profile must be JSON-serialisable
            png = recon.plot_source(src, rows, str(pathlib.Path(d) / "figs" / f"{src}.png"))
            assert pathlib.Path(png).stat().st_size > 3000, src


def test_profile_facts_are_right():
    with tempfile.TemporaryDirectory() as d:
        write_fixtures(d)
        u = recon.profile("usgs", recon.rows_from("usgs", recon.fixture_batches("usgs", d)))
        assert u["rows"] == 2 and u["hazards"] == {"earthquake": 1, "other": 1}
        assert u["status_values"] == {"reviewed": 1, "automatic": 1} and u["lag_updated_after_event_h"]["max"] == 24.0
        gd = recon.profile("gdacs", recon.rows_from("gdacs", recon.fixture_batches("gdacs", d)))
        assert set(gd["magnitude_by_unit"]) == {"km2", "km/h", "M"}               # units never pooled
        g = recon.profile("gdelt", recon.rows_from("gdelt", recon.fixture_batches("gdelt", d)))
        assert g["rows"] == 2 and g["missing_coords"] == 0.0 and g["share_rows_with_repeated_source_url"] == 1.0
        o = recon.profile("open_meteo", recon.rows_from("open_meteo", recon.fixture_batches("open_meteo", d)))
        t = o["series"]["temperature_2m @ tokyo"]
        assert t["null_rate"] == 0.5 and t["step_s"] == 3600 and t["gaps"] == 0 and t["unit"] == "°C"
        f = recon.profile("firms", recon.rows_from("firms", recon.fixture_batches("firms", d)))
        assert f["rows"] == 2 and f["missing_coords"] == 0.0 and f["clocks"]["ts_event"]["present"] == 1.0
        n = recon.profile("ngdc", recon.rows_from("ngdc", recon.fixture_batches("ngdc", d)))
        assert n["hazards"] == {"tsunami": 2, "volcano": 1} and n["clocks"]["ts_event"]["present"] < 1.0   # BCE row has no ts


def test_merge_observed_fills_markers_and_reports_missing():
    with tempfile.TemporaryDirectory() as d:
        doc = pathlib.Path(d) / "sources.md"
        doc.write_text("# S\n<!-- observed:usgs:start -->\nold\n<!-- observed:usgs:end -->\nkeep me\n")
        miss = recon.merge_observed(str(doc), {"usgs": "- new facts", "gdelt": "- x"})
        text = doc.read_text()
        assert "- new facts" in text and "old" not in text and "keep me" in text and miss == ["gdelt"]
        recon.merge_observed(str(doc), {"usgs": "- newer"})                  # idempotent re-run
        assert doc.read_text().count("observed:usgs:start") == 1 and "newer" in doc.read_text()


def test_recon_all_fills_every_marker_in_the_real_sources_md():
    real_doc = HERE.parents[2] / "docs" / "sources.md"
    with tempfile.TemporaryDirectory() as d:
        fx, docs = pathlib.Path(d) / "fx", pathlib.Path(d) / "docs"
        fx.mkdir(); docs.mkdir()
        write_fixtures(fx)
        (docs / "sources.md").write_text(real_doc.read_text())
        assert recon.main(["all", "--fixtures-dir", str(fx), "--docs-dir", str(docs)]) == 0
        text = (docs / "sources.md").read_text()
        assert "Not generated yet" not in text, "a source section kept its placeholder"
        assert text.count("Generated ") == 10 and len(list((docs / "figures").glob("*.png"))) == 10
        assert len(list((docs / "generated").glob("*.json"))) == 10
        before = text
        recon.main(["merge", "--fixtures-dir", str(fx), "--docs-dir", str(docs)])      # idempotent
        assert (docs / "sources.md").read_text().count("observed:usgs:start") == 1 and before


def test_capture_writes_bytes_sidecar_manifest_and_replaces_old():
    plan = {"usgs": dict(start="2024-01-01", end="2024-01-08", opts={"chunk_days": 7}, max_requests=1)}
    with tempfile.TemporaryDirectory() as d:
        data, fx = str(pathlib.Path(d) / "data"), str(pathlib.Path(d) / "fx")
        pathlib.Path(fx).mkdir()
        (pathlib.Path(fx) / "usgs_09.json").write_text("stale")
        http = Http(FakeClient(J(S.USGS_SAMPLE)), sleep=lambda s: None)
        res = capture("usgs", data, fx, http=http, plan=plan)
        assert len(res) == 1 and res[0]["rows"] == 2 and res[0]["file"] == "usgs_01.json"
        assert not (pathlib.Path(fx) / "usgs_09.json").exists()             # stale fixture replaced
        raw = (pathlib.Path(fx) / "usgs_01.json").read_bytes()
        side = json.loads((pathlib.Path(fx) / "usgs_01.json.params.json").read_text())
        assert side["sha256"] == hashlib.sha256(raw).hexdigest() == res[0]["sha256"]
        assert json.loads((pathlib.Path(fx) / "MANIFEST.json").read_text())["usgs"][0]["bytes"] == len(raw)
        # the fixture round-trips through recon exactly like a real one
        assert len(recon.rows_from("usgs", recon.fixture_batches("usgs", fx))) == 2


def test_capture_reports_missing_key_instead_of_crashing():
    plan = {"firms": dict(start="2024-01-01", end="2024-01-06", opts={"map_key": None}, max_requests=1)}
    with tempfile.TemporaryDirectory() as d:
        import os
        os.environ.pop("FIRMS_MAP_KEY", None)
        res = capture("firms", d + "/data", d + "/fx", http=Http(FakeClient(Resp(200, b"x"))), plan=plan)
        assert len(res) == 1 and "ConfigError" in res[0]["error"]


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn(); print("PASS", name)
            except Exception as e:  # noqa: BLE001
                import traceback; traceback.print_exc()
                failed += 1; print("FAIL", name, "->", type(e).__name__, e)
    raise SystemExit(1 if failed else 0)
