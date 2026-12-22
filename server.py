"""AM Discovery Web Server
Flask app creation, background polling scheduler, and CLI entry point.
Run: uv run python server.py
"""

import concurrent.futures
import logging
import os
import sys
import threading
import time

from flasgger import Swagger
from flask import Flask

import client as apple_client
import db
import notifications
import seeding
from api_admin import admin_bp
from api_artists import artists_bp
from api_debug import debug_bp
from api_notifications import notifications_bp
from api_releases import releases_bp
from api_system import system_bp
from api_utility import api_bp
from api_watchlist import watchlist_bp
from client import AppleMusicClient, RateLimitError, album_info_ok
from config import CONFIG_PATH, format_local_time, interval_sec, load_config, save_config  # noqa: F401

# ---------------------------------------------------------------------------
# App setup
# ---------------------------------------------------------------------------

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FRONTEND_DIR = os.path.join(BASE_DIR, "frontend")

logger = logging.getLogger(__name__)

app = Flask(__name__, static_folder=FRONTEND_DIR, static_url_path="")
swagger = Swagger(app)

app.register_blueprint(api_bp)
app.register_blueprint(releases_bp)
app.register_blueprint(artists_bp)
app.register_blueprint(system_bp)
app.register_blueprint(watchlist_bp)
app.register_blueprint(notifications_bp)
app.register_blueprint(debug_bp)
app.register_blueprint(admin_bp)

# ---------------------------------------------------------------------------
# Polling logic
# ---------------------------------------------------------------------------

_scheduler_lock = threading.Lock()
_next_run_at: float = 0.0
_poll_timer: threading.Timer | None = None
_is_running = False
_last_room_errors: list[str] = []

# Retry delay used when _do_poll raises before completing. Without this, any
# transient failure would push the next attempt a full poll interval out —
# 24h by default — even though no ran_at was written to the DB.
POLL_FAILURE_RETRY_SEC = 600

# Each discovery poll also retries metadata for albums whose catalog lookup
# failed earlier (e.g. while the Apple Music token was rejected), limited to
# albums first seen within this window and this many per poll.
METADATA_BACKFILL_DAYS = 30
METADATA_BACKFILL_LIMIT = 100


def _has_album_info(row: dict | None) -> bool:
    """True if a stored album row holds metadata from a successful catalog lookup."""
    return bool(row and row.get("info_fetched") and (row.get("release_date") or row.get("artist_id")))


