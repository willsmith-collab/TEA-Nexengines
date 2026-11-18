import React, { useEffect, useState } from "react";
import { ArrowDownRight, ArrowRight, ArrowUpRight, RefreshCw } from "lucide-react";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { toast } from "sonner";
import { finApi, finErr } from "@/lib/financeApi";
import { useAuth } from "@/lib/auth";
import { isSuperAdminUser } from "@/lib/placement";
import { ErrorBox, Loading } from "@/components/nds/windows/finance/parts";

const RANGES = [[2, "Day"], [7, "Week"], [30, "Month"]];
const ARROW = { up: [ArrowUpRight, "text-emerald-300", "Improving"], down: [ArrowDownRight, "text-red-300", "Slipping"], flat: [ArrowRight, "text-nex-muted", "No change"] };

export function Trend({ t, testid, label = true }) {
  const [Icon, tone, text] = ARROW[t] || ARROW.flat;
  return <span data-testid={testid} data-trend={t} className={`inline-flex items-center gap-1 ${tone}`}><Icon className="h-4 w-4" />{label && <span className="font-mono text-[10px] uppercase tracking-[0.14em]">{text}</span>}</span>;
}

const Pills = ({ list, red }) => list.map((a) => (
  <span key={a} className={`font-mono text-[9px] uppercase px-1.5 py-0.5 rounded-full border ${red ? "border-red-400/60 text-red-300 bg-red-500/10" : "border-emerald-400/60 text-emerald-300 bg-emerald-500/10"}`}>{a}</span>));

function Chart({ series, resident }) {
  const data = series.map((d) => ({ ...d, day: d.date.slice(5) }));
  return (
    <div className="h-64" data-testid="ncn-trend-chart">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 8, right: 16, left: 0, bottom: 0 }}>
          <CartesianGrid stroke="rgba(255,255,255,0.06)" />
          <XAxis dataKey="day" stroke="#8a8f98" fontSize={11} />
          <YAxis yAxisId="n" stroke="#8a8f98" fontSize={11} allowDecimals={false} />
          <YAxis yAxisId="p" orientation="right" domain={[0, 100]} stroke="#d4a017" fontSize={11} unit="%" />
          <Tooltip contentStyle={{ background: "#0b1220", border: "1px solid rgba(255,255,255,0.15)", fontSize: 12 }} />
          <Legend wrapperStyle={{ fontSize: 11 }} />
          <Line yAxisId="n" type="monotone" dataKey="green" name={resident ? "Green pills" : "Green pills (all)"} stroke="#34d399" strokeWidth={2} dot={false} />
          <Line yAxisId="n" type="monotone" dataKey="red" name={resident ? "Red pills" : "Red pills (all)"} stroke="#f87171" strokeWidth={2} dot={false} />
          <Line yAxisId="p" type="monotone" dataKey="pct" name="% green" stroke="#d4a017" strokeWidth={2} strokeDasharray="4 3" dot={false} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

