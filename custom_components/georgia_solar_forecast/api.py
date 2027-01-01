"""Two independent public HTTP data sources."""
from __future__ import annotations

import asyncio
import aiohttp

from .model import Plane, parse_amindi, parse_open_meteo

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
AMINDI_URL = "https://amindi.org/{city}/hourly"
TIMEOUT = aiohttp.ClientTimeout(total=25)
MAX_BODY = 2_000_000
HEADERS = {"User-Agent": "GeorgiaSolarForecast/0.1.0 (Home Assistant; github.com/DavitBasiladze/georgia-solar-forecast)"}


async def _body(session, url, params=None):
    async with session.get(url, params=params, timeout=TIMEOUT, headers=HEADERS) as response:
        response.raise_for_status()
        chunks = []
        size = 0
        async for chunk in response.content.iter_chunked(65536):
            size += len(chunk)
            if size > MAX_BODY:
                raise ValueError("Forecast response exceeds permitted size")
            chunks.append(chunk)
        return b"".join(chunks)


async def get_amindi(session, city):
    return parse_amindi((await _body(session, AMINDI_URL.format(city=city))).decode("utf-8"))


async def get_radiation(session, lat, lon, plane: Plane):
    import json
    params = {
        "latitude": lat, "longitude": lon,
        "hourly": "global_tilted_irradiance,temperature_2m,cloud_cover",
        "tilt": plane.tilt, "azimuth": plane.api_azimuth,
        "timezone": "GMT", "timeformat": "unixtime",
        "forecast_days": 8, "past_days": 1,
    }
    return parse_open_meteo(json.loads(await _body(session, OPEN_METEO_URL, params)))


async def fetch_sources(session, city, lat, lon, p1, p2):
    same = p1.tilt == p2.tilt and p1.azimuth == p2.azimuth
    if p2.watts and not same:
        result1, result2, local = await asyncio.gather(
            get_radiation(session, lat, lon, p1),
            get_radiation(session, lat, lon, p2),
            get_amindi(session, city), return_exceptions=True)
    else:
        result1, local = await asyncio.gather(
            get_radiation(session, lat, lon, p1), get_amindi(session, city),
            return_exceptions=True)
        result2 = result1 if p2.watts else {}
    for result in (result1, result2):
        if isinstance(result, BaseException):
            raise result
    if isinstance(local, asyncio.CancelledError):
        raise local
    if isinstance(local, Exception):
        local = {}
    return result1, result2, local
