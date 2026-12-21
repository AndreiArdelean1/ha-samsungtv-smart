"""The config flow: adding and reconfiguring a TV."""

from unittest.mock import patch

from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest

from custom_components.samsungtv_smart.api.ipcontrol import (
    IPControlTimeoutError,
    SamsungIPControl,
)
from custom_components.samsungtv_smart.const import (
    CONF_IP_CONTROL_PORT,
    CONF_IP_CONTROL_TOKEN,
    CONF_WS_NAME,
    DOMAIN,
    RESULT_SUCCESS,
)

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
    # IP Remote is off on this TV: no IP Control pairing
    assert CONF_IP_CONTROL_TOKEN not in data


async def _add_tv(hass: HomeAssistant):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST, CONF_NAME: NAME}
    )


async def test_user_flow_pairs_ip_control(
    hass: HomeAssistant, mock_connect, tv_http
) -> None:
    """With IP Remote on, IP Control is paired while the TV is added."""

    async def pair(client):
        client.token = "ip-token"
        return client.token

    with (
        patch.object(SamsungIPControl, "async_probe", return_value=1515),
        patch.object(SamsungIPControl, "async_pair", autospec=True, side_effect=pair),
    ):
        result = await _add_tv(hass)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_IP_CONTROL_PORT] == 1515
    assert result["data"][CONF_IP_CONTROL_TOKEN] == "ip-token"


async def test_user_flow_ip_control_not_allowed(
    hass: HomeAssistant, mock_connect, tv_http
) -> None:
    """A TV whose IP Control prompt isn't allowed is still added."""
    with (
        patch.object(SamsungIPControl, "async_probe", return_value=1516),
        patch.object(
            SamsungIPControl, "async_pair", side_effect=IPControlTimeoutError("slow")
        ),
    ):
        result = await _add_tv(hass)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert CONF_IP_CONTROL_TOKEN not in result["data"]
    # not asked again as soon as the entry is set up
    assert HOST in hass.data[DOMAIN]["ip_control_declined"]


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
    await hass.async_block_till_done()  # the reload, while setup is patched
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


def _ssdp_info(host: str = HOST):
    from homeassistant.helpers.service_info.ssdp import SsdpServiceInfo

    return SsdpServiceInfo(
        ssdp_usn=f"uuid:{DEVICE_ID}::urn:samsung.com:device:RemoteControlReceiver:1",
        ssdp_st="urn:samsung.com:device:RemoteControlReceiver:1",
        ssdp_location=f"http://{host}:7676/smp_15_",
        upnp={},
    )


async def test_ssdp_discovery_fills_in_the_form(
    hass: HomeAssistant, mock_connect, tv_http
) -> None:
    """A discovered TV opens the form with its address and name."""
    from homeassistant.config_entries import SOURCE_SSDP

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_SSDP}, data=_ssdp_info()
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    schema = {str(key): key for key in result["data_schema"].schema}
    assert schema[CONF_HOST].default() == HOST
    # the fixture's "device" has no name, so the model stands in for it
    assert schema[CONF_NAME].default() == "QE55Q80T"
    flow = hass.config_entries.flow.async_get(result["flow_id"])
    assert flow["context"]["title_placeholders"] == {"model": "QE55Q80T"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST, CONF_NAME: NAME}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == DEVICE_ID


async def test_ssdp_discovery_updates_a_moved_tv(
    hass: HomeAssistant, aioclient_mock
) -> None:
    """A configured TV found at a new address gets that address."""
    import re

    from .conftest import DEVICE_INFO

    new_host = "192.0.2.21"
    aioclient_mock.get(
        re.compile(rf"^http://{re.escape(new_host)}:8001/api/v2/$"), json=DEVICE_INFO
    )
    entry = make_entry()
    entry.add_to_hass(hass)

    from homeassistant.config_entries import SOURCE_SSDP

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_SSDP}, data=_ssdp_info(new_host)
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == new_host


async def test_ssdp_discovery_ignores_other_devices(
    hass: HomeAssistant, aioclient_mock
) -> None:
    """A device without the TV's REST API is not offered."""
    import re

    aioclient_mock.get(re.compile(r"^http://192\.0\.2\.30:8001/"), status=404)
    from homeassistant.config_entries import SOURCE_SSDP

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_SSDP}, data=_ssdp_info("192.0.2.30")
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_supported"


