"""SmartThings TV integration."""

from __future__ import annotations

from collections.abc import Callable
import contextlib
from datetime import datetime, timedelta
from enum import Enum
import json
import logging

from aiohttp import (
    ClientConnectionError,
    ClientError,
    ClientResponse,
    ClientResponseError,
    ClientSession,
)
from homeassistant.util import Throttle, dt as dt_util

API_BASEURL = "https://api.smartthings.com/v1"
API_DEVICES = f"{API_BASEURL}/devices"

DEVICE_TYPE_OCF = "OCF"
DEVICE_TYPE_NAME_TV = "Samsung OCF TV"
DEVICE_TYPE_NAMES = ["Samsung OCF TV", "x.com.st.d.monitor"]


COMMAND_POWER_OFF = {
    "capability": "switch",
    "command": "off",
}
COMMAND_POWER_ON = {
    "capability": "switch",
    "command": "on",
}
COMMAND_REFRESH = {
    "capability": "refresh",
    "command": "refresh",
}
COMMAND_SET_SOURCE = {
    "capability": "mediaInputSource",
    "command": "setInputSource",
}
COMMAND_SET_VD_SOURCE = {
    "capability": "samsungvd.mediaInputSource",
    "command": "setInputSource",
}
COMMAND_MUTE = {
    "capability": "audioMute",
    "command": "mute",
}
COMMAND_UNMUTE = {
    "capability": "audioMute",
    "command": "unmute",
}
COMMAND_VOLUME_UP = {
    "capability": "audioVolume",
    "command": "volumeUp",
}
COMMAND_VOLUME_DOWN = {
    "capability": "audioVolume",
    "command": "volumeDown",
}
COMMAND_SET_VOLUME = {
    "capability": "audioVolume",
    "command": "setVolume",
}
COMMAND_CHANNEL_UP = {
    "capability": "tvChannel",
    "command": "channelUp",
}
COMMAND_CHANNEL_DOWN = {
    "capability": "tvChannel",
    "command": "channelDown",
}
COMMAND_SET_CHANNEL = {
    "capability": "tvChannel",
    "command": "setTvChannel",
}
COMMAND_PAUSE = {
    "capability": "mediaPlayback",
    "command": "pause",
}
COMMAND_PLAY = {
    "capability": "mediaPlayback",
    "command": "play",
}
COMMAND_STOP = {
    "capability": "mediaPlayback",
    "command": "stop",
}
COMMAND_FAST_FORWARD = {
    "capability": "mediaPlayback",
    "command": "fastForward",
}
COMMAND_REWIND = {
    "capability": "mediaPlayback",
    "command": "rewind",
}
# Sound and picture modes: TVs up to 2023 have the custom.* capabilities, newer
# ones (e.g. 2024 Frame TVs) only the samsungvd.* ones. Both report the mode by
# its name, and supportedPictureModes / supportedSoundModes list the names.
CAP_CUSTOM_SOUND_MODE = "custom.soundmode"
CAP_VD_SOUND_MODE = "samsungvd.soundMode"
CAP_CUSTOM_PICTURE_MODE = "custom.picturemode"
CAP_VD_PICTURE_MODE = "samsungvd.pictureMode"
CMD_SET_SOUND_MODE = "setSoundMode"
CMD_SET_PICTURE_MODE = "setPictureMode"

DIGITAL_TV = "digitalTv"

MIN_TIME_BETWEEN_UPDATES = timedelta(seconds=10)
# Pause after HTTP 429 when the answer has no usable Retry-After header
RATE_LIMIT_DEFAULT_PAUSE = 60
RATE_LIMIT_MAX_PAUSE = 600
_LOGGER = logging.getLogger(__name__)


def _headers(api_key: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }


def _command(command: dict, arguments: list | None = None) -> str:
    """Return the JSON body of a SmartThings command request."""
    cmd = {"component": "main", **command}
    if arguments:
        cmd["arguments"] = arguments
    return json.dumps({"commands": [cmd]})


def _str_value(dev_data: dict, name: str) -> str:
    """Return an attribute value as a string, empty if it is missing or null."""
    value = (dev_data.get(name) or {}).get("value")
    return "" if value is None else str(value)


class STStatus(Enum):
    """Represent SmartThings status."""

    STATE_OFF = 0
    STATE_ON = 1
    STATE_UNKNOWN = 2


