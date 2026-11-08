import React, { useEffect, useState } from "react";
import { ArrowLeft } from "lucide-react";
import { toast } from "sonner";
import { finApi, finErr, money } from "@/lib/financeApi";
import { btnGold, Loading } from "@/components/nds/windows/finance/parts";

const SPLIT = [["rent", "Rent"], ["case_management", "PACT"], ["loan", "LOC"], ["savings", "Savings"], ["checking", "Cash"], ["tithe", "Tithe"]];

const Row = ({ x, busy, onPull }) => {
  const blocked = !x.resident_name;
  return (
    <li data-testid={`fin-pc-sweep-row-${x.id}`} className={`flex flex-wrap items-center gap-3 px-3 py-2 text-[12px] ${x.already_here ? "opacity-60" : ""}`}>
      <span className="text-nex-silver min-w-[160px]">{x.resident_name || "Resident not on this site"}</span>
      <span className="font-mono text-[10px] text-nex-muted">week ending {x.week} · {x.employer || "no employer"}</span>
      <span className="font-mono text-nex-gold">{money(x.gross)}</span>
      <span className="font-mono text-[10px] text-nex-muted">{SPLIT.filter(([k]) => x.split[k]).map(([k, l]) => `${l} ${money(x.split[k])}`).join(" · ")}</span>
      {x.on_invoice && !x.already_here && <span data-testid={`fin-pc-sweep-inv-${x.id}`} className="font-mono text-[10px] text-amber-200">Invoice #{x.on_invoice} covers this week — may already be logged from it</span>}
      {x.already_here ? <span data-testid={`fin-pc-sweep-here-${x.id}`} className="ml-auto font-mono text-[10px] uppercase text-emerald-300">Already here ({x.already_here.status})</span>
        : blocked ? <span className="ml-auto font-mono text-[10px] uppercase text-red-300">Can't import</span>
        : <button type="button" disabled={busy} onClick={() => onPull([x.id])} data-testid={`fin-pc-sweep-import-${x.id}`} className={`${btnGold} ml-auto`}>Import as pending</button>}
    </li>
  );
};

/** Super admin: old-portal paycheck records that never came over, with pick-to-import (arrive pending for approval). */
export default function LegacyPaycheckSweep({ onBack }) {
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);
  const scan = async () => { setData(null); try { setData(await finApi.get("/legacy-sweep/paychecks")); } catch (e) { toast.error(finErr(e)); onBack(); } };
  useEffect(() => { scan(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const pull = async (ids) => {
    setBusy(true);
    try { const r = await finApi.post("/legacy-sweep/paychecks/import", { ids }); toast.success(`Imported ${r.imported.length} paycheck(s) as pending — approve them in the resident's Paychecks`); await scan(); } catch (e) { toast.error(finErr(e)); } finally { setBusy(false); }
  };
  return (
    <div data-testid="fin-pc-sweep" className="p-5 space-y-3 overflow-auto">
      <button type="button" onClick={onBack} data-testid="fin-pc-sweep-back" className="inline-flex items-center gap-1.5 font-mono text-[10px] uppercase text-nex-muted hover:text-nex-gold"><ArrowLeft className="h-3 w-3" /> Back to Paycheck Intake</button>
      <h3 className="text-sm text-amber-200">Old-portal paycheck sweep</h3>
      {!data ? <Loading testid="fin-pc-sweep-loading" label="Checking the old site…" /> : (
        <>
          <p data-testid="fin-pc-sweep-summary" className="font-mono text-[10px] text-nex-muted">
            {data.old_total} paycheck records on the old site · {data.deleted_on_old} were deleted there · {data.imported} already here · {data.missing.length} not brought over · <span className="text-amber-200">{data.really_missing} really missing</span>
          </p>
          {!data.missing.length ? <p data-testid="fin-pc-sweep-clean" className="text-[12px] text-emerald-300">Every live old-portal paycheck is here.</p>
            : <ul className="border border-white/10 rounded-sm divide-y divide-white/5">{data.missing.map((x) => <Row key={x.id} x={x} busy={busy} onPull={pull} />)}</ul>}
        </>
      )}
    </div>
  );
}