async def test_dhcp_updates_the_address(hass: HomeAssistant) -> None:
    """DHCP for a configured TV with a new address updates the entry."""
    from homeassistant.config_entries import SOURCE_DHCP
    from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo

    entry = make_entry()
    entry.add_to_hass(hass)
    with patch.object(hass.config_entries, "async_schedule_reload") as reload:
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": SOURCE_DHCP},
            data=DhcpServiceInfo(
                ip="192.0.2.22",
                hostname="tizen",
                macaddress=MAC.replace(":", ""),
            ),
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == "192.0.2.22"
    reload.assert_called_once_with(entry.entry_id)


ST_DEVICE_ID = "st-device-1"
ST_HEALTH_URL = f"https://api.smartthings.com/v1/devices/{ST_DEVICE_ID}/health"


async def _start_reauth(hass: HomeAssistant, **data):
    entry = make_entry(api_key="old-token", device_id=ST_DEVICE_ID, **data)
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"
    return entry, result


async def test_reauth_with_new_token(hass: HomeAssistant, aioclient_mock) -> None:
    """A new token that reads the TV replaces the rejected one."""
    aioclient_mock.get(ST_HEALTH_URL, json={"state": "OFFLINE"})
    entry, result = await _start_reauth(hass)

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"api_key": "new-token"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    await hass.async_block_till_done()  # the reload, while setup is patched
    assert entry.data["api_key"] == "new-token"
    assert aioclient_mock.mock_calls[-1][3]["Authorization"] == "Bearer new-token"


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (401, "wrong_api_key"),
        (403, "wrong_api_key"),
        (404, "st_device_not_found"),
        (500, "cannot_connect"),
    ],
)
async def test_reauth_token_errors(
    hass: HomeAssistant, aioclient_mock, status, error
) -> None:
    """A token SmartThings refuses keeps the form open with the reason."""
    aioclient_mock.get(ST_HEALTH_URL, status=status)
    entry, result = await _start_reauth(hass)

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"api_key": "bad-token"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}
    assert entry.data["api_key"] == "old-token"


async def test_reauth_needs_a_token(hass: HomeAssistant) -> None:
    """Submitting an empty form doesn't end the flow."""
    _, result = await _start_reauth(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["errors"] == {"base": "wrong_api_key"}


async def test_reauth_with_smartthings_entry(
    hass: HomeAssistant, aioclient_mock
) -> None:
    """Picking a SmartThings integration entry links the TV to its token."""
    aioclient_mock.get(ST_HEALTH_URL, json={"state": "ONLINE"})
    with (
        patch(
            "custom_components.samsungtv_smart.config_flow.get_smartthings_entries",
            return_value={"st-entry": "Home"},
        ),
        patch(
            "custom_components.samsungtv_smart.config_flow.get_smartthings_api_key",
            return_value="st-token",
        ),
    ):
        entry, result = await _start_reauth(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"st_entry_unique_id": "st-entry"}
        )
    assert result["reason"] == "reauth_successful"
    await hass.async_block_till_done()  # the reload, while setup is patched
    assert entry.data["api_key"] == "st-token"
    assert entry.data["st_entry_unique_id"] == "st-entry"


async def test_reauth_token_unlinks_smartthings_entry(
    hass: HomeAssistant, aioclient_mock
) -> None:
    """A typed token replaces a link to a SmartThings entry."""
    aioclient_mock.get(ST_HEALTH_URL, json={"state": "ONLINE"})
    entry, result = await _start_reauth(hass, st_entry_unique_id="st-entry")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"api_key": "new-token"}
    )
    assert result["reason"] == "reauth_successful"
    await hass.async_block_till_done()  # the reload, while setup is patched
    assert entry.data["st_entry_unique_id"] is None


async def test_user_flow_with_pending_discovery(
    hass: HomeAssistant, mock_connect, tv_http
) -> None:
    """Adding a discovered TV by hand works and ends its discovery."""
    from homeassistant.config_entries import SOURCE_SSDP

    discovery = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_SSDP}, data=_ssdp_info()
    )
    assert discovery["type"] is FlowResultType.FORM

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST, CONF_NAME: NAME}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == DEVICE_ID
    await hass.async_block_till_done()
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)
