import { CSSProperties, useEffect, useState } from "react";
import { formatDuration } from "../api";
import type { PlayerState } from "../types";
import { Cover } from "./Cover";
import {
  Forward10Icon,
  PauseIcon,
  PlayIcon,
  Replay10Icon,
  SkipNextIcon,
  StopIcon,
} from "./icons";

// The seek icons show "10", so changing this also means changing the icons
const SKIP_STEP_SECONDS = 10;
const TICK_MS = 250;

interface Props {
  state: PlayerState | null;
  onPlay: () => void;
  onPause: () => void;
  onSkip: () => void;
  onStop: () => void;
  onSeek: (seconds: number) => void;
}

/** Where the progress bar stands between two polls: the server position plus the time that passed since. */
function useLivePosition(state: PlayerState | null) {
  const serverPosition = state?.position ?? 0;
  const playing = state?.playing ?? false;
  const songId = state?.current?.id ?? null;
  const duration = state?.current?.duration ?? 0;

  const [anchor, setAnchor] = useState({ position: serverPosition, at: performance.now() });
  const [position, setPosition] = useState(serverPosition);

  // Re-anchor whenever the server tells us something new
  useEffect(() => {
    setAnchor({ position: serverPosition, at: performance.now() });
    setPosition(serverPosition);
  }, [serverPosition, songId, playing]);

  useEffect(() => {
    if (!playing) return;
    const timer = window.setInterval(() => {
      const elapsed = (performance.now() - anchor.at) / 1000;
      setPosition(Math.min(duration, anchor.position + elapsed));
    }, TICK_MS);
    return () => window.clearInterval(timer);
  }, [playing, anchor, duration]);

  /** Moves the anchor right away, so the bar does not jump back while the seek request is in flight. */
  function jumpTo(seconds: number) {
    setAnchor({ position: seconds, at: performance.now() });
    setPosition(seconds);
  }

  return { position, jumpTo };
}

export function NowPlaying({ state, onPlay, onPause, onSkip, onStop, onSeek }: Props) {
  const connected = state?.connected ?? false;
  const playing = state?.playing ?? false;
  const paused = state?.paused ?? false;
  const current = state?.current ?? null;
  const active = playing || paused;
  const duration = current?.duration ?? 0;

  const { position, jumpTo } = useLivePosition(state);
  // While the slider is being dragged it shows the drag value and ignores incoming updates
  const [dragValue, setDragValue] = useState<number | null>(null);
  const shown = dragValue ?? position;

  function seekTo(seconds: number) {
    const target = Math.max(0, Math.min(seconds, Math.max(duration - 1, 0)));
    jumpTo(target);
    onSeek(target);
  }

  function commitDrag() {
    if (dragValue === null) return;
    seekTo(dragValue);
    setDragValue(null);
  }

  let status = "Not connected";
  if (connected) status = paused ? "Paused" : playing ? "Playing" : "Idle";
  const statusClass = playing ? "status-playing" : paused ? "status-paused" : "status-idle";

  const sliderMax = Math.max(duration, 1);
  const fill = `${(Math.min(shown, sliderMax) / sliderMax) * 100}%`;

  return (
    <section className={`panel now-playing${playing ? " is-playing" : ""}`}>
      <div className="player-cover">
        <Cover coverId={current?.cover_id ?? ""} size={160} />
      </div>

      <div className="now-playing-body">
        <span className={`status ${statusClass}`}>{status}</span>
        {current ? (
          <>
            <h2 className="title">{current.title}</h2>
            <p className="artist">{current.artist}</p>
            <p className="album">{current.album}</p>
          </>
        ) : (
          <h2 className="title muted">Nothing playing</h2>
        )}

        <div className="progress">
          <span className="time">{formatDuration(shown)}</span>
          <input
            type="range"
            aria-label="Playback position"
            min={0}
            max={sliderMax}
            step={1}
            value={Math.min(shown, sliderMax)}
            style={{ "--fill": fill } as CSSProperties}
            disabled={!active}
            onChange={(event) => setDragValue(Number(event.target.value))}
            onPointerUp={commitDrag}
            onKeyUp={commitDrag}
            onPointerCancel={() => setDragValue(null)}
          />
          <span className="time">{formatDuration(duration)}</span>
        </div>

        <div className="transport">
          <span aria-hidden="true" />
          <div className="transport-main">
            <button
              className="icon-button"
              disabled={!active}
              title={`Back ${SKIP_STEP_SECONDS} seconds`}
              aria-label={`Back ${SKIP_STEP_SECONDS} seconds`}
              onClick={() => seekTo(shown - SKIP_STEP_SECONDS)}
            >
              <Replay10Icon />
            </button>

            {playing ? (
              <button className="play-button" title="Pause" aria-label="Pause" onClick={onPause}>
                <PauseIcon />
              </button>
            ) : (
              <button
                className="play-button"
                disabled={!connected}
                title={paused ? "Resume" : "Play"}
                aria-label={paused ? "Resume" : "Play"}
                onClick={onPlay}
              >
                <PlayIcon />
              </button>
            )}

            <button
              className="icon-button"
              disabled={!active}
              title={`Forward ${SKIP_STEP_SECONDS} seconds`}
              aria-label={`Forward ${SKIP_STEP_SECONDS} seconds`}
              onClick={() => seekTo(shown + SKIP_STEP_SECONDS)}
            >
              <Forward10Icon />
            </button>
            <button
              className="icon-button"
              disabled={!active}
              title="Next track"
              aria-label="Next track"
              onClick={onSkip}
            >
              <SkipNextIcon />
            </button>
          </div>
          <div className="transport-end">
            <button
              className="icon-button danger"
              disabled={!current}
              title="Stop"
              aria-label="Stop"
              onClick={onStop}
            >
              <StopIcon />
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}
