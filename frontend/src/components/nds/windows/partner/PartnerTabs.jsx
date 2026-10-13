import React, { useState } from "react";
import { Copy, Mail, RotateCcw } from "lucide-react";
import { toast } from "sonner";
import { parApi, parErr } from "@/lib/partnerApi";
import { Switch } from "@/components/ui/switch";
import { btnGold, Chip, Empty, ErrorBox, Loading, useLoad, when } from "@/components/nds/windows/finance/parts";

/** Send (or resend) the set-password invite; always shows the copyable one-time link (email may not deliver). */
export function InviteBox({ rec, reload }) {
  const [inv, setInv] = useState(null);
  const [busy, setBusy] = useState(false);
  if (rec.status === "inactive") return null;
  const send = async () => {
    setBusy(true);
    try { const d = await parApi.post(`/partners/${rec.id}/invite`); setInv(d); toast.success(d.email_sent ? "Invite emailed" : "Invite link ready — email not delivered"); reload(); }
    catch (e) { toast.error(parErr(e)); } finally { setBusy(false); }
  };
  const copy = () => navigator.clipboard?.writeText(inv.invite_url).then(() => toast.success("Link copied"), () => toast.error("Copy failed"));
  return (
    <div data-testid="par-invite-box" className="p-4 border border-white/10 rounded-sm space-y-2">
      <div className="flex items-center gap-3">
        <span className="font-mono text-[10px] tracking-[0.2em] uppercase text-nex-muted">Invite · {rec.invite_sent_at ? `last sent ${when(rec.invite_sent_at)}` : "not sent yet"}</span>
        <button type="button" disabled={busy} onClick={send} data-testid="par-invite-send" className={`${btnGold} ml-auto inline-flex items-center gap-1.5`}><Mail className="h-3 w-3" /> {rec.invite_sent_at ? "Resend invite" : "Send invite"}</button>
      </div>
      {inv && (
        <div className="flex items-center gap-2">
          <input readOnly value={inv.invite_url} data-testid="par-invite-url" className="flex-1 bg-black/40 border border-white/10 text-xs text-nex-silver px-2 py-1.5 rounded-sm font-mono" onFocus={(e) => e.target.select()} />
          <button type="button" onClick={copy} data-testid="par-invite-copy" aria-label="Copy invite link" className="p-1.5 text-nex-muted hover:text-nex-gold"><Copy className="h-3.5 w-3.5" /></button>
          <span data-testid="par-invite-email-status" className={`font-mono text-[9px] uppercase ${inv.email_sent ? "text-emerald-300" : "text-yellow-300"}`}>{inv.email_sent ? "emailed" : "email not sent"} · expires {inv.expires_at.slice(0, 16).replace("T", " ")}</span>
        </div>
      )}
    </div>
  );
}

export function PartnerAssignmentsTab({ rec }) {
  const [state, load] = useLoad(() => parApi.get("/assignments", { partner_id: rec.id }), [rec.id]);
  if (state.loading && !state.data) return <Loading testid="par-dir-asg-loading" />;
  if (state.error) return <ErrorBox testid="par-dir-asg-error" error={state.error} onRetry={load} />;
  const rows = state.data.records;
  if (!rows.length) return <Empty testid="par-dir-asg-empty">No assignments yet — add one from the Assignments card.</Empty>;
  return (
    <ul data-testid="par-dir-asg-list" className="p-5 space-y-2">
      {rows.map((a) => (
        <li key={a.id} data-testid={`par-dir-asg-${a.id}`} className="flex items-center gap-3 text-sm">
          <span className="text-nex-silver">{a.resident_id ? a.resident_name : "Program-wide"}</span>
          <Chip tone={a.status === "active" ? "green" : "grey"}>{a.status}</Chip>
          <span className="font-mono text-[10px] text-nex-muted">since {a.assigned_at.slice(0, 10)}{a.end_date ? ` · ends ${a.end_date}` : ""}</span>
        </li>
      ))}
    </ul>
  );
}

export function PartnerPermissionsTab({ rec, reload }) {
  const [state, load] = useLoad(() => parApi.get(`/partners/${rec.id}/permissions`), [rec.id]);
  const [busy, setBusy] = useState(null);
  const set = async (key, granted) => {
    setBusy(key);
    try { await parApi.put(`/partners/${rec.id}/permissions/${key}`, { granted }); toast.success(granted === null ? "Reset to type default" : `${key} ${granted ? "granted" : "denied"}`); await load(); reload(); }
    catch (e) { toast.error(parErr(e)); } finally { setBusy(null); }
  };
  if (state.loading && !state.data) return <Loading testid="par-perm-loading" />;
  if (state.error) return <ErrorBox testid="par-perm-error" error={state.error} onRetry={load} />;
  return (
    <div data-testid="par-perm-tab" className="p-5 space-y-1">
      <p className="text-xs text-nex-muted pb-2">Overrides beat the type default. Resident data is still limited to assigned residents unless access_all_residents is granted.</p>
      {Object.entries(state.data.permissions).map(([key, p]) => (
        <div key={key} data-testid={`par-perm-${key}`} className="flex items-center gap-3 py-2 border-t border-white/5">
          <div className="min-w-0"><div className="text-sm text-nex-silver">{p.label}</div><div className="font-mono text-[10px] text-nex-muted">{key}</div></div>
          <Chip tone={p.source === "override" ? (p.granted ? "green" : "red") : "grey"} data-testid={`par-perm-${key}-source`}>{p.source === "override" ? "SA override" : "Type default"}</Chip>
          {p.source === "override" && <button type="button" disabled={busy === key} onClick={() => set(key, null)} data-testid={`par-perm-${key}-reset`} aria-label="Reset to default" className="text-nex-muted hover:text-nex-gold"><RotateCcw className="h-3.5 w-3.5" /></button>}
          <Switch className="ml-auto" checked={p.granted} disabled={busy === key} onCheckedChange={(v) => set(key, v)} data-testid={`par-perm-${key}-toggle`} />
        </div>
      ))}
    </div>
  );
}
