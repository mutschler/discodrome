''' An extension that serves the optional web UI '''

import logging
from discord.ext import commands

from discodrome import DiscodromeClient
from util import env
from webui.api import create_app
from webui.server import WebUIServer

logger = logging.getLogger(__name__)

class WebUICog(commands.Cog):
    ''' A Cog that runs the web UI next to the bot '''

    bot: DiscodromeClient

    def __init__(self, bot: DiscodromeClient):
        self.bot = bot
        self.server: WebUIServer | None = None

    async def cog_load(self) -> None:
        if not (env.WEB_UI_PASSWORD or env.WEB_UI_ENABLED):
            logger.info("Web UI is disabled. Set WEB_UI_PASSWORD (or WEB_UI_ENABLED=true) to enable it.")
            return

        if not env.WEB_UI_PASSWORD:
            if env.WEB_UI_HOST in ("127.0.0.1", "localhost", "::1"):
                logger.warning("Web UI has no password. Anyone who can reach this machine can control the bot.")
            else:
                logger.warning("Web UI has NO PASSWORD and listens on %s. Anyone who can reach that address can control "
                               "the bot, so make sure a reverse proxy enforces authentication.", env.WEB_UI_HOST)

        self.server = WebUIServer(create_app(self.bot), env.WEB_UI_HOST, env.WEB_UI_PORT)
        self.server.start()
        logger.info("Web UI listening on http://%s:%s", env.WEB_UI_HOST, env.WEB_UI_PORT)

    async def cog_unload(self) -> None:
        if self.server is not None:
            await self.server.stop()
            self.server = None

async def setup(bot: DiscodromeClient):
    ''' Setup function for the webui.py cog '''

    await bot.add_cog(WebUICog(bot))
