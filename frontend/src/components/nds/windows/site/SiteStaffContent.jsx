import React, { useRef, useState } from "react";
import axios from "axios";
import { toast } from "sonner";
import { ArrowDown, ArrowUp, Eye, EyeOff, ImageUp, Plus, Trash2, UserRound } from "lucide-react";
import { ErrorBox, Loading, useLoad } from "@/components/nds/windows/finance/parts";
import { inputCls, GoldButton } from "@/components/nds/windows/resident/ui";
import { parErr } from "@/lib/partnerApi";
import { FramedPhoto } from "@/legacy/components/StaffSection";
import { SiteGifts } from "./SiteGifts";

const ROOT = process.env.REACT_APP_BACKEND_URL;
const BASE = `${ROOT}/api/site-admin/staff`;
const cfg = () => ({ headers: { Authorization: `Bearer ${localStorage.getItem("nex_token")}` } });
const api = {
  get: () => axios.get(BASE, cfg()).then((r) => r.data),
  post: (b) => axios.post(BASE, b, cfg()).then((r) => r.data),
  patch: (id, b) => axios.patch(`${BASE}/${id}`, b, cfg()).then((r) => r.data),
  del: (id) => axios.delete(`${BASE}/${id}`, cfg()).then((r) => r.data),
  photo: (id, form) => axios.post(`${BASE}/${id}/photo`, form, cfg()).then((r) => r.data),
};

