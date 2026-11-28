import type { SVGProps } from "react";

/** Small inline icons. They take their color from the surrounding text (`currentColor`). */
function Icon(props: SVGProps<SVGSVGElement>) {
  return (
    <svg
      viewBox="0 0 24 24"
      width="1em"
      height="1em"
      fill="currentColor"
      aria-hidden="true"
      focusable="false"
      {...props}
    />
  );
}

export const PlayIcon = () => (
  <Icon>
    <path d="M8 5.5v13a1 1 0 0 0 1.5.86l10.5-6.5a1 1 0 0 0 0-1.72L9.5 4.64A1 1 0 0 0 8 5.5Z" />
  </Icon>
);

export const PauseIcon = () => (
  <Icon>
    <rect x="6" y="5" width="4.5" height="14" rx="1.2" />
    <rect x="13.5" y="5" width="4.5" height="14" rx="1.2" />
  </Icon>
);

export const SkipNextIcon = () => (
  <Icon>
    <path d="M5 6.2v11.6a.9.9 0 0 0 1.4.75l8.3-5.8a.9.9 0 0 0 0-1.5L6.4 5.45A.9.9 0 0 0 5 6.2Z" />
    <rect x="16.5" y="5" width="2.6" height="14" rx="1.1" />
  </Icon>
);

export const StopIcon = () => (
  <Icon>
    <rect x="6" y="6" width="12" height="12" rx="2" />
  </Icon>
);

/** A circular arrow with "10" inside. `forward` mirrors the arrow, the number stays readable. */
function SeekIcon({ forward }: { forward: boolean }) {
  return (
    <Icon>
      <g transform={forward ? "translate(24 0) scale(-1 1)" : undefined}>
        <path
          d="M12 5.5a7 7 0 1 1-6.6 4.7"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
        />
        <path d="M12.6 1.8 8.2 5.5l4.4 3.7Z" />
      </g>
      <text
        x="12"
        y="15.2"
        textAnchor="middle"
        fontSize="7.6"
        fontWeight="700"
        fontFamily="inherit"
      >
        10
      </text>
    </Icon>
  );
}

export const Replay10Icon = () => <SeekIcon forward={false} />;
export const Forward10Icon = () => <SeekIcon forward />;
