import React, { useEffect } from "react";
import { useFloatingWindows } from "@/lib/floatingWindows";
import { schApi } from "@/lib/schApi";
import { ErrorBox, Loading, useLoad } from "@/components/nds/windows/finance/parts";
import EventForm from "@/components/nds/windows/sch/EventForm";
import EventDetail from "@/components/nds/windows/sch/EventDetail";
import TaskForm from "@/components/nds/windows/sch/TaskForm";

/** Scheduler pop-ups as their own windows. Saves broadcast "sch:changed" so any open calendar / resident widget reloads. */
export const schChanged = () => window.dispatchEvent(new CustomEvent("sch:changed"));

export function useSchChanged(cb) {
  useEffect(() => {
    window.addEventListener("sch:changed", cb);
    return () => window.removeEventListener("sch:changed", cb);
  }, [cb]);
}

function withMeta(Inner) {
  return function SchWindow({ win }) {
    const [meta, reload] = useLoad(() => schApi.get("/meta"), []);
    if (meta.loading && !meta.data) return <Loading testid="sch-window-loading" />;
    if (meta.error) return <ErrorBox testid="sch-window-error" error={meta.error} onRetry={reload} />;
    return <Inner win={win} meta={meta.data} />;
  };
}

export const openEventForm = (openWindow, { rec, startAt } = {}) =>
  openWindow("sch_event_form", { title: rec ? `Edit · ${rec.title}` : "New event", rec, startAt: startAt ? new Date(startAt).toISOString() : null });

export const openEventDetail = (openWindow, ev) => openWindow("sch_event_detail", { title: ev.title || "Event", id: ev.id });

export const openTaskForm = (openWindow, { task, date } = {}) => openWindow("sch_task_form", { title: task ? `Edit task · ${task.title}` : "New task", task, date });

export const SchEventFormWindow = withMeta(({ win, meta }) => {
  const { closeWindow } = useFloatingWindows();
  const { rec, startAt } = win.payload || {};
  const done = () => { schChanged(); closeWindow(win.id); };
  return <EventForm meta={meta} rec={rec} startAt={startAt ? new Date(startAt) : null} onClose={() => closeWindow(win.id)} onSaved={done} />;
});

export const SchEventDetailWindow = withMeta(({ win, meta }) => {
  const { closeWindow, openWindow } = useFloatingWindows();
  return (
    <div className="flex h-full [&>aside]:!w-full [&>aside]:!border-l-0">
      <EventDetail id={win.payload?.id} meta={meta} onClose={() => closeWindow(win.id)} onChanged={schChanged}
        onEdit={(e) => { closeWindow(win.id); openEventForm(openWindow, { rec: e }); }} />
    </div>
  );
});

export const SchTaskFormWindow = withMeta(({ win, meta }) => {
  const { closeWindow } = useFloatingWindows();
  const { task, date } = win.payload || {};
  return <TaskForm meta={meta} task={task} date={date} onClose={() => closeWindow(win.id)} onSaved={() => { schChanged(); closeWindow(win.id); }} />;
});
