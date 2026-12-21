"""SmartThings data of a SamsungTV, shared by its entities."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import logging
from typing import Any

from aiohttp import ClientConnectionError, ClientResponseError, ClientSession
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_API_KEY, CONF_DEVICE_ID
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api.ipcontrol import (
    ExternalSpeaker,
    IPControlAuthError,
    IPControlConnectionError,
    IPControlError,
    IPControlNotSupportedError,
    IPControlTimeoutError,
    SamsungIPControl,
)
from .api.smartthings import SmartThingsTV
from .const import (
    CONF_IP_CONTROL_PORT,
    CONF_IP_CONTROL_TOKEN,
    CONF_ST_ENTRY_UNIQUE_ID,
    CONF_USE_ST_CHANNEL_INFO,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

ST_UPDATE_INTERVAL = timedelta(seconds=15)
# while the SmartThings integration pushes the TV's changes, polling is only a
# safety net for missed events
ST_UPDATE_INTERVAL_WITH_PUSH = timedelta(seconds=60)
ST_DOMAIN = "smartthings"
# a requested refresh runs at once, then at most once in this many seconds
ST_REFRESH_COOLDOWN = 5
ST_UPDATE_TIMEOUT = 5
# how often the SmartThings integration's token is read again
ST_API_KEY_UPDATE_INTERVAL = timedelta(minutes=30)


class SmartThingsCoordinator(DataUpdateCoordinator[None]):
    """Poll a TV's SmartThings status; entities read it from `st`."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        config: dict[str, Any],
        session: ClientSession,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} SmartThings {entry.title}",
            update_interval=ST_UPDATE_INTERVAL,
            request_refresh_debouncer=Debouncer(
                hass, _LOGGER, cooldown=ST_REFRESH_COOLDOWN, immediate=True
            ),
        )
        self._api_key: str = config[CONF_API_KEY]
        self._st_entry_unique_id: str | None = config.get(CONF_ST_ENTRY_UNIQUE_ID)
        self._token_warning_logged = False
        self._next_token_check: datetime | None = None
        self._st_device_id: str = config[CONF_DEVICE_ID]
        self._unsub_push: CALLBACK_TYPE | None = None
        self.followed_entities: list[str] = []
        self.st = SmartThingsTV(
            api_key=self._api_key,
            device_id=config[CONF_DEVICE_ID],
            use_channel_info=True,
            session=session,
            api_key_callback=None if self.own_token else self._get_api_key,
        )

    @callback
    def async_follow_smartthings_integration(self) -> CALLBACK_TYPE:
        """Refresh when the SmartThings integration's entities of this TV change.

        That integration gets the TV's changes pushed by SmartThings, so ours show
        within seconds instead of at the next poll. Returns the function to stop.
        """
        self._async_follow_entities()
        unsub_registry = self.hass.bus.async_listen(
            er.EVENT_ENTITY_REGISTRY_UPDATED, self._async_registry_updated
        )

        @callback
        def stop() -> None:
            unsub_registry()
            self._async_unfollow()

        return stop

    @callback
    def _async_registry_updated(
        self, event: Event[er.EventEntityRegistryUpdatedData]
    ) -> None:
        """Look again for the entities when one of them changes or is added."""
        entity_id = event.data["entity_id"]
        if (
            entity_id in self.followed_entities
            or event.data.get("old_entity_id") in self.followed_entities
            or self._is_native_entity(entity_id)
        ):
            self._async_follow_entities()

    @callback
    def _is_native_entity(self, entity_id: str) -> bool:
        """Return True for an entity of this TV's SmartThings integration device."""
        entry = er.async_get(self.hass).async_get(entity_id)
        return (
            entry is not None
            and entry.platform == ST_DOMAIN
            and entry.device_id is not None
            and entry.device_id in self._native_device_ids()
        )

    @callback
    def _native_device_ids(self) -> set[str]:
        """Return the TV's device ids in the SmartThings integration."""
        dev_reg = dr.async_get(self.hass)
        ids = set()
        for st_entry in self.hass.config_entries.async_entries(ST_DOMAIN):
            if device := dev_reg.async_get_device_by_identifier(
                (ST_DOMAIN, self._st_device_id), st_entry.entry_id
            ):
                ids.add(device.id)
        return ids

    @callback
    def _async_follow_entities(self) -> None:
        """(Re)subscribe to the state of the TV's SmartThings integration entities."""
        ent_reg = er.async_get(self.hass)
        entity_ids = sorted(
            entry.entity_id
            for device_id in self._native_device_ids()
            for entry in er.async_entries_for_device(ent_reg, device_id)
            if entry.platform == ST_DOMAIN
        )
        if entity_ids == self.followed_entities:
            return
        self._async_unfollow()
        if not entity_ids:
            return
        _LOGGER.debug(
            "%s: following SmartThings integration entities %s",
            self.config_entry.title,
            entity_ids,
        )
        self.followed_entities = entity_ids
        self._unsub_push = async_track_state_change_event(
            self.hass, entity_ids, self._async_pushed_change
        )
        self.update_interval = ST_UPDATE_INTERVAL_WITH_PUSH

    @callback
    def _async_unfollow(self) -> None:
        """Stop following and poll at the normal rate."""
        if self._unsub_push:
            self._unsub_push()
            self._unsub_push = None
        self.followed_entities = []
        self.update_interval = ST_UPDATE_INTERVAL

    @callback
    def _async_pushed_change(self, event: Event[EventStateChangedData]) -> None:
        """Refresh after SmartThings pushed a change of the TV."""
        self.config_entry.async_create_background_task(
            self.hass, self.async_request_refresh(), f"{DOMAIN} pushed change"
        )

    @property
    def own_token(self) -> bool:
        """Return True for a token the user entered, not the SmartThings entry's."""
        return self._st_entry_unique_id is None

    def _get_api_key(self) -> str:
        """Return the SmartThings integration's token, saving it when it changed."""
        # late import: the package imports this module
        from . import get_smartthings_api_key  # noqa: PLC0415

        now = dt_util.utcnow()
        if self._next_token_check and now < self._next_token_check:
            return self._api_key
        self._next_token_check = now + ST_API_KEY_UPDATE_INTERVAL
        new_token = get_smartthings_api_key(self.hass, self._st_entry_unique_id)
        if not new_token:
            _LOGGER.warning(
                "Failed to retrieve SmartThings integration access token,"
                " using last available"
            )
            return self._api_key
        if new_token != self._api_key:
            _LOGGER.info("SmartThings access token updated")
            self._api_key = new_token
            self.hass.config_entries.async_update_entry(
                self.config_entry,
                data={**self.config_entry.data, CONF_API_KEY: new_token},
            )
        return self._api_key

    async def _async_update_data(self) -> None:
        """Read the TV's status from SmartThings."""
        use_channel_info = self.config_entry.options.get(CONF_USE_ST_CHANNEL_INFO)
        if use_channel_info is None:
            use_channel_info = True
        try:
            async with asyncio.timeout(ST_UPDATE_TIMEOUT):
                await self.st.async_device_update(use_channel_info)
        except ClientResponseError as exc:
            if exc.status == 401:
                if self.own_token:
                    # Home Assistant asks the user for a new token
                    raise ConfigEntryAuthFailed(
                        "SmartThings rejected the access token"
                    ) from exc
                # read the integration's token again at the next request
                self._next_token_check = None
                if not self._token_warning_logged:
                    # the SmartThings integration refreshes and re-authenticates
                    # its own token
                    _LOGGER.warning(
                        "SmartThings rejected the token of the SmartThings"
                        " integration used by %s: check that integration",
                        self.config_entry.title,
                    )
                    self._token_warning_logged = True
            raise UpdateFailed(f"SmartThings error: {exc}") from exc
        except (TimeoutError, ClientConnectionError) as exc:
            raise UpdateFailed(f"SmartThings not reachable: {exc!r}") from exc
        self._token_warning_logged = False


