import React, { useEffect, useRef, useState } from "react";
import { Check, Loader2, RotateCcw, Save, Trash2, Wand2 } from "lucide-react";
import { toast } from "sonner";
import { docsApi, docsErr } from "@/lib/docsApi";
import { PageImage, SCRIPT_KEYS, boxStyle } from "@/components/docs/PageImage";
import { btnGold, ErrorBox, field, Loading } from "@/components/nds/windows/finance/parts";
import { AUD_LABEL } from "@/lib/docsApi";
import { TemplateWho } from "@/components/docs/TemplateWho";
import { TemplateOrder } from "@/components/docs/TemplateOrder";

const tone = (k) => (k === "fill" ? "border-amber-500 bg-amber-300/30" : k === "signature" || k === "date_signed" ? "border-emerald-500 bg-emerald-300/25" : SCRIPT_KEYS.has(k) ? "border-violet-500 bg-violet-300/25" : "border-sky-500 bg-sky-300/25");
const uid = () => Math.random().toString(36).slice(2, 12);
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

function Page({ n, lid, fields, setFields, sel, setSel, keyLabel, tool }) {
  const ref = useRef();
  const drag = useRef(null);
  const pt = (e) => { const r = ref.current.getBoundingClientRect(); return { x: clamp((e.clientX - r.left) / r.width, 0, 1), y: clamp((e.clientY - r.top) / r.height, 0, 1) }; };
  useEffect(() => {
    const move = (e) => {
      const d = drag.current; if (!d) return;
      const p = pt(e);
      setFields((fs) => fs.map((f) => {
        if (f.id !== d.id) return f;
        if (d.mode === "move") return { ...f, x: clamp(d.f.x + p.x - d.p.x, 0, 1 - f.w), y: clamp(d.f.y + p.y - d.p.y, 0, 1 - f.h) };
        return { ...f, x: Math.min(d.p.x, p.x), y: Math.min(d.p.y, p.y), w: Math.max(0.01, Math.abs(p.x - d.p.x)), h: Math.max(0.008, Math.abs(p.y - d.p.y)) };
      }));
    };
    const up = () => {
      const d = drag.current; drag.current = null;
      if (d?.mode === "draw" && d.isNew) setFields((fs) => { const f = fs.find((x) => x.id === d.id); if (f && f.w < 0.02) { setSel(null); return fs.filter((x) => x.id !== d.id); } return fs; });
    };
    window.addEventListener("mousemove", move); window.addEventListener("mouseup", up);
    return () => { window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up); };
  }, [setFields, setSel]);
  const startDraw = (e) => {
    if (e.target !== ref.current && !e.target.closest("[data-page-bg]")) return;
    const p = pt(e); const id = uid();
    setFields((fs) => [...fs, { id, page: n, x: p.x, y: p.y, w: 0.01, h: 0.01, key: tool, label: "", required: true }]);
    setSel(id); drag.current = { id, mode: "draw", p, isNew: true };
  };
  return (
    <PageImage api={docsApi} path={`/library/${lid}/page/${n}`} n={n} innerRef={ref} onMouseDown={startDraw} testid={`docs-fields-page-${n}`}>
      <div data-page-bg className="absolute inset-0 cursor-crosshair" />
      {fields.filter((f) => f.page === n).map((f) => (
        <div key={f.id} style={boxStyle(f)} data-testid={`docs-field-box-${f.id}`} title={f.label || keyLabel(f.key)}
          onMouseDown={(e) => { e.stopPropagation(); setSel(f.id); drag.current = { id: f.id, mode: "move", p: pt(e), f }; }}
          className={`absolute border-2 rounded-sm cursor-move ${tone(f.key)} ${sel === f.id ? "ring-2 ring-offset-1 ring-black" : ""}`}>
          <span className="absolute -top-3.5 left-0 text-[9px] leading-none px-1 py-0.5 bg-black/80 text-white rounded-sm whitespace-nowrap pointer-events-none">{f.key === "fill" ? f.label || "Blank" : keyLabel(f.key)}</span>
          {sel === f.id && <span onMouseDown={(e) => { e.stopPropagation(); drag.current = { id: f.id, mode: "draw", p: { x: f.x, y: f.y } }; }} data-testid={`docs-field-resize-${f.id}`}
            className="absolute -right-1.5 -bottom-1.5 w-3 h-3 bg-black border border-white cursor-se-resize" />}
        </div>
      ))}
    </PageImage>
  );
}

