import React, { useState } from "react";
import { toast } from "sonner";
import { money } from "@/lib/financeApi";
import { parErr, portalApi } from "@/lib/partnerApi";
import { Empty, ErrorBox, Loading, useLoad } from "@/components/nds/windows/finance/parts";
import { inputCls } from "@/pages/partner/PartnerLoginPage";

const CHIP = { submitted: "text-yellow-300", reviewing: "text-sky-300", accepted: "text-emerald-300", declined: "text-red-300", withdrawn: "text-white/40",
  active: "text-emerald-300", completed: "text-white/50", cancelled: "text-red-300", processed: "text-emerald-300", pending: "text-yellow-300", voided: "text-white/40" };
const Status = ({ s }) => <span className={`font-mono text-[10px] uppercase tracking-[0.16em] ${CHIP[s] || "text-white/50"}`}>{s}</span>;

function List({ path, testid, empty, render }) {
  const [state, load] = useLoad(() => portalApi.get(path), [path]);
  if (state.loading && !state.data) return <Loading testid={`${testid}-loading`} />;
  if (state.error) return <ErrorBox testid={`${testid}-error`} error={state.error} onRetry={load} />;
  const rows = state.data.records;
  if (!rows.length) return <Empty testid={`${testid}-empty`}>{empty(state.data)}</Empty>;
  return <ul data-testid={testid} className="divide-y divide-white/5 border border-white/10 rounded-md">{rows.map((r) => <li key={r.id} data-testid={`${testid}-${r.id}`} className="px-4 py-3 flex flex-wrap items-center gap-3 text-sm">{render(r)}</li>)}</ul>;
}

export const PortalAgency = () => <List path="/portal/agency-distributions" testid="portal-agency" empty={(d) => (d.organization ? `No distributions recorded for ${d.organization}.` : "No organization on your profile yet.")}
  render={(r) => <><span>{r.agency_name}</span><span className="font-mono text-[10px] text-white/40">{r.distribution_date} · {r.direction}</span><span className="text-white/50 truncate max-w-[220px]">{r.purpose}</span><Status s={r.status} /><span className="ml-auto font-mono text-[#d4a017]">{money(r.amount)}</span></>} />;

export const PortalSponsorships = () => <List path="/portal/sponsorships" testid="portal-sponsorships" empty={() => "No sponsorships on file yet."}
  render={(r) => <><span>{r.description}</span><span className="font-mono text-[10px] text-white/40">{r.sponsorship_type.replace("_", " ")} · from {r.start_date}{r.end_date ? ` to ${r.end_date}` : ""}</span><Status s={r.status} /><span className="ml-auto font-mono text-[#d4a017]">{r.amount == null ? "In-kind" : money(r.amount)}</span></>} />;

const blank = () => ({ referral_date: new Date().toISOString().slice(0, 10), first_name: "", last_name: "", phone: "", email: "", age: "", situation_summary: "" });

export function PortalReferrals() {
  const [f, setF] = useState(blank);
  const [busy, setBusy] = useState(false);
  const [nonce, setNonce] = useState(0);
  const set = (k) => (e) => setF((s) => ({ ...s, [k]: e.target.value }));
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    try { await portalApi.post("/portal/referrals", { ...f, age: f.age ? Number(f.age) : null }); toast.success("Referral submitted"); setF(blank()); setNonce((n) => n + 1); }
    catch (err) { toast.error(parErr(err)); } finally { setBusy(false); }
  };
  const inp = (k, ph, type = "text", req = false) => <input type={type} required={req} placeholder={ph} value={f[k]} onChange={set(k)} data-testid={`portal-ref-${k}`} className={`${inputCls} !py-2 !text-sm`} />;
  return (
    <div className="space-y-6">
      <form onSubmit={submit} data-testid="portal-ref-form" className="space-y-3 border border-white/10 rounded-md p-4">
        <div className="font-mono text-[10px] tracking-[0.2em] uppercase text-[#d4a017]">Refer someone</div>
        <div className="grid sm:grid-cols-2 gap-2">{inp("first_name", "First name", "text", true)}{inp("last_name", "Last name", "text", true)}{inp("phone", "Phone")}{inp("email", "Email", "email")}{inp("age", "Age", "number")}{inp("referral_date", "Date", "date", true)}</div>
        <textarea required placeholder="Situation summary" value={f.situation_summary} onChange={set("situation_summary")} data-testid="portal-ref-situation_summary" rows={3} className={`${inputCls} !text-sm`} />
        <button type="submit" disabled={busy} data-testid="portal-ref-submit" className="rounded-md bg-[#d4a017] text-black font-semibold px-5 py-2 text-sm hover:bg-[#e8b62a] transition-colors disabled:opacity-50">Submit referral</button>
      </form>
      <List key={nonce} path="/portal/referrals" testid="portal-referrals" empty={() => "You haven't submitted any referrals yet."}
        render={(r) => <><span>{r.first_name} {r.last_name}</span><span className="font-mono text-[10px] text-white/40">{r.referral_date}</span><Status s={r.status} />{r.decision_notes && <span className="text-white/50 text-xs">· {r.decision_notes}</span>}</>} />
    </div>
  );
}
