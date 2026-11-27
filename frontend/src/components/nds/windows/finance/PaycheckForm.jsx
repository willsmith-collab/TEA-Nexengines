import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { finApi, finErr, money } from "@/lib/financeApi";
import { btnGold, field } from "@/components/nds/windows/finance/parts";
import LaborInvoiceForm from "@/components/nds/windows/finance/LaborInvoiceForm";

/** No invoice for this paycheck yet: create the employer invoice first (its paycheck is logged from it automatically). */
function NeedInvoice({ residentId, f, onMade, second }) {
  const [open, setOpen] = useState(false);
  const [who, setWho] = useState(null);
  const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const fri = new Date(`${f.pay_period_end || iso(new Date())}T12:00:00`); fri.setDate(fri.getDate() + ((5 - fri.getDay() + 7) % 7));  // the pay Friday
  const wEnd = new Date(fri); wEnd.setDate(fri.getDate() - 6);  // Sun → Sat work week paid that Friday
  const wStart = new Date(wEnd); wStart.setDate(wEnd.getDate() - 6);
  useEffect(() => { finApi.get("/residents", { status: "all" }).then((d) => setWho((d.residents || []).find((x) => x.id === residentId) || {})).catch(() => setWho({})); }, [residentId]);
  const made = async () => {
    toast.success("Invoice created · its paycheck is logged from it and waits for the employer to pay");
    onMade();
  };
  if (open && who) return <LaborInvoiceForm prefill={{ vendor_id: who.employer?.id || "", mainEmployerId: who.employer?.id || "", mainEmployerName: who.employer?.name || "",
    period_start: iso(wStart), period_end: iso(wEnd), invoice_date: iso(wEnd), resident: { id: residentId, name: `${who.first_name || ""} ${who.last_name || ""}`.trim() } }}
    onDone={made} onCancel={() => setOpen(false)} />;
  return (
    <div data-testid="fin-paycheck-need-invoice" className="p-3 border border-amber-400/40 rounded-sm bg-amber-500/[0.05] space-y-2">
      <p className="text-sm text-amber-100">{second ? "2nd job: create the invoice for the other employer. The paycheck is logged from it." : "Every paycheck must come from an invoice. There's no invoice for this resident and week yet, so create it first."}</p>
      <p className="text-[11px] text-nex-muted">Don't know the employer? Pick <span className="text-nex-silver">LIFE LLC / OUTSIDE SOURCE INCOME</span> in the invoice.</p>
      <button type="button" disabled={!who} onClick={() => setOpen(true)} data-testid="fin-paycheck-create-invoice" className={btnGold}>{who ? "Create invoice" : "Loading…"}</button>
    </div>
  );
}

export const SPLIT_KEYS = [
  ["tithe", "Tithe", "Recorded only"], ["rent", "Rent", "→ Rent"], ["case_management", "PACT Fee", "→ PACT Fee"],
  ["savings", "Savings", "→ Savings"], ["loan", "Pay off LOC", "→ Line of Credit"], ["checking", "Cash in Hand", "Kept by resident"],
];
const today = () => new Date().toISOString().slice(0, 10);
const RENT = 175, PACT = 125, FLOOR = 428.57;  // 35% / 35% / 30% — the flat amounts apply from $428.57 gross up
const r2 = (v) => Math.round(v * 100) / 100;
/** Standard Outside income split: $175 Rent + $125 PACT Fee, or 35% each when gross is under the safety floor. */
export const standardSplit = (gross) => (gross >= FLOOR ? { rent: RENT, case_management: PACT } : { rent: r2(gross * 0.35), case_management: r2(gross * 0.35) });
const blank = () => ({ pay_period_start: today(), pay_period_end: today(), employer: "", source: "employer_paycheck", gross_amount: "", notes: "",
  split: { tithe: "", rent: "", case_management: "", savings: "", loan: "", checking: "" }, received: { check: "", cash: "", kept: "" } });

