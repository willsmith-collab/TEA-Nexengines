import React, { useState } from "react";
import { HandHeart, ChevronDown, ChevronUp } from "lucide-react";
import { finApi, money } from "@/lib/financeApi";
import { useLoad } from "@/components/nds/windows/finance/parts";

/** Finance Report card: case management value delivered through verified pillars in the period. KPI only, never cash. */
export function ServiceCard({ params, per }) {
  const [s] = useLoad(() => finApi.get("/service-value", params), [JSON.stringify(params)]);
  const [open, setOpen] = useState(false);
  const d = s.data;
  return (
    <div data-testid="flow-service-card" className="p-5 rounded-md border border-emerald-400/20 bg-emerald-500/[0.03] space-y-3">
      <div className="flex items-center gap-2"><HandHeart className="h-4 w-4 text-emerald-300" />
        <span className="font-serif text-nex-silver">Subsidized Service Delivery</span>
        <span className="text-[11px] text-nex-muted">· verified pillars {per === "all time" ? "in all time" : `this ${per}`} · tracking only, no cash</span></div>
      {!d ? <div className="text-xs text-nex-muted">Loading…</div> : (<>
        <div className="grid gap-3 grid-cols-2 lg:grid-cols-4 text-sm">
          <div><div className="nds-label-dim text-[9px]">Service value delivered</div><div className="font-mono text-emerald-300" data-testid="flow-service-total">{money(d.total)}</div></div>
          <div><div className="nds-label-dim text-[9px]">Program direct investment</div><div className="font-mono text-sky-200" data-testid="flow-service-program">{money(d.program)}</div></div>
          <div><div className="nds-label-dim text-[9px]">Resident matched responsibility</div><div className="font-mono text-amber-200" data-testid="flow-service-resident">{money(d.resident)}</div></div>
          <div><div className="nds-label-dim text-[9px]">Verified pillars</div><div className="font-mono text-nex-silver" data-testid="flow-service-pillars">{d.pillars} × {money(d.rates.value)}</div></div>
        </div>
        {d.by_resident.length > 0 && <button type="button" onClick={() => setOpen(!open)} data-testid="flow-service-toggle" className="flex items-center gap-1 text-[11px] text-nex-gold hover:underline">
          {open ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}{open ? "Hide" : "Show"} {d.by_resident.length} resident{d.by_resident.length === 1 ? "" : "s"}</button>}
        {open && <div className="space-y-1" data-testid="flow-service-residents">{d.by_resident.map((x) => (
          <div key={x.resident_id} data-testid={`flow-service-res-${x.resident_id}`} className="flex items-center gap-3 text-xs border-t border-white/5 pt-1">
            <span className="flex-1 text-nex-silver">{x.name}</span><span className="text-nex-muted">{x.pillars} pillars</span><span className="font-mono text-emerald-300">{money(x.total)}</span></div>))}</div>}
      </>)}
    </div>
  );
}
