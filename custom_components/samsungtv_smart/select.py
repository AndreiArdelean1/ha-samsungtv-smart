"""Picture mode of a SamsungTV, as a select entity."""

from __future__ import annotations

from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import SamsungTVConfigEntry
from .coordinator import SmartThingsCoordinator
from .entity import SamsungTVEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SamsungTVConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the picture mode select for a TV linked to SmartThings."""
    if coordinator := entry.runtime_data.st_coordinator:
        async_add_entities(
            [
                SamsungTVPictureMode(
                    entry.runtime_data.config, entry.entry_id, coordinator
                )
            ]
        )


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
