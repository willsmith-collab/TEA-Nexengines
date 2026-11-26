import React, { useState } from "react";
import axios from "axios";
import { toast } from "sonner";
import { Plus, Trash2 } from "lucide-react";
import { ErrorBox, Loading, useLoad } from "@/components/nds/windows/finance/parts";
import { inputCls, GoldButton } from "@/components/nds/windows/resident/ui";
import { parErr } from "@/lib/partnerApi";

const BASE = `${process.env.REACT_APP_BACKEND_URL}/api/site-admin/gifts`;
const cfg = () => ({ headers: { Authorization: `Bearer ${localStorage.getItem("nex_token")}` } });
const usd = (n) => `$${Number(n).toLocaleString(undefined, { maximumFractionDigits: 2 })}`;
const today = () => new Date().toLocaleDateString("en-CA");

/** Gifts received by check/cash that count toward the Impact page goal bar. */
export const SiteGifts = () => {
  const [res, reload] = useLoad(() => axios.get(BASE, cfg()).then((r) => r.data), []);
  const [f, setF] = useState({ donor: "", amount: "", received_on: today(), note: "" });
  const [busy, setBusy] = useState(false);
  if (res.error) return <ErrorBox testid="site-gifts-error" error={res.error} onRetry={reload} />;
  if (!res.data) return <Loading testid="site-gifts-loading" />;
  const add = async () => {
    setBusy(true);
    try { await axios.post(BASE, { ...f, amount: +f.amount }, cfg()); toast.success("Gift added to the Impact goal"); setF({ donor: "", amount: "", received_on: today(), note: "" }); reload(); }
    catch (e) { toast.error(parErr(e)); } finally { setBusy(false); }
  };
  const remove = async (g) => {
    if (!window.confirm(`Remove ${usd(g.amount)} from ${g.donor}?`)) return;
    try { await axios.delete(`${BASE}/${g.id}`, cfg()); toast.success("Gift removed"); reload(); } catch (e) { toast.error(parErr(e)); }
  };
  return (
    <section data-testid="site-gifts" className="space-y-2 border border-nex-gold/30 bg-nex-gold/[0.03] rounded-sm p-3">
      <div className="flex items-center">
        <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-nex-gold mr-auto">Impact page goal · gifts received</p>
        <span data-testid="site-gifts-total" className="text-white font-semibold">{usd(res.data.total)}</span>
      </div>
      <p className="text-nex-muted">Checks or cash you received. Each one adds to the "raised" amount on the Impact page. Online donations count on their own.</p>
      <div className="grid sm:grid-cols-[1fr_110px_140px] gap-2">
        <input value={f.donor} onChange={(e) => setF({ ...f, donor: e.target.value })} placeholder="From (church, business, person)" data-testid="site-gifts-donor" className={inputCls} />
        <input type="number" min="0" step="0.01" value={f.amount} onChange={(e) => setF({ ...f, amount: e.target.value })} placeholder="Amount" data-testid="site-gifts-amount" className={inputCls} />
        <input type="date" value={f.received_on} onChange={(e) => setF({ ...f, received_on: e.target.value })} data-testid="site-gifts-date" className={inputCls} />
      </div>
      <div className="flex gap-2">
        <input value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} placeholder="Note (optional, not shown on the website)" data-testid="site-gifts-note" className={`${inputCls} flex-1`} />
        <GoldButton onClick={add} disabled={busy || !f.donor.trim() || !(+f.amount > 0)} data-testid="site-gifts-add"><Plus className="h-3 w-3 inline" /> Add gift</GoldButton>
      </div>
      {res.data.gifts.map((g) => (
        <div key={g.id} data-testid={`site-gift-row-${g.id}`} className="flex items-center gap-3 border-t border-white/10 pt-2">
          <span className="flex-1 min-w-0 truncate text-white">{g.donor}<span className="ml-2 text-nex-muted">{g.received_on}{g.note ? ` · ${g.note}` : ""}</span></span>
          <span className="tabular-nums text-white">{usd(g.amount)}</span>
          <button type="button" onClick={() => remove(g)} data-testid={`site-gift-remove-${g.id}`} className="text-nex-muted hover:text-red-300"><Trash2 className="h-3.5 w-3.5" /></button>
        </div>
      ))}
    </section>
  );
};
