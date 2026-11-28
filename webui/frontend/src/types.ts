export interface Song {
  id: string;
  title: string;
  artist: string;
  album: string;
  duration: number;
  cover_id: string;
}

export interface VoiceChannel {
  id: string;
  name: string;
  members: number;
}

export interface GuildInfo {
  id: string;
  name: string;
  connected_channel_id: string | null;
  voice_channels: VoiceChannel[];
}

export interface PlayerState {
  guild: { id: string; name: string };
  connected: boolean;
  channel: { id: string; name: string } | null;
  playing: boolean;
  paused: boolean;
  current: Song | null;
  position: number; // seconds into the current song
  queue: Song[];
  autoplay: string;
}

export interface AlbumHit {
  id: string;
  name: string;
  artist: string;
  year: number;
  song_count: number;
  cover_id: string;
}

export interface PlaylistHit {
  id: string;
  name: string;
  song_count: number;
  cover_id: string;
}

export interface SearchResults {
  songs: Song[];
  albums: AlbumHit[];
  playlists: PlaylistHit[];
}

export type QueueItemType = "track" | "album" | "playlist";
export type QueuePosition = "end" | "next";
