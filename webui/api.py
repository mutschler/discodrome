''' FastAPI application exposing the bot's player and queue to the web UI '''

import asyncio
import hmac
import logging
import random
import re
import secrets
import time
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

import aiohttp
import discord
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import audiobookshelf
import data
import subsonic
from subsonic import Song

logger = logging.getLogger(__name__)

SESSION_COOKIE = "discodrome_session"
SESSION_LIFETIME = 7 * 24 * 60 * 60  # seconds
FRONTEND_DIST = Path(__file__).parent / "frontend" / "dist"

# The cover id ends up in a file path (cache/<id>.jpg), so it must never contain separators or dots
COVER_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")


# --- Request bodies -------------------------------------------------------------------------------------------------
# Discord ids are 64-bit snowflakes and do not fit into a JavaScript number, so they travel as strings.

class LoginBody(BaseModel):
    password: str

class JoinBody(BaseModel):
    channel_id: str

class QueueAddBody(BaseModel):
    type: Literal["track", "album", "playlist", "book"]
    id: str = Field(min_length=1, max_length=128)
    position: Literal["end", "next"] = "end"

class SeekBody(BaseModel):
    position: float = Field(ge=0, le=86400)  # seconds

class QueueMoveBody(BaseModel):
    from_index: int
    to_index: int
    song_id: str


# --- Serialisation --------------------------------------------------------------------------------------------------

def song_json(song: Song | audiobookshelf.Audiobook) -> dict:
    return {
        "id": song.song_id,
        "source": getattr(song, "source", "subsonic"),
        "title": song.title,
        "artist": song.artist,
        "album": song.album,
        "duration": song.duration,
        "cover_id": song.cover_id,
    }


def book_json(book: audiobookshelf.Audiobook) -> dict:
    ''' A search result. Unlike entries of the queue it carries the id Audiobookshelf knows, which is what adding it needs '''
    return {
        "id": book.item_id,
        "title": book.title,
        "artist": book.artist,
        "album": book.album,
        "duration": book.duration,
        "cover_id": book.cover_id,
        "language": book.language,
    }


