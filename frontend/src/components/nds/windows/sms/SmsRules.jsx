import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { apiClient } from "@/lib/auth";
import { Switch } from "@/components/ui/switch";
import { btnGold, field } from "@/components/nds/windows/finance/parts";

const et = (v) => `${new Date(v).toLocaleString([], { timeZone: "America/New_York", dateStyle: "medium", timeStyle: "short" })} ET`;
const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

function Rule({ r, canEdit, onSaved }) {
  const [f, setF] = useState(r);
  const [pv, setPv] = useState(null);
  const save = async (next = f) => {
    try { await apiClient.put(`/sms/rules/${r.trigger}`, { enabled: next.enabled, audience: next.audience, day: next.day, time: next.time, message: next.message, urgent: next.urgent }); toast.success("Rule saved"); onSaved(); }
    catch (e) { toast.error(e?.response?.data?.detail || "Couldn't save"); }
  };
  const preview = () => apiClient.get(`/sms/rules/${r.trigger}/preview`).then(({ data }) => setPv(data)).catch(() => toast.error("Couldn't preview"));
  const aud = f.audience || { kind: "all_residents" };
  return (
    <div data-testid={`sms-rule-${r.trigger}`} className="p-3 rounded-sm border border-white/10 space-y-2">
      <div className="flex items-center gap-3">
        <span className="flex-1 text-sm text-nex-silver font-semibold">{r.label}</span>
        {r.next_at && <span className="text-[10px] text-nex-muted">next {et(r.next_at)}</span>}
        <Switch checked={!!f.enabled} disabled={!canEdit} onCheckedChange={(v) => { const n = { ...f, enabled: v }; setF(n); save(n); }} data-testid={`sms-rule-switch-${r.trigger}`} />
      </div>
      <div className="flex flex-wrap gap-2 text-xs">
        <select disabled={!canEdit} value={aud.kind} onChange={(e) => setF({ ...f, audience: { kind: e.target.value, value: "" } })} data-testid={`sms-rule-audience-${r.trigger}`} className={`${field} py-1`}>
          <option value="all_residents">All residents</option><option value="phase">One phase</option><option value="person">One resident (id)</option><option value="partner">A partner's residents (partner id)</option><option value="fin_admin">Financial Admin + super admins</option><option value="pact_owed">Residents who still owe PACT</option></select>
        {!["all_residents", "fin_admin", "pact_owed"].includes(aud.kind) && <input disabled={!canEdit} value={aud.value || ""} onChange={(e) => setF({ ...f, audience: { ...aud, value: e.target.value } })} placeholder={aud.kind === "phase" ? "Phase" : "Id"} data-testid={`sms-rule-audience-value-${r.trigger}`} className={`${field} py-1 w-40`} />}
        {r.event ? <span className="text-nex-muted self-center">Sends when an NCN is recorded</span> : <>
          <select disabled={!canEdit} value={f.day ?? 0} onChange={(e) => setF({ ...f, day: Number(e.target.value) })} data-testid={`sms-rule-day-${r.trigger}`} className={`${field} py-1`}>{DAYS.map((d, i) => <option key={d} value={i}>{d}</option>)}</select>
          <input disabled={!canEdit} type="time" value={f.time || ""} onChange={(e) => setF({ ...f, time: e.target.value })} data-testid={`sms-rule-time-${r.trigger}`} className={`${field} py-1`} /></>}
        <label className="inline-flex items-center gap-1 text-nex-muted"><input disabled={!canEdit} type="checkbox" checked={!!f.urgent} onChange={(e) => setF({ ...f, urgent: e.target.checked })} data-testid={`sms-rule-urgent-${r.trigger}`} className="accent-amber-400" /> Urgent (ignores quiet hours)</label>
      </div>
      <textarea disabled={!canEdit} value={f.message} onChange={(e) => setF({ ...f, message: e.target.value })} rows={2} data-testid={`sms-rule-message-${r.trigger}`} className={`${field} w-full text-xs`} />
      <div className="flex gap-2">
        {canEdit && <button type="button" onClick={() => save()} data-testid={`sms-rule-save-${r.trigger}`} className={btnGold}>Save</button>}
        <button type="button" onClick={preview} data-testid={`sms-rule-preview-${r.trigger}`} className={btnGold}>Preview who would get this next</button>
      </div>
      {pv && <div data-testid={`sms-rule-preview-list-${r.trigger}`} className="text-[11px] text-nex-muted max-h-40 overflow-y-auto">
        <div className="text-nex-silver">{pv.will_send} of {pv.people.length} would get it{pv.next_at ? ` · ${et(pv.next_at)}` : ""}</div>
        {pv.people.map((p, i) => <div key={i}>{p.name} · {p.phone || "—"} · {p.status}</div>)}</div>}
    </div>
  );
}

/** When to send: one switch per trigger with audience, timing and quiet hours (9 PM to 8 AM unless urgent). */
export function SmsRules({ canEdit, Card, Icon }) {
  const [d, setD] = useState(null);
  const load = () => apiClient.get("/sms/rules").then(({ data }) => setD(data)).catch(() => setD({ rules: [] }));
  useEffect(() => { load(); }, []);
  return (
    <Card id="rules" title="When to send" Icon={Icon}>
      <p className="text-[11px] text-nex-muted">Quiet hours: {d?.quiet_hours || "9 PM to 8 AM Eastern"} · no texts unless the rule is marked urgent.{!canEdit && " Only super admins can change rules."}</p>
      {(d?.rules || []).map((r) => <Rule key={`${r.trigger}-${r.updated_at || ""}`} r={r} canEdit={canEdit} onSaved={load} />)}
    </Card>
  );
}
