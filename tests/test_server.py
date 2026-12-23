"""Tests for server.py — config helpers and background polling scheduler.

API route tests live in test_api.py and test_api_watchlist.py.
"""

import contextlib
import json
import os
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch

# ---------------------------------------------------------------------------
# Base class — sets up Flask test client with mocked config
# ---------------------------------------------------------------------------


class ServerTestCase(unittest.TestCase):
    def setUp(self):
        self._cfg_fd, self._cfg_path = tempfile.mkstemp(suffix=".json")
        os.close(self._cfg_fd)
        os.unlink(self._cfg_path)

        import config

        self._orig_config_path = config.CONFIG_PATH
        config.CONFIG_PATH = self._cfg_path

        import server

        server._watchlist_retry_at.clear()  # module state; don't leak across tests

        self.app = server.app
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self):
        import config

        config.CONFIG_PATH = self._orig_config_path
        with contextlib.suppress(FileNotFoundError):
            os.unlink(self._cfg_path)


# ---------------------------------------------------------------------------
# load_config / save_config
# ---------------------------------------------------------------------------


class TestConfigHelpers(ServerTestCase):
    def test_load_config_returns_defaults_when_no_file(self):
        import config

        cfg = config.load_config()
        self.assertEqual(cfg["newrelease_poll_interval_days"], 1)
        self.assertIsInstance(cfg["check_storefronts"], list)

    def test_save_and_load_config(self):
        import config

        custom = {"newrelease_poll_interval_days": 3, "check_storefronts": ["us"]}
        config.save_config(custom)
        loaded = config.load_config()
        self.assertEqual(loaded["newrelease_poll_interval_days"], 3)

    def test_load_config_merges_defaults(self):
        """Config on disk should be merged with defaults (missing keys filled in)."""
        import config

        config.save_config({"newrelease_poll_interval_days": 2})
        loaded = config.load_config()
        self.assertIn("check_storefronts", loaded)

    def test_default_timezone_is_utc(self):
        import config

        cfg = config.load_config()
        self.assertEqual(cfg["timezone"], "UTC")


class TestFormatLocalTime(ServerTestCase):
    def test_uses_utc_by_default(self):
        import config

        result = config.format_local_time(1700000000)
        self.assertIn("UTC", result)
        self.assertTrue(result.startswith("2023-"))

    def test_uses_configured_timezone(self):
        import config

        config.save_config({"timezone": "Asia/Hong_Kong"})
        result = config.format_local_time(1700000000)
        self.assertIn("HKT", result)

    def test_invalid_timezone_falls_back_to_utc(self):
        import config

        config.save_config({"timezone": "Not/A/Zone"})
        result = config.format_local_time(1700000000)
        self.assertIn("UTC", result)

    def test_empty_timezone_falls_back_to_utc(self):
        import config

        config.save_config({"timezone": ""})
        result = config.format_local_time(1700000000)
        self.assertIn("UTC", result)


# ---------------------------------------------------------------------------
# Polling integration with collection status
# ---------------------------------------------------------------------------


class TestDiscoveryPollCollectionStatus(ServerTestCase):
    """Tests for step 5 of _do_poll: checking collection status after room discovery."""

    @patch("server.AppleMusicClient")
    @patch("server.db")
    @patch("server._schedule_next")
    def test_discovery_poll_checks_watched_artists(self, mock_schedule, mock_db, mock_client_cls):
        """After discovering albums, poll should check collection status for watched artists."""
        mock_client = mock_client_cls.return_value
        mock_client.discover_new_releases.return_value = (
            [
                {
                    "storeAdamID": "A1",
                    "title": "Album",
                    "artist": "Artist",
                    "url": "https://url",
                    "storefronts": ["us"],
                },
            ],
            "123",
            "2026-04-18T00:00:00Z",
        )
        # First call (step 2): album not in DB yet → new_ids
        # Second call (step 5): album now in DB with artist_id after upsert
        mock_db.get_album.side_effect = [None, {"store_adam_id": "A1", "artist_id": "ART1"}]
        mock_client.get_album_full_info.return_value = {"artist_id": "ART1", "release_date": "2025-01-01"}
        mock_db.upsert_album.return_value = None
        mock_db.list_albums.return_value = ([], 1)
        mock_db.log_discovery_run.return_value = None
        mock_db.get_watched_artist_ids.return_value = {"ART1"}
        mock_db.check_and_update_new_releases.return_value = True

        import server

        server._do_poll()

        mock_db.check_and_update_new_releases.assert_called_with("ART1")

    @patch("server.AppleMusicClient")
    @patch("server.db")
    @patch("server._schedule_next")
    def test_discovery_poll_skips_unwatched_artists(self, mock_schedule, mock_db, mock_client_cls):
        """Discovery poll should not check collection status for unwatched artists."""
        mock_client = mock_client_cls.return_value
        mock_client.discover_new_releases.return_value = (
            [
                {
                    "storeAdamID": "A1",
                    "title": "Album",
                    "artist": "Artist",
                    "url": "https://url",
                    "storefronts": ["us"],
                },
            ],
            "123",
            None,
        )
        mock_db.get_album.return_value = None
        mock_client.get_album_full_info.return_value = {"artist_id": "ART99", "release_date": "2025-01-01"}
        mock_db.upsert_album.return_value = None
        mock_db.list_albums.return_value = ([], 1)
        mock_db.log_discovery_run.return_value = None
        mock_db.get_watched_artist_ids.return_value = {"ART1"}  # ART99 is not watched
        mock_db.check_and_update_new_releases.return_value = False

        import server

        server._do_poll()

        mock_db.check_and_update_new_releases.assert_not_called()


