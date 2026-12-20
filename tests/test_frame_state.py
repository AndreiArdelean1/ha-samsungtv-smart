"""Tests for Frame TV state: TV mode, Art Mode across reconnects and standby."""

from datetime import timedelta
import json
from unittest.mock import AsyncMock, Mock, patch

from homeassistant.components.media_player import MediaPlayerState
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNKNOWN
import pytest

from custom_components.samsungtv_smart.api import samsungws
from custom_components.samsungtv_smart.api.samsungws import ArtModeStatus, SamsungTVWS
from custom_components.samsungtv_smart.media_player import (
    ATTR_ART_MODE_STATUS,
    ATTR_TV_MODE,
    TV_MODE_ART,
    TV_MODE_TV,
    SamsungTVDevice,
)

FRAME_INFO = {"device": {"FrameTVSupport": "true", "PowerState": "on"}}


def frame(power_state="on", art_status=ArtModeStatus.Off):
    """Build a Frame TV entity without starting any connection."""
    device = SamsungTVDevice.__new__(SamsungTVDevice)
    device._host = "192.0.2.1"
    device._st = None
    device._state = MediaPlayerState.OFF
    info = json.loads(json.dumps(FRAME_INFO))
    if power_state is not None:
        info["device"]["PowerState"] = power_state
    else:
        del info["device"]["PowerState"]
    device._device_info = info
    device._ws = SamsungTVWS(device._host)
    device._ws._artmode_status = art_status
    return device


async def check(device, power_state):
    """Run a status check with the REST API reporting power_state."""
    info = json.loads(json.dumps(device._device_info))
    info["device"]["PowerState"] = power_state
    with patch.object(device, "_async_load_device_info", return_value=info):
        return await device._check_status()


@pytest.mark.parametrize(
    ("power_state", "art_status", "expected"),
    [
        ("on", ArtModeStatus.On, TV_MODE_ART),
        ("on", ArtModeStatus.Off, TV_MODE_TV),
        ("on", ArtModeStatus.Unavailable, STATE_UNKNOWN),
        ("standby", ArtModeStatus.On, STATE_OFF),
        ("standby", ArtModeStatus.Off, STATE_OFF),
        ("off", ArtModeStatus.On, STATE_OFF),
    ],
)
async def test_tv_mode(power_state, art_status, expected):
    """tv_mode tells TV, art and off apart; standby art status is ignored."""
    device = frame(power_state, art_status)
    await check(device, power_state)
    attrs = device.extra_state_attributes
    assert attrs[ATTR_TV_MODE] == expected


async def test_tv_mode_without_power_state():
    """A Frame without PowerState goes by the media player state."""
    device = frame(None, ArtModeStatus.On)
    device._ws._is_connected = False
    with patch.object(device, "_async_load_device_info", AsyncMock()):
        await device._check_status()
    assert device._power_state is None
    assert device.extra_state_attributes[ATTR_TV_MODE] == TV_MODE_ART
    device._state = MediaPlayerState.ON
    assert device.extra_state_attributes[ATTR_TV_MODE] == TV_MODE_TV


async def test_no_tv_mode_for_other_tvs():
    """Only Frame TVs get the tv_mode attribute."""
    device = frame()
    device._device_info["device"]["FrameTVSupport"] = "false"
    assert ATTR_TV_MODE not in device.extra_state_attributes


async def test_art_mode_kept_while_channel_reconnects():
    """A brief unavailable Art channel keeps the last mode while the TV is on."""
    device = frame("on", ArtModeStatus.On)
    assert await check(device, "on") is False

    device._ws._artmode_status = ArtModeStatus.Unavailable
    assert await check(device, "on") is False
    attrs = device.extra_state_attributes
    assert attrs[ATTR_ART_MODE_STATUS] == STATE_ON
    assert attrs[ATTR_TV_MODE] == TV_MODE_ART


async def test_art_mode_forgotten_in_standby():
    """Standby clears the remembered mode, so waking up shows unknown."""
    device = frame("on", ArtModeStatus.On)
    await check(device, "on")
    device._ws._artmode_status = ArtModeStatus.Unavailable
    await check(device, "standby")
    await check(device, "on")
    assert device.extra_state_attributes[ATTR_ART_MODE_STATUS] == STATE_UNKNOWN


async def test_device_info_loaded_when_missing(freezer):
    """Device info is fetched when HA started with the TV unreachable, at most once a minute."""
    device = frame()
    device._device_info = None
    device._ws._is_connected = False
    load = AsyncMock(return_value=None)
    with patch.object(device, "_async_load_device_info", load):
        await device._check_status()
        await device._check_status()
        assert load.await_count == 1
        freezer.tick(timedelta(seconds=61))
        await device._check_status()
        assert load.await_count == 2


async def test_set_art_mode_wakes_sleeping_frame():
    """Art Mode from standby powers the Frame on asking for Art Mode."""
    device = frame("standby", ArtModeStatus.On)
    await check(device, "standby")
    with patch.object(device, "_async_turn_on", AsyncMock()) as turn_on:
        await device.async_set_art_mode()
    turn_on.assert_awaited_once_with(True)


async def test_power_on_ignores_art_status_in_standby():
    """A stale "art on" in standby must not make turn on send a toggle and stop."""
    device = frame("standby", ArtModeStatus.On)
    device._power_state = "standby"
    device._end_of_power_on = None
    device._end_of_power_off = None
    device._use_mute_check = False
    device._attr_state = None
    device.entity_id = "media_player.frame"
    sent = []

    async def send(cmd, *args, **kwargs):
        sent.append(cmd)
        return True

    with (
        patch.object(device, "async_send_command", side_effect=send),
        patch.object(SamsungTVDevice, "state", MediaPlayerState.OFF),
        patch.object(device._ws, "set_power_on_request") as power_request,
    ):
        assert await device._async_power_on() is True
    assert sent == ["KEY_POWER"]
    power_request.assert_called_once_with(False)


def test_art_status_polled_while_channel_up(freezer):
    """The Art channel is asked for its status every ART_STATUS_INTERVAL seconds."""
    ws = SamsungTVWS("192.0.2.1")
    ws._artmode_status = ArtModeStatus.Off
    ws._ws_art = Mock()
    ws._ws_send = Mock()
    ws._last_art_ping = samsungws.aware_utcnow()
    ws._check_art_mode()
    assert ws._ws_send.call_count == 1

    ws._check_art_mode()
    assert ws._ws_send.call_count == 1

    freezer.tick(timedelta(seconds=samsungws.ART_STATUS_INTERVAL))
    ws._last_art_ping = samsungws.aware_utcnow()
    ws._check_art_mode()
    assert ws._ws_send.call_count == 2


def test_art_status_change_notifies():
    """A new Art Mode status updates the entity at once, an unchanged one doesn't."""
    ws = SamsungTVWS("192.0.2.1")
    ws._artmode_status = ArtModeStatus.Off
    callback = Mock()
    ws.register_status_callback(callback)
    message = {"data": json.dumps({"event": "artmode_status", "value": "on"})}
    ws._handle_artmode_status(message)
    ws._handle_artmode_status(message)
    callback.assert_called_once_with()