function Inspector({ f, keys, update, remove }) {
  if (!f) return <p className="text-sm text-nex-muted" data-testid="docs-fields-hint">Click a box to change it. To add a new box, press and drag across the blank on the page.</p>;
  return (
    <div className="space-y-3" data-testid="docs-fields-inspector">
      <label className="block space-y-1"><span className="text-xs text-nex-muted">What goes here</span>
        <select value={f.key} onChange={(e) => update({ key: e.target.value })} data-testid="docs-field-key" className={field}>
          {keys.map((k) => <option key={k.key} value={k.key}>{k.label}</option>)}</select></label>
      <label className="block space-y-1"><span className="text-xs text-nex-muted">{f.key === "fill" ? "Question they answer (shown in the box)" : "Label (for your reference)"}</span>
        <input value={f.label} onChange={(e) => update({ label: e.target.value })} data-testid="docs-field-label" className={field} /></label>
      {f.key === "fill" && <label className="flex items-center gap-2 text-sm text-nex-silver"><input type="checkbox" checked={f.required} onChange={(e) => update({ required: e.target.checked })} data-testid="docs-field-required" /> They must fill this in</label>}
      <button type="button" onClick={remove} data-testid="docs-field-delete" className="inline-flex items-center gap-1 text-xs text-red-300 hover:text-red-200"><Trash2 className="h-3 w-3" /> Remove this box</button>
    </div>
  );
}

const TOOLS = [["full_name", "Name"], ["date_signed", "Date"], ["signature", "Signer's signature"], ["initials", "Initials"], ["fill", "Custom text"],
  ["pmc_william", "PMC · Will Smith"], ["pmc_heather", "PMC · Heather Alexander"], ["pmc_andrew", "PMC · Andrew McDonald"]];
const STEPS = ["Who signs", "Fields", "Order", "Save"];
const byOrder = (fs) => [...fs].sort((a, b) => (a.order ?? 999) - (b.order ?? 999) || a.page - b.page || a.y - b.y || a.x - b.x);

function Fields({ d, lid, fields, setFields, keys, keyLabel, redetect }) {
  const [sel, setSel] = useState(null);
  const [tool, setTool] = useState("fill");
  const cur = fields.find((f) => f.id === sel);
  return (
    <div className="flex flex-col lg:flex-row gap-5" data-testid="docs-fields">
      <div className="flex-1 min-w-0 space-y-4 max-h-[calc(100vh-240px)] overflow-y-auto bg-slate-300/10 p-3 rounded-sm">
        {d.pages.map((_, n) => <Page key={n} n={n} lid={lid} fields={fields} setFields={setFields} sel={sel} setSel={setSel} keyLabel={keyLabel} tool={tool} />)}
      </div>
      <aside className="lg:w-72 shrink-0 space-y-4">
        <div className="space-y-1.5"><div className="text-xs text-nex-muted">Pick a box type, then drag across the page to place it. Use a PMC box for each PMC line; those sign themselves.</div>
          <div className="flex flex-wrap gap-1.5" data-testid="tpl-tools">{TOOLS.map(([k, v]) => (
            <button key={k} type="button" onClick={() => setTool(k)} aria-pressed={tool === k} data-testid={`tpl-tool-${k}`}
              className={`px-2.5 py-1 text-xs rounded-sm border ${tool === k ? "border-nex-gold text-nex-gold bg-nex-gold/10" : "border-white/15 text-nex-muted hover:text-nex-silver"}`}>{v}</button>))}</div></div>
        <div className="text-[11px] text-nex-muted space-y-0.5"><div><span className="inline-block w-2.5 h-2.5 bg-sky-400 mr-1" />Filled from their profile</div><div><span className="inline-block w-2.5 h-2.5 bg-amber-400 mr-1" />They type it</div>
          <div><span className="inline-block w-2.5 h-2.5 bg-emerald-400 mr-1" />Their signature / date</div><div><span className="inline-block w-2.5 h-2.5 bg-violet-400 mr-1" />Script: initials or PMC signature</div></div>
        <Inspector f={cur} keys={keys} update={(u) => setFields((fs) => fs.map((x) => (x.id === sel ? { ...x, ...u } : x)))} remove={() => { setFields((fs) => fs.filter((x) => x.id !== sel)); setSel(null); }} />
        <div className="flex flex-wrap gap-2 pt-2 border-t border-white/10">
          <button type="button" onClick={redetect} data-testid="docs-fields-redetect" className={`${btnGold} inline-flex items-center gap-1`}><Wand2 className="h-3 w-3" /> Find blanks again</button>
          <button type="button" onClick={() => { setFields(byOrder(d.fields)); setSel(null); }} data-testid="docs-fields-reset" className={`${btnGold} inline-flex items-center gap-1`}><RotateCcw className="h-3 w-3" /> Undo changes</button>
        </div>
        <p className="text-[11px] text-nex-muted">{fields.length} boxes · drag a box to move it, use its corner to resize.</p>
      </aside>
    </div>
  );
}