const Received = ({ f, setF, gross }) => {
  const set = (k) => (e) => setF((x) => ({ ...x, received: { ...x.received, [k]: e.target.value } }));
  const chk = Number(f.received.check) || 0, cash = Number(f.received.cash) || 0, kept = Number(f.received.kept) || 0;
  const left = r2(gross - chk - cash - kept);
  const back = r2(Math.max((Number(f.split.checking) || 0) - kept, 0));
  const petty = r2(cash - back);
  return (
    <div data-testid="fin-paycheck-form-received" className="p-2.5 border border-sky-400/30 rounded-sm space-y-1.5 bg-sky-500/[0.04]">
      <span className="nds-label-dim text-[9px]">How the resident paid us · required</span>
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
        <label className="space-y-1"><span className="font-mono text-[9px] text-sky-200">Check deposited → bank (...1403) · the whole check</span>
          <input type="number" min="0" step="0.01" value={f.received.check} onChange={set("check")} placeholder="0.00" data-testid="fin-paycheck-form-received-check" className={`${field} w-full`} /></label>
        <label className="space-y-1"><span className="font-mono text-[9px] text-emerald-200">Cash they handed you → Petty Cash</span>
          <input type="number" min="0" step="0.01" value={f.received.cash} onChange={set("cash")} placeholder="0.00" data-testid="fin-paycheck-form-received-cash" className={`${field} w-full`} /></label>
        <label className="space-y-1"><span className="font-mono text-[9px] text-violet-200">Kept in resident's account · not posted</span>
          <input type="number" min="0" step="0.01" value={f.received.kept} onChange={set("kept")} placeholder="0.00" data-testid="fin-paycheck-form-received-kept" className={`${field} w-full`} /></label>
      </div>
      <span data-testid="fin-paycheck-form-received-left" className={`block font-mono text-[10px] ${left === 0 && gross ? "text-emerald-300" : "text-yellow-300"}`}>
        {!gross ? "Enter the gross amount first" : left === 0 ? "Bank + Petty Cash + kept match the paycheck" : `${money(Math.abs(left))} ${left > 0 ? "still to place as bank, cash or kept" : "more than the paycheck"}`}
      </span>
      <p className="text-[10px] text-nex-muted">Paid by check? Put the whole check here and 0 in cash. Cash you <b>give</b> the resident (Cash in Hand) comes out of Petty Cash on its own — don't take it off the check.</p>
      {gross > 0 && left === 0 && (
        <p data-testid="fin-paycheck-form-received-summary" className="font-mono text-[10px] text-nex-silver">
          {chk > 0 && <>Bank +{money(chk)} · </>}
          {kept > 0 && <span data-testid="fin-paycheck-form-received-kept-note">{money(kept)} stays in their account (counts toward Cash in Hand) · </span>}
          {petty > 0 ? <>Petty Cash +{money(petty)}{back > 0 ? ` (they keep ${money(back)} of their cash as Cash in Hand)` : ""}</> : petty < 0 ? <>Petty Cash −{money(-petty)} paid out to them as Cash in Hand</> : back > 0 ? <>they keep their {money(back)} cash as Cash in Hand</> : <>no Petty Cash change</>}
        </p>
      )}
    </div>
  );
};

const RENT_KEYS = { rent: 1, case_management: 1 };

const fromLine = (x, iv) => ({ ...x, source: "employer_paycheck", gross_amount: String(iv.amount), employer: iv.vendor_name,
  pay_period_start: iv.period_start || x.pay_period_start, pay_period_end: iv.period_end || x.pay_period_end,
  split: { ...x.split, ...Object.fromEntries(Object.entries(iv.split || {}).map(([k, v]) => [k, v ? String(v) : ""])) } });

function InvoicePicker({ invoices, line, onPick, onClear }) {
  return (
    <div data-testid="fin-paycheck-form-invoices" className="flex flex-wrap items-center gap-1.5">
      <span className="nds-label-dim text-[9px]">This week's invoice pay · tap one to log it</span>
      {invoices.map((iv) => (
        <button key={iv.line_id} type="button" disabled={iv.logged} data-testid={`fin-paycheck-form-invoice-${iv.line_id}`} onClick={() => onPick(iv)}
          className={`font-mono text-[10px] px-2 py-1 border rounded-sm transition-colors disabled:opacity-40 disabled:cursor-not-allowed ${line?.line_id === iv.line_id ? "border-nex-gold text-nex-gold bg-nex-gold/10" : "border-white/15 text-nex-muted hover:text-nex-silver"}`}>
          {iv.invoice_number} · {iv.pay_date} · {money(iv.amount)}{iv.logged ? " · logged" : ""}
        </button>
      ))}

    </div>
  );
}

