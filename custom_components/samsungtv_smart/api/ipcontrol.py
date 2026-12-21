"""Samsung IP Control: the TV's local JSON-RPC interface.

Samsung doesn't document this interface for consumer TVs. What is known comes
from owners testing their TVs, collected in the protocol notes of the
TheFab21/ha-samsungtv-smart fork (Apache-2.0):

- HTTPS POST to https://<tv>:1516/ (1515 on 2019 and older TVs), with the TV's
  self-signed certificate. The port is open only with IP Remote turned on.
- JSON-RPC 2.0. `createAccessToken` shows an Allow prompt on the TV and returns
  a token, which every other call passes as `params.AccessToken`.
- The TV serves one connection at a time and resets overlapping ones.
- Errors come as {"error": {"code", "message"}} or as top-level code and
  message. A stale token can answer -32700 (parse error) as well as -32010.
- Older TVs offer a weak Diffie-Hellman group that OpenSSL refuses by default.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import http.client
import json
import logging
import socket
import ssl
from typing import Any

_LOGGER = logging.getLogger(__name__)

PORTS = (1516, 1515)  # 2020 and newer, then 2019 and older
CMD_TIMEOUT = 5
# pairing waits for the user to accept the prompt on the TV
PAIR_TIMEOUT = 30
# a closed port answers at once; this only bounds a TV that drops packets
PROBE_TIMEOUT = 3

ERROR_PARSE = -32700
ERROR_METHOD_NOT_FOUND = -32601
ERROR_NOT_SUPPORTED_MODEL = -32001
ERROR_UNAUTHORIZED = -32010

# speakerSelectControl targets; any external device goes through
# externalSpeakerControl
SPEAKER_INTERNAL = "Internal"
SPEAKER_OPTICAL = "AudioOut/Optical"


class IPControlError(Exception):
    """The TV refused a request or answered something unexpected."""

    code: int | None = None


class IPControlConnectionError(IPControlError):
    """The TV didn't answer: off, IP Remote off, or not reachable."""


class IPControlTimeoutError(IPControlConnectionError):
    """The TV accepted the connection but didn't answer in time."""


class IPControlAuthError(IPControlError):
    """The TV rejected the access token: pairing again is needed."""


class IPControlNotSupportedError(IPControlError):
    """The method isn't available on this TV, or not in its current mode."""


@dataclass
class ExternalSpeaker:
    """An external audio device the TV can output to."""

    name: str
    device_id: str


_LOCKS: dict[tuple[int, str], asyncio.Lock] = {}


def _host_lock(host: str) -> asyncio.Lock:
    """Return the lock that keeps the calls to one TV one at a time.

    The TV resets a connection opened while another is in progress.
    """
    key = (id(asyncio.get_running_loop()), host)
    return _LOCKS.setdefault(key, asyncio.Lock())


