import { useEffect, useId, useState } from "react";
import { coverUrl } from "../api";

interface Props {
  coverId: string;
  size?: number;
}

/**
 * Placeholder for missing cover art: a blurple gradient with a beamed note.
 * It mirrors resources/cover_not_found.jpg, which the server sends when the music server has no cover
 * (same geometry, same colors), so both look identical.
 */
function CoverPlaceholder({ size }: { size: number }) {
  const gradient = useId();
  return (
    <svg
      className="cover"
      width={size}
      height={size}
      viewBox="0 0 100 100"
      aria-hidden="true"
      focusable="false"
    >
      <defs>
        <linearGradient id={gradient} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#4a54c8" />
          <stop offset="1" stopColor="#1f2036" />
        </linearGradient>
      </defs>
      <rect width="100" height="100" fill={`url(#${gradient})`} />
      <g fill="#f5f6ff" transform="translate(50 50) scale(0.78) translate(-53 -48)">
        <ellipse cx="36" cy="70" rx="11" ry="8" transform="rotate(-22 36 70)" />
        <ellipse cx="70" cy="62" rx="11" ry="8" transform="rotate(-22 70 62)" />
        <rect x="42.1" y="26" width="4.8" height="44" />
        <rect x="76.1" y="19.5" width="4.8" height="42.5" />
        <polygon points="42.1,26 80.9,18 80.9,31 42.1,39" />
      </g>
    </svg>
  );
}

/** Cover art with a clean placeholder when there is none (or it fails to load). */
export function Cover({ coverId, size = 48 }: Props) {
  const [failed, setFailed] = useState(false);

  // A different cover gets a fresh chance to load
  useEffect(() => setFailed(false), [coverId]);

  if (!coverId || failed) {
    return <CoverPlaceholder size={size} />;
  }
  return (
    <img
      className="cover"
      width={size}
      height={size}
      src={coverUrl(coverId)}
      alt=""
      loading="lazy"
      onError={() => setFailed(true)}
    />
  );
}
