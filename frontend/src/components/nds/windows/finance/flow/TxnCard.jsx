import React from "react";
import { ArrowDownLeft, ArrowUpRight, Ban, GitBranch, MoveRight, Pencil } from "lucide-react";
import { money } from "@/lib/financeApi";
import { Chip } from "@/components/nds/windows/finance/parts";

export const monthLabel = (m) => new Date(`${m}-15T12:00:00`).toLocaleDateString(undefined, { month: "long", year: "numeric" });
export const day = (iso) => new Date(/^\d{4}-\d{2}-\d{2}$/.test(iso) ? `${iso}T12:00:00` : iso).toLocaleDateString(undefined, { month: "short", day: "numeric" });

/** Flags for a ledger row: voided, reversal, fixed, moved, legacy. */
export function TxnFlags({ t }) {
  return (
    <span className="flex flex-wrap gap-1">
      {t.voided && <Chip tone="grey"><Ban className="inline h-2.5 w-2.5 mr-0.5" />Voided</Chip>}
      {t.void_of && <Chip tone="blue">Reversal</Chip>}
      {t.corrected_from && <Chip tone="purple"><Pencil className="inline h-2.5 w-2.5 mr-0.5" />Fixed</Chip>}
      {t.moved_from && <Chip tone="purple"><MoveRight className="inline h-2.5 w-2.5 mr-0.5" />Moved in</Chip>}
      {t.legacy_import && <Chip tone="grey">Old platform</Chip>}
      {t.dup && <span title={`Another rent / PACT Fee line for this resident in the pay week ending ${t.dup.week}`} data-testid={`flow-txn-dup-${t.id}`}><Chip tone="red">Possible duplicate</Chip></span>}
      {t.check_amount && <span title={t.check_reason} data-testid={`flow-txn-check-${t.id}`}><Chip tone="orange">Check amount</Chip></span>}
    </span>
  );
}

/** One ledger row as a card. */
export function TxnCard({ t, onOpen, onLine, badge }) {
  const credit = t.direction === "credit";
  const Icon = credit ? ArrowDownLeft : ArrowUpRight;
  return (
    <button type="button" onClick={() => (t.from_statement ? onLine && t.id.startsWith("stmt:") && onLine(t) : onOpen(t.id))} data-testid={`flow-txn-${t.id}`} title={t.from_statement ? "From the locked monthly statement (source of truth)" : undefined}
      className={`group w-full min-w-0 text-left p-4 rounded-md border bg-white/[0.02] hover:bg-white/[0.05] hover:border-nex-gold/40 transition-colors space-y-2 ${t.voided ? "border-white/5 opacity-60" : "border-white/10"}`}>
      <div className="flex items-start gap-3">
        <span className={`grid place-items-center h-8 w-8 rounded-full shrink-0 ${credit ? "bg-emerald-500/10 text-emerald-300" : "bg-red-500/10 text-red-300"}`}><Icon className="h-4 w-4" /></span>
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-1.5 min-w-0"><span className="text-nex-silver font-medium truncate">{t.resident_name}</span>{badge}</div>
          <div className="text-xs text-nex-muted truncate">{t.description || t.type_label}</div>
          {t.from_statement && <div className="text-[10px] font-mono uppercase tracking-[0.12em] text-violet-200/80">{t.statement_id ? "From statement" : t.type_label}</div>}
          {t.origin && <div className="text-[11px] text-nex-silver/80 leading-snug" data-testid={`flow-txn-origin-${t.id}`}>{t.origin}</div>}
          {t.pay_status_label && t.origin && <div data-testid={`flow-txn-paystatus-${t.id}`} className={`text-[10px] font-mono uppercase tracking-[0.12em] ${t.pay_status === "paid" ? "text-emerald-300" : t.pay_status === "waiting" ? "text-amber-300" : "text-nex-muted"}`}>{t.pay_status_label}</div>}
        </div>
        <div className={`font-mono text-sm tabular-nums ${t.voided ? "line-through text-nex-muted" : credit ? "text-emerald-300" : "text-red-300"}`}>{credit ? "+" : "−"}{money(t.amount).replace("−", "")}</div>
      </div>
      <div className="flex flex-wrap items-center gap-2 text-[10px] font-mono uppercase tracking-[0.14em] text-nex-muted">
        {t.pay_period_end ? <>
          <span className="text-nex-silver" data-testid={`flow-txn-period-${t.id}`}>Pay period ending {day(t.pay_period_end)}</span><span>·</span>
          <span className="normal-case tracking-normal text-[10px] text-nex-muted/80 cursor-help" data-testid={`flow-txn-moved-${t.id}`}
            title={t.from_statement ? "The 'Date moved' column on the monthly statement PDF: the day the old portal booked this money in its ledger. Money for several past pay periods was often booked on one day, so many lines share it." : "The day this was posted in the ledger."}>
            {t.from_statement ? `moved ${day(t.effective_date)} per statement` : `posted ${day(t.effective_date || t.created_at)}`}</span>
        </> : <span>{day(t.effective_date || t.created_at)}</span>}<span>·</span><span className="break-all">{t.type_label}</span><TxnFlags t={t} />
        {(t.original_txn_id || t.void_of) && <GitBranch className="h-3 w-3" />}
      </div>
    </button>
  );
}
