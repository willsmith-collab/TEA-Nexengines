import React, { useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { docApi, docErr } from "@/lib/docApi";
import { btnGold, btnRed, field } from "@/components/nds/windows/finance/parts";

const blank = { template_name: "", document_type: "", description: "", base_prompt: "", variable_fields: [], org_header: true };

/** Create / edit a template: name, type (+SA add type), prompt, variable fields, letterhead toggle. */
export default function TemplateForm({ rec, config, isSa, onSaved, onCancel, onTypesChanged }) {
  const [f, setF] = useState(rec ? { ...blank, ...rec } : { ...blank, document_type: config.document_types[0] });
  const [newType, setNewType] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k, v) => setF((x) => ({ ...x, [k]: v }));
  const setVar = (i, k, v) => set("variable_fields", f.variable_fields.map((x, j) => (j === i ? { ...x, [k]: v } : x)));
  const addType = async () => {
    try { const d = await docApi.post("/config/document-types", { name: newType }); onTypesChanged(d.document_types); set("document_type", newType.trim()); setNewType(""); toast.success("Document type added"); }
    catch (e) { toast.error(docErr(e)); }
  };
  const save = async () => {
    setBusy(true);
    const body = { template_name: f.template_name, document_type: f.document_type, description: f.description, base_prompt: f.base_prompt,
      org_header: f.org_header, variable_fields: f.variable_fields.map(({ field_name, label, field_type, required }) => ({ field_name, label, field_type, required })) };
    try { const d = rec ? await docApi.put(`/templates/${rec.id}`, body) : await docApi.post("/templates", body); toast.success("Template saved"); onSaved(d); }
    catch (e) { toast.error(docErr(e)); } finally { setBusy(false); }
  };
  return (
    <div data-testid="doc-tpl-form" className="p-5 space-y-3">
      <input data-testid="doc-tpl-form-name" className={`${field} w-full`} placeholder="Template name" value={f.template_name} onChange={(e) => set("template_name", e.target.value)} />
      <div className="flex flex-wrap gap-2">
        <select data-testid="doc-tpl-form-type" className={field} value={f.document_type} onChange={(e) => set("document_type", e.target.value)}>
          {config.document_types.map((t) => <option key={t} value={t}>{t}</option>)}
        </select>
        {isSa && <>
          <input data-testid="doc-tpl-form-new-type" className={field} placeholder="New document type" value={newType} onChange={(e) => setNewType(e.target.value)} />
          <button type="button" disabled={!newType.trim()} onClick={addType} data-testid="doc-tpl-form-add-type" className={btnGold}>Add type</button>
        </>}
      </div>
      <input data-testid="doc-tpl-form-description" className={`${field} w-full`} placeholder="Description" value={f.description} onChange={(e) => set("description", e.target.value)} />
      <textarea data-testid="doc-tpl-form-prompt" rows={5} className={`${field} w-full`} placeholder="Base prompt: the AI instruction for this document type" value={f.base_prompt} onChange={(e) => set("base_prompt", e.target.value)} />
      <label className="flex items-center gap-2 text-sm text-nex-silver"><input type="checkbox" data-testid="doc-tpl-form-header" checked={f.org_header} onChange={(e) => set("org_header", e.target.checked)} /> Prepend TEA letterhead</label>
      <div className="space-y-2">
        <div className="font-mono text-[10px] tracking-[0.2em] uppercase text-nex-muted">Variable fields</div>
        {f.variable_fields.map((v, i) => (
          <div key={i} data-testid={`doc-tpl-var-${i}`} className="flex flex-wrap items-center gap-2">
            <input data-testid={`doc-tpl-var-label-${i}`} className={`${field} flex-1 min-w-[140px]`} placeholder="Label" value={v.label} onChange={(e) => setVar(i, "label", e.target.value)} />
            <select data-testid={`doc-tpl-var-type-${i}`} className={field} value={v.field_type} onChange={(e) => setVar(i, "field_type", e.target.value)}>
              {config.field_types.map((t) => <option key={t}>{t}</option>)}
            </select>
            <label className="text-xs text-nex-muted flex items-center gap-1"><input type="checkbox" data-testid={`doc-tpl-var-required-${i}`} checked={v.required} onChange={(e) => setVar(i, "required", e.target.checked)} /> required</label>
            <button type="button" onClick={() => set("variable_fields", f.variable_fields.filter((_, j) => j !== i))} data-testid={`doc-tpl-var-remove-${i}`} className="p-1 text-red-300"><Trash2 className="h-3.5 w-3.5" /></button>
          </div>
        ))}
        <button type="button" onClick={() => set("variable_fields", [...f.variable_fields, { label: "", field_type: "text", required: false }])} data-testid="doc-tpl-var-add" className={`${btnGold} inline-flex items-center gap-1`}><Plus className="h-3 w-3" /> Add field</button>
      </div>
      <div className="flex gap-2 pt-2">
        <button type="button" disabled={busy || !f.template_name.trim() || !f.base_prompt.trim()} onClick={save} data-testid="doc-tpl-form-save" className={btnGold}>{busy ? "Saving…" : "Save template"}</button>
        <button type="button" onClick={onCancel} data-testid="doc-tpl-form-cancel" className={btnRed}>Cancel</button>
      </div>
    </div>
  );
}
