import React, { useEffect, useRef, useState } from "react";
import { Archive, Eye, Loader2, RotateCcw, SquareDashedMousePointer, Upload, Users } from "lucide-react";
import { PeoplePicker } from "@/components/docs/PeoplePicker";
import { useFloatingWindows } from "@/lib/floatingWindows";
import { toast } from "sonner";
import { AUD_LABEL, docsApi, docsErr } from "@/lib/docsApi";
import { Switch } from "@/components/ui/switch";
import { btnGold, btnRed, Chip, Empty, ErrorBox, field, Loading, useLoad, when } from "@/components/nds/windows/finance/parts";

const audLabel = (a) => (a === "people" ? "Specific people" : AUD_LABEL[a]);
const view = (id) => docsApi.openPdf(`/library/${id}/file`).catch((e) => toast.error(docsErr(e)));

function UploadForm({ onDone }) {
  const [f, setF] = useState({ title: "", audience: "resident", kind: "sign", required: true });
  const [file, setFile] = useState(null);
  const [picks, setPicks] = useState([]);
  const [busy, setBusy] = useState(false);
  const ref = useRef();
  const only = f.audience === "people";
  const go = async () => {
    const fd = new FormData();
    Object.entries(f).forEach(([k, v]) => fd.append(k, String(v)));
    fd.append("people_json", JSON.stringify(picks.map(({ type, id }) => ({ type, id }))));
    fd.append("file", file);
    setBusy(true);
    try {
      const d = await docsApi.post("/library", fd);
      toast.success("Added as a draft. Map who signs and the boxes, then save the template to make it live.");
      setF({ ...f, title: "" }); setFile(null); setPicks([]); ref.current.value = ""; onDone(d);
    } catch (e) { toast.error(docsErr(e)); } finally { setBusy(false); }
  };
  return (
    <div data-testid="docs-upload" className="p-4 border border-nex-gold/30 bg-nex-gold/[0.03] rounded-sm space-y-3">
      <div className="font-mono text-[10px] tracking-[0.2em] uppercase text-nex-gold">Add a document</div>
      <p className="text-xs text-nex-muted">After you add it, the Template Builder opens: choose who signs, place the boxes, set the order, then save to make it live.</p>
      <div className="grid sm:grid-cols-2 gap-3">
        <input value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} placeholder="Name, e.g. House Rules" data-testid="docs-upload-title" className={field} />
        <input ref={ref} type="file" accept=".pdf,.docx,application/pdf" onChange={(e) => { const x = e.target.files[0]; setFile(x); if (x && !f.title) setF((o) => ({ ...o, title: x.name.replace(/\.(pdf|docx)$/i, "") })); }} data-testid="docs-upload-file" className="text-sm text-nex-silver" />
        <select value={f.audience} onChange={(e) => setF({ ...f, audience: e.target.value })} data-testid="docs-upload-audience" className={field}>
          {Object.entries(AUD_LABEL).map(([k, v]) => <option key={k} value={k}>For {v}</option>)}<option value="people">Only specific people</option></select>
        <select value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })} data-testid="docs-upload-kind" className={field}>
          <option value="sign">Needs a signature</option><option value="read">Read and acknowledge only</option></select>
      </div>
      <div className="space-y-1.5">
        <div className="text-xs text-nex-muted">{only ? "Who needs to sign" : "Also needs to sign (anyone, even someone outside this group)"}</div>
        <PeoplePicker value={picks} onChange={setPicks} testid="docs-upload-people" />
      </div>
      {!only && <label className="flex items-center gap-2 text-sm text-nex-silver"><Switch checked={f.required} onCheckedChange={(v) => setF({ ...f, required: v })} data-testid="docs-upload-required" />
        Required: sent to everyone in this group automatically, now and when someone new is added</label>}
      <p className="text-xs text-nex-muted">PDF keeps your exact layout. Word files are converted to a plain PDF. Max 15 MB.</p>
      <button type="button" disabled={busy || !file || !f.title.trim() || (only && !picks.length)} onClick={go} data-testid="docs-upload-submit" className={`${btnGold} inline-flex items-center gap-1.5`}>
        {busy ? <Loader2 className="h-3 w-3 animate-spin" /> : <Upload className="h-3 w-3" />} Add to library</button>
    </div>
  );
}

