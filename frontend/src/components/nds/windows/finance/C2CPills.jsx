import React, { useState } from "react";
import { MessageSquare } from "lucide-react";
import { toast } from "sonner";
import { finApi, finErr } from "@/lib/financeApi";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useFloatingWindows } from "@/lib/floatingWindows";
import { useAuth } from "@/lib/auth";
import { isSuperAdminUser } from "@/lib/placement";
import { HistoryPill, PreviewPill } from "./C2CWarn";

const CARDS = { employed: ["cap_fin_02"], schedule: ["cap_00"], paycheck: ["cap_fin_02"], rent_pact: ["cap_00"], loc: ["cap_00"], checkin: ["cap_re_checkin", "cap_00"],
  session: ["cap_re_checkin", "cap_00"], documents: ["cap_re_docs", "cap_doc_center", "cap_00"], baseline: ["cap_00"], ncn: ["cap_fin_04"] };  // board you need to open each pill

const satOf = () => { const d = new Date(); d.setDate(d.getDate() - ((d.getDay() + 1) % 7) + 2); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };  // Monday of this Sat→Fri week

export const AREAS = [["employed", "Employed", "EMP"], ["schedule", "Schedule", "SCH"], ["paycheck", "Paycheck", "PAY"], ["rent_pact", "Rent & PACT", "R&P"], ["loc", "LOC", "LOC"],
  ["checkin", "Check-in", "CHK"], ["session", "CM session", "CM"], ["documents", "Docs", "DOC"], ["baseline", "Baseline", "BASE"], ["ncn", "No NCN", "NCN"]];
const TIP = { employed: "Marked employed with an employer", schedule: "Work shifts on the schedule this week", paycheck: "Working residents: a paycheck or invoice for the previous Friday (not working = green)",
  rent_pact: "Working residents: last Friday's Rent and PACT Fee paid (not working = green)", loc: "Working residents who owe on their line of credit: paid something toward it in last Friday's week (not working or nothing owed = green)", checkin: "Weekly check-in in the last 7 days", session: "Case manager session in the last 7 days",
  documents: "Every required document signed", baseline: "C2C baseline completed", ncn: "No open NCN" };

const reviewed = (a) => Object.fromEntries(Object.keys(a?.review || {}).map((k) => [k, true]));  // staff-reviewed pills are green this week
const status = (r, a, open) => ({ employed: r.employed && !!r.employer, schedule: !!r.work_hours, paycheck: r.paycheck_this_week || (r.week_invoices || []).length > 0, ncn: !open, ...(a || {}), ...reviewed(a) });
const byLine = (a, k) => { const x = a?.review?.[k]; return x ? ` · staff reviewed by ${x.by?.name} on ${new Date(x.at).toLocaleString()}` : ""; };
const portalOk = (seen) => !!seen && Math.floor((Date.now() - Date.parse(seen)) / 3.6e6) <= 24;

/** How many pills are red for this resident (only the shown ones when a filter is on); used for the worst-to-best sort. */
export function redCount(r, a, open, show) {
  const v = status(r, a, open);
  const on = (k) => !show?.length || show.includes(k);
  return AREAS.filter(([k]) => on(k) && !v[k]).length + (a && on("portal") && !a.review?.portal && !portalOk(a.portal_seen) ? 1 : 0);
}

