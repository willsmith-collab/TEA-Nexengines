import React, { useState } from "react";
import { ArrowLeft } from "lucide-react";
import { toast } from "sonner";
import { schApi, schErr } from "@/lib/schApi";
import { useLoad } from "@/components/nds/windows/finance/parts";
import { inputCls, GoldButton } from "@/components/nds/windows/resident/ui";
import { useAuth } from "@/lib/auth";

export const MemberPicker = ({ value, onChange }) => {
  const [ppl] = useLoad(() => schApi.get("/comm/people"), []);
  const [q, setQ] = useState("");
  const list = (ppl.data?.people || []).filter((p) => p.name.toLowerCase().includes(q.toLowerCase()));
  const flip = (id) => onChange(value.includes(id) ? value.filter((x) => x !== id) : [...value, id]);
  return (
    <div data-testid="comm-member-picker" className="space-y-1.5">
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find staff or partners…" data-testid="comm-member-search" className={inputCls} />
      <div className="max-h-48 overflow-auto border border-white/10 rounded-sm divide-y divide-white/5">
        {list.map((p) => (
          <label key={p.id} className="flex items-center gap-2 px-2.5 py-1.5 cursor-pointer hover:bg-white/[0.03]">
            <input type="checkbox" checked={value.includes(p.id)} onChange={() => flip(p.id)} data-testid={`comm-member-${p.id}`} className="accent-[#d4af37]" />
            <span className="text-nex-silver text-[12px]">{p.name}</span>
            <span className="ml-auto font-mono text-[9px] uppercase text-nex-muted">{p.pmc ? "PMC" : p.kind}</span>
          </label>
        ))}
      </div>
      <p className="font-mono text-[10px] text-nex-muted">{value.length} picked · you're always on your own card</p>
    </div>
  );
};

/** PMC: create or edit a project card (title, description, assigned members). */
export default function CardForm({ card, onClose, onSaved }) {
  const today = new Date().toLocaleDateString("en-CA", { timeZone: "America/New_York" });
  const me = useAuth().user;
  const [ppl] = useLoad(() => schApi.get("/comm/people"), []);
  const [f, setF] = useState(card ? { title: card.title, description: card.description || "", member_ids: card.member_ids } : { title: "", description: "", member_ids: [], start_date: today, resolve_by: "", resolver_id: "" });
  const onCard = [...new Set([me?.id, ...f.member_ids])].filter(Boolean);
  const names = Object.fromEntries((ppl.data?.people || []).map((p) => [p.id, p.name]));
  const badDates = !card && (!f.start_date || !f.resolve_by || f.resolve_by < f.start_date || !onCard.includes(f.resolver_id));
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try { onSaved(card ? await schApi.patch(`/comm/cards/${card.id}`, f) : await schApi.post("/comm/cards", f)); toast.success(card ? "Card updated" : "Project card created"); }
    catch (e) { toast.error(schErr(e)); } finally { setBusy(false); }
  };
  return (
    <div data-testid="comm-card-form" className="p-5 space-y-3 text-xs">
      <button type="button" onClick={onClose} data-testid="comm-form-back" className="inline-flex items-center gap-1.5 font-mono text-[10px] uppercase text-nex-muted hover:text-nex-gold"><ArrowLeft className="h-3 w-3" /> Back</button>
      <h3 className="text-sm text-white font-semibold">{card ? "Edit project card" : "New project card"}</h3>
      <input value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} placeholder="Project title" data-testid="comm-form-title" className={inputCls} />
      <textarea rows={4} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} placeholder="What is this project about?" data-testid="comm-form-description" className={inputCls} />
      {!card && (
        <div className="grid grid-cols-2 gap-2">
          <label className="space-y-1"><span className="font-mono text-[10px] uppercase tracking-[0.15em] text-nex-muted">Start date *</span>
            <input type="date" value={f.start_date} onChange={(e) => setF({ ...f, start_date: e.target.value })} data-testid="comm-form-start-date" className={inputCls} /></label>
          <label className="space-y-1"><span className="font-mono text-[10px] uppercase tracking-[0.15em] text-nex-muted">Resolve by *</span>
            <input type="date" value={f.resolve_by} min={f.start_date} onChange={(e) => setF({ ...f, resolve_by: e.target.value })} data-testid="comm-form-resolve-by" className={inputCls} /></label>
          {f.resolve_by && f.resolve_by < f.start_date && <p data-testid="comm-form-date-error" className="col-span-2 text-red-300 text-[11px]">Resolve By can't be before the Start Date.</p>}
          <label className="col-span-2 space-y-1"><span className="font-mono text-[10px] uppercase tracking-[0.15em] text-nex-muted">Who is to resolve * · from the people on this card</span>
            <select value={onCard.includes(f.resolver_id) ? f.resolver_id : ""} onChange={(e) => setF({ ...f, resolver_id: e.target.value })} data-testid="comm-form-resolver" className={inputCls}>
              <option value="" disabled>Pick someone</option>
              {onCard.map((id) => <option key={id} value={id}>{id === me?.id ? `${names[id] || me?.name || "Me"} (me)` : names[id] || "…"}</option>)}
            </select></label>
          <p className="col-span-2 font-mono text-[10px] text-nex-muted">They get a text when picked. Start date stays fixed. Resolve By can only be changed later by adding a note.</p>
        </div>
      )}
      <p className="font-mono text-[10px] uppercase tracking-[0.15em] text-nex-muted">Assigned — only these people can see this card</p>
      <MemberPicker value={f.member_ids} onChange={(member_ids) => setF({ ...f, member_ids })} />
      <GoldButton onClick={save} disabled={!f.title.trim() || badDates || busy} data-testid="comm-form-save" className="w-full justify-center">{card ? "Save changes" : "Create card"}</GoldButton>
    </div>
  );
}
