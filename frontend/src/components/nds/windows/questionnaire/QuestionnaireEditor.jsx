import React, { useEffect, useState } from "react";
import { ArrowLeft, ArrowRight, Copy, Lock, Save, Send, ShieldCheck } from "lucide-react";
import { toast } from "sonner";
import { parApi, parErr } from "@/lib/partnerApi";
import { useAuth } from "@/lib/auth";
import { Checkbox } from "@/components/ui/checkbox";
import { inputCls, labelCls, GoldButton, GhostButton } from "@/components/nds/windows/resident/ui";
import { QField } from "@/components/nds/windows/questionnaire/QField";
import { PmcSignoff } from "@/components/nds/windows/questionnaire/PmcSignoff";
import { WelcomeBar } from "@/components/nds/windows/questionnaire/WelcomeBar";

const shown = (f, vals) => !f.show_if || vals[f.show_if[0]] === f.show_if[1];

function ConsentStatus({ q, onResend, link }) {
  const s = q.applicant_sign || {};
  return (
    <div data-testid="q-consent-status" className="p-3 border border-white/10 rounded-sm space-y-2 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <ShieldCheck className={`h-4 w-4 ${s.status === "signed" ? "text-emerald-300" : "text-yellow-300"}`} />
        <span className="text-nex-silver">{s.status === "signed" ? `Applicant signed · ${s.typed_name} · ${s.signed_at_local}` : s.status === "sent" ? "Consent link texted to the applicant · waiting for signature" : "Consent link not sent yet"}</span>
        {s.status !== "signed" && q.status === "submitted" && <GhostButton data-testid="q-consent-resend" onClick={onResend} className="ml-auto">Resend text</GhostButton>}
      </div>
      {s.sms_status && s.status !== "signed" && <p className="text-xs text-nex-muted">Text status: {s.sms_status}</p>}
      {link && <div className="flex items-center gap-2"><input readOnly value={link} onFocus={(e) => e.target.select()} data-testid="q-consent-link" className={`${inputCls} font-mono text-xs`} />
        <button type="button" aria-label="Copy link" data-testid="q-consent-copy" onClick={() => navigator.clipboard?.writeText(link).then(() => toast.success("Link copied"))} className="p-2 text-nex-muted hover:text-nex-gold"><Copy className="h-4 w-4" /></button></div>}
    </div>
  );
}

function SubmitStep({ q, onSubmit, busy, link, onResend }) {
  const [name, setName] = useState(q.referrer_sign?.typed_name || "");
  const [agree, setAgree] = useState(false);
  return (
    <div className="space-y-4" data-testid="q-step-consent">
      <div className="space-y-3 text-sm text-nex-silver/90 leading-relaxed p-4 border border-white/10 rounded-sm bg-black/20">
        <div className="font-mono text-[10px] tracking-[0.2em] uppercase text-nex-gold">Authorization for release of information & liability acknowledgment</div>
        {q.consent_text.map((t) => <p key={t.slice(0, 20)}>{t}</p>)}
      </div>
      <p className="text-xs text-nex-muted">The applicant signs this from a link we text to their phone after you submit. You sign below as the referring official / case manager.</p>
      {q.status === "submitted" && <ConsentStatus q={q} onResend={onResend} link={link} />}
      {q.editable && (
        <div className="space-y-3 p-4 border border-nex-gold/30 rounded-sm">
          <div><label className={labelCls}>Referring official / case manager · type your full name</label><input value={name} onChange={(e) => setName(e.target.value)} data-testid="q-referrer-name" className={inputCls} /></div>
          <label className="flex items-start gap-2 text-sm text-nex-silver cursor-pointer"><Checkbox checked={agree} onCheckedChange={(v) => setAgree(!!v)} data-testid="q-referrer-agree" className="mt-0.5" />I confirm this information is accurate to the best of my knowledge and sign as the referring official.</label>
          <GoldButton data-testid="q-submit" disabled={busy || !agree || name.trim().length < 2} onClick={() => onSubmit(name)}><Send className="h-3 w-3" /> {q.status === "submitted" ? "Save changes & re-sign" : "Submit referral"}</GoldButton>
        </div>
      )}
      {q.referrer_sign && <p className="text-xs text-nex-muted" data-testid="q-referrer-signed">Referring official signed: {q.referrer_sign.typed_name} · {new Date(q.referrer_sign.signed_at).toLocaleString()}</p>}
    </div>
  );
}

