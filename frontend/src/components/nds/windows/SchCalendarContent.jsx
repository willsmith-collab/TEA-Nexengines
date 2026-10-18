import React, { useCallback, useState } from "react";
import { addDays, addMonths, addWeeks, format } from "date-fns";
import { CalendarDays, ChevronLeft, ChevronRight, ListTodo, Plus, SlidersHorizontal } from "lucide-react";
import { schApi, schPref } from "@/lib/schApi";
import { ErrorBox, Loading, btnGold, useLoad } from "@/components/nds/windows/finance/parts";
import { Legend } from "@/components/nds/windows/sch/parts";
import MonthView, { monthRange } from "@/components/nds/windows/sch/MonthView";
import TimeGridView, { dayRange, weekRange } from "@/components/nds/windows/sch/TimeGridView";
import Filters from "@/components/nds/windows/sch/Filters";
import TasksBar from "@/components/nds/windows/sch/TasksBar";
import { openEventDetail, openEventForm, openTaskForm, useSchChanged } from "@/components/nds/windows/sch/SchWindows";
import { useFloatingWindows } from "@/lib/floatingWindows";
import { useAuth } from "@/lib/auth";

const RANGE = { month: monthRange, week: weekRange, day: dayRange };
const STEP = { month: addMonths, week: addWeeks, day: addDays };

function query(view, anchor, f, me) {
  let [s, e] = RANGE[view](anchor);
  if (f.from && new Date(`${f.from}T00:00`) > s) s = new Date(`${f.from}T00:00`);
  if (f.to && new Date(`${f.to}T23:59:59`) < e) e = new Date(`${f.to}T23:59:59`);
  const rids = f.resident_ids || [];
  const sids = (f.staff_ids || []).length || rids.length ? (f.staff_ids || []) : [me];
  return { start: s.toISOString(), end: e.toISOString(), ...(f.types?.length ? { event_type: f.types.join(",") } : {}),
    ...(rids.length ? { resident_id: rids.join(",") } : {}), ...(sids.length ? { staff_id: sids.join(",") } : {}),
    ...(f.location ? { location: f.location } : {}), status: f.show_cancelled ? "active,completed,cancelled" : "active,completed" };
}

