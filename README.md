# SamsungTV Smart for Home Assistant

[![Home Assistant Marketplace custom repository](https://img.shields.io/badge/Marketplace-custom%20repository-blue.svg?style=for-the-badge)](https://www.home-assistant.io/integrations/marketplace/)
[![Release](https://img.shields.io/github/v/release/AndreiArdelean1/ha-samsungtv-smart?style=for-the-badge)](https://github.com/AndreiArdelean1/ha-samsungtv-smart/releases)
[![License](https://img.shields.io/github/license/AndreiArdelean1/ha-samsungtv-smart?style=for-the-badge)](LICENSE)

A custom integration to control Samsung Smart TVs (Tizen, 2016 and newer) in [Home Assistant](https://www.home-assistant.io).
It is a modified version of the built-in [samsungtv](https://www.home-assistant.io/integrations/samsungtv/) integration
with extra features.

This repository is a maintained fork of [ollo69/ha-samsungtv-smart](https://github.com/ollo69/ha-samsungtv-smart),
which itself started from [SamsungTV Tizen](https://github.com/jaruba/ha-samsungtv-tizen). See [Credits](#credits).

# Features

* Finds TVs on your network and follows them when their IP address changes
* Send keys and chained keys with Home Assistant actions
* Supports assistant commands (Google Home; Alexa should work too, but is untested)
* Extended volume control
* Customizable source list in the media player
* Cast video URLs and YouTube videos to the TV
* Art Mode on Frame TVs
* SmartThings Cloud API for more: TV channel names, the selected HDMI source, picture and sound modes, and more keys
  to change the input source
* Logos of TV channels (requires SmartThings) and apps
* Sound output (TV speaker, optical, HDMI ARC/eARC device) over the TV's local IP Control, paired like the remote
  control (beta)

![N|Solid](https://i.imgur.com/8mCGZoO.png)
![N|Solid](https://i.imgur.com/t3e4bJB.png)

# Installation

### From the Marketplace (Home Assistant 2026.11 and newer)

1. Go to **Settings → Marketplace**.
2. Add `https://github.com/AndreiArdelean1/ha-samsungtv-smart` as a custom repository with the type **Integration**. Adding a custom repository asks you to sign in
   with GitHub.
3. Find **SamsungTV Smart** in the Marketplace and download it.
4. Restart Home Assistant.

If the original ollo69 version is installed, remove it from the Marketplace (or HACS) before you download this one.
Your configured TVs stay, because both use the `samsungtv_smart` domain.

### By hand

The integration needs Home Assistant 2026.10 or newer. Download `samsungtv_smart.zip` from the
[latest release](https://github.com/AndreiArdelean1/ha-samsungtv-smart/releases/latest) and unpack it into `custom_components/samsungtv_smart` in your Home Assistant
configuration folder:

```bash
mkdir -p custom_components/samsungtv_smart
cd custom_components/samsungtv_smart
wget https://github.com/AndreiArdelean1/ha-samsungtv-smart/releases/latest/download/samsungtv_smart.zip
unzip samsungtv_smart.zip && rm samsungtv_smart.zip
```

Then restart Home Assistant.

# Configuration

Once the component has been installed, you need to configure it in order to make it work.
Set up the integration using the Home Assistant web interface. You can optionally supply additional settings in `configuration.yaml`.

**Important**: To complete the configuration procedure properly, you must be sure that your **TV is turned on and
connected to the LAN (wired or wireless)**. Stay near to your TV during configuration because probably you will need
to accept the access request that will prompt on your TV screen.

**Subnet/VLAN**
Samsung SmartTV does not allow WebSocket connections across different subnets or VLANs. If your TV is not on the same subnet as Home Assistant this will fail. It may be possible to bypass this issue by using IP ***Masquerading*** or a ***Proxy***.

**Note**: To use **SmartThings (strongly suggested)**, configure the native Home Assistant SmartThings integration (recommended), or provide a personal access token as explained in [this guide](https://github.com/AndreiArdelean1/ha-samsungtv-smart/blob/master/docs/Smartthings.md).
Also make sure your **TV is logged into your SmartThings account** and **registered in SmartThings phone app** before
starting configuration.

**How the state is updated**: the integration checks the TV on your network every 15 seconds, and the TV's own
connection reports some changes (such as Art Mode) right away. SmartThings is read every 15 seconds too. If the TV is
also in Home Assistant's native SmartThings integration, which receives SmartThings changes by push, a change there
refreshes this integration within seconds, and the regular SmartThings check slows to once a minute as a safety net.

### Option A: Configuration using the web UI [**recommended**]

[![Add the SamsungTV Smart integration to your Home Assistant.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=samsungtv_smart)

Turned-on TVs on your network are usually discovered: they show up under **Discovered** in Settings > Devices &
services, with their address and name filled in. Click **Add** and continue from step 2. Otherwise:

1. In Home Assistant, go to Settings > Devices & services > Add integration and search for **SamsungTV Smart**.
2. Enter the TV's IP address and entity name. To enable SmartThings, select an existing native SmartThings entry or enter a personal access token, not both. Then click 'Submit'.
3. **Important**: look for your TV screen and confirm **immediately** with OK if a popup appear.
4. Congrats! You're all set!

If a configured TV gets a new IP address, Home Assistant picks it up when it sees the TV on the network again.

If SmartThings rejects your personal access token (for example because it expired or was revoked), Home Assistant shows
a **Reconfigure** prompt for the TV under Settings > Devices & services: enter a new token there, or select a native
SmartThings entry to take the token from.

**Note**: be sure that your TV and HA are connected to the same VLAN. Websocket connection through different VLAN normally
not work because not supported by Samsung TV.
If you have errors during configuration, try to power cycle your TV. This will close running applications that can prevent
websocket connection initialization.

### Option B: Configuration via editing `configuration.yaml`

**From v0.3.16 initial configuration from yaml is not allowed.**<br>
You can still use `configuration.yaml` to set the additional parameter as explained below.

## Configuration options

In Home Assistant, go to Settings > Devices & services, find the **SamsungTV Smart** integration entry for your TV and open its configuration options.<br/>
Here you can change the following options:

- **Use SmartThings TV Status information**<br/>
(default = True)<br/>
**This option is available only if SmartThings is configured.**
When enabled the component will try to retrieve from SmartThings the information
about the TV Status. This information is always used in conjunction with local ping result.<br/>

- **Use SmartThings TV Channels information**<br/>
(default = True)<br/>
**This option is available only if SmartThings is configured.**
When enabled the component will try to retrieve from SmartThings the information about the TV Channel
and TV Channel Name or the Running App<br/>
**Note: in some case this information is not properly updated, disabled it you have incorrect information.**<br/>

- **Use SmartThings TV Channels number information**<br/>
(default = False)<br/>
**This option is available only if SmartThings is configured.**
When enabled then the TV Channel Names will show as media titles, by setting this to True the
TV Channel Number will also be attached to the end of the media title (when applicable).<br/>
**Note: not always SmartThings provide the information for channel_name and channel_number.**<br/>

- **Logo options**<br/>
The background color and channel / service logo preference to use, example: "white-color" (background: white, logo: color).<br/>
Supported options: Disabled, White background (color logo), Blue background (color or white logo), Dark background (white logo), and Transparent background (color or white logo).<br/>
Default value: White background, Color logo<br/>
Notice that your logo is missing or outdated? In case of a missing TV channel logo also make sure you have Smartthings enabled.
This is required for the component to know the name of the TV channel.<br/>
Check guide [here](https://github.com/jaruba/ha-samsungtv-tizen/blob/master/Logos.md)
for updating the logo database this component is relying on.

- **Allow use of local logo images**<br/>
(default = True)<br/>
When enabled the integration will try to get logo image for the current media from the `www/samsungtv_smart_logos` sub folder of home-assistant configuration folder.
You can add new logo images in this folder, using the following rules for logo filename:
  - must be equal to the name of the `media_title` attribute, removing space, `_` and `.` characters and replacing `+` character with
  the string `plus`
  - must have the `.png` suffix
  - must be in `png` format (suggested size is 400x400 pixels)

- **Applications list load mode at startup**<br/>
Possible values: `All Apps` (default), `Default Apps` and `Not Load`<br/>
This option determine the mode application list is automatic generated.<br>
With `All Apps` the list will contain all apps installed on the TV, with `Default Apps` will be generated a minimal list
with only the most common application, with `Not Load` application list will be empty.<br/>
**Note: If a custom `Application List` in config options is defined this option is not available.**<br>

- **Method used to turn on TV**<br/>
Possible values: `WOL Packet` (default) and `SmartThings`<br/>
**This option is available only if SmartThings is configured.**
WOL Packet is better when TV use wired connection.<br/>
SmartThings normally work only when TV use wireless connection.<br/>

- **Show advanced options**<br/>
Selecting this option and clicking submit a new options menu is opened containing the list of other options described below.

### Advanced options

- **Applications launch method used**<br/>
Possible values: `Control Web Socket Channel` (default), `Remote Web Socket Channel` and `Rest API Call`<br/>
This option determine the mode used to launch applications.<br/>
Use `Rest API Call` only if the other 2 methods do not work.<br/>

- **Number of times WOL packet is sent to turn on TV**<br/>
(default = 1, range from 1 to 5)<br/>
This option allow to configure the number of time the WOL packet is sent to turn on TV. Increase the value
until the TV properly turn-on.<br/>

- **TCP port used to check power status**<br/>
(default = 0, range from 0 to 65535)<br/>
With this option is possible to check the availability of a specific port to determinate power status instead
of using ICMP echo. To continue use ICMP echo, leave the value to `0`, otherwise set a port that is known becoming
available when TV is on (possible working ports, depending on TV models, are `9110`, `9119`, `9197`).</br>
**N.B. If you set an invalid port here, TV is always reported as `off`.**</br>

- **Binary sensor to help detect power status**<br/>
An external `binary_sensor` selectable from a list that can be used to determinate TV power status.<br/>
This can be any available `binary_sensor` that can better determinate the status of the TV, for example a
`binary_sensor` based on TV power consumption. It is suggested to not use a sensor based on `ping` platform
because this method is already implemented by the integration.</br>

- **Use volume mute status to detect fake power ON**<br/>
(default = False)<br/>
When enabled try to detect fake power on based on the Volume mute state, based on the assumption that when the
TV is powered on the volume is always unmuted.<br/>

- **Dump apps list on log file at startup**<br/>
(default = False)<br/>
When enabled the component will try to dump the list of available apps on TV in the HA log file at Info level.
The dump of the apps may not work for some TV models.<br/>

- **Power button switch to art mode**<br/>
(default = False)<br/>
When enabled the power button in UI will be used to toggle from `On` to `Art Mode` (and vice versa) and will not
power off the TV (you can still use the `turn off` service to power off the TV).<br/>
**Note: This option is valid only for TV that support `Art Mode` ("The Frame" models).**<br>

### Synched entities configuration

- **List of entity to Power OFF with TV**<br/>
A list of HA entity to Turn OFF when the TV entity is turned OFF (maximum 4). Select entities from list.
This call the service `homeassistant.turn_off` for maximum the first 4 entity in the provided list.<br/>

- **List of entity to Power ON with TV**<br/>
A list of HA entity to Turn ON when the TV entity is turned ON (maximum 4).  Select entities from list.
This call the service `homeassistant.turn_on` for maximum the first 4 entity in the provided list.<br/>

### Sources list configuration

This contains the KEYS visible sources in the dropdown list in media player UI.<br/>
You can configure the pair list `Name: Key` using the yaml editor in the option page. If a source list is present in
`configuration.yaml`, it will be imported in the options the first time that the integration is loaded.<br/>

Default value:<br/>
```
    1| TV: KEY_TV
    2| HDMI: KEY_HDMI
```

If SmartThings is [configured](https://github.com/AndreiArdelean1/ha-samsungtv-smart/blob/master/docs/Smartthings.md) and the
source_list not, the component will try to identify and configure automatically the sources configured on the TV with
the relative associated names (new feature, tested on QLed TV). The created list is available in the HA log file.<br/>
You can also chain KEYS, example:
```
    1| TV: KEY_SOURCES+KEY_ENTER
```

And even add delays (in milliseconds) between sending KEYS, example:<br/>
```
    1| TV: KEY_SOURCES+500+KEY_ENTER
```

Resources: [key codes](https://github.com/AndreiArdelean1/ha-samsungtv-smart/blob/master/docs/Key_codes.md) / [key patterns](https://github.com/AndreiArdelean1/ha-samsungtv-smart/blob/master/docs/Key_chaining.md)<br/>
**Warning: changing input source with voice commands only works if you set the device name in `source_list` as one of
the whitelisted words that can be seen on [this page](https://web.archive.org/web/20181218120801/https://developers.google.com/actions/reference/smarthome/traits/modes#mode-settings)
(under "Mode Settings")**<br/>

### Application list configuration

This contains the APPS visible sources in the dropdown list in media player UI.<br/>
You can configure the pair list `Name: Key` using the yaml editor in the option page. If an application list is present in
`configuration.yaml`, it will be imported in the options the first time that the integration is loaded.<br/>

If the `Application list` is not manually configured, the integration will try to automatically generate a list
of available applications. Enable **Dump apps list on log file at startup** to log the installed applications at Info level. This list can be used to create a manual
list following [app_list guide](https://github.com/AndreiArdelean1/ha-samsungtv-smart/blob/master/docs/App_list.md). Automatic list
generation not work with some TV models.<br/>

Example value:
```
    1| Netflix: "11101200001"
    2| YouTube: "111299001912"
    3| Spotify: "3201606009684"
```

Known lists of App IDs: [List 1](https://github.com/tavicu/homebridge-samsung-tizen/issues/26#issuecomment-447424879),
[List 2](https://github.com/Ape/samsungctl/issues/75#issuecomment-404941201)<br/>

### Channel list configuration

This contains the tv CHANNELS visible sources in the dropdown list in media player UI. To guarantee performance keep the list small,
recommended maximum 30 channels.<br/>
You can configure the pair list `Name: Key` using the yaml editor in the option page. If a channel list is present in
`configuration.yaml`, it will be imported in the options the first time that the integration is loaded.<br/>

Example value:
```
    1| MTV: "14"
    2| Eurosport: "20"
    3| TLC: "21"
```

You can also specify the source that must be used for every channel. The source must be one of the source name defined in the `source_list`<br/>
Example value:
```
    1| MTV: 14@TV
    2| Eurosport: 20@TV
    3| TLC: 21@HDMI
```

Digital sub-channels are written with a dot or a dash between the two numbers, like `7.1` or `7-1`. With SmartThings
the value is sent as it is; without it, the integration presses the digits with the remote's "-" key (`KEY_PLUS100`)
between them.

## Custom configuration parameters

You can configure additional option for the component using configuration variable in `configuration.yaml` section.<br/>

Section in `configuration.yaml` file can also not be present and is not required for component to work. If you
want to configure any parameters, you must create one section that start with `- host` as shown in the example below:<br/>
```
samsungtv_smart:
  - host: <YOUR TV IP ADDRES>
    ...
```
Then you can add any of the following parameters:<br/>

- **mac:**<br/>
(string)(Optional)<br/>
This is an optional value, normally is automatically detected during setup phase and so is not required to specify it.
You should try to configure this parameter only if the setup fail in the detection.<br/>
The mac-address is used to turn on the TV. If you set it manually, you must find the right value from the TV Menu or
from your network router.<br/>

- **broadcast_address:**<br/>
(string)(Optional)<br/>
**Do not set this option if you do not know what it does, it can break turning your TV on.**<br/>
The ip address of the host to send the magic packet (for wakeonlan) to if the "mac" property is also set.<br/>
Default value: "255.255.255.255"<br/>
Example value: "192.168.1.255"<br/>

### Deprecated configuration parameters

Deprecated parameters were used by old integration version. Are still valid but normally are automatically imported
in application options and not used anymore, so after first import can be removed from `configuration.yaml`.

- **source_list:**<br/>
(json)(Optional)<br/>
This contains the KEYS visible sources in the dropdown list in media player UI.<br/>
Default value: '{"TV": "KEY_TV", "HDMI": "KEY_HDMI"}'<br/>
If SmartThings is [configured](https://github.com/AndreiArdelean1/ha-samsungtv-smart/blob/master/docs/Smartthings.md) and the
source_list not, the component will try to identify and configure automatically the sources configured on the TV with
the relative associated names (new feature, tested on QLed TV). The created list is available in the HA log file.<br/>
You can also chain KEYS, example: '{"TV": "KEY_SOURCES+KEY_ENTER"}'<br/>
And even add delays (in milliseconds) between sending KEYS, example:<br/>
    '{"TV": "KEY_SOURCES+500+KEY_ENTER"}'<br/>
Resources: [key codes](https://github.com/AndreiArdelean1/ha-samsungtv-smart/blob/master/docs/Key_codes.md) / [key patterns](https://github.com/AndreiArdelean1/ha-samsungtv-smart/blob/master/docs/Key_chaining.md)<br/>
**Warning: changing input source with voice commands only works if you set the device name in `source_list` as one of
the whitelisted words that can be seen on [this page](https://web.archive.org/web/20181218120801/https://developers.google.com/actions/reference/smarthome/traits/modes#mode-settings)
(under "Mode Settings")**<br/>

- **app_list:**<br/>
(json)(Optional)<br/>
This contains the APPS visible sources in the dropdown list in media player UI.<br/>
Default value: AUTOGENERATED<br/>
If the `app_list` is not manually configured, the integration tries to generate it automatically at startup.
TVs from 2020 on don't send their list of installed apps. For them the integration checks which of the common apps
(Netflix, YouTube, Prime Video, Disney+, Spotify and others) are installed, so those still appear. Add other apps to
`app_list` yourself.
Enable **Dump apps list on log file at startup** to log the installed applications. This list can be used to create a manual list following [app_list guide](https://github.com/AndreiArdelean1/ha-samsungtv-smart/blob/master/docs/App_list.md)<br/>
Example value: '{"Netflix": "11101200001", "YouTube": "111299001912", "Spotify": "3201606009684"}'<br/>
Known lists of App IDs: [List 1](https://github.com/tavicu/homebridge-samsung-tizen/issues/26#issuecomment-447424879),
[List 2](https://github.com/Ape/samsungctl/issues/75#issuecomment-404941201)<br/>

- **channel_list:**<br/>
(json)(Optional)<br/>
This contains the tv CHANNELS visible sources in the dropdown list in media player UI. To guarantee performance keep the list small,
recommended maximum 30 channels.<br/>
Example value: '{"MTV": "14", "Eurosport": "20", "TLC": "21"}'<br/>
You can also specify the source that must be used for every channel. The source must be one of the defined in the `source_list`<br/>
Example value: '{"MTV": "14@TV", "Eurosport": "20@TV", "TLC": "21@HDMI"}'<br/>


### Removed configuration parameters

Removed parameters were used by old integration version, are not used and supported anymore and replaced by application option.
For this reason should be removed from `configuration.yaml`.

- **api_key:**<br/>
(string)(Optional) (obsolete/not used from v0.3.16 - configuration from yaml is not allowed)<br/>
API Key for the SmartThings Cloud API, this is optional but adds better state handling on, off, channel name, hdmi source,
and a few new keys: `ST_TV`, `ST_HDMI1`, `ST_HDMI2`, `ST_HDMI3`, etc. (see more at [SmartThings Keys](https://github.com/AndreiArdelean1/ha-samsungtv-smart/blob/master/docs/Smartthings.md#smartthings-keys))<br/>
Read [How to get an API Key for SmartThings](https://github.com/AndreiArdelean1/ha-samsungtv-smart/blob/master/docs/Smartthings.md)<br/>
This parameter can also be provided during the component configuration using the user interface.<br/>
**Note: this parameter is used only during initial configuration and then stored in the registry. It's not possible to change the value after that the component is configured. To change the value you must delete the integration from UI.**<br/>

- **device_id:**<br/>
(string)(Optional) (obsolete/not used from v0.3.16 - configuration from yaml is not allowed)<br/>
Device ID for the SmartThings Cloud API. This is optional, to be used only if component fails to automatically determinate it.
Read [SmartThings Device ID](https://github.com/AndreiArdelean1/ha-samsungtv-smart/blob/master/docs/Smartthings.md#smartthings-device-id)
to understand how identify the correct value to use.<br/>
This parameter will be requested during component configuration from user interface when required.<br/>
**Note: this parameter is used only during initial configuration and then stored in the registry. It's not possible to
change the value after that the component is configured. To change the value you must delete the integration from UI.**<br/>

- **device_name:** (obsolete/not used from v0.3.16 - configuration from yaml is not allowed)<br/>
(string)(Optional)<br/>
This is an optional value, used only to identify the TV in SmartThings during initial configuration if you have more TV
registered. You should  configure this parameter only if the setup fails in the detection.<br/>
The device_name to use can be read using the SmartThings app<br/>
**Note: this parameter is used only during initial configuration.**<br/>

- **show_channel_number:** (obsolete/not used from v0.3.16 and replaced by Configuration options)<br/>
(boolean)(Optional)<br/>
If the SmartThings API is enabled (by settings "api_key" and "device_id"), then the TV Channel Names will show as media
titles, by setting this to True the TV Channel Number will also be attached to the end of the media title (when applicable).<br/>
**Note: not always SmartThings provide the information for channel_name and channel_number.**<br/>

- **load_all_apps:** (obsolete/not used from v0.3.4 and replaced by Configuration options)<br/>
(boolean)(Optional)<br/>
This option is `True` by default.</br>
Setting this parameter to false, if a custom `app_list` is not defined, the automatic app_list will be generated
limited to few application (the most common).<br/>

- **update_method:** (obsolete/not used from v0.3.3)<br/>
(string)(Optional)<br/>
This change the ping method used for state update. Values: "ping", "websockets" and "smartthings"<br/>
Default value: "ping" if SmartThings is not enabled, else "smartthings"<br/>
Example update_method: "websockets"<br/>

- **update_custom_ping_url:** (obsolete/not used from v0.2.x)<br/>
(string)(Optional)<br/>
Use custom endpoint to ping.<br/>
Default value: PING TO 8001 ENDPOINT<br/>
Example update_custom_ping_url: "http://192.168.1.77:9197/dmr"<br/>

- **scan_app_http:** (obsolete/not used from v0.2.x)<br/>
(boolean)(Optional)<br/>
This option is `True` by default. In some cases (if numerical IDs are used when setting `app_list`) HTTP polling will
be used (1 request per app) to get the running app.<br/>
This is a lengthy task that some may want to disable, you can do so by setting this option to `False`.<br/>
For more information about how we get the running app, read the [app_list guide](https://github.com/AndreiArdelean1/ha-samsungtv-smart/blob/master/docs/App_list.md).<br/>

# Usage

### Known Supported Voice Commands

* Turn on `SAMSUNG-TV-NAME-HERE` (for some older TVs this only works if the TV is connected by LAN cable to the Network)
* Turn off `SAMSUNG-TV-NAME-HERE`
* Volume up on `SAMSUNG-TV-NAME-HERE` (increases volume by 1)
* Volume down on `SAMSUNG-TV-NAME-HERE` (decreases volume by 1)
* Set volume to 50 on `SAMSUNG-TV-NAME-HERE` (sets volume to 50 out of 100)
* Mute `SAMSUNG-TV-NAME-HERE` (mutes the sound)
* Change input source to `DEVICE-NAME-HERE` on `SAMSUNG-TV-NAME-HERE` (only works if `DEVICE-NAME-HERE` is a whitelisted word from [this page](https://web.archive.org/web/20181218120801/https://developers.google.com/actions/reference/smarthome/traits/modes) under "Mode Settings")

(if you find more supported voice commands, please create an issue so I can add them here)

### Cast to TV

```
service: media_player.play_media
```

```json
{
  "entity_id": "media_player.samsungtv",
  "media_content_type": "url",
  "media_content_id": "FILE_URL"
}
```
Replace `FILE_URL` with the url of your file

### Cast to YouTube

```
service: media_player.play_media
```

```json
{
  "entity_id": "media_player.samsungtv",
  "media_content_type": "url",
  "media_content_id": "YOUTUBE_URL",
  "enqueue": "play"
}
```
Replace `YOUTUBE_URL` with the url of the video you want to play
All 4 enqueue modes are supported. Shorts videos URL are also supported.
**Note**: `enqueue` is required, or the service will open the video using TV Web Browser.

### Send Keys

```
service: media_player.play_media
```

```json
{
  "entity_id": "media_player.samsungtv",
  "media_content_type": "send_key",
  "media_content_id": "KEY_CODE"
}
```
**Note**: Change "KEY_CODE" by desired [key_code](https://github.com/AndreiArdelean1/ha-samsungtv-smart/blob/master/docs/Key_codes.md). (also works with key chaining and SmartThings keys: ST_TV, ST_HDMI1, ST_HDMI2, ST_HDMI3, etc. / see more at [SmartThings Keys](https://github.com/AndreiArdelean1/ha-samsungtv-smart/blob/master/docs/Smartthings.md#smartthings-keys))

Script example:
```
tv_channel_down:
  alias: Channel down
  sequence:
  - service: media_player.play_media
    data:
      entity_id: media_player.samsung_tv55
      media_content_type: "send_key"
      media_content_id: KEY_CHDOWN
```

### Hold Keys
```
service: media_player.play_media
```

```json
{
  "entity_id": "media_player.samsungtv",
  "media_content_type": "send_key",
  "media_content_id": "KEY_CODE, <hold_time>"
}
```

**Note**: Change "KEY_CODE" by desired [key_code](https://github.com/AndreiArdelean1/ha-samsungtv-smart/blob/master/docs/Key_codes.md) and <hold_time> with a valid numeric value in milliseconds (this also works with key chaining but not with SmartThings keys).

***Key Chaining Patterns***
---------------
Key chaining is also supported, which means a pattern of keys can be set by delimiting the keys with the "+" symbol, delays can also be set in milliseconds between the "+" symbols.

[See the list of known Key Chaining Patterns](https://github.com/AndreiArdelean1/ha-samsungtv-smart/blob/master/docs/Key_chaining.md)


***Open Browser Page***
---------------

```
service: media_player.play_media
```

```json
{
  "entity_id": "media_player.samsungtv",
  "media_content_type": "browser",
  "media_content_id": "https://www.google.com"
}
```

***Send Text***
---------------
To send a specific text to a selected text input

```
service: media_player.play_media
```

```json
{
  "entity_id": "media_player.samsungtv",
  "media_content_type": "send_text",
  "media_content_id": "your text"
}
```

***Select sound mode (SmartThings only)***
---------------

```
service: media_player.select_sound_mode
```

```json
{
  "entity_id": "media_player.samsungtv",
  "sound_mode": "your mode"
}
```

**Note**: You can get list of valid `sound_mode` in the `sound_mode_list` state attribute


***Select picture mode (SmartThings only)***
---------------

```
service: samsungtv_smart.select_picture_mode
```

```json
{
  "entity_id": "media_player.samsungtv",
  "picture_mode": "your mode"
}
```

**Note**: You can get list of valid `picture_mode` in the `picture_mode_list` state attribute

TVs linked to SmartThings also get a **Picture mode** select entity, which shows the current mode and changes it
from the dashboard or from automations (`select.select_option`). It is unavailable while the TV is off.


***Sound output (IP Control, beta)***
---------------

The **Sound output** select entity shows where the TV plays its sound and changes it: **TV speaker**, **Optical**,
or a device connected over HDMI ARC/eARC, such as a soundbar. It uses IP Control, a second local connection to the
TV. Samsung doesn't document IP Control for home TVs, so it may not work on every model. Bluetooth outputs aren't
supported.

To turn it on, turn on IP Remote on the TV: **Settings > General > Network > Expert Settings > IP Remote** (the
menu can differ by model). On some models, turn on **Power On with Mobile** first.

Home Assistant then pairs the same way as for the remote control: when you add the TV, or later when the TV is on and
not paired yet, the TV asks to allow Home Assistant. Select **Allow** within 30 seconds. If you don't, the TV asks
again the next time it is turned on. When the TV forgets the pairing, Home Assistant asks again the same way. The
entity appears once the TV is paired.

To pair at a time you choose, open the TV's integration options, tick **Show advanced options**, submit, and choose
**Sound output (IP Control)** > **Pair now**. Keep the TV on, showing TV or an app (not Art Mode).

The entity is unavailable while the TV is off. For an external output, the TV reports only that the sound is
external, not which output: the entity shows the one last chosen in Home Assistant, and is unknown when it was changed
on the TV. Its `reported_output` attribute shows the value the TV reports, which helps when something doesn't
match. To stop using it, and stop the TV from asking, choose **Turn off: forget the pairing and stop asking** in the
same menu. **Pair now** turns it back on.


***Set Art Mode (for TV that support it)***
---------------

```
service: samsungtv_smart.set_art_mode
```

```json
{
  "entity_id": "media_player.samsungtv"
}
```

# Contributing

Pull requests are welcome. For a new feature, open an issue first so we can agree on the approach.

```bash
pip install -r requirements_test.txt
ruff check . && ruff format --check .
pytest
```

The tests run the integration in a real Home Assistant instance, with the TV's APIs mocked. `requirements.txt` and
the dev container (`scripts/develop`) run Home Assistant with the integration loaded.

### Releasing

Publish a GitHub release with a tag such as `v0.15.0`. The **Publish Workflow** writes the version (without the `v`)
into `manifest.json` and attaches `samsungtv_smart.zip` to the release.

# Credits

This integration was developed by [Ollo69][ollo69], based on [SamsungTV Tizen][samsungtv_tizen] by [jaruba][jaruba].
Logo support is based on [jaruba's channel-logos][channels-logo] and was developed with the support of
[Screwdgeh][Screwdgeh]. This fork also includes fixes from pull requests opened on the original repository; each merge
commit names the pull request and its author. Thanks to all of them.

If you'd like to support the original author, you can [buy Ollo69 a coffee](https://www.buymeacoffee.com/ollo69).

This integration isn't made, endorsed or supported by Samsung. Use it at your own risk.

[ollo69]: https://github.com/ollo69
[samsungtv_tizen]: https://github.com/jaruba/ha-samsungtv-tizen
[jaruba]: https://github.com/jaruba
[Screwdgeh]: https://github.com/Screwdgeh
[channels-logo]: https://github.com/jaruba/channel-logos
