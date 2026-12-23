import base64
import concurrent.futures
import contextlib
import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from client_discovery import DiscoveryMixin

_BASE_DIR = os.path.dirname(os.path.abspath(__file__))


class RateLimitError(Exception):
    """Raised when the Apple Music API returns HTTP 429."""


_MUSIC_BASE = "https://music.apple.com"
_AMP_API_BASE = "https://amp-api.music.apple.com"
_BROWSE_PATH = "/us/browse"

_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/115.0.0.0 Safari/537.36"
_MINIMAL_HEADERS = {"User-Agent": "Mozilla/5.0"}
_TOKEN_FILE = os.path.join(_BASE_DIR, "bearer_token.txt")
# Web player bundle: `/assets/index-<hash>.js` or `/assets/index~<hash>.js`
# (plus an `index-legacy-*` variant on some builds).
_INDEX_JS_RE = re.compile(r'/(assets/index[~-][^/"]+\.js)')
# A complete JWT: three base64url segments, header and payload both JSON ("eyJ").
_JWT_RE = re.compile(r'"(eyJ[A-Za-z0-9\-_]+\.eyJ[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+)"')
# Serializes token refreshes across threads (the poller fetches metadata with a
# thread pool, so a revoked token produces a burst of concurrent 401s).
_TOKEN_LOCK = threading.Lock()
# Circuit breaker for token refreshes. Trips when a replacement token can't be
# obtained, or after this many refreshes in a row with no successful amp-api
# response in between (new tokens are fetched but still rejected). Once
# tripped, no further fetches are attempted until reset_token_refresh() —
# called on startup and on a manual refresh — so a persistent auth failure
# can't hammer Apple with token fetches.
_MAX_CONSECUTIVE_REFRESHES = 3
_token_state = {"disabled": False, "reason": None, "consecutive_refreshes": 0}
_token_failure_handler = None


def set_token_failure_handler(handler) -> None:
    """Register `handler(reason: str)`, called once each time the breaker trips."""
    global _token_failure_handler
    _token_failure_handler = handler


def token_refresh_status() -> dict:
    """Snapshot of the token circuit breaker: `{"disabled": bool, "reason": str | None}`."""
    with _TOKEN_LOCK:
        return {"disabled": _token_state["disabled"], "reason": _token_state["reason"]}


def reset_token_refresh() -> None:
    """Re-arm the token circuit breaker so the next 401 may fetch a new token."""
    with _TOKEN_LOCK:
        _token_state.update(disabled=False, reason=None, consecutive_refreshes=0)


def _trip_token_breaker(reason: str) -> None:
    """Disable further token fetches and notify. Caller must hold _TOKEN_LOCK."""
    _token_state.update(disabled=True, reason=reason)
    logger.error("[amp-api] %s; token refresh disabled until restart or manual refresh", reason)
    if _token_failure_handler:
        try:
            _token_failure_handler(reason)
        except Exception as e:
            logger.warning("[amp-api] Token failure handler raised: %s", e)


def _note_amp_success() -> None:
    # Lock-free on purpose (called on every successful request); a race with a
    # concurrent refresh can only shift when the breaker trips by one refresh.
    if _token_state["consecutive_refreshes"]:
        _token_state["consecutive_refreshes"] = 0


def album_info_ok(info: dict) -> bool:
    """True if a get_album_full_info() result came from a successful catalog lookup.

    On failure (401, network error, unknown album) the method returns its
    all-None skeleton; the catalog always returns a name for a real album.
    """
    return bool(info.get("title"))


def album_metadata(info: dict) -> dict:
    """The db.upsert_album() fields that come from a get_album_full_info() result.

    An album is only marked ``info_fetched`` when the lookup succeeded, so a
    failed one (e.g. a rejected token) is retried on the next poll.
    """
    return {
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
        "info_fetched": 1 if album_info_ok(info) else 0,
    }


def artist_album_record(release: dict, info: dict, artist_id: str, storefront: str, is_new: bool) -> dict:
    """The db.upsert_album() record for one release found by fetching an artist's catalog.

    ``release`` is an entry from get_artist_all_releases() and ``info`` its
    get_album_full_info() result.
    """
    adam_id = release["storeAdamID"]
    record = {
        "store_adam_id": adam_id,
        "url": release.get("url") or f"{_MUSIC_BASE}/{storefront}/album/{adam_id}",
        "storefronts": release.get("storefronts", [storefront]),
        **album_metadata(info),
        "release_type": release.get("release_type"),
        "source": "artist_fetch",
    }
    record["artist_id"] = record["artist_id"] or artist_id
    if is_new:
        # Titles are localised: keep the ones already stored for a known album.
        record["title"] = release.get("title") or info.get("title") or "Unknown"
        record["artist"] = release.get("artist") or info.get("artist")
    return record


