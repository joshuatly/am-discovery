"""Unit tests for AppleMusicClient in client.py."""

import base64
import contextlib
import json
import os
import tempfile
import time
import unittest
import urllib.error
from unittest.mock import MagicMock, mock_open, patch

import client as client_mod
import config
from client import AppleMusicClient, RateLimitError, album_info_ok


class _ConfigIsolatedMixin:
    """Points config.CONFIG_PATH at a scratch file so discovery-title
    lookups (which now read `discovery_fallback_titles` from config) don't
    depend on the real config.json on disk."""

    def setUp(self):
        self._cfg_fd, self._cfg_path = tempfile.mkstemp(suffix=".json")
        os.close(self._cfg_fd)
        os.unlink(self._cfg_path)
        self._orig_config_path = config.CONFIG_PATH
        config.CONFIG_PATH = self._cfg_path
        super().setUp()

    def tearDown(self):
        config.CONFIG_PATH = self._orig_config_path
        with contextlib.suppress(FileNotFoundError):
            os.unlink(self._cfg_path)
        super().tearDown()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_jwt(exp: int) -> str:
    """Build a minimal JWT-like string with the given expiry timestamp."""
    header = base64.urlsafe_b64encode(b'{"alg":"HS256"}').rstrip(b"=").decode()
    payload_bytes = json.dumps({"exp": exp}).encode()
    payload = base64.urlsafe_b64encode(payload_bytes).rstrip(b"=").decode()
    return f"{header}.{payload}.fakesig"


def _make_client(bearer_token="test-token"):
    """Return an AppleMusicClient with _get_bearer_token and _load_cors_proxy short-circuited."""
    with (
        patch("client._load_cors_proxy", return_value=""),
        patch.object(AppleMusicClient, "_get_bearer_token", return_value=bearer_token),
    ):
        return AppleMusicClient()


ROOM_HTML_TEMPLATE = """
<script type="application/json" id="serialized-server-data">{payload}</script>
"""


def _make_room_payload(sections):
    data = [{"data": {"data": [{"data": {"sections": sections}}]}}]
    return json.dumps(data)


def _make_album_api_response(
    name="Test Album",
    artist="Test Artist",
    release_date="2026-03-01",
    track_count=10,
    adam_id="111222333",
    artwork_url=None,
    genre_names=None,
    audio_traits=None,
    mastered_for_itunes=False,
    tracks=None,
    artists=None,
    upc=None,
    extra_attrs=None,
):
    attrs = {
        "name": name,
        "artistName": artist,
        "releaseDate": release_date,
        "trackCount": track_count,
        "genreNames": genre_names if genre_names is not None else ["Pop"],
        "audioTraits": audio_traits or [],
        "isMasteredForItunes": mastered_for_itunes,
        "editorialNotes": {"standard": "Great album."},
    }
    if upc is not None:
        attrs["upc"] = upc
    if extra_attrs:
        attrs.update(extra_attrs)
    if artwork_url:
        attrs["artwork"] = {"url": artwork_url}

    artist_rel = artists or [{"id": "artist-id-1", "attributes": {"url": "https://music.apple.com/us/artist/test/1"}}]

    # Each track dict is passed through as catalog attributes (so tests can add
    # isrc / releaseDate / hasLyrics …); "id" and "type" go on the resource.
    track_data = [
        {
            "id": t.get("id"),
            "type": t.get("type", "songs"),
            "attributes": {
                "trackNumber": 1,
                "durationInMillis": 200000,
                **{k: v for k, v in t.items() if k not in ("id", "type")},
            },
        }
        for t in (tracks or [])
    ]

    return {
        "data": [
            {
                "id": adam_id,
                "attributes": attrs,
                "relationships": {
                    "artists": {"data": artist_rel},
                    "tracks": {"data": track_data},
                },
            },
        ],
    }


def _make_artist_views_response(albums=None, singles=None, compilations=None, live=None):
    def _item(adam_id, name, artist, url):
        return {"id": adam_id, "attributes": {"name": name, "artistName": artist, "url": url}}

    return {
        "data": [
            {
                "views": {
                    "full-albums": {"data": [_item(*a) for a in (albums or [])]},
                    "compilation-albums": {"data": [_item(*a) for a in (compilations or [])]},
                    "live-albums": {"data": [_item(*a) for a in (live or [])]},
                    "singles": {"data": [_item(*a) for a in (singles or [])]},
                },
            },
        ],
    }


# ---------------------------------------------------------------------------
# _is_jwt_expired
# ---------------------------------------------------------------------------


class TestIsJwtExpired(unittest.TestCase):
    def setUp(self):
        self.client = _make_client()

    def test_valid_token_returns_false(self):
        token = _make_jwt(int(time.time()) + 3600)
        self.assertFalse(self.client._is_jwt_expired(token))

    def test_expired_token_returns_true(self):
        token = _make_jwt(int(time.time()) - 3600)
        self.assertTrue(self.client._is_jwt_expired(token))

    def test_malformed_token_returns_true(self):
        self.assertTrue(self.client._is_jwt_expired("not.a.jwt"))

    def test_empty_string_returns_true(self):
        self.assertTrue(self.client._is_jwt_expired(""))

    def test_missing_exp_field_returns_true(self):
        header = base64.urlsafe_b64encode(b"{}").rstrip(b"=").decode()
        payload = base64.urlsafe_b64encode(b"{}").rstrip(b"=").decode()
        # exp defaults to 0 -> always expired
        self.assertTrue(self.client._is_jwt_expired(f"{header}.{payload}.sig"))


# ---------------------------------------------------------------------------
# _apply_proxy
# ---------------------------------------------------------------------------


class TestApplyProxy(unittest.TestCase):
    def setUp(self):
        self.client = _make_client()

    def test_no_proxy_returns_url_unchanged(self):
        url = "https://music.apple.com/us/browse"
        self.assertEqual(self.client._apply_proxy(url), url)

    def test_proxy_prepends_encoded_url(self):
        self.client._cors_proxy = "https://proxy.example.com/"
        url = "https://music.apple.com/us/browse"
        result = self.client._apply_proxy(url)
        self.assertTrue(result.startswith("https://proxy.example.com/"))
        # The original URL should be percent-encoded in the suffix
        self.assertNotIn("://", result[len("https://proxy.example.com/") :])
        self.assertIn("music.apple.com", result)


# ---------------------------------------------------------------------------
# _web_get
# ---------------------------------------------------------------------------


class TestWebGet(unittest.TestCase):
    def setUp(self):
        self.client = _make_client()

    def _mock_urlopen(self, body: bytes):
        resp = MagicMock()
        resp.read.return_value = body
        resp.__enter__ = lambda s: s
        resp.__exit__ = MagicMock(return_value=False)
        return resp

    @patch("urllib.request.urlopen")
    def test_returns_decoded_response_body(self, mock_urlopen):
        mock_urlopen.return_value = self._mock_urlopen(b"Hello World")
        self.assertEqual(self.client._web_get("https://example.com"), "Hello World")

    @patch("urllib.request.urlopen", side_effect=Exception("network error"))
    def test_returns_none_on_exception(self, _):
        self.assertIsNone(self.client._web_get("https://example.com"))

    @patch("urllib.request.urlopen")
    def test_uses_web_headers_by_default(self, mock_urlopen):
        mock_urlopen.return_value = self._mock_urlopen(b"ok")
        self.client._web_get("https://example.com")
        req = mock_urlopen.call_args[0][0]
        self.assertIn("User-agent", req.headers)

    @patch("urllib.request.urlopen")
    def test_uses_custom_headers_when_provided(self, mock_urlopen):
        mock_urlopen.return_value = self._mock_urlopen(b"ok")
        self.client._web_get("https://example.com", headers={"X-Custom": "yes"})
        req = mock_urlopen.call_args[0][0]
        self.assertIn("X-custom", req.headers)


# ---------------------------------------------------------------------------
# _amp_api_get
# ---------------------------------------------------------------------------


class TestAmpApiGet(unittest.TestCase):
    def setUp(self):
        self.client = _make_client()

    def _mock_urlopen(self, data: dict):
        resp = MagicMock()
        resp.read.return_value = json.dumps(data).encode()
        resp.__enter__ = lambda s: s
        resp.__exit__ = MagicMock(return_value=False)
        return resp

    @patch("urllib.request.urlopen")
    def test_returns_parsed_json(self, mock_urlopen):
        payload = {"data": [{"id": "123"}]}
        mock_urlopen.return_value = self._mock_urlopen(payload)
        result = self.client._amp_api_get("/v1/catalog/us/albums/123")
        self.assertEqual(result, payload)

    @patch("urllib.request.urlopen", side_effect=Exception("network error"))
    def test_returns_empty_dict_on_exception(self, _):
        self.assertEqual(self.client._amp_api_get("/v1/catalog/us/albums/123"), {})

    @patch("urllib.request.urlopen")
    def test_raises_rate_limit_error_on_429(self, mock_urlopen):
        mock_urlopen.side_effect = urllib.error.HTTPError(
            url="https://amp-api.music.apple.com/test", code=429, msg="Too Many Requests", hdrs={}, fp=None
        )
        with self.assertRaises(RateLimitError):
            self.client._amp_api_get("/v1/catalog/us/albums/123")

    @patch("urllib.request.urlopen")
    def test_returns_empty_dict_on_other_http_error(self, mock_urlopen):
        mock_urlopen.side_effect = urllib.error.HTTPError(
            url="https://amp-api.music.apple.com/test", code=503, msg="Service Unavailable", hdrs={}, fp=None
        )
        self.assertEqual(self.client._amp_api_get("/v1/catalog/us/albums/123"), {})

    @patch("urllib.request.urlopen")
    def test_includes_query_params_in_url(self, mock_urlopen):
        mock_urlopen.return_value = self._mock_urlopen({})
        self.client._amp_api_get("/v1/catalog/us/albums/123", {"include": "tracks"})
        req = mock_urlopen.call_args[0][0]
        self.assertIn("include=tracks", req.full_url)


