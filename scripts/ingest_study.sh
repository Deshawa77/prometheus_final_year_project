#!/usr/bin/env bash
# Ingest the agreed study design (ingest/src/prometheus/study.py), smallest sources first.
# Needs FIRMS_MAP_KEY, RELIEFWEB_APPNAME, PROMETHEUS_USER_AGENT in .env for those sources.
# GDELT is ~95% of the requests (about 15,300 files): run it last, overnight, and re-run safely:
# landing is content-addressed, so repeating a request never duplicates data.
set -u
cd "$(dirname "$0")/.."
export PYTHONPATH=ingest/src
for s in usgs gdacs eonet openfema ngdc reliefweb open_meteo firms nws_alerts gdelt; do
  echo "=== $s ==="
  python -m prometheus.cli ingest --study --source "$s" || echo "!! $s had errors (see above); continuing"
done
