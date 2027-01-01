"""Pure forecast calculations. All intervals are labelled by their start in UTC."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, date, UTC
from html.parser import HTMLParser
import json
import math
from statistics import median
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Tbilisi")
HOUR = timedelta(hours=1)

# City centres, not a household address; slug matches Amindi.org.
CITIES = {
    "batumi": ("Batumi", 41.646, 41.640),
    "tbilisi": ("Tbilisi", 41.716, 44.783),
    "kutaisi": ("Kutaisi", 42.267, 42.700),
    "rustavi": ("Rustavi", 41.550, 45.017),
    "gori": ("Gori", 41.983, 44.100),
    "khashuri": ("Khashuri", 41.997, 43.600),
    "poti": ("Poti", 42.146, 41.672),
    "kobuleti": ("Kobuleti", 41.820, 41.775),
    "zugdidi": ("Zugdidi", 42.508, 41.870),
    "telavi": ("Telavi", 41.919, 45.473),
    "akhaltsikhe": ("Akhaltsikhe", 41.639, 42.986),
    "ozurgeti": ("Ozurgeti", 41.923, 42.006),
    "borjomi": ("Borjomi", 41.839, 43.379),
    "mestia": ("Mestia", 43.045, 42.728),
    "zestafoni": ("Zestafoni", 42.112, 43.042),
    "senaki": ("Senaki", 42.271, 42.065),
    "marneuli": ("Marneuli", 41.475, 44.808),
    "samtredia": ("Samtredia", 42.163, 42.343),
    "ureki": ("Ureki", 41.995, 41.778),
    "gonio": ("Gonio", 41.569, 41.576),
}

@dataclass(frozen=True, slots=True)
class Plane:
    watts: float
    tilt: float
    azimuth: float  # Compass degrees; north=0, east=90, south=180, west=270.

    @property
    def api_azimuth(self) -> float:
        return self.azimuth - 180

@dataclass(frozen=True, slots=True)
class Weather:
    condition: str
    temperature: float | None
    cloud_proxy: float | None

@dataclass(frozen=True, slots=True)
class Radiation:
    gti: float
    temp: float
    cloud: float | None

@dataclass(frozen=True, slots=True)
class Hour:
    start: datetime
    mppt1: float
    mppt2: float
    raw_wh: float
    hybrid_wh: float  # before optional adaptive calibration
    wh: float
    weather: Weather | None
    adjusted: bool

@dataclass(frozen=True, slots=True)
class Forecast:
    hours: tuple[Hour, ...]
    fetched_at: datetime
    amindi_available: bool
    amindi_hours: int
    plane2_enabled: bool
    calibration_factor: float

    def day(self, day: date) -> tuple[Hour, ...]:
        return tuple(h for h in self.hours if h.start.astimezone(TZ).date() == day)

    def at(self, moment: datetime) -> Hour | None:
        key = moment.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
        return next((hour for hour in self.hours if hour.start == key), None)

    def total(self, day: date, field: str = "wh") -> float | None:
        hours = self.day(day)
        if len(hours) != 24:
            return None
        return sum(getattr(hour, field) for hour in hours)

    def remaining(self, now: datetime) -> float | None:
        day = self.day(now.astimezone(TZ).date())
        key = now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
        current = [h for h in day if h.start >= key]
        expected = 24 - now.astimezone(TZ).hour
        if len(current) != expected:
            return None
        return sum(h.wh * max(0, min(1, (h.start + HOUR - now).total_seconds() / 3600)) for h in current)


class _AmindiParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.capture = False
        self.chunks: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "script" and "data-hx-data" in dict(attrs):
            self.capture = True

    def handle_endtag(self, tag):
        if tag == "script":
            self.capture = False

    def handle_data(self, data):
        if self.capture:
            self.chunks.append(data)


def number(value) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(str(value).replace("°", "").replace(",", ".").strip())
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


# Qualitative categories are proxies, NOT measured cloud fraction.
def cloud_proxy(condition: str) -> float | None:
    s = condition.strip().casefold()
    if any(k in s for k in ("ჭექა", "თოვლ", "წვიმ", "ნისლ", "სეტყვ")):
        # Rain with sunshine is ambiguous, do not infer cloud cover.
        if "მზიან" in s or "მოწმენდილ" in s:
            return None
        return 90
    if "ნაწილობრივ" in s and ("მზიან" in s or "ღრუბლიან" in s or "მოწმენდილ" in s):
        return 50
    if "უმეტესად" in s and ("მზიან" in s or "მოწმენდილ" in s):
        return 25
    if "უმეტესად" in s and "ღრუბლიან" in s:
        return 80
    if "ღრუბლიან" in s:
        return 95
    if s in ("მზიანი", "მოწმენდილი", "მოწმენდილი ცა"):
        return 5
    return None


def parse_amindi(html: str) -> dict[datetime, Weather]:
    """Read the public page's embedded hourly JSON. Fail closed on layout changes."""
    parser = _AmindiParser()
    parser.feed(html)
    if not parser.chunks:
        raise ValueError("Amindi hourly data absent")
    payload = json.loads("".join(parser.chunks))
    if not isinstance(payload, dict) or not isinstance(payload.get("days"), list):
        raise ValueError("Invalid Amindi hourly data")
    result = {}
    for day in payload["days"]:
        if not isinstance(day, dict):
            continue
        try:
            day_date = date.fromisoformat(day["date"])
        except (KeyError, TypeError, ValueError):
            continue
        for item in day.get("hours", []):
            if not isinstance(item, dict):
                continue
            try:
                moment = datetime.fromisoformat(f"{day_date.isoformat()}T{item['hour']}")
            except (KeyError, TypeError, ValueError):
                continue
            if moment.tzinfo or moment.minute or moment.second or moment.date() != day_date:
                continue
            title = item.get("title")
            if not isinstance(title, str) or not title.strip():
                continue
            stamp = moment.replace(tzinfo=TZ).astimezone(UTC)
            result[stamp] = Weather(title[:120], number(item.get("t")), cloud_proxy(title))
    if not result:
        raise ValueError("Amindi returned no valid hours")
    return result


