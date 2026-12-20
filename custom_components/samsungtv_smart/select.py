"""Picture mode of a SamsungTV, as a select entity."""

from __future__ import annotations

from homeassistant.components.media_player import DOMAIN as MP_DOMAIN
from homeassistant.components.select import SelectEntity
from homeassistant.const import (
    ATTR_ENTITY_ID,
    CONF_API_KEY,
    CONF_DEVICE_ID,
    STATE_OFF,
    STATE_UNAVAILABLE,
)
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import TrackStates, async_track_state_change_filtered

from . import SamsungTVConfigEntry
from .const import DOMAIN, SERVICE_SELECT_PICTURE_MODE
from .entity import SamsungTVEntity
from .media_player import ATTR_PICTURE_MODE, ATTR_PICTURE_MODE_LIST


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SamsungTVConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the picture mode select for a TV linked to SmartThings."""
    config = entry.runtime_data
    if config.get(CONF_API_KEY) and config.get(CONF_DEVICE_ID):
        async_add_entities([SamsungTVPictureMode(config, entry.entry_id)])


class SamsungTVPictureMode(SamsungTVEntity, SelectEntity):
    """Picture mode read by and set through the TV's media player."""

    _attr_should_poll = False
    _attr_translation_key = "picture_mode"
    _attr_options: list[str] = []
    _attr_current_option = None
    _attr_available = False

    def __init__(self, config, entry_id: str) -> None:
        """Initialize the entity."""
        super().__init__(config, entry_id)
        self._mp_unique_id = self._attr_unique_id
        self._attr_unique_id = f"{self._mp_unique_id}_picture_mode"

    @property
    def _mp_entity_id(self) -> str | None:
        """Return the entity id of the TV's media player."""
        # looked up each time: the media player may be added after this entity,
        # and the user can rename it
        return er.async_get(self.hass).async_get_entity_id(
            MP_DOMAIN, DOMAIN, self._mp_unique_id
        )

    async def async_added_to_hass(self) -> None:
        """Follow the media player's state."""
        tracker = async_track_state_change_filtered(
            self.hass,
            TrackStates(False, set(), {MP_DOMAIN}),
            self._async_media_player_changed,
        )
        self.async_on_remove(tracker.async_remove)
        self._async_update_from_media_player()

    @callback
    def _async_media_player_changed(self, event: Event[EventStateChangedData]) -> None:
        """Update when the TV's media player changes."""
        if event.data["entity_id"] != self._mp_entity_id:
            return
        if self._async_update_from_media_player():
            self.async_write_ha_state()

    @callback
    def _async_update_from_media_player(self) -> bool:
        """Read the picture modes from the media player; return True on a change."""
        old = (self._attr_available, self._attr_current_option, self._attr_options)
        state = None
        if entity_id := self._mp_entity_id:
            state = self.hass.states.get(entity_id)
        modes = None
        if state is not None and state.state not in (STATE_OFF, STATE_UNAVAILABLE):
            modes = state.attributes.get(ATTR_PICTURE_MODE_LIST)
        if modes:
            self._attr_options = list(modes)
            current = state.attributes.get(ATTR_PICTURE_MODE)
            self._attr_current_option = current if current in modes else None
            self._attr_available = True
        else:
            self._attr_available = False
        return old != (
            self._attr_available,
            self._attr_current_option,
            self._attr_options,
        )

    async def async_select_option(self, option: str) -> None:
        """Set the picture mode."""
        await self.hass.services.async_call(
            DOMAIN,
            SERVICE_SELECT_PICTURE_MODE,
            {ATTR_ENTITY_ID: self._mp_entity_id, ATTR_PICTURE_MODE: option},
            blocking=True,
        )
        self._attr_current_option = option
        self.async_write_ha_state()
