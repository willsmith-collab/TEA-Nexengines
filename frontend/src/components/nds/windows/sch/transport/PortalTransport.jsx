import React, { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { Bus, MessageSquare, UserPlus } from "lucide-react";
import { residentSchApi } from "@/lib/schApi";
import { fmtTime } from "./etTime";
import RouteMap from "./RouteMap";

const msg = (e) => e?.response?.data?.detail;

function MyOff({ api, run, onDone }) {
  const [block, setBlock] = useState(null);
  const join = async (x) => {
    try { await api.post("/portal/transport/join", { event_id: x.event_id, resident_id: x.resident_id, on: true }); toast.success("You're back on the van"); onDone(); } catch (e) {
      const d = msg(e);
      if (e?.response?.status === 409 && d?.coordinators) setBlock({ ...d, x }); else toast.error(typeof d === "string" ? d : "Couldn't add you");
    }
  };
  const ask = async () => {
    try { const r = await api.post("/portal/transport/override-request", { event_id: block.x.event_id, resident_id: block.x.resident_id, on: true }); toast.success(`Text sent to ${r.texted.join(", ")}`); setBlock(null); } catch (e) { toast.error(typeof msg(e) === "string" ? msg(e) : "Couldn't send the text"); }
  };
  return (
    <div className="space-y-2">
      {run.mine_off.map((x) => (
        <button key={x.event_id} type="button" onClick={() => join(x)} data-testid={`portal-transport-join-${run.run}-${x.event_id}`}
          className="w-full inline-flex items-center justify-center gap-2 px-3 py-2 border border-emerald-400/50 text-emerald-200 text-sm"><UserPlus className="h-4 w-4" />Add me · {fmtTime(x.time)} {x.employer}</button>
      ))}
      {block && (
        <div data-testid="portal-transport-blocked" className="p-3 border border-amber-400/40 bg-amber-500/5 space-y-2 text-sm">
          <p className="text-amber-200">{block.message}</p>
          <p className="text-nex-silver">{block.coordinators.length ? `On duty: ${block.coordinators.map((c) => `${c.name} (${c.start}–${c.end})`).join(", ")}` : "No coordinator is on the roster for that time — call the house."}</p>
          {!!block.coordinators.length && <button type="button" onClick={ask} data-testid="portal-transport-text" className="inline-flex items-center gap-2 px-3 py-2 border border-nex-gold/60 text-nex-gold text-sm"><MessageSquare className="h-4 w-4" />Text the coordinator to add me</button>}
        </div>
      )}
    </div>
  );
}

function Run({ api, run, onDone, mapKey, coord }) {
  return (
    <section data-testid={`portal-transport-run-${run.run}`} className="border border-white/10 p-3 space-y-2">
      <div className="flex items-baseline gap-2"><Bus className="h-4 w-4 text-nex-gold" /><span className="font-semibold text-nex-silver">{run.label}</span><span className="text-xs text-nex-muted">{run.stops.length} stops</span></div>
      {run.coordinators.length > 0 && <p className="text-xs text-emerald-300">Coordinator: {run.coordinators.map((c) => c.name).join(", ")}</p>}
      {mapKey && run.stops.length > 0 && <RouteMap apiKey={mapKey} run={run} />}
      <ol className="space-y-1.5">
        <li className="text-xs text-nex-muted">Start · TEA · {run.depot_address}</li>
        {run.stops.map((s, i) => (
          <li key={s.key} data-testid={`portal-transport-stop-${run.run}-${i}`} className={`flex gap-2 text-sm ${s.mine ? "text-nex-gold" : "text-nex-silver"}`}>
            <span className="w-5 shrink-0 font-mono">{i + 1}.</span>
            <span className="w-16 shrink-0 font-mono text-xs pt-0.5">{fmtTime(s.time)}</span>
            <span className="flex-1">{s.address}<span className="block text-[11px] text-nex-muted">{s.employer} · {coord && s.names.length ? s.names.join(", ") : `${s.riders} rider${s.riders === 1 ? "" : "s"}`}{s.mine ? " · your stop" : ""}</span></span>
          </li>
        ))}
        <li className="text-xs text-nex-muted">Finish · back to TEA</li>
      </ol>
      <MyOff api={api} run={run} onDone={onDone} />
    </section>
  );
}

export default function PortalTransport({ token }) {
  const [d, setD] = useState(null);
  const api = residentSchApi(token);
  const load = useCallback(() => residentSchApi(token).get("/portal/transport").then(setD).catch(() => setD({ runs: [] })), [token]);
  useEffect(() => { load(); const t = setInterval(load, 60000); return () => clearInterval(t); }, [load]);
  if (!d) return <p className="text-sm text-nex-muted">Loading…</p>;
  return (
    <div data-testid="portal-transport" className="space-y-3">
      <p className="text-xs text-nex-muted">Today's van route · {d.date}{d.is_coordinator ? " · you're the coordinator on the roster today" : ""}</p>
      {d.runs.map((r) => <Run key={r.run} api={api} run={r} onDone={load} mapKey={d.maps_key} coord={d.is_coordinator} />)}
    </div>
  );
}
