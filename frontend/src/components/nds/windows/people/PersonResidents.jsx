import React from "react";
import { peopleApi } from "@/lib/peopleApi";
import { useFloatingWindows } from "@/lib/floatingWindows";
import { Empty, ErrorBox, Loading, useLoad } from "@/components/nds/windows/finance/parts";
import { Pill } from "@/components/nds/windows/resident/ui";

/** Residents they work with: case manager (staff), assigned partner, or the vendor's resident list. */
export default function PersonResidents({ kind, pid }) {
  const { openWindow } = useFloatingWindows();
  const [state, load] = useLoad(() => peopleApi.get(`/${kind}/${pid}/residents`), [kind, pid]);
  if (state.loading && !state.data) return <Loading testid="person-residents-loading" />;
  if (state.error) return <ErrorBox testid="person-residents-error" error={state.error} onRetry={load} />;
  const rows = state.data.residents;
  if (!rows.length) return <Empty testid="person-residents-empty">No residents linked yet.</Empty>;
  return (
    <ul className="divide-y divide-white/5 border border-white/10 rounded-sm" data-testid="person-residents">{rows.map((r) => (
      <li key={r.id}><button type="button" onClick={() => openWindow("campus_residents", { title: `Campus Residents · ${r.name}`, focus: { residentId: r.id } })} data-testid={`person-resident-${r.id}`}
        className="w-full text-left px-4 py-2.5 flex items-center gap-3 hover:bg-white/[0.03]">
        <span className="flex-1 text-nex-silver">{r.name}<span className="block text-xs text-nex-muted">{r.link}</span></span>
        {r.phase != null && <Pill tone="dim">Phase {r.phase}</Pill>}
        <Pill tone={r.status === "active" ? "green" : "yellow"}>{r.status}</Pill>
      </button></li>))}</ul>
  );
}
