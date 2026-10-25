import React, { useState } from "react";
import axios from "axios";
import { AlertTriangle, Archive, CheckCircle2, Copy, Landmark, Pencil, Scale, Trash2, TrendingDown, UserX } from "lucide-react";
import { toast } from "sonner";
import { finApi, finErr, money } from "@/lib/financeApi";
import { useFloatingWindows } from "@/lib/floatingWindows";
import { btnGold, btnGreen, Chip, Empty, ErrorBox, Loading, useLoad } from "@/components/nds/windows/finance/parts";
import { SOURCE_WINDOW } from "@/components/nds/windows/finance/flow/TxnDetail";
import { PaycheckInline } from "@/components/nds/windows/finance/flow/PaycheckInline";

const ARCHIVE_KIND = { paychecks: "paychecks", rent_roll: "rent_roll", invoices: "invoices" };
export const arc = (kind, action, body) => axios.post(`${process.env.REACT_APP_BACKEND_URL}/api/archive/items/${kind}/${action}`, body, { headers: { Authorization: `Bearer ${localStorage.getItem("nex_token")}` } });
/** Paychecks / ledger lines go through the finance remover (handles archived residents' Archived Funds); others via the archive center. */
const remove = async ([kind, ids], action, notes) => {
  if (kind === "paychecks" || kind === "ledger") return finApi.post("/statements/records/remove", { kind, ids, action, note: notes });
  const r = await arc(kind, "archive", { ids, notes });
  if (!r.data.archived && action === "archive") throw new Error("Nothing was archived — it may already be archived");
  if (action === "delete" && !(await arc(kind, "delete", { ids })).data.deleted) throw new Error("Nothing was deleted");
  return r;
};
/** What an alert's Archive / Delete act on: its ledger lines, or its source record. */
const target = (x) => (["archived", "negative"].includes(x.kind) ? null : x.kind === "duplicate" ? ["ledger", x.txn_ids.slice(1)] : x.txn_ids?.length ? ["ledger", x.txn_ids] : x.source && ARCHIVE_KIND[x.source.collection] ? [ARCHIVE_KIND[x.source.collection], [x.source.id]] : null);

const KIND = { vendor_variance: ["Vendor check difference", Scale, "yellow"], duplicate: ["Possible duplicate", Copy, "orange"], split: ["Split doesn't add up", Scale, "yellow"], negative: ["Below $0", TrendingDown, "red"],
  archived: ["Archived resident", UserX, "purple"], clearinghouse: ["Clearinghouse", Landmark, "blue"], overdue: ["Overdue", AlertTriangle, "red"] };