const Editor = ({ s, tiers, onSaved }) => {
  const frame = { photo_fit: s.photo_fit || "cover", photo_zoom: s.photo_zoom || 1, photo_y: s.photo_y ?? 30 };
  const [f, setF] = useState({ name: s.name, title: s.title || "", excerpt: s.excerpt || "", tier: s.tier, ...frame });
  const [busy, setBusy] = useState(false);
  const pick = useRef(null);
  const run = async (fn, ok) => { setBusy(true); try { await fn(); toast.success(ok); onSaved(); } catch (e) { toast.error(parErr(e)); } finally { setBusy(false); } };
  const dirty = f.name !== s.name || f.title !== (s.title || "") || f.excerpt !== (s.excerpt || "") || f.tier !== s.tier
    || f.photo_fit !== frame.photo_fit || f.photo_zoom !== frame.photo_zoom || f.photo_y !== frame.photo_y;
  const upload = (file) => { const form = new FormData(); form.append("file", file); run(() => api.photo(s.id, form), "Photo updated"); };
  return (
    <div className="space-y-2 pt-2">
      <div className="grid sm:grid-cols-2 gap-2">
        <input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="Name" data-testid={`site-staff-name-${s.id}`} className={inputCls} />
        <select value={f.tier} onChange={(e) => setF({ ...f, tier: e.target.value })} data-testid={`site-staff-tier-${s.id}`} className={inputCls}>
          {tiers.map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}
        </select>
      </div>
      <input value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} placeholder="Title" data-testid={`site-staff-title-${s.id}`} className={inputCls} />
      <textarea rows={3} value={f.excerpt} onChange={(e) => setF({ ...f, excerpt: e.target.value })} placeholder="Short bio shown on the Supporters page" data-testid={`site-staff-excerpt-${s.id}`} className={inputCls} />
      {s.photo && (
        <div data-testid={`site-staff-framing-${s.id}`} className="flex gap-3 items-start">
          <FramedPhoto s={{ ...s, ...f }} className="w-24 aspect-[4/5] shrink-0 border border-white/10" />
          <div className="flex-1 space-y-2">
            <p className="font-mono text-[10px] uppercase tracking-[0.15em] text-nex-muted">Photo framing · match head size to Will's card</p>
            {f.photo_fit === "place" && <label className="flex items-center gap-2"><span className="w-16 text-nex-muted">Size</span>
              <input type="range" min={0.3} max={2} step={0.01} value={f.photo_zoom} onChange={(e) => setF({ ...f, photo_zoom: +e.target.value })} data-testid={`site-staff-zoom-${s.id}`} className="flex-1 accent-[#d4af37]" />
              <span className="w-10 text-right font-mono text-nex-silver">{f.photo_zoom.toFixed(2)}×</span></label>}
            <label className="flex items-center gap-2"><span className="w-16 text-nex-muted">Focus up/down</span>
              <input type="range" min={f.photo_fit === "place" ? -60 : 0} max={f.photo_fit === "place" ? 60 : 100} step={1} value={f.photo_y} onChange={(e) => setF({ ...f, photo_y: +e.target.value })} data-testid={`site-staff-y-${s.id}`} className="flex-1 accent-[#d4af37]" />
              <span className="w-10 text-right font-mono text-nex-silver">{f.photo_y}%</span></label>
            <label className="flex items-center gap-2 text-nex-muted"><input type="checkbox" checked={f.photo_fit === "place"} onChange={(e) => setF({ ...f, photo_fit: e.target.checked ? "place" : "cover", photo_zoom: e.target.checked ? f.photo_zoom : 1, photo_y: e.target.checked ? 0 : 30 })} data-testid={`site-staff-fit-${s.id}`} className="accent-[#d4af37]" /> Resize to match others (soft blurred surround)</label>
          </div>
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        <GoldButton onClick={() => run(() => api.patch(s.id, f), "Saved")} disabled={!dirty || !f.name.trim() || busy} data-testid={`site-staff-save-${s.id}`}>Save</GoldButton>
        <input ref={pick} type="file" accept="image/jpeg,image/png,image/webp" hidden data-testid={`site-staff-photo-input-${s.id}`} onChange={(e) => { if (e.target.files[0]) upload(e.target.files[0]); e.target.value = ""; }} />
        <button type="button" onClick={() => pick.current?.click()} disabled={busy} data-testid={`site-staff-photo-${s.id}`} className="inline-flex items-center gap-1 px-3 py-1.5 border border-white/15 rounded-sm font-mono text-[10px] uppercase text-nex-muted hover:text-nex-gold hover:border-nex-gold/50"><ImageUp className="h-3 w-3" /> Change photo</button>
        <button type="button" onClick={() => window.confirm(`Remove ${s.name} from the Supporters page?`) && run(() => api.del(s.id), "Removed")} disabled={busy} data-testid={`site-staff-delete-${s.id}`} className="ml-auto inline-flex items-center gap-1 px-3 py-1.5 font-mono text-[10px] uppercase text-nex-muted hover:text-red-300"><Trash2 className="h-3 w-3" /> Remove</button>
      </div>
    </div>
  );
};

const Row = ({ s, tiers, first, last, onMove, onSaved }) => {
  const [open, setOpen] = useState(false);
  const flip = async () => { try { await api.patch(s.id, { published: !s.published }); onSaved(); } catch (e) { toast.error(parErr(e)); } };
  return (
    <div data-testid={`site-staff-row-${s.id}`} className="border border-white/10 bg-white/[0.02] rounded-sm p-3">
      <div className="flex items-center gap-3">
        {s.photo ? <FramedPhoto s={s} className="h-12 w-12 shrink-0 rounded-full border border-white/10" /> : <div className="h-12 w-12 rounded-full grid place-items-center bg-white/5"><UserRound className="h-5 w-5 text-nex-muted" /></div>}
        <button type="button" onClick={() => setOpen(!open)} data-testid={`site-staff-open-${s.id}`} className="min-w-0 flex-1 text-left">
          <div className="text-[13px] text-white font-semibold truncate">{s.name}{!s.published && <span className="ml-2 font-mono text-[9px] uppercase text-amber-200">hidden</span>}</div>
          <div className="text-[11px] text-nex-muted truncate">{s.title}</div>
        </button>
        <button type="button" onClick={() => onMove(-1)} disabled={first} aria-label="Move up" data-testid={`site-staff-up-${s.id}`} className="p-1 text-nex-muted hover:text-nex-gold disabled:opacity-30"><ArrowUp className="h-3.5 w-3.5" /></button>
        <button type="button" onClick={() => onMove(1)} disabled={last} aria-label="Move down" data-testid={`site-staff-down-${s.id}`} className="p-1 text-nex-muted hover:text-nex-gold disabled:opacity-30"><ArrowDown className="h-3.5 w-3.5" /></button>
        <button type="button" onClick={flip} title={s.published ? "Hide from the page" : "Show on the page"} data-testid={`site-staff-publish-${s.id}`} className="p-1 text-nex-muted hover:text-nex-gold">{s.published ? <Eye className="h-3.5 w-3.5" /> : <EyeOff className="h-3.5 w-3.5" />}</button>
      </div>
      {open && <Editor s={s} tiers={tiers} onSaved={onSaved} />}
    </div>
  );
};

/** Desk card: the staff shown on the public Supporters page. */
export default function SiteStaffContent() {
  const [res, reload] = useLoad(() => api.get(), []);
  if (res.error) return <div className="p-5"><ErrorBox testid="site-staff-error" error={res.error} onRetry={reload} /></div>;
  if (!res.data) return <Loading testid="site-staff-loading" />;
  const { tiers, staff } = res.data;
  const move = async (tier, i, d) => {
    const list = staff.filter((s) => s.tier === tier);
    [list[i], list[i + d]] = [list[i + d], list[i]];
    try { await Promise.all(list.map((s, n) => api.patch(s.id, { display_order: n }))); reload(); } catch (e) { toast.error(parErr(e)); }
  };
  const add = async (tier) => {
    try { await api.post({ name: "New staff member", tier, display_order: staff.filter((s) => s.tier === tier).length, published: false }); toast.success("Added as hidden. Fill it in, then show it"); reload(); } catch (e) { toast.error(parErr(e)); }
  };
  return (
    <div data-testid="site-staff-content" className="p-5 space-y-5 text-xs">
      <div className="flex items-center gap-2">
        <h3 className="text-sm text-white font-semibold mr-auto">Supporters page · Staff</h3>
        <a href="/supporters" target="_blank" rel="noreferrer" data-testid="site-staff-view-page" className="font-mono text-[10px] uppercase text-nex-muted hover:text-nex-gold">View page ↗</a>
      </div>
      <SiteGifts />
      {tiers.map((t) => {
        const list = staff.filter((s) => s.tier === t.key);
        return (
          <section key={t.key} data-testid={`site-staff-tier-section-${t.key}`} className="space-y-2">
            <div className="flex items-center">
              <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-nex-gold mr-auto">{t.label} · {list.length}</p>
              <button type="button" onClick={() => add(t.key)} data-testid={`site-staff-add-${t.key}`} className="inline-flex items-center gap-1 font-mono text-[10px] uppercase text-nex-muted hover:text-nex-gold"><Plus className="h-3 w-3" /> Add</button>
            </div>
            {!list.length && <p className="text-nex-muted">No one here yet.</p>}
            {list.map((s, i) => <Row key={s.id} s={s} tiers={tiers} first={i === 0} last={i === list.length - 1} onMove={(d) => move(t.key, i, d)} onSaved={reload} />)}
          </section>
        );
      })}
    </div>
  );
}
