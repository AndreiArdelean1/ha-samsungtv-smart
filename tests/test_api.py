"""The clients for the TV's websocket, UPnP and SmartThings APIs."""

import json
import re
import threading
import time
from unittest.mock import patch

from aiohttp import ClientResponseError
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.setup import async_setup_component
import pytest

from custom_components.samsungtv_smart.api import samsungws
from custom_components.samsungtv_smart.api.smartthings import (
    API_DEVICES,
    InvalidSmartThingsPictureMode,
    SmartThingsTV,
    STStatus,
    _command,
)
from custom_components.samsungtv_smart.api.upnp import SamsungUPnP
from custom_components.samsungtv_smart.const import DOMAIN
from custom_components.samsungtv_smart.logo import _find_best_match

from .conftest import DEVICE_ID, HOST, make_entry


def test_smartthings_command_is_json() -> None:
    """Command bodies are JSON, whatever the arguments hold."""
    body = json.loads(
        _command({"capability": "tvChannel", "command": "setTvChannel"}, ["it's 5"])
    )
    assert body == {
        "commands": [
            {
                "component": "main",
                "capability": "tvChannel",
                "command": "setTvChannel",
                "arguments": ["it's 5"],
            }
        ]
    }


async def test_smartthings_null_values(hass: HomeAssistant, aioclient_mock) -> None:
    """Attributes reported as null, or a numeric volume, don't break the update."""
    device = f"{API_DEVICES}/{DEVICE_ID}"
    aioclient_mock.get(f"{device}/health", json={"state": "ONLINE"})
    aioclient_mock.post(f"{device}/commands", json={})
    aioclient_mock.get(
        f"{device}/states",
        json={
            "main": {
                "volume": {"value": 15},
                "mute": None,
                "inputSource": {"value": None},
                "tvChannel": {"value": None},
                "tvChannelName": {"value": None},
            }
        },
    )
    st_tv = SmartThingsTV("key", DEVICE_ID, session=async_get_clientsession(hass))
    await st_tv.async_device_update()

    assert st_tv.volume == 0.15
    assert st_tv.source == ""
    assert st_tv.channel == ""
    assert st_tv.channel_name == ""
    assert st_tv.muted is False
    refresh = next(call for call in aioclient_mock.mock_calls if call[0] == "POST")
    assert json.loads(refresh[2])["commands"][0]["command"] == "refresh"


async def test_upnp_url_is_escaped(hass: HomeAssistant, aioclient_mock) -> None:
    """A url with & is sent escaped in the SOAP request."""
    aioclient_mock.post(re.compile(r"^http://192\.0\.2\.20:9197/"), text="<ok/>")
    upnp = SamsungUPnP(HOST, async_get_clientsession(hass))
    url = "http://example.com/video.mp4?a=1&b=<2>"

    assert await upnp.async_set_current_media(url)
    body = aioclient_mock.mock_calls[0][2]
    assert (
        "<CurrentURI>http://example.com/video.mp4?a=1&amp;b=&lt;2&gt;</CurrentURI>"
        in body
    )


async def test_upnp_invalid_xml(hass: HomeAssistant, aioclient_mock) -> None:
    """An invalid answer reads as unknown."""
    aioclient_mock.post(re.compile(r"^http://192\.0\.2\.20:9197/"), text="<not xml")
    upnp = SamsungUPnP(HOST, async_get_clientsession(hass))
    assert await upnp.async_get_volume() is None
    assert await upnp.async_get_mute() is None


def test_websocket_stop_poll_stops_running_thread() -> None:
    """stop_poll ends a running ping thread."""
    remote = samsungws.SamsungTVWS(HOST)
    with patch.object(samsungws.Ping, "ping", return_value=False):
        remote.start_poll()
        thread = remote._ping_thread
        assert thread.is_alive()
        remote.stop_poll()
    assert not thread.is_alive()
    assert remote._ping_thread is None