class TestWatchlistPollCollectionStatus(ServerTestCase):
    """Tests for _do_watchlist_poll calling check_and_update_new_releases."""

    @patch("server.AppleMusicClient")
    @patch("server.db")
    @patch("server._schedule_watchlist_next")
    def test_watchlist_poll_checks_collection_status(self, mock_schedule, mock_db, mock_client_cls):
        """After refreshing an artist, watchlist poll should check for new releases."""
        mock_client = mock_client_cls.return_value
        mock_db.get_artists_needing_refresh.return_value = [
            {"artist_id": "ART1", "name": "Artist One", "preferred_source": "us"},
        ]
        mock_client.get_artist_all_releases.return_value = ([], {"name": "Artist One"})
        mock_db.upsert_artist.return_value = None
        mock_db.mark_artist_refreshed.return_value = None
        mock_db.check_and_update_new_releases.return_value = False

        import server

        server._do_watchlist_poll()

        mock_db.check_and_update_new_releases.assert_called_once_with("ART1")

    @patch("server.AppleMusicClient")
    @patch("server.db")
    @patch("server._schedule_watchlist_next")
    def test_watchlist_poll_logs_on_new_release_detected(self, mock_schedule, mock_db, mock_client_cls):
        """When check_and_update_new_releases returns True, it should be called and succeed."""
        mock_client = mock_client_cls.return_value
        mock_db.get_artists_needing_refresh.return_value = [
            {"artist_id": "ART1", "name": "Artist One", "preferred_source": "us"},
        ]
        mock_client.get_artist_all_releases.return_value = ([], {"name": "Artist One"})
        mock_db.upsert_artist.return_value = None
        mock_db.mark_artist_refreshed.return_value = None
        mock_db.check_and_update_new_releases.return_value = True

        import server

        server._do_watchlist_poll()

        mock_db.check_and_update_new_releases.assert_called_once_with("ART1")


class TestNotificationHooks(ServerTestCase):
    """_do_poll / _do_watchlist_poll integration with the notifications module."""

    @patch("server.notifications")
    @patch("server.AppleMusicClient")
    @patch("server.db")
    @patch("server._schedule_next")
    def test_do_poll_enqueues_discovery_complete(
        self,
        mock_schedule,
        mock_db,
        mock_client_cls,
        mock_notif,
    ):
        mock_client = mock_client_cls.return_value
        mock_client.discover_new_releases.return_value = ([], "ROOM1", "2026-04-22T10:00Z")
        mock_db.get_album.return_value = None
        mock_db.list_albums.return_value = ([], 0)
        mock_db.log_discovery_run.return_value = None
        mock_db.get_watched_artist_ids.return_value = set()

        import server

        with patch.object(server, "load_config", return_value={"check_storefronts": ["us"], "home_storefront": "us"}):
            server._do_poll()

        types_called = [c.args[0] for c in mock_notif.enqueue.call_args_list]
        self.assertIn("onDiscoveryComplete", types_called)
        # No errors → no onDiscoveryFailed
        self.assertNotIn("onDiscoveryFailed", types_called)

    @patch("server.notifications")
    @patch("server.AppleMusicClient")
    @patch("server.db")
    @patch("server._schedule_next")
    def test_do_poll_enqueues_discovery_failed_when_room_errors(
        self,
        mock_schedule,
        mock_db,
        mock_client_cls,
        mock_notif,
    ):
        mock_client = mock_client_cls.return_value
        # room_id is None → counts as room_error
        mock_client.discover_new_releases.return_value = ([], None, None)
        mock_db.list_albums.return_value = ([], 0)
        mock_db.log_discovery_run.return_value = None
        mock_db.get_watched_artist_ids.return_value = set()

        import server

        with patch.object(server, "load_config", return_value={"check_storefronts": ["jp"], "home_storefront": "us"}):
            server._do_poll()

        types_called = [c.args[0] for c in mock_notif.enqueue.call_args_list]
        self.assertIn("onDiscoveryFailed", types_called)

    @patch("server.notifications")
    @patch("server.db")
    @patch("server._schedule_watchlist_next")
    @patch("server.AppleMusicClient")
    def test_watchlist_poll_no_per_release_notifications_when_no_transition(
        self,
        mock_client_cls,
        mock_schedule,
        mock_db,
        mock_notif,
    ):
        mock_client = mock_client_cls.return_value
        mock_db.get_artists_needing_refresh.return_value = [
            {"artist_id": "ART1", "name": "A", "preferred_source": "us"},
        ]
        mock_db.count_artists_needing_refresh.return_value = 0
        mock_client.get_artist_all_releases.return_value = ([], {"name": "A"})
        mock_db.check_and_update_new_releases.return_value = None  # no transition

        import server

        server._do_watchlist_poll()

        types_called = [c.args[0] for c in mock_notif.enqueue.call_args_list]
        self.assertNotIn("onArtistNewSingle", types_called)
        self.assertNotIn("onArtistNewRelease", types_called)

    @patch("server.notifications")
    @patch("server.db")
    @patch("server._schedule_watchlist_next")
    @patch("server.AppleMusicClient")
    def test_watchlist_poll_does_not_directly_enqueue_per_release(
        self,
        mock_client_cls,
        mock_schedule,
        mock_db,
        mock_notif,
    ):
        """Per-release dispatch was moved into the notifications scanner thread.
        _do_watchlist_poll itself must never enqueue onArtistNewSingle /
        onArtistNewRelease — even when check_and_update_new_releases reports a
        curation transition (the side-effect we still preserve)."""
        mock_client = mock_client_cls.return_value
        mock_db.get_artists_needing_refresh.return_value = [
            {"artist_id": "ART1", "name": "A", "preferred_source": "us"},
        ]
        mock_db.count_artists_needing_refresh.return_value = 0
        mock_client.get_artist_all_releases.return_value = ([], {"name": "A"})
        mock_db.check_and_update_new_releases.return_value = "2026-01-01"

        import server

        server._do_watchlist_poll()

        types_called = [c.args[0] for c in mock_notif.enqueue.call_args_list]
        self.assertNotIn("onArtistNewSingle", types_called)
        self.assertNotIn("onArtistNewRelease", types_called)

    @patch("server.notifications")
    @patch("server.db")
    @patch("server._schedule_watchlist_next")
    @patch("server.AppleMusicClient")
    def test_watchlist_poll_enqueues_batch_complete(
        self,
        mock_client_cls,
        mock_schedule,
        mock_db,
        mock_notif,
    ):
        mock_client = mock_client_cls.return_value
        mock_db.get_artists_needing_refresh.return_value = [
            {"artist_id": "ART1", "name": "Alice", "preferred_source": "us"},
        ]
        mock_db.count_artists_needing_refresh.return_value = 4
        mock_client.get_artist_all_releases.return_value = ([], {"name": "Alice"})
        mock_db.check_and_update_new_releases.return_value = None

        import server

        server._do_watchlist_poll()

        batch_calls = [c for c in mock_notif.enqueue.call_args_list if c.args[0] == "onWatchlistBatchComplete"]
        self.assertEqual(len(batch_calls), 1)
        payload = batch_calls[0].args[1]
        self.assertEqual(payload["refreshed_count"], 1)
        self.assertEqual(payload["refreshed_artists"], "Alice")
        self.assertEqual(payload["pending_count"], 4)
        self.assertIn("UTC", payload["next_run_at"])
        mock_db.log_watchlist_run.assert_called_once()

    @patch("server.notifications")
    @patch("server.db")
    @patch("server._schedule_watchlist_next")
    @patch("server.AppleMusicClient")
    def test_watchlist_poll_no_batch_complete_when_empty(
        self,
        mock_client_cls,
        mock_schedule,
        mock_db,
        mock_notif,
    ):
        mock_db.get_artists_needing_refresh.return_value = []

        import server

        server._do_watchlist_poll()

        types_called = [c.args[0] for c in mock_notif.enqueue.call_args_list]
        self.assertNotIn("onWatchlistBatchComplete", types_called)
        mock_db.log_watchlist_run.assert_not_called()

    @patch("server.notifications")
    @patch("server.db")
    @patch("server._schedule_watchlist_next")
    @patch("server.AppleMusicClient")
    def test_watchlist_poll_no_batch_complete_when_all_fail(
        self,
        mock_client_cls,
        mock_schedule,
        mock_db,
        mock_notif,
    ):
        mock_client = mock_client_cls.return_value
        mock_db.get_artists_needing_refresh.return_value = [
            {"artist_id": "ART1", "name": "Alice", "preferred_source": "us"},
        ]
        mock_db.count_artists_needing_refresh.return_value = 1
        mock_client.get_artist_all_releases.side_effect = RuntimeError("boom")

        import server

        server._do_watchlist_poll()

        types_called = [c.args[0] for c in mock_notif.enqueue.call_args_list]
        self.assertNotIn("onWatchlistBatchComplete", types_called)
        # Batch still logged (for debug visibility) even though every artist failed
        mock_db.log_watchlist_run.assert_called_once()


