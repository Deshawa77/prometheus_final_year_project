"""Small sample payloads for offline tests.

PROVENANCE (be honest in your report, Chapter 2.7): GDACS_SAMPLE is trimmed from a real
response (three features, fields untouched). The others are CONSTRUCTED from the vendors'
documented shapes and exist to test the parsers' logic, not to prove the live shape.
Replace them with real ones via:  prometheus fixture --source <name>
"""
import io
import json
import zipfile

USGS_SAMPLE = {"type": "FeatureCollection", "metadata": {"count": 2}, "features": [
    {"type": "Feature", "id": "us7000abcd", "properties": {
        "mag": 6.1, "magType": "mww", "place": "50 km S of Somewhere", "time": 1704067200000,
        "updated": 1704153600000, "status": "reviewed", "type": "earthquake", "sig": 573,
        "tsunami": 0, "alert": "green", "net": "us"}, "geometry": {"type": "Point", "coordinates": [139.7, 35.6, 12.5]}},
    {"type": "Feature", "id": "us7000efgh", "properties": {
        "mag": 4.6, "magType": "mb", "place": "quarry", "time": 1704070800000,
        "updated": 1704070800000, "status": "automatic", "type": "quarry blast"},
     "geometry": {"type": "Point", "coordinates": [10.0, 50.0, 0.0]}}]}

OPEN_METEO_SAMPLE = {"latitude": 35.7, "longitude": 139.7, "elevation": 40.0,
    "hourly_units": {"time": "iso8601", "temperature_2m": "°C", "precipitation": "mm",
                     "wind_speed_10m": "km/h", "wind_gusts_10m": "km/h", "pressure_msl": "hPa"},
    "hourly": {"time": ["2024-01-01T00:00", "2024-01-01T01:00"],
               "temperature_2m": [3.1, None], "precipitation": [0.0, 0.2],
               "wind_speed_10m": [5.0, 6.5], "wind_gusts_10m": [9.0, 11.0], "pressure_msl": [1015.2, 1015.0]}}


def gdelt_zip(n_cols=61, rows=2) -> bytes:
    lines = []
    for i in range(rows):
        f = [""] * n_cols
        if n_cols == 61:
            f[0], f[1], f[26], f[27], f[28], f[29] = str(1000 + i), "20240101", "141", "141", "14", "3"
            f[30], f[31], f[32], f[33], f[34] = "-6.5", "3", "1", "3", "-2.1"
            f[53], f[56], f[57], f[59], f[60] = "JA", "35.6", "139.7", "20240101001500", "http://x/a"
        lines.append("\t".join(f))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("20240101001500.export.CSV", "\n".join(lines) + "\n")
    return buf.getvalue()


EONET_SAMPLE = {"title": "EONET Events", "events": [
    {"id": "EONET_1", "title": "Tropical Storm Boris", "description": None, "link": "x", "closed": "2024-01-05T00:00:00Z",
     "categories": [{"id": "severeStorms", "title": "Severe Storms"}], "sources": [{"id": "JTWC"}],
     "geometry": [{"magnitudeValue": 35.0, "magnitudeUnit": "kts", "date": "2024-01-02T00:00:00Z", "type": "Point", "coordinates": [140.0, 20.0]},
                  {"magnitudeValue": 60.0, "magnitudeUnit": "kts", "date": "2024-01-01T00:00:00Z", "type": "Point", "coordinates": [139.0, 19.0]}]},
    {"id": "EONET_2", "title": "Some Wildfire", "description": "5 Miles W", "link": "y", "closed": None,
     "categories": [{"id": "wildfires", "title": "Wildfires"}], "sources": [],
     "geometry": [{"magnitudeValue": None, "magnitudeUnit": None, "date": "2024-01-03T00:00:00Z", "type": "Polygon",
                   "coordinates": [[[-120, 38], [-121, 38], [-121, 39], [-120, 39], [-120, 38]]]}]}]}

GDACS_SAMPLE = {"type": "FeatureCollection", "features": [
    {"type": "Feature", "bbox": [-66.243, 7.036, -66.243, 7.036], "geometry": {"type": "Point", "coordinates": [-66.243, 7.036]},
     "properties": {"eventtype": "DR", "eventid": 1023877, "episodeid": 15, "glide": "DR-2025-000172-SOM",
                    "name": "Drought in Aruba, Brazil", "alertlevel": "Orange", "alertscore": 2, "episodealertlevel": "Orange",
                    "iscurrent": "false", "country": "Aruba, Brazil", "fromdate": "2022-09-21T00:00:00", "todate": "2026-12-05T00:00:00",
                    "datemodified": "2026-12-07T05:57:11", "iso3": "ABW", "source": "GDO",
                    "affectedcountries": [{"iso2": "AW", "iso3": "ABW", "countryname": "Aruba"}],
                    "severitydata": {"severity": 1683760.0, "severitytext": "Medium impact", "severityunit": "km2"},
                    "url": {"report": "https://www.gdacs.org/report.aspx?eventid=1023877&episodeid=15&eventtype=DR"}}},
    {"type": "Feature", "geometry": {"type": "Point", "coordinates": [80.2, 15.8]},
     "properties": {"eventtype": "TC", "eventid": 1001346, "episodeid": 10, "name": "Tropical Cyclone MURASU-26",
                    "alertlevel": "Red", "alertscore": 3, "fromdate": "2026-11-01T00:00:00", "todate": "2026-11-03T06:00:00",
                    "datemodified": "2026-11-04T06:01:20", "iso3": "IND", "country": "India", "source": "JTWC",
                    "affectedcountries": [{"iso3": "IND"}], "severitydata": {"severity": 157.4064, "severityunit": "km/h"}}},
    {"type": "Feature", "geometry": {"type": "Point", "coordinates": [93.7797, 32.3805]},
     "properties": {"eventtype": "EQ", "eventid": 1573141, "episodeid": 1741837, "name": "Earthquake in China",
                    "alertlevel": "Orange", "fromdate": "2026-10-22T14:33:40", "todate": "2026-10-22T14:33:40",
                    "datemodified": "2026-11-04T02:04:22", "iso3": "CHN", "country": "China", "source": "NEIC",
                    "severitydata": {"severity": 7.0, "severitytext": "Magnitude 7M, Depth:18km", "severityunit": "M"}}}]}

