"""Smartthings TV integration UPnP implementation."""

import asyncio
import logging
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

from aiohttp import ClientSession

from .samsungws import url_host

DEFAULT_TIMEOUT = 0.2

_LOGGER = logging.getLogger(__name__)


def _parse(response: bytes) -> ET.Element | None:
    """Parse a SOAP response from the TV."""
    try:
        return ET.fromstring(response)
    except ET.ParseError as exc:
        _LOGGER.debug("Invalid UPnP response: %s", exc)
        return None


class SamsungUPnP:
    """UPnP implementation for Samsung TV."""

    def __init__(self, host, session: ClientSession | None = None):
        """Initialize the class."""
        self._host = host
        self._connected = False
        if session:
            self._session = session
            self._managed_session = False
        else:
            self._session = ClientSession()
            self._managed_session = True

    async def _soap_request(
        self, action, arguments, protocole, *, timeout=DEFAULT_TIMEOUT
    ):
        """Send a SOAP request to the TV."""
        headers = {
            "SOAPAction": f'"urn:schemas-upnp-org:service:{protocole}:1#{action}"',
            "content-type": "text/xml",
        }
        body = f"""<?xml version="1.0" encoding="utf-8"?>
                <s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">
                    <s:Body>
                    <u:{action} xmlns:u="urn:schemas-upnp-org:service:{protocole}:1">
                        <InstanceID>0</InstanceID>
                        {arguments}
                    </u:{action}>
                    </s:Body>
                </s:Envelope>"""
        try:
            async with (
                asyncio.timeout(timeout),
                self._session.post(
                    f"http://{url_host(self._host)}:9197/upnp/control/{protocole}1",
                    headers=headers,
                    data=body,
                    raise_for_status=True,
                ) as resp,
            ):
                response = await resp.content.read()
                self._connected = True
        except Exception as exc:  # pylint: disable=broad-except
            _LOGGER.debug(exc)
            self._connected = False
            return None

        return response

    @property
    def connected(self):
        """Return if connected to Samsung TV."""
        return self._connected

    async def async_disconnect(self):
        """Disconnect from TV and close session."""
        if self._managed_session:
            await self._session.close()

    async def async_get_volume(self):
        """Return volume status."""
        response = await self._soap_request(
            "GetVolume", "<Channel>Master</Channel>", "RenderingControl"
        )
        if response is None:
            return None

        if (tree := _parse(response)) is None:
            return None
        volume = None
        for elem in tree.iter(tag="CurrentVolume"):
            volume = elem.text
        return volume

    async def async_set_volume(self, volume):
        """Set the volume level."""
        await self._soap_request(
            "SetVolume",
            f"<Channel>Master</Channel><DesiredVolume>{int(volume)}</DesiredVolume>",
            "RenderingControl",
        )

    async def async_get_mute(self):
        """Return mute status."""
        response = await self._soap_request(
            "GetMute", "<Channel>Master</Channel>", "RenderingControl"
        )
        if response is None:
            return None

        if (tree := _parse(response)) is None:
            return None
        mute = None
        for elem in tree.iter(tag="CurrentMute"):
            mute = elem.text
        if mute is None or not mute.strip().isdigit():
            return None
        return int(mute) != 0

    async def async_set_current_media(self, url):
        """Set media to playback and play it."""

        if (
            await self._soap_request(
                "SetAVTransportURI",
                # Escaped, so a url with & or < is sent as it is and can't
                # change the request.
                f"<CurrentURI>{escape(url)}</CurrentURI>"
                "<CurrentURIMetaData></CurrentURIMetaData>",
                "AVTransport",
                timeout=2.0,
            )
            is None
        ):
            return False

        await self._soap_request("Play", "<Speed>1</Speed>", "AVTransport")
        return True

    async def async_play(self):
        """Play media that was already set as current."""
        await self._soap_request("Play", "<Speed>1</Speed>", "AVTransport")
