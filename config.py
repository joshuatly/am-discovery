"""Application configuration helpers.

All code that reads or writes config.json lives here so that both the server
(scheduler) and the API blueprints can import it without circular dependencies.
"""

import contextlib
import copy
import errno
import json
import logging
import math
import os
import shutil
import threading
from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

logger = logging.getLogger(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")

# Shared across any module that does read-modify-write on config.json.
# RLock so callers can nest load_config/save_config inside a held lock.
CONFIG_LOCK = threading.RLock()

_DEFAULTS = {
    "newrelease_poll_interval_days": 1,
    "check_storefronts": ["us", "jp"],
    "home_storefront": "us",
    # Per-storefront localized title of the "New Releases" editorial room
    # (resourceTypes == ["albums"]), matched against `attributes.name` in
    # the amp-api groupings response. This is the new-*albums* room —
    # storefronts also expose a separate new-*songs* room (singles/EPs)
    # that this app does not track. Edit via the Settings page —
    # storefronts.py/client.py re-read config on every discovery call, so
    # changes take effect on the next poll without a restart.
    "discovery_names": {},
    # Substring fallback used when a storefront has no `discovery_names`
    # entry (amp-api path) and by the /new page scraping path in client.py.
    "discovery_fallback_titles": [
        "new release",
        "new releases",
        "新發行",
        "ニューリリース",
        "Rilisan Baru",
        "keluaran baharu",
        "recent releases",
        "本周新发行",
    ],
    "watchlist_poll_interval_minutes": 10,
    "watchlist_poll_batch_size": 5,
    "watchlist_refresh_interval_days": 7,
    "notification_scan_interval_minutes": 10,
    "notification_max_release_age_days": 7,
    "mb_scan_enabled": False,
    "mb_scan_interval_minutes": 60,
    "mb_scan_artist_batch": 3,
    "mb_artist_recheck_days": 7,
    "cli_scheduler_url": "",
    "cli_scheduler_preset": "",
    "timezone": "UTC",
    "notifications": {
        "queue_max_size": 100,
        "max_failures": 5,
        "rate_limit_per_sec": 1,
        "events": [],
    },
}


def load_config() -> dict:
    defaults = copy.deepcopy(_DEFAULTS)
    with CONFIG_LOCK:
        if os.path.exists(CONFIG_PATH):
            with open(CONFIG_PATH, encoding="utf-8") as f:
                return {**defaults, **json.load(f)}
        return defaults


# os.replace() can't swap a file that is itself a mount point (a single-file Docker
# bind mount), or one in a directory we may not write to.
_REPLACE_UNSUPPORTED = {errno.EBUSY, errno.EXDEV, errno.EACCES, errno.EPERM, errno.EROFS}


def save_config(cfg: dict) -> None:
    """Write config.json atomically, so a crash or a concurrent reader never sees half a file."""
    text = json.dumps(cfg, indent=2, ensure_ascii=False)
    with CONFIG_LOCK:
        # Docker symlinks config.json into /data: replace the target, not the link.
        path = os.path.realpath(CONFIG_PATH)
        tmp = f"{path}.tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            if os.path.exists(path):
                shutil.copymode(path, tmp)
                if hasattr(os, "chown"):
                    st = os.stat(path)
                    with contextlib.suppress(OSError):
                        os.chown(tmp, st.st_uid, st.st_gid)
            os.replace(tmp, path)
        except OSError as e:
            with contextlib.suppress(OSError):
                os.remove(tmp)
            if e.errno not in _REPLACE_UNSUPPORTED:
                raise  # e.g. disk full: the existing file is still intact
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)


def interval_sec(key: str, unit_sec: int) -> float:
    """Return the interval setting ``key`` in seconds, for arming a scheduler timer.

    Never raises, and never returns zero or less. Each scheduler re-arms its own
    timer after a run, so an exception there would stop it until a restart, and a
    zero delay would poll upstream in a tight loop. An unreadable config.json (e.g.
    one being edited by hand) or an unusable value falls back to the default.
    """
    default = _DEFAULTS[key]
    try:
        value = float(load_config().get(key, default))
        if not (math.isfinite(value) and value > 0):
            raise ValueError(f"{value} is not a positive number")
    except (OSError, ValueError, TypeError) as e:
        logger.error("Cannot use %s from config.json (%s); using the default of %s", key, e, default)
        value = default
    return value * unit_sec


def _local_tz() -> ZoneInfo:
    tz_name = (load_config().get("timezone") or "UTC").strip() or "UTC"
    try:
        return ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError):
        logger.warning("invalid timezone %r, falling back to UTC", tz_name)
        return UTC


def format_local_time(ts) -> str:
    """Format a UNIX timestamp into a human-readable string using ``timezone`` from config.

    Falls back to UTC when the configured value is empty or not a recognised IANA zone.
    The ``%Z`` suffix renders the zone abbreviation (e.g. ``HKT``, ``EDT``, ``UTC``).
    """
    return datetime.fromtimestamp(ts, tz=_local_tz()).strftime("%Y-%m-%d %H:%M %Z")


def format_local_date(ts) -> str:
    """Return ``YYYY-MM-DD`` for ``ts`` (UNIX seconds) in the configured ``timezone``."""
    return datetime.fromtimestamp(ts, tz=_local_tz()).strftime("%Y-%m-%d")
