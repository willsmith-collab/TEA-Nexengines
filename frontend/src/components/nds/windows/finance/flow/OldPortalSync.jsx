import React, { useEffect, useState } from "react";
import { Upload, Undo2 } from "lucide-react";
import { toast } from "sonner";
import { finApi, finErr, money } from "@/lib/financeApi";
import { btnGold, btnRed, field, when } from "@/components/nds/windows/finance/parts";
import { OldPortalGrid } from "@/components/nds/windows/finance/flow/OldPortalGrid";
import { OldPortalPreview } from "@/components/nds/windows/finance/flow/OldPortalPreview";

const ok = (s) => (s || "").replace(/[^A-Za-z]/g, "").length >= 5;

function Applied({ m, rid, onDone }) {
  const [note, setNote] = useState("");
  const [cut, setCut] = useState(m.last_pay_week && m.last_pay_week < m.cutover ? m.last_pay_week : m.cutover);
  const [busy, setBusy] = useState(false);
  const move = async () => {
    setBusy(true);
    try { await finApi.post(`/legacy-mirror/${rid}/cutover`, { cutover: cut, note }); toast.success(`Old portal now ends ${cut} · later weeks show the new portal`); onDone(); } catch (e) { toast.error(finErr(e)); }
    setBusy(false);
  };
  const undo = async () => {
    setBusy(true);
    try { await finApi.post(`/legacy-mirror/${rid}/undo`, { note }); toast.success("Old-portal sync undone"); onDone(); } catch (e) { toast.error(finErr(e)); }
    setBusy(false);
  };
  return (
    <div className="space-y-3 border border-nex-gold/30 rounded-sm p-4" data-testid="oldportal-applied">
      <p className="text-sm text-nex-silver">Weeks through <b>{m.cutover}</b> mirror the old portal ({m.filename || "ledger PDF"}).</p>
      <p className="text-xs text-nex-muted">Synced by {m.by?.name || m.by?.email} · {when(m.at)} · {Object.entries(m.counts || {}).filter(([, n]) => n).map(([k, n]) => `${n} ${k}`).join(" · ")}</p>
      {m.last_pay_week && m.last_pay_week < m.cutover && <p className="text-xs text-amber-200" data-testid="oldportal-trailing">The old portal has no pay after {m.last_pay_week} — weeks after that are showing $0 over the new portal's paychecks. Move the switch-over to {m.last_pay_week}.</p>}
      <textarea value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note (required)" data-testid="oldportal-undo-note" className={`${field} w-full min-h-[50px] text-xs`} />
      <div className="flex flex-wrap items-center gap-2">
        <input type="date" value={cut} max={m.cutover} onChange={(e) => setCut(e.target.value)} data-testid="oldportal-new-cutover" className={`${field} py-1 text-xs`} />
        <button type="button" disabled={busy || !ok(note) || !cut || cut === m.cutover} onClick={move} data-testid="oldportal-move-cutover" className={btnGold}>{busy ? "Working…" : "Change switch-over date"}</button>
        <button type="button" disabled={busy || !ok(note)} onClick={undo} data-testid="oldportal-undo" className={btnRed}><Undo2 className="h-3 w-3 inline mr-1" />{busy ? "Undoing…" : "Undo this sync"}</button>
      </div>
      <p className="text-[11px] text-nex-muted">Changing the date keeps the old-portal weeks you already loaded — no re-upload. Weeks after the new date go back to the new portal.</p>
    </div>
  );
}

/** Super admin / PMC: make a resident's weeks (up to a switch-over date) match the old portal's ledger PDF. */
export default function OldPortalSync({ rid, onChanged }) {
  const [st, setSt] = useState(null);
  const [doc, setDoc] = useState(null);
  const [weeks, setWeeks] = useState([]);
  const [cut, setCut] = useState("");
  const [p, setP] = useState(null);
  const [note, setNote] = useState("");
  const [match, setMatch] = useState(true);
  const [busy, setBusy] = useState(false);
  const load = () => finApi.get(`/legacy-mirror/${rid}`).then(setSt).catch(() => setSt({ allowed: false }));
  useEffect(() => { load(); }, [rid]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => setP(null), [weeks, cut]);
  if (!st) return <p className="text-sm text-nex-muted">Loading…</p>;
  if (!st.allowed) return <p className="text-sm text-nex-muted" data-testid="oldportal-denied">Only a super admin or PMC can sync with the old portal.</p>;
  const done = () => { setDoc(null); setWeeks([]); setP(null); setNote(""); load(); onChanged?.(); };
  if (st.mirror) return <Applied m={st.mirror} rid={rid} onDone={done} />;
  const pick = async (f) => {
    if (!f) return;
    setBusy(true);
    try {
      const d = await finApi.upload(`/legacy-mirror/${rid}/parse`, f);
      setDoc(d); setWeeks(d.weeks); setCut([...d.weeks].reverse().find((w) => w.gross > 0)?.week || d.weeks[d.weeks.length - 1]?.week || "");
      if (!d.name_matches) toast.warning(`This PDF is for ${d.resident_name} — check it's the right resident`);
    } catch (e) { toast.error(finErr(e)); }
    setBusy(false);
  };
  const body = () => ({ weeks, cutover: cut });
  const compare = async () => { setBusy(true); try { setP(await finApi.post(`/legacy-mirror/${rid}/preview`, body())); } catch (e) { toast.error(finErr(e)); } setBusy(false); };
  const apply = async () => {
    setBusy(true);
    try {
      const r = await finApi.post(`/legacy-mirror/${rid}/apply`, { ...body(), note, filename: doc.filename, header: { totals: doc.totals, resident_name: doc.resident_name }, match_totals: match });
      toast.success(`Synced with the old portal · Line of Credit now ${money(r.line_of_credit || 0)}`); done();
    } catch (e) { toast.error(finErr(e)); }
    setBusy(false);
  };
  return (
    <div className="space-y-4" data-testid="oldportal-sync">
      <p className="text-xs text-nex-muted">Upload this resident's old-portal <b>Invoice Ledger</b> PDF. Every week up to the switch-over date becomes exactly what the old portal shows: paychecks move to the old Friday with the old split, duplicates are voided, missing ones are logged, earlier week fixes are undone and the Line of Credit is recalculated. Weeks after the date are not touched. You can undo it.</p>
      <label className={`${btnGold} inline-flex items-center gap-1.5 cursor-pointer`} data-testid="oldportal-upload-label">
        <Upload className="h-3 w-3" />{busy && !doc ? "Reading…" : doc ? "Upload a different PDF" : "Upload old-portal PDF"}
        <input type="file" accept="application/pdf" className="hidden" data-testid="oldportal-upload" onChange={(e) => { pick(e.target.files?.[0]); e.target.value = ""; }} />
      </label>
      {doc && <>
        <p className="text-xs text-nex-silver" data-testid="oldportal-parsed">{doc.resident_name || "Resident"} · {weeks.length} Fridays read from {doc.filename}</p>
        <label className="flex items-center gap-2 text-xs text-nex-silver">Old portal wins through
          <input type="date" value={cut} onChange={(e) => setCut(e.target.value)} data-testid="oldportal-cutover" className={`${field} py-1 text-xs`} /></label>
        <OldPortalGrid weeks={weeks} setWeeks={setWeeks} cutover={cut} />
        <button type="button" disabled={busy || !cut} onClick={compare} data-testid="oldportal-compare" className={btnGold}>{busy && !p ? "Comparing…" : "Compare with the new portal"}</button>
      </>}
      {p && <>
        <OldPortalPreview p={p} totals={doc.totals} match={match} />
        <label className="flex items-center gap-2 text-xs text-nex-silver"><input type="checkbox" checked={match} onChange={(e) => setMatch(e.target.checked)} data-testid="oldportal-match-totals" />
          Also set Cash in Hand and Savings to the old portal's totals ({money(doc.totals["RES CASH"] || 0)} / {money(doc.totals["SAVINGS BUCKET"] || 0)}) — covers withdrawals the new portal never got</label>
        <textarea value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note (required) — e.g. Mirror old portal through switch-over" data-testid="oldportal-note" className={`${field} w-full min-h-[50px] text-xs`} />
        <button type="button" disabled={busy || !ok(note)} onClick={apply} data-testid="oldportal-apply" className={btnGold}>{busy ? "Syncing…" : "Apply · make these weeks match the old portal"}</button>
      </>}
    </div>
  );
}
