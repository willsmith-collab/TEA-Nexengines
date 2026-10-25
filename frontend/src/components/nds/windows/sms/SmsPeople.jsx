import React, { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { Users, AlertTriangle } from "lucide-react";
import { apiClient } from "@/lib/auth";
import { Switch } from "@/components/ui/switch";
import { btnGold, field, when, Loading } from "@/components/nds/windows/finance/parts";

const Box = ({ children }) => (
  <section data-testid="sms-card-people" className="p-4 rounded-md border border-white/10 bg-white/[0.02] space-y-3">
    <div className="flex items-center gap-2 text-nex-silver font-semibold"><Users className="h-4 w-4 text-nex-gold" />Who gets SMS</div>{children}
  </section>
);

/** Every resident, staff member and partner contact with their SMS switch. STOP replies lock it off until they reply START. */
export function SmsPeople() {
  const [rows, setRows] = useState(null);
  const [f, setF] = useState({ q: "", type: "", state: "" });
  const [sel, setSel] = useState([]);
  const [note, setNote] = useState("");
  const load = useCallback(() => apiClient.get("/sms/people").then(({ data }) => setRows(data.people)).catch((e) => toast.error(e?.response?.data?.detail || "Couldn't load people")), []);
  useEffect(() => { load(); }, [load]);
  const flip = async (keys, on) => {
    try {
      const { data } = await apiClient.post("/sms/people/toggle", { keys, on, note });
      toast.success(`${data.changed} switched ${on ? "on" : "off"}${data.blocked.length ? ` · ${data.blocked.length} not changed (${data.blocked[0].reason})` : ""}`);
      setSel([]); load();
    } catch (e) { toast.error(e?.response?.data?.detail || "Couldn't save"); }
  };
  if (!rows) return <Box><Loading testid="sms-people-loading" /></Box>;
  const q = f.q.toLowerCase();
  const share = rows.reduce((m, x) => (x.phone ? { ...m, [x.phone]: (m[x.phone] || 0) + 1 } : m), {});
  const shown = rows.filter((x) => (!q || x.name.toLowerCase().includes(q) || (x.phone || "").includes(q.replace(/\D/g, "") || "~")) && (!f.type || x.type === f.type) && (!f.state || x.state === f.state));
  const pickable = shown.filter((x) => x.state !== "no_phone");
  return (
    <Box>
      <div className="flex flex-wrap gap-2">
        <input value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} placeholder="Search name or phone" data-testid="sms-people-search" className={`${field} py-1 flex-1 min-w-[160px]`} />
        <select value={f.type} onChange={(e) => setF({ ...f, type: e.target.value })} data-testid="sms-people-filter-type" className={`${field} py-1`}>
          <option value="">Everyone</option><option value="resident">Residents</option><option value="staff">Staff</option><option value="partner">Partners</option></select>
        <select value={f.state} onChange={(e) => setF({ ...f, state: e.target.value })} data-testid="sms-people-filter-state" className={`${field} py-1`}>
          <option value="">On, Off or No phone</option><option value="on">On</option><option value="off">Off</option><option value="no_phone">No phone</option></select>
      </div>
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <label className="inline-flex items-center gap-1.5 text-nex-muted"><input type="checkbox" data-testid="sms-people-select-all" checked={pickable.length > 0 && pickable.every((x) => sel.includes(x.key))}
          onChange={(e) => setSel(e.target.checked ? pickable.map((x) => x.key) : [])} className="accent-amber-400" /> Select all shown</label>
        <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note (optional)" data-testid="sms-people-note" className={`${field} py-1 w-48`} />
        {sel.length > 0 && <>
          <button type="button" onClick={() => flip(sel, true)} data-testid="sms-people-bulk-on" className={btnGold}>Turn {sel.length} on</button>
          <button type="button" onClick={() => flip(sel, false)} data-testid="sms-people-bulk-off" className={btnGold}>Turn {sel.length} off</button></>}
        <span className="ml-auto text-nex-muted" data-testid="sms-people-count">{shown.length} people</span>
      </div>
      <div className="max-h-[420px] overflow-y-auto" data-testid="sms-people-list">
        {shown.map((x) => (
          <div key={x.key} data-testid={`sms-person-${x.key}`} className="flex items-center gap-3 border-b border-white/5 py-2">
            <input type="checkbox" disabled={x.state === "no_phone"} checked={sel.includes(x.key)} onChange={() => setSel((s) => (s.includes(x.key) ? s.filter((k) => k !== x.key) : [...s, x.key]))} className="accent-amber-400" data-testid={`sms-person-check-${x.key}`} />
            <div className="flex-1 min-w-0">
              <div className="text-sm text-nex-silver truncate">{x.name} <span className="text-[10px] uppercase text-nex-muted">{x.type}{x.phase ? ` · ${x.phase}` : ""}</span></div>
              <div className="text-[11px] text-nex-muted">
                {x.phone ? <span className="font-mono">{x.phone}</span> : <span className="inline-flex items-center gap-1 text-amber-300" data-testid={`sms-person-nophone-${x.key}`}><AlertTriangle className="h-3 w-3" />{x.invalid_phone ? "No phone (invalid number)" : "No phone"}</span>}
                {x.last_at && <> · last text {when(x.last_at)} · {x.last_status}</>}
                {x.changed_at && <> · changed by {x.changed_by?.name || "—"} {when(x.changed_at)}{x.note ? ` · ${x.note}` : ""}</>}
              </div>
              {x.opted_out && <div className="text-[11px] text-red-300" data-testid={`sms-person-stop-${x.key}`}>Replied STOP · They must reply START</div>}
              {x.phone && share[x.phone] > 1 && <div className="text-[11px] text-amber-300/80" data-testid={`sms-person-shared-${x.key}`}>Shares this number with {share[x.phone] - 1} other {share[x.phone] > 2 ? "people" : "person"} · the switch changes all of them</div>}
            </div>
            <Switch checked={x.state === "on"} disabled={x.state === "no_phone" || x.opted_out} onCheckedChange={(v) => flip([x.key], v)} data-testid={`sms-person-switch-${x.key}`} aria-label={`SMS for ${x.name}`} />
          </div>))}
      </div>
    </Box>
  );
}
