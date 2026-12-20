"""TLS pairing waits for Allow instead of failing the first auth event."""

import base64
import json

import pytest

from custom_components.samsungtv_smart.api import samsungws


class _FakeSocket:
    def __init__(self, messages):
        self.messages = list(messages)
        self.sent = []
        self.closed = False

    def send(self, payload):
        self.sent.append(payload)

    def recv(self):
        if not self.messages:
            raise TimeoutError("no more frames")
        return self.messages.pop(0)

    def close(self, **_kwargs):
        self.closed = True


def _connect_event(name, token):
    device_name = base64.b64encode(name.encode()).decode()
    return json.dumps(
        {
            "event": "ms.channel.connect",
            "data": {
                "id": "client-1",
                "token": token,
                "clients": [{"id": "client-1", "deviceName": device_name}],
            },
        }
    )


def test_tls_open_waits_past_no_authorized(monkeypatch):
    """Port 8002 sends a register frame and keeps the token from the later connect."""
    sock = _FakeSocket(
        [
            json.dumps({"event": "ms.error", "data": {"message": "No Authorized"}}),
            _connect_event("Frame", "fresh-token"),
        ]
    )

    def _create(url, timeout, sslopt):
        assert url.startswith("wss://tv:8002/")
        assert "cert_reqs" in sslopt
        assert timeout == 5
        return sock

    monkeypatch.setattr(samsungws.websocket, "create_connection", _create)
    remote = samsungws.SamsungTVWS(host="tv", port=8002, name="Frame", timeout=5)
    remote.open()

    assert remote.token == "fresh-token"
    sent = json.loads(sock.sent[0])
    assert sent["method"] == "ms.channel.connect"
    assert sent["params"]["deviceName"] == "Frame"
    assert sent["params"]["token"] == ""
    assert sock.closed is False


def test_plain_open_still_fails_on_unauthorized(monkeypatch):
    """Port 8001 must not wait. The server closes that socket."""
    sock = _FakeSocket([json.dumps({"event": "ms.channel.unauthorized"})])

    def _create(url, timeout, sslopt):
        assert url.startswith("ws://tv:8001/")
        assert sslopt == {}
        return sock

    monkeypatch.setattr(samsungws.websocket, "create_connection", _create)
    remote = samsungws.SamsungTVWS(host="tv", port=8001, name="Frame", timeout=5)
    with pytest.raises(samsungws.ConnectionFailure):
        remote.open()
    assert sock.sent == []
    assert sock.closed is True


@pytest.mark.parametrize(
    "startup_event",
    ["ed.edenTV.update", "ms.voiceApp.hide", "ms.remote.touchEnable"],
)
def test_open_skips_events_sent_before_connect(monkeypatch, startup_event):
    """Some TVs send other events before ms.channel.connect."""
    sock = _FakeSocket(
        [json.dumps({"event": startup_event}), _connect_event("Frame", "")]
    )
    monkeypatch.setattr(
        samsungws.websocket, "create_connection", lambda url, timeout, sslopt: sock
    )
    remote = samsungws.SamsungTVWS(host="tv", port=8001, name="Frame", timeout=5)
    assert remote.open() is sock
    assert sock.closed is False


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("192.0.2.20", "192.0.2.20"),
        ("tv.local", "tv.local"),
        ("2001:db8::20", "[2001:db8::20]"),
        ("[2001:db8::20]", "[2001:db8::20]"),
    ],
)
def test_ipv6_hosts_are_bracketed_in_urls(host, expected):
    """IPv6 addresses need brackets in the websocket and REST URLs."""
    assert samsungws.url_host(host) == expected
    remote = samsungws.SamsungTVWS(host=host, port=8002, name="Frame")
    url = remote._format_websocket_url("/api/v2/channels/x", is_ssl=True)
    assert url.startswith(f"wss://{expected}:8002/api/v2/channels/x?")
    assert samsungws._format_rest_url(host) == f"http://{expected}:8001/api/v2/"


def test_ping_port_works_with_ipv6(monkeypatch):
    """The port check is not limited to IPv4."""
    calls = []

    class _Conn:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    def _create_connection(address, timeout):
        calls.append(address)
        if address[1] == 8002:
            return _Conn()
        raise ConnectionRefusedError

    monkeypatch.setattr(samsungws.socket, "create_connection", _create_connection)
    pinger = samsungws.Ping("2001:db8::20")
    assert pinger.ping(8002) is True
    assert pinger.ping(9) is False
    assert calls == [("2001:db8::20", 8002), ("2001:db8::20", 9)]


def test_missing_ping_command_is_logged_once(monkeypatch, caplog):
    """Without a ping command the TV is off, with one warning."""

    def _no_ping(*_args, **_kwargs):
        raise FileNotFoundError("ping")

    monkeypatch.setattr(samsungws.subprocess, "Popen", _no_ping)
    pinger = samsungws.Ping("192.0.2.20")
    assert pinger.ping() is False
    assert pinger.ping() is False
    assert caplog.text.count("Unable to run the ping command") == 1
