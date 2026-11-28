import React, { useCallback, useState } from "react";
import { addDays, addMonths, addWeeks, format } from "date-fns";
import { CalendarDays, ChevronLeft, ChevronRight, ListTodo, Plus, SlidersHorizontal } from "lucide-react";
import { schApi, schPref } from "@/lib/schApi";
import { ErrorBox, Loading, btnGold, useLoad } from "@/components/nds/windows/finance/parts";
import { EventPill, Legend } from "@/components/nds/windows/sch/parts";
import MonthView, { monthRange } from "@/components/nds/windows/sch/MonthView";
import TimeGridView, { dayRange, weekRange } from "@/components/nds/windows/sch/TimeGridView";
import Filters, { ScheduleFields, TypeChecklist } from "@/components/nds/windows/sch/Filters";
import { CardDeck, CardsBack, useCardTabs } from "@/components/nds/TabCards";
import { Briefcase, Building2, CalendarRange, Sparkles, User2, Users, UserSearch } from "lucide-react";
import TasksBar from "@/components/nds/windows/sch/TasksBar";
import { openComm, openEventDetail, openEventForm, openTaskForm, useSchChanged } from "@/components/nds/windows/sch/SchWindows";
import { MessagesSquare } from "lucide-react";
import { useFloatingWindows } from "@/lib/floatingWindows";
import { useAuth } from "@/lib/auth";
import ResidentGrid from "@/components/nds/windows/sch/ResidentGrid";
import AvailabilityCard from "@/components/nds/windows/sch/avail/AvailabilityCard";
import { Grid3x3 } from "lucide-react";

const RANGE = { month: monthRange, week: weekRange, day: dayRange, grid: weekRange };
const STEP = { month: addMonths, week: addWeeks, day: addDays, grid: addWeeks };
const SEL_KEY = (me) => `tea_sch_residents_${me}`;
const loadSel = (me) => { try { return JSON.parse(sessionStorage.getItem(SEL_KEY(me)) || "[]"); } catch { return []; } };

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

