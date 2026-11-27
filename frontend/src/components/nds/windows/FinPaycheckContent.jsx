import React, { useCallback, useEffect } from "react";
import { useFloatingWindows } from "@/lib/floatingWindows";
import { FileText, History, Plus, Wallet } from "lucide-react";
import { useIsSuper } from "@/components/nds/windows/finance/InvoiceActions";
import LegacyMissing from "@/components/nds/windows/finance/LegacyMissing";
import LegacyPaycheckSweep from "@/components/nds/windows/finance/LegacyPaycheckSweep";
import MemoSmsPill from "@/components/nds/windows/finance/MemoSmsPill";
import { toast } from "sonner";
import { finApi, finErr } from "@/lib/financeApi";
import { Chip, ErrorBox, FinRoster, Loading, PAYCHECK_CHIP, useLoad, useView } from "@/components/nds/windows/finance/parts";
import FinPaycheckDetail from "@/components/nds/windows/finance/FinPaycheckDetail";
import { EmployerPick } from "@/components/nds/windows/finance/EmployerPick";
import { PayTimingSelect, PayWeekControls, WeekStatusPill, WrongWeekPills } from "@/components/nds/windows/finance/PayWeek";
import { EmployedBox, formInvoices, matchFilters, PaycheckFilters, WeekInvoiceChip, weekPrefill } from "@/components/nds/windows/finance/PaycheckFilters";

const SchedulePill = ({ r, onOpen }) => {  // green: resident filled out this week's work schedule; red: employed but none. Opens their schedule.
  if (!r.work_hours && !r.employed) return null;
  const on = !!r.work_hours;
  return <button type="button" onClick={() => onOpen(r)} data-testid={`fin-paycheck-schedule-${r.id}`} title={on ? "Work schedule filled out for this week · open to update" : "Employed but no work schedule for this week · open to add it"}
    className={`font-mono text-[10px] tracking-[0.15em] uppercase px-2 py-1 rounded-full border whitespace-nowrap transition-colors ${on ? "border-emerald-400/60 text-emerald-300 bg-emerald-500/10 hover:bg-emerald-500/20" : "border-red-400/60 text-red-300 bg-red-500/10 hover:bg-red-500/20"}`}>
    {on ? `Schedule · ${r.work_hours}h` : "No schedule"}</button>;
};