class TestRescheduleAfterConfigChange(ServerTestCase):
    """Saving config must not push the discovery cadence out by a full interval."""

    @patch("server.db")
    @patch("server._schedule_next")
    def test_preserves_cadence_when_last_run_recent(self, mock_schedule, mock_db):
        import server

        # last_run is 6 hours old, interval is 1 day → expect ~18h delay.
        mock_db.get_last_run.return_value = {"ran_at": int(time.time()) - 6 * 3600}
        with patch.object(server, "load_config", return_value={"newrelease_poll_interval_days": 1}):
            server._is_running = False
            server.reschedule_after_config_change()

        mock_schedule.assert_called_once()
        kwargs = mock_schedule.call_args.kwargs
        self.assertIn("override_delay", kwargs)
        # Allow a small fudge for wall-clock drift between the two time.time() calls.
        expected = 86400 - 6 * 3600
        self.assertAlmostEqual(kwargs["override_delay"], expected, delta=5)

    @patch("server.db")
    @patch("server._schedule_next")
    def test_overdue_last_run_clamps_delay_to_zero(self, mock_schedule, mock_db):
        import server

        # last_run is 2 days old, interval is 1 day → overdue, delay should be 0.
        mock_db.get_last_run.return_value = {"ran_at": int(time.time()) - 2 * 86400}
        with patch.object(server, "load_config", return_value={"newrelease_poll_interval_days": 1}):
            server._is_running = False
            server.reschedule_after_config_change()

        mock_schedule.assert_called_once_with(override_delay=0.0)

    @patch("server.db")
    @patch("server._schedule_next")
    def test_skips_when_poll_is_running(self, mock_schedule, mock_db):
        import server

        mock_db.get_last_run.return_value = {"ran_at": int(time.time()) - 3600}
        server._is_running = True
        try:
            with patch.object(server, "load_config", return_value={"newrelease_poll_interval_days": 1}):
                server.reschedule_after_config_change()
        finally:
            server._is_running = False

        mock_schedule.assert_not_called()


class TestDiscoveryPollRescheduleOnFailure(ServerTestCase):
    """_do_poll must shorten the next delay when the poll raises before log_discovery_run."""

    @patch("server.AppleMusicClient")
    @patch("server.db")
    @patch("server._schedule_next")
    def test_failure_before_log_reschedules_with_retry_delay(self, mock_schedule, mock_db, mock_client_cls):
        mock_client = mock_client_cls.return_value
        # Raise inside the main body so log_discovery_run is never reached.
        mock_client.discover_new_releases.side_effect = RuntimeError("network dead")

        import server

        server._do_poll()

        mock_schedule.assert_called_once_with(override_delay=server.POLL_FAILURE_RETRY_SEC)

    @patch("server.AppleMusicClient")
    @patch("server.db")
    @patch("server._schedule_next")
    def test_success_reschedules_with_full_interval(self, mock_schedule, mock_db, mock_client_cls):
        mock_client = mock_client_cls.return_value
        mock_client.discover_new_releases.return_value = ([], "ROOM1", "2026-04-22T10:00Z")
        mock_db.list_albums.return_value = ([], 0)
        mock_db.log_discovery_run.return_value = None
        mock_db.get_watched_artist_ids.return_value = set()

        import server

        with patch.object(server, "load_config", return_value={"check_storefronts": ["us"], "home_storefront": "us"}):
            server._do_poll()

        mock_schedule.assert_called_once_with(override_delay=None)


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------------------
# Apple Music token handling at startup
# ---------------------------------------------------------------------------


