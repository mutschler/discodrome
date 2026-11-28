''' An extension with the command for playing audiobooks from Audiobookshelf.

It is only registered when Audiobookshelf is configured, otherwise the command does not exist at all. '''

import asyncio
import logging

from discord import app_commands, Interaction
from discord.ext import commands

import audiobookshelf
import data
import ui

from discodrome import DiscodromeClient

logger = logging.getLogger(__name__)

# Discord gives an autocomplete 3 seconds to answer, so searching must not take longer than that
AUTOCOMPLETE_TIMEOUT = 2.5

# Discord shows at most 25 suggestions
MAX_SUGGESTIONS = 25


class AudiobooksCog(commands.Cog):
    ''' A Cog containing the audiobook command '''

    bot : DiscodromeClient

    def __init__(self, bot: DiscodromeClient):
        self.bot = bot

    async def book_autocomplete(self, interaction: Interaction, current: str) -> list[app_commands.Choice]:
        ''' Suggests audiobooks while typing. The value of a choice is the id of the book in Audiobookshelf.

        A language that was already chosen narrows the suggestions down. Without one, each suggestion shows its language. '''
        if len(current.strip()) < 2:
            return []
        language = getattr(getattr(interaction, "namespace", None), "language", None) or None
        try:
            books = await asyncio.wait_for(audiobookshelf.search(current, limit=MAX_SUGGESTIONS, language=language), timeout=AUTOCOMPLETE_TIMEOUT)
        except (asyncio.TimeoutError, audiobookshelf.AudiobookshelfError):
            return []
        return [
            app_commands.Choice(name=self._label(book, show_language=not language), value=book.item_id)
            for book in books
        ]

    @staticmethod
    def _label(book: audiobookshelf.Audiobook, *, show_language: bool) -> str:
        ''' "Title - Author (Language)", cut to the 100 characters Discord allows. The title is shortened first '''
        suffix = f" - {book.artist}" + (f" ({book.language})" if show_language and book.language else "")
        room = 100 - len(suffix)
        title = book.title if len(book.title) <= room else book.title[:max(room - 1, 1)] + "…"
        return (title + suffix)[:100]

    async def language_autocomplete(self, interaction: Interaction, current: str) -> list[app_commands.Choice]:
        ''' Suggests the languages the books in Audiobookshelf are set to '''
        try:
            languages = await asyncio.wait_for(audiobookshelf.list_languages(), timeout=AUTOCOMPLETE_TIMEOUT)
        except (asyncio.TimeoutError, audiobookshelf.AudiobookshelfError):
            return []
        return [
            app_commands.Choice(name=language[:100], value=language[:100])
            for language in languages if current.strip().lower() in language.lower()
        ][:MAX_SUGGESTIONS]

    @app_commands.command(name="book", description="Plays an audiobook from Audiobookshelf and continues where you stopped")
    @app_commands.describe(query="Title, author or series of the audiobook", language="Only look for books in this language")
    @app_commands.autocomplete(query=book_autocomplete, language=language_autocomplete)
    async def book(self, interaction: Interaction, query: str, language: str | None = None) -> None:
        ''' Adds an audiobook to the queue and starts playing it '''

        if interaction.user.voice is None:
            await ui.ErrMsg.user_not_in_voice_channel(interaction)
            return

        # Searching and joining the voice channel can take longer than the 3 seconds Discord allows for a reply
        await interaction.response.defer()

        try:
            # A choice from the suggestions carries the id of the book, anything else is a search
            book = None
            if audiobookshelf.looks_like_item_id(query):
                book = await audiobookshelf.get_book(query.strip())
            if book is None:
                found = await audiobookshelf.search(query, limit=1, language=language)
                book = found[0] if found else None
        except audiobookshelf.AudiobookshelfError as err:
            logger.error("Audiobookshelf error while looking for a book: %s", audiobookshelf.mask(err.message))
            await ui.ErrMsg.msg(interaction, "Could not reach Audiobookshelf. Please try again later.")
            return

        if book is None:
            where = f" in **{language}**" if language else ""
            await ui.ErrMsg.msg(interaction, f"No audiobook found for **{query}**{where}.")
            return

        # Joining a channel is shared with the music commands
        music = self.bot.get_cog("MusicCog")
        if music is None:
            await ui.ErrMsg.msg(interaction, "The music commands are not loaded, so I cannot join a voice channel.")
            return
        voice_client = await music.get_voice_client(interaction, should_connect=True)
        if voice_client is None:
            return

        player = data.guild_data(interaction.guild_id).player
        player.channel = interaction.channel
        player.queue.append(book)

        await ui.SysMsg.added_book_to_queue(interaction, book)
        await player.play_audio_queue(voice_client)

    @book.error
    async def book_error(self, ctx, error):
        logging.error(f"An error occurred while playing an audiobook: {audiobookshelf.mask(str(error))}")
        await ui.ErrMsg.msg(ctx, "An unknown error has occurred and has been logged to console. Please contact an administrator.")


async def setup(bot: DiscodromeClient):
    ''' Setup function for the audiobooks.py cog '''

    if not audiobookshelf.is_enabled():
        logger.info("Audiobookshelf is not configured (ABS_SERVER and ABS_TOKEN), the /book command is not available.")
        return

    await bot.add_cog(AudiobooksCog(bot))
