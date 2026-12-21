"""IP Control: the client, pairing in the options, and the sound output select."""

import json
import ssl
from unittest.mock import MagicMock, patch

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
import pytest

from custom_components.samsungtv_smart.api import ipcontrol
from custom_components.samsungtv_smart.api.ipcontrol import (
    ExternalSpeaker,
    IPControlAuthError,
    IPControlConnectionError,
    IPControlError,
    IPControlNotSupportedError,
    IPControlTimeoutError,
    SamsungIPControl,
    parse_response,
)
from custom_components.samsungtv_smart.const import (
    CONF_IP_CONTROL_OFF,
    CONF_IP_CONTROL_PORT,
    CONF_IP_CONTROL_TOKEN,
    DOMAIN,
)

from .conftest import DEVICE_ID, HOST, NAME, make_entry

# the real methods: the shared fixture closes the ports for every other test
REAL_POST = SamsungIPControl._post
REAL_PORT_OPEN = SamsungIPControl._port_open

IP_TOKEN = "ip-token"
SOUNDBAR = {"deviceName": "Soundbar (HDMI-eARC)", "deviceId": "RCV-1"}


class FakeTV:
    """Answer IP Control requests like a TV with an eARC soundbar."""

    def __init__(self) -> None:
        self.speaker = "Internal"
        self.external = [SOUNDBAR]
        self.reachable = True
        self.calls: list[tuple[int, dict]] = []
        self.ports = {1516}
        # how the TV answers createAccessToken: a token, or the prompt times out
        self.allow = True

    def post(self, _client, port: int, payload: bytes, _timeout: float) -> str:
        body = json.loads(payload)
        self.calls.append((port, body))
        if not self.reachable or port not in self.ports:
            raise IPControlConnectionError("refused")
        params = body.get("params", {})
        method = body["method"]
        if method == "createAccessToken":
            if not self.allow:
                raise IPControlTimeoutError("No answer in time")
            return json.dumps({"result": {"AccessToken": IP_TOKEN}})
        if params.get("AccessToken") != IP_TOKEN:
            return json.dumps({"code": -32700, "message": "Parse error"})
        if method == "speakerSelectControl":
            if "speakerSelect" in params:
                if params["speakerSelect"] not in ("Internal", "AudioOut/Optical"):
                    return json.dumps({"error": {"code": -32002, "message": "Failed"}})
                self.speaker = "Internal"
                if params["speakerSelect"] != "Internal":
                    self.speaker = "External"
            return json.dumps({"result": {"speakerSelect": self.speaker}})
        if method == "externalSpeakerControl":
            if "deviceId" in params:
                self.speaker = "External"
                return json.dumps({"result": {}})
            return json.dumps({"result": self.external or {}})
        return json.dumps({"error": {"code": -32601, "message": "Method not found"}})

    def port_open(self, _client, port: int) -> bool:
        return self.reachable and port in self.ports

    def pair_requests(self) -> int:
        return sum(body["method"] == "createAccessToken" for _, body in self.calls)


@pytest.fixture
def tv():
    fake = FakeTV()
    with (
        patch.object(SamsungIPControl, "_post", autospec=True, side_effect=fake.post),
        patch.object(
            SamsungIPControl, "_port_open", autospec=True, side_effect=fake.port_open
        ),
    ):
        yield fake


# ---- the client


@pytest.mark.parametrize(
    ("raw", "error"),
    [
        ('{"error": {"code": -32010, "message": "Unauthorized"}}', IPControlAuthError),
        ('{"code": -32700, "message": "Parse error"}', IPControlAuthError),
        ('{"error": {"code": -32601, "message": "x"}}', IPControlNotSupportedError),
        ('{"error": {"code": -32001, "message": "x"}}', IPControlNotSupportedError),
        ('{"error": {"code": -32002, "message": "Failed"}}', IPControlError),
        ("<html>", IPControlError),
        ("[1]", IPControlError),
    ],
)
def test_errors(raw, error) -> None:
    """Both error shapes are recognised, and a stale token reads as one."""
    with pytest.raises(error) as exc:
        parse_response(raw, with_token=True)
    assert type(exc.value) is error


def test_parse_error_while_pairing_is_not_a_token_error() -> None:
    """Without a token sent, a parse error is only an error."""
    with pytest.raises(IPControlError) as exc:
        parse_response('{"code": -32700, "message": "Parse error"}', with_token=False)
    assert not isinstance(exc.value, IPControlAuthError)


