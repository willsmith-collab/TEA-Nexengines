import React, { useEffect, useState } from "react";
import { Copy, Link2 } from "lucide-react";
import { toast } from "sonner";
import { reApi, errMsg, fmtDateTime, pretty } from "@/lib/residentApi";
import { Switch } from "@/components/ui/switch";
import { inputCls, GoldButton, Pill, Empty } from "./ui";
import { OpenResidentButton } from "@/components/nds/OpenResidentButton";

export const STATUS_TONE = { active: "green", on_leave: "yellow", graduated: "blue", exited: "dim", suspended: "red", archived: "yellow" };

function ReasonControl({ testid, options, current, onApply, label }) {
  const [to, setTo] = useState("");
  const [reason, setReason] = useState("");
  return (
    <div className="flex flex-wrap items-center gap-2">
      <span className="font-mono text-[9px] tracking-[0.2em] uppercase text-nex-muted w-24">{label}</span>
      <select value={to} onChange={(e) => setTo(e.target.value)} data-testid={`${testid}-to`} className={`${inputCls} !w-40 !py-1`}><option value="">Select…</option>{options.filter((o) => o !== current).map((o) => <option key={o} value={o}>{pretty(o)}</option>)}</select>
      <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason (required)" data-testid={`${testid}-reason`} className={`${inputCls} !w-64 !py-1`} />
      <GoldButton data-testid={`${testid}-apply`} disabled={!to || !reason.trim()} onClick={async () => { if (await onApply(to, reason)) { setTo(""); setReason(""); } }}>Apply</GoldButton>
    </div>
  );
}

export function ResidentControls({ r, meta, staff, onChanged }) {
  const [link, setLink] = useState(null);
  const [hist, setHist] = useState([]);
  const loadHist = () => reApi.get(`/sa/residents/${r.id}/history`).then((d) => setHist(d.history)).catch(() => {});
  useEffect(() => { loadHist(); }, [r.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const act = (path, body, msg) => reApi.post(path, body).then(() => { toast.success(msg); onChanged(); loadHist(); return true; }).catch((e) => { toast.error(errMsg(e)); return false; });
  const mint = async () => {
    try { const d = await reApi.post(`/sa/residents/${r.id}/magic-link`); setLink(`${window.location.origin}${d.path}`); toast.success("New link minted — previous link revoked"); loadHist(); }
    catch (e) { toast.error(errMsg(e)); }
  };
  const cms = staff.filter((u) => u.staff_permissions.includes("case_manager"));
  return (
    <div data-testid={`sa-res-controls-${r.id}`} className="p-4 bg-white/[0.02] border-t border-white/5 space-y-3">
      <ReasonControl testid={`sa-status-${r.id}`} label="Status" options={meta.statuses} current={r.status} onApply={(to, reason) => act(`/sa/residents/${r.id}/status`, { to, reason }, `Status → ${to}`)} />
      <ReasonControl testid={`sa-phase-${r.id}`} label="Phase override" options={meta.phases} current={r.current_phase} onApply={(to, reason) => act(`/sa/residents/${r.id}/phase`, { to, reason }, `Phase → ${to}`)} />
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-[9px] tracking-[0.2em] uppercase text-nex-muted w-24">Case manager</span>
        <select value={r.case_manager_id || ""} data-testid={`sa-cm-${r.id}`} className={`${inputCls} !w-56 !py-1`}
          onChange={(e) => reApi.put(`/sa/residents/${r.id}/case-manager`, { user_id: e.target.value || null }).then(() => { toast.success("Case manager updated"); onChanged(); loadHist(); }).catch((er) => toast.error(errMsg(er)))}>
          <option value="">Unassigned</option>{cms.map((u) => <option key={u.id} value={u.id}>{u.name || u.email}</option>)}</select>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-[9px] tracking-[0.2em] uppercase text-nex-muted w-24">Magic link</span>
        <GoldButton data-testid={`sa-magic-${r.id}`} onClick={mint}><Link2 className="h-3 w-3" /> Mint new link</GoldButton>
        {link && <><input readOnly value={link} data-testid={`sa-magic-url-${r.id}`} onFocus={(e) => e.target.select()} className={`${inputCls} !w-80 !py-1 font-mono text-xs`} />
          <button type="button" aria-label="Copy link" data-testid={`sa-magic-copy-${r.id}`} onClick={() => navigator.clipboard?.writeText(link).then(() => toast.success("Copied"))} className="text-nex-muted hover:text-nex-gold"><Copy className="h-3.5 w-3.5" /></button></>}
      </div>
      <ul data-testid={`sa-history-${r.id}`} className="text-xs text-nex-muted space-y-0.5 max-h-32 overflow-y-auto">
        {hist.slice(0, 12).map((h, i) => <li key={i}>{fmtDateTime(h.at)} · {pretty(h.type)} {h.from_status || h.to_status ? `${h.from_status ?? "—"} → ${h.to_status ?? "—"}` : ""} · {h.reason} · {h.actor?.name}</li>)}
      </ul>
    </div>
  );
}

export function StaffAccess() {
  const [d, setD] = useState(null);
  const load = () => reApi.get("/sa/staff").then(setD).catch((e) => toast.error(errMsg(e)));
  useEffect(() => { load(); }, []);
  if (!d) return null;
  const set = (u, key, granted) => reApi.put(`/sa/staff/${u.id}/permissions`, { key, granted }).then(() => { toast.success(`${key} ${granted ? "granted" : "removed"}`); load(); }).catch((e) => toast.error(errMsg(e)));
  if (!d.staff.length) return <Empty testId="sa-staff-empty">No staff users.</Empty>;
  return (
    <table data-testid="sa-staff-table" className="w-full text-sm">
      <thead><tr className="font-mono text-[9px] tracking-[0.16em] uppercase text-nex-muted text-left"><th className="py-2">Staff</th>{Object.keys(d.permissions).map((k) => <th key={k} className="py-2" title={d.permissions[k]}>{pretty(k)}</th>)}</tr></thead>
      <tbody>{d.staff.map((u) => (
        <tr key={u.id} data-testid={`sa-staff-${u.id}`} className="border-t border-white/5">
          <td className="py-2 pr-3"><div className="text-nex-silver">{u.name || u.email}</div><div className="text-[10px] text-nex-muted">{u.email} · {u.role}</div></td>
          {Object.keys(d.permissions).map((k) => <td key={k}><Switch checked={u.staff_permissions.includes(k)} disabled={u.role === "super_admin"} onCheckedChange={(v) => set(u, k, v)} data-testid={`sa-staff-${u.id}-${k}`} /></td>)}
        </tr>))}</tbody>
    </table>
  );
}

export const AuditRow = ({ r, children }) => (
  <li data-testid={`sa-audit-${r.id}`} className="px-3 py-2 flex items-center gap-3 text-sm"><span className="flex-1 text-nex-silver">{r.first_name} {r.last_name}</span><OpenResidentButton residentId={r.id} name={`${r.first_name} ${r.last_name}`} testid={`open-resident-audit-${r.id}`} /><Pill tone={STATUS_TONE[r.status] || "dim"}>{pretty(r.status)}</Pill>{children}</li>
);
