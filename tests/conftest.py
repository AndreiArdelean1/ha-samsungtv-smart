"""Shared fixtures."""

from __future__ import annotations

import re
from unittest.mock import PropertyMock, patch

from homeassistant.const import CONF_HOST, CONF_MAC, CONF_NAME, CONF_PORT, CONF_TOKEN
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.samsungtv_smart.api.ipcontrol import (
    IPControlConnectionError,
    SamsungIPControl,
)
from custom_components.samsungtv_smart.const import (
    CONF_DEVICE_MODEL,
    CONF_WS_NAME,
    DOMAIN,
)

HOST = "192.0.2.20"
MAC = "aa:bb:cc:dd:ee:ff"
NAME = "Living room TV"
TOKEN = "12345678"
DEVICE_ID = "6a8b0f6c-0000-4000-8000-000000000001"

DEVICE_INFO = {
    "id": f"uuid:{DEVICE_ID}",
    "name": NAME,
    "device": {
        "id": f"uuid:{DEVICE_ID}",
        "modelName": "QE55Q80T",
        "wifiMac": MAC,
        "OS": "Tizen",
        "PowerState": "on",
        "FrameTVSupport": "false",
    },
}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Load the integration from custom_components/."""
    return


def _ip_control_off(_client, _port, _payload, _timeout):
    raise IPControlConnectionError("refused")


def _ip_control_port_closed(_client, _port) -> bool:
    return False


@pytest.fixture(autouse=True)
def no_ip_control():
    """By default the TV has IP Remote off: its IP Control ports are closed."""
    with (
        patch.object(SamsungIPControl, "_port_open", new=_ip_control_port_closed),
        patch.object(SamsungIPControl, "_post", new=_ip_control_off),
    ):
        yield


@pytest.fixture
def mock_ws():
    """Keep the websocket client from connecting to anything."""
    with (
        patch(
            "custom_components.samsungtv_smart.media_player.SamsungTVWS.start_poll"
        ) as start_poll,
        patch(
            "custom_components.samsungtv_smart.media_player.SamsungTVWS.stop_poll"
        ) as stop_poll,
        patch(
            "custom_components.samsungtv_smart.media_player.SamsungTVWS.is_connected",
            new_callable=PropertyMock,
            return_value=True,
        ),
    ):
        yield start_poll, stop_poll


@pytest.fixture
def tv_http(aioclient_mock):
    """Answer the TV's REST API; UPnP requests fail as with UPnP turned off."""
    aioclient_mock.get(
        re.compile(rf"^http://{re.escape(HOST)}:8001/api/v2/$"), json=DEVICE_INFO
    )
    aioclient_mock.post(
        re.compile(rf"^http://{re.escape(HOST)}:9197/"), exc=TimeoutError
    )
    return aioclient_mock


def make_entry(**data) -> MockConfigEntry:
    """Return a config entry for the TV."""
    return MockConfigEntry(
        domain=DOMAIN,
        title=NAME,
        unique_id=DEVICE_ID,
        data={
            CONF_HOST: HOST,
            CONF_NAME: NAME,
            CONF_PORT: 8002,
            CONF_TOKEN: TOKEN,
            CONF_WS_NAME: NAME,
            CONF_MAC: MAC,
            CONF_DEVICE_MODEL: "QE55Q80T",
            "id": DEVICE_ID,
            **data,
        },
    )
