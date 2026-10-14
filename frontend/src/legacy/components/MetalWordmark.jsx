/**
 * 🥇 PATCH-501 · Shared metallic wordmark — gold THE · teal EXCHANGE · gold ALLIANCE.
 * Styles live in index.css (.tea-metal*). `small` tones the bevel down for ≤16px type.
 */
export function MetalWordmark({ className = "", small = false, allGold = false, testId = "metal-wordmark" }) {
  const base = `tea-metal ${small ? "tea-metal-sm" : ""}`;
  const mid = allGold ? "tea-metal-gold" : "tea-metal-teal";
  return (
    <span className={`uppercase ${className}`} data-testid={testId}>
      <span className={`${base} tea-metal-gold`}>The</span>{" "}
      <span className={`${base} ${mid}`}>Exchange</span>{" "}
      <span className={`${base} tea-metal-gold`}>Alliance</span>
    </span>
  );
}
