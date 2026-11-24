import React, { useState } from "react";
import { toast } from "sonner";
import { ExternalLink, Navigation, UserMinus, UserPlus } from "lucide-react";
import { schApi, schErr } from "@/lib/schApi";
import { fmtTime } from "./etTime";
import RouteMap from "./RouteMap";

const btn = "inline-flex items-center gap-1.5 px-2.5 py-1.5 border font-mono text-[10px] uppercase tracking-[0.16em] disabled:opacity-40";

function Header({ run, depots, onRun }) {
  const [busy, setBusy] = useState(false);
  const act = async (fn) => { setBusy(true); try { onRun(await fn()); } catch (e) { toast.error(schErr(e)); } finally { setBusy(false); } };
  return (
    <div className="flex flex-wrap items-center gap-2">
      <span className="font-mono text-[11px] uppercase tracking-[0.18em] text-nex-gold">{run.label}</span>
      <span className="font-mono text-[10px] text-nex-muted">{run.rider_count} riders · {run.stops.length} stops</span>
      <select value={run.depot} disabled={busy} onChange={(e) => act(() => schApi.post(`/transport/${run.date}/${run.run}/depot/${e.target.value}`))} data-testid={`transport-depot-${run.run}`}
        className="ml-auto bg-black/40 border border-white/15 text-xs text-nex-silver px-2 py-1.5">
        {depots.map((d, i) => <option key={d} value={i}>Van base: {d}</option>)}
      </select>
      <button type="button" disabled={busy || !run.stops.length} onClick={() => act(() => schApi.post(`/transport/${run.date}/${run.run}/optimize`))} data-testid={`transport-optimize-${run.run}`}
        className={`${btn} border-nex-gold/60 text-nex-gold hover:bg-nex-gold/10`}><Navigation className="h-3 w-3" />{busy ? "Working…" : run.optimized ? "Re-optimize" : "Optimize route"}</button>
      <a href={run.nav_url} target="_blank" rel="noreferrer" data-testid={`transport-nav-${run.run}`} className={`${btn} border-sky-400/50 text-sky-200 hover:bg-sky-500/10`}><ExternalLink className="h-3 w-3" />Google Maps</a>
    </div>
  );
}

function AddressFix({ x, onSaved }) {
  const [v, setV] = useState("");
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try { const r = await schApi.post("/transport/employer-address", { resident_id: x.resident_id, address: v }); toast.success(`${r.employer} address saved${r.found ? "" : " · Google couldn't find it on the map"}`); onSaved(); } catch (e) { toast.error(schErr(e)); } finally { setBusy(false); }
  };
  return (
    <span className="flex gap-1 mt-1">
      <input value={v} onChange={(e) => setV(e.target.value)} placeholder="Type the job address" data-testid={`transport-addr-input-${x.resident_id}`} className="flex-1 min-w-0 bg-black/40 border border-white/15 px-1.5 py-1 text-[11px] text-nex-silver" />
      <button type="button" disabled={busy || v.trim().length < 5} onClick={save} data-testid={`transport-addr-save-${x.resident_id}`} className="px-2 border border-nex-gold/60 text-nex-gold text-[10px] uppercase disabled:opacity-40">{busy ? "…" : "Save"}</button>
    </span>
  );
}

function Manifest({ run, onRider, onReload }) {
  return (
    <table data-testid={`transport-manifest-${run.run}`} className="w-full text-sm">
      <thead><tr className="text-left font-mono text-[9px] uppercase tracking-[0.16em] text-nex-muted"><th className="py-1 w-8">#</th><th>Time</th><th>Resident</th><th>Address</th><th /></tr></thead>
      <tbody className="divide-y divide-white/5">
        <tr><td className="py-1.5 text-nex-gold">T</td><td className="text-nex-muted text-xs">start</td><td className="text-nex-muted text-xs">TEA van base</td><td className="text-xs text-nex-silver">{run.depot_address}</td><td /></tr>
        {run.stops.map((s, i) => s.riders.map((x, j) => (
          <tr key={`${s.key}-${x.resident_id}-${x.event_id}`} data-testid={`transport-stop-${run.run}-${i}-${j}`}>
            <td className="py-1.5 text-nex-gold">{j === 0 ? i + 1 : ""}</td>
            <td className="text-xs text-nex-silver whitespace-nowrap">{fmtTime(x.time)}</td>
            <td className="text-nex-silver">{x.name}</td>
            <td className={`text-xs ${!s.loc ? "text-amber-300" : "text-nex-silver"}`}>{j === 0 ? <>{s.address}<span className="block text-[10px] text-nex-muted">{s.employer}{!s.loc && !s.missing ? " · not found on the map — fix the address" : ""}</span>{!s.loc && <AddressFix x={x} onSaved={onReload} />}</> : ""}</td>
            <td className="text-right"><button type="button" onClick={() => onRider(x, false)} title="Take off this run" data-testid={`transport-off-${run.run}-${x.resident_id}`} className="text-nex-muted hover:text-red-300"><UserMinus className="h-3.5 w-3.5" /></button></td>
          </tr>
        )))}
        <tr><td className="py-1.5 text-nex-gold">T</td><td className="text-nex-muted text-xs">finish</td><td className="text-nex-muted text-xs">back to base</td><td className="text-xs text-nex-silver">{run.depot_address}</td><td /></tr>
      </tbody>
    </table>
  );
}

export default function RunPanel({ run, depots, apiKey, onRun, onReload }) {
  const rider = async (x, on) => {
    try { onRun(await schApi.post(`/transport/${run.date}/${run.run}/rider`, { event_id: x.event_id, resident_id: x.resident_id, on })); toast.success(`${x.name} ${on ? "added to" : "taken off"} the ${run.label.toLowerCase()}`); } catch (e) { toast.error(schErr(e)); }
  };
  const duty = run.coordinators.map((c) => `${c.name} (${c.start}–${c.end})`).join(", ");
  return (
    <section data-testid={`transport-run-${run.run}`} className="border border-white/10 p-3 space-y-3">
      <Header run={run} depots={depots} onRun={onRun} />
      <p data-testid={`transport-duty-${run.run}`} className={`font-mono text-[10px] ${duty ? "text-emerald-300" : "text-amber-300"}`}>{duty ? `On duty: ${duty}` : "No coordinator on the roster for this run's time"}{run.optimized ? " · route optimized by Google" : " · listed by time — tap Optimize route"}</p>
      <div className="grid xl:grid-cols-2 gap-3">
        <RouteMap apiKey={apiKey} run={run} />
        <div className="overflow-x-auto"><Manifest run={run} onRider={rider} onReload={onReload} /></div>
      </div>
      {!!run.excluded.length && (
        <div data-testid={`transport-excluded-${run.run}`} className="flex flex-wrap gap-2 items-center">
          <span className="font-mono text-[10px] text-nex-muted">Not riding:</span>
          {run.excluded.map((x) => <button key={`${x.event_id}-${x.resident_id}`} type="button" onClick={() => rider(x, true)} data-testid={`transport-on-${run.run}-${x.resident_id}`}
            className={`${btn} border-emerald-400/40 text-emerald-200 hover:bg-emerald-500/10`}><UserPlus className="h-3 w-3" />{x.name} · {fmtTime(x.time)}</button>)}
        </div>
      )}
    </section>
  );
}