export default function PaycheckForm(props) {
  const [owed, setOwed] = useState(props.invoices?.length ? props.invoices : null);
  useEffect(() => {  // opened without the board's week invoices: find this resident's invoice pay still to log
    if (owed) return;
    Promise.all([finApi.get("/paychecks-owed"), finApi.get("/residents", { status: "all" }), finApi.get("/paychecks", { resident_id: props.residentId, limit: 50 }).catch(() => ({ paychecks: [] }))]).then(([d, rs, pcs]) => {
      const open = (d.owed || []).filter((o) => o.resident_id === props.residentId).map((o) => ({ ...o, amount: o.line_pay, pay_date: o.period_end, logged: false }));
      const me = (rs.residents || []).find((x) => x.id === props.residentId) || {};
      const week = [...(me.week_invoices || []), ...(me.next_invoices || [])].filter((w) => !open.some((o) => o.line_id === w.line_id));
      const since = new Date(Date.now() - 14 * 864e5).toISOString().slice(0, 10);  // invoice paychecks already logged in the last 2 weeks (e.g. waiting on the employer)
      const recent = (pcs.paychecks || []).filter((p) => p.invoice_id && p.status !== "voided" && (p.pay_period_end || "") >= since && ![...open, ...week].some((w) => w.line_id === p.invoice_line_id))
        .map((p) => ({ line_id: p.invoice_line_id || p.id, invoice_number: p.source_info?.invoice_short_id || "", vendor_name: p.employer, amount: p.gross_amount, pay_date: p.pay_period_end, logged: true }));
      setOwed([...open, ...week, ...recent]);
    }).catch(() => setOwed([]));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  if (!owed) return <div className="p-4 text-xs text-nex-muted" data-testid="fin-paycheck-form-loading">Checking for invoices…</div>;
  return <PaycheckFormInner {...props} invoices={owed} />;
}

function PaycheckFormInner({ residentId, prefill, invoices = [], onDone, onCancel }) {
  const open = invoices.filter((x) => !x.logged);
  const first = invoices.length === 1 && open.length === 1 ? open[0] : null;
  const [line, setLine] = useState(first);
  const [f, setF] = useState(() => { const x = { ...blank(), ...(prefill || {}) }; return first ? fromLine(x, first) : x; });
  const [loc, setLoc] = useState(null);
  useEffect(() => { finApi.get(`/residents/${residentId}/balances`).then((d) => setLoc(Math.max(Math.round((d.line_of_credit_total || 0) * 100) / 100, 0))).catch(() => {}); }, [residentId]);
  const [busy, setBusy] = useState(false);
  const [touched, setTouched] = useState({});
  const autoSplit = (x) => {
    const g = Number(x.gross_amount) || 0;
    const auto = Object.keys(RENT_KEYS).filter((k) => !touched[k]);
    if (x.source === "cash_payment") {  // rent first, then PACT Fee, the rest to Savings; nothing comes back as cash
      const rent = r2(Math.min(g, RENT)), cm = r2(Math.min(g - rent, PACT));
      return { ...x, split: { tithe: "", checking: "", rent: rent ? String(rent) : "", case_management: cm ? String(cm) : "", savings: g - rent - cm > 0 ? String(r2(g - rent - cm)) : "" } };
    }
    if (x.source !== "outside_income" || g <= 0) return { ...x, split: { ...x.split, ...Object.fromEntries(auto.map((k) => [k, ""])) } };
    const std = standardSplit(g);
    return { ...x, split: { ...x.split, ...Object.fromEntries(Object.entries(std).filter(([k]) => !touched[k]).map(([k, v]) => [k, String(v)])) } };
  };
  const set = (k) => (e) => { const v = e.target.value; setF((x) => (k === "gross_amount" || k === "source" ? autoSplit({ ...x, [k]: v }) : { ...x, [k]: v })); };
  const setSplit = (k) => (e) => { const v = e.target.value; if (k in RENT_KEYS) setTouched((t) => ({ ...t, [k]: true })); setF((x) => ({ ...x, split: { ...x.split, [k]: v } })); };
  const pick = (iv) => { setLine(iv); setF((x) => fromLine(x, iv)); };
  const clear = () => { setLine(null); setF({ ...blank(), ...(prefill || {}) }); };
  const gross = Number(f.gross_amount) || 0;
  const outside = f.source === "outside_income";
  const total = Object.values(f.split).reduce((a, v) => a + (Number(v) || 0), 0);
  const remaining = Math.round(((Number(f.gross_amount) || 0) - total) * 100) / 100;
  const askRec = !line && !f.legacy_backfill && !f.no_cash;
  const recOk = !askRec || (f.received.check !== "" || f.received.cash !== "" || f.received.kept !== "") && r2(gross - (Number(f.received.check) || 0) - (Number(f.received.cash) || 0) - (Number(f.received.kept) || 0)) === 0;

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      const split = Object.fromEntries(Object.entries(f.split).map(([k, v]) => [k, Number(v) || 0]));
      const pc = line ? await finApi.post(`/paychecks-owed/${line.line_id}`, { entry: "paycheck_intake", split })
        : await finApi.post("/paychecks", { ...f, entry: "paycheck_intake", resident_id: residentId, gross_amount: Number(f.gross_amount), split,
          received: askRec ? { check: Number(f.received.check) || 0, cash: Number(f.received.cash) || 0, kept: Number(f.received.kept) || 0 } : null });
      toast.success(line ? `Invoice ${line.invoice_number} pay logged · waiting for verification` : f.source === "cash_payment" ? "Cash payment recorded · it counts right away" : "Paycheck submitted for verification");
      if (pc.notice) toast.info(pc.notice, { id: "pc-invoice-pending" });
      onDone();
    } catch (err) { toast.error(finErr(err)); } finally { setBusy(false); }
  };
  const ro = !!line;
  const [second, setSecond] = useState(false);
  const done = invoices.filter((x) => x.logged);
  const needInv = !line && f.source !== "cash_payment" && !f.legacy_backfill;

  if (needInv) return (  // outside the paycheck <form>: the invoice form is its own form
    <div data-testid="fin-paycheck-form" className="p-4 border border-nex-gold/30 rounded-sm space-y-3 bg-white/[0.02]">
      {invoices.length > 0 && <InvoicePicker invoices={invoices} line={line} onPick={pick} onClear={clear} />}
      {done.length > 0 && !second ? (
        <div data-testid="fin-paycheck-already-logged" className="p-3 border border-emerald-400/40 rounded-sm bg-emerald-500/[0.05] space-y-2">
          <p className="text-sm text-emerald-100">This paycheck is already logged from invoice {done.map((x) => `#${x.invoice_number} (${x.vendor_name} · ${money(x.amount)})`).join(", ")}.</p>
          <p className="text-[11px] text-nex-muted">Only add another invoice if they also worked a 2nd job for a different employer this week.</p>
          <button type="button" onClick={() => setSecond(true)} data-testid="fin-paycheck-add-second-job" className={btnGold}>Add a 2nd-job invoice</button>
        </div>
      ) : <NeedInvoice residentId={residentId} f={f} onMade={onDone} second={second} />}
      <div className="flex items-center gap-2 text-[11px] text-nex-muted">Taking a cash payment instead?
        <button type="button" onClick={() => setF((x) => autoSplit({ ...x, source: "cash_payment" }))} data-testid="fin-paycheck-form-cash-instead" className="underline hover:text-nex-gold">Record a cash payment</button>
        {onCancel && <button type="button" onClick={onCancel} data-testid="fin-paycheck-form-cancel-need" className="ml-auto underline">Cancel</button>}</div>
    </div>
  );
  return (
    <form onSubmit={submit} data-testid="fin-paycheck-form" className="p-4 border border-nex-gold/30 rounded-sm space-y-3 bg-white/[0.02]">
      {invoices.length > 0 && <InvoicePicker invoices={invoices} line={line} onPick={pick} onClear={clear} />}
      {f.for_week && !line && <p data-testid="fin-paycheck-form-for-week" className="font-mono text-[10px] text-amber-200">Counts toward the week ending {new Date(`${f.for_week}T12:00:00`).toLocaleDateString(undefined, { month: "short", day: "numeric" })}</p>}
      {line && <p data-testid="fin-paycheck-form-from-invoice" className="font-mono text-[10px] text-sky-300">From invoice {line.invoice_number} · {line.vendor_name} · pay and dates come from the invoice</p>}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
        <label className="space-y-1"><span className="nds-label-dim text-[9px]">Period start</span>
          <input type="date" required readOnly={ro} value={f.pay_period_start} onChange={set("pay_period_start")} data-testid="fin-paycheck-form-start" className={`${field} w-full`} /></label>
        <label className="space-y-1"><span className="nds-label-dim text-[9px]">Period end</span>
          <input type="date" required readOnly={ro} value={f.pay_period_end} onChange={set("pay_period_end")} data-testid="fin-paycheck-form-end" className={`${field} w-full`} /></label>
        <label className="space-y-1"><span className="nds-label-dim text-[9px]">Source</span>
          <select disabled={ro} value={f.source} onChange={set("source")} data-testid="fin-paycheck-form-source" className={`${field} w-full`}>
            <option value="employer_paycheck">Employer paycheck (from invoice)</option><option value="cash_payment">Cash payment (into Petty Cash)</option>
          </select></label>
        <label className="space-y-1"><span className="nds-label-dim text-[9px]">Gross amount</span>
          <input type="number" min="0.01" step="0.01" required readOnly={ro} value={f.gross_amount} onChange={set("gross_amount")} data-testid="fin-paycheck-form-gross" className={`${field} w-full`} /></label>
      </div>
      <input readOnly={ro} value={f.employer} onChange={set("employer")} placeholder="Employer" data-testid="fin-paycheck-form-employer" className={`${field} w-full`} />
      {askRec && <Received f={f} setF={setF} gross={gross} />}
      {f.source === "cash_payment" && (
        <div data-testid="fin-paycheck-form-cash-rule" className="font-mono text-[10px] text-emerald-300">
          Cash the resident handed you · Rent first, then PACT Fee, the rest to Savings. Only what they kept in their own account can be Cash in Hand or tithe. It counts right away — no approval needed.
        </div>
      )}
      {outside && (
        <div data-testid="fin-paycheck-form-split-rule" className="font-mono text-[10px] text-nex-gold/90">
          Standard split: 35% Rent · 35% PACT Fee · 30% resident — $175 Rent + $125 PACT Fee from ${FLOOR} gross; below that, 35% each. Edit if needed.
          {gross > 0 && gross < FLOOR && <span data-testid="fin-paycheck-form-floor-note" className="block text-nex-muted">35% rule in effect: Rent and PACT Fee are each 35% of gross — nothing is short and nothing goes to the Line of Credit.</span>}
        </div>
      )}
      <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
        {SPLIT_KEYS.map(([k, label, hint]) => (
          <label key={k} className="space-y-1"><span className="nds-label-dim text-[9px]">{label}</span>
            <input type="number" min="0" step="0.01" value={f.split[k]} onChange={setSplit(k)} data-testid={`fin-paycheck-form-split-${k}`} className={`${field} w-full`} />
            {k === "loan" && loc != null ? <span data-testid="fin-paycheck-form-loc-owed" className="block font-mono text-[9px] text-amber-200">{loc > 0 ? <>Owes {money(loc)} · <button type="button" onClick={() => setF((x) => ({ ...x, split: { ...x.split, loan: String(loc) } }))} data-testid="fin-paycheck-form-loc-all" className="underline hover:text-nex-gold">pay all</button></> : "No LOC owed"}</span>
              : <span className="block font-mono text-[9px] text-nex-muted">{hint}</span>}</label>
        ))}
      </div>
      <input value={f.notes} onChange={set("notes")} placeholder="Notes (optional)" data-testid="fin-paycheck-form-notes" className={`${field} w-full`} />
      <div className="flex items-center gap-2">
        <span data-testid="fin-paycheck-form-remaining" className={`font-mono text-[11px] ${remaining === 0 && f.gross_amount ? "text-emerald-300" : "text-yellow-300"}`}>
          {!f.gross_amount ? "Enter the gross amount" : remaining === 0 ? "Split balanced" : `${money(remaining)} left to split`}
        </span>
        <button type="button" onClick={onCancel} data-testid="fin-paycheck-form-cancel" className="ml-auto font-mono text-[10px] tracking-[0.2em] uppercase text-nex-muted hover:text-nex-silver">Cancel</button>
        <button type="submit" disabled={busy || remaining !== 0 || !f.gross_amount || !recOk} data-testid="fin-paycheck-form-submit" className={btnGold}>Submit paycheck</button>
      </div>
    </form>
  );
}
