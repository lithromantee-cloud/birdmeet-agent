"""Read-only local occurrence lookup and optional city geocoding."""
from collections import Counter
from contextlib import closing
from math import asin, cos, radians, sin, sqrt
import http.client
import json
import sqlite3
import ssl
from urllib.parse import urlencode


def tls_context():
    context = ssl.create_default_context()
    if not context.get_ca_certs():
        try:
            import certifi
        except ImportError:
            return context
        context.load_verify_locations(certifi.where())
    return context


def geocode(name):
    if not 1 <= len(name) <= 100:
        raise ValueError
    query = urlencode({"name": name, "count": 5, "language": "zh"})
    with closing(http.client.HTTPSConnection("geocoding-api.open-meteo.com", timeout=10, context=tls_context())) as client:
        client.request("GET", "/v1/search?" + query)
        response = client.getresponse()
        if response.status != 200:
            raise OSError
        places = json.loads(response.read(100000)).get("results", [])
    return [dict(label=" · ".join(filter(None, (p["name"], p.get("admin1"), p.get("country")))),
                 lat=p["latitude"], lon=p["longitude"]) for p in places]


def nearby(path, area):
    lat, lon, radius, month = (float(area[k]) for k in ("lat", "lon", "radius", "month"))
    if not (-90 <= lat <= 90 and -180 <= lon <= 180 and 0 < radius <= 200
            and month.is_integer() and 1 <= month <= 12):
        raise ValueError
    counts = Counter()
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        rows = db.execute("""SELECT bird_id, latitude, longitude FROM observations
                             WHERE month = ? AND latitude BETWEEN ? AND ?
                             AND longitude BETWEEN -180 AND 180""",
                          (int(month), lat - radius/110, lat + radius/110))
        for key, y, x in rows:
            if not -90 <= y <= 90:
                continue
            a = sin(radians(y-lat)/2)**2 + cos(radians(lat))*cos(radians(y))*sin(radians(x-lon)/2)**2
            if 12742 * asin(sqrt(min(1, a))) <= radius:
                counts[str(key)] += 1
    return counts