/** Every C2C compliance area for one resident: green met, red not. */
export function C2CPills({ r, a, open, onNcn, show }) {
  const { openWindow } = useFloatingWindows();
  const { user } = useAuth();
  const vis = isSuperAdminUser(user) ? null : user?.visible_cards;
  const may = (k) => !Array.isArray(vis) || CARDS[k].some((c) => vis.includes(c));
  const name = `${r.first_name} ${r.last_name}`;
  const file = (tab, label) => openWindow("campus_residents", { title: `Campus Residents · ${name}`, focus: { residentId: r.id, tab }, nonce: `${label}-${Date.now()}` });
  const go = {
    employed: () => openWindow("fin_paychecks", { title: "Paycheck Intake" }),
    schedule: () => openWindow("res_work_schedule", { title: `Work schedule · ${name}`, residentId: r.id, startWeek: satOf() }),
    paycheck: () => openWindow("fin_paycheck_form", { title: `Log paycheck · ${name}`, residentId: r.id }),
    rent_pact: () => file("financial", "rent"),
    loc: () => file("financial", "loc"),
    checkin: () => file("checkins", "checkin"),
    session: () => openWindow("re_session", { title: `Sit-Down Session · ${name}`, residentId: r.id, name }),
    documents: () => file("documents", "docs"),
    baseline: () => file("roadmap", "baseline"),
    ncn: () => onNcn(r),
  };
  const v = status(r, a, open);
  return (
    <div className="flex flex-nowrap gap-2" data-testid={`c2c-pills-${r.id}`}>
      {AREAS.filter(([k]) => !show?.length || show.includes(k)).map(([k, label, short]) => {
        const tone = v[k] ? "border-emerald-400/60 text-emerald-300 bg-emerald-500/10" : "border-red-400/60 text-red-300 bg-red-500/10";
        const cls = `font-mono text-[9px] tracking-[0.08em] uppercase px-2.5 py-0.5 rounded-full border whitespace-nowrap transition-colors ${tone}`;
        const waits = k === "documents" && a?.docs_waiting?.length ? ` · waiting to sign: ${a.docs_waiting.join(", ")} (Document Engine grid or the resident's portal)` : "";
        const tip = `${TIP[k]} · ${v[k] ? "in compliance" : "not in compliance"}${waits}${byLine(a, k)}`;
        return may(k)
          ? <button type="button" key={k} onClick={(e) => { e.stopPropagation(); go[k](); }} title={`${label}: ${tip} · open to fix`} aria-label={label} data-testid={`c2c-${k}-${r.id}`} data-ok={v[k] ? "yes" : "no"}
              className={`${cls} ${v[k] ? "hover:bg-emerald-500/25" : "hover:bg-red-500/25"}`}>{short}</button>
          : <span key={k} title={`${label}: ${tip} · you don't have access to open this area`} aria-label={label} data-testid={`c2c-${k}-${r.id}`} data-ok={v[k] ? "yes" : "no"} data-locked="yes" className={`${cls} cursor-not-allowed opacity-80`}>{short}</span>;
      })}
    </div>
  );
}

/** Hours since the resident was last in their portal: red after 24h or never. */
export function PortalPill({ r, seen, review }) {
  const h = seen ? Math.max(0, Math.floor((Date.now() - Date.parse(seen)) / 3.6e6)) : null;
  const ok = (h !== null && h <= 24) || !!review?.portal;
  const tone = ok ? "border-emerald-400/60 text-emerald-300 bg-emerald-500/10" : "border-red-400/60 text-red-300 bg-red-500/10";
  return <span data-testid={`c2c-portal-${r.id}`} data-ok={ok ? "yes" : "no"} title={`Portal login: ${seen ? `last in their portal ${new Date(seen).toLocaleString()}` : "Never signed in to their portal"}${byLine({ review }, "portal")}`}
    className={`font-mono text-[9px] tracking-[0.12em] uppercase px-1.5 py-0.5 rounded-full border whitespace-nowrap ${tone}`}>PRT {h === null ? "—" : h > 48 ? `${Math.floor(h / 24)}d` : `${h}h`}</span>;
}

/** Text the resident straight from the board. */
const SMS_TONE = { red: "border-red-400/70 text-red-200 bg-red-500/15 hover:bg-red-500/25", green: "border-emerald-400/70 text-emerald-200 bg-emerald-500/15 hover:bg-emerald-500/25",
  blue: "border-sky-400/60 text-sky-200 hover:bg-sky-500/15", loading: "border-white/20 text-white/50 hover:bg-white/10" };
const SMS_TIP = { red: "Compliance notice sent · not acknowledged in their portal yet", green: "Acknowledged in their portal in the last 24 hours", blue: "No unacknowledged notice · send a text to this resident", loading: "Checking notice status…" };