/** The 8-section Resident Intake & Referral Questionnaire. Partners: sections 1–7. Staff also see section 8 (PMC). */
export function QuestionnaireEditor({ id, schema, onBack }) {
  const { user } = useAuth();
  const staff = user?.role !== "partner_user";
  const [q, setQ] = useState(null);
  const [ans, setAns] = useState({});
  const [dirty, setDirty] = useState({});
  const [step, setStep] = useState(0);
  const [busy, setBusy] = useState(false);
  const [link, setLink] = useState("");
  const load = (d) => { setQ(d); setAns(d.answers || {}); setDirty({}); };
  useEffect(() => { parApi.get(`/questionnaires/${id}`).then(load).catch((e) => toast.error(parErr(e))); }, [id]);
  if (!q) return <p className="text-sm text-nex-muted">Loading…</p>;
  const steps = [...schema.sections.map((s) => [s.key, `${s.no}. ${s.label}`]), ["consent", "7. Consent & signatures"], ...(staff ? [["pmc", "8. PMC decision"]] : [])];
  const set = (sec, k) => (v) => { setAns((a) => ({ ...a, [sec]: { ...(a[sec] || {}), [k]: v } })); setDirty((d) => ({ ...d, [sec]: { ...(d[sec] || {}), [k]: v } })); };
  const save = async (quiet) => {
    if (!Object.keys(dirty).length) return true;
    try { const d = await parApi.put(`/questionnaires/${id}`, { answers: dirty }); load(d); if (!quiet) toast.success("Draft saved"); return true; } catch (e) { toast.error(parErr(e)); return false; }
  };
  const go = async (n) => { if (q.editable && !(await save(true))) return; setStep(n); };
  const submit = async (name) => {
    setBusy(true);
    try {
      if (await save(true)) { const d = await parApi.post(`/questionnaires/${id}/submit`, { referrer_typed_name: name, agree: true }); load(d); if (d.consent_link) setLink(d.consent_link); toast.success(d.consent_link ? "Referral submitted · consent link texted to the applicant" : "Changes saved"); }
    } catch (e) { toast.error(parErr(e)); } finally { setBusy(false); }
  };
  const resend = async () => { try { const d = await parApi.post(`/questionnaires/${id}/resend-consent`); setLink(d.consent_link); toast.success("Consent link sent again"); } catch (e) { toast.error(parErr(e)); } };
  const [key] = steps[step];
  const sec = schema.sections.find((s) => s.key === key);
  const vals = ans[key] || {};
  const locked = !q.editable || (staff && q.phi_hidden && sec?.phi);
  return (
    <div data-testid="q-editor" className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" onClick={async () => { if (q.editable) await save(true); onBack(); }} data-testid="q-back" className="inline-flex items-center gap-1 font-mono text-[10px] tracking-[0.22em] uppercase text-nex-gold"><ArrowLeft className="h-3.5 w-3.5" /> Questionnaires</button>
        <span className="text-nex-silver font-medium" data-testid="q-applicant">{`${ans.referral?.applicant_first_name || ""} ${ans.referral?.applicant_last_name || ""}`.trim() || "New applicant"}</span>
        <span className="font-mono text-[10px] uppercase text-nex-muted" data-testid="q-status">{q.status === "draft" ? "Draft" : { submitted: "Submitted", reviewing: "Under review", accepted: "Accepted", declined: "Declined", withdrawn: "Withdrawn" }[q.referral_status] || "Submitted"}</span>
        {!q.editable && <span className="inline-flex items-center gap-1 text-xs text-yellow-300"><Lock className="h-3 w-3" /> Locked · under review</span>}
      </div>
      <WelcomeBar q={q} onWatched={(rec) => setQ((x) => ({ ...x, welcome_watched: rec }))} />
      <select value={step} onChange={(e) => go(Number(e.target.value))} data-testid="q-step-select" aria-label="Section" className={`${inputCls} sm:hidden`}>
        {steps.map(([k, l], n) => <option key={k} value={n}>{l}</option>)}</select>
      <div className="hidden sm:flex flex-wrap gap-1.5" role="tablist">{steps.map(([k, l], n) => (
        <button key={k} type="button" role="tab" aria-selected={n === step} onClick={() => go(n)} data-testid={`q-step-${k}`}
          className={`px-2.5 py-1.5 rounded-sm border font-mono text-[9px] tracking-[0.14em] uppercase ${n === step ? "border-nex-gold text-nex-gold bg-nex-gold/10" : "border-white/10 text-nex-muted hover:text-nex-silver"}`}>{l}</button>))}</div>
      {sec && (
        <div className="space-y-4" data-testid={`q-section-${key}`}>
          {sec.phi && <p className="text-xs text-nex-muted flex items-center gap-1.5"><Lock className="h-3 w-3 text-nex-gold" /> Private health & legal information · encrypted{q.phi_hidden && " · hidden (needs the private-info permission)"}</p>}
          <div className="grid gap-4 md:grid-cols-2">{sec.fields.filter((f) => shown(f, vals)).map((f) => (
            <div key={f.key} className={["textarea", "multi", "choice"].includes(f.type) || f.hint ? "md:col-span-2" : ""}><QField f={f} value={vals[f.key]} onChange={set(key, f.key)} locked={locked} phiSection={sec.phi} /></div>))}</div>
        </div>
      )}
      {key === "consent" && <SubmitStep q={q} onSubmit={submit} busy={busy} link={link} onResend={resend} />}
      {key === "pmc" && <PmcSignoff q={{ ...q, me_email: (user?.email || "").toLowerCase() }} onChange={load} canNotes={q.can_pmc || user?.role === "super_admin"} />}
      <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-white/5">
        <GhostButton data-testid="q-prev" disabled={step === 0} onClick={() => go(step - 1)}><ArrowLeft className="h-3 w-3" /> Back</GhostButton>
        {q.editable && sec && <GhostButton data-testid="q-save" onClick={() => save(false)}><Save className="h-3 w-3" /> Save draft</GhostButton>}
        {step < steps.length - 1 && <GoldButton data-testid="q-next" className="ml-auto" onClick={() => go(step + 1)}>Next <ArrowRight className="h-3 w-3" /></GoldButton>}
      </div>
    </div>
  );
}
