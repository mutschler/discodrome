''' A player object that handles playback and data for its respective guild '''

import asyncio
import discord
import os
import time

import audiobookshelf
import data
import logging

from audiobookshelf import Audiobook, AudiobookshelfError, BookSession, BookTrack
from subsonic import Song, APIError, get_random_songs, get_similar_songs, stream, get_album_art_file

logger = logging.getLogger(__name__)

# How often the progress of a playing audiobook is reported to Audiobookshelf, in seconds
PROGRESS_INTERVAL = 30


class _BookPlayback():
    ''' Bookkeeping for the audiobook that is playing right now: its session and how long it was really listened to '''

    def __init__(self, song: Audiobook, session: BookSession) -> None:
        self.song = song
        self.session = session
        self.track: BookTrack | None = None      # the file that is currently being streamed
        self.last_position = session.start_time  # last position that is known to the server
        self.task: asyncio.Task | None = None    # the periodic progress report
        self._listened = 0.0
        self._since: float | None = None         # when the current stretch of listening began, None while paused

    @property
    def duration(self) -> float:
        return self.session.duration

    @property
    def counting(self) -> bool:
        return self._since is not None

    def start_counting(self) -> None:
        if self._since is None:
            self._since = time.monotonic()

    def stop_counting(self) -> None:
        if self._since is not None:
            self._listened += time.monotonic() - self._since
            self._since = None

    def add_back_listened(self, seconds: float) -> None:
        ''' Keeps listening time that could not be reported, so the next report includes it '''
        self._listened += seconds

    def take_listened(self) -> float:
        ''' The seconds listened since the last call. Pauses, and the time a seek takes, do not count '''
        now = time.monotonic()
        total = self._listened + (now - self._since if self._since is not None else 0.0)
        self._listened = 0.0
        if self._since is not None:
            self._since = now
        return total

