"""The SmartThings coordinator: errors, rejected tokens and token updates."""

from unittest.mock import AsyncMock, Mock, patch

from aiohttp import ClientResponseError
from homeassistant.config_entries import SOURCE_REAUTH
from homeassistant.core import HomeAssistant
import pytest

# registers the reauth flow, as loading the integration does
from custom_components.samsungtv_smart import config_flow  # noqa: F401
from custom_components.samsungtv_smart.coordinator import SmartThingsCoordinator

from .conftest import make_entry


def http_error(status: int) -> ClientResponseError:
    return ClientResponseError(Mock(), (), status=status)


def coordinator(hass: HomeAssistant, error=None, **data) -> SmartThingsCoordinator:
    entry = make_entry(api_key="token", device_id="st-device-1", **data)
    entry.add_to_hass(hass)
    coord = SmartThingsCoordinator(hass, entry, dict(entry.data), Mock())
    coord.st.async_device_update = AsyncMock(side_effect=error)
    return coord


def reauth_flows(hass: HomeAssistant) -> list:
    return [
        flow
        for flow in hass.config_entries.flow.async_progress()
        if flow["context"]["source"] == SOURCE_REAUTH
    ]


async def test_update(hass: HomeAssistant) -> None:
    """A refresh reads SmartThings, with channel info unless turned off."""
    coord = coordinator(hass)
    await coord.async_refresh()
    assert coord.last_update_success
    coord.st.async_device_update.assert_awaited_once_with(True)

    hass.config_entries.async_update_entry(
        coord.config_entry, options={"use_st_channel_info": False}
    )
    await coord.async_refresh()
    coord.st.async_device_update.assert_awaited_with(False)


async def test_rejected_token_starts_reauth(hass: HomeAssistant) -> None:
    """A 401 for the user's token starts one re-authentication and stops polling."""
    coord = coordinator(hass, http_error(401))
    coord.async_add_listener(lambda: None)
    await coord.async_refresh()
    await hass.async_block_till_done()
    assert not coord.last_update_success
    assert len(reauth_flows(hass)) == 1
    await coord.async_refresh()
    await hass.async_block_till_done()
    assert len(reauth_flows(hass)) == 1


@pytest.mark.parametrize("error", [http_error(500), http_error(429), TimeoutError()])
async def test_other_errors_do_not_start_reauth(hass: HomeAssistant, error) -> None:
    """Only a rejected token asks for a new one."""
    coord = coordinator(hass, error)
    await coord.async_refresh()
    await hass.async_block_till_done()
    assert not coord.last_update_success
    assert not reauth_flows(hass)


async def test_smartthings_integration_token_is_not_reauthenticated(
    hass: HomeAssistant, caplog
) -> None:
    """A token from the SmartThings integration is left to that integration."""
    with patch(
        "custom_components.samsungtv_smart.get_smartthings_api_key",
        return_value="token",
    ):
        coord = coordinator(hass, http_error(401), st_entry_unique_id="st-entry")
        await coord.async_refresh()
        await hass.async_block_till_done()
    assert not reauth_flows(hass)
    assert "SmartThings integration" in caplog.text


async def test_smartthings_integration_token_is_followed(
    hass: HomeAssistant, freezer
) -> None:
    """A new token of the SmartThings integration is used and saved, read twice an hour."""
    coord = coordinator(hass, st_entry_unique_id="st-entry")
    with patch(
        "custom_components.samsungtv_smart.get_smartthings_api_key",
        return_value="new-token",
    ) as get_key:
        assert coord._get_api_key() == "new-token"
        assert coord.config_entry.data["api_key"] == "new-token"
        coord._get_api_key()
        assert get_key.call_count == 1

        # a rejected token is read again at once
        coord.st.async_device_update.side_effect = http_error(401)
        await coord.async_refresh()
        coord._get_api_key()
        assert get_key.call_count == 2


async def test_media_player_uses_coordinator(
    hass: HomeAssistant, mock_ws, tv_http
) -> None:
    """The media player shows new SmartThings data, and TV events ask for a refresh."""
    from homeassistant.setup import async_setup_component

    from custom_components.samsungtv_smart.const import DOMAIN

    entry = make_entry(api_key="token", device_id="st-device-1")
    entry.add_to_hass(hass)
    with patch(
        "custom_components.samsungtv_smart.api.smartthings.SmartThingsTV"
        ".async_device_update"
    ) as update:
        assert await async_setup_component(hass, DOMAIN, {})
        await hass.async_block_till_done()
        coord = entry.runtime_data.st_coordinator
        assert update.await_count == 1  # at setup, not again in the first update

        entity = list(hass.data["entity_components"]["media_player"].entities)[0]
        with patch.object(coord, "async_request_refresh", AsyncMock()) as refresh:
            entity._status_changed_callback()
            await hass.async_block_till_done()
        refresh.assert_awaited_once()

        with patch.object(entity, "async_write_ha_state") as write:
            coord.async_update_listeners()
        write.assert_called_once()
