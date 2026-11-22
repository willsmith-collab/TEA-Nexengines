import React, { useState } from "react";
import { Combine } from "lucide-react";
import { toast } from "sonner";
import { finApi, finErr } from "@/lib/financeApi";
import { useLoad } from "@/components/nds/windows/finance/parts";

const wait = (ms) => new Promise((r) => setTimeout(r, ms));

/** Same-name vendors / employers: shows each pair and merges them all into the record with the most history. */
export default function VendorDuplicates({ onMerged }) {
  const [state, load] = useLoad(() => finApi.get("/vendors/duplicates"), []);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const groups = state.data?.groups || [];
  if (!groups.length) return null;
  const merge = async () => {
    if (!window.confirm(`Merge ${groups.length} duplicate name${groups.length === 1 ? "" : "s"}? Residents, invoices, paychecks and schedules move to the kept record; the extra copies are archived.`)) return;
    setBusy(true);
    try {
      const job = await finApi.post("/vendors/merge-duplicates");
      let j = job;
      for (let i = 0; i < 120 && j.status === "running"; i += 1) { await wait(1500); j = await finApi.get(`/vendors/merge-duplicates/${job.id}`); }
      if (j.status === "done") toast.success(`Merged ${j.groups.length} employer${j.groups.length === 1 ? "" : "s"} · ${j.docs_updated} records updated`);
      else toast.error(j.error || "Merge is still running — refresh in a minute");
      setOpen(false); load(); onMerged?.();
    } catch (e) { toast.error(finErr(e)); } finally { setBusy(false); }
  };
  return (
    <div data-testid="fin-vendor-duplicates" className="px-5 py-2 border-b border-amber-400/30 bg-amber-500/5 space-y-2">
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-[12px] text-amber-200">{groups.length} name{groups.length === 1 ? "" : "s"} entered twice</span>
        <button type="button" onClick={() => setOpen(!open)} data-testid="fin-vendor-duplicates-toggle" className="font-mono text-[10px] uppercase tracking-[0.15em] text-nex-muted hover:text-nex-gold">{open ? "Hide" : "Show"}</button>
        <button type="button" disabled={busy} onClick={merge} data-testid="fin-vendor-duplicates-merge"
          className="ml-auto inline-flex items-center gap-1.5 font-mono text-[10px] tracking-[0.15em] uppercase px-3 py-1.5 border border-amber-400/60 text-amber-200 hover:bg-amber-400/10 disabled:opacity-50">
          <Combine className="h-3.5 w-3.5" /> {busy ? "Merging…" : "Merge all duplicates"}
        </button>
      </div>
      {open && (
        <ul className="space-y-1">
          {groups.map((g) => (
            <li key={g.keep} data-testid={`fin-vendor-dup-${g.keep}`} className="text-[11px] text-nex-silver flex flex-wrap gap-x-3">
              <span className="font-medium">{g.name}</span>
              {g.records.map((r) => (
                <span key={r.id} className={r.id === g.keep ? "text-emerald-300" : "text-nex-muted line-through"}>
                  {r.type}{r.active ? "" : " · inactive"} · {r.refs} linked{r.id === g.keep ? " · keep" : ""}
                </span>))}
            </li>))}
        </ul>
      )}
    </div>
  );
}