class TestInitSchedulerToken(ServerTestCase):
    @patch("server.seeding")
    @patch("server._schedule_watchlist_next")
    @patch("server._schedule_next")
    @patch("server.trigger_poll_now")
    @patch("server.notifications")
    @patch("server.db")
    @patch("server.AppleMusicClient")
    @patch("server.apple_client")
    def test_init_scheduler_refreshes_token_and_registers_handler(self, mock_ac, mock_client_cls, *_):
        import server

        order = []
        mock_client_cls.refresh_token_on_startup.side_effect = lambda: order.append("refresh")
        server.trigger_poll_now.side_effect = lambda: order.append("poll")
        server.db.get_last_run.return_value = None
        server.init_scheduler()

        mock_ac.set_token_failure_handler.assert_called_once_with(server._notify_auth_failed)
        mock_client_cls.refresh_token_on_startup.assert_called_once()
        self.assertEqual(order, ["refresh", "poll"])

    @patch("server.notifications")
    def test_notify_auth_failed_enqueues_event(self, mock_notif):
        import server

        server._notify_auth_failed("token gone")
        event_type, variables = mock_notif.enqueue.call_args.args
        self.assertEqual(event_type, "onAuthFailed")
        self.assertEqual(variables["reason"], "token gone")
        self.assertTrue(variables["run_at"])


# ---------------------------------------------------------------------------
# Metadata fetch: only mark albums fetched on success; backfill failures
# ---------------------------------------------------------------------------


_OK_INFO = {
    "title": "Album",
    "artist": "Artist",
    "release_date": "2026-10-20",
    "artist_id": "ART1",
    "artwork_url": "https://art",
    "track_count": 10,
}
_FAILED_INFO = {"title": None, "artist": None, "release_date": None, "artist_id": None, "tracks": []}