def _do_poll():
    global _next_run_at, _is_running, _last_room_errors
    _is_running = True
    success = False
    try:
        cfg = load_config()
        storefronts = cfg.get("check_storefronts", [])
        client = AppleMusicClient()

        # 1. Discover new releases from each storefront
        all_releases: dict[str, dict] = {}
        room_errors = []
        room_ids: dict[str, str] = {}
        room_last_modified: dict[str, str | None] = {}
        crashed = 0
        for sf in storefronts:
            try:
                rels, room_id, last_modified = client.discover_new_releases(sf)
            except RateLimitError:
                raise
            except Exception:
                # e.g. a page Apple changed: report this storefront, keep the others.
                logger.exception("[Poll] [%s] Discovery failed", sf.upper())
                crashed += 1
                if crashed == len(storefronts):
                    raise  # nothing worked: a failed poll, retried in POLL_FAILURE_RETRY_SEC
                rels, room_id, last_modified = [], None, None
            if not room_id:
                room_errors.append(sf)
            else:
                room_ids[sf] = room_id
                room_last_modified[sf] = last_modified
            logger.info("[Poll] [%s] %d releases", sf.upper(), len(rels))
            for r in rels:
                aid = r["storeAdamID"]
                if aid in all_releases:
                    if sf not in all_releases[aid]["storefronts"]:
                        all_releases[aid]["storefronts"].append(sf)
                else:
                    all_releases[aid] = r
        _last_room_errors = room_errors

        # 2. Separate albums needing a full info fetch from known ones. "New"
        # (counted in the run log and notifications) means never seen before;
        # an album seen earlier whose metadata lookup failed is refetched but
        # not counted again.
        new_ids = []
        fetch_ids = []
        known_ids = []
        for aid in all_releases:
            row = db.get_album(aid)
            if _has_album_info(row):
                known_ids.append(aid)
            else:
                fetch_ids.append(aid)
                if row is None:
                    new_ids.append(aid)

        # 2b. Backfill earlier albums whose metadata lookup failed and that
        # aren't in any room this poll.
        to_fetch = {aid: all_releases[aid] for aid in fetch_ids}
        backfill_since = int(time.time()) - METADATA_BACKFILL_DAYS * 86400
        for row in db.list_albums_missing_info(backfill_since, METADATA_BACKFILL_LIMIT):
            aid = row["store_adam_id"]
            if aid not in all_releases:
                to_fetch[aid] = {
                    "storeAdamID": aid,
                    "title": row.get("title"),
                    "artist": row.get("artist"),
                    "url": row["url"],
                    "storefronts": row.get("storefronts") or [],
                    "source": row.get("source"),
                }

        logger.info(
            "[Poll] %d new, %d to refetch, %d backfill, %d already cached",
            len(new_ids),
            len(fetch_ids) - len(new_ids),
            len(to_fetch) - len(fetch_ids),
            len(known_ids),
        )

        home_sf = cfg.get("home_storefront", "us")

        # 3. Fetch full info for new / previously failed albums (concurrent).
        # An album is only marked info_fetched when the lookup succeeded, so a
        # failed one (e.g. a rejected token) is retried on the next poll.
        def fetch_full(aid):
            r = to_fetch[aid]
            try:
                info = client.get_album_full_info(r["url"])
            except RateLimitError:
                raise
            except Exception:
                # One album the parser can't handle must not abort (and, being
                # refetched every time, keep aborting) the whole poll.
                logger.exception("[Poll] Could not parse metadata for %s", aid)
                info = {}
            ok = album_info_ok(info)
            if not ok:
                logger.warning("[Poll] Metadata lookup failed for %s; will retry next poll", aid)
            merged = {
                "store_adam_id": aid,
                "title": r.get("title"),
                "artist": r.get("artist"),
                "url": r.get("url"),
                "storefronts": r.get("storefronts", []),
                "release_date": info.get("release_date"),
                "artwork_url": info.get("artwork_url"),
                "track_count": info.get("track_count"),
                "music_video_count": info.get("music_video_count"),
                "genre": info.get("genre"),
                "description": info.get("description"),
                "artist_id": info.get("artist_id"),
                "artist_url": info.get("artist_url"),
                "artists_json": info.get("artists"),
                "audio_formats": info.get("audio_formats"),
                "upc": info.get("upc"),
                "info_fetched": 1 if ok else 0,
                "source": r.get("source", "discovered"),
            }
            db.upsert_album(merged)
            artist_id = info.get("artist_id")
            if artist_id and not db.get_artist_info(artist_id).get("born_or_formed"):
                artist_info = client.get_artist_info_only(artist_id, home_sf)
                if artist_info:
                    db.upsert_artist(
                        artist_id,
                        name=artist_info.get("name"),
                        artwork_url=artist_info.get("artwork_url"),
                        genre=artist_info.get("genre"),
                        born_or_formed=artist_info.get("born_or_formed"),
                        origin=artist_info.get("origin"),
                        artist_bio=artist_info.get("artist_bio"),
                        is_group=artist_info.get("is_group"),
                    )

        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
            list(ex.map(fetch_full, to_fetch))

        # 4. For known albums, just update storefronts / last_seen
        for aid in known_ids:
            r = all_releases[aid]
            db.upsert_album(
                {
                    "store_adam_id": aid,
                    "title": r.get("title"),
                    "artist": r.get("artist"),
                    "url": r.get("url"),
                    "storefronts": r.get("storefronts", []),
                    "info_fetched": 1,
                    "source": "discovered",
                },
            )

        total = db.list_albums()[1]
        new_ids_set = set(new_ids)
        ran_at = int(time.time())
        for sf in storefronts:
            sf_aids = [aid for aid in all_releases if sf in all_releases[aid].get("storefronts", [])]
            sf_new = sum(1 for aid in sf_aids if aid in new_ids_set)
            room_id = room_ids.get(sf, "")
            db.log_discovery_run(sf, room_id, sf_new, total, room_last_modified.get(sf), ran_at=ran_at)
        logger.info("[Poll] Done. DB total: %d", total)
        success = True

        # 5. Drive the curation status transition (complete -> new_release) for any
        # watched artist that received a discovered album in this poll.
        # Notifications fire from the dedicated scanner thread in notifications.py.
        watched_ids = db.get_watched_artist_ids()
        discovered_artist_ids = {all_releases[aid].get("artist_id") or "" for aid in all_releases}
        for aid in to_fetch:
            album = db.get_album(aid)
            if album and album.get("artist_id"):
                discovered_artist_ids.add(album["artist_id"])
        for artist_id in discovered_artist_ids & watched_ids:
            db.check_and_update_new_releases(artist_id)

        # 6. Notifications for the discovery cycle as a whole
        _fire_discovery_cycle_notifications(
            ran_at=ran_at,
            storefronts=storefronts,
            all_releases=all_releases,
            new_ids_set=new_ids_set,
            room_ids=room_ids,
            room_errors=room_errors,
        )

    except Exception:
        logger.exception("[Poll] Error")
    finally:
        _is_running = False
        _schedule_next(override_delay=None if success else POLL_FAILURE_RETRY_SEC)


