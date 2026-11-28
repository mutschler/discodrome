import { useCallback, useEffect, useRef, useState } from "react";
import { arrayMove } from "@dnd-kit/sortable";
import { api, ApiError } from "./api";
import type { GuildInfo, PlayerState, QueueItemType, QueuePosition } from "./types";
import { Login } from "./components/Login";
import { NowPlaying } from "./components/NowPlaying";
import { Queue } from "./components/Queue";
import { Search } from "./components/Search";
import { VoiceControls } from "./components/VoiceControls";

const POLL_INTERVAL_MS = 2000;
const GUILD_REFRESH_MS = 30000;
const GUILD_STORAGE_KEY = "discodrome.guild";

interface Toast {
  kind: "error" | "info";
  text: string;
}

function rememberedGuild(): string | null {
  try {
    return localStorage.getItem(GUILD_STORAGE_KEY);
  } catch {
    return null;
  }
}

export default function App() {
  const [authed, setAuthed] = useState<boolean | null>(null);
  // False when the bot runs without a password (authentication is then done by a reverse proxy)
  const [authRequired, setAuthRequired] = useState(true);
  const [guilds, setGuilds] = useState<GuildInfo[]>([]);
  const [guildId, setGuildId] = useState<string | null>(rememberedGuild());
  const [state, setState] = useState<PlayerState | null>(null);
  const [toast, setToast] = useState<Toast | null>(null);

  // Number of actions in flight. While > 0 polling results are discarded so they cannot undo an optimistic update.
  const pending = useRef(0);

  const showError = useCallback((text: string) => setToast({ kind: "error", text }), []);
  const handleUnauthorized = useCallback(() => setAuthed(false), []);

  const handleError = useCallback(
    (err: unknown) => {
      if (err instanceof ApiError && err.status === 401) {
        handleUnauthorized();
        return;
      }
      showError(err instanceof Error ? err.message : "Something went wrong.");
    },
    [handleUnauthorized, showError],
  );

  // Toasts disappear on their own
  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(null), 4000);
    return () => window.clearTimeout(timer);
  }, [toast]);

  // Is there a valid session already?
  useEffect(() => {
    api
      .session()
      .then((session) => {
        setAuthRequired(session.auth_required);
        setAuthed(true);
      })
      .catch(() => setAuthed(false));
  }, []);

  const loadGuilds = useCallback(async () => {
    try {
      const list = await api.guilds();
      setGuilds(list);
      setGuildId((current) => (list.some((g) => g.id === current) ? current : (list[0]?.id ?? null)));
    } catch (err) {
      handleError(err);
    }
  }, [handleError]);

  useEffect(() => {
    if (!authed) return;
    void loadGuilds();
    const timer = window.setInterval(loadGuilds, GUILD_REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [authed, loadGuilds]);

  const refresh = useCallback(async () => {
    if (!guildId) return;
    try {
      const fresh = await api.state(guildId);
      if (pending.current === 0) setState(fresh);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) handleUnauthorized();
    }
  }, [guildId, handleUnauthorized]);

  // Poll the player state of the selected server
  useEffect(() => {
    if (!authed || !guildId) return;
    setState(null);
    void refresh();
    const timer = window.setInterval(refresh, POLL_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [authed, guildId, refresh]);

  function selectGuild(id: string) {
    setGuildId(id);
    try {
      localStorage.setItem(GUILD_STORAGE_KEY, id);
    } catch {
      // remembering the server is only a convenience
    }
  }

  /** Runs an action, shows its resulting state and recovers from errors by reloading the state. */
  async function run(task: (id: string) => Promise<PlayerState>, notice?: string) {
    if (!guildId) return;
    pending.current++;
    let failed = false;
    try {
      setState(await task(guildId));
      if (notice) setToast({ kind: "info", text: notice });
    } catch (err) {
      failed = true;
      handleError(err);
    } finally {
      pending.current--;
    }
    if (failed) void refresh();
  }

  async function moveQueueItem(from: number, to: number) {
    const song = state?.queue[from];
    if (!song) return;
    // Show the new order right away; the server's answer (or a reload after a conflict) replaces it
    setState((current) => (current ? { ...current, queue: arrayMove(current.queue, from, to) } : current));
    await run((id) => api.queueMove(id, from, to, song.id));
  }

  async function removeQueueItem(index: number) {
    const song = state?.queue[index];
    if (!song) return;
    await run((id) => api.queueRemove(id, index, song.id));
  }

  const addToQueue = (type: QueueItemType, itemId: string, position: QueuePosition) =>
    run(
      (id) => api.queueAdd(id, type, itemId, position),
      position === "next" ? "Added as next" : "Added to the queue",
    );

  async function logout() {
    await api.logout().catch(() => undefined);
    setState(null);
    setAuthed(false);
  }

  if (authed === null) return null;
  if (!authed) return <Login onLoggedIn={() => setAuthed(true)} />;

  const guild = guilds.find((g) => g.id === guildId) ?? null;

  return (
    <>
      <header className="topbar">
        <h1>Discodrome</h1>
        <div className="row">
          {guilds.length > 1 && (
            <select aria-label="Server" value={guildId ?? ""} onChange={(event) => selectGuild(event.target.value)}>
              {guilds.map((g) => (
                <option key={g.id} value={g.id}>
                  {g.name}
                </option>
              ))}
            </select>
          )}
          {guilds.length === 1 && <span className="muted">{guilds[0].name}</span>}
          {authRequired && <button onClick={logout}>Log out</button>}
        </div>
      </header>

      {guild === null ? (
        <p className="muted empty">The bot is not in any server.</p>
      ) : (
        <main className="layout">
          <div className="column">
            <VoiceControls
              guild={guild}
              state={state}
              onJoin={(channelId) => run((id) => api.join(id, channelId)).then(loadGuilds)}
              onLeave={() => run((id) => api.leave(id)).then(loadGuilds)}
            />
            <NowPlaying
              state={state}
              onPlay={() => run((id) => api.control(id, "play"))}
              onPause={() => run((id) => api.control(id, "pause"))}
              onSkip={() => run((id) => api.control(id, "skip"))}
              onStop={() => run((id) => api.control(id, "stop"))}
              onSeek={(seconds) => run((id) => api.seek(id, seconds))}
            />
            <Queue
              queue={state?.queue ?? []}
              onMove={moveQueueItem}
              onRemove={removeQueueItem}
              onClear={() => run((id) => api.queueClear(id))}
              onShuffle={() => run((id) => api.queueShuffle(id))}
            />
          </div>
          <div className="column">
            <Search onAdd={addToQueue} onError={showError} onUnauthorized={handleUnauthorized} />
          </div>
        </main>
      )}

      {toast && (
        <div className={`toast ${toast.kind}`} role="status">
          {toast.text}
        </div>
      )}
    </>
  );
}
