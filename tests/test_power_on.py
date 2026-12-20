"""Power on behaviour of the media player."""

from __future__ import annotations

import re
from unittest.mock import PropertyMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
import pytest

from custom_components.samsungtv_smart.api.samsungws import ConnectionFailure
from custom_components.samsungtv_smart.const import DOMAIN

from .conftest import DEVICE_ID, DEVICE_INFO, HOST, MAC, make_entry

WS = "custom_components.samsungtv_smart.media_player.SamsungTVWS"


@pytest.fixture
def tv_off(aioclient_mock):
    """A TV in standby: websocket down, REST API reporting standby."""
    info = {**DEVICE_INFO, "device": {**DEVICE_INFO["device"], "PowerState": "standby"}}
    aioclient_mock.get(
        re.compile(rf"^http://{re.escape(HOST)}:8001/api/v2/$"), json=info
    )
    aioclient_mock.post(
        re.compile(rf"^http://{re.escape(HOST)}:9197/"), exc=TimeoutError
    )
    with (
        patch(f"{WS}.start_poll"),
        patch(f"{WS}.stop_poll"),
        patch(f"{WS}.is_connected", new_callable=PropertyMock, return_value=False),
    ):
        yield


async def _setup(hass: HomeAssistant) -> str:
    entry = make_entry()
    entry.add_to_hass(hass)
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    entity_id = er.async_get(hass).async_get_entity_id(
        "media_player", DOMAIN, DEVICE_ID
    )
    assert hass.states.get(entity_id).state == "off"
    return entity_id


async def _turn_on(hass: HomeAssistant, entity_id: str) -> None:
    await hass.services.async_call(
        "media_player", "turn_on", {"entity_id": entity_id}, blocking=True
    )


async def test_turn_on_falls_back_to_wol_when_handshake_fails(
    hass: HomeAssistant, tv_off
) -> None:
    """A refused websocket handshake must not stop Wake-on-LAN."""
    entity_id = await _setup(hass)
    with (
        patch(f"{WS}.send_key", side_effect=ConnectionFailure("refused")),
        patch(
            "custom_components.samsungtv_smart.media_player.send_magic_packet"
        ) as wol,
    ):
        await _turn_on(hass, entity_id)
    wol.assert_called_once()
    assert wol.call_args.args == (MAC,)


async def test_repeated_turn_on_sends_power_key_once(
    hass: HomeAssistant, tv_off
) -> None:
    """KEY_POWER toggles: a second turn_on while starting must not send it."""
    entity_id = await _setup(hass)
    with (
        patch(f"{WS}.send_key", return_value=True) as send_key,
        patch(f"{WS}.set_power_on_request"),
    ):
        await _turn_on(hass, entity_id)
        await _turn_on(hass, entity_id)
    keys = [call.args[0] for call in send_key.call_args_list]
    assert keys == ["KEY_POWER"]
