"""GUI setup and reconfiguration; no YAML or API key required."""
from __future__ import annotations

import logging
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from .api import fetch_sources
from .const import DOMAIN
from .model import CITIES, Plane

_LOGGER = logging.getLogger(__name__)

def planes(data):
    return (Plane(float(data["mppt1_w"]), float(data["mppt1_tilt"]), float(data["mppt1_azimuth"])),
            Plane(float(data["mppt2_w"]), float(data["mppt2_tilt"]), float(data["mppt2_azimuth"])))


def schema(values=None):
    values = values or {}
    def num(key, default, low, high, step, unit):
        return (vol.Required(key, default=values.get(key, default)),
                selector.NumberSelector(selector.NumberSelectorConfig(
                    min=low, max=high, step=step, mode=selector.NumberSelectorMode.BOX,
                    unit_of_measurement=unit)))
    fields = dict([
        (vol.Required("city", default=values.get("city", "batumi")),
         selector.SelectSelector(selector.SelectSelectorConfig(
             options=list(CITIES), translation_key="city",
             mode=selector.SelectSelectorMode.DROPDOWN))),
        num("mppt1_w", 2000, 1, 100000, 1, "W"),
        num("mppt1_tilt", 37, 0, 90, 1, "°"),
        num("mppt1_azimuth", 180, 0, 360, 1, "°"),
        num("mppt2_w", 0, 0, 100000, 1, "W"),
        num("mppt2_tilt", 37, 0, 90, 1, "°"),
        num("mppt2_azimuth", 180, 0, 360, 1, "°"),
        num("efficiency", 85, 50, 100, 1, "%"),
        num("amindi_weight", 25, 0, 100, 1, "%"),
    ])
    for key, domain in (("pv_power_entity", "sensor"), ("unrestricted_entity", "binary_sensor")):
        field = vol.Optional(key, description={"suggested_value": values[key]}) if values.get(key) else vol.Optional(key)
        fields[field] = selector.EntitySelector(selector.EntitySelectorConfig(domain=domain))
    return vol.Schema(fields)


async def validate(hass, data):
    if bool(data.get("pv_power_entity")) != bool(data.get("unrestricted_entity")):
        return "calibration_pair"
    if data.get("pv_power_entity"):
        state = hass.states.get(data["pv_power_entity"])
        if not state or state.attributes.get("unit_of_measurement") not in ("W", "kW"):
            return "invalid_power_sensor"
    try:
        if data["city"] not in CITIES:
            return "invalid_city"
        p1, p2 = planes(data)
        _, lat, lon = CITIES[data["city"]]
        # Open-Meteo is mandatory; Amindi outages degrade gracefully.
        await fetch_sources(async_get_clientsession(hass), data["city"], lat, lon, p1, p2)
    except Exception as err:
        _LOGGER.debug("Forecast setup validation failed: %s", type(err).__name__)
        return "cannot_connect"
    return None


class GeorgiaSolarForecastConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            if problem := await validate(self.hass, user_input):
                errors["base"] = problem
            else:
                return self.async_create_entry(
                    title=f"Georgia Solar Forecast · {CITIES[user_input['city']][0]}",
                    data=user_input)
        return self.async_show_form(step_id="user", data_schema=schema(user_input), errors=errors)

    async def async_step_reconfigure(self, user_input=None):
        entry = self._get_reconfigure_entry()
        errors = {}
        if user_input is not None:
            if problem := await validate(self.hass, user_input):
                errors["base"] = problem
            else:
                return self.async_update_reload_and_abort(entry, data=user_input,
                    title=f"Georgia Solar Forecast · {CITIES[user_input['city']][0]}")
        return self.async_show_form(step_id="reconfigure", data_schema=schema(
            user_input if user_input is not None else entry.data), errors=errors)