class TestDiscoveryPollMetadata(ServerTestCase):
    """_do_poll against a real temp DB with a mocked Apple Music client."""

    def setUp(self):
        super().setUp()
        import db

        self.db = db
        self._db_dir = tempfile.mkdtemp()
        self._orig_db_path = db.DB_PATH
        db.DB_PATH = os.path.join(self._db_dir, "test.db")
        db.init_db()

    def tearDown(self):
        import shutil

        self.db.DB_PATH = self._orig_db_path
        shutil.rmtree(self._db_dir, ignore_errors=True)
        super().tearDown()

    def _room(self, *aids):
        return [
            {"storeAdamID": a, "title": f"T{a}", "artist": "Artist", "url": f"https://u/{a}", "storefronts": ["jp"]}
            for a in aids
        ]

    def _poll(self, room, info_by_url):
        import server

        with (
            patch("server.AppleMusicClient") as mock_cls,
            patch("server._schedule_next"),
            patch("server._fire_discovery_cycle_notifications") as fire,
            patch.object(server, "load_config", return_value={"check_storefronts": ["jp"], "home_storefront": "jp"}),
        ):
            client = mock_cls.return_value
            client.discover_new_releases.return_value = (room, "ROOM", None)
            client.get_album_full_info.side_effect = lambda url: dict(info_by_url.get(url, _FAILED_INFO))
            client.get_artist_info_only.return_value = None
            server._do_poll()
        return client, fire.call_args.kwargs["new_ids_set"]

    def _insert_unfetched(self, aid, first_seen=None, info_fetched=1):
        self.db.upsert_album(
            {
                "store_adam_id": aid,
                "title": f"T{aid}",
                "url": f"https://u/{aid}",
                "storefronts": ["jp"],
                "info_fetched": info_fetched,
                "source": "discovered",
            }
        )
        if first_seen is not None:
            with self.db.get_conn() as conn:
                conn.execute("UPDATE albums SET first_seen=? WHERE store_adam_id=?", (first_seen, aid))

    def test_failed_lookup_leaves_album_unfetched(self):
        _, new_ids = self._poll(self._room("A1"), {})
        self.assertEqual(self.db.get_album("A1")["info_fetched"], 0)
        self.assertEqual(new_ids, {"A1"})

    def test_successful_lookup_marks_album_fetched(self):
        self._poll(self._room("A1"), {"https://u/A1": _OK_INFO})
        row = self.db.get_album("A1")
        self.assertEqual(row["info_fetched"], 1)
        self.assertEqual(row["release_date"], "2026-10-20")

    def test_failed_album_is_refetched_but_not_counted_new_again(self):
        self._poll(self._room("A1"), {})
        client, new_ids = self._poll(self._room("A1"), {"https://u/A1": _OK_INFO})
        client.get_album_full_info.assert_called_once_with("https://u/A1")
        self.assertEqual(new_ids, set())
        self.assertEqual(self.db.get_album("A1")["artist_id"], "ART1")

    def test_album_wrongly_marked_fetched_is_refetched(self):
        self._insert_unfetched("A1", info_fetched=1)
        client, _ = self._poll(self._room("A1"), {"https://u/A1": _OK_INFO})
        client.get_album_full_info.assert_called_once_with("https://u/A1")
        self.assertEqual(self.db.get_album("A1")["release_date"], "2026-10-20")

    def test_failed_refresh_keeps_what_is_stored(self):
        """Both routes that refetch known albums, with the real client's "lookup failed" results."""
        import server
        from client import AppleMusicClient

        with patch.object(AppleMusicClient, "_get_bearer_token", return_value="t"):
            real_client = AppleMusicClient()
        with patch.object(real_client, "_amp_api_get", return_value={}):  # e.g. a 401, or an unknown album
            failures = {
                "request failed": real_client.get_album_full_info("https://music.apple.com/jp/album/1"),
                "bad URL": real_client.get_album_full_info("https://unparseable/"),
            }
        artists = [{"id": "ART1", "name": "A"}, {"id": "ART2", "name": "B"}]
        self.db.upsert_album(
            {
                "store_adam_id": "A1",
                "title": "T",
                "storefronts": ["jp"],
                "music_video_count": 2,
                "artists_json": artists,
            }
        )
        self.db.add_to_watchlist("ART1", "Artist")

        inline_threading = MagicMock()  # runs the artist page's background job at once
        inline_threading.Thread.side_effect = lambda target, **_kw: MagicMock(start=target)

        for route in ("watchlist poll", "artist page"):
            for failure, info in failures.items():
                with self.db.get_conn() as conn:  # due a refresh again
                    conn.execute("UPDATE watched_artists SET last_refreshed = NULL")
                with (
                    self.subTest(route=route, failure=failure),
                    patch("server.AppleMusicClient") as poll_cls,
                    patch("api_artists.AppleMusicClient", poll_cls),
                    patch("api_artists.threading", inline_threading),
                    patch("server._schedule_watchlist_next"),
                ):
                    client = poll_cls.return_value
                    client.get_artist_all_releases.return_value = ([{"storeAdamID": "A1", "title": "T"}], {"name": "A"})
                    client.get_album_full_info.return_value = dict(info)
                    if route == "artist page":
                        self.client.post("/api/artists/ART1/fetch?storefront=jp")
                    else:
                        server._do_watchlist_poll()
                    client.get_album_full_info.assert_called_once()
                    row = self.db.get_album("A1")
                    self.assertEqual(row["music_video_count"], 2)
                    self.assertEqual(json.loads(row["artists_json"]), artists)

    def test_album_whose_details_arrive_late_still_sends_an_alert(self):
        import notifications

        today = time.strftime("%Y-%m-%d", time.gmtime())
        self.db.add_to_watchlist("ART1", "Artist")
        clock = [1_000 + int(time.time())]

        def scan():
            with (
                patch("notifications.time.time", side_effect=lambda: clock[0]),
                patch("notifications._schedule_next_scan"),
                patch("notifications.enqueue_album_notification") as notify,
            ):
                notifications._run_scan()
            return [c.args[0]["store_adam_id"] for c in notify.call_args_list]

        def poll(info):
            with patch("db.time.time", side_effect=lambda: clock[0]):
                self._poll(self._room("A1"), info)

        self.addCleanup(setattr, notifications, "_last_notify_at", None)
        notifications._last_notify_at = clock[0] - 60
        poll({})  # Apple returns no details
        clock[0] += 600
        self.assertEqual(scan(), [])
        clock[0] += 86_400
        poll({"https://u/A1": {**_OK_INFO, "release_date": today}})
        clock[0] += 600
        self.assertEqual(scan(), ["A1"])
        clock[0] += 600
        self.assertEqual(scan(), [])  # once only

    def test_known_album_with_metadata_is_not_refetched(self):
        self._poll(self._room("A1"), {"https://u/A1": _OK_INFO})
        client, _ = self._poll(self._room("A1"), {})
        client.get_album_full_info.assert_not_called()

    def test_backfills_recent_album_missing_from_rooms(self):
        self._insert_unfetched("OLD1", info_fetched=1)
        client, new_ids = self._poll(self._room(), {"https://u/OLD1": _OK_INFO})
        client.get_album_full_info.assert_called_once_with("https://u/OLD1")
        self.assertEqual(new_ids, set())
        row = self.db.get_album("OLD1")
        self.assertEqual(row["artist_id"], "ART1")
        self.assertEqual(row["storefronts"], '["jp"]')

    def _poll_storefronts(self, discover, album_info=None):
        """Poll jp + tw with ``discover(sf)`` / ``album_info(url)`` standing in for Apple Music."""
        import server

        cfg = {"check_storefronts": ["jp", "tw"], "home_storefront": "jp"}
        with (
            patch("server.AppleMusicClient") as mock_cls,
            patch("server._schedule_next") as schedule,
            patch("server._fire_discovery_cycle_notifications"),
            patch.object(server, "load_config", return_value=cfg),
        ):
            client = mock_cls.return_value
            client.discover_new_releases.side_effect = discover
            client.get_album_full_info.side_effect = album_info or (lambda url: dict(_OK_INFO))
            client.get_artist_info_only.return_value = None
            server._do_poll()
        return schedule.call_args.kwargs["override_delay"], server._last_room_errors

    def test_one_failing_storefront_does_not_abort_the_poll(self):
        def discover(sf):
            if sf == "jp":
                raise ValueError("malformed page")
            return self._room("A1"), "ROOM", None

        delay, room_errors = self._poll_storefronts(discover)
        self.assertEqual(self.db.get_album("A1")["info_fetched"], 1)
        self.assertEqual(room_errors, ["jp"])
        self.assertIsNone(delay)  # completed: next poll at the normal interval

    def test_one_unparseable_album_does_not_abort_the_poll(self):
        def album_info(url):
            if url.endswith("BAD"):
                raise AttributeError("'NoneType' object has no attribute 'get'")
            return dict(_OK_INFO)

        delay, _ = self._poll_storefronts(lambda sf: (self._room("BAD", "A1"), "ROOM", None), album_info)
        self.assertIsNone(delay)
        self.assertEqual(self.db.get_album("A1")["info_fetched"], 1)
        self.assertEqual(self.db.get_album("BAD")["info_fetched"], 0)  # stored, retried next poll

    def test_rate_limit_still_aborts_the_poll_and_retries_soon(self):
        import server
        from client import RateLimitError

        def discover(sf):
            raise RateLimitError("429")

        delay, _ = self._poll_storefronts(discover)
        self.assertEqual(delay, server.POLL_FAILURE_RETRY_SEC)

    def test_does_not_backfill_albums_outside_window(self):
        import server

        old = int(time.time()) - (server.METADATA_BACKFILL_DAYS + 1) * 86400
        self._insert_unfetched("OLD1", first_seen=old)
        client, _ = self._poll(self._room(), {})
        client.get_album_full_info.assert_not_called()


