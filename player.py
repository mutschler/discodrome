''' A player object that handles playback and data for its respective guild '''

import asyncio
import discord
import time

import data
import logging

from subsonic import Song, APIError, get_random_songs, get_similar_songs, stream, get_album_art_file

logger = logging.getLogger(__name__)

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
            except Exception as e:
                logger.error(f"Failed to attach thumbnail: {e}")
        await self.channel.send(file=file, embed=embed)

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


    async def stream_track(self, song: Song, voice_client: discord.VoiceClient, start: int = 0) -> None:
        ''' Streams a track from the Subsonic server to a connected voice channel, and updates guild data accordingly.

        `start` is the position in seconds to begin playback at (used for seeking). '''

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

        # Get the stream from the Subsonic server, using the provided song's ID
        # -ss has to come before -i so that ffmpeg seeks in the input instead of decoding up to that point
        seek_option = f"-ss {int(start)} " if start > 0 else ""
        ffmpeg_options = {"before_options": f"{seek_option}-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
                           "options": "-filter:a volume=replaygain=track"}

        try:
            stream_url = await stream(song.song_id)
            if not stream_url:
                logger.error("Failed to get stream URL")
                await self._send("Error", "Failed to get audio stream. Please try again.")
                return

            audio_src = discord.FFmpegOpusAudio(stream_url, **ffmpeg_options)
        except APIError as err:
            logger.error(f"API Error streaming song, Code {err.errorcode}: {err.message}")
            await self._send("Error", f"API error while streaming song: {err.message}")
            return
        except Exception as e:
            logger.error(f"Unexpected error getting audio stream: {e}")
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
                return

            if self._stopped:
                logger.debug("Playback stopped intentionally, not advancing queue.")
                self._stopped = False
                return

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
                self._clock_start(start)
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
                logger.error(f"An error occurred while playing the audio: {err}")
                await self._send("Error", "An error occurred while playing the audio. Please try again.")
                return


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
        self._stopped = True
        self.current_song = None
        voice_client.stop()

    async def pause(self, voice_client: discord.VoiceClient) -> bool:
        ''' Pauses the current track. Returns False if nothing was playing '''
        if voice_client is None or not voice_client.is_playing():
            return False
        voice_client.pause()
        self._clock_freeze()
        if self.current_song is not None:
            await self._set_voice_status(updated_status=f"Paused: {self.current_song.title} by {self.current_song.artist}", voice_client=voice_client)
        return True

    async def resume(self, voice_client: discord.VoiceClient) -> bool:
        ''' Resumes a paused track. Returns False if playback was not paused '''
        if voice_client is None or not voice_client.is_paused():
            return False
        voice_client.resume()
        self._clock_resume()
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
        voice_client.stop()
        await self.stream_track(song, voice_client, start=target)

        if was_paused and voice_client.is_playing():
            await self.pause(voice_client)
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
            voice_client.stop()
            await self._send("Skipped track")
        else:
            await self._send("Error", "No track is playing.")


