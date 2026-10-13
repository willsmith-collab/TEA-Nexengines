import React from "react";
import { Wallet } from "lucide-react";
import { finApi } from "@/lib/financeApi";
import { Chip, ErrorBox, FinRoster, Loading, PAYCHECK_CHIP, useLoad, useView } from "@/components/nds/windows/finance/parts";
import FinPaycheckDetail from "@/components/nds/windows/finance/FinPaycheckDetail";

export default function FinPaycheckContent() {
  const [view, setView] = useView("paycheck_view");
  const [selected, setSelected] = React.useState(null);
  const [state, load] = useLoad(() => Promise.all([finApi.get("/residents", { status: view }), finApi.get("/paychecks")])
    .then(([r, p]) => {
      const latest = {};
      p.paychecks.forEach((x) => { if (!latest[x.resident_id]) latest[x.resident_id] = x; });
      return { ...r, latest };
    }), [view]);

  if (selected) return <FinPaycheckDetail resident={selected} onBack={() => { setSelected(null); load(); }} />;
  return (
    <div data-testid="fin-paycheck-content" className="flex flex-col h-full">
      {state.loading && !state.data ? <Loading testid="fin-paycheck-loading" label="Loading paychecks…" />
        : state.error ? <ErrorBox testid="fin-paycheck-error" error={state.error} onRetry={load} />
        : (
          <FinRoster prefix="fin-paycheck" icon={Wallet} view={view} setView={setView} counts={state.data.counts}
            residents={state.data.residents} onOpen={setSelected} onRefresh={load}
            renderRight={(r) => {
              const pc = state.data.latest[r.id];
              const [tone, label] = PAYCHECK_CHIP[pc?.status || "none"];
              return (
                <>
                  {pc && <span className="font-mono text-[10px] text-nex-muted">{pc.pay_period_end}</span>}
                  <Chip tone={tone} data-testid={`fin-paycheck-chip-${r.id}`}>{label}</Chip>
                </>
              );
            }} />
        )}
    </div>
  );
}
