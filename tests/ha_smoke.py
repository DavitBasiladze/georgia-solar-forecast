"""Smoke test against real Home Assistant core with deterministic API fixtures."""
from __future__ import annotations

import asyncio
from datetime import datetime, UTC, timedelta
from pathlib import Path
import shutil
import tempfile
from unittest.mock import AsyncMock, patch
import logging
logging.basicConfig(level=logging.WARNING)

from homeassistant.core import HomeAssistant
from homeassistant.config_entries import ConfigEntries, ConfigEntryState
from homeassistant.setup import async_setup_component
from custom_components.georgia_solar_forecast.model import Radiation, Weather, TZ
from custom_components.georgia_solar_forecast.const import DOMAIN

INPUT = {"city":"batumi","mppt1_w":2000,"mppt1_tilt":37,"mppt1_azimuth":180,
         "mppt2_w":1000,"mppt2_tilt":20,"mppt2_azimuth":90,"efficiency":85,"amindi_weight":25}

async def main():
    with tempfile.TemporaryDirectory() as config_dir:
        dest = Path(config_dir)/"custom_components"/DOMAIN
        shutil.copytree(Path(__file__).resolve().parents[1]/"custom_components"/DOMAIN,dest)
        hass = HomeAssistant(config_dir)
        from homeassistant import loader
        loader.async_setup(hass)
        from homeassistant.helpers import entity, frame, area_registry, category_registry, device_registry, entity_registry, floor_registry, issue_registry, label_registry, restore_state
        frame.async_setup(hass)
        entity.async_setup(hass)
        device_registry.async_setup(hass)
        hass.config_entries = ConfigEntries(hass,{})
        await hass.config_entries.async_initialize()
        for registry in (area_registry, category_registry, device_registry, entity_registry, floor_registry, issue_registry, label_registry, restore_state):
            await registry.async_load(hass)
        now = datetime.now(TZ).replace(hour=0,minute=0,second=0,microsecond=0).astimezone(UTC)
        data={now+timedelta(hours=i):Radiation(500 if 8 <= (now+timedelta(hours=i)).astimezone(TZ).hour <= 17 else 0,20,40) for i in range(168)}
        local={k:Weather("მზიანი",20,5) for k in data}
        with patch(f"custom_components.{DOMAIN}.coordinator.fetch_sources", AsyncMock(return_value=(data,data,local))), patch(f"custom_components.{DOMAIN}.config_flow.fetch_sources", AsyncMock(return_value=(data,data,local))), patch(f"custom_components.{DOMAIN}.config_flow.async_get_clientsession", return_value=None), patch(f"custom_components.{DOMAIN}.coordinator.async_get_clientsession", return_value=None):
            assert await async_setup_component(hass,DOMAIN,{})
            result=await hass.config_entries.flow.async_init(DOMAIN,context={"source":"user"})
            assert result["type"]=="form",result
            result=await hass.config_entries.flow.async_configure(result["flow_id"],INPUT)
            assert result["type"]=="create_entry",result
            await hass.async_block_till_done()
            entry=result["result"]
            assert entry.state is ConfigEntryState.LOADED,entry.state
            states=hass.states.async_all("sensor")
            assert len(states)==16,[(s.entity_id,s.state) for s in states]
            assert all(s.state not in ("unavailable","unknown") for s in states), [(s.entity_id,s.state) for s in states]
            from custom_components.georgia_solar_forecast.energy import async_get_solar_forecast
            result=await async_get_solar_forecast(hass,entry.entry_id)
            assert len(result["wh_hours"])==168
            response=await hass.services.async_call(DOMAIN,"get_forecast",{"hours":2},blocking=True,return_response=True)
            assert len(response["forecast"])==2,response
            assert await hass.config_entries.async_unload(entry.entry_id)
            await hass.async_block_till_done()
            print("HA core: config flow, load, 16 sensors, native Energy forecast, read-only action, unload: PASS")
        await hass.async_stop(force=True)

if __name__=="__main__":
    asyncio.run(main())
