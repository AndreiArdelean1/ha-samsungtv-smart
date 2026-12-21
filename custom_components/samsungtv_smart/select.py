"""Picture mode and sound output of a SamsungTV, as select entities."""

from __future__ import annotations

from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import SamsungTVConfigEntry
from .api.ipcontrol import (
    SPEAKER_INTERNAL,
    SPEAKER_OPTICAL,
    ExternalSpeaker,
    IPControlError,
)
from .coordinator import IPControlCoordinator, SmartThingsCoordinator
from .entity import SamsungTVEntity

OPTION_TV_SPEAKER = "TV speaker"
OPTION_OPTICAL = "Optical"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SamsungTVConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the picture mode (SmartThings) and sound output (IP Control)."""
    data = entry.runtime_data
    entities: list[SelectEntity] = []
    if data.st_coordinator:
        entities.append(
            SamsungTVPictureMode(data.config, entry.entry_id, data.st_coordinator)
        )
    if coordinator := data.ip_coordinator:
        if coordinator.client.token:
            entities.append(
                SamsungTVSoundOutput(data.config, entry.entry_id, coordinator)
            )
        else:
            # the listener also keeps the coordinator polling, so it pairs once
            # the TV is on; the entity is added then
            remove_listener = None

            @callback
            def _add_when_paired() -> None:
                nonlocal remove_listener
                if coordinator.client.token and remove_listener:
                    remove_listener()
                    remove_listener = None
                    async_add_entities(
                        [SamsungTVSoundOutput(data.config, entry.entry_id, coordinator)]
                    )

            remove_listener = coordinator.async_add_listener(_add_when_paired)

            @callback
            def _stop_waiting() -> None:
                if remove_listener:
                    remove_listener()

            entry.async_on_unload(_stop_waiting)
    async_add_entities(entities)


class SamsungTVPictureMode(
    CoordinatorEntity[SmartThingsCoordinator], SamsungTVEntity, SelectEntity
):
    """Picture mode read from and set through SmartThings."""

    _attr_translation_key = "picture_mode"

    def __init__(
        self,
        config: dict[str, Any],
        entry_id: str,
        coordinator: SmartThingsCoordinator,
    ) -> None:
        """Initialize the entity."""
        CoordinatorEntity.__init__(self, coordinator)
        SamsungTVEntity.__init__(self, config, entry_id)
        self._attr_unique_id = f"{self._attr_unique_id}_picture_mode"

    @property
    def available(self) -> bool:
        """Return True while SmartThings reports the TV on, with its modes."""
        return super().available and bool(self.coordinator.st.picture_mode_list)

    @property
    def options(self) -> list[str]:
        """Return the TV's picture modes."""
        return list(self.coordinator.st.picture_mode_list or [])

    @property
    def current_option(self) -> str | None:
        """Return the current picture mode."""
        mode = self.coordinator.st.picture_mode
        return mode if mode in self.options else None

    async def async_select_option(self, option: str) -> None:
        """Set the picture mode."""
        await self.coordinator.st.async_set_picture_mode(option)
        # SmartThings keeps the new mode: show it now
        self.async_write_ha_state()


class SamsungTVSoundOutput(
    CoordinatorEntity[IPControlCoordinator],
    SamsungTVEntity,
    SelectEntity,
    RestoreEntity,
):
    """Sound output read and set over IP Control.

    The TV reports only "Internal" or "External", so for an external output the
    entity shows the one last chosen here.
    """

    _attr_translation_key = "sound_output"

    def __init__(
        self,
        config: dict[str, Any],
        entry_id: str,
        coordinator: IPControlCoordinator,
    ) -> None:
        """Initialize the entity."""
        CoordinatorEntity.__init__(self, coordinator)
        SamsungTVEntity.__init__(self, config, entry_id)
        self._attr_unique_id = f"{self._attr_unique_id}_sound_output"
        self._last_external: str | None = None

    async def async_added_to_hass(self) -> None:
        """Remember the external output chosen before a restart."""
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) and last.state not in (
            OPTION_TV_SPEAKER,
            STATE_UNAVAILABLE,
            STATE_UNKNOWN,
        ):
            self._last_external = last.state

    @property
    def _speakers(self) -> list[ExternalSpeaker]:
        """Return the external devices the TV lists now."""
        return self.coordinator.data.external_speakers if self.coordinator.data else []

    @property
    def available(self) -> bool:
        """Return True while the TV answers over IP Control."""
        data = self.coordinator.data
        return super().available and data is not None and data.reachable

    @property
    def options(self) -> list[str]:
        """Return the outputs: the TV speaker, optical and the listed devices."""
        options = [OPTION_TV_SPEAKER, OPTION_OPTICAL]
        options.extend(s.name for s in self._speakers if s.name not in options)
        return options

    @property
    def current_option(self) -> str | None:
        """Return the current output, None when it can't be told apart."""
        reported = self.coordinator.data.output if self.coordinator.data else None
        if not reported:
            return None
        value = reported.casefold()
        if value == SPEAKER_INTERNAL.casefold():
            return OPTION_TV_SPEAKER
        if value in (SPEAKER_OPTICAL.casefold(), "optical"):
            return OPTION_OPTICAL
        for speaker in self._speakers:
            # some firmware reports the device id of the external speaker
            if reported in (speaker.device_id, speaker.name):
                return speaker.name
        if self._last_external in self.options and self._last_external != (
            OPTION_TV_SPEAKER
        ):
            return self._last_external
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the output as the TV reports it, to help with unknown values."""
        data = self.coordinator.data
        return {"reported_output": data.output if data else None}

    async def async_select_option(self, option: str) -> None:
        """Change the sound output."""
        client = self.coordinator.client
        try:
            if option == OPTION_TV_SPEAKER:
                await client.async_set_speaker(SPEAKER_INTERNAL)
            elif option == OPTION_OPTICAL:
                await client.async_set_speaker(SPEAKER_OPTICAL)
            elif speaker := next((s for s in self._speakers if s.name == option), None):
                await client.async_set_external_speaker(speaker)
            else:
                raise HomeAssistantError(f"Unknown sound output: {option}")
        except IPControlError as exc:
            raise HomeAssistantError(
                f"The TV didn't change the sound output to {option}: {exc}"
            ) from exc
        if option != OPTION_TV_SPEAKER:
            self._last_external = option
        # read the result now, even right after an earlier change
        await self.coordinator.async_refresh()