/** Scheduler calendar. With residentId: locked to that resident (no filters, no cards, no tasks). */
export default function SchCalendarContent({ residentId }) {
  const [view, setViewState] = useState(() => { const v = schPref.get("view", "month"); return residentId && v === "grid" ? "month" : v; });
  const setView = (v) => { schPref.set("view", v); setViewState(v); };
  const [anchor, setAnchor] = useState(new Date());
  const me = useAuth().user?.id;
  const locked = !!residentId;
  const [filters, setFiltersState] = useState(() => {
    if (locked) return { staff_ids: [], resident_ids: [residentId] };
    const { staff_id, resident_id, staff_ids, resident_ids, ...rest } = schPref.get("filters", {}); // eslint-disable-line no-unused-vars
    const sel = loadSel(me);
    return { ...rest, staff_ids: me ? [me] : [], resident_ids: sel };  // my own schedule is always on when the calendar opens
  });
  const setFilters = (v) => { // eslint-disable-next-line no-unused-vars
    const { staff_ids, resident_ids, ...rest } = v;
    if (!locked) { schPref.set("filters", rest); sessionStorage.setItem(SEL_KEY(me), JSON.stringify(resident_ids || [])); }
    setFiltersState(v);
  };
  const [gridDay, setGridDay] = useState(false);
  const clearFilters = () => setFilters({ staff_ids: [me], resident_ids: [] });
  const [showFilters, setShowFilters] = useState(true);
  const [avail, setAvail] = useState(false);
  const ct0 = useCardTabs("calendar");
  const ct = locked ? { ...ct0, compact: false, deck: false, tab: "calendar" } : ct0;
  const { openWindow } = useFloatingWindows();
  const q = query(view, anchor, filters, me);
  const [meta, reloadMeta] = useLoad(() => schApi.get("/meta"), []);
  const [evs, reload] = useLoad(() => schApi.get("/events", q), [JSON.stringify(q)]);
  const [lo, hi] = RANGE[view](anchor);
  const tq = { start: format(lo, "yyyy-MM-dd"), end: format(addDays(hi, -1), "yyyy-MM-dd"), ...(q.staff_id || me ? { staff_id: q.staff_id || me } : {}) };
  const [tasks, reloadTasks] = useLoad(() => schApi.get("/tasks", tq), [JSON.stringify(tq)]);
  const { event_type, ...wq } = query("week", new Date(), filters, me); // eslint-disable-line no-unused-vars
  const [week, reloadWeek] = useLoad(() => (ct.compact ? schApi.get("/events", wq) : Promise.resolve(null)), [ct.compact, JSON.stringify(wq)]);
  const [unread, reloadUnread] = useLoad(() => (locked ? Promise.resolve(null) : schApi.get("/comm/unread")), [locked]);
  useSchChanged(useCallback(() => { reload(); reloadTasks(); reloadMeta(); reloadWeek(); reloadUnread(); }, [reload, reloadTasks, reloadMeta, reloadWeek, reloadUnread]));
  const newEvent = (startAt) => openEventForm(openWindow, { residentIds: locked ? [residentId] : undefined, startAt: startAt || (view === "day" ? new Date(new Date(anchor).setHours(9, 0, 0, 0)) : null) });
  const showEvent = (e) => (e.busy ? null : e.comm_card_id ? openComm(openWindow, e.comm_card_id) : openEventDetail(openWindow, e));
  const nUnread = unread.data?.unread || 0;
  if (meta.loading && !meta.data) return <Loading testid="sch-loading" />;
  if (meta.error) return <ErrorBox testid="sch-error" error={meta.error} onRetry={reloadMeta} />;
  const events = evs.data?.events || [];
  const title = view === "month" ? format(anchor, "MMMM yyyy") : view === "grid" && gridDay ? format(anchor, "EEEE, MMM d, yyyy") : view === "grid" ? `Week of ${format(addDays(anchor, -((anchor.getDay() + 6) % 7)), "MMM d, yyyy")}` : view === "week" ? `Week of ${format(weekRange(anchor)[0], "MMM d, yyyy")}` : format(anchor, "EEEE, MMM d, yyyy");
  const names = Object.fromEntries([...meta.data.staff, ...meta.data.partners].map((p) => [p.id, p.name]));
  if (ct.compact && (ct.deck || ct.tab !== "calendar")) {
    const wk = week.data?.events || [];
    const picked = (filters.types || []);
    const today = format(new Date(), "yyyy-MM-dd");
    const ICON = { mandatory_individual: User2, mandatory_group: Users, work: Briefcase, pillar: Sparkles, public_partner: Building2 };
    const TONE = { mandatory_individual: "people", mandatory_group: "comms", work: "ops", pillar: "data", public_partner: "content" };
    const who = [...(filters.staff_ids || []).map((id) => (id === me ? "Me" : names[id])), ...(filters.resident_ids || []).map((id) => meta.data.residents.find((r) => r.id === id)?.name)].filter(Boolean);
    const cards = [
      ...Object.entries(meta.data.categories).map(([ck, cl]) => {
        const all = Object.entries(meta.data.event_types).filter(([, t]) => t.category === ck).map(([k]) => k);
        const on = all.filter((k) => picked.includes(k)).length;
        return { id: ck, label: cl, icon: ICON[ck], tone: TONE[ck], desc: on ? `${on} of ${all.length} types shown on the calendar` : `All ${all.length} types · tap to choose which to show`,
          stat: week.data ? wk.filter((e) => e.category === ck).length : week.error ? "—" : "…", note: "this week" };
      }),
      { id: "schedule", label: "My schedule", icon: UserSearch, tone: "system", desc: "Add staff or residents, pick a location and a date range", stat: who.length ? who.length : "Me", note: who.join(", ") || "just my schedule" },
      { id: "calendar_open", label: "My calendar", icon: CalendarRange, tone: "financial", desc: "Day, week and month views with New event and New task",
        stat: week.data ? wk.filter((e) => e.start_time && format(new Date(e.start_time), "yyyy-MM-dd") === today).length : "…", note: `today · ${wk.length} this week` },
      { id: "communications", label: "Communications", icon: MessagesSquare, tone: "comms", desc: "Project cards · team thread · action items on the calendar", stat: nUnread, note: "unread messages" },
      { id: "availability", label: "Availability", icon: Grid3x3, tone: "people", desc: "Who's free at a glance · tap a green slot to quick-book", stat: "Day · Week · Month", note: "staff and residents" },
    ];
    const cur = cards.find((c) => c.id === ct.tab);
    return (
      <div ref={ct.ref} data-testid="sch-calendar" className="p-5 space-y-3 text-xs">
        {week.error && <ErrorBox testid="sch-cards-error" error={week.error} onRetry={reloadWeek} />}
        {ct.deck ? <CardDeck testid="sch-cards" items={cards} onOpen={(id) => (id === "communications" ? openComm(openWindow) : ct.open(id === "calendar_open" ? "calendar" : id))} />
          : <>
            <CardsBack testid="sch-cards-back" label={cur?.label} onClick={ct.close} />
            {ct.tab === "availability" ? <AvailabilityCard /> : ct.tab === "schedule" ? <div data-testid="sch-cards-schedule" className="space-y-3"><ScheduleFields meta={meta.data} value={filters} onChange={setFilters} me={me} />
              <button type="button" onClick={clearFilters} data-testid="sch-filters-clear" className="text-nex-gold text-[10px] font-mono uppercase tracking-[0.18em]">Reset to just me</button></div>
              : <div data-testid={`sch-cards-types-${ct.tab}`} className="divide-y divide-white/5"><TypeChecklist big meta={meta.data} category={ct.tab} value={filters} onChange={setFilters} /></div>}
            <button type="button" onClick={() => ct.open("calendar")} data-testid="sch-cards-view-calendar" className={`${btnGold} w-full py-2.5 mt-2`}>View my calendar</button>
          </>}
      </div>
    );
  }
  return (
    <div data-testid="sch-calendar" className="flex flex-col h-full min-h-0">
      {ct.compact && <div className="px-4 pt-3"><CardsBack testid="sch-cards-back" className="" label="My calendar" onClick={ct.close} /></div>}
      <div className="px-4 py-2.5 border-b border-white/10 flex flex-wrap items-center gap-2">
        <CalendarDays className="h-4 w-4 text-nex-gold" />
        {!ct.compact && !locked && <button type="button" onClick={() => setShowFilters((v) => !v)} data-testid="sch-toggle-filters" className="p-1.5 text-nex-muted hover:text-nex-gold"><SlidersHorizontal className="h-4 w-4" /></button>}
        <button type="button" onClick={() => setAnchor(new Date())} data-testid="sch-today" className={btnGold}>Today</button>
        <button type="button" onClick={() => setAnchor((a) => (view === "grid" && gridDay ? addDays : STEP[view])(a, -1))} data-testid="sch-prev" className="p-1 text-nex-silver"><ChevronLeft className="h-4 w-4" /></button>
        <button type="button" onClick={() => setAnchor((a) => (view === "grid" && gridDay ? addDays : STEP[view])(a, 1))} data-testid="sch-next" className="p-1 text-nex-silver"><ChevronRight className="h-4 w-4" /></button>
        <h3 data-testid="sch-title" className="text-sm font-semibold text-white mr-2">{title}</h3>
        <div className="inline-flex border border-white/10 rounded-sm overflow-hidden">
          {[...["month", "week", "day"], ...(locked ? [] : ["grid"])].map((v) => (
            <button key={v} type="button" onClick={() => setView(v)} data-testid={`sch-view-${v}`} aria-pressed={view === v}
              className={`px-2.5 py-1 font-mono text-[10px] uppercase tracking-[0.15em] ${view === v ? "bg-nex-gold text-black" : "text-nex-muted hover:text-white"}`}>{v}</button>
          ))}
        </div>
        {view === "grid" && (
          <div className="inline-flex border border-white/10 rounded-sm overflow-hidden" data-testid="sch-grid-mode">
            {[[false, "Week"], [true, "Day"]].map(([dm, l]) => (
              <button key={l} type="button" onClick={() => setGridDay(dm)} aria-pressed={gridDay === dm} data-testid={`sch-grid-mode-${l.toLowerCase()}`}
                className={`px-2 py-1 font-mono text-[10px] uppercase tracking-[0.15em] ${gridDay === dm ? "bg-white/10 text-white" : "text-nex-muted hover:text-white"}`}>{l}</button>
            ))}
          </div>
        )}
        {!locked && !ct.compact && <button type="button" onClick={() => setAvail((v) => !v)} aria-pressed={avail} data-testid="sch-availability-toggle"
          className={`inline-flex items-center gap-1 px-2.5 py-1 font-mono text-[10px] uppercase tracking-[0.15em] border ${avail ? "bg-nex-gold text-black border-nex-gold" : "border-white/10 text-nex-muted hover:text-white"}`}><Grid3x3 className="h-3 w-3" /> Availability</button>}
        <span data-testid="sch-count" className={`text-xs text-nex-muted ${view === "grid" ? "hidden" : ""}`}>{evs.loading ? "Loading…" : `${events.length} event${events.length === 1 ? "" : "s"}`}</span>
        {!locked && <button type="button" onClick={() => openComm(openWindow)} data-testid="sch-open-comm" className="ml-auto inline-flex items-center gap-1 px-2.5 py-1 font-mono text-[10px] uppercase tracking-[0.15em] border border-white/10 text-nex-muted hover:text-white">
          <MessagesSquare className="h-3 w-3" /> Communications{nUnread > 0 && <span data-testid="sch-comm-unread" className="ml-1 px-1.5 rounded-full bg-nex-gold text-black">{nUnread}</span>}</button>}
        {!locked && <button type="button" onClick={() => openTaskForm(openWindow, { date: format(view === "month" ? new Date() : anchor, "yyyy-MM-dd") })} data-testid="sch-new-task" className={`${btnGold} inline-flex items-center gap-1`}><ListTodo className="h-3 w-3" /> New task</button>}
        <button type="button" onClick={() => newEvent()} data-testid="sch-new" className={`${btnGold} ${locked ? "ml-auto" : ""} inline-flex items-center gap-1`}><Plus className="h-3 w-3" /> New event</button>
      </div>
      <div className="px-4 py-1.5 border-b border-white/10"><Legend meta={meta.data} /></div>
      {avail && !ct.compact ? <div className="flex-1 min-h-0 overflow-auto p-4"><AvailabilityCard /></div> : (
      <div className="flex flex-1 min-h-0 flex-col md:flex-row">
        {showFilters && !ct.compact && !locked && <Filters meta={meta.data} value={filters} onChange={setFilters} me={me} onClear={clearFilters}
          summary={{ range: { start: lo.toISOString(), end: hi.toISOString() }, label: view === "month" ? "this month" : view === "day" ? "this day" : "this week" }} />}
        <div className="flex-1 min-w-0 flex flex-col min-h-0 overflow-auto">
          {!locked && <TasksBar view={view} anchor={anchor} data={tasks.data} names={names} onChanged={reloadTasks} onAdd={(d) => openTaskForm(openWindow, { date: d })} onEdit={(t) => openTaskForm(openWindow, { task: t })} />}
          {evs.error ? <ErrorBox testid="sch-events-error" error={evs.error} onRetry={reload} />
            : view === "grid" ? <ResidentGrid anchor={anchor} dayMode={gridDay} residentIds={filters.resident_ids || []} onBook={(ids, startAt) => openEventForm(openWindow, { residentIds: ids, startAt })} />
            : view === "month" ? <MonthView anchor={anchor} events={events} tasks={locked ? null : tasks.data} onOpen={showEvent} onPickDay={(d) => { setAnchor(d); setView("day"); }} />
            : <>{events.some((e) => e.all_day) && <div data-testid="sch-allday-strip" className="px-3 py-1.5 border-b border-white/10 flex flex-wrap gap-1.5"><span className="font-mono text-[9px] uppercase text-nex-muted self-center">Due</span>{events.filter((e) => e.all_day).map((e) => <div key={e.id} className="w-auto max-w-[220px]"><EventPill ev={{ ...e, title: `${format(new Date(e.start_time), "EEE")} · ${e.title}` }} onOpen={showEvent} /></div>)}</div>}
              <TimeGridView anchor={anchor} days={view === "week" ? 7 : 1} events={events.filter((e) => !e.all_day)} onOpen={showEvent} onSlot={newEvent} /></>}
        </div>
      </div>)}
    </div>
  );
}