def _schedule_next(override_delay=None):
    global _next_run_at, _poll_timer
    delay = override_delay if override_delay is not None else interval_sec("newrelease_poll_interval_days", 86400)
    _next_run_at = time.time() + delay
    with _scheduler_lock:
        if _poll_timer:
            _poll_timer.cancel()
        _poll_timer = threading.Timer(delay, _do_poll)
        _poll_timer.daemon = True
        _poll_timer.start()
    logger.info("[Scheduler] Next poll in %.1f minutes", delay / 60)


def trigger_poll_now():
    """Cancel any pending timer and run immediately in a thread.

    Returns False, and does nothing, if a poll is already running.
    """
    global _poll_timer, _next_run_at, _is_running
    with _scheduler_lock:
        # Claimed here, not when the thread gets going: requests are served in
        # parallel, so two quick clicks on Refresh could otherwise start two polls.
        if _is_running:
            return False
        _is_running = True
        if _poll_timer:
            _poll_timer.cancel()
            _poll_timer = None
    # Represent the in-flight poll as "running now" so /api/system/status doesn't
    # report null until _schedule_next runs in _do_poll's finally block.
    _next_run_at = time.time()
    t = threading.Thread(target=_do_poll, daemon=True)
    t.start()
    return True


def reschedule_after_config_change():
    """Re-arm the discovery timer using the freshly saved config.

    Anchors the next run on last_run.ran_at so saving config does not push
    the cadence out by a full interval. Skips if a poll is currently running
    — that poll's finally block will re-arm using the new interval.
    """
    if _is_running:
        return
    interval = interval_sec("newrelease_poll_interval_days", 86400)
    last_run = db.get_last_run()
    if last_run and last_run.get("ran_at"):
        elapsed = time.time() - last_run["ran_at"]
        delay = max(0.0, interval - elapsed)
    else:
        delay = interval
    _schedule_next(override_delay=delay)


# ---------------------------------------------------------------------------
# Watchlist polling logic
# ---------------------------------------------------------------------------

_watchlist_lock = threading.Lock()
_watchlist_timer: threading.Timer | None = None
_watchlist_running = False

# Artists whose last refresh failed -> when to try them again. They stay due, so
# without a pause a few permanently failing artists (e.g. not in the storefront's
# catalog) would fill every batch and starve the rest. In memory only: a restart
# simply retries them.
WATCHLIST_FAILURE_RETRY_SEC = 6 * 3600
_watchlist_retry_at: dict[str, float] = {}


def _next_watchlist_batch(batch_size: int, refresh_days: int) -> list[dict]:
    """Artists due a refresh, leaving out those paused after a recent failure."""
    now = time.time()
    for artist_id in [a for a, retry_at in _watchlist_retry_at.items() if retry_at <= now]:
        del _watchlist_retry_at[artist_id]
    due = db.get_artists_needing_refresh(batch_size + len(_watchlist_retry_at), refresh_days)
    return [a for a in due if a["artist_id"] not in _watchlist_retry_at][:batch_size]


