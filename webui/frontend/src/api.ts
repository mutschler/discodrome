import type {
  GuildInfo,
  PlayerState,
  QueueItemType,
  QueuePosition,
  SearchResults,
} from "./types";

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      method,
      credentials: "same-origin",
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Cannot reach the bot.");
  }

  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new ApiError(response.status, payload.error ?? `Request failed (${response.status}).`);
  }
  return payload as T;
}

const guild = (id: string) => `/api/guilds/${encodeURIComponent(id)}`;

export const api = {
  session: () =>
    request<{ ok: boolean; auth_required: boolean; audiobookshelf: boolean }>("GET", "/api/session"),
  login: (password: string) => request<{ ok: boolean }>("POST", "/api/login", { password }),
  logout: () => request<{ ok: boolean }>("POST", "/api/logout"),

  guilds: () => request<GuildInfo[]>("GET", "/api/guilds"),
  state: (id: string) => request<PlayerState>("GET", `${guild(id)}/state`),

  join: (id: string, channelId: string) =>
    request<PlayerState>("POST", `${guild(id)}/join`, { channel_id: channelId }),
  leave: (id: string) => request<PlayerState>("POST", `${guild(id)}/leave`),

  control: (id: string, action: "play" | "pause" | "resume" | "skip" | "stop") =>
    request<PlayerState>("POST", `${guild(id)}/${action}`),

  seek: (id: string, position: number) =>
    request<PlayerState>("POST", `${guild(id)}/seek`, { position }),

  queueAdd: (id: string, type: QueueItemType, itemId: string, position: QueuePosition) =>
    request<PlayerState>("POST", `${guild(id)}/queue`, { type, id: itemId, position }),
  queueRemove: (id: string, index: number, songId: string) =>
    request<PlayerState>(
      "DELETE",
      `${guild(id)}/queue/${index}?song_id=${encodeURIComponent(songId)}`,
    ),
  queueMove: (id: string, fromIndex: number, toIndex: number, songId: string) =>
    request<PlayerState>("POST", `${guild(id)}/queue/move`, {
      from_index: fromIndex,
      to_index: toIndex,
      song_id: songId,
    }),
  queueClear: (id: string) => request<PlayerState>("POST", `${guild(id)}/queue/clear`),
  queueShuffle: (id: string) => request<PlayerState>("POST", `${guild(id)}/queue/shuffle`),

  search: (query: string) =>
    request<SearchResults>("GET", `/api/search?q=${encodeURIComponent(query)}`),
};

export const coverUrl = (coverId: string) => `/api/cover/${encodeURIComponent(coverId)}`;

/** `m:ss`, or `h:mm:ss` once it reaches an hour (audiobooks often run for many hours) */
export function formatDuration(seconds: number): string {
  const total = Math.floor(seconds);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const rest = total % 60;
  const two = (value: number) => value.toString().padStart(2, "0");
  return hours > 0 ? `${hours}:${two(minutes)}:${two(rest)}` : `${minutes}:${two(rest)}`;
}
