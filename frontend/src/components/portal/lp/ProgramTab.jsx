import React, { useEffect, useState } from "react";
import { Flag, NotebookPen, Target } from "lucide-react";
import { PortalScreen, Tile } from "@/components/portal/lp/PortalScreen";
import { lpApi, card, h2 } from "@/components/portal/lp/lpApi";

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

export default function ProgramTab({ token, progress, tasks, taskCount, lessons, lessonCount }) {
  const api = lpApi(token);
  const [screen, setScreen] = useState(null);
  const close = () => setScreen(null);
  return (
    <div className="space-y-4" data-testid="tab-program">
      <div className="grid grid-cols-1 gap-2">
        <Tile icon={Flag} label="My Roadmap" sub="Your pillars, progress and milestones" accent onClick={() => setScreen("roadmap")} testid="program-tile-roadmap" />
        <div className="grid grid-cols-2 gap-2">
          <Tile icon={Target} label="Pillar tasks" sub={`${taskCount} open`} onClick={() => setScreen("tasks")} testid="program-tile-tasks" />
          <Tile icon={NotebookPen} label="Homework" sub={lessonCount ? `${lessonCount} lesson${lessonCount > 1 ? "s" : ""} to do` : "All done"} onClick={() => setScreen("homework")} testid="program-tile-homework" />
        </div>
      </div>
      {screen === "tasks" && <PortalScreen title="Pillar tasks" onBack={close} testid="program-screen-tasks">{tasks}</PortalScreen>}
      {screen === "homework" && <PortalScreen title="Homework" onBack={close} testid="program-screen-homework">{typeof lessons === "function" ? lessons(() => setScreen("tasks")) : lessons}</PortalScreen>}
      {screen === "roadmap" && <PortalScreen title="My Roadmap" onBack={close} testid="program-screen-roadmap">{progress}<Roadmap api={api} empty /></PortalScreen>}
    </div>
  );
}
