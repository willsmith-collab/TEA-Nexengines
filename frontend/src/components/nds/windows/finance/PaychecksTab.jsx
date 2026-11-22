import React, { useState } from "react";
import { FileCheck2, Plus } from "lucide-react";
import { toast } from "sonner";
import { finApi, finErr, money } from "@/lib/financeApi";
import { btnGold, btnGreen, btnRed, Chip, Empty, ErrorBox, field, Loading, PAYCHECK_CHIP, useLoad, when } from "@/components/nds/windows/finance/parts";
import PaycheckForm, { SPLIT_KEYS } from "@/components/nds/windows/finance/PaycheckForm";
import { PaycheckEdit, PaycheckHistory } from "@/components/nds/windows/finance/PaycheckEdit";
import { CorrectionButton } from "@/components/nds/windows/finance/PaycheckCorrection";
import { useHasPerm } from "@/lib/placement";
import { LoanOnly } from "@/components/nds/windows/session/SessionLoan";
import { letters } from "@/components/nds/windows/session/OrderWarning";
import { useIsSuper } from "@/components/nds/windows/finance/InvoiceActions";
import { HowToFix } from "@/components/nds/HowToFix";
import { useFloatingWindows } from "@/lib/floatingWindows";
import { NoCashToggle } from "./NoCashToggle";
import { InvoicePreview } from "./InvoicePreview";
import { SplitTwoWeeks } from "./SplitTwoWeeks";
import { CashClearBar, needsCash, ReceivedNote, ReconciledNote, ReconciledPill } from "./CashClear";

function WaterfallAlert({ pc, onChanged }) {
  const [note, setNote] = useState("");
  const [open, setOpen] = useState(false);
  const w = pc.waterfall;
  if (!w?.breaks?.length || pc.status === "voided") return null;
  if (w.reviewed) return <div data-testid={`fin-paycheck-waterfall-ok-${pc.id}`} className="text-[11px] text-nex-muted">Payment order skipped · reviewed by {w.reviewed.by?.name} · {w.reviewed.note}</div>;
  const save = async () => {
    try { await finApi.post(`/paychecks/${pc.id}/waterfall-review`, { note }); toast.success("Marked reviewed"); onChanged(); } catch (e) { toast.error(finErr(e)); }
  };
  return (
    <div data-testid={`fin-paycheck-waterfall-${pc.id}`} className="text-[11px] text-yellow-300 space-y-1">
      {w.breaks.map((b) => <div key={b.code}>Payment order skipped: {b.text}</div>)}
      {!open ? <button type="button" onClick={() => setOpen(true)} data-testid={`fin-paycheck-waterfall-review-${pc.id}`} className="font-mono text-[10px] uppercase text-nex-gold">Mark reviewed</button> : (
        <div className="flex flex-wrap gap-2"><input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Why it's OK (or how it was fixed)" data-testid={`fin-paycheck-waterfall-note-${pc.id}`} className={`${field} flex-1 min-w-[200px] !py-1.5`} />
          <button type="button" disabled={!note.trim()} onClick={save} data-testid={`fin-paycheck-waterfall-save-${pc.id}`} className={btnGold}>Save</button></div>)}
    </div>
  );
}

