"""Logo implementation for SamsungTV Smart."""

import asyncio
from datetime import UTC, datetime, timedelta
from enum import Enum
import json
import logging
import os
from pathlib import Path
import re
from typing import Any

import aiohttp

from .const import DOMAIN


# Logo feature constants
class LogoOption(Enum):
    """List of posible logo options."""

    Disabled = 1
    WhiteColor = 2
    BlueColor = 3
    BlueWhite = 4
    DarkWhite = 5
    TransparentColor = 6
    TransparentWhite = 7


CUSTOM_IMAGE_BASE_URL = f"/api/{DOMAIN}/custom"
STATIC_IMAGE_BASE_URL = f"/api/{DOMAIN}/static"
CHAR_REPLACE = {" ": "", "+": "plus", "_": "", ".": "", ":": ""}

LOGO_OPTIONS_MAPPING = {
    LogoOption.Disabled: "none",
    LogoOption.WhiteColor: "fff-color",
    LogoOption.BlueColor: "05a9f4-color",
    LogoOption.BlueWhite: "05a9f4-white",
    LogoOption.DarkWhite: "282c34-white",
    LogoOption.TransparentColor: "transparent-color",
    LogoOption.TransparentWhite: "transparent-white",
}
LOGO_OPTION_DEFAULT = LogoOption.WhiteColor
LOGO_BASE_URL = "https://jaruba.github.io/channel-logos/"
LOGO_FILE = "logo_paths.json"
LOGO_FILE_DOWNLOAD = "logo_paths_download.json"
LOGO_FILE_DAYS_BEFORE_UPDATE = 1
LOGO_MIN_SCORE_REQUIRED = 80
LOGO_MEDIATITLE_KEYWORD_REMOVAL = ["HDTV", "HD"]
LOGO_MAX_PATHS = 30000
LOGO_NO_MATCH = "NO_MATCH"
MAX_LOGO_CACHE = 200
LOGO_REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=30)

_LOGGER = logging.getLogger(__name__)


class LocalImageUrl:
    """Class to manage the local image url."""

    def __init__(self, custom_logo_path=None):
        """Initialise the local image url class."""
        self._custom_logo_path = custom_logo_path
        self._local_image_url = None
        self._last_media_title = None

    def get_image_url(self, media_title, local_logo_file=None):
        """Check local image is present."""
        if not media_title and not local_logo_file:
            return None

        cf_local_logo_file = None
        if local_logo_file:
            cf_local_logo_file = local_logo_file.casefold()
            if cf_local_logo_file == self._last_media_title:
                return self._local_image_url
        if media_title == self._last_media_title:
            return self._local_image_url

        self._last_media_title = cf_local_logo_file or media_title
        self._local_image_url = None

        media_logo_file = media_title
        for searcher, replacer in CHAR_REPLACE.items():
            media_logo_file = media_logo_file.replace(searcher, replacer)
        media_logo_file += ".png"

        if self._custom_logo_path:
            for logo_file in Path(self._custom_logo_path).iterdir():
                if logo_file.name.casefold() == media_logo_file.casefold():
                    self._local_image_url = f"{CUSTOM_IMAGE_BASE_URL}/{logo_file.name}"
                    self._last_media_title = media_title
                    break

        if not self._local_image_url and local_logo_file:
            dir_path = Path(__file__).parent / "static"
            for logo_file in Path(dir_path).iterdir():
                if logo_file.name.casefold() == local_logo_file.casefold():
                    self._local_image_url = f"{STATIC_IMAGE_BASE_URL}/{logo_file.name}"
                    break

        return self._local_image_url


