import React, { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { Flag, NotebookPen, Target } from "lucide-react";
import { PortalScreen, Tile } from "@/components/portal/lp/PortalScreen";
import { lpApi, lpErr, day, card, h2, input, btn } from "@/components/portal/lp/lpApi";

const OPEN = ["assigned", "pending_resident_response", "overdue"];

function Homework({ api }) {
  const [d, setD] = useState(null);
  const [notes, setNotes] = useState({});
  const load = useCallback(() => api.get("/portal/resident/homework").then(setD).catch(() => setD({ tasks: [] })), []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { load(); }, [load]);
  const submit = async (id) => {
    try { await api.post(`/portal/resident/homework/${id}/submit`, { reflection_notes: notes[id] || "" }); toast.success("Sent to your case manager"); load(); } catch (e) { toast.error(lpErr(e)); }
  };
  if (!d) return null;
  const open = d.tasks.filter((h) => OPEN.includes(h.status));
  const rest = d.tasks.filter((h) => !OPEN.includes(h.status)).slice(0, 10);
  return (
    <section className={`${card} space-y-3`} data-testid="program-homework">
      <h2 className={h2}>Homework · {open.length} open</h2>
      {open.map((h) => (
        <div key={h.id} className="space-y-2 border-l-2 border-[#d4a017]/60 pl-3" data-testid={`homework-${h.id}`}>
          <div className="font-medium">{h.title}</div>
          {h.description && <p className="text-sm text-white/60">{h.description}</p>}
          <div className="text-xs text-white/40">{h.due_date ? `Due ${day(h.due_date)}` : ""}{h.status === "overdue" ? " · overdue" : ""}</div>
          <textarea rows={3} className={input} placeholder="Your reflection" value={notes[h.id] || ""} onChange={(e) => setNotes({ ...notes, [h.id]: e.target.value })} data-testid={`homework-notes-${h.id}`} />
          <button type="button" className={btn} onClick={() => submit(h.id)} data-testid={`homework-submit-${h.id}`}>Submit</button>
        </div>
      ))}
      {!open.length && <p className="text-sm text-white/50">No open homework.</p>}
      {!!rest.length && (
        <ul className="divide-y divide-white/5 text-sm">
          {rest.map((h) => <li key={h.id} className="flex justify-between py-1.5"><span className="truncate">{h.title}</span><span className="text-white/50 ml-2 shrink-0">{String(h.status).replace(/_/g, " ")}</span></li>)}
        </ul>
      )}
    </section>
  );
}

function Roadmap({ api, empty }) {
  const [d, setD] = useState(null);
  useEffect(() => { api.get("/portal/resident/milestones").then(setD).catch(() => setD(null)); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  if (!d) return null;
  if (!d.milestones.length) return empty ? <p data-testid="program-roadmap-empty" className="text-sm text-white/50">Your case manager hasn't set roadmap milestones yet.</p> : null;
  return (
    <section className={`${card} space-y-2`} data-testid="program-roadmap">
      <h2 className={h2}>My roadmap · {d.counts.completed}/{d.counts.total} done</h2>
      <ol className="space-y-1.5 text-sm">
        {d.milestones.map((m, i) => {
          const done = ["completed", "done", "verified"].includes(m.status);
          return <li key={m.id || i} className={`flex gap-2 ${done ? "text-white/40 line-through" : ""}`}><span className={done ? "text-emerald-300" : "text-[#d4a017]"}>{done ? "✓" : `${i + 1}.`}</span>{m.title || m.name}</li>;
        })}
      </ol>
    </section>
  );
}

export default function ProgramTab({ token, progress, tasks, taskCount }) {
  const api = lpApi(token);
  const [screen, setScreen] = useState(null);
  const close = () => setScreen(null);
  return (
    <div className="space-y-4" data-testid="tab-program">
      <div className="grid grid-cols-1 gap-2">
        <Tile icon={Flag} label="My Roadmap" sub="Your pillars, progress and milestones" accent onClick={() => setScreen("roadmap")} testid="program-tile-roadmap" />
        <div className="grid grid-cols-2 gap-2">
          <Tile icon={Target} label="Pillar tasks" sub={`${taskCount} open`} onClick={() => setScreen("tasks")} testid="program-tile-tasks" />
          <Tile icon={NotebookPen} label="Homework" sub="Reflections" onClick={() => setScreen("homework")} testid="program-tile-homework" />
        </div>
      </div>
      {screen === "tasks" && <PortalScreen title="Pillar tasks" onBack={close} testid="program-screen-tasks">{tasks}</PortalScreen>}
      {screen === "homework" && <PortalScreen title="Homework" onBack={close} testid="program-screen-homework"><Homework api={api} /></PortalScreen>}
      {screen === "roadmap" && <PortalScreen title="My Roadmap" onBack={close} testid="program-screen-roadmap">{progress}<Roadmap api={api} empty /></PortalScreen>}
    </div>
  );
}
