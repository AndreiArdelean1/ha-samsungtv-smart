"""Tuning channels, also digital sub-channels like 7.1."""

from unittest.mock import AsyncMock, Mock, patch

from homeassistant.components.media_player import MediaPlayerState
import pytest

from custom_components.samsungtv_smart.api.smartthings import STStatus
from custom_components.samsungtv_smart.media_player import (
    DEFAULT_APP,
    SamsungTVDevice,
)


class _ExecutorHass:
    """Run executor jobs inline."""

    async def async_add_executor_job(self, func, *args):
        return func(*args)


def tv(with_st: bool):
    """Build a TV entity showing live TV, with or without SmartThings."""
    device = SamsungTVDevice.__new__(SamsungTVDevice)
    device.hass = _ExecutorHass()
    device.entity_id = "media_player.tv"
    device._running_app = DEFAULT_APP
    device._state = MediaPlayerState.ON
    device._st = None
    if with_st:
        device._st = Mock()
        device._st.state = STStatus.STATE_ON
        device._st.async_send_command = AsyncMock()
    device.send_command = Mock(return_value=True)
    return device


def pressed(device) -> list[str]:
    return [call.args[0] for call in device.send_command.call_args_list]


@pytest.mark.parametrize(
    ("channel", "keys"),
    [
        ("5", ["KEY_5", "KEY_ENTER"]),
        ("123", ["KEY_1", "KEY_2", "KEY_3", "KEY_ENTER"]),
        ("7.1", ["KEY_7", "KEY_PLUS100", "KEY_1", "KEY_ENTER"]),
        ("12-3", ["KEY_1", "KEY_2", "KEY_PLUS100", "KEY_3", "KEY_ENTER"]),
    ],
)
async def test_channel_keys(channel, keys):
    """Whole channels press their digits as before; sub-channels add the dash key."""
    device = tv(with_st=False)
    with patch("custom_components.samsungtv_smart.media_player.sleep"):
        assert await device._async_set_channel(channel) is True
    assert pressed(device) == keys


@pytest.mark.parametrize("channel", ["5", "123", "7.1", "7-1"])
async def test_channel_smartthings(channel):
    """With SmartThings the channel is sent as written."""
    device = tv(with_st=True)
    assert await device._async_set_channel(channel) is True
    device._st.async_send_command.assert_awaited_once_with("selectchannel", channel)


@pytest.mark.parametrize(
    "channel", ["", "-5", "5.", ".1", "7..1", "7.1.2", "+5", " 5", "²", "abc", "7,1"]
)
@pytest.mark.parametrize("with_st", [False, True])
async def test_invalid_channels_are_rejected(channel, with_st):
    """Anything else sends nothing."""
    device = tv(with_st)
    assert await device._async_set_channel(channel) is False
    device.send_command.assert_not_called()
    if with_st:
        device._st.async_send_command.assert_not_called()