class Logo:
    """
    Class that fetches logos for Samsung TV Tizen.
    Works with https://github.com/jaruba/channel-logos.
    """

    def __init__(
        self,
        logo_option: LogoOption,
        logo_file_download: str = None,
        session: aiohttp.ClientSession | None = None,
    ):
        self._media_image_base_url = None
        self._logo_option = None
        self.set_logo_color(logo_option)
        if session:
            self._session = session
        else:
            self._session = aiohttp.ClientSession()

        self._images_paths = None
        self._logo_cache = {}
        self._last_check = None

        app_path = os.path.dirname(os.path.realpath(__file__))
        self._logo_file_path = os.path.join(app_path, LOGO_FILE)
        self._logo_file_download_path = logo_file_download or os.path.join(
            app_path, LOGO_FILE_DOWNLOAD
        )

    def set_logo_color(self, logo_type: LogoOption):
        """Sets the logo color option and image base url if not already set to this option"""
        logo_option = LOGO_OPTIONS_MAPPING[logo_type]
        if self._logo_option and self._logo_option == logo_option:
            return

        _LOGGER.debug("Setting logo option to %s", logo_option)
        self._logo_option = logo_option

        if logo_type == LogoOption.Disabled:
            self._media_image_base_url = None
        else:
            self._media_image_base_url = f"{LOGO_BASE_URL}export/{self._logo_option}"

    def check_requested(self):
        """Check if a new file update is requested."""
        if self._media_image_base_url is None:
            return False

        check_time = datetime.now(UTC).astimezone()
        if self._last_check is not None and self._last_check > check_time - timedelta(
            days=LOGO_FILE_DAYS_BEFORE_UPDATE
        ):
            return False

        return True

    async def _async_ensure_latest_path_file(self):
        """Does check if logo paths file exists and if it does - is it out of date or not."""
        if not self.check_requested():
            return

        check_time = datetime.now(UTC).astimezone()
        file_mtime = await _run_in_executor(_file_mtime, self._logo_file_download_path)
        update_file = file_mtime is None
        if file_mtime is not None:
            file_date = datetime.fromtimestamp(file_mtime, UTC).astimezone()
            if file_date > check_time - timedelta(days=LOGO_FILE_DAYS_BEFORE_UPDATE):
                self._last_check = file_date
                return

            try:
                async with self._session.head(
                    LOGO_BASE_URL + "logo_paths.json", timeout=LOGO_REQUEST_TIMEOUT
                ) as response:
                    url_date = datetime.strptime(
                        response.headers.get("Last-Modified", ""),
                        "%a, %d %b %Y %X %Z",
                    ).replace(tzinfo=UTC)
                    update_file = url_date > file_date
            except aiohttp.ClientError, TimeoutError, ValueError:
                _LOGGER.warning(
                    "Not able to check for latest paths file for logos from %s%s. "
                    "Check if the URL is accessible from this machine",
                    LOGO_BASE_URL,
                    "logo_paths.json",
                )

        self._last_check = check_time
        if update_file and await self._download_latest_path_file():
            await self._read_path_file(True)

    async def _download_latest_path_file(self):
        """Download the last available logo file."""
        try:
            async with self._session.get(
                LOGO_BASE_URL + "logo_paths.json", timeout=LOGO_REQUEST_TIMEOUT
            ) as response:
                response.raise_for_status()
                content = (await response.read()).decode("utf-8")
            # Only a valid file replaces the one we have.
            if not isinstance(json.loads(content), dict):
                raise ValueError("not a JSON object")
            await _run_in_executor(_write_file, self._logo_file_download_path, content)
            return True

        except aiohttp.ClientError, TimeoutError:
            _LOGGER.warning(
                "Not able to download latest paths file for logos from %s%s. "
                "Check if the URL is accessible from this machine.",
                LOGO_BASE_URL,
                "logo_paths.json",
            )
        except ValueError as exc:
            _LOGGER.warning("Downloaded logo paths file is not valid: %s", exc)
        except OSError as exc:
            _LOGGER.warning(
                "Not able to write the downloaded paths file to %s: %s",
                self._logo_file_download_path,
                exc,
            )

        return False

    async def _read_path_file(self, force_read=False):
        """Read the logo path file and store result locally."""
        if self._images_paths and not force_read:
            return

        image_paths = await _run_in_executor(
            _read_paths_file, self._logo_file_download_path, self._logo_file_path
        )
        if image_paths:
            self._logo_cache = {}
            self._images_paths = image_paths

    def _add_to_cache(self, media_title, logo_path=LOGO_NO_MATCH):
        """Add a new item to the logo cache."""
        if len(self._logo_cache) > MAX_LOGO_CACHE:
            # Drop the oldest entry.
            self._logo_cache.pop(next(iter(self._logo_cache)))
        self._logo_cache[media_title] = logo_path

    async def async_find_match(self, media_title):
        """Finds a match in the logo_paths file for a given media_title"""
        if self._media_image_base_url is None:
            _LOGGER.debug(
                "Media image base url was not set! Not able to find a matching logo"
            )
            return None

        if media_title is None:
            _LOGGER.warning(
                "No media title right now! Not able to find a matching logo"
            )
            return None

        _LOGGER.debug("Matching media title for %s", media_title)
        await self._async_ensure_latest_path_file()

        # remove string between parenthesis ()
        removal = re.finditer(r"\((.*?)\)", media_title)
        for match in removal:
            media_title = media_title.replace(match.group(), "")

        # remove specific strings
        for word in LOGO_MEDIATITLE_KEYWORD_REMOVAL:
            media_title = media_title.lower().replace(word.lower(), "")

        # remove leading and trailing spaces
        media_title = media_title.lower().strip()

        # check if log is in the cache
        cached_logo = self._logo_cache.get(media_title)
        if cached_logo:
            if cached_logo == LOGO_NO_MATCH:
                return None
            return self._media_image_base_url + cached_logo

        # search best matching logo
        await self._read_path_file()
        if not self._images_paths:
            return None

        # Comparing with thousands of names takes a while: not in the event loop.
        best_match = await _run_in_executor(
            _find_best_match, media_title, self._images_paths
        )

        best_ratio = best_match["ratio"] or 0.0
        best_path = best_match["path"] or ""
        if best_ratio >= LOGO_MIN_SCORE_REQUIRED / 100 and best_path:
            found_logo = self._media_image_base_url + best_path
            _LOGGER.debug(
                "Match found for %s: %s (%f) %s",
                media_title,
                best_match["title"],
                best_ratio,
                found_logo,
            )
            self._add_to_cache(media_title, best_path)
            return found_logo

        _LOGGER.debug(
            "No match found for %s: best candidate was %s (%f) %s",
            media_title,
            best_match["title"],
            best_ratio,
            self._media_image_base_url + best_path,
        )
        self._add_to_cache(media_title)
        return None