export function PaycheckRow({ pc, onChanged, onLog, inCampus = false, startEditing = false, checked, onCheck }) {
  const [flagging, setFlagging] = useState(false);
  const [editing, setEditing] = useState(startEditing);
  const [invOpen, setInvOpen] = useState(false);
  const { openWindow } = useFloatingWindows();
  const editInCampus = () => openWindow("campus_residents", { title: "Campus Residents", focus: { residentId: pc.resident_id, tab: "financial", paycheckId: pc.id } });
  const [voiding, setVoiding] = useState(false);
  const [correcting, setCorrecting] = useState(false);
  const isSuper = useIsSuper();
  const canFix = useHasPerm("ledger_corrections");
  const [notes, setNotes] = useState("");
  const [vnote, setVnote] = useState("");
  const [busy, setBusy] = useState(false);
  const needNote = !!pc.waterfall?.breaks?.length && !pc.waterfall?.reviewed && !isSuper;
  const vOk = letters(vnote) >= 5;
  const [noCash, setNoCash] = useState(false);
  const act = async (path, body, msg) => {
    setBusy(true);
    try { await finApi.patch(`/paychecks/${pc.id}/${path}`, body); toast.success(msg); onChanged(); }
    catch (e) { toast.error(finErr(e)); } finally { setBusy(false); }
  };
  const [tone, label] = PAYCHECK_CHIP[pc.status];
  const posted = !!pc.ledger_already_posted && !pc.ledger_corrected;
  const canCorrect = canFix && !pc.archived && pc.status === "verified";
  return (
    <li data-testid={`fin-paycheck-item-${pc.id}`} className="p-4 space-y-2">
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-nex-silver font-medium">{pc.source === "cash_payment" ? `Cash payment${pc.employer && pc.employer !== "Cash" ? ` · ${pc.employer}` : ""}` : pc.employer || (pc.source === "outside_income" ? "Outside income" : "Paycheck")}</span>
        <span className="font-mono text-[10px] text-nex-muted">{pc.pay_period_start} → {pc.pay_period_end}{pc.pay_date ? ` · paid ${pc.pay_date}` : ""}{pc.hours != null ? ` · ${pc.hours} hrs` : ""}</span>
        <Chip tone={tone} data-testid={`fin-paycheck-item-status-${pc.id}`}>{label}</Chip>
        {pc.legacy_import && <Chip tone="grey" data-testid={`fin-paycheck-item-imported-${pc.id}`}>Imported</Chip>}
        {pc.received && <span data-testid={`fin-paycheck-item-received-${pc.id}`} className="font-mono text-[10px] text-sky-200">Paid by {[pc.received.check ? `check ${money(pc.received.check)} → bank` : "", pc.received.cash ? `cash ${money(pc.received.cash)} → Petty Cash` : "", pc.received.kept ? `${money(pc.received.kept)} kept in their account` : ""].filter(Boolean).join(" + ")}</span>}
        {pc.source === "ministry_work" && <Chip tone="green" data-testid={`fin-paycheck-item-ministry-${pc.id}`}>Ministry Work · Rent & PACT covered by ministry</Chip>}
        {pc.source_info?.kind === "invoice" && (
          <button type="button" disabled={!pc.invoice_id} onClick={() => setInvOpen(true)} title={`${pc.source_info.label || ""}${pc.invoice_id ? " · click to view the invoice" : ""}`} data-testid={`fin-paycheck-item-invoice-${pc.id}`}
            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full border border-emerald-400/50 bg-emerald-500/10 text-emerald-300 font-mono text-[9px] tracking-[0.16em] uppercase hover:bg-emerald-500/25 transition-colors disabled:cursor-default">
            <FileCheck2 className="h-3 w-3" /> Invoice-backed{pc.source_info.invoice_short_id ? ` · #${pc.source_info.invoice_short_id}` : ""}
          </button>
        )}
        {pc.invoice_id && <InvoicePreview id={pc.invoice_id} open={invOpen} onOpenChange={setInvOpen} />}
        {pc.two_weeks_half && <Chip tone="orange" data-testid={`fin-paycheck-item-twoweeks-${pc.id}`}>Half of a 2-week check · week of {pc.invoice_week}</Chip>}
        {pc.invoice_line_id && !pc.two_weeks_half && pc.status === "verified" && !pc.archived && isSuper && <SplitTwoWeeks pc={pc} onDone={onChanged} />}
        <span className="ml-auto font-mono text-sm text-nex-gold">{money(pc.gross_amount)}</span>
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 font-mono text-[10px] text-nex-muted">
        {SPLIT_KEYS.map(([k, l]) => <span key={k}>{l} {money(pc.split[k] || 0)}</span>)}
        {pc.split.loan > 0 && <span data-testid={`fin-paycheck-item-loan-${pc.id}`}>Line of Credit payback {money(pc.split.loan)}</span>}
      </div>
      {(pc.loan_lines || []).map((t) => (
        <div key={t.id} data-testid={`fin-paycheck-loan-${t.id}`} className="text-[11px] text-amber-200/90 break-words">
          Line of credit {t.direction === "debit" ? "+" : "−"}{money(t.amount)} {t.direction === "debit" ? "added" : "repaid"} · {(t.reason || t.description || "").replace(/^Paycheck (arrears|line of credit) · pay period \d{4}-\d{2}-\d{2} · /, "")} · {t.created_by?.name || "—"} · {when(t.created_at)}
        </div>))}
      {pc.source_info && <div data-testid={`fin-paycheck-source-${pc.id}`} className="text-[11px] text-nex-silver/80">Source: {pc.source_info.label}</div>}
      <div className="text-[11px] text-nex-muted">
        Reported {when(pc.self_reported_at)} by {pc.self_reported_by?.name || "—"}
        {pc.verified_at && <> · Verified {when(pc.verified_at)} by {pc.verified_by?.name}</>}
        {pc.cash_handed_at && <span data-testid={`fin-paycheck-cash-handed-${pc.id}`} className="text-emerald-300"> · {pc.source === "ministry_work" ? `Net pay cash disbursed from ${pc.disbursed_from === "bank" ? "the bank" : "Petty Cash"}` : "Cash handed out"} {when(pc.cash_handed_at)} by {pc.cash_handed_by?.name || "—"}</span>}
        {pc.notes && <> · <span className="text-nex-silver/80">{pc.notes}</span></>}
      </div>
      {pc.status === "flagged" && !pc.archived && (
        <HowToFix code={(pc.notes || "").startsWith("Likely duplicate") ? "paycheck_duplicate" : "paycheck_flagged"} testid={`fix-paycheck-${pc.id}`}
          ctx={inCampus ? { paycheckId: pc.id } : { residentId: pc.resident_id, paycheckId: pc.id }}
          details={`Flag note: ${pc.notes || "none"} · employer ${pc.employer || "?"} · ${pc.pay_period_start} to ${pc.pay_period_end} · gross ${pc.gross_amount} · split ${JSON.stringify(pc.split)}`} />
      )}
      {pc.status === "verified" && pc.ledger_already_posted && (
        <div data-testid={`fin-paycheck-locked-${pc.id}`} className="text-[11px] text-nex-muted">Locked · money already in the ledger. Fix with a ledger correction.</div>
      )}
      {pc.cash_cleared && <ReconciledNote pc={pc} />}
      {pc.received_at && pc.received?.method && <ReceivedNote pc={pc} />}
      {needsCash(pc) && isSuper && (() => {
        const cash = Math.round((pc.gross_amount - Object.values(pc.split).reduce((a, v) => a + (v || 0), 0) + (pc.split.checking || 0) + (pc.split.tithe || 0)) * 100) / 100;
        return (
        <div className="flex flex-wrap items-center gap-2" data-testid={`fin-paycheck-cash-row-${pc.id}`}>
          {onCheck && <input type="checkbox" checked={!!checked} onChange={() => onCheck(pc.id)} data-testid={`fin-paycheck-cash-check-${pc.id}`} aria-label="Check to reconcile" className="accent-emerald-400 h-3.5 w-3.5" />}
          {pc.source !== "ministry_work" && <span className="text-[11px] text-amber-200">{pc.no_cash ? "Ledger only · " : "Not on the Petty Cash register · "}the Cash in Hand ({money(cash)}) hasn't come out of Petty Cash yet.{pc.verified_at && pc.verified_at < "2026-11-01" ? " Approved before the register started (Nov 1) — only record it if you handed this cash out after Nov 1." : ""}</span>}
          {pc.source === "ministry_work" ? <>
            <span className="text-[11px] text-emerald-200">Ministry Work net pay {money(cash)} is the only real cash · pay it out from:</span>
            {[["petty", "Petty Cash"], ["bank", "Bank"]].map(([k, l]) => (
              <button key={k} type="button" disabled={busy || !(cash > 0)} data-testid={`fin-paycheck-ministry-pay-${k}-${pc.id}`} className={btnGreen}
                onClick={async () => { if (!window.confirm(`Disburse ${money(cash)} Ministry Work net pay from ${l}?`)) return; setBusy(true); try { await finApi.post(`/paychecks/${pc.id}/hand-out-cash`, { from_account: k }); toast.success(`Net pay disbursed from ${l}`); onChanged(); } catch (e) { toast.error(finErr(e)); } finally { setBusy(false); } }}>{l}</button>))}
          </> : <button type="button" disabled={busy || !(cash > 0)} data-testid={`fin-paycheck-hand-cash-${pc.id}`} className={btnGreen}
            onClick={async () => { if (!window.confirm(`Hand out ${money(cash)} cash? Petty Cash goes down by this amount.`)) return; setBusy(true); try { await finApi.post(`/paychecks/${pc.id}/hand-out-cash`); toast.success("Cash handed out · Petty Cash updated"); onChanged(); } catch (e) { toast.error(finErr(e)); } finally { setBusy(false); } }}>Hand out cash</button>}
          <ReconciledPill pc={pc} onDone={onChanged} />
        </div>);
      })()}
      <WaterfallAlert pc={pc} onChanged={onChanged} />
      <PaycheckHistory pc={pc} />
      {canCorrect && !correcting && (
        <div className="flex flex-wrap items-center gap-2">
          <CorrectionButton pc={pc} onClick={() => setCorrecting(true)} />
          {!voiding ? <button type="button" disabled={busy} onClick={() => setVoiding(true)} data-testid={`fin-paycheck-void-posted-${pc.id}`} className={btnRed}>Void paycheck</button> : (
            <div className="flex flex-wrap items-center gap-2 w-full">
              <input value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Why void it? (its ledger lines get reversed)" data-testid={`fin-paycheck-void-posted-notes-${pc.id}`} className={`${field} flex-1 min-w-[200px] !py-1.5`} />
              <button type="button" disabled={busy || !notes.trim()} data-testid={`fin-paycheck-void-posted-confirm-${pc.id}`} className={btnRed}
                onClick={async () => { setBusy(true); try { const data = await finApi.post(`/paychecks/${pc.id}/void-posted`, { notes }); toast.success(`Paycheck voided · ${data.reversed_rows} ledger lines reversed`); setVoiding(false); onChanged(); } catch (e) { toast.error(finErr(e)); } finally { setBusy(false); } }}>Confirm void</button>
              <button type="button" onClick={() => setVoiding(false)} data-testid={`fin-paycheck-void-posted-cancel-${pc.id}`} className="font-mono text-[10px] uppercase text-nex-muted">Cancel</button>
            </div>)}
        </div>)}
      {!canFix && !pc.archived && pc.status === "verified" && <LoanOnly pc={pc} onChanged={onChanged} />}
      {correcting && <PaycheckEdit correct pc={pc} onCancel={() => setCorrecting(false)} onDone={() => { setCorrecting(false); onChanged(); }} />}
      {editing && <PaycheckEdit pc={pc} onCancel={() => setEditing(false)} onDone={() => { setEditing(false); onChanged(); }} />}
      {!pc.archived && ["pending_verification", "flagged"].includes(pc.status) && !editing && (
        <div className="flex flex-wrap items-center gap-2">
          {posted ? (
            <>
              <button type="button" disabled={busy} onClick={() => act("verify", undefined, "Kept · nothing posted")} data-testid={`fin-paycheck-keep-${pc.id}`} className={btnGreen}>Keep</button>
              {onLog && <button type="button" onClick={onLog} data-testid={`fin-paycheck-log-new-${pc.id}`} className={`${btnGold} inline-flex items-center gap-1.5`}><Plus className="h-3 w-3" /> Log paycheck</button>}
              <span data-testid={`fin-paycheck-posted-note-${pc.id}`} className="text-[11px] text-nex-muted">Money already in the ledger · to void it, post a ledger correction first</span>
            </>
          ) : <>
          {needNote && <input value={vnote} onChange={(e) => setVnote(e.target.value)} placeholder="Split skips the payment order — reason to approve (5+ letters)" data-testid={`fin-paycheck-verify-note-${pc.id}`} className={`${field} flex-1 min-w-[220px] !py-1.5`} />}
          {isSuper && !pc.ledger_already_posted && <NoCashToggle on={noCash} set={setNoCash} testid={`fin-paycheck-no-cash-${pc.id}`} />}
          <button type="button" disabled={busy || (needNote && !vOk)} onClick={() => act("verify", needNote || noCash ? { ...(needNote ? { note: vnote.trim() } : {}), ...(noCash ? { no_cash: true } : {}) } : undefined, pc.ledger_already_posted ? "Kept · nothing posted again" : noCash ? "Approved · ledger only, no cash movement" : "Approved · posted to ledger")} data-testid={`fin-paycheck-verify-${pc.id}`} className={btnGreen}>Approve</button>
          <button type="button" disabled={busy} onClick={() => (inCampus ? setEditing(true) : editInCampus())} data-testid={`fin-paycheck-edit-${pc.id}`} className={btnGold}>Edit</button>
          {onLog && <button type="button" onClick={onLog} data-testid={`fin-paycheck-log-new-${pc.id}`} className={`${btnGold} inline-flex items-center gap-1.5`}><Plus className="h-3 w-3" /> Log paycheck</button>}
          {!voiding ? <button type="button" disabled={busy} onClick={() => setVoiding(true)} data-testid={`fin-paycheck-void-${pc.id}`} className={btnRed}>Void</button> : (
            <>
              <input value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Why void it?" data-testid={`fin-paycheck-void-notes-${pc.id}`} className={`${field} flex-1 min-w-[180px] !py-1.5`} />
              <button type="button" disabled={busy || !notes.trim()} onClick={() => act("void", { notes }, "Paycheck voided · nothing posted")} data-testid={`fin-paycheck-void-confirm-${pc.id}`} className={btnRed}>Confirm void</button>
              <button type="button" onClick={() => setVoiding(false)} data-testid={`fin-paycheck-void-cancel-${pc.id}`} className="font-mono text-[10px] uppercase text-nex-muted">Cancel</button>
            </>
          )}
          </>}
          {!voiding && !posted && (!flagging ? <button type="button" disabled={busy} onClick={() => setFlagging(true)} data-testid={`fin-paycheck-flag-${pc.id}`} className={btnRed}>Flag</button> : (
            <>
              <input value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Why is this flagged?" data-testid={`fin-paycheck-flag-notes-${pc.id}`} className={`${field} flex-1 min-w-[180px] !py-1.5`} />
              <button type="button" disabled={busy || !notes.trim()} onClick={() => act("flag", { notes }, "Paycheck flagged")} data-testid={`fin-paycheck-flag-confirm-${pc.id}`} className={btnRed}>Confirm flag</button>
              <button type="button" onClick={() => setFlagging(false)} data-testid={`fin-paycheck-flag-cancel-${pc.id}`} className="font-mono text-[10px] uppercase text-nex-muted">Cancel</button>
            </>
          ))}
        </div>
      )}
      {isSuper && <SuperTools pc={pc} onChanged={onChanged} />}
    </li>
  );
}

function SuperTools({ pc, onChanged }) {
  const [mode, setMode] = useState(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async (path, body, msg) => {
    setBusy(true);
    try { await finApi.post(`/paychecks/${pc.id}/${path}`, body); toast.success(msg); setMode(null); onChanged(); } catch (e) { toast.error(finErr(e)); } finally { setBusy(false); }
  };
  const money_ = pc.status === "verified" && !pc.archived ? " Its money is reversed first." : "";
  if (pc.archived) return (
    <div className="flex flex-wrap items-center gap-2">
      <span className="text-[11px] text-nex-muted">Archived{pc.archive_note ? ` · ${pc.archive_note}` : ""}</span>
      <button type="button" disabled={busy} onClick={() => run("unarchive", undefined, "Restored to the list (stays voided)")} data-testid={`fin-paycheck-unarchive-${pc.id}`} className={btnGold}>Restore</button>
      {mode !== "delete" && <button type="button" onClick={() => setMode("delete")} data-testid={`fin-paycheck-delete-${pc.id}`} className={btnRed}>Delete</button>}
      {mode === "delete" && <NoteConfirm note={note} setNote={setNote} busy={busy} label="Delete forever" testid={`fin-paycheck-delete-confirm-${pc.id}`} onCancel={() => setMode(null)}
        onGo={() => run("delete", { notes: note }, "Paycheck deleted")} />}
    </div>
  );
  return (
    <div className="flex flex-wrap items-center gap-2" data-testid={`fin-paycheck-super-${pc.id}`}>
      {!mode && <>
        <button type="button" onClick={() => setMode("archive")} data-testid={`fin-paycheck-archive-${pc.id}`} className={btnGold}>Archive</button>
        <button type="button" onClick={() => setMode("delete")} data-testid={`fin-paycheck-delete-${pc.id}`} className={btnRed}>Delete</button>
      </>}
      {mode && <span className="text-[11px] text-amber-200">{mode === "archive" ? "Takes it off the list." : "Gone for good (a copy stays in the audit log)."}{money_}</span>}
      {mode && <NoteConfirm note={note} setNote={setNote} busy={busy} label={mode === "archive" ? "Confirm archive" : "Delete forever"} testid={`fin-paycheck-${mode}-confirm-${pc.id}`}
        onCancel={() => setMode(null)} onGo={() => run(mode, { notes: note }, mode === "archive" ? "Paycheck archived" : "Paycheck deleted")} />}
    </div>
  );
}

function NoteConfirm({ note, setNote, busy, label, testid, onGo, onCancel }) {
  return <>
    <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Why? e.g. duplicate of the Sep 27 check" data-testid={`${testid}-note`} className={`${field} flex-1 min-w-[200px] !py-1.5`} />
    <button type="button" disabled={busy || letters(note) < 5} onClick={onGo} data-testid={testid} className={btnRed}>{label}</button>
    <button type="button" onClick={onCancel} data-testid={`${testid}-cancel`} className="font-mono text-[10px] uppercase text-nex-muted">Cancel</button>
  </>;
}

export default function PaychecksTab({ resident }) {
  const [adding, setAdding] = useState(false);
  const [showVoided, setShowVoided] = useState(false);
  const [archived, setArchived] = useState(false);
  const isSuper = useIsSuper();
  const [state, load] = useLoad(() => finApi.get("/paychecks", { resident_id: resident.id, view: archived ? "archived" : "active" }), [resident.id, archived]);
  const all = state.data?.paychecks || [];
  const voided = all.filter((p) => p.status === "voided").length;
  const list = archived || showVoided ? all : all.filter((p) => p.status !== "voided");
  const [sel, setSel] = useState([]);
  const pending = list.filter(needsCash).map((p) => p.id);
  const picked = sel.filter((id) => pending.includes(id));
  const toggle = (id) => setSel((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));
  const reload = () => { setSel([]); load(); };
  return (
    <div data-testid="fin-paychecks-tab" className="p-5 space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        {!adding && !archived && <button type="button" onClick={() => setAdding(true)} data-testid="fin-paycheck-new" className={`${btnGold} inline-flex items-center gap-1.5`}><Plus className="h-3 w-3" /> New paycheck</button>}
        <label className="ml-auto inline-flex items-center gap-1.5 font-mono text-[10px] uppercase text-nex-muted cursor-pointer">
          <input type="checkbox" checked={showVoided} disabled={archived} onChange={(e) => setShowVoided(e.target.checked)} data-testid="fin-paychecks-show-voided" className="accent-[#d4af37]" /> Show voided ({archived ? "—" : voided})
        </label>
        {isSuper && pending.length > 0 && (
          <label className="inline-flex items-center gap-1.5 font-mono text-[10px] uppercase text-emerald-200 cursor-pointer">
            <input type="checkbox" checked={picked.length === pending.length} onChange={() => setSel(picked.length === pending.length ? [] : pending)} data-testid="fin-paychecks-cash-check-all" className="accent-emerald-400" /> Check all needing cash ({pending.length})
          </label>)}
        {isSuper && <button type="button" onClick={() => setArchived((v) => !v)} data-testid="fin-paychecks-archived-toggle" className="font-mono text-[10px] uppercase tracking-[0.15em] text-nex-muted hover:text-nex-gold">{archived ? "Back to paychecks" : "Archived"}</button>}
      </div>
      {isSuper && <CashClearBar ids={picked} onDone={reload} />}
      {adding && <PaycheckForm residentId={resident.id} onCancel={() => setAdding(false)} onDone={() => { setAdding(false); load(); }} />}
      {state.loading && !state.data ? <Loading testid="fin-paychecks-loading" />
        : state.error ? <ErrorBox testid="fin-paychecks-error" error={state.error} onRetry={load} />
        : list.length ? (
          <ul data-testid="fin-paychecks-list" className="border border-white/10 rounded-sm divide-y divide-white/5">
            {list.map((pc) => <PaycheckRow key={pc.id} pc={pc} onChanged={reload} checked={sel.includes(pc.id)} onCheck={isSuper ? toggle : undefined} />)}
          </ul>
        ) : <Empty testid="fin-paychecks-empty">{archived ? "No archived paychecks." : "No paychecks to show."}</Empty>}
    </div>
  );
}
