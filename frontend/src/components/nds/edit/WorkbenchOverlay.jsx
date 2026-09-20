/**
 * WorkbenchOverlay — full-screen expanded editing surface.
 *
 * Layout: 40 / 60 split
 *   Left  (40%)  · Structural configuration: labels, values, dropdowns,
 *                  visibility toggle, JSON preview.
 *   Right (60%)  · Rich note editor (textarea for now — WYSIWYG upgrade in
 *                  next pass) + timestamped audit log of every change made
 *                  to this item.
 *
 * Escalates from the Quick-Edit Modal or opens directly on a double-click.
 */
import React, { useEffect, useMemo, useState } from "react";
import { ArrowLeft, Save, Trash2, Eye, EyeOff } from "lucide-react";
import { useNdsEditor, FIELD_SCHEMAS } from "@/lib/ndsEditor";

export default function WorkbenchOverlay() {
  const { openWorkbench, openItem, closeAll, saveItemPatch, saving } = useNdsEditor();
  const [form, setForm] = useState({});
  const [showJson, setShowJson] = useState(false);

  const isOpen = !!openWorkbench && !!openItem;
  const target = isOpen ? openItem : null;

  useEffect(() => {
    if (target?.item) {
      const seed = {};
      const fields = FIELD_SCHEMAS[target.kind] || [];
      for (const f of fields) seed[f.key] = target.item[f.key] ?? "";
      seed.visible = target.item.visible !== false;
      setForm(seed);
    }
  }, [target?.kind, target?.itemId]);

  const setField = (k, v) => setForm((f) => ({ ...f, [k]: v }));

  const auditLog = useMemo(() => Array.isArray(target?.item?.audit) ? target.item.audit : [], [target]);

  const onSave = async () => {
    if (!target) return;
    const fields = FIELD_SCHEMAS[target.kind] || [];
    const patch = {};
    for (const f of fields) {
      let v = form[f.key];
      if (f.type === "number") v = v === "" ? null : Number(v);
      patch[f.key] = v;
    }
    patch.visible = form.visible !== false;
    const ok = await saveItemPatch({
      kind: target.kind,
      verticalId: target.verticalId,
      itemId: target.itemId,
      patch,
    });
    if (ok) closeAll();
  };

  useEffect(() => {
    if (!isOpen) return;
    const onKey = (e) => { if (e.key === "Escape") closeAll(); };
    document.addEventListener("keydown", onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = prev;
    };
  }, [isOpen, closeAll]);

  if (!isOpen) return null;

  const fields = FIELD_SCHEMAS[target.kind] || [];
  const kindLabel = { kpi: "KPI Card", step: "Revenue Step", capability: "Capability Tile" }[target.kind] || target.kind;

  return (
    <div
      className="fixed inset-0 z-[60] bg-[#050B17] text-nex-silver flex flex-col transition-all duration-200"
      data-testid="nds-workbench"
    >
      {/* Top bar */}
      <header className="flex items-center justify-between gap-4 px-6 py-4 border-b border-white/10 bg-white/[0.02]">
        <button
          type="button"
          onClick={closeAll}
          data-testid="nds-workbench-back"
          className="inline-flex items-center gap-2 px-3 py-2 border border-white/10 hover:border-white/30 text-nex-chrome hover:text-nex-silver font-mono text-[0.65rem] tracking-[0.22em] uppercase transition-all duration-200"
        >
          <ArrowLeft className="w-3.5 h-3.5" /> Return to Dashboard
        </button>
        <div className="flex flex-col items-center flex-1 min-w-0">
          <span className="font-mono text-[0.6rem] tracking-[0.28em] text-nex-gold uppercase">
            // WORKBENCH · {kindLabel}
          </span>
          <span className="text-nex-silver font-serif text-lg truncate">
            {target.item?.label || target.item?.title || target.itemId}
          </span>
        </div>
        <button
          type="button"
          onClick={onSave}
          disabled={saving}
          data-testid="nds-workbench-save"
          className="inline-flex items-center gap-2 px-4 py-2 bg-nex-gold text-nex-navy font-mono text-[0.65rem] tracking-[0.22em] uppercase hover:bg-nex-goldbright disabled:opacity-60 transition-all duration-200"
        >
          <Save className="w-3.5 h-3.5" /> {saving ? "Saving…" : "Save Changes"}
        </button>
      </header>

      {/* Split panels */}
      <div className="flex-1 min-h-0 grid grid-cols-1 lg:grid-cols-[40%_60%]">
        {/* LEFT — Structural config */}
        <section
          data-testid="nds-workbench-left"
          className="border-r border-white/10 overflow-y-auto p-6 space-y-4"
        >
          <div className="font-mono text-[0.6rem] tracking-[0.24em] text-nex-muted uppercase">
            // Structural Configuration
          </div>

          {fields
            .filter((f) => f.key !== "notes")
            .map((f) => (
              <label key={f.key} className="flex flex-col gap-1" data-testid={`nds-workbench-field-${f.key}`}>
                <span className="font-mono text-[0.6rem] tracking-[0.24em] text-nex-muted uppercase">
                  {f.label}
                </span>
                {f.type === "textarea" ? (
                  <textarea
                    value={form[f.key] ?? ""}
                    onChange={(e) => setField(f.key, e.target.value)}
                    rows={4}
                    className="bg-black/40 border border-white/10 focus:border-nex-gold/60 outline-none px-3 py-2 text-nex-silver font-mono text-sm transition-all duration-200"
                  />
                ) : f.type === "select" ? (
                  <select
                    value={form[f.key] ?? ""}
                    onChange={(e) => setField(f.key, e.target.value)}
                    className="bg-black/40 border border-white/10 focus:border-nex-gold/60 outline-none px-3 py-2 text-nex-silver font-mono text-sm transition-all duration-200"
                  >
                    <option value="">—</option>
                    {f.options.map((o) => <option key={o} value={o}>{o}</option>)}
                  </select>
                ) : (
                  <input
                    type={f.type === "number" ? "number" : "text"}
                    value={form[f.key] ?? ""}
                    onChange={(e) => setField(f.key, e.target.value)}
                    className="bg-black/40 border border-white/10 focus:border-nex-gold/60 outline-none px-3 py-2 text-nex-silver font-mono text-sm transition-all duration-200"
                  />
                )}
              </label>
            ))}

          {/* Visibility toggle */}
          <label className="flex items-center justify-between gap-3 p-3 border border-white/10 bg-white/[0.02]" data-testid="nds-workbench-visible-toggle">
            <span className="flex items-center gap-2 font-mono text-[0.65rem] tracking-[0.22em] text-nex-silver uppercase">
              {form.visible !== false ? <Eye className="w-3.5 h-3.5" /> : <EyeOff className="w-3.5 h-3.5" />}
              Visible on Dashboard
            </span>
            <button
              type="button"
              onClick={() => setField("visible", !(form.visible !== false))}
              className={`w-10 h-5 rounded-full transition-all duration-200 ${form.visible !== false ? "bg-emerald-500" : "bg-nex-muted/30"}`}
            >
              <span className={`block w-4 h-4 rounded-full bg-white transition-all duration-200 ${form.visible !== false ? "translate-x-5" : "translate-x-0.5"}`} />
            </button>
          </label>

          {/* JSON preview toggle */}
          <div className="pt-2">
            <button
              type="button"
              onClick={() => setShowJson((v) => !v)}
              className="text-nex-chrome hover:text-nex-silver font-mono text-[0.6rem] tracking-[0.22em] uppercase transition-all"
            >
              {showJson ? "Hide" : "Show"} Raw JSON
            </button>
            {showJson && (
              <pre className="mt-2 p-3 bg-black/60 border border-white/10 text-[0.7rem] text-nex-silver/70 font-mono overflow-x-auto max-h-56">
                {JSON.stringify({ ...target.item, ...form }, null, 2)}
              </pre>
            )}
          </div>
        </section>

        {/* RIGHT — Notes + audit log */}
        <section
          data-testid="nds-workbench-right"
          className="overflow-y-auto p-6 space-y-4"
        >
          <div className="font-mono text-[0.6rem] tracking-[0.24em] text-nex-muted uppercase">
            // Notes · Communication Log
          </div>
          <textarea
            value={form.notes ?? ""}
            onChange={(e) => setField("notes", e.target.value)}
            data-testid="nds-workbench-notes"
            rows={10}
            placeholder="Notes, meeting recaps, ops decisions, integration notes…"
            className="w-full bg-black/40 border border-white/10 focus:border-nex-gold/60 outline-none px-4 py-3 text-nex-silver font-mono text-sm transition-all duration-200"
          />

          <div className="pt-2 space-y-2">
            <div className="font-mono text-[0.6rem] tracking-[0.24em] text-nex-muted uppercase">
              // Audit Log ({auditLog.length})
            </div>
            {auditLog.length === 0 ? (
              <div className="p-4 border border-white/10 bg-white/[0.02] font-mono text-xs text-nex-chrome" data-testid="nds-workbench-audit-empty">
                No changes recorded yet.
              </div>
            ) : (
              <ul className="border border-white/10 divide-y divide-white/5" data-testid="nds-workbench-audit-list">
                {auditLog.map((e, i) => (
                  <li key={i} className="px-3 py-2 flex items-baseline justify-between gap-3">
                    <div className="min-w-0">
                      <div className="font-mono text-[0.65rem] tracking-[0.14em] text-nex-silver uppercase truncate">
                        {(e.changes || []).join(" · ") || "update"}
                      </div>
                      <div className="text-[0.7rem] text-nex-muted truncate">{e.who}</div>
                    </div>
                    <div className="font-mono text-[0.6rem] text-nex-muted whitespace-nowrap">
                      {new Date(e.ts).toLocaleString()}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