function Item({ x, onOpen, onReviewed }) {
  const [label, Icon, tone] = KIND[x.kind];
  const [busy, setBusy] = useState(false);
  const { openWindow } = useFloatingWindows();
  const review = async () => {
    const note = window.prompt("Mark as reviewed: anything to note? (optional)", "") ?? null;
    if (note === null) return;
    setBusy(true);
    try { await finApi.post("/flow/review", { key: x.key, note }); toast.success("Marked as reviewed"); onReviewed(); } catch (e) { toast.error(finErr(e)); } finally { setBusy(false); }
  };
  const [editing, setEditing] = useState(false);
  const tg = target(x);
  const what = tg ? (tg[0] === "ledger" ? `${tg[1].length} ledger line${tg[1].length > 1 ? "s" : ""}` : `this ${tg[0].replace("_", " ").replace(/s$/, "")} record`) : "";
  const doArchive = async () => {
    const note = window.prompt(`Archive ${what}? It comes out of balances and this alert goes away. Reason (optional):`, "");
    if (note === null) return;
    setBusy(true);
    try { await remove(tg, "archive", note || "Archived from Needs attention"); toast.success("Archived"); onReviewed(); } catch (e) { toast.error(finErr(e)); } finally { setBusy(false); }
  };
  const doDelete = async () => {
    if (window.prompt(`Permanently delete ${what}? Type DELETE to confirm.`, "") !== "DELETE") return;
    setBusy(true);
    try { await remove(tg, "delete", "Deleted from Needs attention"); toast.success("Deleted"); onReviewed(); }
    catch (e) { toast.error(finErr(e)); } finally { setBusy(false); }
  };
  const canEdit = x.source?.collection === "paychecks" || x.txn_ids?.length;
  return (
    <div data-testid={`flow-att-${x.kind}`} className="p-4 rounded-md border border-white/10 bg-white/[0.02] space-y-3">
      <div className="flex items-start gap-3">
        <Icon className="h-4 w-4 mt-0.5 text-nex-gold shrink-0" />
        <div className="flex-1 min-w-0"><div className="text-nex-silver font-medium">{x.title}</div><div className="text-xs text-nex-muted line-clamp-2" title={x.detail}>{[x.resident_name, x.detail].filter(Boolean).join(" · ")}</div></div>
        <Chip tone={tone}>{label}</Chip>
      </div>
      <div className="flex flex-wrap gap-2">
        {(x.txn_ids || []).map((id, n) => <button key={id} type="button" onClick={() => onOpen(id)} data-testid={`flow-att-open-${id}`} className={btnGold}>{x.txn_ids.length > 1 ? `Entry ${n + 1}` : "See where it came from"}</button>)}
        {x.source && SOURCE_WINDOW[x.source.collection] && <button type="button" onClick={() => openWindow(SOURCE_WINDOW[x.source.collection])} data-testid="flow-att-source" className={btnGold}>Open record</button>}
        {canEdit && <button type="button" disabled={busy} onClick={() => (x.source?.collection === "paychecks" ? setEditing(!editing) : onOpen(x.txn_ids[0]))} data-testid="flow-att-edit" className={`${btnGold} inline-flex items-center gap-1`}><Pencil className="h-3 w-3" /> Edit</button>}
        {tg && <button type="button" disabled={busy} onClick={doArchive} data-testid="flow-att-archive" className={`${btnGold} inline-flex items-center gap-1`}><Archive className="h-3 w-3" /> Archive</button>}
        {tg && <button type="button" disabled={busy} onClick={doDelete} data-testid="flow-att-delete" className="px-3 py-1.5 rounded-sm border border-red-400/40 text-red-300 font-mono text-[10px] uppercase tracking-[0.14em] inline-flex items-center gap-1 hover:bg-red-500/10"><Trash2 className="h-3 w-3" /> Delete</button>}
        <button type="button" disabled={busy} onClick={review} data-testid="flow-att-review" className={`${btnGreen} ml-auto inline-flex items-center gap-1`}><CheckCircle2 className="h-3 w-3" /> It's fine</button>
      </div>
      {editing && <PaycheckInline pid={x.source.id} startOpen onDone={() => { setEditing(false); onReviewed(); }} />}
    </div>
  );
}

/** Everything that looks out of place this month, with a way into each entry. */
export function AttentionList({ params, onOpen, onChanged }) {
  const [state, load] = useLoad(() => finApi.get("/flow/attention", params), []);
  const [kind, setKind] = useState("all");
  if (state.loading && !state.data) return <Loading testid="flow-att-loading" label="Checking…" />;
  if (state.error) return <ErrorBox testid="flow-att-error" error={state.error} onRetry={load} />;
  const items = state.data.items;
  if (!items.length) return <Empty testid="flow-att-empty">Nothing looks out of place in this period.</Empty>;
  const counts = items.reduce((a, x) => ({ ...a, [x.kind]: (a[x.kind] || 0) + 1 }), {});
  const shown = kind === "all" ? items : items.filter((x) => x.kind === kind);
  const total = shown.reduce((s, x) => s + Math.abs(x.amount || 0), 0);
  return (
    <div className="space-y-4" data-testid="flow-attention">
      <div className="flex flex-wrap gap-1.5">{[["all", `All · ${items.length}`], ...Object.keys(KIND).filter((k) => counts[k]).map((k) => [k, `${KIND[k][0]} · ${counts[k]}`])].map(([k, l]) => (
        <button key={k} type="button" onClick={() => setKind(k)} data-testid={`flow-att-filter-${k}`} className={`px-2.5 py-1 rounded-full border font-mono text-[9px] tracking-[0.16em] uppercase ${kind === k ? "border-nex-gold text-nex-gold bg-nex-gold/10" : "border-white/10 text-nex-muted"}`}>{l}</button>))}</div>
      <p className="text-xs text-nex-muted">{shown.length} item{shown.length === 1 ? "" : "s"} · {money(total)} involved</p>
      <div className="grid gap-3 lg:grid-cols-2">{shown.map((x) => <Item key={x.key} x={x} onOpen={onOpen} onReviewed={() => { load(); onChanged(); }} />)}</div>
    </div>
  );
}
