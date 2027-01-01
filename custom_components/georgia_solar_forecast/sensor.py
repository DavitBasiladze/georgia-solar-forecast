"""Forecast entities; estimates are intentionally not cumulative energy meters."""
from __future__ import annotations

from datetime import datetime, UTC, timedelta
from homeassistant.components.sensor import SensorEntity, SensorDeviceClass
from homeassistant.const import UnitOfEnergy, UnitOfPower, PERCENTAGE
from homeassistant.helpers.device_registry import DeviceInfo, DeviceEntryType
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.core import callback
from .const import DOMAIN, MAX_AGE
from .model import TZ, HOUR, CITIES

ENERGY = UnitOfEnergy.KILO_WATT_HOUR
POWER = UnitOfPower.WATT
SPECS = {
    "today": (SensorDeviceClass.ENERGY, ENERGY, 2),
    "tomorrow": (SensorDeviceClass.ENERGY, ENERGY, 2),
    "remaining_today": (SensorDeviceClass.ENERGY, ENERGY, 2),
    "next_hour": (SensorDeviceClass.ENERGY, ENERGY, 3),
    "current_power": (SensorDeviceClass.POWER, POWER, 0),
    "peak_power": (SensorDeviceClass.POWER, POWER, 0),
    "peak_time": (SensorDeviceClass.TIMESTAMP, None, None),
    "mppt1_today": (SensorDeviceClass.ENERGY, ENERGY, 2),
    "mppt2_today": (SensorDeviceClass.ENERGY, ENERGY, 2),
    "seven_days": (SensorDeviceClass.ENERGY, ENERGY, 2),
    "open_meteo_today": (SensorDeviceClass.ENERGY, ENERGY, 2),
    "amindi_status": (SensorDeviceClass.ENUM, None, None),
    "amindi_condition": (None, None, None),
    "amindi_coverage": (None, PERCENTAGE, 0),
    "calibration": (None, PERCENTAGE, 0),
    "last_update": (SensorDeviceClass.TIMESTAMP, None, None),
}
DIAGNOSTICS = {"amindi_status", "amindi_coverage", "calibration", "last_update", "open_meteo_today"}

async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = entry.runtime_data
    async_add_entities([ForecastSensor(coordinator, entry, key) for key in SPECS
                        if key != "mppt2_today" or coordinator.p2.watts > 0])

class ForecastSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True
    def __init__(self, coordinator, entry, key):
        super().__init__(coordinator)
        self.key = key
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        dc, unit, precision = SPECS[key]
        self._attr_device_class = dc
        self._attr_native_unit_of_measurement = unit
        self._attr_suggested_display_precision = precision
        if key in DIAGNOSTICS:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        if key == "amindi_status":
            self._attr_options = ["available", "partial", "unavailable"]
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name=entry.title,
            manufacturer="Georgia Solar Forecast", model="Solar forecast service",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url="https://github.com/DavitBasiladze/georgia-solar-forecast")

    @property
    def available(self):
        return (super().available and self.coordinator.data is not None and
                datetime.now(UTC) - self.coordinator.data.fetched_at <= MAX_AGE)

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(async_track_time_interval(self.hass, self._tick, timedelta(minutes=1)))

    @callback
    def _tick(self, _now):
        self.async_write_ha_state()

    @property
    def native_value(self):
        data = self.coordinator.data
        if data is None:
            return None
        now = datetime.now(UTC)
        today = now.astimezone(TZ).date()
        tomorrow = today + timedelta(days=1)
        current = data.at(now)
        next_hour = data.at(now + HOUR)
        rows = data.day(today)
        peak = max(rows, key=lambda h: h.wh, default=None) if len(rows) == 24 else None

        def kwh(n):
            return round(n/1000, 3) if n is not None else None

        key = self.key
        if key == "today":
            return kwh(data.total(today))
        if key == "tomorrow":
            return kwh(data.total(tomorrow))
        if key == "remaining_today":
            return kwh(data.remaining(now))
        if key == "next_hour":
            return kwh(next_hour.wh) if next_hour else None
        if key == "current_power":
            return round(current.wh) if current else None  # Wh over one hour = mean W.
        if key == "peak_power":
            return round(peak.wh) if peak else None
        if key == "peak_time":
            return peak.start if peak and peak.wh > 0 else None
        if key == "mppt1_today":
            return kwh(data.total(today, "mppt1"))
        if key == "mppt2_today":
            return kwh(data.total(today, "mppt2"))
        if key == "seven_days":
            totals = [data.total(today + timedelta(days=i)) for i in range(7)]
            return kwh(sum(totals)) if all(v is not None for v in totals) else None
        if key == "open_meteo_today":
            return kwh(data.total(today, "raw_wh"))
        if key == "amindi_status":
            future = [h for h in data.hours if h.start + HOUR > now]
            matched = sum(h.weather is not None for h in future)
            return "unavailable" if not matched else "available" if matched == len(future) else "partial"
        if key == "amindi_coverage":
            return round(100 * data.amindi_hours/len(data.hours))
        if key == "amindi_condition":
            return current.weather.condition if current and current.weather else None
        if key == "calibration":
            return round(100 * data.calibration_factor, 1)
        if key == "last_update":
            return data.fetched_at
        return None

    @property
    def extra_state_attributes(self):
        data = self.coordinator.data
        if not data:
            return {}
        if self.key == "seven_days":
            today = datetime.now(UTC).astimezone(TZ).date()
            return {"daily_kwh": {
                day.isoformat(): round(total / 1000, 3) if (total := data.total(day)) is not None else None
                for day in [today + timedelta(days=i) for i in range(7)]}}
        if self.key == "calibration":
            return {"enabled": self.coordinator.enabled,
                    "accepted_hours": len(self.coordinator.calibrator.ratios)}
        if self.key == "today":
            return {"forecast_only": True, "timezone": str(TZ),
                    "city": CITIES[self.coordinator.settings["city"]][0],
                    "amindi_weight_percent": self.coordinator.settings["amindi_weight"]}
        return {}