_VIEW_MAP = {
    "full-albums": "main-albums",
    "compilation-albums": "compilation-albums",
    "live-albums": "live-albums",
    "singles": "singles-eps",
}


logger = logging.getLogger(__name__)


def _parse_track(item: dict) -> dict | None:
    """Normalize one catalog song / music-video into the source-agnostic track shape.

    Besides the tracklist basics, this carries the per-track "show info"
    fields (track release date, ISRC, lyrics flags, …) that the album modal
    reveals on demand. Returns None for entries without a title.
    """
    a = item.get("attributes") or {}
    if not a.get("name"):
        return None
    traits = list(a.get("audioTraits") or [])
    return {
        "id": item.get("id"),
        "title": a["name"],
        "track_number": a.get("trackNumber"),
        "disc_number": a.get("discNumber"),
        "duration_ms": a.get("durationInMillis"),
        "is_music_video": item.get("type") == "music-videos",
        "release_date": a.get("releaseDate"),
        "isrc": a.get("isrc"),
        "artist": a.get("artistName"),
        "composer": a.get("composerName"),
        "genres": a.get("genreNames") or [],
        "audio_locale": a.get("audioLocale"),
        "content_rating": a.get("contentRating"),
        "has_lyrics": bool(a.get("hasLyrics")),
        "has_synced_lyrics": bool(a.get("hasTimeSyncedLyrics")),
        "audio_formats": traits or None,
    }


def _load_cors_proxy() -> str:
    """Return cors_proxy from config.json, or empty string if not set."""
    config_path = os.path.join(_BASE_DIR, "config.json")
    try:
        with open(config_path) as f:
            return json.load(f).get("cors_proxy", "") or ""
    except Exception:
        return ""