# ---------------------------------------------------------------------------
# _fetch_new_bearer_token
# ---------------------------------------------------------------------------


class TestFetchNewBearerToken(unittest.TestCase):
    def setUp(self):
        self.client = _make_client()

    def test_extracts_token_from_js(self):
        fake_token = _make_jwt(int(time.time()) + 3600)
        html = '<script src="/assets/index-abc.js"></script>'
        js = f'var t="{fake_token}"'

        def side_effect(url, headers=None, timeout=10):
            return html if "browse" in url else js

        with patch.object(self.client, "_web_get", side_effect=side_effect):
            result = self.client._fetch_new_bearer_token()
        self.assertEqual(result, fake_token)

    def test_returns_none_when_html_fetch_fails(self):
        with patch.object(self.client, "_web_get", return_value=None):
            self.assertIsNone(self.client._fetch_new_bearer_token())

    def test_returns_none_when_no_script_tag(self):
        with patch.object(self.client, "_web_get", return_value="<html>no script</html>"):
            self.assertIsNone(self.client._fetch_new_bearer_token())

    def test_returns_none_when_js_has_no_token(self):
        html = '<script src="/assets/index-abc.js"></script>'

        def side_effect(url, headers=None, timeout=10):
            return html if "browse" in url else "var x = 'nothing here';"

        with patch.object(self.client, "_web_get", side_effect=side_effect):
            self.assertIsNone(self.client._fetch_new_bearer_token())

    def test_returns_none_when_js_fetch_fails(self):
        html = '<script src="/assets/index-abc.js"></script>'
        calls = [0]

        def side_effect(url, headers=None, timeout=10):
            calls[0] += 1
            return html if calls[0] == 1 else None

        with patch.object(self.client, "_web_get", side_effect=side_effect):
            self.assertIsNone(self.client._fetch_new_bearer_token())

    def _fetch_with(self, html, js_by_bundle):
        def side_effect(url, headers=None, timeout=10):
            if "browse" in url:
                return html
            for bundle, js in js_by_bundle.items():
                if url.endswith(bundle):
                    return js
            return None

        with patch.object(self.client, "_web_get", side_effect=side_effect):
            return self.client._fetch_new_bearer_token()

    def test_accepts_tilde_bundle_name(self):
        token = _make_jwt(int(time.time()) + 3600)
        html = '<link rel="modulepreload" href="/assets/index~a1b2c3.js">'
        self.assertEqual(self._fetch_with(html, {"index~a1b2c3.js": f'x="{token}"'}), token)

    def test_prefers_modern_bundle_over_legacy(self):
        token = _make_jwt(int(time.time()) + 3600)
        html = '<script src="/assets/index-legacy-old.js"></script><script src="/assets/index-new.js"></script>'
        result = self._fetch_with(html, {"index-new.js": f'x="{token}"', "index-legacy-old.js": "nothing"})
        self.assertEqual(result, token)

    def test_ignores_non_jwt_eyj_strings(self):
        token = _make_jwt(int(time.time()) + 3600)
        html = '<script src="/assets/index-abc.js"></script>'
        js = f'a="eyJub3RhLmp3dA.abc.def";b="{token}"'
        self.assertEqual(self._fetch_with(html, {"index-abc.js": js}), token)

    def test_skips_expired_tokens(self):
        expired = _make_jwt(int(time.time()) - 3600)
        fresh = _make_jwt(int(time.time()) + 3600)
        html = '<script src="/assets/index-abc.js"></script>'
        js = f'a="{expired}";b="{fresh}"'
        self.assertEqual(self._fetch_with(html, {"index-abc.js": js}), fresh)

    def test_returns_none_when_only_expired_tokens(self):
        expired = _make_jwt(int(time.time()) - 3600)
        html = '<script src="/assets/index-abc.js"></script>'
        self.assertIsNone(self._fetch_with(html, {"index-abc.js": f'a="{expired}"'}))


# ---------------------------------------------------------------------------
# _refresh_bearer_token / 401 retry
# ---------------------------------------------------------------------------


class TestBearerTokenRefreshOn401(unittest.TestCase):
    def setUp(self):
        fd, self.token_path = tempfile.mkstemp()
        os.close(fd)
        self.old = _make_jwt(int(time.time()) + 3600)
        self.new = _make_jwt(int(time.time()) + 7200)
        with open(self.token_path, "w") as f:
            f.write(self.old)
        self._patch = patch("client._TOKEN_FILE", self.token_path)
        self._patch.start()
        client_mod.reset_token_refresh()
        client_mod.set_token_failure_handler(None)
        self.client = _make_client(bearer_token=self.old)

    def tearDown(self):
        self._patch.stop()
        client_mod.reset_token_refresh()
        client_mod.set_token_failure_handler(None)
        with contextlib.suppress(FileNotFoundError):
            os.unlink(self.token_path)

    @staticmethod
    def _http_error(code):
        return urllib.error.HTTPError(url="https://amp-api.music.apple.com/x", code=code, msg="", hdrs={}, fp=None)

    @staticmethod
    def _ok(data):
        resp = MagicMock()
        resp.status = 200
        resp.read.return_value = json.dumps(data).encode()
        resp.__enter__ = lambda s: s
        resp.__exit__ = MagicMock(return_value=False)
        return resp

    def test_refresh_replaces_token_file_and_headers(self):
        with patch.object(AppleMusicClient, "_fetch_new_bearer_token", return_value=self.new):
            self.assertTrue(self.client._refresh_bearer_token(self.old))
        self.assertEqual(self.client.bearer_token, self.new)
        self.assertEqual(self.client._amp_headers["Authorization"], f"Bearer {self.new}")
        self.assertEqual(self.client._web_headers["Authorization"], f"Bearer {self.new}")
        with open(self.token_path) as f:
            self.assertEqual(f.read(), self.new)

    def test_refresh_adopts_token_already_refreshed_by_another_thread(self):
        with open(self.token_path, "w") as f:
            f.write(self.new)
        with patch.object(AppleMusicClient, "_fetch_new_bearer_token") as fetch:
            self.assertTrue(self.client._refresh_bearer_token(self.old))
        fetch.assert_not_called()
        self.assertEqual(self.client.bearer_token, self.new)

    def test_refresh_fails_when_fetch_returns_same_token(self):
        with patch.object(AppleMusicClient, "_fetch_new_bearer_token", return_value=self.old):
            self.assertFalse(self.client._refresh_bearer_token(self.old))

    def test_refresh_fails_when_fetch_returns_none(self):
        with patch.object(AppleMusicClient, "_fetch_new_bearer_token", return_value=None):
            self.assertFalse(self.client._refresh_bearer_token(self.old))
        self.assertFalse(os.path.exists(self.token_path))

    @patch("urllib.request.urlopen")
    def test_amp_api_get_retries_once_after_401(self, mock_urlopen):
        mock_urlopen.side_effect = [self._http_error(401), self._ok({"data": [1]})]
        with patch.object(AppleMusicClient, "_fetch_new_bearer_token", return_value=self.new):
            self.assertEqual(self.client._amp_api_get("/v1/catalog/us/albums/1"), {"data": [1]})
        retry_req = mock_urlopen.call_args_list[1][0][0]
        self.assertEqual(retry_req.get_header("Authorization"), f"Bearer {self.new}")

    @patch("urllib.request.urlopen")
    def test_amp_api_get_does_not_loop_on_repeated_401(self, mock_urlopen):
        mock_urlopen.side_effect = [self._http_error(401), self._http_error(401)]
        with patch.object(AppleMusicClient, "_fetch_new_bearer_token", return_value=self.new):
            self.assertEqual(self.client._amp_api_get("/v1/catalog/us/albums/1"), {})
        self.assertEqual(mock_urlopen.call_count, 2)

    @patch("urllib.request.urlopen")
    def test_amp_api_get_no_retry_when_refresh_fails(self, mock_urlopen):
        mock_urlopen.side_effect = [self._http_error(401)]
        with patch.object(AppleMusicClient, "_fetch_new_bearer_token", return_value=None):
            self.assertEqual(self.client._amp_api_get("/v1/catalog/us/albums/1"), {})
        self.assertEqual(mock_urlopen.call_count, 1)

    @patch("urllib.request.urlopen")
    def test_catalog_get_raw_retries_once_after_401(self, mock_urlopen):
        mock_urlopen.side_effect = [self._http_error(401), self._ok({"ok": True})]
        with patch.object(AppleMusicClient, "_fetch_new_bearer_token", return_value=self.new):
            self.assertEqual(self.client.catalog_get_raw("/v1/catalog/us/albums/1"), (200, {"ok": True}))

    # -- circuit breaker --------------------------------------------------

    def test_failed_refresh_trips_breaker_and_notifies_once(self):
        handler = MagicMock()
        client_mod.set_token_failure_handler(handler)
        with patch.object(AppleMusicClient, "_fetch_new_bearer_token", return_value=None) as fetch:
            self.assertFalse(self.client._refresh_bearer_token(self.old))
            self.assertFalse(self.client._refresh_bearer_token(self.old))
            self.assertFalse(self.client._refresh_bearer_token(self.old))
        self.assertEqual(fetch.call_count, 1)
        handler.assert_called_once()
        self.assertTrue(client_mod.token_refresh_status()["disabled"])
        self.assertIn("401", client_mod.token_refresh_status()["reason"])

    @patch("urllib.request.urlopen")
    def test_tripped_breaker_skips_refresh_on_401(self, mock_urlopen):
        with patch.object(AppleMusicClient, "_fetch_new_bearer_token", return_value=None):
            self.client._refresh_bearer_token(self.old)
        mock_urlopen.side_effect = [self._http_error(401)]
        with patch.object(AppleMusicClient, "_fetch_new_bearer_token") as fetch:
            self.assertEqual(self.client._amp_api_get("/v1/catalog/us/albums/1"), {})
        fetch.assert_not_called()
        self.assertEqual(mock_urlopen.call_count, 1)

    def test_repeated_rejected_new_tokens_trip_breaker(self):
        handler = MagicMock()
        client_mod.set_token_failure_handler(handler)
        tokens = [_make_jwt(int(time.time()) + 10000 + i) for i in range(10)]
        rejected = self.old
        with patch.object(AppleMusicClient, "_fetch_new_bearer_token", side_effect=tokens) as fetch:
            for _ in range(client_mod._MAX_CONSECUTIVE_REFRESHES):
                self.assertTrue(self.client._refresh_bearer_token(rejected))
                rejected = self.client.bearer_token
            self.assertFalse(self.client._refresh_bearer_token(rejected))
        self.assertEqual(fetch.call_count, client_mod._MAX_CONSECUTIVE_REFRESHES)
        handler.assert_called_once()
        self.assertIn("after", client_mod.token_refresh_status()["reason"])

    @patch("urllib.request.urlopen")
    def test_successful_request_resets_consecutive_refresh_count(self, mock_urlopen):
        tokens = [_make_jwt(int(time.time()) + 10000 + i) for i in range(10)]
        mock_urlopen.side_effect = lambda *a, **k: self._ok({})
        rejected = self.old
        with patch.object(AppleMusicClient, "_fetch_new_bearer_token", side_effect=tokens):
            for _ in range(client_mod._MAX_CONSECUTIVE_REFRESHES + 2):
                self.assertTrue(self.client._refresh_bearer_token(rejected))
                rejected = self.client.bearer_token
                self.client._amp_api_get("/v1/ok")
        self.assertFalse(client_mod.token_refresh_status()["disabled"])

    def test_reset_rearms_breaker(self):
        with patch.object(AppleMusicClient, "_fetch_new_bearer_token", return_value=None):
            self.client._refresh_bearer_token(self.old)
        client_mod.reset_token_refresh()
        with patch.object(AppleMusicClient, "_fetch_new_bearer_token", return_value=self.new):
            self.assertTrue(self.client._refresh_bearer_token(self.old))

    def test_handler_exception_does_not_propagate(self):
        client_mod.set_token_failure_handler(MagicMock(side_effect=RuntimeError("boom")))
        with patch.object(AppleMusicClient, "_fetch_new_bearer_token", return_value=None):
            self.assertFalse(self.client._refresh_bearer_token(self.old))

    # -- startup refresh --------------------------------------------------

    def test_startup_refresh_replaces_unexpired_cached_token(self):
        with (
            patch("client._load_cors_proxy", return_value=""),
            patch.object(AppleMusicClient, "_fetch_new_bearer_token", return_value=self.new),
        ):
            self.assertTrue(AppleMusicClient.refresh_token_on_startup())
        with open(self.token_path) as f:
            self.assertEqual(f.read(), self.new)

    def test_startup_refresh_failure_keeps_cached_token(self):
        with (
            patch("client._load_cors_proxy", return_value=""),
            patch.object(AppleMusicClient, "_fetch_new_bearer_token", return_value=None),
        ):
            self.assertFalse(AppleMusicClient.refresh_token_on_startup())
        with open(self.token_path) as f:
            self.assertEqual(f.read(), self.old)

    def test_startup_refresh_rearms_breaker(self):
        with patch.object(AppleMusicClient, "_fetch_new_bearer_token", return_value=None):
            self.client._refresh_bearer_token(self.old)
        with (
            patch("client._load_cors_proxy", return_value=""),
            patch.object(AppleMusicClient, "_fetch_new_bearer_token", return_value=None),
        ):
            AppleMusicClient.refresh_token_on_startup()
        self.assertFalse(client_mod.token_refresh_status()["disabled"])


