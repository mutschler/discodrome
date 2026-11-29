<div align="center">
  
# <img src="resources/discodrome.png" width="32" height="32" alt="Discodrome Icon"> Discodrome

### Subsonic Compatible Discord Music Bot

[![GitHub issues](https://img.shields.io/github/issues/mutschler/discodrome.svg)](https://github.com/mutschler/discodrome/issues)
[![License](https://img.shields.io/github/license/mutschler/discodrome.svg)](https://github.com/mutschler/discodrome/blob/main/LICENSE)

A Discord music bot that seamlessly streams music from your personal music server directly to your voice channels. Works great with Navidrome and other Subsonic-compatible music servers.

</div>

---

## Commands

### Slash Commands

| Command | Description |
|---------|-------------|
| `/play` | Place a specified track, album, or playlist at the end of the queue and start playing |
| `/next` | Place a specified track next in the queue and start playing |
| `/disco` | Play an artist's entire discography |
| `/book` | Play an audiobook from Audiobookshelf and continue where you stopped (only available when [Audiobookshelf is configured](#audiobooks)) |
| `/queue` | View the current queue, with the cover of the track that is playing |
| `/clear` | Clear the current queue |
| `/shuffle` | Shuffle the current queue |
| `/skip` | Skip the current track |
| `/pause` | Pause the current track |
| `/resume` | Resume the paused track (`/play` without a query does the same) |
| `/stop` | Stop playing the current track |
| `/autoplay` | Toggle autoplay |
| `/playlists` | List available playlists |
| `/playlist` | List songs in a playlist |
| `/sync` | Sync application commnads (owner only) |

### Prefix Commands

| Command | Description |
|---------|-------------|
| `p` | Place a specified track at the end of the queue and start playing |
| `n` | Place a specified track next in the queue and start playing |
| `s` | Skip the current track |
| `q` | View the current queue |

---

## Requirements

- Docker running on an x64 or ARM device

**For non-Docker deployment or development:**
- Python 3.10 or later
- FFmpeg available in PATH

---

## Quick Start

### Step 1 — Create a Discord Bot

1. Go to the [Discord Developer Portal](https://discord.com/developers/applications)
2. Click **New Application** and give it a name
3. Navigate to the **Bot** tab and click **Add Bot**
4. Under the TOKEN section, click **Reset Token** and copy your new token
5. Enable the following Privileged Gateway Intents:
   - `MESSAGE CONTENT INTENT`
   - `SERVER MEMBERS INTENT`
   - `PRESENCE INTENT`
6. Navigate to **OAuth2 → URL Generator**
7. Select the following scopes: `bot`, `applications.commands`
8. Select bot permissions: `Send Messages`, `Connect`, `Speak`, `Use Voice Activity`, `Read Message History`, `Set Voice Channel Status`
   > **Note:** `Set Voice Channel Status` is optional. If granted, the bot shows the current track as the voice channel status (e.g. "Currently playing: Title by Artist") and clears it when playback ends. Without it, playback works normally and a warning is logged. Stage channels are not affected.
9. Copy the generated URL and paste it into your browser to invite the bot to your server

### Step 2 — Gather Required Information

- **Discord Bot Token** — from Step 1
- **Discord Server ID** — right-click your server icon and select **Copy ID** (requires Developer Mode enabled in Discord settings)
- **Your Discord User ID** — right-click your username and select **Copy ID**
- **Subsonic Server Details** — URL, username, password and auth mode for your music server
  - Use token auth mode unless you have a good reason not to

### Step 3 — Deploy with Docker

Pull the Docker image from the GitHub Container Registry:

```
docker pull ghcr.io/mutschler/discodrome:latest
```

Tagged releases are available as `ghcr.io/mutschler/discodrome:<version>` (for example `v1.2.0`), and every push to `main` is published as `unstable`.

Then run the container with the environment variables described in the Configuration section below.

---

## Configuration

### Environment Variables

| Variable | Description | Required |
|----------|-------------|----------|
| `SUBSONIC_SERVER` | URL of your Subsonic server (include http/https) | Yes |
| `SUBSONIC_USER` | Username for your Subsonic server | Yes |
| `SUBSONIC_PASSWORD` | Password or auth token for your Subsonic server | Yes |
| `SUBSONIC_AUTH_MODE` | Authentication mode: `plaintext` or `token`. Token auth is highly recommended for security. | Yes |
| `DISCORD_BOT_TOKEN` | Your Discord bot token | Yes |
| `DISCORD_OWNER_ID` | Your Discord user ID | Yes |
| `DISCORD_TEST_GUILD` | Guiold ID for testing during development. If set commands will be synced directly to this guild as well as globally. This means the commands will propagate immediately but will also be duplicated. | No |
| `BOT_STATUS` | Custom status message for the bot | No |
| `BOT_PREFIX` | Command prefix for the bot. If unset, prefix commands can still be used with an @mention. An empty string will cause all messages to be interpreted as commands. | No |
| `BOT_SEARCH_SUGGESTION_COUNT` | Number of items to display in the autocomplete menu. Defaults to 5. | No |
| `WEB_UI_PASSWORD` | Enables the [web UI](#web-ui) and sets its login password. | No |
| `WEB_UI_ENABLED` | Set to `true` to enable the web UI **without** a login, for setups where a reverse proxy handles authentication. Not needed when `WEB_UI_PASSWORD` is set. | No |
| `WEB_UI_HOST` | Address the web UI listens on. Defaults to `127.0.0.1` (this machine only). Use `0.0.0.0` in Docker. | No |
| `WEB_UI_PORT` | Port the web UI listens on. Defaults to 8080. | No |
| `ABS_SERVER` | URL of your [Audiobookshelf](https://www.audiobookshelf.org/) server (include http/https). Together with `ABS_TOKEN` this enables [audiobook playback](#audiobooks). | No |
| `ABS_TOKEN` | API token of your Audiobookshelf user | No |

### Web UI

Discodrome can serve a small web interface next to the bot. It lets you search your library, build the queue (including drag & drop reordering), control playback (play, pause, skip, stop) and send the bot into a voice channel or let it leave.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: light)" srcset="docs/webui-light.jpg">
    <img src="docs/webui-dark.jpg" alt="The Discodrome web UI with the player, the queue and a search" width="860">
  </picture>
</p>

It follows the light or dark setting of your system and works on a phone too:

<p align="center">
  <img src="docs/webui-phone-dark.png" alt="The web UI on a phone, dark theme" width="260">
  &nbsp;&nbsp;
  <img src="docs/webui-phone-light.png" alt="The web UI on a phone, light theme" width="260">
</p>

To enable it, set `WEB_UI_PASSWORD` and open `http://127.0.0.1:8080`. In Docker, also set `WEB_UI_HOST=0.0.0.0` and publish the port (`-p 8080:8080`). The official `docker-compose.yml` already maps it.

> **Security:** The password and session cookie are sent unencrypted over plain HTTP. Do not expose the web UI to the internet directly. Put it behind a reverse proxy that provides HTTPS, or keep it on a trusted network.

#### Authentication through a reverse proxy

If your reverse proxy already authenticates users (Authelia, Authentik, oauth2-proxy, basic auth, ...), leave `WEB_UI_PASSWORD` unset and set `WEB_UI_ENABLED=true` instead. The web UI then has no login of its own and the login screen and log out button are hidden.

> **Warning:** Without a password **anyone who can reach the port can control the bot**. The proxy must be the only way in: keep `WEB_UI_HOST` on `127.0.0.1`, or in Docker do not publish the port and let the proxy reach the container over a private Docker network. The bot logs a warning on startup when it runs without a password.

State-changing requests are rejected when their `Origin` header does not match the `Host` (or `X-Forwarded-Host`) header, so the proxy must pass one of them on unchanged.

Running from source needs the frontend to be built once (Node.js 20 or newer):

```
cd webui/frontend
npm ci
npm run build
```

For frontend development run `npm run dev` in the same folder. It proxies API requests to a locally running bot (set `WEB_UI_PORT` if the bot does not use port 8080). Without a build the bot still starts and only the API is available.

### Audiobooks

Besides your music server, Discodrome can play audiobooks from [Audiobookshelf](https://www.audiobookshelf.org/). Set `ABS_SERVER` and `ABS_TOKEN` to enable it; without both values nothing about audiobooks shows up.

To get a token, open Audiobookshelf, go to **Config → Users**, click your user and copy the API token. Only book libraries are used, podcast libraries are ignored.

Use `/book` and pick a book from the suggestions. You can search by title, author or series, and the optional `language` parameter narrows the search down to books in one language (the suggestions list the languages your books are set to; books without a language are left out then). The book is added to the queue like any other track, and the usual commands (`/pause`, `/skip`, `/stop`, ...) work with it:

- **Continue where you stopped:** a book starts at the position Audiobookshelf remembers, also when you listened to it in another app. A book you finished starts from the beginning.
- **Progress is reported back:** while a book plays, the position and listening time are sent to Audiobookshelf every 30 seconds, and when you pause, skip, stop or the bot leaves the channel. Pauses do not count as listening time.
- **Books with many files** play from start to finish without a gap in the queue, and the whole book counts as one track.
- **In the web UI** the search also lists audiobooks (in their own section) once Audiobookshelf is configured. Long books show their times as `h:mm:ss`.

> The bot uses your Audiobookshelf user, so playing a book changes your progress there, just as the Audiobookshelf apps do.

### Supported Subsonic Servers

- Navidrome
- Airsonic
- Subsonic
- Gonic
- Ampache (with Subsonic API enabled)
- Jellyfin (with Subsonic plugin)

---

## Contributing

Contributions are welcome. This includes:

- Reporting bugs
- Suggesting features
- Improving documentation
- Submitting fixes
- Adding new features

Please check the [GitHub Issues](https://github.com/mutschler/discodrome/issues) page before submitting new ones.

---

## License

GPL-3.0 — free to use for most purposes.

---

## Acknowledgments

This project is a fork of [Submeister](https://github.com/Gimzie/submeister) by Gimzie. Built upon their foundation with additional features and improvements while preserving the core functionality of the original.

---

<div align="center">
Forked with care by <a href="https://github.com/mutschler">mutschler</a>
</div>
