import React from "react";
import { useNexOs } from "@/lib/nexOs";
import { useLabel } from "@/lib/dynamicEngine";

const toneClass = {
  gold: "nds-feed-dot--gold",
  dim: "nds-feed-dot--dim",
  info: "",
};

function relativeTime(iso) {
  if (!iso) return "";
  try {
    const then = new Date(iso).getTime();
    const now = Date.now();
    const diff = Math.max(0, Math.floor((now - then) / 1000));
    if (diff < 60) return `${diff}s ago`;
    if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
    if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
    return `${Math.floor(diff / 86400)}d ago`;
  } catch { return ""; }
}

/**
 * Tier 1 (right rail) — Live System Feed.
 * Streams real timeline events (Field Services) or demo events per vertical.
 * Auto-refreshes every 30s via NexOsProvider.
 */
export default function LiveSystemFeed() {
  const { feed } = useNexOs();
  const heading = useLabel("nds.feed.heading", "LIVE SYSTEM FEED");
  const kicker = useLabel("nds.feed.kicker", "streaming · every 30s");

  return (
    <aside
      data-testid="nds-live-feed"
      className="nds-card-dark p-4 flex flex-col h-full"
    >
      <div className="flex items-center justify-between pb-3 border-b border-white/8">
        <div className="flex items-center gap-2">
          <span className="nds-live-dot" />
          <span className="font-mono text-[0.75rem] tracking-[0.24em] text-nex-silver uppercase">
            {heading}
          </span>
        </div>
        <span className="font-mono text-[0.65rem] text-nex-muted tracking-widest uppercase">
          {kicker}
        </span>
      </div>
      <div className="flex-1 overflow-y-auto max-h-[520px] mt-2">
        {feed.map((ev) => (
          <div key={ev.id} className="nds-feed-row" data-testid={`nds-feed-item-${ev.id}`}>
            <span className={`nds-feed-dot ${toneClass[ev.tone] || ""}`} />
            <div className="flex-1 min-w-0">
              <div className="truncate" title={ev.message}>{ev.message}</div>
              <div className="text-[0.65rem] text-nex-muted tracking-widest uppercase mt-0.5">
                {relativeTime(ev.ts)}
              </div>
            </div>
          </div>
        ))}
        {feed.length === 0 && (
          <div className="p-4 font-mono text-xs text-nex-chrome" data-testid="nds-feed-empty">
            No events yet.
          </div>
        )}
      </div>
    </aside>
  );
}
