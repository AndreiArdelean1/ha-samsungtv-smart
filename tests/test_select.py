"""The picture mode select follows the media player and sets the mode through it."""

from unittest.mock import AsyncMock, patch

from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
import pytest

from custom_components.samsungtv_smart.const import DOMAIN

from .conftest import DEVICE_ID, NAME, make_entry

MODES = ["Standard", "Movie", "Dynamic"]


async def _setup(hass: HomeAssistant, entry):
    entry.add_to_hass(hass)
    with patch(
        "custom_components.samsungtv_smart.media_player.SamsungTVDevice.async_update"
    ):
        assert await async_setup_component(hass, "homeassistant", {})
        assert await async_setup_component(hass, DOMAIN, {})
        await hass.async_block_till_done()
    registry = er.async_get(hass)
    return (
        registry.async_get_entity_id("media_player", DOMAIN, DEVICE_ID),
        registry.async_get_entity_id("select", DOMAIN, f"{DEVICE_ID}_picture_mode"),
    )


def _report(hass: HomeAssistant, media_player: str, state: str, **attributes):
    """Stand in for a media player update with what SmartThings reports."""
    hass.states.async_set(media_player, state, attributes)


@pytest.fixture
def st_entry():
    return make_entry(api_key="token", device_id="st-device-1")


async def test_select_follows_media_player(
    hass: HomeAssistant, mock_ws, tv_http, st_entry
) -> None:
    """Options and current mode come from the media player's attributes."""
    media_player, select = await _setup(hass, st_entry)
    assert select is not None
    assert hass.states.get(select).state == STATE_UNAVAILABLE

    _report(hass, media_player, "on", picture_mode="Movie", picture_mode_list=MODES)
    await hass.async_block_till_done()
    state = hass.states.get(select)
    assert state.state == "Movie"
    assert state.attributes["options"] == MODES
    assert state.attributes["friendly_name"] == f"{NAME} Picture mode"

    _report(hass, media_player, "off")
    await hass.async_block_till_done()
    assert hass.states.get(select).state == STATE_UNAVAILABLE


async def test_select_sets_picture_mode(
    hass: HomeAssistant, mock_ws, tv_http, st_entry
) -> None:
    """Selecting an option calls the media player's picture mode action."""
    media_player, select = await _setup(hass, st_entry)
    _report(hass, media_player, "on", picture_mode="Movie", picture_mode_list=MODES)
    await hass.async_block_till_done()

    with patch(
        "custom_components.samsungtv_smart.media_player.SamsungTVDevice"
        ".async_select_picture_mode",
        AsyncMock(),
    ) as set_mode:
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": select, "option": "Dynamic"},
            blocking=True,
        )
    set_mode.assert_awaited_once_with(picture_mode="Dynamic")
    assert hass.states.get(select).state == "Dynamic"


async def test_no_select_without_smartthings(
    hass: HomeAssistant, mock_ws, tv_http
) -> None:
    """A TV without SmartThings has no picture mode to select."""
    _, select = await _setup(hass, make_entry())
    assert select is None