# ---------------------------------------------------------------------------
# _get_bearer_token
# ---------------------------------------------------------------------------


class TestGetBearerToken(unittest.TestCase):
    def _uncached_client(self):
        """Instantiate without running __init__ (bypasses all side effects)."""
        return AppleMusicClient.__new__(AppleMusicClient)

    def test_returns_cached_valid_token(self):
        client = self._uncached_client()
        token = _make_jwt(int(time.time()) + 3600)
        with (
            patch("os.path.exists", return_value=True),
            patch("builtins.open", mock_open(read_data=token)),
        ):
            self.assertEqual(client._get_bearer_token(), token)

    def test_fetches_new_token_when_cache_expired(self):
        client = self._uncached_client()
        expired = _make_jwt(int(time.time()) - 3600)
        fresh = "eyJhbGciOiJFUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJuZXcifQ.newsig"
        with (
            patch("os.path.exists", return_value=True),
            patch("builtins.open", mock_open(read_data=expired)),
            patch.object(AppleMusicClient, "_fetch_new_bearer_token", return_value=fresh),
        ):
            self.assertEqual(client._get_bearer_token(), fresh)

    def test_fetches_new_token_when_no_cache_file(self):
        client = self._uncached_client()
        fresh = "brandnewtoken"
        with (
            patch("os.path.exists", return_value=False),
            patch("builtins.open", mock_open()),
            patch.object(AppleMusicClient, "_fetch_new_bearer_token", return_value=fresh),
        ):
            self.assertEqual(client._get_bearer_token(), fresh)

    def test_returns_none_when_fetch_fails(self):
        client = self._uncached_client()
        with (
            patch("os.path.exists", return_value=False),
            patch.object(AppleMusicClient, "_fetch_new_bearer_token", return_value=None),
        ):
            self.assertIsNone(client._get_bearer_token())


# ---------------------------------------------------------------------------
# get_album_full_info
# ---------------------------------------------------------------------------


class TestAlbumInfoOk(unittest.TestCase):
    def test_true_when_title_present(self):
        self.assertTrue(album_info_ok({"title": "Album"}))

    def test_false_for_failed_lookup_skeleton(self):
        client = _make_client()
        with patch.object(client, "_amp_api_get", return_value={}):
            info = client.get_album_full_info("https://music.apple.com/jp/album/x/123")
        self.assertFalse(album_info_ok(info))


