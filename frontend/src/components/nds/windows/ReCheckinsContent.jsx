import React, { useState } from "react";
import { toast } from "sonner";
import { money } from "@/lib/financeApi";
import { reApi, errMsg, rePref, reWorkflowClient, pretty } from "@/lib/residentApi";
import WorkflowContent from "@/components/nds/windows/finance/WorkflowContent";
import { btnGold, field } from "@/components/nds/windows/finance/parts";
import ReviewPanel from "@/components/nds/windows/pillar/ReviewPanel";
import { Sparkles } from "lucide-react";
import CheckinBoard from "@/components/nds/windows/checkin/CheckinBoard";
import CheckinQuestions from "@/components/nds/windows/checkin/CheckinQuestions";
import CheckinAreas, { flushAreaNotes } from "@/components/nds/windows/checkin/CheckinAreas";

function CheckinReview({ resident }) {
  const [open, setOpen] = useState(false);
  const on = !!resident;
  return (
    <>
      <button type="button" disabled={!on} onClick={() => setOpen(true)} data-testid="re-ck-review-btn" title={on ? `Weekly review for ${resident.name}` : "Pick a resident in the check-in form first"}
        className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full border font-mono text-[10px] tracking-[0.2em] uppercase transition-colors ${on ? "border-violet-400/70 text-violet-200 bg-violet-400/10 hover:bg-violet-400/20 shadow-[0_0_14px_rgba(167,139,250,0.35)]" : "border-white/10 text-nex-muted opacity-50 cursor-not-allowed"}`}>
        <Sparkles className="h-3 w-3" /> Review{on ? ` · ${resident.name}` : ""}
      </button>
      {open && on && <div className="basis-full"><ReviewPanel resident={resident} onClose={() => setOpen(false)} onSaved={() => window.dispatchEvent(new Event("checkin-review-saved"))} /></div>}
    </>
  );
}

export function DraftQuestions({ rec, reload }) {
  const [ans, setAns] = useState(null);
  const [swaps, setSwaps] = useState(0);
  const [busy, setBusy] = useState(false);
  if (rec.status !== "draft") return null;
  const save = async () => {
    setBusy(true);
    try { await reApi.patch(`/checkins/${rec.id}`, ans); toast.success("Check-in answers saved"); setAns(null); reload(); }
    catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const swap = async () => {
    try { await reApi.post(`/checkins/${rec.id}/questions/ai`); setAns(null); await reload(); setSwaps((x) => x + 1); } catch (e) { toast.error(errMsg(e)); }
  };
  const basics = async (k, v) => {
    try { await reApi.patch(`/checkins/${rec.id}`, { [k]: k === "mood_rating" ? Number(v) : v }); reload(); } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <div className="space-y-2" data-testid="re-ck-draft-questions">
      <div className="grid grid-cols-2 gap-2">
        <label className="space-y-1 block"><span className="nds-label-dim text-[9px]">Employment status</span>
          <select value={rec.employment_status || ""} onChange={(e) => basics("employment_status", e.target.value)} data-testid="re-ck-draft-employment" className={`${field} w-full`}>
            <option value="">Select…</option>{EMP.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
        <label className="space-y-1 block"><span className="nds-label-dim text-[9px]">Mood (1–5)</span>
          <select value={rec.mood_rating ?? ""} onChange={(e) => basics("mood_rating", e.target.value)} data-testid="re-ck-draft-mood" className={`${field} w-full`}>
            <option value="">Select…</option>{[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}</option>)}</select></label>
      </div>
      <CheckinQuestions key={`${rec.id}-${swaps}`} checkinId={rec.id} onSwap={swap} seed={rec.answers?.length ? { answers: rec.answers, source: "staff", submitted_at: rec.created_at } : null} onChange={(x) => setAns(x.answers && JSON.stringify(x.answers.map((a) => [a.no, a.option])) !== JSON.stringify((rec.answers || []).map((a) => [a.no, a.option])) ? x : null)} />
      <div className="flex justify-end"><button type="button" disabled={busy || !ans} onClick={save} data-testid="re-ck-questions-save" className={btnGold}>{busy ? "Saving…" : "Save answers"}</button></div>
    </div>
  );
}

const EMP = [["employed_full_time", "Employed full-time"], ["employed_part_time", "Employed part-time"], ["seeking", "Seeking work"], ["unemployed", "Unemployed"], ["unable_to_work", "Unable to work"]];
const SESSIONS = ["case_management", "life_skills", "financial_literacy", "employment_readiness", "group", "faith", "recovery", "other"];

function DraftExtras({ rec, reload }) {
  const [s, setS] = useState(() => ({ sessions: rec.attended_sessions, fee: rec.program_fee_paid, viol: rec.house_rule_violations, rule: "", desc: "" }));
  if (rec.status !== "draft") return null;
  const toggle = (k) => setS((x) => ({ ...x, sessions: x.sessions.includes(k) ? x.sessions.filter((y) => y !== k) : [...x.sessions, k] }));
  const save = async () => {
    try { await reApi.patch(`/checkins/${rec.id}`, { attended_sessions: s.sessions, program_fee_paid: s.fee, house_rule_violations: s.viol }); toast.success("Check-in updated"); reload(); }
    catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <div data-testid="re-ck-extras" className="p-4 border border-white/10 rounded-sm space-y-3">
      <div className="flex flex-wrap gap-1.5">{SESSIONS.map((k) => <button key={k} type="button" onClick={() => toggle(k)} data-testid={`re-ck-session-${k}`} aria-pressed={s.sessions.includes(k)} className={`px-2 py-1 rounded-full border text-[10px] uppercase font-mono ${s.sessions.includes(k) ? "border-nex-gold text-nex-gold" : "border-white/10 text-nex-muted"}`}>{pretty(k)}</button>)}</div>
      <label className="flex items-center gap-2 text-sm text-nex-silver"><input type="checkbox" checked={s.fee} onChange={(e) => setS((x) => ({ ...x, fee: e.target.checked }))} data-testid="re-ck-fee-paid" /> Program fee paid this week</label>
      <div className="space-y-1">{s.viol.map((v, i) => <div key={i} className="text-xs text-red-300">{v.rule} — {v.description} <button type="button" onClick={() => setS((x) => ({ ...x, viol: x.viol.filter((_, j) => j !== i) }))} className="ml-2 text-nex-muted">remove</button></div>)}
        <div className="flex flex-wrap gap-2"><input value={s.rule} onChange={(e) => setS((x) => ({ ...x, rule: e.target.value }))} placeholder="House rule" data-testid="re-ck-viol-rule" className={`${field} !py-1 w-36`} />
          <input value={s.desc} onChange={(e) => setS((x) => ({ ...x, desc: e.target.value }))} placeholder="What happened" data-testid="re-ck-viol-desc" className={`${field} !py-1 flex-1 min-w-[140px]`} />
          <button type="button" disabled={!s.rule.trim()} onClick={() => setS((x) => ({ ...x, viol: [...x.viol, { rule: x.rule.trim(), description: x.desc.trim() }], rule: "", desc: "" }))} data-testid="re-ck-viol-add" className={btnGold}>Add violation</button></div></div>
      <div className="flex justify-end"><button type="button" onClick={save} data-testid="re-ck-extras-save" className={btnGold}>Save details</button></div>
    </div>
  );
}

export const CHECKIN_CFG = {
  key: "checkins", api: "/checkins", client: reWorkflowClient, residentClient: reApi, pref: rePref, testid: "re-ck", label: "Check-in", plural: "check-ins", noLedger: true, noDocs: true,
  summaryTone: "yellow", summaryText: (s) => `${s.count} awaiting review`,
  chips: { draft: ["grey", "Draft"], submitted: ["yellow", "Submitted"], reviewed: ["green", "Reviewed"] },
  form: [{ k: "resident_id", label: "Resident", type: "resident" }, { k: "checkin_date", label: "Check-in date", type: "date" },
    { k: "employment_status", label: "Employment status", type: "select", options: EMP }, { k: "hours_worked", label: "Hours worked", type: "number", optional: true },
    { k: "income_this_week", label: "Income this week", type: "number", optional: true }, { k: "savings_contribution", label: "Savings contribution", type: "number", optional: true },
    { k: "rent_paid", label: "Rent paid", type: "number", optional: true }, { k: "case_management_paid", label: "PACT Fee paid", type: "number", optional: true },
    { k: "mood_rating", label: "Mood (1–5)", type: "select", options: [1, 2, 3, 4, 5].map((n) => [String(n), String(n)]) }, { k: "general_notes", label: "Notes", type: "text", optional: true, wide: true }],
  actions: [
    { name: "submit", label: "Submit for review", from: ["draft"], tone: "green", before: (rec) => flushAreaNotes(rec.id) },
    { name: "review", label: "Mark reviewed", from: ["submitted"], sa: true, tone: "green", note: true, optionalNote: true, placeholder: "Review notes (optional)" },
  ],
  row: (r) => <><span className="text-nex-silver font-medium">{r.resident_name}</span><span className="font-mono text-[10px] text-nex-muted">Week {r.week_number} · {r.checkin_date}</span><span className="text-xs text-nex-muted">mood {r.mood_rating ?? "—"}</span></>,
  amount: (r) => money(r.income_this_week || 0),
  title: (r) => `${r.resident_name} · Week ${r.week_number}`,
  fields: (r) => [["Week", r.week_number], ["Date", r.checkin_date], ["Completed by", r.completed_by?.name], ["Employment", pretty(r.employment_status)], ["Hours", r.hours_worked], ["Income", money(r.income_this_week || 0)],
    ["Savings", money(r.savings_contribution || 0)], ["Rent paid", money(r.rent_paid || 0)], ["PACT Fee paid", money(r.case_management_paid || 0)],
    ["Check-in questions", r.answers?.length ? `Score ${r.answers_score} · ${r.answers.map((a) => `${a.no}. ${a.text}`).join(" · ")}` : "Not recorded"], ["Fee paid", r.program_fee_paid ? "Yes" : "No"], ["Sessions", r.attended_sessions.map(pretty).join(", ")],
    ["Violations", r.house_rule_violations.map((v) => `${v.rule}: ${v.description}`).join("; ")], ["Mood", r.mood_rating], ["Notes", r.general_notes],
    ["Counted", r.status === "draft" ? "On submit" : r.counted ? "Yes · $30 program cost ($15 pay + $15 in-kind)" : `No — ${r.not_counted_reason || "not counted"}`],
    ["Reviewed", r.reviewed_at && `${r.reviewed_by?.name} · ${r.reviewed_at.slice(0, 10)}`], ["Review notes", r.review_notes]],
  HeaderAction: CheckinReview, FormExtra: CheckinQuestions, prefillEvent: "checkin-review-saved",
  prefill: (rid, day) => reApi.get("/checkins/prefill", { resident_id: rid, checkin_date: day || undefined }).then((p) => ({
    values: { income_this_week: p.income_this_week, savings_contribution: p.savings_contribution, rent_paid: p.rent_paid, case_management_paid: p.case_management_paid },
    seed: p.answers,
    hint: [
      p.paycheck ? `Income, savings, rent and case management filled from the paycheck ending ${p.paycheck.pay_period_end}${p.paycheck.employer ? ` · ${p.paycheck.employer}` : ""}. Hours are yours to fill in.` : "No paycheck on file — enter income and savings by hand.",
      p.review ? `Weekly review saved ${p.review.reviewed_at.slice(0, 10)}.` : "!No weekly review in the last 7 days — save one with Review at the top, or note why not before submitting.",
      "After saving the draft, every profile area must be complete or noted before Submit works.",
      p.counts_from ? `Last counted check-in ${p.last_counted} · the next one counts from ${p.counts_from}.` : "First counted check-in for this resident.",
    ],
  })),
  actionsLast: true,
  Extra: ({ rec, reload }) => (<>
    <DraftQuestions rec={rec} reload={reload} />
    <CheckinAreas rec={rec} reload={reload} />
  </>),
  After: ({ rec, reload }) => <DraftExtras key={`${rec.id}-${rec.history.length}`} rec={rec} reload={reload} />,
};
export default function ReCheckinsContent() {
  const [tab, setTab] = useState("board");
  const [initial, setInitial] = useState(null);
  const checkIn = (r) => { setInitial(r.draft ? { open: r.draft } : { adding: true, resident: { resident_id: r.resident_id, name: r.name } }); setTab("list"); };
  const tabBtn = (k, l) => <button type="button" onClick={() => { setTab(k); if (k === "list") setInitial(null); }} data-testid={`re-ck-tab-${k}`} aria-pressed={tab === k}
    className={`pb-2 font-mono text-[10px] tracking-[0.2em] uppercase border-b-2 ${tab === k ? "border-nex-gold text-nex-gold" : "border-transparent text-nex-muted hover:text-nex-silver"}`}>{l}</button>;
  return (
    <div className="flex flex-col h-full">
      <div className="px-5 pt-3 flex gap-5 border-b border-white/10">{tabBtn("board", "Board")}{tabBtn("list", "Check-ins")}</div>
      <div className="flex-1 min-h-0 overflow-y-auto">{tab === "board" ? <CheckinBoard onCheckIn={checkIn} /> : <WorkflowContent key={JSON.stringify(initial)} cfg={CHECKIN_CFG} initial={initial} />}</div>
    </div>
  );
}
