"""Source connectors. Add a source by writing a Connector subclass and one REGISTRY line."""
from __future__ import annotations

import importlib

from .base import (Connector, ConnectorError, ConfigError, FatalHTTP, Http, IngestResult,
                   ParseError, RawBatch, Retryable, Window, ingest, land, ledger_recorder)

# name -> (module, class). Lazy so importing the package never pulls every dependency.
REGISTRY: dict[str, tuple[str, str]] = {
    # hazards
    "usgs":       ("usgs", "USGS"),                    # earthquakes, global, 1900-now
    "gdacs":      ("gdacs", "GDACSConnector"),         # EQ/TC/FL/VO/DR/WF alerts, global
    "eonet":      ("eonet", "EONETConnector"),         # wildfires/storms/volcanoes/floods/landslides
    "firms":      ("firms", "FIRMS"),                  # satellite fire detections (MAP_KEY)
    "ngdc":       ("ngdc", "NGDC"),                    # historical tsunamis/volcanoes/quakes
    "nws_alerts": ("nws_alerts", "NWSAlerts"),         # US alerts, snapshot only
    # impacts and response
    "openfema":   ("openfema", "OpenFEMA"),            # US federal declarations since 1953
    "reliefweb":  ("reliefweb", "ReliefWeb"),          # humanitarian disaster records (appname)
    # drivers and context
    "open_meteo": ("open_meteo", "OpenMeteo"),         # reanalysis weather (grid cells)
    "gdelt":      ("gdelt", "GDELT"),                  # news-derived events, 15-min files
}


def get_connector(name: str, **kwargs) -> Connector:
    try:
        mod, cls = REGISTRY[name]
    except KeyError:
        raise KeyError(f"unknown source {name!r}; choose from {sorted(REGISTRY)}") from None
    return getattr(importlib.import_module(f"{__name__}.{mod}"), cls)(**kwargs)


__all__ = ["Connector", "ConnectorError", "ConfigError", "FatalHTTP", "Http", "IngestResult",
           "ParseError", "RawBatch", "Retryable", "Window", "ingest", "land",
           "ledger_recorder", "REGISTRY", "get_connector"]
