"""Native Home Assistant Energy dashboard forecast provider (Wh per start hour)."""
from datetime import datetime, UTC
from .const import MAX_AGE
from .coordinator import ForecastCoordinator

async def async_get_solar_forecast(hass, config_entry_id):
    entry = hass.config_entries.async_get_entry(config_entry_id)
    coordinator = getattr(entry, "runtime_data", None)
    if (not isinstance(coordinator, ForecastCoordinator) or
            not coordinator.last_update_success or coordinator.data is None or
            datetime.now(UTC) - coordinator.data.fetched_at > MAX_AGE):
        return None
    return {"wh_hours": {hour.start.isoformat(): round(hour.wh, 2)
                         for hour in coordinator.data.hours}}
