"""Setting up, updating and removing the integration."""

from unittest.mock import patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component

from custom_components.samsungtv_smart.const import (
    CONF_APP_LIST,
    DOMAIN,
)
from custom_components.samsungtv_smart.diagnostics import (
    async_get_config_entry_diagnostics,
)

from .conftest import DEVICE_ID, HOST, MAC, TOKEN, make_entry


async def _setup(hass: HomeAssistant, entry) -> None:
    entry.add_to_hass(hass)
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()


async def test_setup_and_unload(hass: HomeAssistant, mock_ws, tv_http) -> None:
    """The TV gets a media player and a remote; unloading stops polling."""
    start_poll, stop_poll = mock_ws
    entry = make_entry()
    await _setup(hass, entry)

    assert entry.state is ConfigEntryState.LOADED
    registry = er.async_get(hass)
    media_player = registry.async_get_entity_id("media_player", DOMAIN, DEVICE_ID)
    remote = registry.async_get_entity_id("remote", DOMAIN, DEVICE_ID)
    assert media_player and remote
    assert hass.states.get(media_player).state == "on"
    assert hass.states.get(media_player).attributes["ip_address"] == HOST
    start_poll.assert_called_once()

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED
    stop_poll.assert_called_once()


async def test_options_update_reaches_entity(
    hass: HomeAssistant, mock_ws, tv_http
) -> None:
    """Changed options apply to the entity without a reload."""
    entry = make_entry()
    await _setup(hass, entry)
    media_player = er.async_get(hass).async_get_entity_id(
        "media_player", DOMAIN, DEVICE_ID
    )
    assert "Netflix" not in hass.states.get(media_player).attributes["source_list"]

    hass.config_entries.async_update_entry(
        entry, options={CONF_APP_LIST: {"Netflix": "3201907018807"}}
    )
    await hass.async_block_till_done()
    await hass.services.async_call(
        "homeassistant", "update_entity", {"entity_id": media_player}, blocking=True
    )

    assert "Netflix" in hass.states.get(media_player).attributes["source_list"]
    assert entry.state is ConfigEntryState.LOADED


async def test_yaml_settings_and_diagnostics(
    hass: HomeAssistant, mock_ws, tv_http
) -> None:
    """Settings from configuration.yaml apply; diagnostics hide secrets."""
    entry = make_entry()
    entry.add_to_hass(hass)
    assert await async_setup_component(
        hass,
        DOMAIN,
        {DOMAIN: [{CONF_HOST: HOST, "broadcast_address": "192.0.2.255"}]},
    )
    await hass.async_block_till_done()
    assert entry.runtime_data.config["broadcast_address"] == "192.0.2.255"

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    text = str(diagnostics)
    for secret in (TOKEN, MAC, DEVICE_ID, "192.0.2.255"):
        assert secret not in text
    assert diagnostics["config_data"]["broadcast_address"] == "**REDACTED**"
    assert diagnostics["entry"]["data"][CONF_TOKEN] == "**REDACTED**"
    assert diagnostics["device"]["entities"]


async def test_duplicate_yaml_hosts_are_rejected_without_dns(
    hass: HomeAssistant,
) -> None:
    """Hosts are compared as written; nothing is resolved in the event loop."""
    with patch("socket.gethostbyname", side_effect=AssertionError):
        assert not await async_setup_component(
            hass, DOMAIN, {DOMAIN: [{CONF_HOST: HOST}, {CONF_HOST: HOST}]}
        )
