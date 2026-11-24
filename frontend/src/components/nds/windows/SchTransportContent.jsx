import React, { useCallback, useEffect, useState } from "react";
import { schApi, schErr } from "@/lib/schApi";
import RunPanel from "@/components/nds/windows/sch/transport/RunPanel";
import Roster from "@/components/nds/windows/sch/transport/Roster";

const today = () => new Date().toLocaleDateString("en-CA", { timeZone: "America/New_York" });

export default function SchTransportContent() {
  const [day, setDay] = useState(today());
  const [d, setD] = useState(null);
  const [err, setErr] = useState("");
  const [key, setKey] = useState("");
  const load = useCallback(() => schApi.get("/transport/day", { day }).then((x) => { setD(x); setErr(""); }).catch((e) => setErr(schErr(e))), [day]);
  useEffect(() => { load(); const t = setInterval(load, 30000); return () => clearInterval(t); }, [load]);
  useEffect(() => { schApi.get("/transport/maps-key").then((x) => setKey(x.key || "")).catch(() => {}); }, []);
  const setRun = (run) => setD((x) => ({ ...x, runs: x.runs.map((r) => (r.run === run.run ? run : r)) }));
  return (
    <div data-testid="sch-transport" className="p-4 space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <input type="date" value={day} onChange={(e) => setDay(e.target.value)} data-testid="transport-date" className="bg-black/40 border border-white/15 text-sm text-nex-silver px-2 py-1.5" />
        <span className="font-mono text-[10px] text-nex-muted">From the work shifts on the calendar · refreshes every 30 seconds</span>
        {d && !d.maps_ready && <span data-testid="transport-maps-missing" className="font-mono text-[10px] text-amber-300">Google Maps key not added yet — map and route optimizing are off</span>}
      </div>
      {err && <p data-testid="transport-error" className="text-sm text-red-300">{err}</p>}
      {!d ? <p className="text-sm text-nex-muted">Loading…</p> : d.runs.map((r) => <RunPanel key={r.run} run={r} depots={d.depots} apiKey={key} onRun={setRun} onReload={load} />)}
      {d && <Roster canEdit={d.can_roster} day={day} />}
    </div>
  );
}
