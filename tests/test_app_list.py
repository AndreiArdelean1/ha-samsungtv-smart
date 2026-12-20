"""The TV's installed apps: its reply, and the REST check when it sends none."""

from datetime import timedelta
from unittest.mock import AsyncMock, PropertyMock, patch

from homeassistant.util import dt as dt_util
import pytest

from custom_components.samsungtv_smart.api.samsungws import (
    App,
    HttpApiError,
    ResponseError,
    SamsungTVWS,
)
from custom_components.samsungtv_smart.const import STD_APP_LIST
from custom_components.samsungtv_smart.media_player import (
    APP_REST_CHECK_ATTEMPTS,
    SamsungTVDevice,
)

NETFLIX = "11101200001"
YOUTUBE = "111299001912"
APPS = [
    {"appId": NETFLIX, "name": "Netflix", "app_type": 2},
    {"appId": YOUTUBE, "name": "YouTube", "app_type": 4},
]


@pytest.mark.parametrize(
    "data", [{"data": APPS}, APPS], ids=["in data.data", "in data"]
)
def test_installed_app_reply(data):
    """The app list is read from data.data and from data directly."""
    ws = SamsungTVWS("192.0.2.1")
    ws._handle_installed_app({"event": "ed.installedApp.get", "data": data})
    assert set(ws.installed_app) == {NETFLIX, YOUTUBE}
    assert ws.installed_app[YOUTUBE].app_type == 4


def test_installed_app_missing_fields():
    """Apps without a name or type are kept; entries without an id are skipped."""
    ws = SamsungTVWS("192.0.2.1")
    data = [{"appId": NETFLIX}, {"name": "No id"}, "junk", {"appId": 5}]
    ws._handle_installed_app({"data": {"data": data}})
    app = ws.installed_app[NETFLIX]
    assert (app.app_name, app.app_type) == (NETFLIX, 2)
    assert list(ws.installed_app) == [NETFLIX]


@pytest.mark.parametrize("data", [None, {}, {"data": None}, "text", 3])
def test_invalid_reply_keeps_previous_list(data):
    """A reply without a list changes nothing."""
    ws = SamsungTVWS("192.0.2.1")
    ws._installed_app = {NETFLIX: App(NETFLIX, "Netflix", 2)}
    ws._handle_installed_app({"data": data})
    assert list(ws.installed_app) == [NETFLIX]


def test_found_apps_do_not_replace_the_tv_list():
    """Apps found over REST are only used when the TV sent none."""
    ws = SamsungTVWS("192.0.2.1")
    ws._installed_app = {NETFLIX: App(NETFLIX, "Netflix", 2)}
    ws.set_installed_apps({YOUTUBE: App(YOUTUBE, "YouTube", 2)})
    assert list(ws.installed_app) == [NETFLIX]


def _rest_status(installed: dict[str, str]):
    """Answer REST app status like a TV with these apps (id: name)."""

    async def status(app_id):
        if app_id in installed:
            return {"id": app_id, "name": installed[app_id], "running": False}
        return {"code": 404, "message": "Not found"}

    return status


def tv(requested_ago: int | None = 30):
    """Build a TV entity connected to a TV that didn't send its app list."""
    device = SamsungTVDevice.__new__(SamsungTVDevice)
    device.entity_id = "media_player.tv"
    device._app_list = None
    device._apps_found_over_rest = False
    device._ws = SamsungTVWS("192.0.2.1")
    if requested_ago is not None:
        device._ws._apps_requested_at = dt_util.utcnow() - timedelta(
            seconds=requested_ago
        )
    device._rest_api = AsyncMock()
    device._rest_api.async_rest_app_status.side_effect = _rest_status(
        {NETFLIX: "Netflix", YOUTUBE: "YouTube"}
    )
    return device


@pytest.fixture
def connected():
    with patch.object(
        SamsungTVWS, "is_connected", new_callable=PropertyMock, return_value=True
    ) as is_connected:
        yield is_connected


async def test_apps_found_over_rest(connected):
    """Without a list from the TV, the known apps it has become its installed apps."""
    device = tv()
    await device._async_find_apps_without_list()
    assert {a.app_name for a in device._ws.installed_app.values()} == {
        "Netflix",
        "YouTube",
    }
    assert device._rest_api.async_rest_app_status.await_count == len(STD_APP_LIST)

    # done once
    await device._async_find_apps_without_list()
    assert device._rest_api.async_rest_app_status.await_count == len(STD_APP_LIST)


@pytest.mark.parametrize(
    "case", ["just asked", "never asked", "has list", "configured", "off"]
)
async def test_no_rest_check(connected, case):
    """No check while the TV may still answer, has answered, is off, or apps are set."""
    device = tv(requested_ago=5 if case == "just asked" else 30)
    if case == "never asked":
        device._ws._apps_requested_at = None
    elif case == "has list":
        device._ws._installed_app = {NETFLIX: App(NETFLIX, "Netflix", 2)}
    elif case == "configured":
        device._app_list = {"Netflix": NETFLIX}
    elif case == "off":
        connected.return_value = False
    await device._async_find_apps_without_list()
    device._rest_api.async_rest_app_status.assert_not_awaited()


async def test_rest_check_retried_when_tv_does_not_answer(connected):
    """If no REST request gets an answer, the check runs again at the next update."""
    device = tv()
    device._rest_api.async_rest_app_status.side_effect = HttpApiError("unreachable")
    await device._async_find_apps_without_list()
    assert not device._apps_found_over_rest
    assert not device._ws.installed_app

    device._rest_api.async_rest_app_status.side_effect = _rest_status(
        {NETFLIX: "Netflix"}
    )
    await device._async_find_apps_without_list()
    assert device._apps_found_over_rest
    assert list(device._ws.installed_app) == [NETFLIX]


async def test_no_known_app_installed(connected):
    """A TV with none of the known apps is checked once and keeps an empty list."""
    device = tv()
    device._rest_api.async_rest_app_status.side_effect = _rest_status({})
    await device._async_find_apps_without_list()
    assert device._apps_found_over_rest
    assert not device._ws.installed_app


async def test_non_json_answers_count_as_answered(connected):
    """A TV answering missing apps without JSON is checked once, not at every update."""
    device = tv()

    async def status(app_id):
        if app_id == NETFLIX:
            return {"id": NETFLIX, "name": "Netflix"}
        raise ResponseError("Failed to parse response from TV")

    device._rest_api.async_rest_app_status.side_effect = status
    await device._async_find_apps_without_list()
    assert device._apps_found_over_rest
    assert list(device._ws.installed_app) == [NETFLIX]


async def test_rest_check_stops_when_tv_never_answers(connected):
    """Without any REST answer the check gives up after a few updates."""
    device = tv()
    device._rest_api.async_rest_app_status.side_effect = HttpApiError("unreachable")
    for _ in range(APP_REST_CHECK_ATTEMPTS + 2):
        await device._async_find_apps_without_list()
    assert device._apps_found_over_rest
    assert not device._ws.installed_app
    assert device._rest_api.async_rest_app_status.await_count == (
        APP_REST_CHECK_ATTEMPTS * len(STD_APP_LIST)
    )
