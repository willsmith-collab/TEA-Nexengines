import React, { useEffect, useState } from "react";
import { CheckCircle2, Loader2, Lock, Save } from "lucide-react";
import { toast } from "sonner";
import { reApi, errMsg, fmtDateTime, pretty, INTAKE_LABEL, INTAKE_TONE } from "@/lib/residentApi";
import { inputCls, labelCls, GoldButton, Pill, ErrorLine } from "./ui";

function Field({ f, value, onChange, sk }) {
  const tid = `intake-${sk}-${f.key}`;
  if (f.type === "checkbox") return <label className="flex items-center gap-2 text-sm text-nex-silver col-span-full"><input type="checkbox" checked={!!value} onChange={(e) => onChange(e.target.checked)} data-testid={tid} /> {f.label}{f.required && " *"}</label>;
  const common = { value: value ?? "", onChange: (e) => onChange(f.type === "number" ? (e.target.value === "" ? "" : Number(e.target.value)) : e.target.value), "data-testid": tid, className: inputCls };
  return (
    <div className={f.type === "textarea" ? "sm:col-span-2" : ""}>
      <label className={labelCls}>{f.label}{f.required && " *"}</label>
      {f.type === "select" ? <select {...common}><option value="">Select…</option>{f.options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
        : f.type === "textarea" ? <textarea rows={2} {...common} /> : <input type={f.type} {...common} />}
    </div>
  );
}

/** Structured intake editor — one card per section; PHI section only rendered when the API returns it. */
export default function IntakeEditor({ resident, onChanged }) {
  const [form, setForm] = useState(null);
  const [draft, setDraft] = useState({});
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    let live = true;  // a late or repeated load never wipes what's already being typed
    reApi.get(`/residents/${resident.id}/intake-form`).then((d) => { if (!live) return; setForm((f) => { if (!f) setDraft(d.sections || {}); return d; }); }).catch((e) => live && setError(errMsg(e)));
    return () => { live = false; };
  }, [resident.id]);
  if (!form) return error ? <ErrorLine testId="intake-error">{error}</ErrorLine> : <Loader2 className="h-4 w-4 animate-spin text-nex-gold" />;
  const set = (sk, k) => (v) => setDraft((d) => ({ ...d, [sk]: { ...(d[sk] || {}), [k]: v } }));
  const save = async (sk) => {
    setBusy(sk); setError(null);
    const vals = Object.fromEntries(form.schema.find((s) => s.key === sk).fields.map((f) => [f.key, draft[sk]?.[f.key] ?? (f.type === "checkbox" ? false : null)]));
    try { const d = await reApi.put(`/residents/${resident.id}/intake-form`, { sections: { [sk]: vals } }); setForm(d); setDraft(d.sections); toast.success("Section saved"); onChanged?.(); }
    catch (e) { setError(errMsg(e)); } finally { setBusy(null); }
  };
  const complete = async () => {
    setBusy("complete"); setError(null);
    try { setForm(await reApi.post(`/residents/${resident.id}/intake-form/complete`)); toast.success("Intake complete"); onChanged?.(); }
    catch (e) { setError(errMsg(e)); } finally { setBusy(null); }
  };
  return (
    <div data-testid="intake-editor" className="space-y-4">
      <div className="flex items-center gap-2">
        <Pill tone={INTAKE_TONE[form.status]} data-testid="intake-status">{INTAKE_LABEL[form.status]}</Pill>
        {!form.can_view_phi && <span data-testid="intake-phi-hidden" className="inline-flex items-center gap-1 text-[11px] text-nex-muted"><Lock className="h-3 w-3" /> Health &amp; Legal hidden (needs view_resident_phi)</span>}
        {form.status !== "complete" && <GoldButton data-testid="intake-complete" onClick={complete} disabled={busy === "complete"} className="ml-auto"><CheckCircle2 className="h-3 w-3" /> Mark complete</GoldButton>}
      </div>
      <ErrorLine testId="intake-error">{error}</ErrorLine>
      {form.schema.map((s) => (
        <section key={s.key} data-testid={`intake-section-${s.key}`} className={`p-4 border rounded-sm space-y-3 ${s.phi ? "border-red-400/30" : "border-white/10"}`}>
          <div className="flex items-center gap-2"><h4 className="font-mono text-[10px] tracking-[0.2em] uppercase text-nex-gold">{s.label}</h4>{s.phi && <Pill tone="red">PHI · encrypted</Pill>}
            {s.key === "agreement" && draft.agreement?.agreed_at && <span data-testid="intake-agreed-at" className="text-[11px] text-nex-muted">signed {fmtDateTime(draft.agreement.agreed_at)}</span>}
            <GoldButton data-testid={`intake-save-${s.key}`} onClick={() => save(s.key)} disabled={busy === s.key} className="ml-auto">{busy === s.key ? <Loader2 className="h-3 w-3 animate-spin" /> : <Save className="h-3 w-3" />} Save</GoldButton></div>
          <div className="grid sm:grid-cols-2 gap-3">{s.fields.map((f) => <Field key={f.key} f={f} sk={s.key} value={draft[s.key]?.[f.key]} onChange={set(s.key, f.key)} />)}</div>
        </section>
      ))}
      {form.legacy_answers && (
        <details data-testid="intake-legacy" className="p-4 border border-white/10 rounded-sm"><summary className="cursor-pointer font-mono text-[10px] tracking-[0.2em] uppercase text-nex-muted">Legacy hoh2life intake answers (read-only)</summary>
          <dl className="mt-3 grid sm:grid-cols-2 gap-3 text-sm">{Object.entries(form.legacy_answers).map(([k, v]) => <div key={k}><dt className="text-[10px] uppercase text-nex-muted">{pretty(k.replace(/_[0-9a-f]{6}$/, ""))}</dt><dd className="text-nex-silver">{String(v ?? "—")}</dd></div>)}</dl></details>
      )}
    </div>
  );
}