function PicksEdit({ d, busy, save }) {
  const [v, setV] = useState(d.extra_people || []);
  return (
    <div className="basis-full p-3 border border-white/10 rounded-sm space-y-2" data-testid={`docs-lib-people-edit-${d.id}`}>
      <div className="text-xs text-nex-muted">{d.audience === "people" ? "Who needs to sign" : `Also needs to sign, besides ${AUD_LABEL[d.audience].toLowerCase()}`}</div>
      <PeoplePicker value={v} onChange={setV} testid={`docs-lib-people-${d.id}`} />
      <button type="button" disabled={busy || (d.audience === "people" && !v.length)} onClick={() => save(v)} data-testid={`docs-lib-people-save-${d.id}`} className={btnGold}>Save people</button>
    </div>
  );
}

function Row({ d, reload, canEdit, setup }) {
  const ref = useRef();
  const [busy, setBusy] = useState(false);
  const [editPeople, setEditPeople] = useState(false);
  const extra = d.extra_people || [];
  const act = (fn, msg) => async (...a) => { setBusy(true); try { await fn(...a); toast.success(msg); reload(); } catch (e) { toast.error(docsErr(e)); } finally { setBusy(false); } };
  const replace = act(async (file) => {
    const resign = window.confirm("Ask everyone to sign this new version again?\n\nOK = yes, everyone signs again\nCancel = keep existing signatures");
    const fd = new FormData(); fd.append("file", file); fd.append("resign", String(resign));
    await docsApi.post(`/library/${d.id}/version`, fd);
  }, "New version uploaded");
  const doArchive = act((reason) => docsApi.post(`/library/${d.id}/archive`, { reason }), "Archived. Anything still waiting was cancelled.");
  const archive = () => { const reason = window.prompt("Why are you archiving it?"); if (reason?.trim()) doArchive(reason); };
  const c = d.counts || {};
  const archived = d.status === "archived";
  return (
    <li data-testid={`docs-lib-row-${d.id}`} className={`px-4 py-3 flex flex-wrap items-center gap-3 ${archived ? "opacity-60" : ""}`}>
      <div className="flex-1 min-w-[220px] basis-full lg:basis-0">
        <div className="text-nex-silver">{d.title} <span className="text-xs text-nex-muted">v{d.version}</span></div>
        {!!extra.length && <div className="text-xs text-nex-silver/80" data-testid={`docs-lib-picked-${d.id}`}>{d.audience === "people" ? "For" : "Also"}: {extra.map((p) => p.name).join(", ")}</div>}
        <div className="text-xs text-nex-muted">{d.kind === "sign" ? "Signature" : "Read only"} · {c.signed || 0} signed · {c.pending || 0} waiting{c.excused ? ` · ${c.excused} excused` : ""} · updated {when(d.updated_at)}</div>
      </div>
      {[d.audience, ...(d.also_audiences || [])].map((a) => <Chip key={a} tone="blue">{audLabel(a)}</Chip>)}
      {d.lock_access && !archived && <Chip tone="red">Locks access</Chip>}
      {!archived && d.ready === false && <Chip tone="yellow">Draft · map it to go live</Chip>}
      {canEdit && !archived && <button type="button" onClick={() => setup(d)} data-testid={`docs-lib-setup-${d.id}`} className={`${btnGold} inline-flex items-center gap-1 ${d.ready === false ? "ring-1 ring-amber-400" : ""}`}>
        <SquareDashedMousePointer className="h-3 w-3" /> {d.ready === false ? "Map template" : `Edit template (${(d.fields || []).length})`}</button>}
      {canEdit && !archived && <button type="button" onClick={() => setEditPeople(!editPeople)} data-testid={`docs-lib-people-btn-${d.id}`} className={`${btnGold} inline-flex items-center gap-1`}><Users className="h-3 w-3" /> People ({extra.length})</button>}
      {canEdit && !archived && d.audience !== "people" && <label className="flex items-center gap-1.5 text-xs text-nex-muted"><Switch checked={d.required} disabled={busy} onCheckedChange={act((v) => docsApi.patch(`/library/${d.id}`, { required: v }), "Saved")} data-testid={`docs-lib-required-${d.id}`} /> Required</label>}
      {canEdit && !archived && <label className="flex items-center gap-1.5 text-xs text-nex-muted" title="Everyone this is sent to can't use the portal or back-end site until they sign it (super admins are never locked)">
        <input type="checkbox" checked={!!d.lock_access} disabled={busy} onChange={(e) => act(() => docsApi.patch(`/library/${d.id}`, { lock_access: e.target.checked }), e.target.checked ? "Locked · access is blocked until signed" : "Unlocked")()} data-testid={`docs-lib-lock-${d.id}`} className="accent-red-400 h-3.5 w-3.5" />
        <span className={d.lock_access ? "text-red-300" : ""}>Lock access until signed</span></label>}
      <button type="button" onClick={() => view(d.id)} data-testid={`docs-lib-view-${d.id}`} className={`${btnGold} inline-flex items-center gap-1`}><Eye className="h-3 w-3" /> View</button>
      {canEdit && !archived && <>
        <input ref={ref} type="file" accept=".pdf,.docx" className="hidden" onChange={(e) => e.target.files[0] && replace(e.target.files[0])} data-testid={`docs-lib-replace-file-${d.id}`} />
        <button type="button" disabled={busy} onClick={() => ref.current.click()} data-testid={`docs-lib-replace-${d.id}`} className={`${btnGold} inline-flex items-center gap-1`}><Upload className="h-3 w-3" /> New version</button>
        <button type="button" disabled={busy} onClick={archive} data-testid={`docs-lib-archive-${d.id}`} className={`${btnRed} inline-flex items-center gap-1`}><Archive className="h-3 w-3" /> Archive</button></>}
      {canEdit && archived && <button type="button" disabled={busy} onClick={act(() => docsApi.post(`/library/${d.id}/restore`), "Restored")} data-testid={`docs-lib-restore-${d.id}`} className={`${btnGold} inline-flex items-center gap-1`}><RotateCcw className="h-3 w-3" /> Restore</button>}
      {editPeople && <PicksEdit d={d} busy={busy} save={act(async (v) => { await docsApi.patch(`/library/${d.id}`, { extra_people: v.map(({ type, id }) => ({ type, id })) }); setEditPeople(false); }, "Saved · sent to anyone new")} />}
    </li>
  );
}

