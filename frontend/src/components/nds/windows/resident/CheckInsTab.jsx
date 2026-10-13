import React, { useEffect, useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { reApi, errMsg, fmtDateTime, pretty } from "@/lib/residentApi";
import { inputCls, GoldButton, GhostButton, Pill, Empty, ErrorLine } from "./ui";

const TONE = { pass: "green", confirmed: "green", attended: "green", good: "green", fail: "red", missed: "red", concern: "red", canceled: "dim", expired: "dim" };

export default function CheckInsTab({ resident }) {
  const [data, setData] = useState({ check_ins: null, types: {} });
  const [type, setType] = useState("");
  const [form, setForm] = useState({ type: "wellness", status: "good", notes: "" });
  const [error, setError] = useState(null);

  const load = () => reApi.get("/check-ins", { resident_id: resident.id }).then(setData).catch((e) => setError(errMsg(e)));
  useEffect(() => { load(); }, [resident.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const submit = async () => {
    setError(null);
    try { await reApi.post("/check-ins/submit", { resident_id: resident.id, ...form }); setForm((f) => ({ ...f, notes: "" })); load(); }
    catch (e) { setError(errMsg(e)); }
  };
  const remove = async (id) => { await reApi.del(`/check-ins/${id}`); load(); };
  const rows = (data.check_ins || []).filter((c) => !type || c.type === type);
  const types = Object.keys(data.types);

  return (
    <div data-testid="checkins-tab" className="space-y-4">
      <div className="p-3 border border-white/10 rounded-sm space-y-2">
        <div className="grid sm:grid-cols-3 gap-2">
          <select data-testid="checkin-input-type" value={form.type} className={inputCls}
            onChange={(e) => setForm({ ...form, type: e.target.value, status: data.types[e.target.value]?.[0] || "" })}>
            {types.map((t) => <option key={t} value={t}>{pretty(t)}</option>)}
          </select>
          <select data-testid="checkin-input-status" value={form.status} onChange={(e) => setForm({ ...form, status: e.target.value })} className={inputCls}>
            {(data.types[form.type] || []).map((s) => <option key={s} value={s}>{pretty(s)}</option>)}
          </select>
          <GoldButton data-testid="checkin-submit" onClick={submit} className="justify-center"><Plus className="h-3 w-3" /> Record check-in</GoldButton>
        </div>
        <input data-testid="checkin-input-notes" value={form.notes} placeholder="Notes (optional)" onChange={(e) => setForm({ ...form, notes: e.target.value })} className={inputCls} />
        <ErrorLine testId="checkin-error">{error}</ErrorLine>
      </div>
      <div className="flex flex-wrap gap-2">
        {["", ...types].map((t) => (
          <button key={t || "all"} type="button" onClick={() => setType(t)} data-testid={`checkins-filter-${t || "all"}`}
            className={`px-3 py-1 rounded-full border font-mono text-[10px] tracking-[0.18em] uppercase ${type === t ? "border-nex-gold bg-nex-gold/15 text-nex-gold" : "border-white/10 text-nex-muted"}`}>
            {t ? pretty(t) : "All"} · {(data.check_ins || []).filter((c) => !t || c.type === t).length}
          </button>
        ))}
      </div>
      {data.check_ins && !rows.length ? <Empty testId="checkins-empty">No check-ins yet.</Empty> : (
        <ul className="divide-y divide-white/5 border border-white/5 rounded-sm">
          {rows.map((c) => (
            <li key={c.id} data-testid={`checkin-${c.id}`} className="px-3 py-2 flex items-center gap-3 text-sm">
              <Pill tone="dim">{pretty(c.type)}</Pill>
              <Pill tone={TONE[c.status] || "gold"}>{pretty(c.status)}</Pill>
              <span className="text-nex-silver/80 truncate flex-1">{c.notes || c.data?.label || ""}</span>
              <span className="text-[11px] text-nex-muted whitespace-nowrap">{fmtDateTime(c.occurred_at)}</span>
              <GhostButton data-testid={`checkin-delete-${c.id}`} onClick={() => remove(c.id)} className="!px-1.5" aria-label="Delete check-in"><Trash2 className="h-3 w-3" /></GhostButton>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
