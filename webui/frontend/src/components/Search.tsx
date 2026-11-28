import { useEffect, useState } from "react";
import { api, ApiError, formatDuration } from "../api";
import type { QueueItemType, QueuePosition, SearchResults } from "../types";
import { Cover } from "./Cover";

interface Props {
  onAdd: (type: QueueItemType, id: string, position: QueuePosition) => void;
  onError: (message: string) => void;
  onUnauthorized: () => void;
}

interface HitProps {
  coverId: string;
  title: string;
  meta: string;
  onAdd: (position: QueuePosition) => void;
}

function Hit({ coverId, title, meta, onAdd }: HitProps) {
  return (
    <li className="track">
      <Cover coverId={coverId} size={40} />
      <div className="track-text">
        <span className="track-title">{title}</span>
        <span className="track-meta">{meta}</span>
      </div>
      <button onClick={() => onAdd("next")} title="Play after the current track">
        Next
      </button>
      <button className="primary" onClick={() => onAdd("end")} title="Add to the end of the queue">
        Add
      </button>
    </li>
  );
}

export function Search({ onAdd, onError, onUnauthorized }: Props) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<SearchResults | null>(null);
  const [loading, setLoading] = useState(false);

  // Debounced search. An empty query lists the playlists.
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    const timer = window.setTimeout(async () => {
      try {
        const found = await api.search(query.trim());
        if (!cancelled) setResults(found);
      } catch (err) {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 401) onUnauthorized();
        else onError(err instanceof Error ? err.message : "Search failed.");
      } finally {
        if (!cancelled) setLoading(false);
      }
    }, 300);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [query, onError, onUnauthorized]);

  const nothing =
    results !== null &&
    !results.songs.length &&
    !results.albums.length &&
    !results.playlists.length &&
    !results.books.length;

  return (
    <section className="panel search">
      <header className="panel-header">
        <h2>Add music</h2>
      </header>
      <input
        type="search"
        placeholder="Search tracks, albums and playlists"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />

      {loading && results === null && <p className="muted empty">Searching…</p>}
      {nothing && !loading && <p className="muted empty">Nothing found.</p>}

      {results && results.songs.length > 0 && (
        <>
          <h3>Tracks</h3>
          <ul className="track-list">
            {results.songs.map((song) => (
              <Hit
                key={song.id}
                coverId={song.cover_id}
                title={song.title}
                meta={`${song.artist} · ${song.album} · ${formatDuration(song.duration)}`}
                onAdd={(position) => onAdd("track", song.id, position)}
              />
            ))}
          </ul>
        </>
      )}

      {results && results.albums.length > 0 && (
        <>
          <h3>Albums</h3>
          <ul className="track-list">
            {results.albums.map((album) => (
              <Hit
                key={album.id}
                coverId={album.cover_id}
                title={album.name}
                meta={`${album.artist}${album.year ? ` · ${album.year}` : ""} · ${album.song_count} songs`}
                onAdd={(position) => onAdd("album", album.id, position)}
              />
            ))}
          </ul>
        </>
      )}

      {results && results.books.length > 0 && (
        <>
          <h3>Audiobooks</h3>
          <ul className="track-list">
            {results.books.map((book) => (
              <Hit
                key={book.id}
                coverId={book.cover_id}
                title={book.title}
                meta={`${book.artist} · ${formatDuration(book.duration)}`}
                onAdd={(position) => onAdd("book", book.id, position)}
              />
            ))}
          </ul>
        </>
      )}

      {results && results.playlists.length > 0 && (
        <>
          <h3>Playlists</h3>
          <ul className="track-list">
            {results.playlists.map((playlist) => (
              <Hit
                key={playlist.id}
                coverId={playlist.cover_id}
                title={playlist.name}
                meta={`${playlist.song_count} songs`}
                onAdd={(position) => onAdd("playlist", playlist.id, position)}
              />
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
