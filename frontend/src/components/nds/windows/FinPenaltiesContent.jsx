import React from "react";
import { Gavel } from "lucide-react";
import { finApi } from "@/lib/financeApi";
import { ErrorBox, FinRoster, Loading, useLoad, useView } from "@/components/nds/windows/finance/parts";
import { PillFilter } from "@/components/nds/windows/finance/PillFilter";
import FinPenaltiesDetail from "@/components/nds/windows/finance/FinPenaltiesDetail";
import { C2CPills, PortalPill, redCount, TextPill } from "@/components/nds/windows/finance/C2CPills";
import { PickBox, WarnBar } from "@/components/nds/windows/finance/C2CWarn";
import { StaffReviewPill } from "@/components/nds/windows/finance/C2CReview";

export default function FinPenaltiesContent() {
  const [view, setView] = useView("penalties_view");
  const [selected, setSelected] = React.useState(null);
  const [show, setShow] = React.useState(() => { try { return JSON.parse(localStorage.getItem("ncn_pill_filter") || "[]"); } catch { return []; } });
  const pick = (v) => { setShow(v); localStorage.setItem("ncn_pill_filter", JSON.stringify(v)); };
  const on = (k) => !show.length || show.includes(k);
  const [state, load] = useLoad(() => Promise.all([finApi.get("/residents", { status: view }), finApi.get("/penalties", { status: "issued" })])
    .then(([r, p]) => {
      const open = {};
      p.penalties.forEach((x) => { open[x.resident_id] = (open[x.resident_id] || 0) + 1; });
      return { ...r, open };
    }), [view]);
  const ids = (state.data?.residents || []).map((x) => x.id).join(",");
  const [areas, setAreas] = React.useState({});
  const [picked, setPicked] = React.useState([]);
  const toggle = (id) => setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id]));
  const redIds = (state.data?.residents || []).filter((r) => areas[r.id] && redCount(r, areas[r.id], state.data.open[r.id] || 0) > 0).map((r) => r.id);
  const loadAreas = React.useCallback(() => { if (ids) finApi.get("/penalties/c2c", { rids: ids }).then((d) => setAreas(d.areas)).catch(() => {}); }, [ids]);
  React.useEffect(() => { loadAreas(); }, [loadAreas]);
  React.useEffect(() => {  // something got fixed in another window: refresh the pills
    const again = () => { load(); loadAreas(); };
    const evs = ["fin:paycheck-logged", "docs:changed", "focus"];
    evs.forEach((ev) => window.addEventListener(ev, again));
    return () => evs.forEach((ev) => window.removeEventListener(ev, again));
  }, [load, loadAreas]);

  if (selected) return <FinPenaltiesDetail resident={selected} onBack={() => { setSelected(null); load(); }} />;
  return (
    <div data-testid="fin-penalties-content" className="flex flex-col h-full">
      {state.loading && !state.data ? <Loading testid="fin-penalties-loading" label="Loading penalties…" />
        : state.error ? <ErrorBox testid="fin-penalties-error" error={state.error} onRetry={load} />
        : (<>
          <PillFilter value={show} onChange={pick} />
          {view === "active" && <WarnBar picked={picked} redIds={redIds} setPicked={setPicked} />}
          <FinRoster prefix="fin-penalties" icon={Gavel} view={view} setView={setView} counts={state.data.counts}
            residents={state.data.residents} onOpen={setSelected} onRefresh={load}
            nameExtra={(r) => <div className="flex items-center gap-2.5 max-w-[860px]">{view === "active" && <PickBox r={r} on={picked.includes(r.id)} toggle={toggle} />}<div className="hidden md:block"><C2CPills r={r} a={areas[r.id]} open={state.data.open[r.id] || 0} onNcn={setSelected} show={show} /></div>{areas[r.id] && on("portal") && <PortalPill r={r} seen={areas[r.id].portal_seen} review={areas[r.id].review} />}{on("sms") && <TextPill r={r} state={areas[r.id]?.sms_state} onSent={() => { load(); loadAreas(); }} />}</div>} owedOf={(r) => Math.max(-(r.balances?.penalty || 0), 0)}
            worstOf={(r) => redCount(r, areas[r.id], state.data.open[r.id] || 0, show)} renderRight={() => null}
            beforeOpen={(r) => areas[r.id] && <StaffReviewPill r={r} review={areas[r.id].review} onChange={(rev) => setAreas((x) => ({ ...x, [r.id]: { ...x[r.id], review: rev } }))} />} />
        </>)}
    </div>
  );
}
