"""Base SamsungTV Entity."""

from __future__ import annotations

from typing import Any

from homeassistant.const import CONF_HOST, CONF_ID, CONF_MAC, CONF_NAME
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import CONF_DEVICE_MODEL, CONF_DEVICE_NAME, CONF_DEVICE_OS, DOMAIN


class SamsungTVEntity(Entity):
    """Defines a base SamsungTV entity."""

    _attr_has_entity_name = True

    def __init__(self, config: dict[str, Any], entry_id: str) -> None:
        """Initialize the class."""
        self._name = config.get(CONF_NAME, config[CONF_HOST])
        self._mac = config.get(CONF_MAC)
        self._attr_unique_id = config.get(CONF_ID, entry_id)

        model = config.get(CONF_DEVICE_MODEL, "Samsung TV")
        if dev_name := config.get(CONF_DEVICE_NAME):
            model = f"{model} ({dev_name})"

        # DeviceInfo is a dataclass since Home Assistant 2026.12, so build it in one
        # go: setting its fields like dict items is deprecated
        device_info: dict[str, Any] = {
            "manufacturer": "Samsung Electronics",
            "model": model,
            "name": self._name,
        }
        if self.unique_id:
            device_info["identifiers"] = {(DOMAIN, self.unique_id)}
        if dev_os := config.get(CONF_DEVICE_OS):
            device_info["sw_version"] = dev_os
        if self._mac:
            device_info["connections"] = {(CONNECTION_NETWORK_MAC, self._mac)}
        self._attr_device_info = DeviceInfo(**device_info)