def _do_watchlist_poll():
    global _watchlist_running
    _watchlist_running = True
    try:
        cfg = load_config()
        batch_size = cfg.get("watchlist_poll_batch_size", 5)
        refresh_days = cfg.get("watchlist_refresh_interval_days", 7)
        home_sf = cfg.get("home_storefront", "my")

        artists = _next_watchlist_batch(batch_size, refresh_days)
        if not artists:
            logger.info("[WatchlistPoll] No artists need refreshing")
            return

        logger.info("[WatchlistPoll] Refreshing %d artists", len(artists))
        client = AppleMusicClient()
        refreshed_names: list[str] = []
        failed_names: list[str] = []

        for artist in artists:
            artist_id = artist["artist_id"]
            storefront = artist.get("preferred_source") or home_sf
            artist_url = f"https://music.apple.com/{storefront}/artist/{artist_id}"

            try:
                releases, artist_info = client.get_artist_all_releases(artist_url, storefront)
                if not artist_info.get("name"):
                    # The client reports every failed lookup as an empty result. Counting
                    # that as a refresh would hide the artist for a whole refresh interval.
                    raise RuntimeError(
                        f"no artist data from the {storefront.upper()} storefront"
                        " (not in its catalog, or Apple Music could not be reached)"
                    )
                db.upsert_artist(
                    artist_id,
                    name=artist_info.get("name"),
                    artwork_url=artist_info.get("artwork_url"),
                    genre=artist_info.get("genre"),
                    born_or_formed=artist_info.get("born_or_formed"),
                    origin=artist_info.get("origin"),
                    artist_bio=artist_info.get("artist_bio"),
                    is_group=artist_info.get("is_group"),
                )

                def fetch_one(r, storefront=storefront, artist_id=artist_id):
                    aid = r["storeAdamID"]
                    existing = db.get_album(aid)
                    album_url = f"https://music.apple.com/{storefront}/album/{aid}"
                    info = client.get_album_full_info(album_url)
                    ok = album_info_ok(info)
                    album_data = {
                        "store_adam_id": aid,
                        "url": r.get("url") or album_url,
                        "storefronts": r.get("storefronts", [storefront]),
                        "release_date": info.get("release_date"),
                        "artwork_url": info.get("artwork_url"),
                        "track_count": info.get("track_count"),
                        "music_video_count": info.get("music_video_count"),
                        "genre": info.get("genre"),
                        "description": info.get("description"),
                        "artist_id": info.get("artist_id") or artist_id,
                        "artist_url": info.get("artist_url"),
                        "artists_json": info.get("artists"),
                        "audio_formats": info.get("audio_formats"),
                        "upc": info.get("upc"),
                        "release_type": r.get("release_type"),
                        "info_fetched": 1 if ok else 0,
                        "source": "artist_fetch",
                    }
                    if not existing:
                        album_data["title"] = r.get("title") or info.get("title") or "Unknown"
                        album_data["artist"] = r.get("artist") or info.get("artist")
                    db.upsert_album(album_data)

                with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
                    list(ex.map(fetch_one, releases))

                db.mark_artist_refreshed(artist_id)
                # Drive curation status transition; notifications fire from the scanner thread.
                db.check_and_update_new_releases(artist_id)
                logger.info("[WatchlistPoll] Refreshed %s (%d releases)", artist.get("name"), len(releases))
                refreshed_names.append(artist.get("name") or artist_id)

            except RateLimitError:
                # Not the artist's fault: leave this one and the rest of the batch due
                # for the next cycle instead of sending more requests now.
                logger.warning("[WatchlistPoll] Rate limited at %s; ending this batch early", artist.get("name"))
                failed_names.append(artist.get("name") or artist_id)
                break
            except Exception as e:
                logger.error("[WatchlistPoll] Error refreshing %s: %s", artist.get("name"), e)
                failed_names.append(artist.get("name") or artist_id)
                _watchlist_retry_at[artist_id] = time.time() + WATCHLIST_FAILURE_RETRY_SEC

        try:
            now = time.time()
            next_run_ts = now + interval_sec("watchlist_poll_interval_minutes", 60)
            pending_count = db.count_artists_needing_refresh(refresh_days)
            db.log_watchlist_run(
                batch_size=len(artists),
                refreshed_artists=refreshed_names,
                failed_artists=failed_names,
                pending_count=pending_count,
                next_run_at=int(next_run_ts),
                ran_at=int(now),
            )
            if refreshed_names:
                _fire_watchlist_batch_notification(
                    refreshed_names=refreshed_names,
                    failed_names=failed_names,
                    batch_size=len(artists),
                    pending_count=pending_count,
                    run_at_ts=now,
                    next_run_ts=next_run_ts,
                )
        except Exception as e:
            logger.error("[WatchlistPoll] Error logging/notifying batch: %s", e)

    except Exception:
        logger.exception("[WatchlistPoll] Error")
    finally:
        _watchlist_running = False
        _schedule_watchlist_next()


def _schedule_watchlist_next(override_delay=None):
    global _watchlist_timer
    delay = override_delay if override_delay is not None else interval_sec("watchlist_poll_interval_minutes", 60)
    with _watchlist_lock:
        if _watchlist_timer:
            _watchlist_timer.cancel()
        _watchlist_timer = threading.Timer(delay, _do_watchlist_poll)
        _watchlist_timer.daemon = True
        _watchlist_timer.start()
    logger.info("[WatchlistScheduler] Next watchlist poll in %.1f minutes", delay / 60)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def _fire_watchlist_batch_notification(
    *,
    refreshed_names: list[str],
    failed_names: list[str],
    batch_size: int,
    pending_count: int,
    run_at_ts: float,
    next_run_ts: float,
) -> None:
    """Fire a notification summarising a watchlist batch that refreshed at least one artist."""
    run_at_human = format_local_time(run_at_ts)
    next_run_at_human = format_local_time(next_run_ts)
    notifications.enqueue(
        "onWatchlistBatchComplete",
        {
            "run_at": run_at_human,
            "batch_size": batch_size,
            "refreshed_count": len(refreshed_names),
            "error_count": len(failed_names),
            "refreshed_artists": ", ".join(refreshed_names),
            "failed_artists": ", ".join(failed_names),
            "pending_count": pending_count,
            "next_run_at": next_run_at_human,
        },
    )