async def test_pair_tries_the_older_port(tv) -> None:
    """A 2019 or older TV answers on 1515 only."""
    tv.ports = {1515}
    client = SamsungIPControl(HOST)
    assert await client.async_pair() == IP_TOKEN
    assert (client.port, client.token) == (1515, IP_TOKEN)
    assert [port for port, _ in tv.calls] == [1516, 1515]
    assert "params" not in tv.calls[0][1]


async def test_pair_timeout_stops_at_the_port_that_answered(tv) -> None:
    """A prompt left unanswered doesn't start a second wait on the other port."""
    tv.post = MagicMock(side_effect=IPControlTimeoutError("slow"))
    with (
        patch.object(SamsungIPControl, "_post", side_effect=tv.post),
        pytest.raises(IPControlTimeoutError),
    ):
        await SamsungIPControl(HOST).async_pair()
    assert tv.post.call_count == 1


async def test_speaker_and_external_devices(tv) -> None:
    """The output and the external devices are read, and outputs are set."""
    client = SamsungIPControl(HOST, 1516, IP_TOKEN)
    assert await client.async_get_speaker() == "Internal"
    assert await client.async_get_external_speakers() == [
        ExternalSpeaker("Soundbar (HDMI-eARC)", "RCV-1")
    ]
    await client.async_set_external_speaker(ExternalSpeaker("Soundbar", "RCV-1"))
    assert await client.async_get_speaker() == "External"
    assert tv.calls[-2][1]["params"] == {
        "AccessToken": IP_TOKEN,
        "deviceName": "Soundbar",
        "deviceId": "RCV-1",
    }

    tv.external = []
    assert await client.async_get_external_speakers() == []


async def test_speaker_from_the_state_snapshot() -> None:
    """Firmware that leaves the getter empty reports the output in getTVStates."""
    fake = FakeTV()

    def post(client, port, payload, timeout):
        method = json.loads(payload)["method"]
        if method == "speakerSelectControl":
            return json.dumps({"result": {"speakerSelect": None}})
        if method == "getTVStates":
            return json.dumps({"result": {"speakerSelect": "RCV-1", "volume": 10}})
        return fake.post(client, port, payload, timeout)

    with patch.object(SamsungIPControl, "_post", autospec=True, side_effect=post):
        client = SamsungIPControl(HOST, 1516, IP_TOKEN)
        assert await client.async_get_speaker() == "RCV-1"


def test_weak_tls_retried_with_lower_security() -> None:
    """Old TVs offer a weak DH group: the request is sent again, more lenient."""
    conns = []

    def connection(*_args, context, **_kwargs):
        conn = MagicMock()
        conns.append(context)
        if len(conns) == 1:
            conn.endheaders.side_effect = ssl.SSLError(
                "DH_KEY_TOO_SMALL dh key too small"
            )
        else:
            conn.getresponse.return_value.read.return_value = b'{"result": {}}'
        return conn

    client = SamsungIPControl(HOST, 1516, IP_TOKEN)
    with patch.object(ipcontrol.http.client, "HTTPSConnection", side_effect=connection):
        assert REAL_POST(client, 1516, b"{}", 5) == '{"result": {}}'
        # the lenient setting is kept for the next requests
        REAL_POST(client, 1516, b"{}", 5)
    assert conns[0] is not conns[1]
    assert conns[1] is conns[2]
    assert conns[0].verify_mode == ssl.CERT_NONE


def test_connection_errors() -> None:
    """A refused connection and a timeout are told apart."""
    client = SamsungIPControl(HOST, 1516, IP_TOKEN)
    for error, expected in (
        (ConnectionRefusedError(), IPControlConnectionError),
        (TimeoutError(), IPControlTimeoutError),
    ):
        conn = MagicMock()
        conn.endheaders.side_effect = error
        with (
            patch.object(ipcontrol.http.client, "HTTPSConnection", return_value=conn),
            pytest.raises(expected),
        ):
            REAL_POST(client, 1516, b"{}", 5)
        conn.close.assert_called_once()


async def test_probe_finds_the_open_port() -> None:
    """The probe only opens a connection, and tries the ports in turn."""
    client = SamsungIPControl(HOST)
    with patch.object(
        ipcontrol.socket,
        "create_connection",
        side_effect=[OSError("refused"), MagicMock()],
    ) as connect:
        assert REAL_PORT_OPEN(client, 1516) is False
        assert REAL_PORT_OPEN(client, 1515) is True
    assert [c.args[0] for c in connect.call_args_list] == [(HOST, 1516), (HOST, 1515)]

    with patch.object(
        SamsungIPControl,
        "_port_open",
        autospec=True,
        side_effect=lambda _c, p: p == 1515,
    ):
        assert await client.async_probe() == 1515
        client.port = 1516
        assert await client.async_probe() is None


