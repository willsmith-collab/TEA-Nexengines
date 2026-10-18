import React, { useState } from "react";
import { toast } from "sonner";
import { fromLocalInput, schApi, schErr, toLocalInput } from "@/lib/schApi";
import { btnGold, btnRed, field } from "@/components/nds/windows/finance/parts";
import ConflictPrompt from "@/components/nds/windows/sch/ConflictPrompt";
import RecurrenceBuilder from "@/components/nds/windows/sch/RecurrenceBuilder";
import PeoplePicker from "@/components/nds/windows/sch/PeoplePicker";
import AvailabilityStrip from "@/components/nds/windows/sch/AvailabilityStrip";
import { usePhone } from "@/lib/compactLayout";
import { PhoneSections } from "@/components/nds/SubScreen";

const blank = (start) => {
  const s = start || new Date(Math.ceil(Date.now() / 3600000) * 3600000);
  return { title: "", event_type: "case_management", location: "", start: toLocalInput(s.toISOString()), end: toLocalInput(new Date(s.getTime() + 3600000).toISOString()),
    recurring: { enabled: false, freq: "weekly", interval: 1, days: [], until: null }, max_capacity: "", assigned_staff_ids: [], assigned_resident_ids: [],
    partner_id: "", is_mandatory: false, shared_program: false, visibility: "internal", notes: "" };
};
const fromEvent = (e) => ({ ...blank(), ...e, start: toLocalInput(e.start_time), end: toLocalInput(e.end_time), max_capacity: e.max_capacity || "", partner_id: e.partner_id || "",
  recurring: { enabled: false, freq: "weekly", interval: 1, days: [], until: null } });