IP_CONTROL_UPDATE_INTERVAL = timedelta(seconds=30)


@dataclass
class SoundOutputState:
    """The TV's sound output, read over IP Control."""

    # False while the TV doesn't answer, e.g. when it is off
    reachable: bool = False
    # as the TV reports it: "Internal", "External", or a device id
    output: str | None = None
    external_speakers: list[ExternalSpeaker] = field(default_factory=list)


class IPControlCoordinator(DataUpdateCoordinator[SoundOutputState]):
    """Poll the TV's sound output over IP Control, pairing when needed.

    Like the remote control connection, a TV without a valid token is asked to
    pair once it is on: it shows an Allow prompt. A prompt that isn't allowed
    is shown again only after the TV has been off.
    """

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: SamsungIPControl,
        *,
        pair_declined: bool = False,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} IP Control {entry.title}",
            update_interval=IP_CONTROL_UPDATE_INTERVAL,
            request_refresh_debouncer=Debouncer(
                hass, _LOGGER, cooldown=1, immediate=True
            ),
        )
        self.client = client
        # the TV was asked to pair since it was last off
        self._pair_asked = pair_declined
        self._pair_timeout_logged = False

    async def _async_update_data(self) -> SoundOutputState:
        """Read the sound output and the external devices."""
        while self.client.token or await self._async_pair():
            try:
                output = await self.client.async_get_speaker()
                try:
                    speakers = await self.client.async_get_external_speakers()
                except IPControlNotSupportedError:
                    speakers = []
            except IPControlConnectionError as exc:
                # a TV that is off doesn't answer: not an error worth logging
                _LOGGER.debug("%s: IP Control not reachable: %s", self.name, exc)
                self._pair_asked = False
                return SoundOutputState()
            except IPControlAuthError as exc:
                _LOGGER.info(
                    "%s: the TV rejected the IP Control token: %s",
                    self.config_entry.title,
                    exc,
                )
                self.client.token = None
                continue
            except IPControlError as exc:
                raise UpdateFailed(f"IP Control error: {exc}") from exc
            return SoundOutputState(True, output, speakers)
        return SoundOutputState()

    async def _async_pair(self) -> bool:
        """Ask the TV to pair if it is on and wasn't asked yet; True once paired."""
        port = await self.client.async_probe()
        if port is None:
            # off, or IP Remote turned off: ask again the next time it is on
            self._pair_asked = False
            return False
        if self._pair_asked:
            return False
        self._pair_asked = True
        title = self.config_entry.title
        _LOGGER.info("%s: asking the TV to allow IP Control", title)
        self.client.port = port
        try:
            token = await self.client.async_pair()
        except IPControlTimeoutError:
            # each time the TV is turned on: a warning only the first time
            _LOGGER.log(
                logging.INFO if self._pair_timeout_logged else logging.WARNING,
                "%s: IP Control wasn't allowed on the TV in time. It is asked again"
                " the next time the TV is turned on. To stop this, choose Sound"
                " output (IP Control) > Turn off in the integration options",
                title,
            )
            self._pair_timeout_logged = True
            return False
        except IPControlError as exc:
            _LOGGER.warning("%s: IP Control pairing failed: %s", title, exc)
            return False
        entry = self.config_entry
        self.hass.config_entries.async_update_entry(
            entry,
            data={
                **entry.data,
                CONF_IP_CONTROL_PORT: port,
                CONF_IP_CONTROL_TOKEN: token,
            },
        )
        return True