# ---- in Home Assistant


async def _setup(hass: HomeAssistant, entry) -> str | None:
    entry.add_to_hass(hass)
    with patch(
        "custom_components.samsungtv_smart.media_player.SamsungTVDevice.async_update"
    ):
        assert await async_setup_component(hass, "homeassistant", {})
        assert await async_setup_component(hass, DOMAIN, {})
        await hass.async_block_till_done(wait_background_tasks=True)
    return er.async_get(hass).async_get_entity_id(
        "select", DOMAIN, f"{DEVICE_ID}_sound_output"
    )


def paired_entry():
    return make_entry(**{CONF_IP_CONTROL_PORT: 1516, CONF_IP_CONTROL_TOKEN: IP_TOKEN})


async def _select(hass: HomeAssistant, entity_id: str, option: str) -> None:
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": entity_id, "option": option},
        blocking=True,
    )
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_sound_output_select(hass: HomeAssistant, mock_ws, tv_http, tv) -> None:
    """The select shows and changes the output, including the eARC device."""
    entry = paired_entry()
    select = await _setup(hass, entry)
    state = hass.states.get(select)
    assert state.state == "TV speaker"
    assert state.attributes["options"] == [
        "TV speaker",
        "Optical",
        "Soundbar (HDMI-eARC)",
    ]
    assert state.attributes["friendly_name"] == f"{NAME} Sound output"
    assert state.attributes["reported_output"] == "Internal"

    await _select(hass, select, "Soundbar (HDMI-eARC)")
    # the TV only says "External": the chosen device is shown
    assert hass.states.get(select).state == "Soundbar (HDMI-eARC)"
    assert hass.states.get(select).attributes["reported_output"] == "External"

    await _select(hass, select, "Optical")
    assert hass.states.get(select).state == "Optical"
    assert any(
        body["params"].get("speakerSelect") == "AudioOut/Optical"
        for _, body in tv.calls
    )

    await _select(hass, select, "TV speaker")
    assert hass.states.get(select).state == "TV speaker"


async def test_external_output_not_chosen_here(
    hass: HomeAssistant, mock_ws, tv_http, tv
) -> None:
    """An external output chosen on the TV shows as unknown, or by its id."""
    tv.speaker = "External"
    select = await _setup(hass, paired_entry())
    assert hass.states.get(select).state == STATE_UNKNOWN

    tv.speaker = "RCV-1"
    await hass.config_entries.async_entries(DOMAIN)[
        0
    ].runtime_data.ip_coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(select).state == "Soundbar (HDMI-eARC)"


async def test_tv_off_and_rejected_token(
    hass: HomeAssistant, mock_ws, tv_http, tv, caplog
) -> None:
    """Off is unavailable without errors; a rejected token is paired again."""
    entry = make_entry(**{CONF_IP_CONTROL_PORT: 1516, CONF_IP_CONTROL_TOKEN: "old"})
    select = await _setup(hass, entry)
    assert hass.states.get(select).state == "TV speaker"
    assert entry.data[CONF_IP_CONTROL_TOKEN] == IP_TOKEN
    assert tv.pair_requests() == 1
    coordinator = entry.runtime_data.ip_coordinator

    tv.reachable = False
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(select).state == STATE_UNAVAILABLE
    assert "Error fetching" not in caplog.text

    # rejected again and not allowed: asked once while the TV stays on
    tv.reachable = True
    tv.allow = False
    coordinator.client.token = "old"
    for _ in range(3):
        await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(select).state == STATE_UNAVAILABLE
    assert tv.pair_requests() == 2
    assert caplog.text.count("wasn't allowed on the TV in time") == 1