class TestGetAlbumFullInfo(unittest.TestCase):
    def setUp(self):
        self.client = _make_client()

    def test_returns_empty_result_for_invalid_url(self):
        result = self.client.get_album_full_info("https://example.com/not-apple-music")
        self.assertIsNone(result["title"])
        self.assertEqual(result["tracks"], [])

    def test_extracts_basic_fields(self):
        api_data = _make_album_api_response()
        with patch.object(self.client, "_amp_api_get", return_value=api_data):
            result = self.client.get_album_full_info("https://music.apple.com/us/album/test/111222333")
        self.assertEqual(result["title"], "Test Album")
        self.assertEqual(result["artist"], "Test Artist")
        self.assertEqual(result["release_date"], "2026-03-01")
        self.assertEqual(result["track_count"], 10)
        self.assertEqual(result["genre"], "Pop")
        self.assertEqual(result["description"], "Great album.")

    def test_formats_artwork_url(self):
        raw = "https://is1-ssl.mzstatic.com/image/thumb/Music116/{w}x{h}bb.jpg"
        api_data = _make_album_api_response(artwork_url=raw)
        with patch.object(self.client, "_amp_api_get", return_value=api_data):
            result = self.client.get_album_full_info("https://music.apple.com/us/album/test/111222333")
        self.assertIn("500x500bb.jpg", result["artwork_url"])
        self.assertNotIn("{w}", result["artwork_url"])

    def test_extracts_tracks(self):
        tracks = [
            {"name": "Track 1", "trackNumber": 1, "durationInMillis": 180000},
            {"name": "Track 2", "trackNumber": 2, "durationInMillis": 240000},
        ]
        api_data = _make_album_api_response(tracks=tracks)
        with patch.object(self.client, "_amp_api_get", return_value=api_data):
            result = self.client.get_album_full_info("https://music.apple.com/us/album/test/111222333")
        self.assertEqual(len(result["tracks"]), 2)
        self.assertEqual(result["tracks"][0]["title"], "Track 1")
        self.assertEqual(result["tracks"][1]["track_number"], 2)
        self.assertEqual(result["tracks"][0]["duration_ms"], 180000)

    def test_extracts_extended_track_info(self):
        tracks = [
            {
                "id": "t1",
                "name": "Lead Single",
                "trackNumber": 1,
                "discNumber": 1,
                "releaseDate": "2025-11-01",
                "isrc": "USABC2500001",
                "artistName": "Test Artist feat. Guest",
                "composerName": "Writer A & Writer B",
                "genreNames": ["Pop", "Music"],
                "audioLocale": "ja",
                "contentRating": "explicit",
                "hasLyrics": True,
                "hasTimeSyncedLyrics": True,
                "audioTraits": ["lossless", "atmos"],
            },
            {"id": "t2", "name": "Album Track", "trackNumber": 2},
        ]
        api_data = _make_album_api_response(tracks=tracks)
        with patch.object(self.client, "_amp_api_get", return_value=api_data):
            result = self.client.get_album_full_info("https://music.apple.com/jp/album/test/111222333")
        t1, t2 = result["tracks"]
        self.assertEqual(t1["id"], "t1")
        self.assertEqual(t1["disc_number"], 1)
        self.assertEqual(t1["release_date"], "2025-11-01")
        self.assertEqual(t1["isrc"], "USABC2500001")
        self.assertEqual(t1["artist"], "Test Artist feat. Guest")
        self.assertEqual(t1["composer"], "Writer A & Writer B")
        self.assertEqual(t1["genres"], ["Pop", "Music"])
        self.assertEqual(t1["audio_locale"], "ja")
        self.assertEqual(t1["content_rating"], "explicit")
        self.assertTrue(t1["has_lyrics"])
        self.assertTrue(t1["has_synced_lyrics"])
        self.assertEqual(t1["audio_formats"], ["lossless", "atmos"])
        # Missing attributes normalize to None / False / [] rather than raising
        self.assertIsNone(t2["release_date"])
        self.assertIsNone(t2["isrc"])
        self.assertFalse(t2["has_lyrics"])
        self.assertFalse(t2["has_synced_lyrics"])
        self.assertEqual(t2["genres"], [])
        self.assertIsNone(t2["audio_formats"])

    def test_extracts_extended_album_info(self):
        api_data = _make_album_api_response(
            extra_attrs={
                "recordLabel": "Test Records",
                "copyright": "℗ 2026 Test Records",
                "contentRating": "explicit",
                "isComplete": False,
                "isCompilation": True,
                "isSingle": False,
            }
        )
        with patch.object(self.client, "_amp_api_get", return_value=api_data):
            result = self.client.get_album_full_info("https://music.apple.com/jp/album/test/111222333")
        self.assertEqual(result["source"], "apple_music")
        self.assertEqual(result["storefront"], "jp")
        self.assertEqual(result["record_label"], "Test Records")
        self.assertEqual(result["copyright"], "℗ 2026 Test Records")
        self.assertEqual(result["content_rating"], "explicit")
        self.assertIs(result["is_complete"], False)
        self.assertIs(result["is_compilation"], True)
        self.assertIs(result["is_single"], False)

    def test_extended_album_info_none_when_absent(self):
        with patch.object(self.client, "_amp_api_get", return_value=_make_album_api_response()):
            result = self.client.get_album_full_info("https://music.apple.com/us/album/test/111222333")
        for key in ("record_label", "copyright", "content_rating", "is_complete", "is_compilation", "is_single"):
            self.assertIsNone(result[key], key)

    def test_counts_music_videos_and_skips_untitled_tracks(self):
        tracks = [
            {"name": "Song", "trackNumber": 1},
            {"name": "Song (MV)", "trackNumber": 2, "type": "music-videos"},
            {"name": None, "trackNumber": 3},
        ]
        api_data = _make_album_api_response(tracks=tracks)
        with patch.object(self.client, "_amp_api_get", return_value=api_data):
            result = self.client.get_album_full_info("https://music.apple.com/us/album/test/111222333")
        self.assertEqual(len(result["tracks"]), 2)
        self.assertEqual(result["music_video_count"], 1)
        self.assertTrue(result["tracks"][1]["is_music_video"])

    def test_audio_formats_include_lossless_and_mastered(self):
        api_data = _make_album_api_response(audio_traits=["lossless"], mastered_for_itunes=True)
        with patch.object(self.client, "_amp_api_get", return_value=api_data):
            result = self.client.get_album_full_info("https://music.apple.com/us/album/test/111222333")
        self.assertIn("lossless", result["audio_formats"])
        self.assertIn("adm", result["audio_formats"])

    def test_audio_formats_none_when_empty_and_not_mastered(self):
        api_data = _make_album_api_response(audio_traits=[], mastered_for_itunes=False)
        with patch.object(self.client, "_amp_api_get", return_value=api_data):
            result = self.client.get_album_full_info("https://music.apple.com/us/album/test/111222333")
        self.assertIsNone(result["audio_formats"])

    def test_extracts_artist_id_and_url(self):
        api_data = _make_album_api_response()
        with patch.object(self.client, "_amp_api_get", return_value=api_data):
            result = self.client.get_album_full_info("https://music.apple.com/us/album/test/111222333")
        self.assertEqual(result["artist_id"], "artist-id-1")
        self.assertIsNotNone(result["artist_url"])

    def test_returns_empty_result_on_api_failure(self):
        with patch.object(self.client, "_amp_api_get", return_value={}):
            result = self.client.get_album_full_info("https://music.apple.com/us/album/test/111222333")
        self.assertIsNone(result["title"])
        self.assertEqual(result["tracks"], [])

    def test_accepts_url_without_slug(self):
        """URL format: /us/album/111222333 (no slug before ID)."""
        api_data = _make_album_api_response()
        with patch.object(self.client, "_amp_api_get", return_value=api_data) as mock_api:
            self.client.get_album_full_info("https://music.apple.com/us/album/111222333")
        mock_api.assert_called_once()
        path = mock_api.call_args[0][0]
        self.assertIn("111222333", path)

    def test_extracts_upc(self):
        api_data = _make_album_api_response(upc="00602445790494")
        with patch.object(self.client, "_amp_api_get", return_value=api_data):
            result = self.client.get_album_full_info("https://music.apple.com/us/album/test/111222333")
        self.assertEqual(result["upc"], "00602445790494")

    def test_upc_none_when_not_present(self):
        api_data = _make_album_api_response()
        with patch.object(self.client, "_amp_api_get", return_value=api_data):
            result = self.client.get_album_full_info("https://music.apple.com/us/album/test/111222333")
        self.assertIsNone(result["upc"])


# ---------------------------------------------------------------------------
# get_room_new_releases
# ---------------------------------------------------------------------------


