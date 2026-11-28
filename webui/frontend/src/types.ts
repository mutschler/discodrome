export interface Song {
  id: string;
  source?: string; // "subsonic" or "audiobookshelf"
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

/** An audiobook from a search. Its id is the one Audiobookshelf knows, which is what adding it needs. */
export interface BookHit {
  id: string;
  title: string;
  artist: string;
  album: string;
  duration: number;
  cover_id: string;
}

export interface SearchResults {
  songs: Song[];
  albums: AlbumHit[];
  playlists: PlaylistHit[];
  /** Empty unless Audiobookshelf is configured */
  books: BookHit[];
}

export type QueueItemType = "track" | "album" | "playlist" | "book";
export type QueuePosition = "end" | "next";