export function TextPill({ r, onSent, state = "loading" }) {
  const [open, setOpen] = useState(false);
  const [msg, setMsg] = useState("");
  const [staff, setStaff] = useState(null);
  const [cc, setCc] = useState([]);
  const [ncn, setNcn] = useState(false);
  const [busy, setBusy] = useState(false);
  const show = () => { setOpen(true); if (!staff) finApi.get("/penalties/c2c/staff").then((d) => setStaff(d.staff)).catch(() => setStaff([])); };
  const send = async () => {
    setBusy(true);
    try {
      const d = await finApi.post(`/penalties/c2c/${r.id}/text`, { message: msg, cc_staff_ids: cc, ncn });
      const ok = ["sent", "queued"].includes(d.status);
      toast[ok ? "success" : "error"](`${ok ? `Text sent to ${r.first_name}` : `Text to ${r.first_name} didn't go through (${String(d.status).replace(/_/g, " ")})`}${d.ncn_penalty_id ? " · NCN given, $10.00 added to their line of credit" : ""}${d.copied?.length ? ` · copied ${d.copied.join(", ")}` : ""}`);
      setOpen(false); setMsg(""); setCc([]); setNcn(false);
      if (d.ncn_penalty_id) onSent?.();
    }
    catch (e) { toast.error(finErr(e)); } finally { setBusy(false); }
  };
  return <>
    <button type="button" onClick={show} data-testid={`c2c-sms-${r.id}`} data-state={state} title={SMS_TIP[state] || SMS_TIP.blue}
      className={`inline-flex items-center gap-1 font-mono text-[9px] tracking-[0.12em] uppercase px-1.5 py-0.5 rounded-full border transition-colors ${SMS_TONE[state] || SMS_TONE.blue}`}><MessageSquare className="h-3 w-3" /> SMS</button>
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="bg-[#0b1220] border-white/15 text-white" data-testid={`c2c-sms-dialog-${r.id}`}>
        <DialogHeader><DialogTitle>Text {r.first_name} {r.last_name}</DialogTitle></DialogHeader>
        <div className="flex flex-wrap items-start gap-2"><HistoryPill rid={r.id} /><PreviewPill rid={r.id} /></div>
        <textarea value={msg} onChange={(e) => setMsg(e.target.value)} rows={4} maxLength={600} placeholder="Type your message" data-testid="c2c-sms-message"
          className="w-full bg-black/40 border border-white/15 rounded-sm p-2 text-sm" />
        <div className="space-y-1" data-testid="c2c-sms-cc">
          <div className="text-xs text-white/60">Copy staff (optional) · they get the same text so they can see the issue</div>
          {staff === null ? <div className="text-xs text-white/40">Loading staff…</div> : !staff.length ? <div className="text-xs text-white/40">No staff with a mobile number</div> : (
            <div className="flex flex-wrap gap-1.5 max-h-32 overflow-y-auto">{staff.map((u) => { const on = cc.includes(u.id); return (
              <button type="button" key={u.id} onClick={() => setCc((c) => (on ? c.filter((x) => x !== u.id) : [...c, u.id]))} aria-pressed={on} data-testid={`c2c-sms-cc-${u.id}`}
                className={`text-xs px-2 py-0.5 rounded-full border ${on ? "border-sky-400 text-sky-200 bg-sky-500/15" : "border-white/15 text-white/60 hover:text-white"}`}>{u.name}</button>); })}</div>)}
        </div>
        <label className="flex items-start gap-2 text-xs cursor-pointer" data-testid="c2c-sms-ncn-label">
          <input type="checkbox" checked={ncn} onChange={(e) => setNcn(e.target.checked)} data-testid="c2c-sms-ncn" className="mt-0.5" />
          <span><span className="text-red-300 font-medium">Give an NCN with this text</span><span className="block text-white/50">Adds $10.00 restitution to {r.first_name}'s line of credit and tells them in the text</span></span>
        </label>
        <div className="flex justify-between items-center text-xs text-white/50"><span>{msg.length}/600{cc.length ? ` · copying ${cc.length}` : ""}</span>
          <button type="button" disabled={busy || !msg.trim()} onClick={send} data-testid="c2c-sms-send" className="tick-btn-primary !py-1 !px-3 text-xs">{busy ? "Sending…" : ncn ? "Send text + NCN" : "Send text"}</button></div>
      </DialogContent>
    </Dialog>
  </>;
}
