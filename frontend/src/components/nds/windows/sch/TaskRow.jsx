import React, { useState } from "react";
import { CalendarArrowUp, Check, Pencil, Trash2, XCircle } from "lucide-react";
import { toast } from "sonner";
import { schErr } from "@/lib/schApi";

const fmtD = (d) => new Date(`${d}T12:00:00`).toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
const tomorrow = (d) => { const x = new Date(`${d}T12:00:00`); x.setDate(x.getDate() + 1); return x.toISOString().slice(0, 10); };

/** One day task: tick to complete, move to another day, mark missed (staff), edit/delete (staff). `base` = "/tasks" or "/portal/partner/tasks". */
export default function TaskRow({ task: t, api, base, names = {}, manage = false, compact = false, onChanged, onEdit, today }) {
  const [moving, setMoving] = useState(false);
  const [to, setTo] = useState(() => (t.date < today ? today : tomorrow(t.date)));
  const act = async (path, body, msg) => {
    try { await api.post(`${base}/${t.id}/${path}`, body); toast.success(msg); setMoving(false); onChanged(); } catch (e) { toast.error(schErr(e)); }
  };
  const remove = async () => {
    if (!window.confirm(`Delete task "${t.title}"?`)) return;
    try { await api.del(`${base}/${t.id}`); toast.success("Task deleted"); onChanged(); } catch (e) { toast.error(schErr(e)); }
  };
  const done = t.status === "done";
  const who = [...(t.staff_ids || []), ...(t.partner_ids || [])].map((i) => names[i]).filter(Boolean).join(", ");
  return (
    <div data-testid={`sch-task-${t.id}`} className={`group border-l-2 px-2 py-1.5 bg-white/[0.03] ${done ? "border-emerald-500/70 opacity-70" : t.status === "missed" ? "border-red-500/70" : t.overdue ? "border-amber-400" : "border-nex-gold/60"}`}>
      <div className="flex items-start gap-2">
        <button type="button" aria-label={done ? "Mark not done" : "Mark done"} data-testid={`sch-task-check-${t.id}`}
          onClick={() => act(done ? "reopen" : "done", done ? undefined : {}, done ? "Task reopened" : "Task done")}
          className={`mt-0.5 h-4 w-4 shrink-0 grid place-items-center border transition-colors ${done ? "bg-emerald-500 border-emerald-500 text-black" : "border-white/40 hover:border-nex-gold"}`}>
          {done && <Check className="h-3 w-3" />}
        </button>
        <div className="min-w-0 flex-1">
          <div className={`text-xs text-white ${compact ? "truncate" : ""} ${done ? "line-through" : ""}`}>{t.title}</div>
          {!compact && (
            <div className="flex flex-wrap gap-x-2 text-[10px] font-mono text-nex-muted">
              {t.overdue && <span data-testid={`sch-task-overdue-${t.id}`} className="text-amber-300">OVERDUE · {fmtD(t.date)}</span>}
              {t.status === "missed" && <span className="text-red-300">MISSED{t.status_note ? ` · ${t.status_note}` : ""}</span>}
              {t.moves > 0 && <span>moved {t.moves}×</span>}
              {who && <span className="truncate">{who}</span>}
              {t.notes && <span className="truncate text-white/50">{t.notes}</span>}
            </div>
          )}
        </div>
        {!compact && !done && (
          <div className="flex items-center gap-0.5 shrink-0">
            <button type="button" title="Move to another day" data-testid={`sch-task-move-${t.id}`} onClick={() => setMoving((m) => !m)} className="p-1 text-nex-muted hover:text-nex-gold"><CalendarArrowUp className="h-3.5 w-3.5" /></button>
            {manage && t.status !== "missed" && <button type="button" title="Mark missed" data-testid={`sch-task-missed-${t.id}`} onClick={() => { const note = window.prompt("Why was it missed? (optional)"); if (note !== null) act("missed", { note }, "Marked missed"); }} className="p-1 text-nex-muted hover:text-red-300"><XCircle className="h-3.5 w-3.5" /></button>}
            {manage && <button type="button" title="Edit" data-testid={`sch-task-edit-${t.id}`} onClick={() => onEdit?.(t)} className="p-1 text-nex-muted hover:text-white"><Pencil className="h-3.5 w-3.5" /></button>}
            {manage && <button type="button" title="Delete" data-testid={`sch-task-delete-${t.id}`} onClick={remove} className="p-1 text-nex-muted hover:text-red-300"><Trash2 className="h-3.5 w-3.5" /></button>}
          </div>
        )}
      </div>
      {moving && (
        <div className="flex flex-wrap items-center gap-2 mt-1.5 pl-6">
          <input type="date" data-testid={`sch-task-move-date-${t.id}`} value={to} onChange={(e) => setTo(e.target.value)} className="[color-scheme:dark] bg-black/40 border border-white/10 text-xs text-white px-2 py-1" />
          <button type="button" data-testid={`sch-task-move-save-${t.id}`} onClick={() => act("move", { date: to }, `Moved to ${fmtD(to)}`)} className="px-2 py-1 font-mono text-[10px] uppercase tracking-[0.15em] border border-nex-gold/50 text-nex-gold hover:bg-nex-gold/10">Move</button>
          {t.date !== today && <button type="button" data-testid={`sch-task-move-today-${t.id}`} onClick={() => act("move", { date: today }, "Moved to today")} className="px-2 py-1 font-mono text-[10px] uppercase tracking-[0.15em] text-nex-muted hover:text-white">Today</button>}
        </div>
      )}
    </div>
  );
}