def _fire_discovery_cycle_notifications(
    *,
    ran_at: int,
    storefronts: list[str],
    all_releases: dict,
    new_ids_set: set,
    room_ids: dict,
    room_errors: list,
) -> None:
    sf_new = {
        sf: sum(1 for aid in all_releases if sf in all_releases[aid].get("storefronts", []) and aid in new_ids_set)
        for sf in storefronts
    }
    summary = "\n".join(f"{sf.upper()}: {n} new" for sf, n in sf_new.items())
    ran_at_human = format_local_time(ran_at)
    notifications.enqueue(
        "onDiscoveryComplete",
        {
            "run_at": ran_at_human,
            "new_count": len(new_ids_set),
            "storefronts": ", ".join(storefronts),
            "summary": summary,
            "room_ids": ", ".join(room_ids.get(sf, "") for sf in storefronts),
        },
    )
    if room_errors:
        notifications.enqueue(
            "onDiscoveryFailed",
            {
                "run_at": ran_at_human,
                "storefronts": ", ".join(room_errors),
            },
        )


def _notify_auth_failed(reason: str) -> None:
    notifications.enqueue("onAuthFailed", {"run_at": format_local_time(time.time()), "reason": reason})


def init_scheduler():
    """Initialise the database and start background polling timers.

    Called by both main() and the gunicorn WSGI entry point (wsgi.py).
    """
    db.init_db()
    notifications.init()
    notifications.init_scanner()

    # Report once (rather than retrying forever) when Apple Music token refresh
    # gives up, and start from a fresh token in case the cached one was revoked
    # while the app was down.
    apple_client.set_token_failure_handler(_notify_auth_failed)
    AppleMusicClient.refresh_token_on_startup()

    interval = interval_sec("newrelease_poll_interval_days", 86400)

    last_run = db.get_last_run()
    should_poll_now = True
    delay = interval

    if last_run and last_run.get("ran_at"):
        elapsed = time.time() - last_run["ran_at"]
        if elapsed < interval:
            should_poll_now = False
            delay = interval - elapsed

    if should_poll_now:
        logger.info("Starting initial poll...")
        trigger_poll_now()
    else:
        logger.info("Last poll was recent, scheduling next poll in %.1f minutes...", delay / 60)
        _schedule_next(override_delay=delay)

    logger.info("Starting watchlist polling...")
    _schedule_watchlist_next()

    seeding.init_scheduler()


def main():
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--debug", action="store_true", help="Enable debug logging and Flask debug mode")
    args = parser.parse_args()

    log_level = logging.DEBUG if args.debug else logging.INFO
    logging.basicConfig(level=log_level, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    # In debug mode Flask's reloader runs main() twice: in this process, which only
    # watches for file changes, and in the child that serves requests. Starting the
    # schedulers in both would send every Apple Music / MusicBrainz request twice.
    if not args.debug or os.environ.get("WERKZEUG_RUN_MAIN") == "true":
        logger.info("Initialising database...")
        init_scheduler()

    port = int(os.environ.get("PORT", 5000))
    logger.info("Serving on http://localhost:%d", port)
    app.run(host="0.0.0.0", port=port, debug=args.debug, use_reloader=args.debug)


if __name__ == "__main__":
    # When invoked as a script (``python server.py``), Python registers this
    # module as ``__main__``. Any later ``import server`` inside Flask route
    # handlers (e.g. the ``_server()`` helper in ``api_system.py``) would
    # otherwise load server.py a SECOND time as a distinct ``server`` module.
    # The scheduler mutates globals on ``__main__`` but the API would read
    # them from the duplicate ``server`` module — so ``_next_run_at`` /
    # ``_is_running`` / ``_last_room_errors`` / ``_watchlist_running`` appear
    # stuck at their initial state. Alias ``sys.modules["server"]`` to this
    # module so the two names resolve to the same object.
    sys.modules["server"] = sys.modules[__name__]
    main()
