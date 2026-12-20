"""The media player asks for a new SmartThings token when it is rejected."""

from unittest.mock import AsyncMock, Mock

from aiohttp import ClientResponseError
import pytest

from custom_components.samsungtv_smart.media_player import SamsungTVDevice


def device_with_st(error: Exception | None, own_token: bool = True):
    """Build an entity whose SmartThings update fails with error."""
    device = SamsungTVDevice.__new__(SamsungTVDevice)
    device.hass = Mock()
    device.entity_id = "media_player.tv"
    device._entry = Mock()
    device._use_channel_info = True
    device._st_own_token = own_token
    device._st_reauth_started = False
    device._st = Mock()
    device._st.async_device_update = AsyncMock(side_effect=error)
    return device


def http_error(status: int) -> ClientResponseError:
    return ClientResponseError(Mock(), (), status=status)


async def test_rejected_token_starts_reauth_once():
    """A 401 starts one re-authentication, however many updates fail."""
    device = device_with_st(http_error(401))
    assert await device._async_st_update(no_throttle=True) is False
    assert await device._async_st_update(no_throttle=True) is False
    device._entry.async_start_reauth.assert_called_once_with(device.hass)


async def test_reauth_again_after_recovery():
    """After a successful update a new rejection asks again."""
    device = device_with_st(http_error(401))
    await device._async_st_update(no_throttle=True)
    device._st.async_device_update.side_effect = None
    assert await device._async_st_update(no_throttle=True) is True
    device._st.async_device_update.side_effect = http_error(401)
    await device._async_st_update(no_throttle=True)
    assert device._entry.async_start_reauth.call_count == 2


@pytest.mark.parametrize("error", [http_error(500), http_error(429), TimeoutError()])
async def test_other_errors_do_not_start_reauth(error):
    """Only a rejected token asks for a new one."""
    device = device_with_st(error)
    assert await device._async_st_update(no_throttle=True) is False
    device._entry.async_start_reauth.assert_not_called()


async def test_smartthings_integration_token_is_not_reauthenticated(caplog):
    """A token from the SmartThings integration is left to that integration."""
    device = device_with_st(http_error(401), own_token=False)
    await device._async_st_update(no_throttle=True)
    device._entry.async_start_reauth.assert_not_called()
    assert "SmartThings integration" in caplog.text
