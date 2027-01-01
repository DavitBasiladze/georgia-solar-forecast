"""Read-only forecast action for scripts and automation."""
from datetime import datetime, UTC
import voluptuous as vol
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from .const import DOMAIN, MAX_AGE
from .model import TZ, HOUR
from .coordinator import ForecastCoordinator

SERVICE = "get_forecast"

def setup_service(hass):
    if hass.services.has_service(DOMAIN, SERVICE):
        return

    async def get_forecast(call):
        entries = [e for e in hass.config_entries.async_entries(DOMAIN)
                   if isinstance(getattr(e, "runtime_data", None), ForecastCoordinator)]
        requested = call.data.get("config_entry_id")
        if requested:
            entries = [e for e in entries if e.entry_id == requested]
        if len(entries) != 1:
            raise HomeAssistantError("Specify the config entry ID when multiple forecasts are configured")
        c = entries[0].runtime_data
        now = datetime.now(UTC)
        if not c.last_update_success or not c.data or now-c.data.fetched_at > MAX_AGE:
            raise HomeAssistantError("Solar forecast unavailable or stale")
        limit = call.data.get("hours", 48)
        periods = [h for h in c.data.hours if h.start + HOUR > now][:limit]
        return {"timezone": str(TZ), "fetched_at": c.data.fetched_at.isoformat(),
                "forecast": [{"start": h.start.astimezone(TZ).isoformat(),
                              "end": (h.start+HOUR).astimezone(TZ).isoformat(),
                              "wh": round(h.wh, 2), "mean_w": round(h.wh, 2),
                              "mppt1_wh": round(h.mppt1, 2), "mppt2_wh": round(h.mppt2, 2),
                              "open_meteo_wh": round(h.raw_wh, 2),
                              "amindi_condition": h.weather.condition if h.weather else None,
                              "amindi_adjusted": h.adjusted}
                             for h in periods]}

    hass.services.async_register(DOMAIN, SERVICE, get_forecast,
        schema=vol.Schema({vol.Optional("config_entry_id"): cv.string,
                           vol.Optional("hours", default=48): vol.All(vol.Coerce(int), vol.Range(min=1,max=168))}),
        supports_response=SupportsResponse.ONLY)