export default function FinPaycheckContent({ win }) {
  const [view, setView] = useView("paycheck_view");
  const [selected, setSelected] = React.useState(null);
  const [filters, setFilters] = React.useState({ wk: "all", pc: "all", job: "all" });
  const [empOverride, setEmpOverride] = React.useState({});
  const [weekStart, setWeekStart] = React.useState("");
  const [legacy, setLegacy] = React.useState(false);
  const [vendors, setVendors] = React.useState([]);
  const [empOf, setEmpOf] = React.useState({});
  const [needEmp, setNeedEmp] = React.useState({});
  useEffect(() => { finApi.get("/vendors", { limit: 1000 }).then((d) => setVendors(d.vendors || [])).catch(() => setVendors([])); }, []);
  const isSuper = useIsSuper();
  const [state, load] = useLoad(() => Promise.all([finApi.get("/residents", { status: view, ...(weekStart ? { week_start: weekStart } : {}) }), finApi.get("/paychecks")])
    .then(([r, p]) => {
      const latest = {};
      p.paychecks.forEach((x) => { if (!latest[x.resident_id]) latest[x.resident_id] = x; });
      return { ...r, latest };
    }), [view, weekStart]);

  const { openWindow } = useFloatingWindows();
  const focusId = win?.payload?.residentId;
  useEffect(() => {
    const r = focusId && state.data?.residents?.find((x) => x.id === focusId);
    if (r) setSelected(r);
  }, [focusId, win?.payload?.nonce, state.data]); // eslint-disable-line react-hooks/exhaustive-deps
  const refresh = useCallback(() => load(), [load]);
  const logFor = win?.payload?.logFor;
  const handled = React.useRef(null);
  useEffect(() => { if (win?.payload?.weekStart) setWeekStart(win.payload.weekStart); }, [win?.payload?.nonce]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const p = win?.payload;
    if (!p?.logFor || handled.current === p.nonce) return;
    handled.current = p.nonce;
    finApi.get("/residents", { status: "all", ...(p.weekStart ? { week_start: p.weekStart } : {}) }).then((d) => {
      const r = d.residents.find((x) => x.id === p.logFor);
      const w = d.week;
      if (r) openWindow("fin_paycheck_form", { title: `Log paycheck · ${r.first_name} ${r.last_name}${w.current ? "" : ` · week ${w.start} → ${w.end}`}`, residentId: r.id, prefill: { ...weekPrefill(w, r), ...(r.employer ? { employer: r.employer.name } : {}) }, invoices: formInvoices(w, r) });
    }).catch((e) => toast.error(finErr(e)));
  }, [logFor, win?.payload?.nonce]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setEmpOverride({}); setEmpOf({}); setNeedEmp({}); }, [state.data]);
  useEffect(() => { window.addEventListener("fin:paycheck-logged", refresh); return () => window.removeEventListener("fin:paycheck-logged", refresh); }, [refresh]);
  if (selected) return <FinPaycheckDetail resident={selected} onBack={() => { setSelected(null); load(); }} />;
  if (legacy === "sweep") return <LegacyPaycheckSweep onBack={() => { setLegacy(false); load(); }} />;
  if (legacy) return <LegacyMissing onBack={() => { setLegacy(false); load(); }} />;
  const all = (state.data?.residents || []).map((r) => ({ ...r, ...(r.id in empOverride ? { employed: empOverride[r.id] } : {}), ...(r.id in empOf ? { employer: empOf[r.id] } : {}) }));
  const onEmployed = (id, v) => setEmpOverride((m) => ({ ...m, [id]: v }));
  const onEmployer = (id, d) => { setEmpOf((m) => ({ ...m, [id]: d.employer })); setEmpOverride((m) => ({ ...m, [id]: d.employed })); setNeedEmp((m) => ({ ...m, [id]: false })); };
  const askEmployer = (id) => setNeedEmp((m) => ({ ...m, [id]: true }));
  const wk = state.data?.week || {};
  const shift = (d, n) => { const x = new Date(`${d}T12:00:00`); x.setDate(x.getDate() + n); return x.toISOString().slice(0, 10); };
  const scheduleFor = (r) => openWindow("res_work_schedule", { title: `Work schedule · ${r.first_name} ${r.last_name}`, residentId: r.id, startWeek: shift(wk.start, 2) });
  const invoiceFor = (r) => {  // work week Sun→Sat that is paid on this roster week's Friday
    const end = wk.start;
    openWindow("fin_labor_invoice", { title: `Employer invoice · ${r.first_name} ${r.last_name} · paid ${wk.end}`, prefill: { vendor_id: r.employer?.id || "", mainEmployerId: r.employer?.id || "", mainEmployerName: r.employer?.name || "",
      period_start: shift(end, -6), period_end: end, invoice_date: end, resident: { id: r.id, name: `${r.first_name} ${r.last_name}` } } });
  };
  return (
    <div data-testid="fin-paycheck-content" className="flex flex-col h-full">
      {state.loading && !state.data ? <Loading testid="fin-paycheck-loading" label="Loading paychecks…" />
        : state.error ? <ErrorBox testid="fin-paycheck-error" error={state.error} onRetry={load} />
        : (
          <>
          {isSuper && (
            <div className="px-5 pt-2">
              <button type="button" onClick={() => setLegacy(true)} data-testid="fin-paycheck-legacy-open" className="inline-flex items-center gap-1.5 font-mono text-[10px] tracking-[0.15em] uppercase px-2 py-1 border border-amber-400/50 text-amber-200 hover:bg-amber-400/10 transition-colors"><History className="h-3 w-3" /> Missing from old portal</button>
              <button type="button" onClick={() => setLegacy("sweep")} data-testid="fin-paycheck-sweep-open" className="ml-2 inline-flex items-center gap-1.5 font-mono text-[10px] tracking-[0.15em] uppercase px-2 py-1 border border-amber-400/50 text-amber-200 hover:bg-amber-400/10 transition-colors"><History className="h-3 w-3" /> Old-portal paycheck sweep</button>
            </div>
          )}
          <PaycheckFilters value={filters} onChange={setFilters} residents={all} week={state.data.week} onWeek={setWeekStart} busy={state.loading} />
          <FinRoster prefix="fin-paycheck" icon={Wallet} view={view} setView={setView} counts={state.data.counts}
            residents={all.filter((r) => matchFilters(r, filters))} onOpen={setSelected} onRefresh={load} dateOf={(r) => state.data.latest[r.id]?.pay_period_end}
            nameExtra={(r) => <div className="flex items-center gap-2">
              <EmployerPick resident={r} vendors={vendors} needed={needEmp[r.id]} onSaved={onEmployer} onVendorAdded={(v) => setVendors((l) => [...l, v].sort((a, b) => a.name.localeCompare(b.name)))} />
              <button type="button" onClick={() => invoiceFor(r)} data-testid={`fin-paycheck-invoice-${r.id}`} title="Create an employer invoice for this week" aria-label="Employer invoice"
                className="inline-flex items-center gap-1 font-mono text-[10px] tracking-[0.18em] uppercase px-2 py-1.5 border border-sky-400/50 text-sky-200 hover:bg-sky-500/10"><FileText className="h-3.5 w-3.5" /><span className="hidden 2xl:inline">Invoice</span></button>
              <SchedulePill r={r} onOpen={scheduleFor} />
              <PayWeekControls r={r} week={wk} onChanged={load} />
              <PayTimingSelect r={r} onChanged={load} /></div>}
            rowAction={(r) => (
              <div className="flex items-center gap-3">
              <MemoSmsPill resident={r} />
              <EmployedBox resident={r} onChanged={onEmployed} onNeedEmployer={askEmployer} />
              <button type="button" data-testid={`fin-paycheck-log-${r.id}`}
                onClick={() => openWindow("fin_paycheck_form", { title: `Log paycheck · ${r.first_name} ${r.last_name}${wk.current ? "" : ` · week ${wk.start} → ${wk.end}`}`, residentId: r.id, prefill: { ...weekPrefill(wk, r), ...(r.employer ? { employer: r.employer.name } : {}) }, invoices: formInvoices(wk, r) })}
                aria-label="Log paycheck" title="Log paycheck"
                className="inline-flex items-center gap-1 font-mono text-[10px] tracking-[0.18em] uppercase px-2 py-1.5 border border-nex-gold/50 text-nex-gold hover:bg-nex-gold/10"><Plus className="h-3.5 w-3.5" /><span className="hidden sm:inline">Log paycheck</span></button>
              </div>
            )}
            renderRight={(r) => {
              const pc = state.data.latest[r.id];
              const [tone, label] = PAYCHECK_CHIP[pc?.status || "none"];
              return (
                <>
                  <WeekStatusPill r={r} />
                  <WrongWeekPills r={r} onChanged={load} />
                  <WeekInvoiceChip resident={r} />
                  {pc && <span className="font-mono text-[10px] text-nex-muted">{pc.pay_period_end}</span>}
                  <Chip tone={tone} data-testid={`fin-paycheck-chip-${r.id}`}>{label}</Chip>
                </>
              );
            }} />
          </>
        )}
    </div>
  );
}