function Review({ d, who, fields, keyLabel, resign, setResign }) {
  const signs = fields.some((f) => f.key === "signature" || f.key === "initials");
  const typed = fields.filter((f) => f.key === "fill").length;
  return (
    <div className="space-y-3 text-sm text-nex-silver" data-testid="tpl-review">
      <div><span className="text-nex-muted">Who signs: </span>{[...who.groups.map((g) => AUD_LABEL[g]), ...who.picks.map((p) => p.name)].join(", ") || "Nobody yet"}</div>
      <div><span className="text-nex-muted">Sent: </span>{who.groups.length && who.required ? "automatically to everyone in those groups, and to anyone new" : who.groups.length ? "only when you send it to someone" : "to the people picked"}</div>
      <div><span className="text-nex-muted">Boxes: </span>{fields.length} ({typed} they type) · in order: {fields.map((f) => (f.key === "fill" ? f.label || "Custom text" : keyLabel(f.key))).join(" → ") || "none"}</div>
      {d.kind === "sign" && !signs && <p className="text-xs text-amber-300" data-testid="tpl-review-nosig">No Signature or Initials box. Their signature will only go on the certificate page.</p>}
      {!d.draft && <label className="flex items-start gap-2 text-sm text-nex-silver"><input type="checkbox" checked={resign} onChange={(e) => setResign(e.target.checked)} data-testid="tpl-review-resign" className="mt-1 accent-amber-400" />
        <span>Ask everyone who already signed to sign again with these boxes<span className="block text-xs text-nex-muted">Use this when a box was wrong. Their old copy is kept on file as replaced.</span></span></label>}
      <p className="text-xs text-nex-muted">When you save, this becomes a template. Anyone it's assigned to is walked through these boxes in this order, then signs.</p>
    </div>
  );
}

