"""Fetch forecast data and keep the optional calibration model local."""
from __future__ import annotations

from datetime import datetime, UTC, timedelta
import logging

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.helpers.storage import Store
from .api import fetch_sources
from .const import DOMAIN, SCAN_INTERVAL
from .config_flow import planes
from .model import CITIES, build_forecast, number
from .calibration import Calibrator

_LOGGER = logging.getLogger(__name__)

class ForecastCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry):
        super().__init__(hass, _LOGGER, name=DOMAIN, config_entry=entry,
                         update_interval=SCAN_INTERVAL)
        self.settings = dict(entry.data)
        self.p1, self.p2 = planes(self.settings)
        self.session = async_get_clientsession(hass)
        self.store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.calibration")
        self.calibrator = Calibrator()
        self.enabled = bool(self.settings.get("pv_power_entity") and self.settings.get("unrestricted_entity"))
        self.sources = None

    async def async_load_calibration(self):
        if not self.enabled:
            return
        saved = await self.store.async_load()
        if isinstance(saved, dict) and saved.get("settings") == self.settings:
            ratios = saved.get("ratios", [])
            if isinstance(ratios, list):
                self.calibrator = Calibrator([v for i in ratios[-48:] if (v := number(i)) is not None and 0.5 <= v <= 1.5])

    async def _async_update_data(self):
        _, lat, lon = CITIES[self.settings["city"]]
        try:
            sources = await fetch_sources(self.session, self.settings["city"], lat, lon, self.p1, self.p2)
            result = self._build(sources, datetime.now(UTC))
        except Exception as err:
            raise UpdateFailed(f"Forecast source unavailable: {type(err).__name__}") from err
        self.sources = sources
        return result

    def _build(self, sources, now):
        return build_forecast(self.p1, self.p2, *sources, now,
                              self.settings["efficiency"]/100, self.settings["amindi_weight"]/100,
                              self.calibrator.factor if self.enabled else 1)

    async def async_sample(self, now):
        if not self.enabled:
            return
        state = self.hass.states.get(self.settings["pv_power_entity"])
        gate = self.hass.states.get(self.settings["unrestricted_entity"])
        watts = None
        if state and (now - getattr(state, "last_reported", state.last_updated)).total_seconds() <= 150:
            reading = number(state.state)
            units = state.attributes.get("unit_of_measurement")
            if reading is not None and units in ("W", "kW"):
                watts = reading * (1000 if units == "kW" else 1)
        usable = self.last_update_success and self.data is not None and now - self.data.fetched_at <= timedelta(hours=2)
        if self.calibrator.sample(now, watts, bool(gate and gate.state == "on" and usable), self.data if usable else None):
            await self.store.async_save({"settings": self.settings, "ratios": self.calibrator.ratios})
            # Apply adjustment on next successful source refresh; do not falsely refresh data age.