def _ssl_context(legacy: bool) -> ssl.SSLContext:
    """Return a TLS context for the TV's self-signed certificate."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    if legacy:
        # older TVs use a Diffie-Hellman group below OpenSSL's default level
        ctx.set_ciphers("DEFAULT:@SECLEVEL=0")
    return ctx


def parse_response(raw: str, *, with_token: bool) -> Any:
    """Return the result of a JSON-RPC answer, or raise its error."""
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise IPControlError(f"Not a JSON answer: {raw[:200]!r}") from exc
    if not isinstance(data, dict):
        raise IPControlError(f"Unexpected answer: {raw[:200]!r}")
    error = data.get("error")
    if error is None and "code" in data and "result" not in data:
        # some firmware sends the error at the top level
        error = data
    if error is not None:
        code = error.get("code") if isinstance(error, dict) else None
        message = error.get("message") if isinstance(error, dict) else str(error)
        if code == ERROR_UNAUTHORIZED or (code == ERROR_PARSE and with_token):
            exc: IPControlError = IPControlAuthError(
                f"Access token rejected ({code}): {message}"
            )
        elif code in (ERROR_METHOD_NOT_FOUND, ERROR_NOT_SUPPORTED_MODEL):
            exc = IPControlNotSupportedError(f"Not available ({code}): {message}")
        else:
            exc = IPControlError(f"TV error {code}: {message}")
        exc.code = code
        raise exc
    return data.get("result")


class SamsungIPControl:
    """Client for one TV's IP Control interface."""

    def __init__(
        self, host: str, port: int | None = None, token: str | None = None
    ) -> None:
        """Initialize the client."""
        self._host = host
        self.port = port
        self.token = token
        self._legacy_tls = False
        self._contexts: dict[bool, ssl.SSLContext] = {}

    def _post(self, port: int, payload: bytes, timeout: float) -> str:
        """Send one request and return the answer (blocking)."""
        for legacy in (self._legacy_tls, True):
            if legacy not in self._contexts:
                self._contexts[legacy] = _ssl_context(legacy)
            conn = http.client.HTTPSConnection(
                self._host.strip("[]"),
                port,
                timeout=timeout,
                context=self._contexts[legacy],
            )
            try:
                # only the headers the TV is known to accept
                conn.putrequest("POST", "/", skip_accept_encoding=True)
                conn.putheader("Accept", "application/json")
                conn.putheader("Content-Type", "application/json")
                conn.putheader("Content-Length", str(len(payload)))
                conn.endheaders()
                conn.send(payload)
                return conn.getresponse().read().decode("utf-8", "replace")
            except ssl.SSLError as exc:
                if not legacy and "dh key too small" in str(exc).lower():
                    self._legacy_tls = True
                    continue
                raise IPControlConnectionError(f"TLS error: {exc}") from exc
            except TimeoutError as exc:
                raise IPControlTimeoutError("No answer in time") from exc
            except (OSError, http.client.HTTPException) as exc:
                raise IPControlConnectionError(str(exc) or repr(exc)) from exc
            finally:
                conn.close()
        raise IPControlConnectionError("TLS handshake failed")

    def _port_open(self, port: int) -> bool:
        """Return True if the port accepts a connection (blocking)."""
        try:
            with socket.create_connection(
                (self._host.strip("[]"), port), timeout=PROBE_TIMEOUT
            ):
                return True
        except OSError:
            return False

    async def async_probe(self) -> int | None:
        """Return the IP Control port that is open, without asking the TV anything.

        None while the TV is off or IP Remote is turned off. The TV shows nothing.
        """
        loop = asyncio.get_running_loop()
        async with _host_lock(self._host):
            for port in (self.port,) if self.port else PORTS:
                if await loop.run_in_executor(None, self._port_open, port):
                    return port
        return None

    async def _async_call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        port: int | None = None,
        with_token: bool = True,
        timeout: float = CMD_TIMEOUT,
    ) -> Any:
        """Call a method and return its result."""
        port = port or self.port
        if port is None:
            raise IPControlError("Not paired")
        body: dict[str, Any] = {"jsonrpc": "2.0", "id": 1, "method": method}
        if with_token:
            if not self.token:
                raise IPControlAuthError("Not paired")
            body["params"] = {"AccessToken": self.token, **(params or {})}
        elif params:
            body["params"] = params
        payload = json.dumps(body).encode()
        async with _host_lock(self._host):
            raw = await asyncio.get_running_loop().run_in_executor(
                None, self._post, port, payload, timeout
            )
        _LOGGER.debug("IP Control %s %s: %s", self._host, method, raw[:500])
        return parse_response(raw, with_token=with_token)

    async def async_pair(self) -> str:
        """Pair with the TV and return the token; the TV asks the user first.

        The ports are tried in turn and the one that answers is kept.
        """
        last_error: IPControlError = IPControlConnectionError("No port answered")
        for port in (self.port,) if self.port else PORTS:
            try:
                result = await self._async_call(
                    "createAccessToken",
                    port=port,
                    with_token=False,
                    timeout=PAIR_TIMEOUT,
                )
            except IPControlTimeoutError:
                # the port answered: the prompt wasn't accepted in time
                raise
            except IPControlConnectionError as exc:
                last_error = exc
                continue
            token = result.get("AccessToken") if isinstance(result, dict) else None
            if not token:
                raise IPControlError(f"No token in the answer: {result!r}")
            self.port = port
            self.token = token
            return token
        raise last_error

    async def async_get_speaker(self) -> str | None:
        """Return the current sound output as the TV reports it.

        Usually "Internal" or "External". Some firmware reports the device id
        of an external speaker instead.
        """
        result = await self._async_call("speakerSelectControl")
        value = result.get("speakerSelect") if isinstance(result, dict) else None
        if not value:
            # some firmware only fills in the state snapshot
            states = await self._async_call("getTVStates")
            value = states.get("speakerSelect") if isinstance(states, dict) else None
        return str(value) if value else None

    async def async_set_speaker(self, value: str) -> None:
        """Output the sound on the TV speaker or the optical output."""
        await self._async_call("speakerSelectControl", {"speakerSelect": value})

    async def async_get_external_speakers(self) -> list[ExternalSpeaker]:
        """Return the external audio devices the TV can output to now."""
        result = await self._async_call("externalSpeakerControl")
        if isinstance(result, dict):
            # {} when no device is on; the list may also come inside a key
            result = next((v for v in result.values() if isinstance(v, list)), [])
        if not isinstance(result, list):
            return []
        return [
            ExternalSpeaker(str(item["deviceName"]), str(item["deviceId"]))
            for item in result
            if isinstance(item, dict)
            and item.get("deviceName")
            and item.get("deviceId")
        ]

    async def async_set_external_speaker(self, speaker: ExternalSpeaker) -> None:
        """Output the sound on an external device the TV listed."""
        await self._async_call(
            "externalSpeakerControl",
            {"deviceName": speaker.name, "deviceId": speaker.device_id},
        )