class TestWatchlistPollMetadata(ServerTestCase):
    @patch("server.AppleMusicClient")
    @patch("server.db")
    @patch("server._schedule_watchlist_next")
    def test_failed_lookup_not_marked_fetched(self, _sched, mock_db, mock_client_cls):
        client = mock_client_cls.return_value
        mock_db.get_artists_needing_refresh.return_value = [
            {"artist_id": "ART1", "name": "Artist One", "preferred_source": "us"},
        ]
        client.get_artist_all_releases.return_value = ([{"storeAdamID": "A1", "title": "T"}], {"name": "Artist One"})
        client.get_album_full_info.return_value = dict(_FAILED_INFO)
        mock_db.get_album.return_value = None

        import server

        server._do_watchlist_poll()
        self.assertEqual(mock_db.upsert_album.call_args.args[0]["info_fetched"], 0)

    @patch("server.AppleMusicClient")
    @patch("server.db")
    @patch("server._schedule_watchlist_next")
    def test_successful_lookup_marked_fetched(self, _sched, mock_db, mock_client_cls):
        client = mock_client_cls.return_value
        mock_db.get_artists_needing_refresh.return_value = [
            {"artist_id": "ART1", "name": "Artist One", "preferred_source": "us"},
        ]
        client.get_artist_all_releases.return_value = ([{"storeAdamID": "A1", "title": "T"}], {"name": "Artist One"})
        client.get_album_full_info.return_value = dict(_OK_INFO)
        mock_db.get_album.return_value = None

        import server

        server._do_watchlist_poll()
        self.assertEqual(mock_db.upsert_album.call_args.args[0]["info_fetched"], 1)


class TestStoredRecords(ServerTestCase):
    """The exact album and artist fields each fetch route hands to the database."""

    INFO = {
        "title": "Info Title",
        "artist": "Info Artist",
        "release_date": "2026-10-20",
        "artwork_url": "https://art",
        "track_count": 14,
        "music_video_count": 2,
        "genre": "Pop",
        "description": "Desc",
        "artist_id": "MAIN",
        "artist_url": "https://artist",
        "artists": [{"id": "MAIN", "name": "Main"}],
        "audio_formats": ["lossless"],
        "upc": "123",
        "tracks": [{"title": "not stored"}],
        "record_label": "not stored",
    }
    METADATA = {
        "release_date": "2026-10-20",
        "artwork_url": "https://art",
        "track_count": 14,
        "music_video_count": 2,
        "genre": "Pop",
        "description": "Desc",
        "artist_id": "MAIN",
        "artist_url": "https://artist",
        "artists_json": [{"id": "MAIN", "name": "Main"}],
        "audio_formats": ["lossless"],
        "upc": "123",
        "info_fetched": 1,
    }
    ARTIST = {
        "name": "Main",
        "artwork_url": "https://face",
        "genre": "Pop",
        "born_or_formed": "1990",
        "origin": "Tokyo",
        "artist_bio": "Bio",
        "is_group": False,
    }

    def _fetch_artist(self, route, release, existing=None, info=INFO):
        """Run one artist fetch; return the upsert_album record and the mock db."""
        import server

        inline_threading = MagicMock()  # runs the artist page's background job at once
        inline_threading.Thread.side_effect = lambda target, **_kw: MagicMock(start=target)
        mock_db = MagicMock()
        mock_db.get_artists_needing_refresh.return_value = [{"artist_id": "ART1", "preferred_source": "jp"}]
        mock_db.get_album.return_value = existing
        with (
            patch("server.db", mock_db),
            patch("api_artists.db", mock_db),
            patch("server.AppleMusicClient") as client_cls,
            patch("api_artists.AppleMusicClient", client_cls),
            patch("api_artists.threading", inline_threading),
            patch("server._schedule_watchlist_next"),
        ):
            client_cls.return_value.get_artist_all_releases.return_value = ([release], dict(self.ARTIST))
            client_cls.return_value.get_album_full_info.return_value = dict(info)
            if route == "artist page":
                self.client.post("/api/artists/ART1/fetch?storefront=jp")
            else:
                server._do_watchlist_poll()
            client_cls.return_value.get_album_full_info.assert_called_once_with("https://music.apple.com/jp/album/A1")
        mock_db.upsert_album.assert_called_once()
        return mock_db.upsert_album.call_args.args[0], mock_db

    def test_artist_fetch_routes_store_the_same_record(self):
        release = {"storeAdamID": "A1", "title": "T", "artist": "A", "url": "https://u", "release_type": "live-albums"}
        expected = {
            "store_adam_id": "A1",
            "url": "https://u",
            "storefronts": ["jp"],
            **self.METADATA,
            "release_type": "live-albums",
            "source": "artist_fetch",
        }
        for route in ("artist page", "watchlist poll"):
            with self.subTest(route=route, album="new"):
                record, mock_db = self._fetch_artist(route, release)
                self.assertEqual(record, {**expected, "title": "T", "artist": "A"})
                mock_db.upsert_artist.assert_called_once_with("ART1", **self.ARTIST)
            with self.subTest(route=route, album="known"):
                # The title and artist already stored are left alone.
                record, _ = self._fetch_artist(route, release, existing={"store_adam_id": "A1"})
                self.assertEqual(record, expected)

    def test_artist_fetch_routes_fill_gaps_the_same_way(self):
        release = {"storeAdamID": "A1", "storefronts": ["jp", "us"]}
        for route in ("artist page", "watchlist poll"):
            with self.subTest(route=route):
                record, _ = self._fetch_artist(route, release, info={"title": None})
                self.assertEqual(
                    record,
                    {
                        "store_adam_id": "A1",
                        "url": "https://music.apple.com/jp/album/A1",
                        "storefronts": ["jp", "us"],
                        **dict.fromkeys(self.METADATA),
                        "artist_id": "ART1",
                        "info_fetched": 0,
                        "release_type": None,
                        "source": "artist_fetch",
                        "title": "Unknown",
                        "artist": None,
                    },
                )

    def test_discovery_record(self):
        import server

        room = [{"storeAdamID": "A1", "title": "T", "artist": "A", "url": "https://u", "storefronts": ["jp"]}]
        with (
            patch("server.db") as mock_db,
            patch("server.AppleMusicClient") as client_cls,
            patch("server._schedule_next"),
            patch.object(server, "load_config", return_value={"check_storefronts": ["jp"], "home_storefront": "us"}),
        ):
            mock_db.get_album.return_value = None
            mock_db.get_artist_info.return_value = {}
            mock_db.list_albums.return_value = ([], 1)
            mock_db.get_watched_artist_ids.return_value = set()
            client_cls.return_value.discover_new_releases.return_value = (room, "ROOM", None)
            client_cls.return_value.get_album_full_info.return_value = dict(self.INFO)
            client_cls.return_value.get_artist_info_only.return_value = dict(self.ARTIST)
            server._do_poll()
        mock_db.upsert_album.assert_called_once_with(
            {
                "store_adam_id": "A1",
                "title": "T",
                "artist": "A",
                "url": "https://u",
                "storefronts": ["jp"],
                **self.METADATA,
                "source": "discovered",
            }
        )
        mock_db.upsert_artist.assert_called_once_with("MAIN", **self.ARTIST)