/** Template Builder: who signs, which boxes, the order they fill them in, then save to make the document live. */
export default function DocsFieldsContent({ win }) {
  const lid = win.payload?.libraryId;
  const [d, setD] = useState(null);
  const [keys, setKeys] = useState([]);
  const [fields, setFields] = useState([]);
  const [who, setWho] = useState({ groups: [], picks: [], required: true });
  const [step, setStep] = useState(0);
  const [resign, setResign] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const load = () => Promise.all([docsApi.get(`/library/${lid}/layout`), docsApi.get("/keys")]).then(([a, b]) => {
    setD(a); setFields(byOrder(a.fields)); setKeys(b.keys);
    setWho({ groups: [a.audience, ...(a.also_audiences || [])].filter((g) => g !== "people"), picks: a.extra_people || [], required: a.required });
  }).catch(setErr);
  useEffect(() => { load(); }, [lid]); // eslint-disable-line react-hooks/exhaustive-deps
  if (err) return <div className="p-5"><ErrorBox testid="docs-fields-error" error={err} onRetry={load} /></div>;
  if (!d) return <div className="p-5"><Loading testid="docs-fields-loading" /></div>;
  const keyLabel = (k) => keys.find((x) => x.key === k)?.label || k;
  const whoOk = who.groups.length > 0 || who.picks.length > 0;
  const save = async () => {
    setBusy(true);
    try {
      await docsApi.patch(`/library/${lid}`, { audience: who.groups[0] || "people", also_audiences: who.groups.slice(1), required: who.groups.length ? who.required : true, extra_people: who.picks.map(({ type, id }) => ({ type, id })) });
      const r = await docsApi.put(`/library/${lid}/fields`, { fields: fields.map(({ auto, ...f }, i) => ({ ...f, order: i })), resign });
      setResign(false);
      toast.success(r.resent ? `Template saved. ${r.resent} ${r.resent === 1 ? "person" : "people"} asked to sign again.` : r.sent ? `Template saved and live. Sent to ${r.sent} ${r.sent === 1 ? "person" : "people"}.` : "Template saved. It's live.");
      setD({ ...d, ready: true, draft: false, fields: r.fields }); window.dispatchEvent(new CustomEvent("docs:changed"));
    } catch (e) { toast.error(docsErr(e)); } finally { setBusy(false); }
  };
  const redetect = async () => { try { const r = await docsApi.post(`/library/${lid}/detect`); setFields(r.fields); toast.success(`Found ${r.fields.length} blanks`); } catch (e) { toast.error(docsErr(e)); } };
  return (
    <div className="p-4 lg:p-5 space-y-4" data-testid="tpl-builder">
      <div className="flex flex-wrap items-center gap-3">
        <div className="text-nex-silver font-medium mr-auto" data-testid="docs-fields-title">{d.title}</div>
        <span className={`text-xs ${!d.draft ? "text-emerald-300" : "text-amber-200"}`} data-testid="docs-fields-status">{!d.draft ? "Live template · changes apply when you save, to anyone who hasn't signed yet" : "Draft · nothing is sent until you save the template"}</span>
      </div>
      <ol className="flex flex-wrap gap-2" data-testid="tpl-steps">{STEPS.map((s, i) => (
        <li key={s}><button type="button" disabled={i > 0 && !whoOk} onClick={() => setStep(i)} data-testid={`tpl-step-${i}`}
          className={`inline-flex items-center gap-1.5 px-3 py-1 text-xs rounded-sm border ${step === i ? "border-nex-gold text-nex-gold" : i < step ? "border-emerald-500/40 text-emerald-300" : "border-white/10 text-nex-muted"} disabled:opacity-40`}>
          {i < step ? <Check className="h-3 w-3" /> : <span className="font-mono">{i + 1}</span>} {s}</button></li>))}</ol>
      {step === 0 && <TemplateWho who={who} setWho={setWho} />}
      {step === 1 && <Fields d={d} lid={lid} fields={fields} setFields={setFields} keys={keys} keyLabel={keyLabel} redetect={redetect} />}
      {step === 2 && <TemplateOrder fields={fields} setFields={setFields} keyLabel={keyLabel} />}
      {step === 3 && <Review d={d} who={who} fields={fields} keyLabel={keyLabel} resign={resign} setResign={setResign} />}
      <div className="flex gap-2 pt-3 border-t border-white/10">
        {step > 0 && <button type="button" disabled={busy} onClick={() => setStep(step - 1)} data-testid="tpl-back" className={btnGold}>Back</button>}
        {step < 3 ? <button type="button" disabled={busy || !whoOk} onClick={() => setStep(step + 1)} data-testid="tpl-next" className={`${btnGold} inline-flex items-center gap-1`}>{busy && <Loader2 className="h-3 w-3 animate-spin" />} Next</button>
          : <button type="button" disabled={busy || !whoOk} onClick={save} data-testid="docs-fields-save" className={`${btnGold} inline-flex items-center gap-1`}>{busy ? <Loader2 className="h-3 w-3 animate-spin" /> : <Save className="h-3 w-3" />} Save template</button>}
      </div>
    </div>
  );
}
