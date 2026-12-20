"""The config flow: adding and reconfiguring a TV."""

from unittest.mock import patch

from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest

from custom_components.samsungtv_smart.const import CONF_WS_NAME, DOMAIN, RESULT_SUCCESS

from .conftest import DEVICE_ID, HOST, MAC, NAME, make_entry

NEW_TOKEN = "87654321"


def _connect_ok(self):
    """Stand in for a websocket connection the TV accepts on port 8002."""
    self._ping_port = 0
    self._ws_port = 8002
    self._ws_token = NEW_TOKEN
    return RESULT_SUCCESS


@pytest.fixture
def mock_connect():
    with patch(
        "custom_components.samsungtv_smart.SamsungTVInfo._try_connect_ws",
        autospec=True,
        side_effect=_connect_ok,
    ) as connect:
        yield connect


@pytest.fixture(autouse=True)
def no_setup():
    with patch(
        "custom_components.samsungtv_smart.async_setup_entry", return_value=True
    ):
        yield


async def test_user_flow(hass: HomeAssistant, mock_connect, tv_http) -> None:
    """A TV is added with the details it reports."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST, CONF_NAME: NAME}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == NAME
    assert result["result"].unique_id == DEVICE_ID
    data = result["data"]
    assert data[CONF_HOST] == HOST
    assert data[CONF_PORT] == 8002
    assert data[CONF_TOKEN] == NEW_TOKEN
    assert data[CONF_WS_NAME] == NAME
    assert data["mac"] == MAC


async def test_user_flow_websocket_name_follows_retries(
    hass: HomeAssistant, tv_http
) -> None:
    """The name shown on the TV is the one from the last submission."""
    hass.config.location_name = "Home"
    with patch(
        "custom_components.samsungtv_smart.SamsungTVInfo._try_connect_ws",
        autospec=True,
        side_effect=["not_successful", RESULT_SUCCESS],
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_HOST: HOST, CONF_NAME: NAME, "use_ha_name_for_ws": True},
        )
        assert result["errors"] == {"base": "not_successful"}
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_HOST: HOST, CONF_NAME: "Bedroom TV", "use_ha_name_for_ws": False},
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_WS_NAME] == "Bedroom TV"


async def test_user_flow_already_configured(hass: HomeAssistant) -> None:
    """A TV can't be added twice."""
    make_entry().add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST, CONF_NAME: NAME}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reconfigure_same_host(hass: HomeAssistant, mock_connect) -> None:
    """Reconfiguring may keep the TV's address."""
    entry = make_entry()
    entry.add_to_hass(hass)

    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_TOKEN] == NEW_TOKEN


async def test_reconfigure_to_other_entry_host(
    hass: HomeAssistant, mock_connect
) -> None:
    """Another entry's address can't be taken over."""
    entry = make_entry()
    entry.add_to_hass(hass)
    other = make_entry(host="192.0.2.21")
    other._unique_id = "other"  # noqa: SLF001
    other.add_to_hass(hass)

    result = await other.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert other.data[CONF_HOST] == "192.0.2.21"