export default function SchCalendarContent() {
  const [view, setViewState] = useState(() => schPref.get("view", "month"));
  const setView = (v) => { schPref.set("view", v); setViewState(v); };
  const [anchor, setAnchor] = useState(new Date());
  const me = useAuth().user?.id;
  const [filters, setFiltersState] = useState(() => {
    const { staff_id, resident_id, staff_ids, resident_ids, ...rest } = schPref.get("filters", {}); // eslint-disable-line no-unused-vars
    return { ...rest, staff_ids: [me], resident_ids: [] };
  });
  const setFilters = (v) => { const { staff_ids, resident_ids, ...rest } = v; schPref.set("filters", rest); setFiltersState(v); }; // eslint-disable-line no-unused-vars
  const clearFilters = () => setFilters({ staff_ids: [me], resident_ids: [] });
  const [showFilters, setShowFilters] = useState(true);
  const { openWindow } = useFloatingWindows();
  const q = query(view, anchor, filters, me);
  const [meta, reloadMeta] = useLoad(() => schApi.get("/meta"), []);
  const [evs, reload] = useLoad(() => schApi.get("/events", q), [JSON.stringify(q)]);
  const [lo, hi] = RANGE[view](anchor);
  const tq = { start: format(lo, "yyyy-MM-dd"), end: format(addDays(hi, -1), "yyyy-MM-dd"), ...(q.staff_id || me ? { staff_id: q.staff_id || me } : {}) };
  const [tasks, reloadTasks] = useLoad(() => schApi.get("/tasks", tq), [JSON.stringify(tq)]);
  useSchChanged(useCallback(() => { reload(); reloadTasks(); reloadMeta(); }, [reload, reloadTasks, reloadMeta]));
  const newEvent = (startAt) => openEventForm(openWindow, { startAt: startAt || (view === "day" ? new Date(new Date(anchor).setHours(9, 0, 0, 0)) : null) });
  const showEvent = (e) => openEventDetail(openWindow, e);
  if (meta.loading && !meta.data) return <Loading testid="sch-loading" />;
  if (meta.error) return <ErrorBox testid="sch-error" error={meta.error} onRetry={reloadMeta} />;
  const events = evs.data?.events || [];
  const title = view === "month" ? format(anchor, "MMMM yyyy") : view === "week" ? `Week of ${format(weekRange(anchor)[0], "MMM d, yyyy")}` : format(anchor, "EEEE, MMM d, yyyy");
  const names = Object.fromEntries([...meta.data.staff, ...meta.data.partners].map((p) => [p.id, p.name]));
  return (
    <div data-testid="sch-calendar" className="flex flex-col h-full min-h-0">
      <div className="px-4 py-2.5 border-b border-white/10 flex flex-wrap items-center gap-2">
        <CalendarDays className="h-4 w-4 text-nex-gold" />
        <button type="button" onClick={() => setShowFilters((v) => !v)} data-testid="sch-toggle-filters" className="p-1.5 text-nex-muted hover:text-nex-gold"><SlidersHorizontal className="h-4 w-4" /></button>
        <button type="button" onClick={() => setAnchor(new Date())} data-testid="sch-today" className={btnGold}>Today</button>
        <button type="button" onClick={() => setAnchor((a) => STEP[view](a, -1))} data-testid="sch-prev" className="p-1 text-nex-silver"><ChevronLeft className="h-4 w-4" /></button>
        <button type="button" onClick={() => setAnchor((a) => STEP[view](a, 1))} data-testid="sch-next" className="p-1 text-nex-silver"><ChevronRight className="h-4 w-4" /></button>
        <h3 data-testid="sch-title" className="text-sm font-semibold text-white mr-2">{title}</h3>
        <div className="inline-flex border border-white/10 rounded-sm overflow-hidden">
          {["month", "week", "day"].map((v) => (
            <button key={v} type="button" onClick={() => setView(v)} data-testid={`sch-view-${v}`} aria-pressed={view === v}
              className={`px-2.5 py-1 font-mono text-[10px] uppercase tracking-[0.15em] ${view === v ? "bg-nex-gold text-black" : "text-nex-muted hover:text-white"}`}>{v}</button>
          ))}
        </div>
        <span data-testid="sch-count" className="text-xs text-nex-muted">{evs.loading ? "Loading…" : `${events.length} event${events.length === 1 ? "" : "s"}`}</span>
        <button type="button" onClick={() => openTaskForm(openWindow, { date: format(view === "month" ? new Date() : anchor, "yyyy-MM-dd") })} data-testid="sch-new-task" className={`${btnGold} ml-auto inline-flex items-center gap-1`}><ListTodo className="h-3 w-3" /> New task</button>
        <button type="button" onClick={() => newEvent()} data-testid="sch-new" className={`${btnGold} inline-flex items-center gap-1`}><Plus className="h-3 w-3" /> New event</button>
      </div>
      <div className="px-4 py-1.5 border-b border-white/10"><Legend meta={meta.data} /></div>
      <div className="flex flex-1 min-h-0 flex-col md:flex-row">
        {showFilters && <Filters meta={meta.data} value={filters} onChange={setFilters} me={me} onClear={clearFilters} />}
        <div className="flex-1 min-w-0 flex flex-col min-h-0 overflow-auto">
          <TasksBar view={view} anchor={anchor} data={tasks.data} names={names} onChanged={reloadTasks} onAdd={(d) => openTaskForm(openWindow, { date: d })} onEdit={(t) => openTaskForm(openWindow, { task: t })} />
          {evs.error ? <ErrorBox testid="sch-events-error" error={evs.error} onRetry={reload} />
            : view === "month" ? <MonthView anchor={anchor} events={events} tasks={tasks.data} onOpen={showEvent} onPickDay={(d) => { setAnchor(d); setView("day"); }} />
            : <TimeGridView anchor={anchor} days={view === "week" ? 7 : 1} events={events} onOpen={showEvent} onSlot={newEvent} />}
        </div>
      </div>
    </div>
  );
}
