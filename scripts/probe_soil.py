"""One-off probe: Open-Meteo soil moisture, default blend vs ERA5-Land vs ERA5, December means by year."""
import json, urllib.request
URL = ("https://archive-api.open-meteo.com/v1/archive?latitude={lat}&longitude={lon}&start_date=2010-01-01"
       "&end_date=2026-12-20&daily=soil_moisture_7_to_28cm_mean&timezone=Asia%2FKolkata{m}")
for name, (lat, lon) in {"up_east": (26.8, 82.1), "haryana": (29.15, 76.1), "marathwada": (19.2, 76.3)}.items():
    for model in ("", "&models=era5_land", "&models=era5"):
        try:
            with urllib.request.urlopen(URL.format(lat=lat, lon=lon, m=model), timeout=120) as r:
                d = json.loads(r.read())["daily"]
        except Exception as e:
            print(name, model or "default", "ERR", e); continue
        by = {}
        for t, v in zip(d["time"], d["soil_moisture_7_to_28cm_mean"]):
            if v is not None and t[5:7] == "12":
                by.setdefault(t[:4], []).append(v)
        print(name, model or "default", {y: round(sum(v)/len(v), 3) for y, v in sorted(by.items())}, flush=True)