class Player():
    ''' Class that represents an audio player '''
    def __init__(self) -> None:
        self._data = {
            "current-song": None,
            "queue": [],
            "channel": None,
        }
        self._player_loop = None
        self._stopped = False

        # Every stream_track() call gets its own generation. The "playback finished" callback of an older
        # generation is stale (the track was replaced, e.g. by a seek) and must not touch the queue.
        self._generation = 0

        # Playback position clock: where the current ffmpeg process started within the song, and when it
        # was last (re)started. `_resumed_at` is None while paused or when nothing is playing.
        self._position_offset = 0.0
        self._resumed_at: float | None = None

        # The audiobook that is playing (if any), and the background tasks that talk to Audiobookshelf
        self._book: _BookPlayback | None = None
        self._tasks: set[asyncio.Task] = set()

    @property
    def current_song(self) -> Song:
        '''The current song'''
        return self._data["current-song"]

    @current_song.setter
    def current_song(self, song: Song) -> None:
        self._data["current-song"] = song
        # A different song starts at the beginning; the clock runs once its stream actually starts
        self._position_offset = 0.0
        self._resumed_at = None

    @property
    def current_position(self) -> float:
        ''' The current position within the current song, in seconds. '''
        song = self.current_song
        if song is None:
            return 0.0
        position = self._position_offset
        if self._resumed_at is not None:
            position += time.monotonic() - self._resumed_at
        return max(0.0, min(position, float(song.duration)))

    def _clock_start(self, offset: float) -> None:
        ''' Starts the position clock at `offset` seconds '''
        self._position_offset = float(offset)
        self._resumed_at = time.monotonic()

    def _clock_freeze(self) -> None:
        ''' Stops the position clock, keeping the current position '''
        if self._resumed_at is not None:
            self._position_offset += time.monotonic() - self._resumed_at
            self._resumed_at = None

    def _clock_resume(self) -> None:
        ''' Lets a frozen position clock run again '''
        if self._resumed_at is None:
            self._resumed_at = time.monotonic()

    @property
    def queue(self) -> list[Song]:
        ''' The current audio queue. '''
        return self._data["queue"]

    @queue.setter
    def queue(self, value: list) -> None:
        self._data["queue"] = value

    @property
    def player_loop(self) -> asyncio.AbstractEventLoop:
        ''' The player loop '''
        return self._player_loop
    
    @player_loop.setter
    def player_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._player_loop = loop

    @property
    def channel(self) -> discord.TextChannel:
        ''' The text channel to send player notifications to '''
        return self._data["channel"]

    @channel.setter
    def channel(self, channel: discord.TextChannel) -> None:
        self._data["channel"] = channel

    async def _send(self, title: str, description: str = None, thumbnail: str = None) -> None:
        ''' Sends a notification embed to the player's channel '''
        if self.channel is None:
            logger.warning("Cannot send player notification: no channel set")
            return
        embed = discord.Embed(color=discord.Color(0x50C470), title=title, description=description)
        file = discord.utils.MISSING
        if thumbnail is not None:
            try:
                file = discord.File(thumbnail, filename="image.png")
                embed.set_thumbnail(url="attachment://image.png")
                logger.info("Attaching the cover %s (%s bytes) to the message '%s'", thumbnail, os.path.getsize(thumbnail), title)
            except Exception as e:
                logger.error(f"Failed to attach thumbnail {thumbnail}: {e}")
        # A message that cannot be posted (for example because the bot may not write in that channel) must never stop the music
        try:
            await self.channel.send(file=file, embed=embed)
        except discord.Forbidden:
            logger.warning("Cannot post the message '%s' in '%s': the bot is not allowed to send messages there.", title, getattr(self.channel, "name", self.channel))
        except discord.HTTPException as e:
            logger.warning("Could not post the message '%s': %s", title, e)

    async def _set_voice_status(self, updated_status: str | None, voice_client: discord.VoiceClient) -> None:
        ''' Sets the status of the current voice channel'''
        if not isinstance(voice_client.channel, discord.VoiceChannel):
            '''
            Stick to voice channels, since stage channels generally have a specific purpose that the server moderation team might not want.
            '''
            return 
        #Get voice channel
        current_channel : discord.VoiceChannel = voice_client.channel
        if updated_status is not None:
            updated_status = updated_status[:500]

        # The status is purely cosmetic, so a failure must never interrupt playback
        try:
            await current_channel.edit(status=updated_status)
        except discord.Forbidden:
            logger.warning("Cannot set voice channel status: missing 'Set Voice Channel Status' permission")
        except discord.HTTPException as e:
            logger.warning("Failed to set voice channel status: %s", e)
        except Exception as e:
            logger.error("Unexpected error while setting voice channel status: %s", e)


    # --- Audiobooks ---------------------------------------------------------------------------------------------------

    def _schedule(self, coroutine) -> None:
        ''' Runs a coroutine in the background without blocking the caller. The task is kept so it is not garbage collected '''
        try:
            task = asyncio.get_running_loop().create_task(coroutine)
        except RuntimeError:
            coroutine.close()
            logger.warning("No event loop is running, cannot talk to Audiobookshelf in the background.")
            return
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def flush(self, timeout: float = 5) -> None:
        ''' Waits until the pending background work (progress reports) is done '''
        if self._tasks:
            await asyncio.wait(list(self._tasks), timeout=timeout)

    async def _resolve_book_stream(self, song: Audiobook, start: int | None) -> tuple[str, float, float]:
        ''' Works out which file of the book to stream. Returns (url, offset within that file, start within the book).

        A start of None opens a fresh session at the position Audiobookshelf remembers. An explicit start (a seek, or the
        next file of the same book) keeps using the session that is already open. '''
        book = self._book
        if start is None or book is None or book.song.song_id != song.song_id:
            self._end_book()
            session = await audiobookshelf.start_session(song.item_id)
            book = self._book = _BookPlayback(song, session)
            if start is None:
                start = session.start_time

        track, offset = book.session.locate(start)
        book.track = track
        return track.url, offset, start

    def _ensure_progress_loop(self, book: _BookPlayback) -> None:
        if book.task is None or book.task.done():
            book.task = asyncio.get_running_loop().create_task(self._progress_loop(book))

    async def _progress_loop(self, book: _BookPlayback) -> None:
        ''' Reports the position to Audiobookshelf every now and then while the book is playing '''
        while self._book is book:
            await asyncio.sleep(PROGRESS_INTERVAL)
            if self._book is book and book.counting:
                await self._sync_book(book)

    async def _sync_book(self, book: _BookPlayback) -> None:
        ''' Reports the current position. Never raises: the progress is nice to have, playback must not suffer '''
        song = self.current_song
        if self._book is not book or song is None or song.song_id != book.song.song_id:
            return

        position = self.current_position
        listened = book.take_listened()
        book.last_position = position
        try:
            try:
                await audiobookshelf.sync_session(book.session.session_id, position, listened, book.duration)
            except AudiobookshelfError as err:
                # The server no longer knows the session (it was closed, expired, or replaced by another client)
                if err.status != 404 or not await self._reopen_session(book):
                    raise
                await audiobookshelf.sync_session(book.session.session_id, position, listened, book.duration)
        except AudiobookshelfError as err:
            # The listening time can only be reported through the session, so keep it for the next successful sync.
            # The position itself is saved directly, so it is not lost even if the session is gone.
            book.add_back_listened(listened)
            logger.warning("Could not sync the audiobook progress, writing it directly instead: %s", audiobookshelf.mask(err.message))
            try:
                await audiobookshelf.patch_progress(book.session.item_id, position, book.duration)
            except AudiobookshelfError as err2:
                logger.warning("Could not save the audiobook progress either: %s", audiobookshelf.mask(err2.message))

    async def _reopen_session(self, book: _BookPlayback) -> bool:
        ''' Opens a new session for a book whose session the server dropped, so that the listening time keeps counting.
        The files of the book stay as they are, only the session id changes. Returns False if that did not work '''
        try:
            fresh = await audiobookshelf.start_session(book.session.item_id)
        except AudiobookshelfError as err:
            logger.warning("Could not open a new audiobook session: %s", audiobookshelf.mask(err.message))
            return False
        logger.info("The audiobook session was gone on the server, a new one was opened.")
        book.session.session_id = fresh.session_id
        return True

    def _end_book(self, position: float | None = None, finished: bool = False) -> None:
        ''' Ends the audiobook session. The server is told in the background, so this can be called from anywhere.

        `position` is where the user stopped (the last known one if left out), `finished` marks the book as completely listened to. '''
        book, self._book = self._book, None
        if book is None:
            return
        if book.task is not None:
            book.task.cancel()
        book.stop_counting()
        listened = book.take_listened()
        self._schedule(self._close_book(book, book.last_position if position is None else position, listened, finished))

    async def _close_book(self, book: _BookPlayback, position: float, listened: float, finished: bool) -> None:
        item_id = book.session.item_id
        if finished:
            position = book.duration
        try:
            try:
                await audiobookshelf.close_session(book.session.session_id, position, listened, book.duration)
            except AudiobookshelfError as err:
                # A session the server dropped cannot be closed. Open a new one so the listening time still counts
                if err.status != 404 or not await self._reopen_session(book):
                    raise
                await audiobookshelf.close_session(book.session.session_id, position, listened, book.duration)
            if finished:
                await audiobookshelf.patch_progress(item_id, position, book.duration, finished=True)
        except AudiobookshelfError as err:
            logger.warning("Could not close the audiobook session, writing the progress directly instead: %s", audiobookshelf.mask(err.message))
            try:
                await audiobookshelf.patch_progress(item_id, position, book.duration, finished=True if finished else None)
            except AudiobookshelfError as err2:
                logger.warning("Could not save the audiobook progress either: %s", audiobookshelf.mask(err2.message))

    async def shutdown_playback(self) -> None:
        ''' Reports the progress of a playing audiobook and waits for it. For when the bot leaves the channel or shuts down '''
        self._end_book(self.current_position if self.current_song is not None else None)
        await self.flush()

    async def stream_track(self, song: Song, voice_client: discord.VoiceClient, start: int | None = None) -> None:
        ''' Streams a track from the Subsonic server (or an audiobook from Audiobookshelf) to a connected voice channel,
        and updates guild data accordingly.

        `start` is the position in seconds to begin playback at (used for seeking). For an audiobook, None means: continue
        where Audiobookshelf says the user stopped listening; for a song it means the beginning. '''

        is_book = isinstance(song, Audiobook)

        # Make sure the voice client is available and connected
        if voice_client is None:
            await self._send("Error", "Not currently connected to a voice channel.")
            return

        # Check if the voice client is still connected
        if not voice_client.is_connected():
            logger.error("Voice client is not connected")
            await self._send("Error", "Voice connection was lost. Please try again.")
            return

        # Make sure the bot isn't already playing music
        if voice_client.is_playing():
            await self._send("Error", "Already playing.")
            return

        started = False
        try:
            # Get the stream from the music server, using the provided song's ID
            try:
                if is_book:
                    stream_url, offset, start = await self._resolve_book_stream(song, start)
                    auth_option = f"{audiobookshelf.ffmpeg_auth_option()} "
                else:
                    start = start or 0
                    stream_url = await stream(song.song_id)
                    offset = start
                    auth_option = ""

                if not stream_url:
                    logger.error("Failed to get stream URL")
                    await self._send("Error", "Failed to get audio stream. Please try again.")
                    return

                # -ss has to come before -i so that ffmpeg seeks in the input instead of decoding up to that point
                seek_option = f"-ss {int(offset)} " if offset > 0 else ""
                ffmpeg_options = {"before_options": f"{auth_option}{seek_option}-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
                                   "options": "-filter:a volume=replaygain=track"}
                audio_src = discord.FFmpegOpusAudio(stream_url, **ffmpeg_options)
            except APIError as err:
                logger.error(f"API Error streaming song, Code {err.errorcode}: {err.message}")
                await self._send("Error", f"API error while streaming song: {err.message}")
                return
            except AudiobookshelfError as err:
                logger.error("Audiobookshelf error while streaming: %s", audiobookshelf.mask(err.message))
                await self._send("Error", f"Audiobookshelf error: {audiobookshelf.mask(err.message)}")
                return
            except Exception as e:
                logger.error(f"Unexpected error getting audio stream: {audiobookshelf.mask(str(e))}")
                await self._send("Error", "An error occurred while preparing the audio. Please try again.")
                return

            # Begin playing the song
            loop = asyncio.get_running_loop()
            self.player_loop = loop

            # Handle playback finished
            self._generation += 1
            generation = self._generation

            async def playback_finished(error):
                # A newer stream has replaced this one (seek): leave status, clock and queue alone
                if generation != self._generation:
                    logger.debug("Ignoring the end of a replaced stream.")
                    return

                #Reset the status
                await self._set_voice_status(updated_status=None, voice_client=voice_client)
                if error:
                    logger.error(f"An error occurred while playing the audio: {error}")
                    if is_book:
                        self._end_book(self.current_position)
                    return

                if self._stopped:
                    logger.debug("Playback stopped intentionally, not advancing queue.")
                    self._stopped = False
                    return

                # A book may consist of several files: when one ends, the next one of the same book follows
                # without touching the queue. After the last file the book counts as finished.
                if is_book:
                    book = self._book
                    next_track = book.session.next_track(book.track) if book is not None and book.track is not None else None
                    if next_track is not None and voice_client and voice_client.is_connected():
                        logger.debug("Continuing with the next file of the audiobook.")
                        await self.stream_track(song, voice_client, start=next_track.start)
                        return
                    self._end_book(song.duration, finished=True)

                logger.debug("Playback finished.")
                try:
                    # Only proceed if voice client is still connected
                    if voice_client and voice_client.is_connected():
                        await self.play_audio_queue(voice_client)
                    else:
                        logger.warning("Voice client disconnected, cannot continue queue playback")
                except Exception as e:
                    logger.error(f"Failed to schedule play_audio_queue: {e}")

            # Try to play the audio with retry logic
            max_attempts = 3
            attempt = 0

            while attempt < max_attempts:
                try:
                    # Check again if voice client is still connected before playing
                    if not voice_client.is_connected():
                        logger.error("Voice client disconnected before playing")
                        await self._send("Error", "Voice connection was lost. Please try again.")
                        return
                    await self._set_voice_status(updated_status=f"Currently playing: {song.title} by {song.artist}", voice_client=voice_client)
                    voice_client.play(audio_src, after=lambda e: loop.create_task(playback_finished(e)))
                    started = True
                    self._clock_start(start)
                    if is_book and self._book is not None:
                        self._book.start_counting()
                        self._ensure_progress_loop(self._book)
                    logger.info(f"Started playing: {song.title} by {song.artist}" + (f" (from {int(start)}s)" if start > 0 else ""))
                    return  # Success, exit the function
                except discord.ClientException as e:
                    logger.error(f"Discord client exception while playing audio (attempt {attempt+1}): {e}")
                    attempt += 1
                    if attempt >= max_attempts:
                        await self._send("Error", "Failed to play audio after multiple attempts. Please try again.")
                        return
                    await asyncio.sleep(1)  # Wait before retrying
                except Exception as err:
                    logger.error(f"An error occurred while playing the audio: {audiobookshelf.mask(str(err))}")
                    await self._send("Error", "An error occurred while playing the audio. Please try again.")
                    return
        finally:
            # Nothing is playing, so the audiobook session that was opened for it must not stay around
            if is_book and not started:
                self._end_book()


    async def handle_autoplay(self, prev_song_id: str=None) -> bool:
        ''' Handles populating the queue when autoplay is enabled '''

        autoplay_mode = data.guild_properties(self.channel.guild.id).autoplay_mode
        queue = data.guild_data(self.channel.guild.id).player.queue
        logger.debug("Handling autoplay...")
        logger.debug(f"Autoplay mode: {autoplay_mode}")
        logger.debug(f"Queue: {queue}")
        # If queue is notempty or autoplay is disabled, don't handle autoplay
        if queue != [] or autoplay_mode is data.AutoplayMode.NONE:
            return False

        # If there was no previous song provided, we default back to selecting a random song
        if prev_song_id is None:
            autoplay_mode = data.AutoplayMode.RANDOM
            logging.info("No previous song ID provided. Defaulting to random.")

        songs = []

        try:
            match autoplay_mode:
                case data.AutoplayMode.RANDOM:
                    songs = await get_random_songs(size=1)
                case data.AutoplayMode.SIMILAR:
                    logger.debug(f"Prev song ID: {prev_song_id}")
                    songs = await get_similar_songs(song_id=prev_song_id, count=1)

        except APIError as err:
            logging.error(f"API Error fetching song for autoplay, Code {err.errorcode}: {err.message}")
        
        logger.debug(f"Autoplay song: {songs}")

        # If there's no match, throw an error
        if len(songs) == 0:
            await self._send("Error", "Failed to obtain a song for autoplay.")
            return False
        
        self.queue.append(songs[0])
        return True

    async def play_audio_queue(self, voice_client: discord.VoiceClient) -> None:
        ''' Plays the audio queue '''

        # Check if the bot is connected to a voice channel; it's the caller's responsibility to open a voice channel
        if voice_client is None:
            await self._send("Error", "Not currently connected to a voice channel.")
            return

        # Check if the bot is already playing something (a paused track still counts)
        if voice_client.is_playing() or voice_client.is_paused():
            return

        # Check if the queue contains songs
        if self.queue != []:
            # Pop the first item from the queue and stream the track
            song = self.queue.pop(0)
            self.current_song = song
            cover_art = await get_album_art_file(song.cover_id)
            desc = f"**{song.title}** - *{song.artist}*\n{song.album} ({song.duration_printable})"
            await self._send("Now Playing:", desc, cover_art)
            await self.stream_track(song, voice_client)
        else:
            logger.debug("Queue is empty.")
            logger.debug("Current song: %s", self.current_song)
            if self.current_song is not None:
                prev_song_id = self.current_song.song_id
                self.current_song = None
            else:
                prev_song_id = None
            # Handle autoplay if queue is empty
            if await self.handle_autoplay(prev_song_id=prev_song_id):
                await self.play_audio_queue(voice_client)
                return
            # If the queue is empty, playback has ended; we should let the user know
            await self._send("Playback ended")


    def stop(self, voice_client: discord.VoiceClient) -> None:
        ''' Stops playback without advancing the queue '''
        position = self.current_position if self.current_song is not None else None
        self._stopped = True
        self.current_song = None
        self._end_book(position)
        voice_client.stop()

    async def pause(self, voice_client: discord.VoiceClient) -> bool:
        ''' Pauses the current track. Returns False if nothing was playing '''
        if voice_client is None or not voice_client.is_playing():
            return False
        voice_client.pause()
        self._clock_freeze()
        if self._book is not None:
            # Tell Audiobookshelf where the listener paused, so it is right even if the bot never comes back
            self._book.stop_counting()
            self._schedule(self._sync_book(self._book))
        if self.current_song is not None:
            await self._set_voice_status(updated_status=f"Paused: {self.current_song.title} by {self.current_song.artist}", voice_client=voice_client)
        return True

    async def resume(self, voice_client: discord.VoiceClient) -> bool:
        ''' Resumes a paused track. Returns False if playback was not paused '''
        if voice_client is None or not voice_client.is_paused():
            return False
        voice_client.resume()
        self._clock_resume()
        if self._book is not None:
            self._book.start_counting()
        if self.current_song is not None:
            await self._set_voice_status(updated_status=f"Currently playing: {self.current_song.title} by {self.current_song.artist}", voice_client=voice_client)
        return True

    async def seek(self, voice_client: discord.VoiceClient, seconds: float) -> bool:
        ''' Jumps to a position within the current track. Returns False if nothing is playing.

        discord.py cannot seek, so the stream is restarted with ffmpeg beginning at the new position. A paused
        track stays paused. '''

        song = self.current_song
        if voice_client is None or song is None or not (voice_client.is_playing() or voice_client.is_paused()):
            return False

        was_paused = voice_client.is_paused()
        target = int(max(0, min(seconds, song.duration - 1)))

        # Replace the stream. Bumping the generation first makes the end of the old stream a no-op,
        # otherwise it would advance the queue to the next track.
        self._generation += 1
        if self._book is not None:
            self._book.stop_counting()  # the restart is not listening time
        voice_client.stop()
        await self.stream_track(song, voice_client, start=target)

        if was_paused and voice_client.is_playing():
            await self.pause(voice_client)
        elif self._book is not None:
            # Report the new position right away
            self._schedule(self._sync_book(self._book))
        return True

    async def skip_track(self, voice_client: discord.VoiceClient) -> None:
        ''' Skips the current track and plays the next one in the queue '''

        # Check if the bot is connected to a voice channel; it's the caller's responsibility to open a voice channel
        if voice_client is None:
            await self._send("Error", "Not currently connected to a voice channel.")
            return
        logger.debug("Skipping track...")
        # Check if the bot is playing something (a paused track can be skipped too)
        if voice_client.is_playing() or voice_client.is_paused():
            # Remember where an audiobook was left before the next track replaces it
            self._end_book(self.current_position if self.current_song is not None else None)
            voice_client.stop()
            await self._send("Skipped track")
        else:
            await self._send("Error", "No track is playing.")