/** Create / edit modal with every data-model field, recurrence builder and the 409 conflict/override loop. */
export default function EventForm({ meta, rec, startAt, onClose, onSaved }) {
  const [f, setF] = useState(() => (rec ? fromEvent(rec) : blank(startAt)));
  const [applyTo, setApplyTo] = useState("this");
  const [conflict, setConflict] = useState(null);
  const [busy, setBusy] = useState(false);
  const set = (k, v) => { setF((x) => ({ ...x, [k]: v })); setConflict(null); };
  const save = async (extra = {}) => {
    setBusy(true);
    const body = { title: f.title, event_type: f.event_type, location: f.location, start_time: fromLocalInput(f.start), end_time: fromLocalInput(f.end),
      recurring: rec ? { enabled: false } : f.recurring, max_capacity: f.max_capacity ? Number(f.max_capacity) : null,
      assigned_staff_ids: f.assigned_staff_ids, assigned_resident_ids: f.assigned_resident_ids, partner_id: f.partner_id || null,
      is_mandatory: f.is_mandatory, shared_program: !!f.shared_program, visibility: f.visibility, notes: f.notes, apply_to: applyTo, ...extra };
    try {
      const d = rec ? await schApi.put(`/events/${rec.id}`, body) : await schApi.post("/events", body);
      toast.success(rec ? `Saved ${d.count} event(s)` : `Created ${d.count} event(s)`);
      onSaved(d);
    } catch (e) {
      const det = e?.response?.data?.detail;
      if (e?.response?.status === 409 && det?.code) setConflict(det); else toast.error(schErr(e));
    } finally { setBusy(false); }
  };
  const types = Object.entries(meta.event_types);
  const phone = usePhone();
  const picked = (ids, list) => (ids.length ? list.filter((p) => ids.includes(p.id)).map((p) => p.name).join(", ") : "None picked");
  const residents = <PeoplePicker label="Residents" testid="sch-form-residents" people={meta.residents} value={f.assigned_resident_ids} onChange={(v) => set("assigned_resident_ids", v)} />;
  const staff = <PeoplePicker label="Staff" testid="sch-form-staff" people={meta.staff} value={f.assigned_staff_ids} onChange={(v) => set("assigned_staff_ids", v)} />;
  const avail = <AvailabilityStrip residentIds={f.assigned_resident_ids} staffIds={f.assigned_staff_ids} start={f.start} end={f.end} excludeId={rec?.id}
    onPick={(st, en) => { setF((x) => ({ ...x, start: st, end: en })); setConflict(null); }} />;
  const repeat = !rec && <RecurrenceBuilder value={f.recurring} onChange={(v) => set("recurring", v)} />;
  const notes = <textarea data-testid="sch-form-notes" rows={phone ? 6 : 2} className={`${field} w-full`} placeholder="Notes" value={f.notes} onChange={(e) => set("notes", e.target.value)} />;
  return (
    <div data-testid="sch-form" className="p-4 text-white">
        <div className="space-y-3">
          <input data-testid="sch-form-title" className={`${field} w-full`} placeholder="Title" value={f.title} onChange={(e) => set("title", e.target.value)} />
          <div className="grid sm:grid-cols-2 gap-2">
            <select data-testid="sch-form-type" className={field} value={f.event_type} onChange={(e) => set("event_type", e.target.value)}>
              {Object.entries(meta.categories).map(([ck, cl]) => (
                <optgroup key={ck} label={cl}>{types.filter(([, t]) => t.category === ck).map(([k, t]) => <option key={k} value={k}>{t.label}</option>)}</optgroup>
              ))}
            </select>
            <input data-testid="sch-form-location" list="sch-locations" className={field} placeholder="Location" value={f.location} onChange={(e) => set("location", e.target.value)} />
            <datalist id="sch-locations">{meta.locations.map((l) => <option key={l} value={l} />)}</datalist>
            <label className="text-xs text-nex-muted">Start<input type="datetime-local" data-testid="sch-form-start" className={`${field} w-full mt-1`} value={f.start} onChange={(e) => set("start", e.target.value)} /></label>
            <label className="text-xs text-nex-muted">End<input type="datetime-local" data-testid="sch-form-end" className={`${field} w-full mt-1`} value={f.end} onChange={(e) => set("end", e.target.value)} /></label>
            <input type="number" min={1} data-testid="sch-form-capacity" className={field} placeholder="Max capacity (blank = unlimited)" value={f.max_capacity} onChange={(e) => set("max_capacity", e.target.value)} />
            <select data-testid="sch-form-visibility" className={field} value={f.visibility} onChange={(e) => set("visibility", e.target.value)}>
              <option value="internal">Internal</option><option value="partner">Partner</option><option value="public">Public</option>
            </select>
            <select data-testid="sch-form-partner" className={field} value={f.partner_id} onChange={(e) => set("partner_id", e.target.value)}>
              <option value="">No partner</option>{meta.partners.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
            <label className="flex items-center gap-2 text-sm text-nex-silver"><input type="checkbox" data-testid="sch-form-mandatory" checked={f.is_mandatory} onChange={(e) => set("is_mandatory", e.target.checked)} /> Mandatory</label>
            <label className="flex items-center gap-2 text-sm text-nex-silver"><input type="checkbox" data-testid="sch-form-shared" checked={!!f.shared_program} onChange={(e) => set("shared_program", e.target.checked)} /> Shared program calendar (all partners)</label>
          </div>
          {phone ? <PhoneSections testid="sch-form-phone" sections={[
            { id: "residents", label: `Residents · ${f.assigned_resident_ids.length} picked`, sub: picked(f.assigned_resident_ids, meta.residents), node: residents, complete: true },
            { id: "staff", label: `Staff · ${f.assigned_staff_ids.length} picked`, sub: picked(f.assigned_staff_ids, meta.staff), node: staff, complete: true },
            { id: "availability", label: "Find a free time", sub: "See who's free and pick a slot", node: avail, complete: true },
            ...(rec ? [] : [{ id: "repeat", label: "Repeat", sub: f.recurring.enabled ? `Repeats ${f.recurring.freq}${f.recurring.until ? ` until ${f.recurring.until}` : ""}` : "Does not repeat", node: repeat, complete: true }]),
            { id: "notes", label: "Notes", sub: f.notes || "None", node: notes, complete: true },
          ]} /> : <>
          <div className="grid sm:grid-cols-2 gap-2">{residents}{staff}</div>
          {avail}
          {repeat}</>}
          {rec?.series_id && (
            <select data-testid="sch-form-apply-to" className={field} value={applyTo} onChange={(e) => setApplyTo(e.target.value)}>
              <option value="this">Only this occurrence</option><option value="future">This and all following</option>
            </select>
          )}
          {!phone && notes}
          {conflict && <ConflictPrompt detail={conflict} onCancel={() => setConflict(null)} onResolve={(x) => save(x)} />}
          {!conflict && (
            <div className="flex gap-2">
              <button type="button" disabled={busy || !f.title.trim() || !f.start || !f.end} onClick={() => save()} data-testid="sch-form-save" className={btnGold}>{busy ? "Saving…" : rec ? "Save changes" : "Create event"}</button>
              <button type="button" onClick={onClose} data-testid="sch-form-cancel" className={btnRed}>Cancel</button>
            </div>
          )}
        </div>
    </div>
  );
}
