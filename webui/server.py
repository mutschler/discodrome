''' Runs the web UI inside the bot's own asyncio event loop '''

import asyncio
import contextlib
import logging

import uvicorn

logger = logging.getLogger(__name__)


class _EmbeddedServer(uvicorn.Server):
    ''' A uvicorn server that leaves signal handling to the bot.

    Uvicorn would otherwise replace the bot's SIGTERM handler (graceful shutdown) and re-raise signals on exit.
    '''

    def install_signal_handlers(self) -> None:  # uvicorn < 0.29
        pass

    @contextlib.contextmanager
    def capture_signals(self):  # uvicorn >= 0.29
        yield


class WebUIServer:
    ''' Starts and stops the FastAPI app as a task in the running event loop '''

    def __init__(self, app, host: str, port: int) -> None:
        self.host = host
        self.port = port
        config = uvicorn.Config(app, host=host, port=port, log_config=None, access_log=False)
        self._server = _EmbeddedServer(config)
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="webui-server")

    async def _run(self) -> None:
        try:
            await self._server.serve()
        except SystemExit:
            # uvicorn calls sys.exit(1) when it cannot bind; that must not take the whole bot down
            logger.error("The web UI could not start (is port %s already in use?).", self.port)
        except Exception:
            logger.exception("The web UI server crashed.")

    async def stop(self) -> None:
        if self._task is None:
            return
        self._server.should_exit = True
        try:
            await asyncio.wait_for(self._task, timeout=5)
        except asyncio.TimeoutError:
            self._task.cancel()
        self._task = None