def create_app(bot) -> FastAPI:
    ''' Builds the FastAPI app. `bot` is the running `DiscodromeClient`. '''

    from util import env

    app = FastAPI(title="Discodrome", docs_url=None, redoc_url=None, openapi_url=None)
    sessions: dict[str, float] = {}  # session token -> expiry timestamp

    # --- Errors: always answer with {"error": "..."} ---------------------------------------------------------------

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse({"error": "Invalid request."}, status_code=422)

    @app.exception_handler(subsonic.APIError)
    async def subsonic_error(_: Request, exc: subsonic.APIError) -> JSONResponse:
        logger.error("Subsonic API error in web UI request, code %s: %s", exc.errorcode, exc.message)
        return JSONResponse({"error": "The music server returned an error."}, status_code=502)

    @app.exception_handler(audiobookshelf.AudiobookshelfError)
    async def audiobookshelf_error(_: Request, exc: audiobookshelf.AudiobookshelfError) -> JSONResponse:
        logger.error("Audiobookshelf error in web UI request: %s", audiobookshelf.mask(exc.message))
        return JSONResponse({"error": "Audiobookshelf did not answer as expected."}, status_code=502)

    @app.exception_handler(aiohttp.ClientError)
    async def upstream_error(_: Request, exc: aiohttp.ClientError) -> JSONResponse:
        logger.error("Could not reach the music server for a web UI request: %s", exc)
        return JSONResponse({"error": "The music server is unreachable."}, status_code=502)

    # --- CSRF protection: reject cross-origin state changes (the session cookie is also SameSite=Strict) ------------

    @app.middleware("http")
    async def same_origin_only(request: Request, call_next):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("origin")
            if origin is not None:
                # Behind a reverse proxy the Host header may be rewritten, the original one is in X-Forwarded-Host
                allowed = {request.headers.get("host")}
                forwarded_host = request.headers.get("x-forwarded-host")
                if forwarded_host:
                    allowed.add(forwarded_host.split(",")[0].strip())
                if urlparse(origin).netloc not in allowed:
                    return JSONResponse({"error": "Cross-origin request rejected."}, status_code=403)
        return await call_next(request)

    # --- Authentication -------------------------------------------------------------------------------------------
    # Without WEB_UI_PASSWORD there is no login. The operator is then responsible for protecting the port
    # (for example with a reverse proxy that does the authentication).

    def auth_required() -> bool:
        return bool(env.WEB_UI_PASSWORD)

    def require_auth(request: Request) -> None:
        if not auth_required():
            return
        token = request.cookies.get(SESSION_COOKIE)
        expiry = sessions.get(token) if token else None
        if expiry is None or expiry < time.time():
            sessions.pop(token, None)
            raise HTTPException(401, "Not logged in.")

    auth = [Depends(require_auth)]

    @app.post("/api/login")
    async def login(body: LoginBody, request: Request, response: Response) -> dict:
        expected = env.WEB_UI_PASSWORD or ""
        if not expected or not hmac.compare_digest(body.password.encode(), expected.encode()):
            await asyncio.sleep(1)  # slow down password guessing
            raise HTTPException(401, "Wrong password.")

        # Forget expired sessions
        now = time.time()
        for token in [t for t, expiry in sessions.items() if expiry < now]:
            del sessions[token]

        token = secrets.token_urlsafe(32)
        sessions[token] = now + SESSION_LIFETIME
        secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
        response.set_cookie(SESSION_COOKIE, token, max_age=SESSION_LIFETIME, httponly=True, samesite="strict", secure=secure)
        return {"ok": True}

    @app.post("/api/logout")
    async def logout(request: Request, response: Response) -> dict:
        sessions.pop(request.cookies.get(SESSION_COOKIE), None)
        response.delete_cookie(SESSION_COOKIE)
        return {"ok": True}

    @app.get("/api/session", dependencies=auth)
    async def session_status() -> dict:
        # Tells the frontend whether it should offer a login/logout at all, and whether audiobooks are available
        return {"ok": True, "auth_required": auth_required(), "audiobookshelf": audiobookshelf.is_enabled()}

    # --- Helpers --------------------------------------------------------------------------------------------------

    def get_guild(guild_id: str) -> discord.Guild:
        try:
            guild = bot.get_guild(int(guild_id))
        except ValueError:
            guild = None
        if guild is None:
            raise HTTPException(404, "Server not found.")
        return guild

    def get_voice_client(guild: discord.Guild) -> discord.VoiceClient | None:
        return discord.utils.get(bot.voice_clients, guild=guild)

    def require_voice_client(guild: discord.Guild) -> discord.VoiceClient:
        voice_client = get_voice_client(guild)
        if voice_client is None or not voice_client.is_connected():
            raise HTTPException(409, "Not connected to a voice channel.")
        return voice_client

    def player_of(guild: discord.Guild):
        return data.guild_data(guild.id).player

    def post_in_voice_chat(player, voice_channel, *, only_if_unset: bool = False) -> None:
        ''' Lets the player post its messages ("Now Playing" and so on) in the chat of the voice channel.

        A Discord command tells the player which text channel to use, but playback started from the web UI has no such command.
        Without a channel the player stays silent, and it cannot even look up the guild for autoplay. The chat of the voice channel
        is where the listeners are. A command used later still replaces it with its own channel. '''
        if only_if_unset and player.channel is not None:
            return
        player.channel = voice_channel
        if not voice_channel.permissions_for(voice_channel.guild.me).send_messages:
            logger.warning("The bot may not send messages in the chat of the voice channel '%s', player messages will be skipped.", voice_channel.name)

    def state_of(guild: discord.Guild) -> dict:
        player = player_of(guild)
        voice_client = get_voice_client(guild)
        connected = voice_client is not None and voice_client.is_connected()
        return {
            "guild": {"id": str(guild.id), "name": guild.name},
            "connected": connected,
            "channel": {"id": str(voice_client.channel.id), "name": voice_client.channel.name} if connected else None,
            "playing": connected and voice_client.is_playing(),
            "paused": connected and voice_client.is_paused(),
            "current": song_json(player.current_song) if player.current_song is not None else None,
            "position": round(player.current_position, 1),
            "queue": [song_json(song) for song in player.queue],
            "autoplay": data.guild_properties(guild.id).autoplay_mode.name.lower(),
        }

    # --- Guilds and state -----------------------------------------------------------------------------------------

    @app.get("/api/guilds", dependencies=auth)
    async def list_guilds() -> list[dict]:
        guilds = []
        for guild in bot.guilds:
            voice_client = get_voice_client(guild)
            guilds.append({
                "id": str(guild.id),
                "name": guild.name,
                "connected_channel_id": str(voice_client.channel.id) if voice_client is not None and voice_client.is_connected() else None,
                "voice_channels": [
                    {"id": str(channel.id), "name": channel.name, "members": len(channel.members)}
                    for channel in guild.voice_channels
                ],
            })
        return guilds

    @app.get("/api/guilds/{guild_id}/state", dependencies=auth)
    async def get_state(guild_id: str) -> dict:
        return state_of(get_guild(guild_id))

    # --- Voice connection -----------------------------------------------------------------------------------------

    @app.post("/api/guilds/{guild_id}/join", dependencies=auth)
    async def join(guild_id: str, body: JoinBody) -> dict:
        guild = get_guild(guild_id)
        try:
            channel = guild.get_channel(int(body.channel_id))
        except ValueError:
            channel = None
        if not isinstance(channel, discord.VoiceChannel):
            raise HTTPException(404, "Voice channel not found.")

        permissions = channel.permissions_for(guild.me)
        if not permissions.connect or not permissions.speak:
            raise HTTPException(403, "I don't have permission to join or speak in that voice channel.")

        voice_client = get_voice_client(guild)
        try:
            if voice_client is not None and voice_client.is_connected():
                if voice_client.channel.id != channel.id:
                    await voice_client.move_to(channel)
            else:
                await channel.connect(timeout=10.0, reconnect=True)
        except asyncio.TimeoutError:
            raise HTTPException(504, "Timed out while connecting to the voice channel.")
        except discord.ClientException as err:
            raise HTTPException(409, f"Could not connect to the voice channel: {err}")

        post_in_voice_chat(player_of(guild), channel)
        return state_of(guild)

    @app.post("/api/guilds/{guild_id}/leave", dependencies=auth)
    async def leave(guild_id: str) -> dict:
        guild = get_guild(guild_id)
        voice_client = require_voice_client(guild)
        player = player_of(guild)
        await player.shutdown_playback()  # an audiobook reports where it was left
        await voice_client.disconnect()

        # Same cleanup as when the bot is left alone in a channel (see MusicCog.on_voice_state_update)
        player.queue.clear()
        player.current_song = None
        return state_of(guild)

    # --- Playback controls ----------------------------------------------------------------------------------------

    @app.post("/api/guilds/{guild_id}/play", dependencies=auth)
    async def play(guild_id: str) -> dict:
        guild = get_guild(guild_id)
        voice_client = require_voice_client(guild)
        player = player_of(guild)
        post_in_voice_chat(player, voice_client.channel, only_if_unset=True)

        if voice_client.is_paused():
            await player.resume(voice_client)
        elif voice_client.is_playing():
            raise HTTPException(409, "Already playing.")
        else:
            if not player.queue and data.guild_properties(guild.id).autoplay_mode == data.AutoplayMode.NONE:
                raise HTTPException(409, "Queue is empty.")
            await player.play_audio_queue(voice_client)
        return state_of(guild)

    @app.post("/api/guilds/{guild_id}/pause", dependencies=auth)
    async def pause(guild_id: str) -> dict:
        guild = get_guild(guild_id)
        voice_client = require_voice_client(guild)
        if not await player_of(guild).pause(voice_client):
            raise HTTPException(409, "No track is playing.")
        return state_of(guild)

    @app.post("/api/guilds/{guild_id}/resume", dependencies=auth)
    async def resume(guild_id: str) -> dict:
        guild = get_guild(guild_id)
        voice_client = require_voice_client(guild)
        if not await player_of(guild).resume(voice_client):
            raise HTTPException(409, "Playback is not paused.")
        return state_of(guild)

    @app.post("/api/guilds/{guild_id}/skip", dependencies=auth)
    async def skip(guild_id: str) -> dict:
        guild = get_guild(guild_id)
        voice_client = require_voice_client(guild)
        if not (voice_client.is_playing() or voice_client.is_paused()):
            raise HTTPException(409, "No track is playing.")
        player = player_of(guild)
        post_in_voice_chat(player, voice_client.channel, only_if_unset=True)
        await player.skip_track(voice_client)
        return state_of(guild)

    @app.post("/api/guilds/{guild_id}/seek", dependencies=auth)
    async def seek(guild_id: str, body: SeekBody) -> dict:
        guild = get_guild(guild_id)
        voice_client = require_voice_client(guild)
        if not await player_of(guild).seek(voice_client, body.position):
            raise HTTPException(409, "No track is playing.")
        return state_of(guild)

    @app.post("/api/guilds/{guild_id}/stop", dependencies=auth)
    async def stop(guild_id: str) -> dict:
        guild = get_guild(guild_id)
        voice_client = require_voice_client(guild)
        player = player_of(guild)
        if player.current_song is None:
            raise HTTPException(409, "No track is playing.")
        player.stop(voice_client)
        return state_of(guild)

    # --- Queue ----------------------------------------------------------------------------------------------------

    @app.post("/api/guilds/{guild_id}/queue", dependencies=auth)
    async def queue_add(guild_id: str, body: QueueAddBody) -> dict:
        guild = get_guild(guild_id)
        player = player_of(guild)

        match body.type:
            case "track":
                song = await subsonic.get_song(body.id)
                songs = [song] if song is not None else []
            case "album":
                album = await subsonic.get_album(body.id)
                songs = album.songs if album is not None else []
            case "playlist":
                playlist = await subsonic.get_playlist(body.id)
                songs = playlist.songs if playlist is not None else []
            case "book":
                if not audiobookshelf.is_enabled():
                    raise HTTPException(404, "Audiobookshelf is not configured.")
                book = await audiobookshelf.get_book(body.id)
                songs = [book] if book is not None else []

        if not songs:
            raise HTTPException(404, f"No {body.type} found.")

        if body.position == "next":
            player.queue[0:0] = songs
        else:
            player.queue.extend(songs)
        return state_of(guild)

    @app.delete("/api/guilds/{guild_id}/queue/{index}", dependencies=auth)
    async def queue_remove(guild_id: str, index: int, song_id: str) -> dict:
        guild = get_guild(guild_id)
        queue = player_of(guild).queue
        # The queue shifts whenever a track starts, so make sure the client means this very entry
        if not 0 <= index < len(queue) or queue[index].song_id != song_id:
            raise HTTPException(409, "The queue has changed.")
        del queue[index]
        return state_of(guild)

    @app.post("/api/guilds/{guild_id}/queue/move", dependencies=auth)
    async def queue_move(guild_id: str, body: QueueMoveBody) -> dict:
        guild = get_guild(guild_id)
        queue = player_of(guild).queue
        if (not 0 <= body.from_index < len(queue) or not 0 <= body.to_index < len(queue)
                or queue[body.from_index].song_id != body.song_id):
            raise HTTPException(409, "The queue has changed.")
        queue.insert(body.to_index, queue.pop(body.from_index))
        return state_of(guild)

    @app.post("/api/guilds/{guild_id}/queue/clear", dependencies=auth)
    async def queue_clear(guild_id: str) -> dict:
        guild = get_guild(guild_id)
        player_of(guild).queue.clear()
        return state_of(guild)

    @app.post("/api/guilds/{guild_id}/queue/shuffle", dependencies=auth)
    async def queue_shuffle(guild_id: str) -> dict:
        guild = get_guild(guild_id)
        random.shuffle(player_of(guild).queue)
        return state_of(guild)

    # --- Search and cover art -------------------------------------------------------------------------------------

    async def find_books(q: str, language: str | None = None) -> list[dict]:
        ''' Audiobooks matching the query. A problem with Audiobookshelf must not break the search for music '''
        if not audiobookshelf.is_enabled():
            return []
        try:
            return [book_json(book) for book in await audiobookshelf.search(q, limit=10, language=language)]
        except audiobookshelf.AudiobookshelfError as err:
            logger.warning("Searching Audiobookshelf failed: %s", audiobookshelf.mask(err.message))
            return []

    @app.get("/api/search", dependencies=auth)
    async def search(q: str = "", language: str | None = None) -> dict:
        q = q.strip()[:100]
        language = (language or "").strip()[:50] or None   # only narrows down the audiobooks
        playlists = await subsonic.get_user_playlists() or []
        playlists = [
            {
                "id": playlist["id"],
                "name": playlist.get("name", "Unknown Playlist"),
                "song_count": playlist.get("songCount", 0),
                "cover_id": playlist.get("coverArt", ""),
            }
            for playlist in playlists if q.lower() in playlist.get("name", "").lower()
        ]

        if not q:
            return {"songs": [], "albums": [], "playlists": playlists, "books": []}

        results, books = await asyncio.gather(
            subsonic.search(q, artist_count=0, album_count=8, song_count=15),
            find_books(q, language),
        )
        return {
            "songs": [song_json(song) for song in results.songs],
            "albums": [
                {"id": album.id, "name": album.name, "artist": album.artist, "year": album.year,
                 "song_count": album.song_count, "cover_id": album.cover_id}
                for album in results.albums
            ],
            "playlists": playlists,
            "books": books,
        }

    @app.get("/api/cover/{cover_id}", dependencies=auth)
    async def cover(cover_id: str) -> FileResponse:
        if not COVER_ID_PATTERN.fullmatch(cover_id):
            raise HTTPException(400, "Invalid cover id.")
        path = await subsonic.get_album_art_file(cover_id)
        return FileResponse(path, headers={"Cache-Control": "private, max-age=86400"})

    # --- Frontend -------------------------------------------------------------------------------------------------

    if FRONTEND_DIST.is_dir():
        # Registered last so that every /api route above takes precedence
        app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
    else:
        logger.warning("The web UI frontend has not been built (%s is missing). Only the API is available. "
                       "Run 'npm ci && npm run build' in webui/frontend.", FRONTEND_DIST)

        @app.get("/")
        async def frontend_missing() -> JSONResponse:
            return JSONResponse({"error": "The web UI frontend has not been built."}, status_code=404)

    return app
