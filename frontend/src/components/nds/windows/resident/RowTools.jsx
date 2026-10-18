import React, { useState } from "react";
import { toast } from "sonner";
import { Archive, ArchiveRestore, Pencil, Trash2 } from "lucide-react";
import { finApi } from "@/lib/financeApi";

const FIELDS = {
  ledger: [["amount", "Amount", "number"], ["description", "Description", "text"], ["direction", "Direction", "select"]],
  savings: [["amount", "Amount", "number"], ["reason", "Reason", "text"]],
  expense: [["amount", "Amount", "number"], ["category", "Category", "text"], ["spent_on", "Date", "date"], ["note", "Note", "text"]],
};
const btn = "inline-flex items-center gap-1 px-1.5 py-0.5 border rounded-sm font-mono text-[9px] tracking-[0.14em] uppercase transition-colors";
const input = "bg-black/30 border border-white/15 px-2 py-1 text-xs text-nex-silver";

function EditForm({ kind, row, onDone, onCancel }) {
  const [f, setF] = useState(() => Object.fromEntries(FIELDS[kind].map(([k]) => [k, row[k] ?? ""])));
  const save = async () => {
    const body = Object.fromEntries(Object.entries(f).filter(([k, v]) => v !== "" && v !== (row[k] ?? "")).map(([k, v]) => [k, k === "amount" ? Number(v) : v]));
    if (!Object.keys(body).length) return onCancel();
    try { await finApi.patch(`/rows/${kind}/${row.id}`, body); toast.success("Line updated"); onDone(); } catch (e) { toast.error(e?.response?.data?.detail || "Couldn't save"); }
    return null;
  };
  return (
    <div data-testid={`row-edit-${row.id}`} className="flex flex-wrap items-end gap-2 py-2">
      {FIELDS[kind].map(([k, l, t]) => (
        <label key={k} className="flex flex-col gap-0.5 text-[10px] text-nex-muted">{l}
          {t === "select" ? <select value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} data-testid={`row-edit-${k}`} className={input}><option value="credit">credit (+)</option><option value="debit">debit (−)</option></select>
            : <input type={t} step="0.01" value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} data-testid={`row-edit-${k}`} className={`${input} ${t === "text" ? "w-56" : "w-28"}`} />}
        </label>
      ))}
      <button type="button" onClick={save} data-testid="row-edit-save" className={`${btn} border-nex-gold/60 text-nex-gold`}>Save</button>
      <button type="button" onClick={onCancel} data-testid="row-edit-cancel" className={`${btn} border-white/15 text-nex-muted`}>Cancel</button>
    </div>
  );
}

/** Super-admin Edit / Archive / Hard delete for one money line on the resident file. */
export function RowTools({ kind, row, onChanged, children }) {
  const [editing, setEditing] = useState(false);
  const run = async (fn, ok) => { try { await fn(); toast.success(ok); onChanged(); } catch (e) { toast.error(e?.response?.data?.detail || "Couldn't do that"); } };
  const archive = () => {
    const reason = window.prompt("Archive this line? It stops counting toward balances. Reason (optional):", "");
    if (reason !== null) run(() => finApi.post(`/rows/${kind}/${row.id}/archive`, { reason }), "Archived · balances updated");
  };
  const remove = () => {
    if (window.prompt("This permanently deletes the line and cannot be undone. Type DELETE to confirm:") === "DELETE") run(() => finApi.del(`/rows/${kind}/${row.id}`, { confirm: "DELETE" }), "Deleted permanently");
  };
  return (
    <div className={row.archived ? "opacity-60" : ""}>
      {children}
      <div className="flex flex-wrap gap-1.5 pb-1.5" data-testid={`row-tools-${row.id}`}>
        {row.archived && <span className="font-mono text-[9px] uppercase tracking-[0.14em] text-amber-300">Archived{row.archive_reason ? ` · ${row.archive_reason}` : ""}</span>}
        {!row.archived && <button type="button" onClick={() => setEditing((e) => !e)} data-testid={`row-edit-btn-${row.id}`} className={`${btn} border-white/15 text-nex-muted hover:text-nex-silver`}><Pencil className="h-3 w-3" /> Edit</button>}
        {row.archived ? <button type="button" onClick={() => run(() => finApi.post(`/rows/${kind}/${row.id}/unarchive`, {}), "Restored · balances updated")} data-testid={`row-unarchive-btn-${row.id}`} className={`${btn} border-emerald-400/50 text-emerald-200`}><ArchiveRestore className="h-3 w-3" /> Unarchive</button>
          : <button type="button" onClick={archive} data-testid={`row-archive-btn-${row.id}`} className={`${btn} border-amber-400/50 text-amber-200`}><Archive className="h-3 w-3" /> Archive</button>}
        <button type="button" onClick={remove} data-testid={`row-delete-btn-${row.id}`} className={`${btn} border-red-400/50 text-red-300`}><Trash2 className="h-3 w-3" /> Delete</button>
      </div>
      {editing && <EditForm kind={kind} row={row} onDone={() => { setEditing(false); onChanged(); }} onCancel={() => setEditing(false)} />}
    </div>
  );
}