/** NCN Compliance Analysis: what turned red or green today, trend arrows and a progress line for the program or one resident. */
export default function NcnTrendContent() {
  const { user } = useAuth();
  const [days, setDays] = useState(7);
  const [rid, setRid] = useState("");
  const [d, setD] = useState(null);
  const [all, setAll] = useState([]);
  const [err, setErr] = useState("");
  const load = () => finApi.get("/c2c-trend", { days, ...(rid ? { resident_id: rid } : {}) }).then((x) => { setD(x); setErr(""); if (!rid) setAll(x.residents); }).catch((e) => setErr(finErr(e)));
  useEffect(() => { setD(null); load(); }, [days, rid]); // eslint-disable-line react-hooks/exhaustive-deps
  const snap = async () => { try { await finApi.post("/c2c-trend/snapshot"); toast.success("Today's snapshot updated"); load(); } catch (e) { toast.error(finErr(e)); } };
  if (err) return <div className="p-5"><ErrorBox testid="ncn-trend-error" error={err} onRetry={load} /></div>;
  if (!d) return <div className="p-5"><Loading testid="ncn-trend-loading" /></div>;
  const t = d.today;
  return (
    <div data-testid="ncn-trend-content" className="h-full overflow-y-auto p-5 space-y-5">
      <div className="flex flex-wrap items-center gap-2">
        {RANGES.map(([n, l]) => <button key={n} type="button" onClick={() => setDays(n)} data-testid={`ncn-trend-range-${l.toLowerCase()}`}
          className={`px-3 py-1 rounded-full border font-mono text-[10px] uppercase tracking-[0.16em] transition-colors ${days === n ? "border-nex-gold bg-nex-gold/15 text-nex-gold" : "border-white/15 text-nex-muted hover:text-white"}`}>{l}</button>)}
        <select value={rid} onChange={(e) => setRid(e.target.value)} data-testid="ncn-trend-resident" className="ml-2 bg-black/40 border border-white/15 rounded-sm px-2 py-1 text-xs text-white">
          <option value="">Whole program</option>
          {[...all].sort((a, b) => a.name.localeCompare(b.name)).map((r) => <option key={r.resident_id} value={r.resident_id}>{r.name}</option>)}
        </select>
        {isSuperAdminUser(user) && <button type="button" onClick={snap} data-testid="ncn-trend-snapshot" className="ml-auto inline-flex items-center gap-1 font-mono text-[10px] uppercase text-nex-muted hover:text-nex-gold"><RefreshCw className="h-3 w-3" /> Refresh today</button>}
      </div>
      {t ? (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3" data-testid="ncn-trend-kpis">
          <div className="border border-white/10 rounded-sm p-3"><div className="text-[10px] font-mono uppercase text-nex-muted">Green today</div><div className="text-2xl text-emerald-300" data-testid="ncn-trend-green">{t.green}</div></div>
          <div className="border border-white/10 rounded-sm p-3"><div className="text-[10px] font-mono uppercase text-nex-muted">Red today</div><div className="text-2xl text-red-300" data-testid="ncn-trend-red">{t.red}</div></div>
          <div className="border border-white/10 rounded-sm p-3"><div className="text-[10px] font-mono uppercase text-nex-muted">% green</div><div className="text-2xl text-nex-gold" data-testid="ncn-trend-pct">{t.pct}%</div>
            {d.yesterday && <div className="text-[11px] text-nex-muted">yesterday {d.yesterday.pct}%</div>}</div>
          <div className="border border-white/10 rounded-sm p-3"><div className="text-[10px] font-mono uppercase text-nex-muted">Trend vs yesterday</div><div className="pt-2"><Trend t={d.trend} testid="ncn-trend-arrow" /></div></div>
        </div>) : <p className="text-sm text-nex-muted" data-testid="ncn-trend-empty">No snapshots yet. The first one is taken at 6 AM.</p>}
      <Chart series={d.series} resident={!!rid} />
      {d.series.some((x) => x.rebuilt) && <p className="text-[11px] text-nex-muted">Days before tracking started were rebuilt from history; Rent &amp; PACT and Employed can't be dated, so those days leave them out.</p>}
      <section className="space-y-2">
        <h3 className="font-mono text-[10px] tracking-[0.2em] uppercase text-nex-gold">Changed since yesterday · {d.flips.length}</h3>
        {d.flips.length ? <ul className="divide-y divide-white/10 border border-white/10 rounded-sm" data-testid="ncn-trend-flips">
          {d.flips.map((f) => <li key={f.resident_id} className="p-2 flex flex-wrap items-center gap-2 text-sm" data-testid={`ncn-trend-flip-${f.resident_id}`}>
            <span className="w-44 truncate">{f.name}</span>
            {f.turned_red.length > 0 && <span className="text-[11px] text-red-300">turned red</span>}<Pills list={f.turned_red} red />
            {f.turned_green.length > 0 && <span className="text-[11px] text-emerald-300 ml-2">turned green</span>}<Pills list={f.turned_green} />
          </li>)}</ul> : <p className="text-sm text-nex-muted" data-testid="ncn-trend-no-flips">Nothing turned red or green since yesterday.</p>}
      </section>
      {!rid && <section className="space-y-2">
        <h3 className="font-mono text-[10px] tracking-[0.2em] uppercase text-nex-gold">Residents · worst first</h3>
        <ul className="divide-y divide-white/10 border border-white/10 rounded-sm" data-testid="ncn-trend-residents">
          {d.residents.map((r) => <li key={r.resident_id} className="p-2 flex items-center gap-3 text-sm" data-testid={`ncn-trend-res-${r.resident_id}`}>
            <button type="button" onClick={() => setRid(r.resident_id)} className="w-48 truncate text-left hover:text-nex-gold">{r.name}</button>
            <span className="font-mono text-[11px] text-red-300 w-14">{r.red} red</span><span className="font-mono text-[11px] text-emerald-300 w-16">{r.green} green</span>
            <Trend t={r.trend} testid={`ncn-trend-res-arrow-${r.resident_id}`} />
          </li>)}</ul>
      </section>}
    </div>
  );
}