class TestGetRoomNewReleases(_ConfigIsolatedMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.client = _make_client()

    @patch.object(AppleMusicClient, "_web_get")
    def test_extracts_releases_from_new_section(self, mock_web_get):
        sections = [
            {
                "header": "New Releases",
                "items": [
                    {
                        "item": {
                            "attributes": {
                                "title": "Test Album",
                                "artistName": "Test Artist",
                                "url": "https://music.apple.com/us/album/test/123456789",
                            },
                        },
                    },
                ],
            },
        ]
        mock_web_get.return_value = ROOM_HTML_TEMPLATE.format(payload=_make_room_payload(sections))

        releases = self.client.get_room_new_releases("https://example.com", "us")

        self.assertEqual(len(releases), 1)
        self.assertEqual(releases[0]["title"], "Test Album")
        self.assertEqual(releases[0]["storeAdamID"], "123456789")
        self.assertEqual(releases[0]["storefronts"], ["us"])

    @patch.object(AppleMusicClient, "_web_get")
    def test_ignores_non_new_release_sections(self, mock_web_get):
        sections = [
            {
                "header": "Featured Playlists",
                "items": [
                    {
                        "item": {
                            "attributes": {
                                "title": "Chill Hits",
                                "artistName": "Various",
                                "url": "https://music.apple.com/us/playlist/test/999",
                            },
                        },
                    },
                ],
            },
        ]
        mock_web_get.return_value = ROOM_HTML_TEMPLATE.format(payload=_make_room_payload(sections))

        self.assertEqual(self.client.get_room_new_releases("https://example.com", "us"), [])

    @patch.object(AppleMusicClient, "_web_get")
    def test_returns_empty_when_no_script_tag(self, mock_web_get):
        mock_web_get.return_value = "<html>no data</html>"
        self.assertEqual(self.client.get_room_new_releases("https://example.com", "us"), [])

    @patch.object(AppleMusicClient, "_web_get")
    def test_returns_empty_when_web_get_fails(self, mock_web_get):
        mock_web_get.return_value = None
        self.assertEqual(self.client.get_room_new_releases("https://example.com", "us"), [])

    @patch.object(AppleMusicClient, "_web_get")
    def test_matches_section_via_per_storefront_name(self, mock_web_get):
        cfg = config.load_config()
        cfg["discovery_names"]["cn"] = "本周新发行"
        config.save_config(cfg)

        sections = [
            {
                "header": {"item": {"titleLink": {"title": "本周新发行"}}},
                "items": [
                    {
                        "item": {
                            "attributes": {
                                "title": "专辑",
                                "artistName": "歌手",
                                "url": "https://music.apple.com/cn/album/x/555",
                            },
                        },
                    },
                ],
            },
        ]
        mock_web_get.return_value = ROOM_HTML_TEMPLATE.format(payload=_make_room_payload(sections))

        releases = self.client.get_room_new_releases("https://example.com", "cn")
        self.assertEqual([r["storeAdamID"] for r in releases], ["555"])

    @patch.object(AppleMusicClient, "_web_get")
    def test_matches_section_via_configured_fallback_title(self, mock_web_get):
        # Simulates fixing a broken match from the Settings page: a section
        # titled in a way the default fallback list doesn't cover.
        cfg = config.load_config()
        cfg["discovery_fallback_titles"] = ["custom new drops"]
        config.save_config(cfg)

        sections = [
            {
                "header": "Custom New Drops",
                "items": [
                    {
                        "item": {
                            "attributes": {
                                "title": "Test Album",
                                "artistName": "Test Artist",
                                "url": "https://music.apple.com/us/album/test/123456789",
                            },
                        },
                    },
                ],
            },
        ]
        mock_web_get.return_value = ROOM_HTML_TEMPLATE.format(payload=_make_room_payload(sections))

        releases = self.client.get_room_new_releases("https://example.com", "us")
        self.assertEqual(len(releases), 1)
        self.assertEqual(releases[0]["title"], "Test Album")


class TestLoadCorsProxy(_ConfigIsolatedMixin, unittest.TestCase):
    def test_reads_the_config_and_tolerates_a_missing_or_broken_one(self):
        cases = {'{"cors_proxy": "https://p/?u="}': "https://p/?u=", '{"cors_proxy": null}': "", "{}": "", "{oops": ""}
        self.assertEqual(client_mod._load_cors_proxy(), "")  # no config.json yet
        for text, expected in cases.items():
            with self.subTest(config=text):
                with open(config.CONFIG_PATH, "w") as f:
                    f.write(text)
                self.assertEqual(client_mod._load_cors_proxy(), expected)


class TestRoomPageShapes(_ConfigIsolatedMixin, unittest.TestCase):
    """The page's embedded JSON and its album tiles both come in several shapes."""

    LINK_TILE = {
        "titleLinks": [{"title": "Linked"}],
        "subtitleLinks": [{"title": "Artist"}],
        "contentDescriptor": {"url": "https://a/album/x/777", "identifiers": {"storeAdamID": "777"}},
    }

    def setUp(self):
        super().setUp()
        self.client = _make_client()

    def _read(self, payload):
        """Return (get_room_new_releases, discover_room_url) results for one page payload."""
        page = ROOM_HTML_TEMPLATE.format(payload=json.dumps(payload))
        with patch.object(self.client, "_web_get", return_value=page):
            return self.client.get_room_new_releases("https://x", "us"), self.client.discover_room_url("us")

    def test_both_payload_shapes_are_read_the_same(self):
        sections = [
            {
                "header": {"item": {"titleLink": {"title": "New Releases", "url": "/us/room/1"}}},
                "items": [self.LINK_TILE],
            }
        ]
        as_dict = {"data": [{"data": {"sections": sections}}]}
        release = {
            "storeAdamID": "777",
            "title": "Linked",
            "artist": "Artist",
            "url": "https://a/album/x/777",
            "storefronts": ["us"],
        }
        for payload in (as_dict, [{"data": as_dict}]):
            with self.subTest(payload=type(payload).__name__):
                self.assertEqual(self._read(payload), ([release], "https://music.apple.com/us/room/1"))

    def test_unexpected_payloads_give_nothing(self):
        for payload in ([], [{}], {}, {"data": []}, {"data": [{"data": {}}]}, "text", None):
            with self.subTest(payload=payload):
                self.assertEqual(self._read(payload), ([], None))

    def test_tile_shapes(self):
        tiles = [
            {"item": self.LINK_TILE},
            # no ID given: taken from the URL, else from the tile's own id
            {"attributes": {"name": "Named", "url": "https://a/album/888?l=ja"}},
            {"attributes": {"title": "From id", "url": "https://a/album/none"}, "id": "row - 999"},
            # skipped: empty, no title, no URL, no ID
            {"item": {}},
            {"contentDescriptor": {"url": "https://a/album/1"}},
            {"titleLinks": [{"title": "No URL"}]},
            {"attributes": {"title": "No ID", "url": "https://a/album/none"}},
        ]
        sections = [
            {"header": "Something else", "items": [self.LINK_TILE]},
            {"header": "New Releases", "items": tiles},
            {"header": "New Releases again", "items": [self.LINK_TILE]},  # only the first match is read
        ]
        releases, _ = self._read([{"data": {"data": [{"data": {"sections": sections}}]}}])
        self.assertEqual(
            [(r["storeAdamID"], r["title"], r["artist"]) for r in releases],
            [("777", "Linked", "Artist"), ("888", "Named", None), ("999", "From id", None)],
        )


# ---------------------------------------------------------------------------
# get_artist_all_releases
# ---------------------------------------------------------------------------

_ARTIST_URL = "https://music.apple.com/us/artist/test-artist/12345"


class TestGetArtistAllReleases(unittest.TestCase):
    def setUp(self):
        self.client = _make_client()

    def test_returns_empty_for_invalid_url(self):
        releases, artist_info = self.client.get_artist_all_releases("https://example.com/not-an-artist", "us")
        self.assertEqual(releases, [])

    def test_extracts_albums_and_singles(self):
        api_data = _make_artist_views_response(
            albums=[("111", "Album One", "Artist A", "https://music.apple.com/us/album/one/111")],
            singles=[("222", "Single One", "Artist A", "https://music.apple.com/us/album/s1/222")],
        )
        with patch.object(self.client, "_amp_api_get", return_value=api_data):
            releases, artist_info = self.client.get_artist_all_releases(_ARTIST_URL, "us")
        self.assertEqual(len(releases), 2)
        titles = {r["title"] for r in releases}
        self.assertIn("Album One", titles)
        self.assertIn("Single One", titles)

    def test_assigns_correct_release_types(self):
        api_data = _make_artist_views_response(
            albums=[("111", "Album One", "Artist", "https://music.apple.com/us/album/one/111")],
            singles=[("222", "Single One", "Artist", "https://music.apple.com/us/album/s1/222")],
        )
        with patch.object(self.client, "_amp_api_get", return_value=api_data):
            releases, artist_info = self.client.get_artist_all_releases(_ARTIST_URL, "us")
        by_id = {r["storeAdamID"]: r for r in releases}
        self.assertEqual(by_id["111"]["release_type"], "main-albums")
        self.assertEqual(by_id["222"]["release_type"], "singles-eps")

    def test_deduplicates_across_views(self):
        dup_item = {
            "id": "111",
            "attributes": {"name": "Dup Album", "artistName": "Artist", "url": "..."},
        }
        api_data = {
            "data": [
                {
                    "views": {
                        "full-albums": {"data": [dup_item]},
                        "compilation-albums": {"data": [dup_item]},
                        "live-albums": {"data": []},
                        "singles": {"data": []},
                    },
                },
            ],
        }
        with patch.object(self.client, "_amp_api_get", return_value=api_data):
            releases, artist_info = self.client.get_artist_all_releases(_ARTIST_URL, "us")
        ids = [r["storeAdamID"] for r in releases]
        self.assertEqual(len(ids), len(set(ids)))

    def test_returns_empty_on_api_failure(self):
        with patch.object(self.client, "_amp_api_get", return_value={}):
            releases, artist_info = self.client.get_artist_all_releases(_ARTIST_URL, "us")
            self.assertEqual(releases, [])

    def test_extracts_born_or_formed_origin_bio(self):
        api_data = {
            "data": [
                {
                    "attributes": {
                        "name": "The Pale White",
                        "genreNames": ["Alternative"],
                        "bornOrFormed": "Formed 2016",
                        "origin": "Newcastle, England",
                        "artistBio": "British rock band.",
                        "isGroup": True,
                    },
                    "views": {
                        "full-albums": {"data": []},
                        "compilation-albums": {"data": []},
                        "live-albums": {"data": []},
                        "singles": {"data": []},
                    },
                }
            ]
        }
        with patch.object(self.client, "_amp_api_get", return_value=api_data):
            _, artist_info = self.client.get_artist_all_releases(_ARTIST_URL, "us")
        self.assertEqual(artist_info["born_or_formed"], "Formed 2016")
        self.assertEqual(artist_info["origin"], "Newcastle, England")
        self.assertEqual(artist_info["artist_bio"], "British rock band.")
        self.assertTrue(artist_info["is_group"])

    def test_extracts_is_group_false_for_solo_artist(self):
        api_data = {
            "data": [
                {
                    "attributes": {
                        "name": "Eason Chan",
                        "genreNames": ["Cantopop"],
                        "bornOrFormed": "1974年7月27日",
                        "origin": "Hong Kong",
                        "isGroup": False,
                    },
                    "views": {
                        "full-albums": {"data": []},
                        "compilation-albums": {"data": []},
                        "live-albums": {"data": []},
                        "singles": {"data": []},
                    },
                }
            ]
        }
        with patch.object(self.client, "_amp_api_get", return_value=api_data):
            _, artist_info = self.client.get_artist_all_releases(_ARTIST_URL, "us")
        self.assertFalse(artist_info["is_group"])

    def test_born_or_formed_origin_bio_absent(self):
        api_data = _make_artist_views_response()
        with patch.object(self.client, "_amp_api_get", return_value=api_data):
            _, artist_info = self.client.get_artist_all_releases(_ARTIST_URL, "us")
        self.assertIsNone(artist_info["born_or_formed"])
        self.assertIsNone(artist_info["origin"])
        self.assertIsNone(artist_info["artist_bio"])
        self.assertIsNone(artist_info["is_group"])

    def test_extend_param_sent(self):
        calls = []

        def capture(path, params):
            calls.append(params)
            return {}

        with patch.object(self.client, "_amp_api_get", side_effect=capture):
            self.client.get_artist_all_releases(_ARTIST_URL, "us")
        self.assertIn("extend", calls[0])
        self.assertIn("bornOrFormed", calls[0]["extend"])
        self.assertIn("origin", calls[0]["extend"])
        self.assertIn("artistBio", calls[0]["extend"])


# ---------------------------------------------------------------------------
# check_storefront_availability
# ---------------------------------------------------------------------------


class TestCheckStorefrontAvailability(unittest.TestCase):
    def setUp(self):
        self.client = _make_client()

    def test_all_available(self):
        with patch.object(self.client, "_web_get", return_value="some html"):
            result = self.client.check_storefront_availability("123", ["us", "jp"])
        self.assertCountEqual(result["available"], ["us", "jp"])
        self.assertEqual(result["unavailable"], [])

    def test_some_unavailable(self):
        def side_effect(url, headers=None, timeout=10):
            return None if "/jp/" in url else "some html"

        with patch.object(self.client, "_web_get", side_effect=side_effect):
            result = self.client.check_storefront_availability("123", ["us", "jp"])
        self.assertIn("us", result["available"])
        self.assertIn("jp", result["unavailable"])

    def test_all_unavailable(self):
        with patch.object(self.client, "_web_get", return_value=None):
            result = self.client.check_storefront_availability("123", ["us", "jp", "gb"])
        self.assertEqual(result["available"], [])
        self.assertCountEqual(result["unavailable"], ["us", "jp", "gb"])

    def test_empty_storefronts_list(self):
        result = self.client.check_storefront_availability("123", [])
        self.assertEqual(result["available"], [])
        self.assertEqual(result["unavailable"], [])


class TestArtistViewPagination(unittest.TestCase):
    def setUp(self):
        self.client = _make_client()

    @staticmethod
    def _album(adam_id, name="Album"):
        return {"id": adam_id, "attributes": {"name": name, "artistName": "Artist", "url": f"https://u/{adam_id}"}}

    def test_follows_each_views_next_link(self):
        """Every view is paged on its own; duplicates and untitled items are dropped."""
        first = {
            "data": [
                {
                    "attributes": {"name": "Artist"},
                    "views": {
                        "full-albums": {"data": [self._album("1")], "next": "/v1/x/view/full-albums?offset=100&l=en"},
                        "singles": {"data": [self._album("4")], "next": "/v1/x/view/singles"},
                    },
                }
            ]
        }
        pages = [
            first,
            {"data": [self._album("2"), self._album("1")], "next": "/v1/x/view/full-albums?offset=200"},
            {"data": [self._album("3"), self._album("5", name=None)]},
            {},  # a failed page ends that view only
        ]
        with patch.object(self.client, "_amp_api_get", side_effect=pages) as get:
            releases, _ = self.client.get_artist_all_releases(_ARTIST_URL, "jp")
        self.assertEqual(
            [(r["storeAdamID"], r["release_type"]) for r in releases],
            [("1", "main-albums"), ("2", "main-albums"), ("3", "main-albums"), ("4", "singles-eps")],
        )
        self.assertEqual(
            releases[1],
            {
                "storeAdamID": "2",
                "title": "Album",
                "artist": "Artist",
                "url": "https://u/2",
                "storefronts": ["jp"],
                "release_type": "main-albums",
            },
        )
        self.assertEqual(
            [c.args for c in get.call_args_list[1:]],
            [
                ("/v1/x/view/full-albums", {"limit": "100", "offset": "100"}),
                ("/v1/x/view/full-albums", {"limit": "100", "offset": "200"}),
                ("/v1/x/view/singles", {"limit": "100"}),
            ],
        )


# ---------------------------------------------------------------------------
# get_similar_artists / get_you_might_also_like
# ---------------------------------------------------------------------------


class TestCatalogViews(unittest.TestCase):
    def setUp(self):
        self.client = _make_client()

    def _view(self, name, items):
        return {"data": [{"views": {name: {"data": items}}}]}

    def test_similar_artists(self):
        items = [
            {
                "id": "9",
                "attributes": {
                    "name": "Similar",
                    "url": "https://a/9",
                    "artwork": {"url": "https://img/{w}x{h}bb.webp"},
                    "genreNames": ["J-Pop", "Music"],
                    "bornOrFormed": "2015",
                    "origin": "Tokyo",
                    "artistBio": "Bio",
                    "isGroup": True,
                },
            },
            {"id": "10", "attributes": {"name": "Bare"}},
            {"id": "11", "attributes": {"name": "Over the limit"}},
        ]
        with patch.object(self.client, "_amp_api_get", return_value=self._view("similar-artists", items)) as get:
            result = self.client.get_similar_artists("1", storefront="jp", limit=2)
        self.assertEqual(get.call_args.args[0], "/v1/catalog/jp/artists/1")
        details = {
            "genre": "J-Pop",
            "born_or_formed": "2015",
            "origin": "Tokyo",
            "artist_bio": "Bio",
            "is_group": True,
        }
        self.assertEqual(
            result,
            [
                {
                    "id": "9",
                    "name": "Similar",
                    "url": "https://a/9",
                    "artwork_url": "https://img/300x300bb.jpg",
                    **details,
                },
                {"id": "10", "name": "Bare", "url": None, "artwork_url": None, **dict.fromkeys(details)},
            ],
        )

    def test_you_might_also_like(self):
        items = [
            {
                "id": "5",
                "attributes": {
                    "name": "Album",
                    "artistName": "A & B",
                    "releaseDate": "2024-01-01",
                    "url": "https://al/5",
                    "artwork": {"url": "https://img/{w}x{h}bb.jpg"},
                },
                "relationships": {
                    "artists": {"data": [{"id": "1", "attributes": {"name": "A", "url": "https://a/1"}}, {"id": "2"}]}
                },
            },
            {"id": "6", "attributes": {"name": "No relationship", "artistName": "Solo"}},
        ]
        with patch.object(self.client, "_amp_api_get", return_value=self._view("you-might-also-like", items)):
            first, second = self.client.get_you_might_also_like("1", storefront="us")
        self.assertEqual(
            first,
            {
                "store_adam_id": "5",
                "title": "Album",
                "artist": "A & B",
                "artists": [{"id": "1", "name": "A", "url": "https://a/1"}, {"id": "2", "name": None, "url": None}],
                "artwork_url": "https://img/500x500bb.jpg",
                "release_date": "2024-01-01",
                "url": "https://al/5",
                "storefronts": ["us"],
                "watched": False,
            },
        )
        self.assertEqual(second["artists"], [{"name": "Solo", "url": None}])
        self.assertIsNone(second["artwork_url"])

    def test_failed_request_gives_an_empty_list(self):
        with patch.object(self.client, "_amp_api_get", return_value={}):
            self.assertEqual(self.client.get_similar_artists("1"), [])
            self.assertEqual(self.client.get_you_might_also_like("1"), [])


# ---------------------------------------------------------------------------
# get_artist_info_only
# ---------------------------------------------------------------------------


class TestGetArtistInfoOnly(unittest.TestCase):
    def setUp(self):
        self.client = _make_client()

    def _make_api_data(self, attrs):
        return {"data": [{"attributes": attrs}]}

    def test_returns_extended_fields(self):
        api_data = self._make_api_data(
            {
                "name": "The Pale White",
                "genreNames": ["Alternative"],
                "bornOrFormed": "Formed 2016",
                "origin": "Newcastle, England",
                "artistBio": "British rock band.",
                "isGroup": True,
            }
        )
        with patch.object(self.client, "_amp_api_get", return_value=api_data):
            info = self.client.get_artist_info_only("12345", "us")
        self.assertEqual(info["born_or_formed"], "Formed 2016")
        self.assertEqual(info["origin"], "Newcastle, England")
        self.assertEqual(info["artist_bio"], "British rock band.")
        self.assertTrue(info["is_group"])
        self.assertEqual(info["name"], "The Pale White")
        self.assertEqual(info["genre"], "Alternative")

    def test_returns_empty_on_api_failure(self):
        with patch.object(self.client, "_amp_api_get", return_value={}):
            info = self.client.get_artist_info_only("12345", "us")
        self.assertEqual(info, {})

    def test_extend_param_sent(self):
        calls = []

        def capture(path, params):
            calls.append((path, params))
            return {}

        with patch.object(self.client, "_amp_api_get", side_effect=capture):
            self.client.get_artist_info_only("12345", "jp")
        self.assertIn("/v1/catalog/jp/artists/12345", calls[0][0])
        self.assertIn("bornOrFormed", calls[0][1]["extend"])
        self.assertIn("origin", calls[0][1]["extend"])
        self.assertIn("artistBio", calls[0][1]["extend"])

    def test_absent_extended_fields_return_none(self):
        api_data = self._make_api_data({"name": "Solo Artist", "genreNames": []})
        with patch.object(self.client, "_amp_api_get", return_value=api_data):
            info = self.client.get_artist_info_only("12345", "us")
        self.assertIsNone(info["born_or_formed"])
        self.assertIsNone(info["origin"])
        self.assertIsNone(info["artist_bio"])
        self.assertIsNone(info["is_group"])


# ---------------------------------------------------------------------------
# search_artists
# ---------------------------------------------------------------------------


class TestSearchArtists(unittest.TestCase):
    def setUp(self):
        self.client = _make_client()

    def _make_search_data(self, artists):
        return {"results": {"artists": {"data": artists}}}

    def test_returns_basic_fields(self):
        data = self._make_search_data(
            [
                {
                    "id": "111",
                    "attributes": {
                        "name": "Test Artist",
                        "url": "https://music.apple.com/us/artist/test/111",
                        "artwork": {"url": "https://example.com/{w}x{h}bb.jpg"},
                        "genreNames": ["Pop"],
                    },
                }
            ]
        )
        with patch.object(self.client, "_amp_api_get", return_value=data):
            results = self.client.search_artists("test", storefront="us")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["id"], "111")
        self.assertEqual(results[0]["name"], "Test Artist")
        self.assertEqual(results[0]["genre"], "Pop")

    def test_returns_extended_fields(self):
        data = self._make_search_data(
            [
                {
                    "id": "222",
                    "attributes": {
                        "name": "Band",
                        "genreNames": ["Rock"],
                        "bornOrFormed": "Formed 2010",
                        "origin": "London, England",
                        "artistBio": "A rock band.",
                        "isGroup": True,
                    },
                }
            ]
        )
        with patch.object(self.client, "_amp_api_get", return_value=data):
            results = self.client.search_artists("band", storefront="us")
        self.assertEqual(results[0]["born_or_formed"], "Formed 2010")
        self.assertEqual(results[0]["origin"], "London, England")
        self.assertEqual(results[0]["artist_bio"], "A rock band.")
        self.assertTrue(results[0]["is_group"])

    def test_extend_param_sent(self):
        calls = []

        def capture(path, params):
            calls.append(params)
            return {}

        with patch.object(self.client, "_amp_api_get", side_effect=capture):
            self.client.search_artists("test", storefront="us")
        self.assertIn("extend", calls[0])
        self.assertIn("bornOrFormed", calls[0]["extend"])

    def test_absent_extended_fields_return_none(self):
        data = self._make_search_data([{"id": "333", "attributes": {"name": "Solo", "genreNames": []}}])
        with patch.object(self.client, "_amp_api_get", return_value=data):
            results = self.client.search_artists("solo", storefront="us")
        self.assertIsNone(results[0]["born_or_formed"])
        self.assertIsNone(results[0]["origin"])
        self.assertIsNone(results[0]["artist_bio"])
        self.assertIsNone(results[0]["is_group"])

    def test_returns_empty_on_no_results(self):
        with patch.object(self.client, "_amp_api_get", return_value={}):
            results = self.client.search_artists("nothing", storefront="us")
        self.assertEqual(results, [])


