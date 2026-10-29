import React, { useEffect, useState } from "react";
import axios from "axios";
import { toast } from "sonner";
import { BookOpenCheck, Briefcase, Flag, GraduationCap, NotebookPen, Target } from "lucide-react";
import VocationTrackPicker, { TrackPhases } from "@/components/portal/lp/VocationTrack";
import GedPathway, { useGed } from "@/components/portal/lp/ged/GedPathway";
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
          return <li key={m.id || i} className={`flex gap-2 ${done ? "text-white/40 line-through" : ""}`}><span className={done ? "text-emerald-300" : "text-[#d4a017]"}>{done ? "✓" : `${i + 1}.`}</span>{m.title || m.milestone_title || m.name}</li>;
        })}
      </ol>
    </section>
  );
}

export default function ProgramTab({ token, progress, tasks, taskCount, lessons, lessonCount, roadmapCount = 0, startScreen }) {
  const api = lpApi(token);
  const [screen, setScreen] = useState(startScreen === "homework" ? "homework" : null);
  const todo = [roadmapCount && `${roadmapCount} roadmap`, lessonCount && `${lessonCount} lesson${lessonCount > 1 ? "s" : ""}`].filter(Boolean).join(" · ");
  const close = () => setScreen(null);
  const vtUrl = `${process.env.REACT_APP_BACKEND_URL}/api/re/portal/resident/vocation-track`;
  const [vt, setVt] = useState(null);
  const [vtErr, setVtErr] = useState(false);
  const [ged, setGed] = useGed(token);
  const loadVt = () => { setVtErr(false); axios.get(vtUrl, { params: { token } }).then((r) => setVt(r.data)).catch(() => setVtErr(true)); };
  useEffect(loadVt, [token]); // eslint-disable-line react-hooks/exhaustive-deps
  const pickTrack = async (track_id) => {
    setVt((await axios.post(vtUrl, { track_id }, { params: { token } })).data);
    toast.success("Vocation Track saved");
    document.querySelector('[data-testid="vt-picker"]')?.scrollIntoView({ behavior: "smooth" });
  };
  return (
    <div className="space-y-4" data-testid="tab-program">
      <div className="grid grid-cols-1 gap-2">
        <Tile icon={Flag} label="My Roadmap" sub="Your pillars, progress and milestones" accent onClick={() => setScreen("roadmap")} testid="program-tile-roadmap" />
        <div className="grid grid-cols-2 gap-2">
          <Tile icon={Target} label="Pillar tasks" sub={`${taskCount} open`} onClick={() => setScreen("tasks")} testid="program-tile-tasks" />
          <Tile icon={NotebookPen} label="Homework" sub={todo ? `${todo} to do` : "All done"} onClick={() => setScreen("homework")} testid="program-tile-homework" />
          <Tile icon={Briefcase} label="Vocation Track" sub={vt?.selected ? `${vt.completed}/4 phases · ${vt.selected.name.split(" (")[0]}` : "Pick your career"} onClick={() => setScreen("vocation")} testid="program-tile-vocation" />
          <Tile icon={BookOpenCheck} label="Study Work" sub={vt?.selected ? "Coming soon for your track" : "Pick a track first"} onClick={() => setScreen("study")} testid="program-tile-study" />
        </div>
        {ged?.enabled && <Tile icon={GraduationCap} label="GED Pathway" sub={ged.ready ? "Ready for the official exam" : `Step ${Math.min(ged.current_step, 5)} of 5 · ${ged.steps.filter((s) => s.done).length * 20}% done`} accent onClick={() => setScreen("ged")} testid="program-tile-ged" />}
      </div>
      {screen === "ged" && ged?.enabled && <PortalScreen title="GED Pathway" onBack={close} testid="program-screen-ged"><GedPathway token={token} d={ged} setD={setGed} /></PortalScreen>}
      {screen === "tasks" && <PortalScreen title="Pillar tasks" onBack={close} testid="program-screen-tasks">{tasks}</PortalScreen>}
      {screen === "homework" && <PortalScreen title="Homework" onBack={close} testid="program-screen-homework">{typeof lessons === "function" ? lessons(() => setScreen("tasks")) : lessons}</PortalScreen>}
      {screen === "roadmap" && <PortalScreen title="My Roadmap" onBack={close} testid="program-screen-roadmap">{progress}{vt?.selected && <TrackPhases d={vt} testid="roadmap-vt" />}<Roadmap api={api} empty /></PortalScreen>}
      {screen === "vocation" && <PortalScreen title="Vocation Track" onBack={close} testid="program-screen-vocation">{vt ? <VocationTrackPicker d={vt} onPick={pickTrack} /> : vtErr
          ? <p data-testid="vt-load-error" className="text-sm text-red-300">Couldn't load your Vocation Track. <button type="button" onClick={loadVt} data-testid="vt-retry" className="underline">Try again</button></p>
          : <p className="text-sm text-white/60">Loading…</p>}</PortalScreen>}
      {screen === "study" && <PortalScreen title="Study Work" onBack={close} testid="program-screen-study">
        <p data-testid="study-empty" className="text-sm text-white/60">{vt?.selected ? `Study work for ${vt.selected.name} is being prepared. It will show up here.` : "Pick your Vocation Track first. Your study work will follow that track."}</p>
      </PortalScreen>}
    </div>
  );
}