def test_websocket_ping_thread_survives_errors() -> None:
    """An error while checking the TV doesn't end the ping thread."""
    remote = samsungws.SamsungTVWS(HOST)
    checked = threading.Event()

    def fail(*_):
        checked.set()
        raise RuntimeError("boom")

    with patch.object(samsungws.Ping, "ping", side_effect=fail):
        remote.start_poll()
        assert checked.wait(2)
        time.sleep(0.1)
        assert remote._ping_thread.is_alive()
        remote.stop_poll()


def test_websocket_tokens_are_redacted() -> None:
    """Tokens don't reach the log."""
    message = {"event": "ms.channel.connect", "data": {"token": "secret", "id": "1"}}
    assert "secret" not in str(samsungws._redact(message))
    assert samsungws._redact(message)["data"]["id"] == "1"
    url = "wss://tv:8002/api/v2/channels/samsung.remote.control?name=SA%3D%3D&token=secret"
    assert "secret" not in samsungws._redact_url(url)


@pytest.mark.parametrize(
    "response",
    [{"data": {"id": "1", "clients": None}}, {"data": {"id": "1"}}],
)
def test_websocket_connect_without_clients(response) -> None:
    """A connect message without clients is not ours, and doesn't raise."""
    assert not samsungws.SamsungTVWS(HOST)._check_conn_id(response["data"])


def test_logo_best_match() -> None:
    """The closest logo name wins."""
    match = _find_best_match("bbc one", {"bbc three": "/3.png", "bbc one": "/1.png"})
    assert match["path"] == "/1.png"
    assert match["ratio"] == 1


async def test_remote_sends_keys_to_media_player(
    hass: HomeAssistant, mock_ws, tv_http
) -> None:
    """remote.send_command sends the keys through the media player."""
    make_entry().add_to_hass(hass)
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    remote = er.async_get(hass).async_get_entity_id("remote", DOMAIN, DEVICE_ID)

    with patch(
        "custom_components.samsungtv_smart.media_player.SamsungTVWS.send_key",
        return_value=True,
    ) as send_key:
        await hass.services.async_call(
            "remote",
            "send_command",
            {"entity_id": remote, "command": ["KEY_UP", "KEY_ENTER"], "num_repeats": 2},
            blocking=True,
        )
    keys = [call.args[0] for call in send_key.call_args_list]
    assert keys == ["KEY_UP", "KEY_ENTER", "KEY_UP", "KEY_ENTER"]


def _mode_states(as_json_string: bool) -> dict:
    """SmartThings states with picture and sound modes, as a 2024 Frame TV has."""
    picture_map = [
        {"id": "modeDynamic", "name": "Dynamisch"},
        {"id": "modeStandard", "name": "Standaard"},
    ]
    sound_map = [{"id": "modeStandard", "name": "Standaard"}]

    def value(item):
        return {"value": json.dumps(item) if as_json_string else item}

    return {
        "main": {
            "pictureMode": {"value": "Standaard"},
            "supportedPictureModes": value(["Dynamisch", "Standaard"]),
            "supportedPictureModesMap": value(picture_map),
            "soundMode": {"value": "Standaard"},
            "supportedSoundModes": value([]),
            "supportedSoundModesMap": value(sound_map),
        }
    }


