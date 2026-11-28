''' A small client for the Audiobookshelf API, used to play audiobooks '''

import asyncio
import bisect
import json
import logging
import re
import shlex
from pathlib import Path
from urllib.parse import quote

import aiohttp

from util import env, files

logger = logging.getLogger(__name__)

# Ids of audiobooks and their covers carry this prefix, so they can be told apart from Subsonic ids.
# It uses a hyphen (not a colon) so it stays valid in file names and URLs.
ID_PREFIX = "abs-"

# Audiobookshelf item ids look like "li_8gj2n4h6hmqaxqb3m4". They end up in URL paths, so be strict.
ITEM_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

COVER_FALLBACK = "resources/cover_not_found.jpg"
LIBRARY_CACHE_SECONDS = 300


def is_enabled() -> bool:
    ''' Audiobookshelf is only used when both the server and a token are configured '''
    return bool(env.ABS_SERVER and env.ABS_TOKEN)


def is_valid_item_id(item_id: str) -> bool:
    return bool(ITEM_ID_PATTERN.fullmatch(item_id or ""))


# What an item id looks like: current servers use UUIDs, older ones "li_" followed by letters and digits
ITEM_ID_SHAPE = re.compile(r"^(?:[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}|li_[A-Za-z0-9]+)$")

def looks_like_item_id(text: str) -> bool:
    ''' True if `text` has the shape of an Audiobookshelf item id, as opposed to a title someone typed '''
    return bool(ITEM_ID_SHAPE.fullmatch((text or "").strip()))


class AudiobookshelfError(Exception):
    ''' Raised when the Audiobookshelf server cannot be reached or answers with an error '''
    def __init__(self, status: int, message: str) -> None:
        self.status = status
        self.message = message
        super().__init__(message)


# --- HTTP ---------------------------------------------------------------------------------------------------------------

_session: aiohttp.ClientSession | None = None

async def get_session() -> aiohttp.ClientSession:
    global _session
    if _session is None or _session.closed:
        _session = aiohttp.ClientSession()
    return _session

async def close_http_session() -> None:
    ''' Closes the HTTP session (on shutdown) '''
    global _session
    if _session is not None:
        await _session.close()
        await asyncio.sleep(0.25)
        _session = None


def _auth_headers() -> dict:
    return {"Authorization": f"Bearer {env.ABS_TOKEN}"}


async def _request(method: str, path: str, *, params: dict = None, body: dict = None, raw: bool = False, timeout: float = 15):
    ''' Sends one request. Error messages only name the method and path, never headers, so the token cannot leak '''
    if not is_enabled():
        raise AudiobookshelfError(0, "Audiobookshelf is not configured.")

    session = await get_session()
    try:
        async with session.request(
            method, f"{env.ABS_SERVER}{path}", params=params, json=body, headers=_auth_headers(),
            timeout=aiohttp.ClientTimeout(total=timeout),
        ) as response:
            if response.status >= 400:
                raise AudiobookshelfError(response.status, f"{method} {path} failed with HTTP {response.status}")
            if raw:
                return await response.read()
            # Some endpoints (sync, close) answer with an empty body or with plain text such as "OK"
            text = await response.text()
            if not text.strip():
                return None
            try:
                return json.loads(text)
            except ValueError:
                return text
    except asyncio.TimeoutError:
        raise AudiobookshelfError(0, f"{method} {path} timed out") from None
    except aiohttp.ClientError as err:
        raise AudiobookshelfError(0, f"The Audiobookshelf server is unreachable ({type(err).__name__})") from None


# --- Models -------------------------------------------------------------------------------------------------------------

