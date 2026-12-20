"""Support for the SamsungTV remote."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from homeassistant.components.media_player.const import (
    ATTR_MEDIA_CONTENT_ID,
    ATTR_MEDIA_CONTENT_TYPE,
    DOMAIN as MP_DOMAIN,
    SERVICE_PLAY_MEDIA,
)
from homeassistant.components.remote import ATTR_NUM_REPEATS, RemoteEntity
from homeassistant.const import (
    CONF_SERVICE,
    CONF_SERVICE_DATA,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.service import CONF_SERVICE_ENTITY_ID, async_call_from_config

from . import SamsungTVConfigEntry
from .const import DOMAIN
from .entity import SamsungTVEntity
from .media_player import MEDIA_TYPE_KEY

JOIN_COMMAND = "+"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SamsungTVConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Samsung TV from a config entry."""
    async_add_entities([SamsungTVRemote(entry.runtime_data.config, entry.entry_id)])


class SamsungTVRemote(SamsungTVEntity, RemoteEntity):
    """Device that sends commands to a SamsungTV."""

    _attr_name = None
    _attr_should_poll = False

    @property
    def _mp_entity_id(self) -> str:
        """Return the entity id of the TV's media player."""
        # Looked up on each call: the media player may be added after the
        # remote, and its entity id can be changed by the user.
        entity_id = er.async_get(self.hass).async_get_entity_id(
            MP_DOMAIN, DOMAIN, self.unique_id
        )
        if entity_id is None:
            raise HomeAssistantError("The TV's media player entity was not found")
        return entity_id

    async def _async_call_service(
        self,
        service_name,
        variable_data=None,
    ):
        """Call a HA service."""
        service_data = {
            CONF_SERVICE: f"{MP_DOMAIN}.{service_name}",
            CONF_SERVICE_ENTITY_ID: self._mp_entity_id,
        }

        if variable_data:
            service_data[CONF_SERVICE_DATA] = variable_data

        # Errors reach the caller, so a failed command shows in the UI.
        await async_call_from_config(
            self.hass,
            service_data,
            blocking=True,
            validate_config=True,
        )

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the device off."""

        await self._async_call_service(SERVICE_TURN_OFF)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the device on."""

        await self._async_call_service(SERVICE_TURN_ON)

    async def async_send_command(self, command: Iterable[str], **kwargs: Any) -> None:
        """Send a command to a device.

        Supported keys vary between models.
        See https://github.com/jaruba/ha-samsungtv-tizen/blob/master/Key_codes.md
        """
        num_repeats = kwargs[ATTR_NUM_REPEATS]
        commands = JOIN_COMMAND.join(command)
        content_id = commands
        for _ in range(num_repeats - 1):
            content_id += f"{JOIN_COMMAND}{commands}"

        service_data = {
            ATTR_MEDIA_CONTENT_TYPE: MEDIA_TYPE_KEY,
            ATTR_MEDIA_CONTENT_ID: content_id,
        }
        await self._async_call_service(SERVICE_PLAY_MEDIA, service_data)