class AppleMusicClient(DiscoveryMixin):
    def __init__(self):
        self._cors_proxy = _load_cors_proxy()
        self.bearer_token = self._get_bearer_token()

        self._web_headers = {"User-Agent": _UA}
        self._amp_headers = {
            "User-Agent": _UA,
            "Origin": _MUSIC_BASE,
            "Referer": f"{_MUSIC_BASE}/",
        }
        self._set_auth_headers(self.bearer_token)

    def _set_auth_headers(self, token):
        for headers in (self._web_headers, self._amp_headers):
            if token:
                headers["Authorization"] = f"Bearer {token}"
            else:
                headers.pop("Authorization", None)

    def _read_cached_token(self):
        """Return the cached token if present and unexpired, else None."""
        if not os.path.exists(_TOKEN_FILE):
            return None
        with open(_TOKEN_FILE) as f:
            token = f.read().strip()
        if token and not self._is_jwt_expired(token):
            return token
        return None

    def _get_bearer_token(self):
        token = self._read_cached_token()
        if token:
            return token

        token = self._fetch_new_bearer_token()
        if token:
            with open(_TOKEN_FILE, "w") as f:
                f.write(token)
            return token
        logger.warning("No Apple Music bearer token available; amp-api requests will be unauthorized")
        return None

    def _refresh_bearer_token(self, rejected):
        """Replace a token the API rejected (HTTP 401). Returns True if a new one is in use.

        Apple can revoke a web token well before its `exp`, so expiry alone
        isn't enough to know when to refetch. Under the lock, a cached token
        that differs from `rejected` means another thread already refreshed,
        so it's adopted instead of fetching again. Returns False without
        fetching while the circuit breaker is tripped.
        """
        with _TOKEN_LOCK:
            if _token_state["disabled"]:
                return False
            cached = self._read_cached_token()
            if cached and cached != rejected:
                token = cached
            else:
                if _token_state["consecutive_refreshes"] >= _MAX_CONSECUTIVE_REFRESHES:
                    _trip_token_breaker(
                        f"Apple Music API still returns 401 after {_MAX_CONSECUTIVE_REFRESHES} token refreshes"
                    )
                    return False
                logger.warning("[amp-api] Bearer token rejected (401); fetching a new one")
                with contextlib.suppress(FileNotFoundError):
                    os.remove(_TOKEN_FILE)
                token = self._fetch_new_bearer_token()
                if not token or token == rejected:
                    _trip_token_breaker("Apple Music API returned 401 and no replacement bearer token could be fetched")
                    return False
                with open(_TOKEN_FILE, "w") as f:
                    f.write(token)
                _token_state["consecutive_refreshes"] += 1
                logger.info("[amp-api] Bearer token refreshed")
            self.bearer_token = token
            self._set_auth_headers(token)
            return True

    @classmethod
    def refresh_token_on_startup(cls) -> bool:
        """Fetch a fresh bearer token regardless of the cached one's expiry.

        Called once at app startup so a token Apple revoked while the app
        was down is replaced before the first poll. Re-arms the circuit
        breaker. On failure the cached token (if any) is left in place and
        the 401 path takes over. Returns True if a new token was stored.
        """
        reset_token_refresh()
        client = cls.__new__(cls)
        client._cors_proxy = _load_cors_proxy()
        token = client._fetch_new_bearer_token()
        if not token:
            logger.warning("Startup bearer token refresh failed; keeping cached token if any")
            return False
        with _TOKEN_LOCK, open(_TOKEN_FILE, "w") as f:
            f.write(token)
        logger.info("Startup bearer token refresh succeeded")
        return True

    def _is_jwt_expired(self, token):
        try:
            payload = token.split(".")[1]
            payload += "=" * (-len(payload) % 4)
            decoded = json.loads(base64.b64decode(payload).decode("utf-8"))
            exp = decoded.get("exp", 0)
            return time.time() >= exp
        except Exception:
            return True

    def _apply_proxy(self, url: str) -> str:
        if self._cors_proxy:
            return self._cors_proxy + urllib.parse.quote(url, safe="")
        return url

    def _web_get(self, url: str, headers: dict = None, timeout: int = 10) -> str | None:
        url = self._apply_proxy(url)
        logger.debug("[web] GET %s", url)
        req = urllib.request.Request(url, headers=self._web_headers if headers is None else headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8")
        except Exception:
            return None

    def _fetch_new_bearer_token(self):
        """Scrape the web player's JS bundle for its embedded developer token."""
        try:
            html = self._web_get(_MUSIC_BASE + _BROWSE_PATH, headers=_MINIMAL_HEADERS)
            if not html:
                logger.warning("Failed to fetch Apple Music browse page for bearer token")
                return None
            bundles = _INDEX_JS_RE.findall(html)
            if not bundles:
                logger.warning("No index JS bundle referenced on Apple Music browse page")
                return None
            # Prefer the modern bundle over the legacy one when both are present.
            bundle = next((b for b in bundles if "legacy" not in b), bundles[0])
            js_content = self._web_get(f"{_MUSIC_BASE}/{bundle}", headers=_MINIMAL_HEADERS)
            if not js_content:
                logger.warning("Failed to fetch Apple Music JS bundle %s", bundle)
                return None
            tokens = _JWT_RE.findall(js_content)
            if not tokens:
                logger.warning("No bearer token found in Apple Music JS bundle %s", bundle)
                return None
            token = next((t for t in tokens if not self._is_jwt_expired(t)), None)
            if not token:
                logger.warning("Only expired tokens found in Apple Music JS bundle %s", bundle)
                return None
            logger.info("Fetched new Apple Music bearer token from %s", bundle)
            return token
        except Exception as e:
            logger.warning("Error fetching bearer token: %s", e)
        return None

    def _amp_api_get(self, path: str, params: dict = None, _retried: bool = False) -> dict:
        """GET from amp-api.music.apple.com, returns parsed JSON or {}.

        On HTTP 401 the bearer token is refreshed and the request retried once.
        """
        query = ("?" + urllib.parse.urlencode(params)) if params else ""
        url = self._apply_proxy(f"{_AMP_API_BASE}{path}{query}")
        token = self.bearer_token
        req = urllib.request.Request(url, headers=self._amp_headers)
        logger.debug("[amp-api] GET %s", url)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            _note_amp_success()
            return data
        except urllib.error.HTTPError as e:
            if e.code == 401 and not _retried and self._refresh_bearer_token(token):
                return self._amp_api_get(path, params, _retried=True)
            if e.code == 429:
                logger.warning("[amp-api] Rate limited (429): %s", url)
                raise RateLimitError("Apple Music API rate limit exceeded") from e
            logger.warning("[amp-api] GET %s failed: %s", url, e)
            return {}
        except Exception as e:
            logger.warning("[amp-api] GET %s failed: %s", url, e)
            return {}

    def catalog_get_raw(self, path: str, params: dict = None, _retried: bool = False) -> tuple[int, dict | str]:
        """GET from amp-api.music.apple.com and return (status_code, body).

        Unlike _amp_api_get, errors are not swallowed — the HTTP status and
        response body (or error message string) are always returned so callers
        can surface the real Apple Music response.
        """
        query = ("?" + urllib.parse.urlencode(params)) if params else ""
        url = self._apply_proxy(f"{_AMP_API_BASE}{path}{query}")
        token = self.bearer_token
        req = urllib.request.Request(url, headers=self._amp_headers)
        logger.debug("[amp-api raw] GET %s", url)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                status, data = resp.status, json.loads(resp.read().decode("utf-8"))
            _note_amp_success()
            return status, data
        except urllib.error.HTTPError as e:
            if e.code == 401 and not _retried and self._refresh_bearer_token(token):
                return self.catalog_get_raw(path, params, _retried=True)
            try:
                body = json.loads(e.read().decode("utf-8"))
            except Exception:
                body = {"error": str(e)}
            return e.code, body
        except Exception as e:
            return 0, {"error": str(e)}

    def get_album_full_info(self, url: str) -> dict:
        """Fetch full album metadata via the catalog API."""
        result = {
            "title": None,
            "artist": None,
            "release_date": None,
            "artwork_url": None,
            "track_count": None,
            "music_video_count": None,
            "genre": None,
            "description": None,
            "artist_id": None,
            "artist_url": None,
            "tracks": [],
            "audio_formats": None,
            "upc": None,
            # Extended "show info" fields (source-agnostic names; None when the
            # source doesn't provide them). Not persisted — served live only.
            "source": "apple_music",
            "storefront": None,
            "record_label": None,
            "copyright": None,
            "content_rating": None,
            "is_complete": None,
            "is_compilation": None,
            "is_single": None,
        }
        m = re.search(r"music\.apple\.com/([a-z]{2})/album/(?:[^/]+/)?(\d+)", url)
        if not m:
            return result
        storefront, adam_id = m.group(1), m.group(2)
        result["storefront"] = storefront

        data = self._amp_api_get(
            f"/v1/catalog/{storefront}/albums/{adam_id}",
            {"include": "tracks,artists", "extend": "extendedAssetUrls"},
        )

        item = (data.get("data") or [{}])[0]
        attrs = item.get("attributes", {})
        rels = item.get("relationships", {})

        result["title"] = attrs.get("name")
        result["artist"] = attrs.get("artistName")
        result["release_date"] = attrs.get("releaseDate")
        result["track_count"] = attrs.get("trackCount")

        art_url = attrs.get("artwork", {}).get("url")
        if art_url:
            result["artwork_url"] = re.sub(r"\{w\}x\{h\}bb\.[a-z]+", "500x500bb.jpg", art_url)

        genre_names = attrs.get("genreNames") or []
        result["genre"] = genre_names[0] if genre_names else None

        result["description"] = (attrs.get("editorialNotes") or {}).get("standard")
        result["upc"] = attrs.get("upc")
        result["record_label"] = attrs.get("recordLabel")
        result["copyright"] = attrs.get("copyright")
        result["content_rating"] = attrs.get("contentRating")
        result["is_complete"] = attrs.get("isComplete")
        result["is_compilation"] = attrs.get("isCompilation")
        result["is_single"] = attrs.get("isSingle")

        formats = list(attrs.get("audioTraits") or [])
        if attrs.get("isMasteredForItunes"):
            formats.append("adm")
        result["audio_formats"] = formats or None

        artists_data = rels.get("artists", {}).get("data") or []
        artists = []
        for a in artists_data:
            attrs = a.get("attributes") or {}
            art_url = attrs.get("artwork", {}).get("url")
            genre_names = attrs.get("genreNames") or []
            artists.append(
                {
                    "id": a.get("id"),
                    "name": attrs.get("name"),
                    "url": attrs.get("url"),
                    "artwork_url": re.sub(r"\{w\}x\{h\}bb\.[a-z]+", "200x200bb.jpg", art_url) if art_url else None,
                    "genre": genre_names[0] if genre_names else None,
                },
            )
        result["artists"] = artists
        if artists:
            result["artist_id"] = artists[0]["id"]
            result["artist_url"] = artists[0]["url"]

        tracks = [_parse_track(t) for t in rels.get("tracks", {}).get("data") or []]
        tracks = [t for t in tracks if t]
        result["tracks"] = tracks
        result["music_video_count"] = sum(1 for t in tracks if t["is_music_video"])

        return result

    def get_artist_all_releases(self, url, storefront):
        """Fetch every release listed for an artist via the catalog API (paginated, grouped by type)."""
        m = re.search(r"music\.apple\.com/([a-z]{2})/artist/(?:[^/]+/)?(\d+)", url)
        if not m:
            return [], {}
        sf, artist_id = m.group(1), m.group(2)

        view_keys = list(_VIEW_MAP.keys())
        params = {
            "views": ",".join(view_keys),
            **{f"limit[{v}]": "100" for v in view_keys},
            "extend": "bornOrFormed,origin,artistBio",
        }
        data = self._amp_api_get(f"/v1/catalog/{sf}/artists/{artist_id}", params)
        if not data:
            return [], {}

        artist_item = (data.get("data") or [{}])[0]
        artist_attrs = artist_item.get("attributes", {})
        views = artist_item.get("views") or {}

        art_url = artist_attrs.get("artwork", {}).get("url", "")
        artist_info = {
            "name": artist_attrs.get("name"),
            "artwork_url": re.sub(r"\{w\}x\{h\}bb\.[a-z]+", "200x200bb.jpg", art_url) if art_url else None,
            "genre": (artist_attrs.get("genreNames") or [None])[0],
            "born_or_formed": artist_attrs.get("bornOrFormed"),
            "origin": artist_attrs.get("origin"),
            "artist_bio": artist_attrs.get("artistBio"),
            "is_group": artist_attrs.get("isGroup"),
        }

        releases = []
        seen = set()

        for view_key, release_type in _VIEW_MAP.items():
            view_data = views.get(view_key) or {}
            items = view_data.get("data") or []
            next_link = view_data.get("next")

            for item in items:
                adam_id = item.get("id")
                attrs = item.get("attributes", {})
                title_val = attrs.get("name")
                artist_val = attrs.get("artistName")
                item_url = attrs.get("url")
                if adam_id and title_val and adam_id not in seen:
                    seen.add(adam_id)
                    releases.append(
                        {
                            "storeAdamID": adam_id,
                            "title": title_val,
                            "artist": artist_val,
                            "url": item_url,
                            "storefronts": [storefront],
                            "release_type": release_type,
                        },
                    )

            # Paginate this view independently
            while next_link:
                next_path = next_link.split("?")[0]
                offset_m = re.search(r"offset=(\d+)", next_link)
                page_params = {"limit": "100"}
                if offset_m:
                    page_params["offset"] = offset_m.group(1)
                page_data = self._amp_api_get(next_path, page_params)
                if not page_data:
                    break
                for item in page_data.get("data") or []:
                    adam_id = item.get("id")
                    attrs = item.get("attributes", {})
                    title_val = attrs.get("name")
                    artist_val = attrs.get("artistName")
                    item_url = attrs.get("url")
                    if adam_id and title_val and adam_id not in seen:
                        seen.add(adam_id)
                        releases.append(
                            {
                                "storeAdamID": adam_id,
                                "title": title_val,
                                "artist": artist_val,
                                "url": item_url,
                                "storefronts": [storefront],
                                "release_type": release_type,
                            },
                        )
                next_link = page_data.get("next")

        return releases, artist_info

    def get_artist_info_only(self, artist_id: str, storefront: str) -> dict:
        """Fetch extended artist attributes without fetching releases."""
        params = {"extend": "bornOrFormed,origin,artistBio"}
        data = self._amp_api_get(f"/v1/catalog/{storefront}/artists/{artist_id}", params)
        if not data:
            return {}
        artist_item = (data.get("data") or [{}])[0]
        artist_attrs = artist_item.get("attributes", {})
        art_url = artist_attrs.get("artwork", {}).get("url", "")
        return {
            "name": artist_attrs.get("name"),
            "artwork_url": re.sub(r"\{w\}x\{h\}bb\.[a-z]+", "200x200bb.jpg", art_url) if art_url else None,
            "genre": (artist_attrs.get("genreNames") or [None])[0],
            "born_or_formed": artist_attrs.get("bornOrFormed"),
            "origin": artist_attrs.get("origin"),
            "artist_bio": artist_attrs.get("artistBio"),
            "is_group": artist_attrs.get("isGroup"),
        }

    def _view_items(self, path: str, view: str, params: dict, limit: int) -> list:
        """Fetch a catalog entity's `views[<view>].data` block, limited."""
        data = self._amp_api_get(path, params)
        return ((data.get("data") or [{}])[0].get("views", {}).get(view, {}).get("data") or [])[:limit]

    def get_similar_artists(self, artist_id: str, storefront: str = "us", limit: int = 10) -> list:
        """Fetch Apple Music's similar-artists view for an artist."""
        items = self._view_items(
            f"/v1/catalog/{storefront}/artists/{artist_id}",
            "similar-artists",
            {"views": "similar-artists", "extend": "artistBio,bornOrFormed,origin"},
            limit,
        )
        out = []
        for it in items:
            a = it.get("attributes", {})
            art = a.get("artwork", {}).get("url", "")
            g = a.get("genreNames") or []
            out.append(
                {
                    "id": it.get("id"),
                    "name": a.get("name"),
                    "url": a.get("url"),
                    "artwork_url": re.sub(r"\{w\}x\{h\}bb\.[a-z]+", "300x300bb.jpg", art) if art else None,
                    "genre": g[0] if g else None,
                    "born_or_formed": a.get("bornOrFormed"),
                    "origin": a.get("origin"),
                    "artist_bio": a.get("artistBio"),
                    "is_group": a.get("isGroup"),
                }
            )
        return out

    def get_you_might_also_like(self, album_id: str, storefront: str = "us", limit: int = 10) -> list:
        """Fetch Apple Music's you-might-also-like view for an album."""
        items = self._view_items(
            f"/v1/catalog/{storefront}/albums/{album_id}",
            "you-might-also-like",
            {"views": "you-might-also-like"},
            limit,
        )
        out = []
        for it in items:
            a = it.get("attributes", {})
            art = a.get("artwork", {}).get("url", "")
            rel = it.get("relationships", {}).get("artists", {}).get("data") or []
            artists = [
                {
                    "id": r.get("id"),
                    "name": (r.get("attributes") or {}).get("name"),
                    "url": (r.get("attributes") or {}).get("url"),
                }
                for r in rel
            ]
            if not artists and a.get("artistName"):
                artists = [{"name": a.get("artistName"), "url": None}]
            out.append(
                {
                    "store_adam_id": it.get("id"),
                    "title": a.get("name"),
                    "artist": a.get("artistName"),
                    "artists": artists,
                    "artwork_url": re.sub(r"\{w\}x\{h\}bb\.[a-z]+", "500x500bb.jpg", art) if art else None,
                    "release_date": a.get("releaseDate"),
                    "url": a.get("url"),
                    "storefronts": [storefront],
                    "watched": False,
                }
            )
        return out

    def search_artists(self, term: str, storefront: str = "us", limit: int = 25) -> list:
        """Search for artists by name.

        Returns a list of artist dicts with id, name, url, artwork_url, and extended info.
        """
        data = self._amp_api_get(
            f"/v1/catalog/{storefront}/search",
            {"term": term, "types": "artists", "limit": limit, "extend": "bornOrFormed,origin,artistBio"},
        )
        artists = []
        for item in data.get("results", {}).get("artists", {}).get("data") or []:
            attrs = item.get("attributes", {})
            art_url = attrs.get("artwork", {}).get("url", "")
            artwork_url = re.sub(r"\{w\}x\{h\}bb\.[a-z]+", "200x200bb.jpg", art_url) if art_url else None
            genre_names = attrs.get("genreNames") or []
            artists.append(
                {
                    "id": item.get("id"),
                    "name": attrs.get("name"),
                    "url": attrs.get("url"),
                    "artwork_url": artwork_url,
                    "genre": genre_names[0] if genre_names else None,
                    "born_or_formed": attrs.get("bornOrFormed"),
                    "origin": attrs.get("origin"),
                    "artist_bio": attrs.get("artistBio"),
                    "is_group": attrs.get("isGroup"),
                },
            )
        return artists

    def check_storefront_availability(self, adam_id: str, storefronts: list) -> dict:
        """Concurrently checks availability of an album across multiple storefronts.
        Returns a dictionary with 'available' and 'unavailable' lists.
        """
        available = []
        unavailable = []

        def _check_sf(sf):
            url = f"{_MUSIC_BASE}/{sf}/album/{adam_id}"
            return sf, self._web_get(url, timeout=5) is not None

        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
            results = executor.map(_check_sf, storefronts)

        for sf, is_avail in results:
            if is_avail:
                available.append(sf)
            else:
                unavailable.append(sf)

        return {"available": available, "unavailable": unavailable}
