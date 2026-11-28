import os

from typing import Final
from dotenv import load_dotenv

load_dotenv(os.path.relpath("data.env"))

DISCORD_BOT_TOKEN: Final[str] = os.getenv("DISCORD_BOT_TOKEN")
DISCORD_TEST_GUILD: Final[str] = os.getenv("DISCORD_TEST_GUILD")
DISCORD_OWNER_ID: Final[int] = int(os.getenv("DISCORD_OWNER_ID"))

SUBSONIC_SERVER: Final[str] = os.getenv("SUBSONIC_SERVER")
SUBSONIC_USER: Final[str] = os.getenv("SUBSONIC_USER")
SUBSONIC_PASSWORD: Final[str] = os.getenv("SUBSONIC_PASSWORD")
SUBSONIC_AUTH_MODE: Final[str] = os.getenv("SUBSONIC_AUTH_MODE")

BOT_STATUS: Final[str] = os.getenv("BOT_STATUS")
BOT_PREFIX: Final[str] = os.getenv("BOT_PREFIX")
BOT_SEARCH_SUGGESTION_COUNT: Final[int] = int(os.getenv("BOT_SEARCH_SUGGESTION_COUNT", 5))

# Optional web UI. It is started when WEB_UI_PASSWORD is set, or when WEB_UI_ENABLED is true.
# Without a password there is no login at all, so authentication must be handled by a reverse proxy.
WEB_UI_PASSWORD: Final[str | None] = os.getenv("WEB_UI_PASSWORD") or None
WEB_UI_ENABLED: Final[bool] = (os.getenv("WEB_UI_ENABLED") or "").strip().lower() in ("1", "true", "yes", "on")
WEB_UI_HOST: Final[str] = os.getenv("WEB_UI_HOST") or "127.0.0.1"
WEB_UI_PORT: Final[int] = int(os.getenv("WEB_UI_PORT") or 8080)

# Optional Audiobookshelf integration (audiobooks). Active only when both values are set.
ABS_SERVER: Final[str | None] = (os.getenv("ABS_SERVER") or "").strip().rstrip("/") or None
ABS_TOKEN: Final[str | None] = (os.getenv("ABS_TOKEN") or "").strip() or None