# ---------------------------------------------------------------------------
# discover_new_release_room_id / get_room_albums / discover_new_releases
# ---------------------------------------------------------------------------


def _make_groupings_response(room_id, room_name, extra_elements=None, last_modified=None):
    """Build a minimal groupings response with the given named room.

    `extra_elements` is an iterable of (id, attributes_dict) pairs added
    alongside the primary room under `resources.editorial-elements`.
    """
    primary_attrs = {"name": room_name, "resourceTypes": ["albums"]}
    if last_modified is not None:
        primary_attrs["lastModifiedDate"] = last_modified
    elements = {
        room_id: {
            "id": room_id,
            "type": "editorial-elements",
            "attributes": primary_attrs,
        },
    }
    for rid, attrs in extra_elements or []:
        elements[rid] = {"id": rid, "type": "editorial-elements", "attributes": attrs}
    return {"resources": {"editorial-elements": elements}}


def _make_room_albums_response(count, start=1, storefront="us"):
    """Build a rooms/{id} response keyed by adam id under resources.albums."""
    albums = {}
    for i in range(start, start + count):
        adam_id = str(1_000_000 + i)
        albums[adam_id] = {
            "id": adam_id,
            "attributes": {
                "name": f"Album {i}",
                "artistName": f"Artist {i}",
                "url": f"https://music.apple.com/{storefront}/album/a/{adam_id}",
            },
        }
    return {"resources": {"albums": albums}}


