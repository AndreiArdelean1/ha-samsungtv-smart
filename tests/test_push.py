"""Pushed changes from Home Assistant's SmartThings integration trigger a refresh."""

from unittest.mock import AsyncMock, Mock, patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.samsungtv_smart.coordinator import (
    ST_UPDATE_INTERVAL,
    ST_UPDATE_INTERVAL_WITH_PUSH,
    SmartThingsCoordinator,
)

from .conftest import make_entry

ST_DEVICE_ID = "st-device-1"


@pytest.fixture
def native(hass: HomeAssistant):
    """The TV in the SmartThings integration, with one entity."""
    st_entry = MockConfigEntry(domain="smartthings", unique_id="st-entry")
    st_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=st_entry.entry_id,
        identifiers={("smartthings", ST_DEVICE_ID)},
    )
    ent_reg = er.async_get(hass)
    ent_reg.async_get_or_create(
        "media_player",
        "smartthings",
        f"{ST_DEVICE_ID}_main",
        config_entry=st_entry,
        device_id=device.id,
        suggested_object_id="native_tv",
    )
    return st_entry, device


def coordinator(hass: HomeAssistant) -> SmartThingsCoordinator:
    entry = make_entry(api_key="token", device_id=ST_DEVICE_ID)
    entry.add_to_hass(hass)
    coord = SmartThingsCoordinator(hass, entry, dict(entry.data), Mock())
    coord.async_request_refresh = AsyncMock()
    return coord


async def test_pushed_change_refreshes(hass: HomeAssistant, native) -> None:
    """A state change of the TV's SmartThings entity refreshes, polling slows down."""
    coord = coordinator(hass)
    stop = coord.async_follow_smartthings_integration()
    assert coord.followed_entities == ["media_player.native_tv"]
    assert coord.update_interval == ST_UPDATE_INTERVAL_WITH_PUSH

    hass.states.async_set("media_player.native_tv", "on", {"volume_level": 0.2})
    await hass.async_block_till_done()
    coord.async_request_refresh.assert_awaited_once()

    stop()
    assert coord.update_interval == ST_UPDATE_INTERVAL
    hass.states.async_set("media_player.native_tv", "off")
    await hass.async_block_till_done()
    coord.async_request_refresh.assert_awaited_once()


async def test_without_smartthings_integration(hass: HomeAssistant) -> None:
    """Without the TV in the SmartThings integration, polling stays as it is."""
    coord = coordinator(hass)
    coord.async_follow_smartthings_integration()
    assert coord.followed_entities == []
    assert coord.update_interval == ST_UPDATE_INTERVAL


async def test_other_devices_are_ignored(hass: HomeAssistant, native) -> None:
    """Changes of other SmartThings devices don't refresh this TV."""
    st_entry, _ = native
    other = dr.async_get(hass).async_get_or_create(
        config_entry_id=st_entry.entry_id, identifiers={("smartthings", "other")}
    )
    er.async_get(hass).async_get_or_create(
        "switch",
        "smartthings",
        "other_switch",
        config_entry=st_entry,
        device_id=other.id,
        suggested_object_id="lamp",
    )
    coord = coordinator(hass)
    coord.async_follow_smartthings_integration()
    assert coord.followed_entities == ["media_player.native_tv"]
    hass.states.async_set("switch.lamp", "on")
    await hass.async_block_till_done()
    coord.async_request_refresh.assert_not_awaited()


async def test_entities_added_later_and_renamed(hass: HomeAssistant, native) -> None:
    """Entities added after setup are followed, and so are renamed ones."""
    st_entry, device = native
    ent_reg = er.async_get(hass)
    coord = coordinator(hass)
    coord.async_follow_smartthings_integration()

    ent_reg.async_get_or_create(
        "number",
        "smartthings",
        f"{ST_DEVICE_ID}_volume",
        config_entry=st_entry,
        device_id=device.id,
        suggested_object_id="native_volume",
    )
    await hass.async_block_till_done()
    assert coord.followed_entities == ["media_player.native_tv", "number.native_volume"]

    ent_reg.async_update_entity(
        "media_player.native_tv", new_entity_id="media_player.den"
    )
    await hass.async_block_till_done()
    assert coord.followed_entities == ["media_player.den", "number.native_volume"]

    hass.states.async_set("media_player.den", "on")
    await hass.async_block_till_done()
    coord.async_request_refresh.assert_awaited_once()


async def test_followed_from_setup(
    hass: HomeAssistant, native, mock_ws, tv_http
) -> None:
    """Setting up a TV with SmartThings follows the integration until unloaded."""
    from homeassistant.setup import async_setup_component

    from custom_components.samsungtv_smart.const import DOMAIN

    entry = make_entry(api_key="token", device_id=ST_DEVICE_ID)
    entry.add_to_hass(hass)
    with patch(
        "custom_components.samsungtv_smart.api.smartthings.SmartThingsTV"
        ".async_device_update"
    ):
        assert await async_setup_component(hass, DOMAIN, {})
        await hass.async_block_till_done()
        coord = entry.runtime_data.st_coordinator
        assert coord.followed_entities == ["media_player.native_tv"]
        assert await hass.config_entries.async_unload(entry.entry_id)
    assert coord.followed_entities == []
