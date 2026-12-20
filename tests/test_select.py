"""The picture mode select reads and sets the mode through SmartThings."""

from unittest.mock import AsyncMock, patch

from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
import pytest

from custom_components.samsungtv_smart.api.smartthings import STStatus
from custom_components.samsungtv_smart.const import DOMAIN

from .conftest import DEVICE_ID, NAME, make_entry

MODES = ["Standard", "Movie", "Dynamic"]
ST_TV = "custom_components.samsungtv_smart.api.smartthings.SmartThingsTV"


async def _setup(hass: HomeAssistant, entry):
    entry.add_to_hass(hass)
    with patch(
        "custom_components.samsungtv_smart.media_player.SamsungTVDevice.async_update"
    ):
        assert await async_setup_component(hass, "homeassistant", {})
        assert await async_setup_component(hass, DOMAIN, {})
        await hass.async_block_till_done()
    return er.async_get(hass).async_get_entity_id(
        "select", DOMAIN, f"{DEVICE_ID}_picture_mode"
    )


@pytest.fixture
def st_status():
    """SmartThings reports the TV with these picture modes."""
    status = {"state": STStatus.STATE_ON, "mode": "Movie"}

    async def update(self, *_args):
        self._state = status["state"]
        self._picture_mode = status["mode"]
        self._picture_mode_list = MODES

    with patch(f"{ST_TV}.async_device_update", autospec=True, side_effect=update):
        yield status


@pytest.fixture
def st_entry():
    return make_entry(api_key="token", device_id="st-device-1")


async def test_select_follows_smartthings(
    hass: HomeAssistant, mock_ws, tv_http, st_entry, st_status
) -> None:
    """Options and current mode come from SmartThings."""
    select = await _setup(hass, st_entry)
    state = hass.states.get(select)
    assert state.state == "Movie"
    assert state.attributes["options"] == MODES
    assert state.attributes["friendly_name"] == f"{NAME} Picture mode"

    st_status["state"] = STStatus.STATE_OFF
    await st_entry.runtime_data.st_coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(select).state == STATE_UNAVAILABLE


async def test_select_sets_picture_mode(
    hass: HomeAssistant, mock_ws, tv_http, st_entry, st_status
) -> None:
    """Selecting an option sends it to SmartThings."""
    select = await _setup(hass, st_entry)
    with (
        patch(f"{ST_TV}._async_send_command", AsyncMock()) as send,
        patch(f"{ST_TV}._async_load_capabilities", AsyncMock(return_value=set())),
    ):
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": select, "option": "Dynamic"},
            blocking=True,
        )
    send.assert_awaited_once()
    assert hass.states.get(select).state == "Dynamic"


async def test_no_select_without_smartthings(
    hass: HomeAssistant, mock_ws, tv_http
) -> None:
    """A TV without SmartThings has no picture mode to select."""
    assert await _setup(hass, make_entry()) is None
