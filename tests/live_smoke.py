"""Optional explicit live smoke check; no household coordinates, no secrets."""
import asyncio
from datetime import datetime, UTC
from test_model import P1, P2
from custom_components.georgia_solar_forecast.api import fetch_sources
from custom_components.georgia_solar_forecast.model import build_forecast, CITIES, TZ
import aiohttp

async def main():
    _,lat,lon=CITIES["batumi"]
    async with aiohttp.ClientSession(trust_env=True) as session:
        a,b,w=await fetch_sources(session,"batumi",lat,lon,P1,P2)
    f=build_forecast(P1,P2,a,b,w,datetime.now(UTC),.85,.25)
    assert len(f.hours)==168, len(f.hours)
    assert f.amindi_hours>0, "Amindi not parsed"
    assert f.total(datetime.now(TZ).date()) is not None
    print(f"Live Batumi: Open-Meteo {len(a)}/{len(b)} hours; Amindi {len(w)} hours; joined {len(f.hours)}; matched local {f.amindi_hours}")
    print("Model example (synthetic 2 kWp + 1 kWp):",round(f.total(datetime.now(TZ).date())/1000,3),"kWh today")
if __name__=="__main__":
    asyncio.run(main())