async def test_pairs_when_the_tv_is_on(
    hass: HomeAssistant, mock_ws, tv_http, tv, caplog
) -> None:
    """A TV with IP Remote on is asked to pair, once each time it is on."""
    tv.allow = False
    entry = make_entry()
    assert await _setup(hass, entry) is None
    coordinator = entry.runtime_data.ip_coordinator
    # the waiting entity platform keeps the coordinator polling
    assert coordinator.update_interval is not None

    for _ in range(2):
        await coordinator.async_refresh()
    assert tv.pair_requests() == 1
    assert CONF_IP_CONTROL_TOKEN not in entry.data
    assert "To stop this, choose Sound output" in caplog.text

    # off then on: asked again, and allowed this time
    tv.reachable = False
    await coordinator.async_refresh()
    tv.reachable = True
    tv.allow = True
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert tv.pair_requests() == 2
    assert entry.data[CONF_IP_CONTROL_TOKEN] == IP_TOKEN
    assert entry.data[CONF_IP_CONTROL_PORT] == 1516
    select = er.async_get(hass).async_get_entity_id(
        "select", DOMAIN, f"{DEVICE_ID}_sound_output"
    )
    assert hass.states.get(select).state == "TV speaker"


async def test_not_asked_again_right_after_adding(
    hass: HomeAssistant, mock_ws, tv_http, tv
) -> None:
    """A prompt declined while adding the TV isn't shown again at once."""
    hass.data.setdefault(DOMAIN, {})["ip_control_declined"] = {HOST}
    entry = make_entry()
    await _setup(hass, entry)
    await entry.runtime_data.ip_coordinator.async_refresh()
    assert tv.pair_requests() == 0
    assert HOST not in hass.data[DOMAIN]["ip_control_declined"]


async def test_failed_change_is_reported(
    hass: HomeAssistant, mock_ws, tv_http, tv
) -> None:
    """A change the TV refuses is an error for the user."""
    select = await _setup(hass, paired_entry())
    tv.reachable = False
    with pytest.raises(HomeAssistantError, match="Optical"):
        await _select(hass, select, "Optical")


async def test_no_select_without_pairing(hass: HomeAssistant, mock_ws, tv_http) -> None:
    """A TV with IP Remote off has no sound output entity, and isn't asked."""
    entry = make_entry()
    assert await _setup(hass, entry) is None
    await entry.runtime_data.ip_coordinator.async_refresh()
    assert CONF_IP_CONTROL_TOKEN not in entry.data


async def _open_ip_control_menu(hass: HomeAssistant, entry):
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"show_adv_opt": True}
    )
    assert result["step_id"] == "menu"
    assert "ip_control" in result["menu_options"]
    return await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "ip_control"}
    )


async def test_pairing_in_the_options(
    hass: HomeAssistant, mock_ws, tv_http, tv
) -> None:
    """Pairing saves the token and adds the select; turning off removes both."""
    entry = make_entry(**{CONF_IP_CONTROL_OFF: True})
    assert await _setup(hass, entry) is None
    assert entry.runtime_data.ip_coordinator is None

    result = await _open_ip_control_menu(hass, entry)
    assert result["menu_options"] == ["ip_control_pair", "menu"]
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "ip_control_pair"}
    )
    assert result["type"] is FlowResultType.FORM

    tv.reachable = False
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert result["errors"] == {"base": "ip_control_cannot_connect"}

    tv.reachable = True
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert result["step_id"] == "menu"
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.data[CONF_IP_CONTROL_TOKEN] == IP_TOKEN
    assert entry.data[CONF_IP_CONTROL_PORT] == 1516
    assert CONF_IP_CONTROL_OFF not in entry.data
    select = er.async_get(hass).async_get_entity_id(
        "select", DOMAIN, f"{DEVICE_ID}_sound_output"
    )
    assert hass.states.get(select).state == "TV speaker"

    result = await _open_ip_control_menu(hass, entry)
    assert "ip_control_off" in result["menu_options"]
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "ip_control_off"}
    )
    assert result["step_id"] == "menu"
    await hass.async_block_till_done(wait_background_tasks=True)
    assert CONF_IP_CONTROL_TOKEN not in entry.data
    assert entry.data[CONF_IP_CONTROL_OFF] is True
    assert entry.runtime_data.ip_coordinator is None
    assert hass.states.get(select) is None
    assert er.async_get(hass).async_get(select) is None


async def test_pairing_timeout_in_the_options(
    hass: HomeAssistant, mock_ws, tv_http
) -> None:
    """A prompt not accepted in time gets its own message."""
    entry = make_entry()
    await _setup(hass, entry)
    result = await _open_ip_control_menu(hass, entry)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "ip_control_pair"}
    )
    with patch.object(
        SamsungIPControl, "async_pair", side_effect=IPControlTimeoutError("slow")
    ):
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {}
        )
    assert result["errors"] == {"base": "ip_control_timeout"}
