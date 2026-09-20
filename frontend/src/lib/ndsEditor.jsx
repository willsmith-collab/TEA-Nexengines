/**
 * NdsEditorProvider — Two-Tier Editing Architecture for the NDS-1 sandbox.
 *
 * Layer 1: Quick-Edit Modal (draggable) — click a KPI / Step / Capability while
 *          Edit Mode is on. Inline fields for the primary attributes; Save
 *          persists straight back into the master schema doc.
 * Layer 2: Workbench Overlay — full-screen 40/60 split for structural config
 *          on the left and a rich note + audit log on the right.
 *
 * Persistence:
 *   - Master schema lives in Mongo (`nex_os_schema`) and is edited via
 *     PUT /api/admin/nex-os/schema.
 *   - Every save also writes an audit entry (who/when/what) into the item's
 *     `audit` array so operators can see the change history in the Workbench.
 *   - A local snapshot is cached to localStorage (`nex_os_schema_cache`) for
 *     resilience across page reloads — the provider always trusts the server
 *     response first and falls back to the cache only on network failure.
 */
import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { apiClient } from "@/lib/auth";
import { useNexOs } from "@/lib/nexOs";

const Ctx = createContext(null);

const STORAGE = {
  editMode:      "nex_os_edit_mode",
  modalPos:      "nex_os_modal_pos",
  schemaCache:   "nex_os_schema_cache",
};

const read = (k, fallback = null) => {
  try { return localStorage.getItem(k); } catch { return fallback; }
};
const write = (k, v) => { try { localStorage.setItem(k, v); } catch {} };

// ────────────────────────────────────────────────────────────
// Schema mutation helpers — locate & patch an item by (kind, id)
// ────────────────────────────────────────────────────────────
const cloneSchema = (s) => JSON.parse(JSON.stringify(s));

const findVerticalIdx = (schema, verticalId) =>
  (schema.verticals || []).findIndex((v) => v.id === verticalId);

const applyPatch = (schema, kind, verticalId, itemId, patch, actorEmail) => {
  const next = cloneSchema(schema);
  const vi = findVerticalIdx(next, verticalId);
  if (vi < 0) return null;

  const audit = (item) => {
    item.audit = Array.isArray(item.audit) ? item.audit : [];
    item.audit.unshift({
      ts:  new Date().toISOString(),
      who: actorEmail || "unknown",
      changes: Object.keys(patch),
    });
    if (item.audit.length > 50) item.audit = item.audit.slice(0, 50);
  };

  if (kind === "kpi") {
    const arr = next.verticals[vi].kpis || [];
    const idx = arr.findIndex((k) => k.id === itemId);
    if (idx < 0) return null;
    Object.assign(arr[idx], patch);
    audit(arr[idx]);
  } else if (kind === "step") {
    const arr = next.verticals[vi].steps || [];
    const idx = arr.findIndex((s) => s.id === itemId);
    if (idx < 0) return null;
    Object.assign(arr[idx], patch);
    audit(arr[idx]);
  } else if (kind === "capability") {
    // Capability edits are TEMPLATE edits — the 20-tile grid is a single
    // universal roadmap. Patch the schema-root template; then mirror to any
    // per-vertical `capabilities` arrays (populated by the backend at read
    // time) so the on-screen state updates instantly without waiting for
    // the next reload.
    const tpl = next.capabilities_template || [];
    const idx = tpl.findIndex((c) => c.id === itemId);
    if (idx < 0) return null;
    Object.assign(tpl[idx], patch);
    audit(tpl[idx]);
    for (const v of next.verticals || []) {
      if (Array.isArray(v.capabilities)) {
        const j = v.capabilities.findIndex((c) => c.id === itemId);
        if (j >= 0) Object.assign(v.capabilities[j], patch);
      }
    }
  } else {
    return null;
  }
  return next;
};

const locateItem = (schema, kind, verticalId, itemId) => {
  if (!schema) return null;
  const v = (schema.verticals || []).find((x) => x.id === verticalId);
  if (!v) return null;
  if (kind === "kpi") return (v.kpis || []).find((k) => k.id === itemId);
  if (kind === "step") return (v.steps || []).find((s) => s.id === itemId);
  if (kind === "capability") {
    const tpl = (schema.capabilities_template || []).find((c) => c.id === itemId);
    if (tpl) return tpl;
    const perV = v.capabilities;
    if (Array.isArray(perV) && perV.length) {
      const hit = perV.find((c) => c.id === itemId);
      if (hit) return hit;
    }
    return null;
  }
  return null;
};

