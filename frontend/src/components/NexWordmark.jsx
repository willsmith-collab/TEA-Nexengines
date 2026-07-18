import React from "react";

/**
 * NEX wordmark — "NE" as text + a custom SVG "X" mark.
 * The SVG X guarantees a crisp, tech-forward render at every size
 * (previous italic+skew of JetBrains Mono was collapsing to a "λ" shape).
 */
const NexWordmark = ({ className = "", size = "text-4xl" }) => {
  return (
    <span
      data-testid="nex-wordmark"
      className={`nex-wordmark inline-flex items-center leading-none ${size} ${className}`}
    >
      <span className="chrome-text">NE</span>
      <svg
        viewBox="0 0 32 40"
        aria-hidden="true"
        className="nex-x-mark"
        style={{
          height: "0.86em",
          width: "auto",
          marginLeft: "0.02em",
          display: "inline-block",
          verticalAlign: "baseline",
          transform: "translateY(0.05em)",
          overflow: "visible",
        }}
      >
        <defs>
          <linearGradient id="nex-x-grad" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#D4AF37" />
            <stop offset="45%" stopColor="#F4CE5C" />
            <stop offset="100%" stopColor="#E2E8F0" />
          </linearGradient>
        </defs>
        {/* Two crossing strokes — slight forward slant for velocity */}
        <path
          d="M2 2 L30 38"
          stroke="url(#nex-x-grad)"
          strokeWidth="6"
          strokeLinecap="butt"
          fill="none"
        />
        <path
          d="M30 2 L2 38"
          stroke="url(#nex-x-grad)"
          strokeWidth="6"
          strokeLinecap="butt"
          fill="none"
        />
      </svg>
    </span>
  );
};

export default NexWordmark;