def parse_open_meteo(payload: dict) -> dict[datetime, Radiation]:
    """GTI is a preceding-hour mean; shift timestamp back one hour."""
    hourly = payload.get("hourly")
    if not isinstance(hourly, dict):
        raise ValueError("Missing hourly forecast")
    keys = ("time", "global_tilted_irradiance", "temperature_2m", "cloud_cover")
    arrays = [hourly.get(k) for k in keys]
    if any(not isinstance(a, list) for a in arrays) or len({len(a) for a in arrays}) != 1:
        raise ValueError("Invalid hourly forecast arrays")
    result = {}
    for stamp, gti, temp, cloud in zip(*arrays, strict=True):
        gti, temp, cloud = number(gti), number(temp), number(cloud)
        time_value = number(stamp)
        if time_value is None or time_value % 3600 or gti is None or temp is None or not 0 <= gti <= 1600 or not -80 <= temp <= 65:
            continue
        try:
            end = datetime.fromtimestamp(time_value, UTC)
        except (ValueError, OverflowError, OSError):
            continue
        if cloud is not None and not 0 <= cloud <= 100:
            cloud = None
        result[end - HOUR] = Radiation(gti, temp, cloud)
    if not result:
        raise ValueError("No usable irradiance data")
    return result


def _transmission(cloud: float) -> float:
    return 1 - 0.75 * (cloud / 100) ** 3


def correction(local: Weather | None, cloud: float | None, weight: float) -> float:
    """Small, bounded adjustment; no double full cloud-loss correction."""
    if local is None or local.cloud_proxy is None or cloud is None:
        return 1.0
    ratio = _transmission(local.cloud_proxy) / _transmission(cloud)
    return 1 + weight * (max(0.65, min(1.35, ratio)) - 1)


def plane_wh(plane: Plane, irradiance: Radiation, efficiency: float) -> float:
    # Approximate NOCT=45°C, temperature coefficient -0.4%/°C.
    # DC nameplate corrected for temperature and configurable balance-of-system loss.
    gti = irradiance.gti
    if gti <= 0 or plane.watts <= 0:
        return 0.0
    cell_temp = irradiance.temp + (45 - 20) / 800 * gti
    temp_factor = max(0, 1 - 0.004 * (cell_temp - 25))
    return plane.watts * gti / 1000 * temp_factor * efficiency


def build_forecast(p1: Plane, p2: Plane, data1: dict, data2: dict,
                   weather: dict, now: datetime, efficiency: float,
                   weight: float, factor: float = 1.0) -> Forecast:
    today = now.astimezone(TZ).date()
    days = {today + timedelta(days=i) for i in range(7)}
    rows = []
    for start, radiation1 in sorted(data1.items()):
        if start.astimezone(TZ).date() not in days:
            continue
        radiation2 = data2.get(start)
        if p2.watts > 0 and radiation2 is None:
            continue  # Missing second-plane data is not zero.
        local = weather.get(start)
        next_local = weather.get(start + HOUR)
        def adjusted(radiation):
            a = correction(local, radiation.cloud, weight)
            b = correction(next_local, radiation.cloud, weight)
            return (a + b) / 2 if next_local is not None and local is not None else (a if local else b)
        raw1 = plane_wh(p1, radiation1, efficiency)
        raw2 = plane_wh(p2, radiation2, efficiency) if radiation2 else 0.0
        ha1 = raw1 * adjusted(radiation1)
        ha2 = raw2 * adjusted(radiation2) if radiation2 else 0.0
        rows.append(Hour(start, ha1 * factor, ha2 * factor, raw1 + raw2,
                         ha1 + ha2, (ha1 + ha2) * factor, local,
                         abs(ha1 + ha2 - raw1 - raw2) > 1e-6))
    if not rows or not any(h.start >= now.astimezone(UTC).replace(minute=0,second=0,microsecond=0) for h in rows):
        raise ValueError("No current forecast")
    return Forecast(tuple(rows), now, any(h.weather for h in rows),
                    sum(h.weather is not None for h in rows), p2.watts > 0, factor)


def learning_factor(ratios: list[float]) -> float:
    """Require at least five accepted hours; constrain correction to ±30%."""
    if len(ratios) < 5:
        return 1.0
    return max(0.7, min(1.3, median(ratios[-48:])))
