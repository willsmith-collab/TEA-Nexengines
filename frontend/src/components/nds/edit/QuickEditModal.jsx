/**
 * QuickEditModal — draggable, viewport-bounded, dark-mode inline editor.
 *
 * Interaction spec (locked):
 *   - Header bar is the drag handle. `cursor-grab` at rest, `cursor-grabbing`
 *     while dragging. A ⋮⋮ grip icon signals affordance.
 *   - Modal is clamped to the viewport so it can never be dragged off-screen.
 *   - "Reset Position" restores the modal to the centered starting position.
 *   - "Expand to Workbench" (or double-click a card) escalates to the full
 *     40/60 Workbench overlay.
 *   - All inline edits persist to the master schema via NdsEditorProvider
 *     (which optimistically caches to localStorage and PUTs the schema doc).
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { GripVertical, X, Save, Maximize2, RotateCcw } from "lucide-react";
import { useNdsEditor, FIELD_SCHEMAS } from "@/lib/ndsEditor";

const MODAL_W = 460;   // px
const MODAL_H = 560;   // approx px — used only for viewport clamping
const STORAGE_POS = "nex_os_modal_pos";

const centeredPos = () => ({
  x: Math.max(16, Math.round((window.innerWidth - MODAL_W) / 2)),
  y: Math.max(16, Math.round((window.innerHeight - MODAL_H) / 2)),
});

const clamp = (pos) => ({
  x: Math.max(8, Math.min(pos.x, window.innerWidth - MODAL_W - 8)),
  y: Math.max(8, Math.min(pos.y, window.innerHeight - 120 - 8)),
});

export default function QuickEditModal() {
  const { openItem, openQuick, closeAll, openInWorkbench, saveItemPatch, saving } = useNdsEditor();
  const [pos, setPos] = useState(() => {
    try {
      const raw = localStorage.getItem(STORAGE_POS);
      if (raw) return clamp(JSON.parse(raw));
    } catch {}
    return typeof window !== "undefined" ? centeredPos() : { x: 100, y: 100 };
  });
  const [dragging, setDragging] = useState(false);
  const dragOffset = useRef({ dx: 0, dy: 0 });

  // Local form state — flushed to the store on Save.
  const [form, setForm] = useState({});

  const isOpen = !!openQuick && !!openItem;
  const target = isOpen ? openItem : null;

  // When target changes, seed local form.
  useEffect(() => {
    if (target?.item) {
      const seed = {};
      const fields = FIELD_SCHEMAS[target.kind] || [];
      for (const f of fields) {
        seed[f.key] = target.item[f.key] ?? "";
      }
      setForm(seed);
    }
  }, [target?.kind, target?.itemId]);

  // Drag handlers — mouse + touch.
  const onDown = useCallback((e) => {
    const clientX = e.clientX ?? e.touches?.[0]?.clientX;
    const clientY = e.clientY ?? e.touches?.[0]?.clientY;
    if (clientX == null) return;
    dragOffset.current = { dx: clientX - pos.x, dy: clientY - pos.y };
    setDragging(true);
    e.preventDefault();
  }, [pos.x, pos.y]);

  useEffect(() => {
    if (!dragging) return;
    const move = (e) => {
      const clientX = e.clientX ?? e.touches?.[0]?.clientX;
      const clientY = e.clientY ?? e.touches?.[0]?.clientY;
      if (clientX == null) return;
      const next = clamp({
        x: clientX - dragOffset.current.dx,
        y: clientY - dragOffset.current.dy,
      });
      setPos(next);
    };
    const up = () => {
      setDragging(false);
      try { localStorage.setItem(STORAGE_POS, JSON.stringify(pos)); } catch {}
    };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
    window.addEventListener("touchmove", move, { passive: false });
    window.addEventListener("touchend", up);
    return () => {
      window.removeEventListener("mousemove", move);
      window.removeEventListener("mouseup", up);
      window.removeEventListener("touchmove", move);
      window.removeEventListener("touchend", up);
    };
  }, [dragging, pos]);

  // Re-clamp on window resize so a shrunken viewport doesn't strand the modal.
  useEffect(() => {
    const onResize = () => setPos((p) => clamp(p));
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  // ESC key closes the modal (mirrors dialog convention).
  useEffect(() => {
    if (!isOpen) return;
    const onKey = (e) => { if (e.key === "Escape") closeAll(); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [isOpen, closeAll]);

  const resetPos = () => {
    const c = centeredPos();
    setPos(c);
    try { localStorage.setItem(STORAGE_POS, JSON.stringify(c)); } catch {}
  };

  const setField = (k, v) => setForm((f) => ({ ...f, [k]: v }));

  const onSave = async () => {
    if (!target) return;
    // Cast numeric inputs.
    const fields = FIELD_SCHEMAS[target.kind] || [];
    const patch = {};
    for (const f of fields) {
      let v = form[f.key];
      if (f.type === "number") v = v === "" ? null : Number(v);
      patch[f.key] = v;
    }
    const ok = await saveItemPatch({
      kind: target.kind,
      verticalId: target.verticalId,
      itemId: target.itemId,
      patch,
    });
    if (ok) closeAll();
  };

  if (!isOpen) return null;

  const fields = FIELD_SCHEMAS[target.kind] || [];
  const kindLabel = { kpi: "KPI Card", step: "Revenue Step", capability: "Capability Tile" }[target.kind] || target.kind;

  return (
    <>
      {/* Scrim */}
      <div
        className="fixed inset-0 z-40 bg-black/45 backdrop-blur-md transition-all duration-200"
        onClick={closeAll}
        data-testid="nds-edit-scrim"
      />
      {/* Modal */}
      <div
        role="dialog"
        aria-modal="true"
        data-testid="nds-quick-edit-modal"
        style={{
          left: pos.x,
          top: pos.y,
          width: MODAL_W,
          transition: dragging ? "none" : "box-shadow 200ms ease",
        }}
        className={`fixed z-50 bg-[#0B1220] border border-white/10 text-nex-silver shadow-[0_30px_80px_rgba(0,0,0,0.6)] flex flex-col max-h-[85vh]`}
      >
        {/* Header / drag handle */}
        <div
          onMouseDown={onDown}
          onTouchStart={onDown}
          onDoubleClick={resetPos}
          data-testid="nds-quick-edit-handle"
          className={`flex items-center justify-between gap-3 px-4 py-3 border-b border-white/10 bg-white/[0.03] select-none ${dragging ? "cursor-grabbing" : "cursor-grab"}`}
          title="Drag to move · Double-click to recenter"
        >
          <div className="flex items-center gap-2 min-w-0">
            <GripVertical className="w-4 h-4 text-nex-muted" />
            <div className="min-w-0">
              <div className="font-mono text-[0.6rem] tracking-[0.24em] text-nex-gold uppercase">
                Quick Edit · {kindLabel}
              </div>
              <div className="text-nex-silver font-semibold truncate">
                {target.item?.label || target.item?.title || target.itemId}
              </div>
            </div>
          </div>
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={resetPos}
              data-testid="nds-quick-edit-reset"
              title="Reset position"
              className="w-8 h-8 grid place-items-center hover:bg-white/5 text-nex-chrome"
            >
              <RotateCcw className="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              onClick={closeAll}
              data-testid="nds-quick-edit-close"
              className="w-8 h-8 grid place-items-center hover:bg-white/5 text-nex-chrome"
              aria-label="Close"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-4 space-y-3">
          {fields.map((f) => (
            <label key={f.key} className="flex flex-col gap-1" data-testid={`nds-field-${f.key}`}>
              <span className="font-mono text-[0.6rem] tracking-[0.24em] text-nex-muted uppercase">
                {f.label}
              </span>
              {f.type === "textarea" ? (
                <textarea
                  value={form[f.key] ?? ""}
                  onChange={(e) => setField(f.key, e.target.value)}
                  rows={3}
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
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between gap-2 p-3 border-t border-white/10 bg-white/[0.02]">
          <button
            type="button"
            onClick={() => openInWorkbench(target)}
            data-testid="nds-quick-edit-expand"
            className="inline-flex items-center gap-2 px-3 py-2 border border-white/10 text-nex-chrome hover:text-nex-silver hover:border-white/30 font-mono text-[0.65rem] tracking-[0.22em] uppercase transition-all duration-200"
          >
            <Maximize2 className="w-3.5 h-3.5" /> Expand to Workbench
          </button>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={closeAll}
              data-testid="nds-quick-edit-cancel"
              className="px-3 py-2 border border-white/10 text-nex-chrome hover:text-nex-silver hover:border-white/30 font-mono text-[0.65rem] tracking-[0.22em] uppercase transition-all duration-200"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={onSave}
              disabled={saving}
              data-testid="nds-quick-edit-save"
              className="inline-flex items-center gap-2 px-4 py-2 bg-nex-gold text-nex-navy font-mono text-[0.65rem] tracking-[0.22em] uppercase hover:bg-nex-goldbright disabled:opacity-60 transition-all duration-200"
            >
              <Save className="w-3.5 h-3.5" /> {saving ? "Saving…" : "Save Changes"}
            </button>
          </div>
        </div>
      </div>
    </>
  );
}
