import React, { useState } from "react";
import { toast } from "sonner";
import { peopleApi, peopleErr } from "@/lib/peopleApi";
import { EditToggle, GoldButton, inputCls, labelCls } from "@/components/nds/windows/resident/ui";

/** Contact details and the signing profile (the details their documents are filled in with). */
export default function PersonProfile({ kind, pid, data, onChanged }) {
  const { person: p, profile } = data;
  const [editing, setEditing] = useState(false);
  const [vals, setVals] = useState(profile.values);
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try { await peopleApi.put(`/${kind}/${pid}/profile`, { values: vals }); toast.success("Profile saved"); setEditing(false); onChanged(); }
    catch (e) { toast.error(peopleErr(e)); } finally { setBusy(false); }
  };
  const info = [["Email", p.email], ["Phone", p.phone], [kind === "staff" ? "Title" : "Organization", p.subtitle],
    ...(kind === "staff" ? [["Role", p.role === "super_admin" ? "Super Admin" : "Staff"], ["Permissions", (p.permissions || []).join(", ") || "None"]] : []),
    ...(kind === "partner" ? [["Partner type", (p.partner_type || "").replace(/_/g, " ")]] : []), ["Added", (p.created_at || "").slice(0, 10)]];
  return (
    <div className="space-y-6" data-testid="person-profile">
      <section className="space-y-2">
        <div className={labelCls}>Account</div>
        <dl className="grid sm:grid-cols-2 gap-x-6 gap-y-2 text-sm">{info.map(([k, v]) => (
          <div key={k}><dt className="text-xs text-nex-muted">{k}</dt><dd className="text-nex-silver break-words" data-testid={`person-profile-${k.toLowerCase().replace(/\s/g, "-")}`}>{v || "—"}</dd></div>))}</dl>
      </section>
      <section className="space-y-3">
        <div className="flex items-center justify-between"><div className={labelCls}>Signing profile {profile.complete ? "· complete" : "· not finished"}</div>
          <EditToggle editing={editing} setEditing={(v) => { setEditing(v); setVals(profile.values); }} label="Edit profile" testId="person-profile" /></div>
        <div className="grid sm:grid-cols-2 gap-3">{profile.fields.map((f) => (
          <label key={f.key} className="block"><span className={labelCls}>{f.label}{f.required ? " *" : ""}</span>
            {editing ? <input value={vals[f.key] || ""} onChange={(e) => setVals({ ...vals, [f.key]: e.target.value })} data-testid={`person-profile-input-${f.key}`} className={inputCls} />
              : <span className="block text-sm text-nex-silver" data-testid={`person-profile-value-${f.key}`}>{profile.values[f.key] || "—"}</span>}
          </label>))}</div>
        {editing && <GoldButton disabled={busy} onClick={save} data-testid="person-profile-save">Save profile</GoldButton>}
      </section>
    </div>
  );
}