def _printable(seconds: int) -> str:
    hours, rest = divmod(int(seconds), 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


class Audiobook():
    ''' An audiobook. It offers the same attributes as `subsonic.Song`, so the queue, the embeds and the web UI treat both alike.

    Only plain attributes are stored, so queues containing books can still be pickled to disk. '''

    source = "audiobookshelf"
    _language = None   # a default, so books that were pickled before the language existed still load

    def __init__(self, item_id: str, title: str, author: str, series: str, duration: float, language: str | None = None) -> None:
        self._item_id = item_id
        self._title = title
        self._artist = author
        self._album = series
        self._duration = int(duration or 0)
        self._language = language or None

    @classmethod
    def from_library_item(cls, item: dict) -> "Audiobook":
        media = item.get("media") or {}
        metadata = media.get("metadata") or {}
        return cls(
            item_id=item.get("id", ""),
            title=metadata.get("title") or "Unknown Book",
            author=metadata.get("authorName") or "Unknown Author",
            series=metadata.get("seriesName") or "Audiobook",
            duration=media.get("duration") or 0,
            language=metadata.get("language"),
        )

    @property
    def language(self) -> str | None:
        ''' The language of the book as set in Audiobookshelf (for example "English"), or None if it is not set '''
        return self._language

    @property
    def item_id(self) -> str:
        ''' The id of the library item within Audiobookshelf '''
        return self._item_id

    @property
    def song_id(self) -> str:
        return f"{ID_PREFIX}{self._item_id}"

    @property
    def title(self) -> str:
        return self._title

    @property
    def artist(self) -> str:
        ''' The author '''
        return self._artist

    @property
    def album(self) -> str:
        ''' The series, or "Audiobook" when the book is not part of one '''
        return self._album

    @property
    def cover_id(self) -> str:
        return f"{ID_PREFIX}{self._item_id}"

    @property
    def duration(self) -> int:
        return self._duration

    @property
    def duration_printable(self) -> str:
        ''' The total duration as `mm:ss`, or `h:mm:ss` for anything an hour or longer '''
        return _printable(self._duration)


class BookTrack():
    ''' One audio file of a book '''
    def __init__(self, index: int, start: float, duration: float, content_url: str) -> None:
        self.index = index
        self.start = float(start)
        self.duration = float(duration)
        self.content_url = content_url

    @property
    def end(self) -> float:
        return self.start + self.duration

    @property
    def url(self) -> str:
        ''' The absolute URL of the file (the server returns a path, usually containing spaces) '''
        if self.content_url.startswith(("http://", "https://")):
            return self.content_url
        return f"{env.ABS_SERVER}{quote(self.content_url, safe='/%?=&:+@,~')}"


class BookSession():
    ''' A playback session opened on the server. A book may consist of many files, positions are relative to the whole book. '''

    def __init__(self, session_id: str, item_id: str, tracks: list[BookTrack], start_time: float, duration: float) -> None:
        self.session_id = session_id
        self.item_id = item_id
        self.tracks = sorted(tracks, key=lambda track: track.start)
        self.start_time = float(start_time)
        self.duration = float(duration)
        self._starts = [track.start for track in self.tracks]

    def locate(self, position: float) -> tuple[BookTrack, float]:
        ''' Returns the file that contains `position` and the offset within that file '''
        position = max(0.0, min(position, self.duration))
        index = max(bisect.bisect_right(self._starts, position) - 1, 0)
        track = self.tracks[index]
        return track, max(0.0, min(position - track.start, track.duration))

    def next_track(self, track: BookTrack) -> BookTrack | None:
        ''' The file after `track`, or None if it is the last one '''
        position = self.tracks.index(track)
        return self.tracks[position + 1] if position + 1 < len(self.tracks) else None


# --- Library ------------------------------------------------------------------------------------------------------------

_libraries: tuple[float, list[dict]] | None = None

async def list_book_libraries() -> list[dict]:
    ''' All libraries that contain books (podcast libraries are ignored). Cached for a few minutes '''
    global _libraries
    now = asyncio.get_running_loop().time()
    if _libraries is not None and now - _libraries[0] < LIBRARY_CACHE_SECONDS:
        return _libraries[1]

    data = await _request("GET", "/api/libraries")
    libraries = [library for library in (data or {}).get("libraries", []) if library.get("mediaType") == "book"]
    _libraries = (now, libraries)
    return libraries


_languages: tuple[float, list[str]] | None = None

async def list_languages() -> list[str]:
    ''' The languages the books of all book libraries are set to (for example ["English", "German"]). Cached for a few minutes '''
    global _languages
    now = asyncio.get_running_loop().time()
    if _languages is not None and now - _languages[0] < LIBRARY_CACHE_SECONDS:
        return _languages[1]

    async def languages_of(library: dict) -> list[str]:
        data = await _request("GET", f"/api/libraries/{library['id']}", params={"include": "filterdata"})
        return ((data or {}).get("filterdata") or {}).get("languages") or []

    results = await asyncio.gather(*(languages_of(library) for library in await list_book_libraries()), return_exceptions=True)
    found = {language for result in results if not isinstance(result, BaseException) for language in result if language}
    languages = sorted(found, key=str.lower)
    _languages = (now, languages)
    return languages


def _item_language_matches(item: dict, language: str | None) -> bool:
    ''' Without a wanted language everything matches. With one, books that have no language set do not '''
    if not language:
        return True
    value = ((item.get("media") or {}).get("metadata") or {}).get("language")
    return bool(value) and value.strip().lower() == language.strip().lower()


# An author search finds the author, not the books: their books are fetched in a second step.
MAX_AUTHORS_PER_SEARCH = 3
# Books inside a series hit lack their duration and author, so each one has to be looked up. Keep that small.
MAX_SERIES_BOOKS_PER_SEARCH = 6
_author_books: dict[str, tuple[float, list[dict]]] = {}

async def _books_of_author(author_id: str) -> list[dict]:
    ''' The library items of an author (complete, with duration and author name). Cached for a few minutes '''
    now = asyncio.get_running_loop().time()
    cached = _author_books.get(author_id)
    if cached is not None and now - cached[0] < LIBRARY_CACHE_SECONDS:
        return cached[1]
    if not is_valid_item_id(author_id):
        return []
    data = await _request("GET", f"/api/authors/{author_id}", params={"include": "items"})
    items = (data or {}).get("libraryItems") or []
    _author_books[author_id] = (now, items)
    return items


async def search(query: str, limit: int = 10, language: str | None = None) -> list[Audiobook]:
    ''' Searches every book library by title, author and series and returns the matching books without duplicates.

    Books whose title matches come first, then books of matching series, then books of matching authors.
    With `language` only books in that language are returned (case does not matter). '''
    query = query.strip()
    if not query:
        return []

    async def search_library(library: dict) -> dict:
        data = await _request("GET", f"/api/libraries/{library['id']}/search", params={"q": query, "limit": str(limit)})
        return data if isinstance(data, dict) else {}

    responses = await asyncio.gather(*(search_library(library) for library in await list_book_libraries()), return_exceptions=True)

    title_items: list[dict] = []
    series_ids: list[str] = []
    author_ids: list[str] = []
    for response in responses:
        if isinstance(response, BaseException):
            logger.warning("Searching an Audiobookshelf library failed: %s", response)
            continue
        title_items += [entry["libraryItem"] for entry in response.get("book") or [] if entry.get("libraryItem")]
        for entry in response.get("series") or []:
            series_ids += [book["id"] for book in entry.get("books") or [] if book.get("id") and _item_language_matches(book, language)]
        author_ids += [author["id"] for author in (response.get("authors") or [])[:MAX_AUTHORS_PER_SEARCH] if author.get("id")]

    # A single failing library must not hide the others, but if every one failed the caller should know
    if responses and all(isinstance(response, BaseException) for response in responses):
        raise responses[0]

    books: dict[str, Audiobook] = {}

    def add(book: Audiobook | None) -> None:
        if book is not None and book.item_id and book.item_id not in books:
            books[book.item_id] = book

    for item in title_items:
        if _item_language_matches(item, language):
            add(Audiobook.from_library_item(item))

    # The follow-up requests only matter while there is still room for more results
    if len(books) < limit:
        wanted_series = list(dict.fromkeys(series_ids))[:MAX_SERIES_BOOKS_PER_SEARCH]
        series_books, author_items = await asyncio.gather(
            asyncio.gather(*(get_book(item_id) for item_id in wanted_series if item_id not in books), return_exceptions=True),
            asyncio.gather(*(_books_of_author(author_id) for author_id in dict.fromkeys(author_ids)), return_exceptions=True),
        )
        for book in series_books:
            if isinstance(book, BaseException):
                logger.warning("Looking up a book of a series failed: %s", book)
            elif book is not None and (not language or (book.language or "").lower() == language.strip().lower()):
                add(book)
        for items in author_items:
            if isinstance(items, BaseException):
                logger.warning("Looking up the books of an author failed: %s", items)
                continue
            for item in items:
                if _item_language_matches(item, language):
                    add(Audiobook.from_library_item(item))

    return list(books.values())[:limit]


async def get_book(item_id: str) -> Audiobook | None:
    ''' Looks up one book by its library item id '''
    if not is_valid_item_id(item_id):
        return None
    try:
        item = await _request("GET", f"/api/items/{item_id}", params={"expanded": "1"})
    except AudiobookshelfError as err:
        if err.status == 404:
            return None
        raise
    if not item or (item.get("mediaType") and item["mediaType"] != "book"):
        return None
    return Audiobook.from_library_item(item)


async def get_progress(item_id: str) -> dict | None:
    ''' The user's progress for a book (`currentTime`, `isFinished`, ...), or None if there is none '''
    try:
        return await _request("GET", f"/api/me/progress/{item_id}")
    except AudiobookshelfError as err:
        if err.status == 404:
            return None
        raise


# --- Playback sessions and progress -------------------------------------------------------------------------------------

# ffmpeg decodes practically everything, this only tells the server that direct play is fine
SUPPORTED_MIME_TYPES = [
    "audio/mpeg", "audio/mp4", "audio/x-m4a", "audio/x-m4b", "audio/aac", "audio/ogg", "audio/opus",
    "audio/flac", "audio/x-flac", "audio/wav", "audio/webm", "audio/x-ms-wma",
]

async def start_session(item_id: str) -> BookSession:
    ''' Opens a playback session. Its start time is where the user stopped listening (0 for a finished book) '''
    if not is_valid_item_id(item_id):
        raise AudiobookshelfError(404, "Unknown audiobook.")

    session_data, progress = await asyncio.gather(
        _request("POST", f"/api/items/{item_id}/play", body={
            "deviceInfo": {"clientName": "Discodrome", "deviceId": "discodrome"},
            "forceDirectPlay": True,
            "forceTranscode": False,
            "supportedMimeTypes": SUPPORTED_MIME_TYPES,
            "mediaPlayer": "discodrome",
        }),
        get_progress(item_id),
        return_exceptions=True,
    )
    if isinstance(session_data, BaseException):
        raise session_data
    if isinstance(progress, BaseException):
        logger.warning("Could not read the Audiobookshelf progress: %s", progress)
        progress = None

    tracks = [
        BookTrack(track.get("index", position), track.get("startOffset", 0), track.get("duration", 0), track["contentUrl"])
        for position, track in enumerate((session_data or {}).get("audioTracks") or []) if track.get("contentUrl")
    ]
    if not tracks:
        raise AudiobookshelfError(404, "The audiobook has no audio files.")

    duration = session_data.get("duration") or tracks[-1].end
    start_time = session_data.get("startTime", session_data.get("currentTime", 0)) or 0
    if progress and progress.get("isFinished"):
        start_time = 0
    return BookSession(session_data["id"], item_id, tracks, min(start_time, max(duration - 1, 0)), duration)


async def sync_session(session_id: str, current_time: float, time_listened: float, duration: float) -> None:
    await _request("POST", f"/api/session/{session_id}/sync", body={
        "currentTime": round(current_time, 2), "timeListened": round(time_listened, 2), "duration": round(duration, 2),
    })


async def close_session(session_id: str, current_time: float = None, time_listened: float = 0, duration: float = None) -> None:
    body = {"timeListened": round(time_listened, 2)}
    if current_time is not None:
        body["currentTime"] = round(current_time, 2)
    if duration is not None:
        body["duration"] = round(duration, 2)
    await _request("POST", f"/api/session/{session_id}/close", body=body)


async def patch_progress(item_id: str, current_time: float, duration: float, finished: bool = None) -> None:
    ''' Writes the position directly, without a session. Used as a fallback and to mark a book as finished '''
    body = {
        "currentTime": round(current_time, 2),
        "duration": round(duration, 2),
        "progress": round(current_time / duration, 6) if duration else 0,
    }
    if finished is not None:
        body["isFinished"] = finished
    await _request("PATCH", f"/api/me/progress/{item_id}", body=body)


def ffmpeg_auth_option() -> str:
    ''' The ffmpeg input option that sends the API token with the audio request.

    The token is part of the ffmpeg arguments (discord.py logs those at DEBUG level, just like the Subsonic URLs).
    Never put the returned text, or a URL built from it, into our own log lines or error messages. '''
    return "-headers " + shlex.quote(f"Authorization: Bearer {env.ABS_TOKEN}\r\n")


def mask(text: str) -> str:
    ''' Removes the token from text that is about to be logged or shown '''
    return text.replace(env.ABS_TOKEN, "***") if env.ABS_TOKEN else text


# --- Covers -------------------------------------------------------------------------------------------------------------

async def get_cover(item_id: str, size: int = 300) -> str:
    ''' Downloads the cover of a book to the cache and returns the file path (or a placeholder) '''
    if not is_valid_item_id(item_id):
        return COVER_FALLBACK

    target = Path(f"cache/{ID_PREFIX}{item_id}.jpg")
    if files.is_usable(target):
        return str(target)

    try:
        image = await _request("GET", f"/api/items/{item_id}/cover", params={"width": str(size), "format": "jpeg"}, raw=True)
    except AudiobookshelfError as err:
        # A book without a cover (404) is normal. Anything else (timeout, server error) is worth knowing about.
        level = logging.INFO if err.status == 404 else logging.WARNING
        logger.log(level, "Using the placeholder cover for audiobook %s: %s", item_id, mask(err.message))
        return COVER_FALLBACK
    if not image:
        logger.warning("Using the placeholder cover for audiobook %s: the server sent an empty image", item_id)
        return COVER_FALLBACK

    files.write_atomically(target, image)
    return str(target)