class TestWatchlistPollFailures(ServerTestCase):
    """_do_watchlist_poll against a real temp DB when Apple Music lookups fail."""

    def setUp(self):
        super().setUp()
        import db

        self.db = db
        self._db_dir = tempfile.mkdtemp()
        self._orig_db_path = db.DB_PATH
        db.DB_PATH = os.path.join(self._db_dir, "test.db")
        db.init_db()

    def tearDown(self):
        import shutil

        self.db.DB_PATH = self._orig_db_path
        shutil.rmtree(self._db_dir, ignore_errors=True)
        super().tearDown()

    def _poll(self, results, batch_size=5):
        """Run one poll; ``results`` maps artist ID -> return value or exception. Returns IDs looked up."""
        import config
        import server

        looked_up = []

        def lookup(url, _storefront):
            artist_id = url.rsplit("/", 1)[-1]
            looked_up.append(artist_id)
            result = results[artist_id]
            if isinstance(result, Exception):
                raise result
            return result

        with (
            patch("server.AppleMusicClient") as mock_cls,
            patch("server._schedule_watchlist_next"),
            patch.object(
                server, "load_config", return_value={**config._DEFAULTS, "watchlist_poll_batch_size": batch_size}
            ),
        ):
            mock_cls.return_value.get_artist_all_releases.side_effect = lookup
            server._do_watchlist_poll()
        return looked_up

    def test_empty_lookup_is_a_failure_not_a_refresh(self):
        self.db.add_to_watchlist("A1", "Alice")
        self._poll({"A1": ([], {})})
        self.assertIsNone(self.db.get_watchlist_entry("A1")["last_refreshed"])
        run = self.db.get_watchlist_runs()[0]
        self.assertEqual((run["refreshed_artists"], run["failed_artists"]), ([], ["Alice"]))

    def test_failing_artists_do_not_starve_the_queue(self):
        for i in range(3):
            self.db.add_to_watchlist(f"A{i}", f"Artist {i}")
        ok = ([], {"name": "ok"})
        results = {"A0": ([], {}), "A1": ([], {}), "A2": ok}
        self.assertEqual(self._poll(results, batch_size=2), ["A0", "A1"])
        self.assertEqual(self._poll(results, batch_size=2), ["A2"])

    def test_failed_artist_is_retried_after_the_pause(self):
        import server

        self.db.add_to_watchlist("A1", "Alice")
        self._poll({"A1": ([], {})})
        self.assertEqual(self._poll({"A1": ([], {})}), [])
        server._watchlist_retry_at["A1"] = time.time() - 1
        self.assertEqual(self._poll({"A1": ([], {"name": "Alice"})}), ["A1"])
        self.assertIsNotNone(self.db.get_watchlist_entry("A1")["last_refreshed"])

    def test_rate_limit_ends_the_batch_and_leaves_artists_due(self):
        from client import RateLimitError

        for i in range(3):
            self.db.add_to_watchlist(f"A{i}", f"Artist {i}")
        ok = ([], {"name": "ok"})
        self.assertEqual(self._poll({"A0": RateLimitError("429"), "A1": ok, "A2": ok}), ["A0"])
        self.assertEqual(self._poll({"A0": ok, "A1": ok, "A2": ok}), ["A0", "A1", "A2"])