export function LibraryTab({ canEdit }) {
  const [showArchived, setShowArchived] = useState(false);
  const [state, load] = useLoad(() => docsApi.get("/library", { include_archived: showArchived }), [showArchived]);
  const { openWindow } = useFloatingWindows();
  const setup = (d) => openWindow("docs_fields", { title: `Template Builder · ${d.title}`, libraryId: d.id });
  useEffect(() => { window.addEventListener("docs:changed", load); return () => window.removeEventListener("docs:changed", load); }, [load]);
  if (state.loading && !state.data) return <Loading testid="docs-lib-loading" />;
  if (state.error) return <ErrorBox testid="docs-lib-error" error={state.error} onRetry={load} />;
  const rows = state.data.documents;
  return (
    <div className="space-y-4" data-testid="docs-library">
      {canEdit && <UploadForm onDone={(d) => { load(); if (d && d.ready === false) setup(d); }} />}
      <label className="flex items-center gap-2 text-xs text-nex-muted"><Switch checked={showArchived} onCheckedChange={setShowArchived} data-testid="docs-lib-show-archived" /> Show archived</label>
      {rows.length ? <ul className="divide-y divide-white/5 border border-white/10 rounded-sm">{rows.map((d) => <Row key={d.id} d={d} reload={load} canEdit={canEdit} setup={setup} />)}</ul>
        : <Empty testid="docs-lib-empty">No documents yet. Add your first one above.</Empty>}
    </div>
  );
}