RELIEFWEB_SAMPLE = {"totalCount": 2, "count": 2, "data": [
    {"id": "51000", "fields": {"name": "Nepal: Floods - Sep 2024", "status": "past", "glide": "FL-2024-000150-NPL",
                               "date": {"event": "2024-09-27T00:00:00+00:00", "created": "2024-09-28T10:00:00+00:00", "changed": "2024-10-20T08:00:00+00:00"},
                               "primary_country": {"iso3": "npl", "name": "Nepal"}, "primary_type": {"name": "Flood"},
                               "type": [{"name": "Flood"}, {"name": "Flash Flood"}], "country": [{"iso3": "npl"}]}},
    {"id": "51001", "fields": {"name": "Myanmar: Earthquake", "status": "current",
                               "date": {"event": "2024-03-01T00:00:00+00:00"}, "primary_type": {"name": "Earthquake"}}}]}

OPENFEMA_SAMPLE = {"metadata": {"skip": 0, "top": 1000}, "DisasterDeclarationsSummaries": [
    {"id": "abc-1", "disasterNumber": 4800, "declarationDate": "2024-01-10T00:00:00.000Z", "incidentType": "Severe Storm",
     "declarationTitle": "SEVERE STORMS AND FLOODING", "state": "CA", "fipsStateCode": "06", "fipsCountyCode": "037",
     "designatedArea": "Los Angeles (County)", "incidentBeginDate": "2024-01-05T00:00:00.000Z", "incidentEndDate": None,
     "lastRefresh": "2024-02-01T12:00:00.000Z", "ihProgramDeclared": True},
    {"id": "abc-2", "disasterNumber": 4801, "declarationDate": "2024-01-12T00:00:00.000Z", "incidentType": "Hurricane",
     "state": "FL", "designatedArea": "Statewide", "incidentBeginDate": "2024-01-01T00:00:00.000Z"}]}

NWS_SAMPLE = {"type": "FeatureCollection", "features": [
    {"id": "https://api.weather.gov/alerts/urn:1", "type": "Feature",
     "geometry": {"type": "Polygon", "coordinates": [[[-97, 35], [-96, 35], [-96, 36], [-97, 36], [-97, 35]]]},
     "properties": {"id": "urn:oid:1", "event": "Tornado Warning", "severity": "Extreme", "certainty": "Observed",
                    "urgency": "Immediate", "sent": "2024-05-06T20:00:00-05:00", "effective": "2024-05-06T20:00:00-05:00",
                    "onset": "2024-05-06T20:05:00-05:00", "ends": "2024-05-06T21:00:00-05:00", "areaDesc": "Cleveland, OK", "messageType": "Alert"}},
    {"id": "x2", "type": "Feature", "geometry": None,
     "properties": {"id": "urn:oid:2", "event": "Flood Watch", "severity": "Moderate", "sent": "2024-05-06T18:00:00Z",
                    "expires": "2024-05-07T06:00:00Z", "areaDesc": "Some zones"}}]}

FIRMS_SAMPLE = ("latitude,longitude,bright_ti4,scan,track,acq_date,acq_time,satellite,instrument,confidence,version,bright_ti5,frp,daynight\n"
                "7.12345,80.54321,330.1,0.4,0.4,2024-01-01,0042,N,VIIRS,n,2.0NRT,290.2,4.5,N\n"
                "7.2,80.6,345.0,0.4,0.4,2024-01-01,1308,N,VIIRS,h,2.0NRT,295.0,12.0,D\n")

NGDC_TSUNAMI = {"itemsPerPage": 200, "page": 1, "totalItems": 2, "items": [
    {"id": 5001, "year": 2011, "month": 3, "day": 11, "hour": 5, "minute": 46, "second": 24, "causeCode": 1, "eventValidity": 4,
     "eqMagnitude": 9.1, "country": "JAPAN", "locationName": "OFF EAST COAST OF HONSHU", "latitude": 38.3, "longitude": 142.4},
    {"id": 5002, "year": -479, "country": "GREECE", "locationName": "POTIDAIA", "latitude": 40.2, "longitude": 23.3}]}
NGDC_VOLCANO = {"items": [{"id": 77, "year": 2022, "month": 1, "day": 15, "name": "Hunga Tonga-Hunga Ha'apai",
                           "country": "TONGA", "vei": 5, "latitude": -20.54, "longitude": -175.39}]}