class TestSchedulersSurviveBadConfig(ServerTestCase):
    """Every scheduler re-arms its own timer, so re-arming must work whatever config.json holds."""

    def _armed_delays(self):
        import notifications
        import seeding
        import server

        delays = {}
        for name, module, arm in (
            ("discovery", server, server._schedule_next),
            ("watchlist", server, server._schedule_watchlist_next),
            ("seeding", seeding, seeding._schedule_next),
            ("notifications", notifications, notifications._schedule_next_scan),
        ):
            with patch.object(module.threading, "Timer") as timer:
                arm()
            delays[name] = timer.call_args.args[0]
        server._poll_timer = server._watchlist_timer = seeding._timer = notifications._scan_timer = None
        return delays

    _DEFAULT_DELAYS = {"discovery": 86400, "watchlist": 600, "seeding": 3600, "notifications": 600}

    def test_unreadable_config_falls_back_to_defaults(self):
        import config

        with open(config.CONFIG_PATH, "w") as f:
            f.write('{"check_storefronts": [')
        self.assertEqual(self._armed_delays(), self._DEFAULT_DELAYS)

    def test_unusable_intervals_fall_back_to_defaults(self):
        import config

        keys = (
            "newrelease_poll_interval_days",
            "watchlist_poll_interval_minutes",
            "mb_scan_interval_minutes",
            "notification_scan_interval_minutes",
        )
        for bad in (None, 0, -5, "soon", float("inf")):
            with self.subTest(value=bad):
                config.save_config({"mb_scan_enabled": True, **dict.fromkeys(keys, bad)})
                self.assertEqual(self._armed_delays(), self._DEFAULT_DELAYS)

    def test_valid_intervals_including_fractions_are_used(self):
        import config

        config.save_config(
            {
                "mb_scan_enabled": True,
                "newrelease_poll_interval_days": 0.5,
                "watchlist_poll_interval_minutes": 3,
                "mb_scan_interval_minutes": 90,
                "notification_scan_interval_minutes": 5,
            }
        )
        self.assertEqual(
            self._armed_delays(), {"discovery": 43200, "watchlist": 180, "seeding": 5400, "notifications": 300}
        )


class TestSaveConfigAtomic(ServerTestCase):
    def _read(self, path):
        with open(path, encoding="utf-8") as f:
            return f.read()

    def test_interrupted_write_leaves_the_existing_file_intact(self):
        import config

        config.save_config({"home_storefront": "jp"})
        before = self._read(config.CONFIG_PATH)
        with self.assertRaises(TypeError):  # fails partway through serialising
            config.save_config({"home_storefront": "tw", "bad": object()})
        self.assertEqual(self._read(config.CONFIG_PATH), before)

    def test_full_disk_leaves_the_existing_file_intact(self):
        import config

        config.save_config({"home_storefront": "jp"})
        before = self._read(config.CONFIG_PATH)
        with (
            patch("config.os.fsync", side_effect=OSError(28, "No space left on device")),
            self.assertRaises(OSError),
        ):
            config.save_config({"home_storefront": "tw"})
        self.assertEqual(self._read(config.CONFIG_PATH), before)
        self.assertFalse(os.path.exists(config.CONFIG_PATH + ".tmp"))

    @unittest.skipUnless(hasattr(os, "symlink"), "needs symlinks")
    def test_symlink_and_mode_are_preserved(self):
        import config

        target = config.CONFIG_PATH + ".target"
        with open(target, "w") as f:
            f.write("{}")
        os.chmod(target, 0o640)
        os.symlink(target, config.CONFIG_PATH)
        self.addCleanup(os.unlink, target)
        config.save_config({"home_storefront": "jp"})
        self.assertTrue(os.path.islink(config.CONFIG_PATH))
        self.assertIn("jp", self._read(target))
        self.assertEqual(os.stat(target).st_mode & 0o777, 0o640)

    def test_falls_back_to_writing_in_place_when_replace_is_impossible(self):
        import config

        config.save_config({"home_storefront": "jp"})
        with patch("config.os.replace", side_effect=OSError(16, "Device or resource busy")):
            config.save_config({"home_storefront": "tw"})
        self.assertEqual(config.load_config()["home_storefront"], "tw")


class TestMainStartsSchedulersOnce(ServerTestCase):
    def _main(self, argv, env):
        import server

        with (
            patch.object(server.sys, "argv", ["server.py", *argv]),
            patch.dict(os.environ, env),
            patch.object(server, "init_scheduler") as init,
            patch.object(server.app, "run"),
        ):
            if "WERKZEUG_RUN_MAIN" not in env:
                os.environ.pop("WERKZEUG_RUN_MAIN", None)
            server.main()
        return init.call_count

    def test_normal_run_starts_them(self):
        self.assertEqual(self._main([], {}), 1)

    def test_debug_starts_them_only_in_the_reloader_child(self):
        self.assertEqual(self._main(["--debug"], {}), 0)
        self.assertEqual(self._main(["--debug"], {"WERKZEUG_RUN_MAIN": "true"}), 1)


class TestParallelRequests(ServerTestCase):
    """The production server answers requests in parallel (gunicorn.conf.py)."""

    def test_gunicorn_uses_one_worker_with_threads(self):
        import runpy

        conf = runpy.run_path(os.path.join(os.path.dirname(__file__), "..", "gunicorn.conf.py"))
        self.assertEqual(conf["workers"], 1)  # the schedulers run inside the process
        self.assertEqual(conf["worker_class"], "gthread")
        self.assertGreater(conf["threads"], 1)

    def test_only_one_of_two_simultaneous_refreshes_starts_a_poll(self):
        import server

        started = []
        self.addCleanup(setattr, server, "_is_running", False)
        server._is_running = False
        with patch("server.threading.Thread") as thread, patch("server.apple_client.reset_token_refresh"):
            thread.return_value.start.side_effect = lambda: started.append(1)  # not running its body yet
            statuses = [self.client.post("/api/system/refresh").status_code for _ in range(2)]
        self.assertEqual(statuses, [200, 409])
        self.assertEqual(len(started), 1)


class TestEntrypoint(unittest.TestCase):
    def test_container_never_installs_dev_tools_at_start(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "entrypoint.sh"), encoding="utf-8") as f:
            runs = [line.strip() for line in f if "uv run" in line and not line.lstrip().startswith("#")]
        self.assertEqual(len(runs), 2)  # migrate.py and gunicorn
        for line in runs:
            self.assertIn("uv run --no-dev ", line)
