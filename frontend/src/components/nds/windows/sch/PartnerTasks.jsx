import React, { useEffect, useState } from "react";
import { format } from "date-fns";
import { ListTodo } from "lucide-react";
import { partnerSchApi } from "@/lib/schApi";
import TaskRow from "@/components/nds/windows/sch/TaskRow";

const ymd = (d) => format(d, "yyyy-MM-dd");

/** Partner portal: my day tasks for the next 14 days plus anything overdue — tick off or move to another day. */
export default function PartnerTasks() {
  const [d, setD] = useState(null);
  const load = () => {
    const s = new Date(); const e = new Date(); e.setDate(e.getDate() + 14);
    partnerSchApi.get("/portal/partner/tasks", { start: ymd(s), end: ymd(e) }).then(setD).catch(() => setD({ tasks: [], overdue: [], today: ymd(new Date()) }));
  };
  useEffect(() => { load(); }, []);
  if (!d) return null;
  const all = [...d.overdue, ...d.tasks];
  const byDay = all.reduce((m, t) => ({ ...m, [t.overdue ? "Overdue" : t.date]: [...(m[t.overdue ? "Overdue" : t.date] || []), t] }), {});
  return (
    <section data-testid="portal-tasks" className="rounded-sm border border-white/10 bg-white/[0.02] p-4 space-y-3">
      <div className="flex items-center gap-2 font-mono text-[10px] tracking-[0.2em] uppercase text-[#d4a017]"><ListTodo className="h-3.5 w-3.5" /> My tasks · {all.filter((t) => t.status === "open").length} open</div>
      {!all.length && <p data-testid="portal-tasks-empty" className="text-xs text-white/40">No tasks assigned to you for the next two weeks.</p>}
      {Object.entries(byDay).map(([k, list]) => (
        <div key={k} className="space-y-1">
          <div className={`text-[11px] font-mono uppercase tracking-[0.15em] ${k === "Overdue" ? "text-amber-300" : "text-white/50"}`}>
            {k === "Overdue" ? "Overdue" : k === d.today ? "Today" : new Date(`${k}T12:00:00`).toLocaleDateString([], { weekday: "long", month: "short", day: "numeric" })}
          </div>
          {list.map((t) => <TaskRow key={t.id} task={t} api={partnerSchApi} base="/portal/partner/tasks" today={d.today} onChanged={load} />)}
        </div>
      ))}
    </section>
  );
}