@pytest.mark.parametrize(
    ("capabilities", "picture_capability", "sound_capability"),
    [
        # 2017-2023 TVs: the custom capabilities, also when both are present
        (
            ["switch", "custom.picturemode", "custom.soundmode"],
            "custom.picturemode",
            "custom.soundmode",
        ),
        (
            ["custom.picturemode", "samsungvd.pictureMode", "custom.soundmode"],
            "custom.picturemode",
            "custom.soundmode",
        ),
        # 2024 Frame TV: only the samsungvd capabilities
        (
            ["switch", "samsungvd.pictureMode", "samsungvd.soundMode"],
            "samsungvd.pictureMode",
            "samsungvd.soundMode",
        ),
    ],
)
@pytest.mark.parametrize("as_json_string", [False, True])
async def test_smartthings_mode_capability(
    hass: HomeAssistant,
    aioclient_mock,
    capabilities,
    picture_capability,
    sound_capability,
    as_json_string,
) -> None:
    """Modes are set by name with the capability the TV has."""
    device = f"{API_DEVICES}/{DEVICE_ID}"
    aioclient_mock.get(f"{device}/health", json={"state": "ONLINE"})
    aioclient_mock.post(f"{device}/commands", json={})
    aioclient_mock.get(f"{device}/states", json=_mode_states(as_json_string))
    aioclient_mock.get(
        device,
        json={
            "components": [
                {"id": "main", "capabilities": [{"id": cap} for cap in capabilities]}
            ]
        },
    )
    st_tv = SmartThingsTV("key", DEVICE_ID, session=async_get_clientsession(hass))
    await st_tv.async_device_update()
    assert st_tv.picture_mode_list == ["Dynamisch", "Standaard"]
    assert st_tv.sound_mode_list == ["Standaard"]

    await st_tv.async_set_picture_mode("modeDynamic")
    await st_tv.async_set_sound_mode("Standaard")
    with pytest.raises(InvalidSmartThingsPictureMode):
        await st_tv.async_set_picture_mode("Vivid")

    commands = [
        json.loads(call[2])["commands"][0]
        for call in aioclient_mock.mock_calls
        if call[0] == "POST"
        and json.loads(call[2])["commands"][0]["command"] != "refresh"
    ]
    assert commands == [
        {
            "component": "main",
            "capability": picture_capability,
            "command": "setPictureMode",
            "arguments": ["Dynamisch"],
        },
        {
            "component": "main",
            "capability": sound_capability,
            "command": "setSoundMode",
            "arguments": ["Standaard"],
        },
    ]
    assert st_tv.picture_mode == "Dynamisch"
    # the capabilities are read once
    assert sum(1 for call in aioclient_mock.mock_calls if str(call[1]) == device) == 1


async def test_smartthings_switch_off_means_off(
    hass: HomeAssistant, aioclient_mock
) -> None:
    """A TV online in the cloud but with its switch off is off."""
    device = f"{API_DEVICES}/{DEVICE_ID}"
    aioclient_mock.get(f"{device}/health", json={"state": "ONLINE"})
    aioclient_mock.post(f"{device}/commands", json={})
    aioclient_mock.get(
        f"{device}/states",
        json={"main": {"switch": {"value": "off"}, "volume": {"value": 15}}},
    )
    st_tv = SmartThingsTV("key", DEVICE_ID, session=async_get_clientsession(hass))
    await st_tv.async_device_update()
    assert st_tv.state is STStatus.STATE_OFF


async def test_smartthings_rate_limit_pauses_updates(
    hass: HomeAssistant, aioclient_mock, freezer
) -> None:
    """After HTTP 429 the client waits for Retry-After before asking again."""
    device = f"{API_DEVICES}/{DEVICE_ID}"
    aioclient_mock.get(f"{device}/health", status=429, headers={"Retry-After": "30"})
    st_tv = SmartThingsTV("key", DEVICE_ID, session=async_get_clientsession(hass))
    await st_tv.async_device_update()
    assert st_tv.state is STStatus.STATE_UNKNOWN
    assert aioclient_mock.call_count == 1

    freezer.tick(20)
    await st_tv.async_device_update()  # paused: no request
    assert aioclient_mock.call_count == 1

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{device}/health", json={"state": "OFFLINE"})
    freezer.tick(15)
    await st_tv.async_device_update()
    assert aioclient_mock.call_count == 1
    assert st_tv.state is STStatus.STATE_OFF


async def test_smartthings_rejected_token_is_raised(
    hass: HomeAssistant, aioclient_mock
) -> None:
    """A 401 on the health check reaches the caller, which asks for a new token."""
    device = f"{API_DEVICES}/{DEVICE_ID}"
    aioclient_mock.get(f"{device}/health", status=401)
    st_tv = SmartThingsTV("key", DEVICE_ID, session=async_get_clientsession(hass))
    with pytest.raises(ClientResponseError) as err:
        await st_tv.async_device_update()
    assert err.value.status == 401
    assert st_tv.state is STStatus.STATE_UNKNOWN
