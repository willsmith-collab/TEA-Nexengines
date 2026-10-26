import React, { useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { finApi, money } from "@/lib/financeApi";
import { useIsSuper } from "@/components/nds/windows/finance/InvoiceActions";
import { RowTools } from "@/components/nds/windows/resident/RowTools";

const when = (s) => new Date(s).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });

function Line({ x, sa, onChanged }) {
  const [open, setOpen] = useState(false);
  const body = (
    <button type="button" onClick={() => sa && setOpen((o) => !o)} data-testid={`cash-line-${x.id}`}
      className={`w-full text-left grid grid-cols-[1fr_auto] gap-2 py-1 ${x.archived ? "opacity-50" : ""} ${sa ? "hover:bg-white/5" : "cursor-default"}`}>
      <span className="min-w-0 break-words"><span className="text-nex-silver">{x.label}</span>{x.archived && <span className="text-amber-300"> · Archived</span>}{x.voided && <span className="text-nex-muted"> · Voided</span>}{x.void_of && <span className="text-nex-muted"> · Reversal</span>} · {when(x.created_at)} · {x.created_by?.name || x.created_by?.email || "System"} · Cash in Hand
        <span className="block text-nex-muted">{x.reason || x.description}</span></span>
      <span className={`font-mono ${x.signed < 0 ? "text-red-300" : "text-emerald-300"}`} data-testid={`cash-line-amount-${x.id}`}>{money(x.signed)}</span>
    </button>
  );
  return open ? <RowTools kind="ledger" row={x} onChanged={() => { setOpen(false); onChanged(); }}>{body}</RowTools> : body;
}

/** 'What makes up this number' under a week's Cash in Hand: the ledger lines behind the figure, tap to edit (super admins). */
export function CashExplain({ rid, w, onChanged }) {
  const sa = useIsSuper();
  const [d, setD] = useState(null);
  const [open, setOpen] = useState(false);
  const load = () => finApi.get(`/flow/placement/${rid}/cash/${w.week_ending}`).then(setD).catch(() => setD({ error: true }));
  const toggle = () => { if (!open && !d) load(); setOpen((o) => !o); };
  const changed = () => { load(); onChanged?.(); window.dispatchEvent(new CustomEvent("fin:money-changed")); };
  const id = w.week_ending;
  return (
    <div className="text-[10px]" data-testid={`cash-explain-${id}`}>
      <button type="button" onClick={toggle} data-testid={`cash-explain-toggle-${id}`} className="inline-flex items-center gap-1 text-nex-muted hover:text-nex-gold">
        {open ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}What makes up this number</button>
      {open && (!d ? <p className="text-nex-muted">Loading…</p> : d.error ? <p className="text-red-300">Couldn't load the lines</p> : (
        <div className="mt-1 p-2 border border-white/10 rounded-sm space-y-1" data-testid={`cash-explain-list-${id}`}>
          {!d.lines.length && !d.other.length && !d.unplaced.length ? <p className="text-nex-muted" data-testid={`cash-explain-empty-${id}`}>No ledger lines this week</p> : <>
            {d.lines.map((x) => <Line key={x.id} x={x} sa={sa} onChanged={changed} />)}
            {d.unplaced.map((u) => <div key={u.paycheck_id} className="text-yellow-300" data-testid={`cash-explain-unplaced-${u.paycheck_id.slice(0, 8)}`}>Unplaced remainder · {u.employer === "Paycheck" ? "paycheck" : `${u.employer} paycheck`} {money(u.gross)} · {u.unplaced > 0 ? `${money(u.unplaced)} has no ledger line` : `ledger lines exceed the paycheck by ${money(-u.unplaced)}`} (not in the total)</div>)}
            <div className="flex justify-between border-t border-white/10 pt-1 text-nex-silver" data-testid={`cash-explain-total-${id}`}><span>Total</span><span className="font-mono">{money(d.total)}</span></div>
            {Math.abs(d.unexplained) > 0.004 && <div className="flex justify-between text-yellow-300" data-testid={`cash-explain-gap-${id}`}><span>Not explained by ledger lines</span><span className="font-mono">{money(d.unexplained)}</span></div>}
            {d.other.length > 0 && <div className="pt-1 border-t border-white/5" data-testid={`cash-explain-other-${id}`}><p className="text-nex-muted">Also in Cash in Hand this week (not in this figure)</p>
              {d.other.map((x) => <Line key={x.id} x={x} sa={sa} onChanged={changed} />)}</div>}
          </>}
        </div>))}
    </div>
  );
}