// ────────────────────────────────────────────────────────────
// Provider
// ────────────────────────────────────────────────────────────
export const NdsEditorProvider = ({ children }) => {
  const { schema, reloadSchema, reloadLive, vertical, mode } = useNexOs();
  const [editMode, setEditModeRaw] = useState(() => read(STORAGE.editMode) === "true");
  const [openQuick, setOpenQuick] = useState(null);       // {kind, verticalId, itemId}
  const [openWorkbench, setOpenWorkbench] = useState(null);
  const [openAction, setOpenAction] = useState(null);     // {kind, title, description, href, item}
  const [saving, setSaving] = useState(false);
  const meRef = useRef(null);

  useEffect(() => {
    // Best-effort read of the logged-in user's email for audit trails.
    try {
      const u = JSON.parse(localStorage.getItem("nex_user") || "null");
      if (u?.email) meRef.current = u.email;
    } catch {}
  }, []);

  const setEditMode = useCallback((v) => {
    setEditModeRaw(v);
    write(STORAGE.editMode, v ? "true" : "false");
    if (!v) { setOpenQuick(null); setOpenWorkbench(null); }
  }, []);

  const openQuickEdit = useCallback((target) => {
    if (!target) return;
    setOpenQuick(target);
  }, []);

  const openInWorkbench = useCallback((target) => {
    setOpenQuick(null);
    setOpenWorkbench(target);
  }, []);

  const fireAction = useCallback((cfg) => {
    // cfg = { kind, title, description?, href? }
    if (!cfg?.kind) return;
    setOpenQuick(null);
    setOpenWorkbench(null);
    setOpenAction(cfg);
  }, []);
  const closeAction = useCallback(() => setOpenAction(null), []);

  const closeAll = useCallback(() => {
    setOpenQuick(null);
    setOpenWorkbench(null);
    setOpenAction(null);
  }, []);

  /**
   * Save an item patch into the master schema. Optimistic — mutates the
   * in-memory clone, PUTs the whole schema, then reloads to sync context.
   */
  const saveItemPatch = useCallback(async ({ kind, verticalId, itemId, patch }) => {
    if (!schema) return false;
    const next = applyPatch(schema, kind, verticalId, itemId, patch, meRef.current);
    if (!next) {
      toast.error("Could not locate item to update");
      return false;
    }
    setSaving(true);
    try {
      write(STORAGE.schemaCache, JSON.stringify(next));
      await apiClient.put("/admin/nex-os/schema", { schema: next });
      await reloadSchema();
      await reloadLive(vertical, mode);
      toast.success("Saved");
      return true;
    } catch (e) {
      toast.error(e?.response?.data?.detail || "Save failed");
      return false;
    } finally { setSaving(false); }
  }, [schema, reloadSchema, reloadLive, vertical, mode]);

  /** Look up the current live copy of the item currently being edited. */
  const openItem = useMemo(() => {
    const target = openQuick || openWorkbench;
    if (!target || !schema) return null;
    const item = locateItem(schema, target.kind, target.verticalId, target.itemId);
    return item ? { ...target, item } : null;
  }, [openQuick, openWorkbench, schema]);

  const value = useMemo(() => ({
    editMode, setEditMode,
    openQuick, openWorkbench, openItem,
    openQuickEdit, openInWorkbench, closeAll,
    saveItemPatch, saving,
    openAction, fireAction, closeAction,
  }), [editMode, openQuick, openWorkbench, openItem, openQuickEdit, openInWorkbench, closeAll, saveItemPatch, saving, setEditMode, openAction, fireAction, closeAction]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
};

export const useNdsEditor = () => {
  const v = useContext(Ctx);
  if (!v) throw new Error("useNdsEditor must be used inside <NdsEditorProvider>");
  return v;
};

/** Field schema per item kind — drives which inputs render in the modal. */
export const FIELD_SCHEMAS = {
  kpi: [
    { key: "label",  label: "Label",          type: "text" },
    { key: "value",  label: "Live Value",     type: "number" },
    { key: "format", label: "Format",         type: "select", options: ["currency", "int", "percent"] },
    { key: "icon",   label: "Icon",           type: "select", options: ["dollar", "briefcase", "users", "receipt"] },
    { key: "notes",  label: "Notes",          type: "textarea" },
  ],
  step: [
    { key: "title",        label: "Title",         type: "text" },
    { key: "status_badge", label: "Status Badge",  type: "text" },
    { key: "score",        label: "Score",         type: "number" },
    { key: "coaching",     label: "Coaching Text", type: "textarea" },
    { key: "notes",        label: "Notes",         type: "textarea" },
  ],
  capability: [
    { key: "label",  label: "Label",       type: "text" },
    { key: "status", label: "Status Text", type: "text" },
    { key: "tone",   label: "Tone",        type: "select", options: ["live", "wip", "queued", "dim"] },
    { key: "href",   label: "Deep Link",   type: "text" },
    { key: "notes",  label: "Notes",       type: "textarea" },
  ],
};

/**
 * useSingleOrDoubleClick — resolves single-vs-double click on any editable
 * tile. Single-click waits ~220ms to make sure a dblclick isn't coming;
 * dblclick cancels the pending single-click.
 *
 * Returns { onClick, onDoubleClick } to spread onto the element.
 */
export const useSingleOrDoubleClick = ({ onSingle, onDouble, enabled = true, delay = 220 }) => {
  const timerRef = React.useRef(null);
  const clear = () => {
    if (timerRef.current) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  };
  React.useEffect(() => clear, []);
  if (!enabled) return {};
  return {
    onClick: (e) => {
      e.preventDefault?.();
      e.stopPropagation?.();
      if (timerRef.current) return;
      timerRef.current = setTimeout(() => {
        timerRef.current = null;
        onSingle?.(e);
      }, delay);
    },
    onDoubleClick: (e) => {
      e.preventDefault?.();
      e.stopPropagation?.();
      clear();
      onDouble?.(e);
    },
  };
};
