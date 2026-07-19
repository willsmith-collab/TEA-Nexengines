/**
 * OwnerAdjust — YOUR admin panel for extra-training/support credit deductions.
 * Toggle between "By Hours" and "By Credits". Draws from AI pool first, overflow to service.
 * Usage: <OwnerAdjust clientId={id} apiBase={API} hourlyRate={150} onDone={reload} />
 */
import React, { useState } from "react";
import axios from "axios";
import { Wrench, Send, Loader2 } from "lucide-react";

export default function OwnerAdjust({ clientId, apiBase, hourlyRate = 150, onDone }) {
  const [mode, setMode] = useState("hours");
  const [hours, setHours] = useState(1);
  const [credits, setCredits] = useState(300);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState(null);

  const preview = mode === "hours" ? Math.round(hours * hourlyRate * 2) : Math.round(credits || 0);

  const submit = async (e) => {
    e.preventDefault();
    if (!reason.trim()) { setMsg({ err: "Reason required" }); return; }
    setBusy(true); setMsg(null);
    try {
      const body = { client_id: clientId, mode, reason };
      if (mode === "hours") body.hours = Number(hours);
      else body.credits = Number(credits);
      const { data } = await axios.post(`${apiBase}/api/credits/adjust`, body);
      setMsg({ ok: `Deducted ${Math.round(data.deducted)} credits (${Math.round(data.from_ai)} AI + ${Math.round(data.from_service)} service)` });
      setReason("");
      if (onDone) onDone();
    } catch (err) {
      setMsg({ err: err?.response?.data?.detail || err.message });
    } finally { setBusy(false); }
  };

  return (
    <form onSubmit={submit} data-testid="owner-adjust" className="card-industrial corner-tick p-6 space-y-5">
      <div className="flex items-center gap-3">
        <Wrench size={16} className="text-nex-gold" />
        <div className="mono-label">// Manual Credit Adjustment (Owner)</div>
      </div>

      <div className="flex gap-2">
        {["hours", "credits"].map((m) => (
          <button key={m} type="button" onClick={() => setMode(m)}
            data-testid={`adjust-mode-${m}`}
            className={`px-4 py-2 mono-body text-[11px] uppercase tracking-widest border transition-colors ${
              mode === m ? "border-nex-gold text-nex-gold bg-nex-gold/10" : "border-white/10 text-nex-silver"
            }`}>{m === "hours" ? "By Hours" : "By Credits"}</button>
        ))}
      </div>

      {mode === "hours" ? (
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="mono-label block mb-2">Hours</label>
            <input data-testid="adjust-hours" type="number" step="0.25" min="0" value={hours}
              onChange={(e) => setHours(e.target.value)} className="input-industrial" />
          </div>
          <div>
            <label className="mono-label block mb-2">Rate ($/hr)</label>
            <div className="input-industrial !bg-[#0B0F19] !cursor-not-allowed">${hourlyRate}</div>
          </div>
        </div>
      ) : (
        <div>
          <label className="mono-label block mb-2">Credits to Deduct</label>
          <input data-testid="adjust-credits" type="number" min="0" value={credits}
            onChange={(e) => setCredits(e.target.value)} className="input-industrial" />
        </div>
      )}

      <div>
        <label className="mono-label block mb-2">Reason (visible in ledger)</label>
        <input data-testid="adjust-reason" value={reason} onChange={(e) => setReason(e.target.value)}
          placeholder="e.g. Extra training call · 2hr · custom SOP walkthrough"
          className="input-industrial" />
      </div>

      <div className="border border-nex-gold/40 bg-nex-gold/5 p-4">
        <div className="flex items-baseline justify-between">
          <div className="mono-body text-[10px] uppercase tracking-widest text-nex-chrome">Preview</div>
          <div className="serif-head text-2xl gold-text">-{preview.toLocaleString()} credits</div>
        </div>
        <div className="mono-body text-[10px] text-nex-muted mt-1">Deducts from AI pool first, then service pool if AI depleted.</div>
      </div>

      {msg && <div className={`mono-body text-[11px] ${msg.err ? "text-red-400" : "text-emerald-300"}`}>{msg.err || msg.ok}</div>}

      <button type="submit" disabled={busy} data-testid="adjust-submit" className="tick-btn-primary w-full justify-center disabled:opacity-50">
        {busy ? <><Loader2 size={14} className="animate-spin" /> Applying...</> : <><Send size={14} /> Apply Adjustment</>}
      </button>
    </form>
  );
}
