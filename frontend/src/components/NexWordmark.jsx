import React from "react";

/**
 * NEX wordmark — official NEXENGINES logo image.
 * The `size` prop maps a Tailwind text-* class to an approximate pixel height
 * so existing call sites (text-xl, text-2xl, text-3xl, text-6xl, etc.) keep
 * working with no changes. Aspect ratio is preserved.
 */
const SIZE_TO_HEIGHT = {
  "text-xs": 20,
  "text-sm": 24,
  "text-base": 28,
  "text-lg": 32,
  "text-xl": 40,
  "text-2xl": 48,
  "text-3xl": 64,
  "text-4xl": 80,
  "text-5xl": 96,
  "text-6xl": 120,
};

const NexWordmark = ({ className = "", size = "text-4xl" }) => {
  // If size looks like a Tailwind text class, translate to a pixel height.
  // Otherwise pass through (allows things like size="text-[120px]").
  const height = SIZE_TO_HEIGHT[size];

  return (
    <img
      data-testid="nex-wordmark"
      src="/nex-logo.png"
      alt="NEX Engines"
      className={`nex-wordmark inline-block ${className}`}
      style={{
        height: height ? `${height}px` : undefined,
        width: "auto",
        maxWidth: "100%",
      }}
    />
  );
};

export default NexWordmark;