async def _run_in_executor(func, *args):
    """Run a blocking function in the default executor."""
    return await asyncio.get_running_loop().run_in_executor(None, func, *args)


def _file_mtime(path: str) -> float | None:
    """Return the modification time of a file, None if it doesn't exist."""
    try:
        return os.path.getmtime(path)
    except OSError:
        return None


def _write_file(path: str, content: str) -> None:
    """Write a text file."""
    with open(path, "w", encoding="utf-8") as file:
        file.write(content)


def _read_paths_file(*paths: str) -> dict[str, str] | None:
    """Read the first logo paths file of the ones given that exists."""
    for path in paths:
        if not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8") as file:
                image_paths = json.load(file)
        except (OSError, ValueError) as exc:
            _LOGGER.warning("Failed to read logo paths file %s: %s", path, exc)
            continue
        if isinstance(image_paths, dict):
            return image_paths

    _LOGGER.warning(
        "Not able to search for a logo. Logo paths file might be missing at %s",
        " or ".join(paths),
    )
    return None


def _find_best_match(media_title: str, images_paths: dict[str, str]) -> dict[str, Any]:
    """Find the logo whose name is closest to the media title."""
    best_match: dict[str, Any] = {"ratio": None, "title": None, "path": None}
    for paths_checked, (title, path) in enumerate(images_paths.items()):
        if paths_checked > LOGO_MAX_PATHS:
            _LOGGER.warning(
                "Exceeded maximum amount of paths (%d) while searching for a match. Halting the search",
                LOGO_MAX_PATHS,
            )
            break
        ratio = _levenshtein_ratio(media_title, title.lower())
        if best_match["ratio"] is None or ratio > best_match["ratio"]:
            best_match = {"ratio": ratio, "title": title, "path": path}
        if best_match["ratio"] == 1:
            break
    return best_match


def _levenshtein_ratio(s: str, t: str):
    """Calculate match ratio between 2 strings."""
    if not (s and t):
        return 0.0

    rows = len(s) + 1
    cols = len(t) + 1
    distance = [[0 for _ in range(cols)] for _ in range(rows)]

    for i in range(1, rows):
        for k in range(1, cols):
            distance[i][0] = i
            distance[0][k] = k

    for col in range(1, cols):
        for row in range(1, rows):
            if s[row - 1] == t[col - 1]:
                cost = 0
            else:
                cost = 2
            distance[row][col] = min(
                distance[row - 1][col] + 1,
                distance[row][col - 1] + 1,
                distance[row - 1][col - 1] + cost,
            )

    ratio = ((len(s) + len(t)) - distance[rows - 1][cols - 1]) / (len(s) + len(t))
    return ratio