class TestDiscoverNewReleaseRoomId(_ConfigIsolatedMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.client = _make_client()

    def test_matches_localized_title(self):
        resp = _make_groupings_response("6762414661", "新發行", last_modified="2026-04-18T07:42:15Z")
        with patch.object(self.client, "_amp_api_get", return_value=resp) as mock_get:
            room_id, last_modified = self.client.discover_new_release_room_id("hk")
        self.assertEqual(room_id, "6762414661")
        self.assertEqual(last_modified, "2026-04-18T07:42:15Z")
        path, params = mock_get.call_args[0][0], mock_get.call_args[0][1]
        self.assertEqual(path, "/v1/editorial/hk/groupings")
        self.assertEqual(params["l"], "zh-Hant-HK")

    def test_matches_us_title_case_insensitive(self):
        resp = _make_groupings_response("12345", "NEW RELEASES")
        with patch.object(self.client, "_amp_api_get", return_value=resp):
            room_id, last_modified = self.client.discover_new_release_room_id("us")
        self.assertEqual(room_id, "12345")
        self.assertIsNone(last_modified)

    def test_unknown_storefront_uses_default_names(self):
        resp = _make_groupings_response("99", "New Releases")
        with patch.object(self.client, "_amp_api_get", return_value=resp) as mock_get:
            room_id, _ = self.client.discover_new_release_room_id("zz")
        self.assertEqual(room_id, "99")
        self.assertEqual(mock_get.call_args[0][1]["l"], "en-US")

    def test_returns_none_when_no_match(self):
        resp = _make_groupings_response("1", "Top Charts")
        with patch.object(self.client, "_amp_api_get", return_value=resp):
            room_id, last_modified = self.client.discover_new_release_room_id("hk")
        self.assertIsNone(room_id)
        self.assertIsNone(last_modified)

    def test_returns_none_on_empty_response(self):
        with patch.object(self.client, "_amp_api_get", return_value={}):
            room_id, last_modified = self.client.discover_new_release_room_id("hk")
        self.assertIsNone(room_id)
        self.assertIsNone(last_modified)

    def test_prefers_contentId_over_resource_key(self):
        resp = {
            "resources": {
                "editorial-elements": {
                    "dict-key": {
                        "id": "dict-key",
                        "attributes": {"name": "新發行", "contentId": "6762414661"},
                    },
                },
            },
        }
        with patch.object(self.client, "_amp_api_get", return_value=resp):
            room_id, _ = self.client.discover_new_release_room_id("hk")
        self.assertEqual(room_id, "6762414661")

    def test_emphasize_fallback_when_name_mismatched(self):
        """Unknown/new-localized title: emphasize=true + albums picks the room."""
        resp = {
            "resources": {
                "editorial-elements": {
                    "other": {
                        "id": "other",
                        "attributes": {"name": "Top Charts", "resourceTypes": ["playlists"]},
                    },
                    "6762414661": {
                        "id": "6762414661",
                        "attributes": {
                            "name": "Some Surprise Localization",
                            "emphasize": True,
                            "resourceTypes": ["albums"],
                            "lastModifiedDate": "2026-04-18T07:42:15Z",
                        },
                    },
                },
            },
        }
        with patch.object(self.client, "_amp_api_get", return_value=resp):
            room_id, last_modified = self.client.discover_new_release_room_id("hk")
        self.assertEqual(room_id, "6762414661")
        self.assertEqual(last_modified, "2026-04-18T07:42:15Z")

    def test_emphasize_fallback_requires_albums_resource_type(self):
        """emphasize=true on a non-albums row must not match."""
        resp = {
            "resources": {
                "editorial-elements": {
                    "1": {
                        "id": "1",
                        "attributes": {
                            "name": "Featured Playlists",
                            "emphasize": True,
                            "resourceTypes": ["playlists"],
                        },
                    },
                },
            },
        }
        with patch.object(self.client, "_amp_api_get", return_value=resp):
            room_id, _ = self.client.discover_new_release_room_id("hk")
        self.assertIsNone(room_id)

    def test_name_match_preferred_over_emphasize(self):
        """When both a named room and an emphasized albums row exist, name wins."""
        resp = {
            "resources": {
                "editorial-elements": {
                    "1": {
                        "id": "1",
                        "attributes": {
                            "name": "Other Albums Row",
                            "emphasize": True,
                            "resourceTypes": ["albums"],
                        },
                    },
                    "2": {
                        "id": "2",
                        "attributes": {"name": "新發行", "resourceTypes": ["albums"]},
                    },
                },
            },
        }
        with patch.object(self.client, "_amp_api_get", return_value=resp):
            room_id, _ = self.client.discover_new_release_room_id("hk")
        self.assertEqual(room_id, "2")


class TestGetRoomAlbums(unittest.TestCase):
    def setUp(self):
        self.client = _make_client()

    def test_returns_first_page_under_100(self):
        resp = _make_room_albums_response(42)
        with patch.object(self.client, "_amp_api_get", return_value=resp) as mock_get:
            albums = self.client.get_room_albums("us", "123")
        self.assertEqual(len(albums), 42)
        self.assertEqual(mock_get.call_count, 1)
        self.assertEqual(albums[0]["storefronts"], ["us"])
        self.assertTrue(albums[0]["storeAdamID"])

    def test_paginates_to_200(self):
        responses = [
            _make_room_albums_response(100, start=1),
            _make_room_albums_response(100, start=101),
        ]
        with patch.object(self.client, "_amp_api_get", side_effect=responses) as mock_get:
            albums = self.client.get_room_albums("hk", "6762414661", max_albums=200)
        self.assertEqual(len(albums), 200)
        self.assertEqual(mock_get.call_count, 2)
        first_call = mock_get.call_args_list[0]
        second_call = mock_get.call_args_list[1]
        self.assertEqual(first_call[0][0], "/v1/editorial/hk/rooms/6762414661")
        self.assertEqual(second_call[0][0], "/v1/editorial/hk/rooms/6762414661/contents")
        # Zero-based: Apple's own `next` link for this page is `...?offset=100`.
        # 101 skipped the 101st album of every room.
        self.assertEqual(second_call[0][1]["offset"], 100)
        self.assertEqual(second_call[0][1]["l"], "zh-Hant-HK")

    def test_reads_the_whole_room_up_to_500(self):
        pages = [_make_room_albums_response(100, start=1 + 100 * i) for i in range(6)]
        with patch.object(self.client, "_amp_api_get", side_effect=pages) as mock_get:
            albums = self.client.get_room_albums("my", "1")
        self.assertEqual(len({a["storeAdamID"] for a in albums}), 500)
        self.assertEqual([c[0][1].get("offset") for c in mock_get.call_args_list], [None, 100, 200, 300, 400])

    def test_stops_at_a_short_or_failed_page(self):
        for last in (_make_room_albums_response(26, start=201), {}):
            with self.subTest(last=len(last)):
                pages = [_make_room_albums_response(100, start=1), _make_room_albums_response(100, start=101), last]
                with patch.object(self.client, "_amp_api_get", side_effect=pages) as mock_get:
                    albums = self.client.get_room_albums("jp", "1")
                self.assertEqual(len(albums), 226 if last else 200)
                self.assertEqual(mock_get.call_count, 3)

    def test_unparseable_entry_does_not_hide_second_page(self):
        first = _make_room_albums_response(100, start=1)
        next(iter(first["resources"]["albums"].values()))["attributes"].pop("url")
        responses = [first, _make_room_albums_response(5, start=101)]
        with patch.object(self.client, "_amp_api_get", side_effect=responses) as mock_get:
            albums = self.client.get_room_albums("hk", "1")
        self.assertEqual(len(albums), 104)
        self.assertEqual(mock_get.call_args_list[1][0][1]["offset"], 100)

    def test_caps_at_max_albums(self):
        responses = [
            _make_room_albums_response(100, start=1),
            _make_room_albums_response(100, start=101),
        ]
        with patch.object(self.client, "_amp_api_get", side_effect=responses):
            albums = self.client.get_room_albums("us", "123", max_albums=150)
        self.assertEqual(len(albums), 150)

    def test_skips_albums_missing_required_fields(self):
        resp = {
            "resources": {
                "albums": {
                    "a1": {"id": "a1", "attributes": {"name": "Has Title", "url": "https://url/a1"}},
                    "a2": {"id": "a2", "attributes": {"name": "No URL"}},
                    "a3": {"id": "a3", "attributes": {"url": "https://url/a3"}},
                },
            },
        }
        with patch.object(self.client, "_amp_api_get", return_value=resp):
            albums = self.client.get_room_albums("us", "123")
        self.assertEqual(len(albums), 1)
        self.assertEqual(albums[0]["storeAdamID"], "a1")


class TestDiscoverNewReleases(unittest.TestCase):
    def setUp(self):
        self.client = _make_client()

    def test_uses_api_when_available(self):
        with (
            patch.object(
                self.client,
                "discover_new_release_room_id",
                return_value=("6762414661", "2026-04-18T00:00:00Z"),
            ),
            patch.object(self.client, "get_room_albums", return_value=[{"storeAdamID": "1"}]) as mock_room,
            patch.object(self.client, "discover_room_url") as mock_html_discover,
        ):
            releases, room_id, last_modified = self.client.discover_new_releases("hk")
        self.assertEqual(room_id, "6762414661")
        self.assertEqual(last_modified, "2026-04-18T00:00:00Z")
        self.assertEqual(len(releases), 1)
        mock_room.assert_called_once_with("hk", "6762414661")
        mock_html_discover.assert_not_called()

    def test_falls_back_to_html_when_api_returns_no_room(self):
        with (
            patch.object(self.client, "discover_new_release_room_id", return_value=(None, None)),
            patch.object(
                self.client,
                "discover_room_url",
                return_value="https://music.apple.com/us/room/999",
            ),
            patch.object(
                self.client,
                "get_room_new_releases",
                return_value=[{"storeAdamID": "A", "title": "X", "url": "u", "storefronts": ["us"]}],
            ) as mock_html_get,
        ):
            releases, room_id, last_modified = self.client.discover_new_releases("us")
        self.assertEqual(room_id, "999")
        self.assertIsNone(last_modified)
        self.assertEqual(len(releases), 1)
        mock_html_get.assert_called_once()

    def test_falls_back_when_api_room_has_no_albums(self):
        with (
            patch.object(
                self.client,
                "discover_new_release_room_id",
                return_value=("777", "2026-04-18T00:00:00Z"),
            ),
            patch.object(self.client, "get_room_albums", return_value=[]),
            patch.object(
                self.client,
                "discover_room_url",
                return_value="https://music.apple.com/us/room/888",
            ),
            patch.object(self.client, "get_room_new_releases", return_value=[]),
        ):
            releases, room_id, last_modified = self.client.discover_new_releases("us")
        self.assertEqual(releases, [])
        self.assertEqual(room_id, "888")
        self.assertIsNone(last_modified)

    def test_returns_none_room_id_when_all_paths_fail(self):
        with (
            patch.object(self.client, "discover_new_release_room_id", return_value=(None, None)),
            patch.object(self.client, "discover_room_url", return_value=None),
        ):
            releases, room_id, last_modified = self.client.discover_new_releases("us")
        self.assertEqual(releases, [])
        self.assertIsNone(room_id)
        self.assertIsNone(last_modified)

    def test_api_exception_falls_back_to_html(self):
        with (
            patch.object(
                self.client,
                "discover_new_release_room_id",
                side_effect=RuntimeError("boom"),
            ),
            patch.object(
                self.client,
                "discover_room_url",
                return_value="https://music.apple.com/us/room/111",
            ),
            patch.object(self.client, "get_room_new_releases", return_value=[]),
        ):
            releases, room_id, last_modified = self.client.discover_new_releases("us")
        self.assertEqual(room_id, "111")
        self.assertEqual(releases, [])
        self.assertIsNone(last_modified)

    def test_rate_limit_propagates(self):
        with (
            patch.object(self.client, "discover_new_release_room_id", side_effect=RateLimitError("429")),
            self.assertRaises(RateLimitError),
        ):
            self.client.discover_new_releases("us")


class TestDiscoverRoomUrl(_ConfigIsolatedMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.client = _make_client()

    def _make_new_page_html(self, room_path, title="New Releases"):
        """Build HTML mimicking a storefront /new page with a room link."""
        sections = [
            {
                "header": {
                    "item": {
                        "titleLink": {
                            "title": title,
                            "url": room_path,
                        },
                    },
                },
            },
        ]
        payload = _make_room_payload(sections)
        return ROOM_HTML_TEMPLATE.format(payload=payload)

    @patch.object(AppleMusicClient, "_web_get")
    def test_returns_room_url_when_storefront_matches(self, mock_web_get):
        mock_web_get.return_value = self._make_new_page_html("/jp/room/6760868920")
        result = self.client.discover_room_url("jp")
        self.assertEqual(result, "https://music.apple.com/jp/room/6760868920")

    @patch.object(AppleMusicClient, "_web_get")
    def test_returns_none_when_storefront_mismatches(self, mock_web_get):
        mock_web_get.return_value = self._make_new_page_html("/us/room/6762434882")
        result = self.client.discover_room_url("bp")
        self.assertIsNone(result)

    @patch.object(AppleMusicClient, "_web_get")
    def test_returns_none_when_web_get_fails(self, mock_web_get):
        mock_web_get.return_value = None
        self.assertIsNone(self.client.discover_room_url("jp"))

    @patch.object(AppleMusicClient, "_web_get")
    def test_default_fallback_title_no_longer_matches_after_config_change(self, mock_web_get):
        # If the default fallback list is replaced via Settings and no
        # longer contains "new releases", the default title stops matching.
        cfg = config.load_config()
        cfg["discovery_fallback_titles"] = ["custom new drops"]
        config.save_config(cfg)

        mock_web_get.return_value = self._make_new_page_html("/jp/room/6760868920", title="New Releases")
        self.assertIsNone(self.client.discover_room_url("jp"))

    @patch.object(AppleMusicClient, "_web_get")
    def test_matches_per_storefront_discovery_name(self, mock_web_get):
        # A storefront-specific name from Settings applies to the /new page
        # fallback too, not just the amp-api path.
        cfg = config.load_config()
        cfg["discovery_names"]["sg"] = "Recent Releases"
        config.save_config(cfg)

        mock_web_get.return_value = self._make_new_page_html("/sg/room/111", title="Recent Releases")
        self.assertEqual(self.client.discover_room_url("sg"), "https://music.apple.com/sg/room/111")

    @patch.object(AppleMusicClient, "_web_get")
    def test_per_storefront_name_does_not_leak_to_other_storefronts(self, mock_web_get):
        cfg = config.load_config()
        cfg["discovery_names"]["sg"] = "Fresh Picks"
        config.save_config(cfg)

        mock_web_get.return_value = self._make_new_page_html("/us/room/111", title="Fresh Picks")
        self.assertIsNone(self.client.discover_room_url("us"))

    @patch.object(AppleMusicClient, "_web_get")
    def test_mixed_case_fallback_title_matches(self, mock_web_get):
        mock_web_get.return_value = self._make_new_page_html("/my/room/222", title="Rilisan Baru")
        self.assertEqual(self.client.discover_room_url("my"), "https://music.apple.com/my/room/222")

    @patch.object(AppleMusicClient, "_web_get")
    def test_logs_seen_section_titles_when_nothing_matches(self, mock_web_get):
        sections = [{"header": "Top Picks"}, {"header": {"item": {"title": "Coming Soon"}}}]
        mock_web_get.return_value = ROOM_HTML_TEMPLATE.format(payload=_make_room_payload(sections))
        with self.assertLogs("client", level="ERROR") as logs:
            self.assertIsNone(self.client.discover_room_url("us"))
        self.assertIn("Top Picks", logs.output[0])
        self.assertIn("Coming Soon", logs.output[0])

    @patch.object(AppleMusicClient, "_web_get")
    def test_matches_title_from_dictionary_when_no_header(self, mock_web_get):
        sections = [{"dictionary": {"title": "New Releases"}}]
        mock_web_get.return_value = ROOM_HTML_TEMPLATE.format(payload=_make_room_payload(sections))
        with self.assertLogs("client", level="ERROR") as logs:
            self.assertIsNone(self.client.discover_room_url("us"))
        self.assertIn("no room URL", logs.output[0])


if __name__ == "__main__":
    unittest.main()