class SmartThingsTV:
    """Class to read status for TV registered in SmartThings cloud."""

    def __init__(
        self,
        api_key: str,
        device_id: str,
        use_channel_info: bool = True,
        session: ClientSession | None = None,
        api_key_callback: Callable[[], str | None] | None = None,
    ):
        """Initialize SmartThingsTV."""
        self._api_key = api_key
        self._device_id = device_id
        self._use_channel_info = use_channel_info
        if session:
            self._session = session
            self._managed_session = False
        else:
            self._session = ClientSession()
            self._managed_session = True

        self._device_name = None
        self._state = STStatus.STATE_UNKNOWN
        self._prev_state = STStatus.STATE_UNKNOWN
        self._muted = False
        self._volume = 10
        self._source_list = None
        self._source_list_map = None
        self._source = ""
        self._channel = ""
        self._channel_name = ""
        self._sound_mode = None
        self._sound_mode_list = None
        self._picture_mode = None
        self._picture_mode_list = None
        self._sound_mode_map: list[dict] = []
        self._picture_mode_map: list[dict] = []
        self._capabilities: set[str] | None = None
        self._rate_limited_until: datetime | None = None

        self._is_forced_val = False
        self._forced_count = 0

        self._api_key_callback = api_key_callback

    def _check_response(self, resp: ClientResponse) -> None:
        """Raise for an error status, and pause updates when rate limited."""
        if resp.status == 429:
            try:
                retry_after = int(resp.headers.get("Retry-After", ""))
            except ValueError:
                retry_after = RATE_LIMIT_DEFAULT_PAUSE
            retry_after = max(1, min(retry_after, RATE_LIMIT_MAX_PAUSE))
            if self._rate_limited_until is None:
                _LOGGER.warning(
                    "SmartThings rate limit reached, updates paused for %s seconds",
                    retry_after,
                )
            self._rate_limited_until = dt_util.utcnow() + timedelta(seconds=retry_after)
        resp.raise_for_status()

    def _is_rate_limited(self) -> bool:
        """Return True while updates are paused after a rate limit answer."""
        if self._rate_limited_until is None:
            return False
        if dt_util.utcnow() < self._rate_limited_until:
            return True
        self._rate_limited_until = None
        return False

    def __enter__(self):
        return self

    def __exit__(self, ext_type, ext_value, ext_traceback):
        pass

    def _get_api_key(self) -> str:
        """Get API key used to connect to smartthink."""
        if self._api_key_callback is not None:
            if api_key := self._api_key_callback():
                self._api_key = api_key
        return self._api_key

    @property
    def api_key(self) -> str:
        """Return current api_key."""
        return self._api_key

    @property
    def device_id(self) -> str:
        """Return current device_id."""
        return self._device_id

    @property
    def device_name(self) -> str:
        """Return current device_name."""
        return self._device_name

    @property
    def state(self):
        """Return current state."""
        return self._state

    @property
    def prev_state(self):
        """Return current state."""
        return self._prev_state

    @property
    def muted(self) -> bool:
        """Return current muted state."""
        return self._muted

    @property
    def volume(self) -> int:
        """Return current volume."""
        return self._volume

    @property
    def source(self) -> str:
        """Return current source."""
        return self._source

    @property
    def channel(self) -> str:
        """Return current channel."""
        return self._channel

    @property
    def channel_name(self) -> str:
        """Return current channel name."""
        return self._channel_name

    @property
    def source_list(self):
        """Return available source list."""
        return self._source_list

    @property
    def sound_mode(self):
        """Return current sound mode."""
        if self._state != STStatus.STATE_ON:
            return None
        return self._sound_mode

    @property
    def sound_mode_list(self):
        """Return available sound modes."""
        if self._state != STStatus.STATE_ON:
            return None
        return self._sound_mode_list

    @property
    def picture_mode(self):
        """Return current picture mode."""
        if self._state != STStatus.STATE_ON:
            return None
        return self._picture_mode

    @property
    def picture_mode_list(self):
        """Return available picture modes."""
        if self._state != STStatus.STATE_ON:
            return None
        return self._picture_mode_list

    def get_source_name(self, source_id: str) -> str:
        """Get source name based on source id."""
        if not self._source_list_map:
            return ""
        if source_id.upper() == DIGITAL_TV.upper():
            source_id = "dtv"
        for map_value in self._source_list_map:
            map_id = map_value.get("id")
            if map_id and map_id == source_id:
                return map_value.get("name", "")
        return ""

    def _get_source_list_from_map(self) -> list:
        """Return source list from source map."""
        if not self._source_list_map:
            return []
        source_list = []
        for map_value in self._source_list_map:
            if source_id := map_value.get("id"):
                if source_id.upper() == "DTV":
                    source_list.append(DIGITAL_TV)
                else:
                    source_list.append(source_id)
        return source_list

    def set_application(self, app_id):
        """Set running application info."""
        if self._use_channel_info:
            self._channel = ""
            self._channel_name = app_id
            self._is_forced_val = True
            self._forced_count = 0

    def _set_source(self, source):
        """Set current source info."""
        if source != self._source:
            self._source = source
            self._channel = ""
            self._channel_name = ""
            self._is_forced_val = True
            self._forced_count = 0

    @staticmethod
    def _load_json_list(dev_data, list_name):
        """Return a list attribute, which may be a list or a JSON string."""
        json_list = (dev_data.get(list_name) or {}).get("value")
        if isinstance(json_list, list):
            return json_list
        load_list = []
        if json_list:
            with contextlib.suppress(TypeError, ValueError):
                load_list = json.loads(json_list)
        return load_list if isinstance(load_list, list) else []

    @staticmethod
    def _mode_names(mode_list: list, mode_map: list) -> list[str]:
        """Return the mode names, from the list or else from the id/name map."""
        if mode_list:
            return [str(mode) for mode in mode_list]
        return [
            str(item["name"])
            for item in mode_map
            if isinstance(item, dict) and item.get("name")
        ]

    @staticmethod
    def _mode_name(mode: str, names: list[str], mode_map: list) -> str | None:
        """Return the name of a mode given by name or by id, None if unknown."""
        if mode in names:
            return mode
        for item in mode_map:
            if isinstance(item, dict) and item.get("id") == mode and item.get("name"):
                return str(item["name"])
        return None

    async def _async_load_capabilities(self) -> set[str]:
        """Return the capabilities of the main component, loaded once."""
        if self._capabilities is None:
            async with self._session.get(
                f"{API_DEVICES}/{self._device_id}",
                headers=_headers(self._get_api_key()),
            ) as resp:
                self._check_response(resp)
                data = await resp.json()
            capabilities: set[str] = set()
            for component in data.get("components") or []:
                if component.get("id") == "main":
                    capabilities = {
                        cap["id"]
                        for cap in component.get("capabilities") or []
                        if cap.get("id")
                    }
            self._capabilities = capabilities
        return self._capabilities

    async def _async_mode_command(
        self, custom_capability: str, vd_capability: str, command: str
    ) -> dict:
        """Return the mode command for the capability the TV has."""
        try:
            capabilities = await self._async_load_capabilities()
        except (ClientError, TimeoutError) as exc:
            _LOGGER.debug("Unable to read the SmartThings capabilities: %s", exc)
            capabilities = set()
        capability = custom_capability
        if vd_capability in capabilities and custom_capability not in capabilities:
            capability = vd_capability
        return {"capability": capability, "command": command}

    @staticmethod
    async def get_devices_list(api_key, session: ClientSession, device_label=""):
        """Get list of available SmartThings devices"""

        result = {}

        async with session.get(
            API_DEVICES,
            headers=_headers(api_key),
            raise_for_status=True,
        ) as resp:
            device_list = await resp.json()

        if device_list:
            _LOGGER.debug("SmartThings available devices: %s", str(device_list))

            for dev in device_list.get("items", []):
                if (device_id := dev.get("deviceId")) is None:
                    continue
                if dev.get("type", "") != DEVICE_TYPE_OCF:
                    continue

                label = dev.get("label", "")
                if device_label:
                    if label != device_label:
                        continue
                elif dev.get("deviceTypeName", "") not in DEVICE_TYPE_NAMES:
                    continue

                result[device_id] = {
                    "name": dev.get("name", f"TV ID {device_id}"),
                    "label": label,
                }

        _LOGGER.info("SmartThings discovered TV devices: %s", str(result))

        return result

    @Throttle(MIN_TIME_BETWEEN_UPDATES)
    async def _device_refresh(self, **kwargs):
        """Refresh device status on SmartThings"""

        device_id = self._device_id
        if not device_id:
            return

        api_device = f"{API_DEVICES}/{device_id}"
        api_command = f"{api_device}/commands"

        if self._use_channel_info:
            async with self._session.post(
                api_command,
                headers=_headers(self._get_api_key()),
                data=_command(COMMAND_REFRESH),
                raise_for_status=False,
            ) as resp:
                if resp.status == 409:
                    self._state = STStatus.STATE_OFF
                    return
                self._check_response(resp)
                await resp.json()

        return

    async def _async_send_command(self, data_cmd):
        """Send a command via SmartThings"""
        device_id = self._device_id
        if not device_id:
            return
        if not data_cmd:
            return

        api_device = f"{API_DEVICES}/{device_id}"
        api_command = f"{api_device}/commands"

        async with self._session.post(
            api_command,
            headers=_headers(self._get_api_key()),
            data=data_cmd,
        ) as resp:
            self._check_response(resp)
            await resp.json()

        await self._device_refresh()

    async def async_device_health(self):
        """Check device availability"""

        device_id = self._device_id
        if not device_id:
            return False

        api_device = f"{API_DEVICES}/{device_id}"
        api_device_health = f"{api_device}/health"

        # this get the real status of the device
        async with self._session.get(
            api_device_health,
            headers=_headers(self._get_api_key()),
        ) as resp:
            self._check_response(resp)
            health = await resp.json()

        _LOGGER.debug(health)

        return health.get("state") == "ONLINE"

    async def async_device_update(self, use_channel_info: bool = None):
        """Query device status on SmartThing"""

        device_id = self._device_id
        if not device_id:
            return

        if use_channel_info is not None:
            self._use_channel_info = use_channel_info

        if self._is_rate_limited():
            # keep the last known state until the pause ends
            return

        api_device = f"{API_DEVICES}/{device_id}"
        api_device_status = f"{api_device}/states"
        # not used, just for reference
        # api_device_main_status = f"{api_device}/components/main/status"

        self._prev_state = self._state

        try:
            is_online = await self.async_device_health()
        except ClientResponseError as exc:
            self._state = STStatus.STATE_UNKNOWN
            if exc.status == 401:
                # a rejected token: the caller asks for a new one
                raise
            return
        except TimeoutError, ClientConnectionError:
            self._state = STStatus.STATE_UNKNOWN
            return

        if is_online:
            self._state = STStatus.STATE_ON
        else:
            self._state = STStatus.STATE_OFF
            return

        await self._device_refresh()
        if self._state == STStatus.STATE_OFF:
            return

        async with self._session.get(
            api_device_status,
            headers=_headers(self._get_api_key()),
        ) as resp:
            self._check_response(resp)
            data = await resp.json()

        _LOGGER.debug(data)

        dev_data = data.get("main") or {}
        # "ONLINE" only means connected to the cloud: TVs that stay connected
        # in standby (e.g. network standby) report their switch as off
        if _str_value(dev_data, "switch").lower() == "off":
            self._state = STStatus.STATE_OFF
            return

        # Volume
        device_volume = _str_value(dev_data, "volume")
        if device_volume.isdigit():
            self._volume = int(device_volume) / 100
        else:
            self._volume = 0

        # Muted state
        device_muted = (dev_data.get("mute") or {}).get("value", "")
        self._muted = device_muted == "mute"

        # Sound Mode
        self._sound_mode = (dev_data.get("soundMode") or {}).get("value")
        self._sound_mode_map = self._load_json_list(dev_data, "supportedSoundModesMap")
        self._sound_mode_list = self._mode_names(
            self._load_json_list(dev_data, "supportedSoundModes"),
            self._sound_mode_map,
        )

        # Picture Mode
        self._picture_mode = (dev_data.get("pictureMode") or {}).get("value")
        self._picture_mode_map = self._load_json_list(
            dev_data, "supportedPictureModesMap"
        )
        self._picture_mode_list = self._mode_names(
            self._load_json_list(dev_data, "supportedPictureModes"),
            self._picture_mode_map,
        )

        # Sources and channel
        self._source_list_map = self._load_json_list(
            dev_data, "supportedInputSourcesMap"
        )
        # self._source_list = self._load_json_list(dev_data, "supportedInputSources")
        self._source_list = self._get_source_list_from_map()

        if self._is_forced_val and self._forced_count <= 0:
            self._forced_count += 1
            return
        self._is_forced_val = False
        self._forced_count = 0

        # Some TVs report these as null.
        device_source = _str_value(dev_data, "inputSource")
        device_tv_chan = _str_value(dev_data, "tvChannel")
        device_tv_chan_name = _str_value(dev_data, "tvChannelName")

        if device_source:
            if device_source.upper() == DIGITAL_TV.upper():
                device_source = DIGITAL_TV
        self._source = device_source
        # if the status is not refreshed this info may become not reliable
        if self._use_channel_info:
            self._channel = device_tv_chan
            self._channel_name = device_tv_chan_name
        else:
            self._channel = ""
            self._channel_name = ""

    async def async_turn_off(self):
        """Turn off TV via SmartThings"""
        data_cmd = _command(COMMAND_POWER_OFF)
        await self._async_send_command(data_cmd)

    async def async_turn_on(self):
        """Turn on TV via SmartThings"""
        data_cmd = _command(COMMAND_POWER_ON)
        await self._async_send_command(data_cmd)

    async def async_send_command(self, cmd_type, command=""):
        """Send a command to the device"""
        data_cmd = None

        if cmd_type == "setvolume":  # sets volume
            data_cmd = _command(COMMAND_SET_VOLUME, [int(command)])
        elif cmd_type == "stepvolume":  # steps volume up or down
            if command == "up":
                data_cmd = _command(COMMAND_VOLUME_UP)
            elif command == "down":
                data_cmd = _command(COMMAND_VOLUME_DOWN)
        elif cmd_type == "audiomute":  # mutes audio
            if command == "on":
                data_cmd = _command(COMMAND_MUTE)
            elif command == "off":
                data_cmd = _command(COMMAND_UNMUTE)
        elif cmd_type == "selectchannel":  # changes channel
            data_cmd = _command(COMMAND_SET_CHANNEL, [command])
        elif cmd_type == "stepchannel":  # steps channel up or down
            if command == "up":
                data_cmd = _command(COMMAND_CHANNEL_UP)
            elif command == "down":
                data_cmd = _command(COMMAND_CHANNEL_DOWN)
        else:
            return

        await self._async_send_command(data_cmd)

    async def async_select_source(self, source):
        """Select source"""
        # if source not in self._source_list:
        #     return
        data_cmd = _command(COMMAND_SET_SOURCE, [source])
        # set property to reflect new changes
        self._set_source(source)
        await self._async_send_command(data_cmd)

    async def async_select_vd_source(self, source):
        """Select source"""
        # if source not in self._source_list:
        #     return
        data_cmd = _command(COMMAND_SET_VD_SOURCE, [source])
        await self._async_send_command(data_cmd)

    async def async_set_sound_mode(self, mode):
        """Select sound mode, by name or by id."""
        if self._state != STStatus.STATE_ON:
            return
        name = self._mode_name(mode, self._sound_mode_list or [], self._sound_mode_map)
        if name is None:
            raise InvalidSmartThingsSoundMode()
        command = await self._async_mode_command(
            CAP_CUSTOM_SOUND_MODE, CAP_VD_SOUND_MODE, CMD_SET_SOUND_MODE
        )
        await self._async_send_command(_command(command, [name]))
        self._sound_mode = name

    async def async_set_picture_mode(self, mode):
        """Select picture mode, by name or by id."""
        if self._state != STStatus.STATE_ON:
            return
        name = self._mode_name(
            mode, self._picture_mode_list or [], self._picture_mode_map
        )
        if name is None:
            raise InvalidSmartThingsPictureMode()
        command = await self._async_mode_command(
            CAP_CUSTOM_PICTURE_MODE, CAP_VD_PICTURE_MODE, CMD_SET_PICTURE_MODE
        )
        await self._async_send_command(_command(command, [name]))
        self._picture_mode = name


class InvalidSmartThingsSoundMode(RuntimeError):
    """Selected sound mode is invalid."""


class InvalidSmartThingsPictureMode(RuntimeError):
    """Selected picture mode is invalid."""
