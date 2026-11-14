import React from "react";
import { ArrowDown, ArrowUp } from "lucide-react";

const ACTS = new Set(["fill", "signature", "initials", "date_signed"]);
const STEP = { fill: "They type it", signature: "Signed at the end", initials: "Added with their signature", date_signed: "Filled when they sign" };

/** Builder step 3: the order the signer is walked through the boxes (auto-filled boxes need nothing from them). */
export function TemplateOrder({ fields, setFields, keyLabel }) {
  const move = (i, dir) => setFields((fs) => { const a = [...fs]; [a[i], a[i + dir]] = [a[i + dir], a[i]]; return a; });
  return (
    <div className="space-y-3" data-testid="tpl-order">
      <p className="text-sm text-nex-silver">This is the order they're asked for each box. Use the arrows to change it.</p>
      {!fields.length ? <p className="text-xs text-nex-muted" data-testid="tpl-order-empty">No boxes yet. Their signature goes on the certificate page.</p> : (
        <ol className="space-y-1.5">
          {fields.map((f, i) => (
            <li key={f.id} data-testid={`tpl-order-row-${f.id}`} className="flex items-center gap-3 px-3 py-2 border border-white/10 rounded-sm">
              <span className="w-6 text-xs font-mono text-nex-gold">{i + 1}</span>
              <span className="flex-1 min-w-0">
                <span className="block text-sm text-nex-silver truncate">{f.key === "fill" ? f.label || "Custom text" : keyLabel(f.key)}</span>
                <span className="block text-[11px] text-nex-muted">Page {f.page + 1} · {ACTS.has(f.key) ? STEP[f.key] : "Filled in from their profile"}</span>
              </span>
              <button type="button" disabled={i === 0} onClick={() => move(i, -1)} data-testid={`tpl-order-up-${f.id}`} className="p-1 text-nex-muted hover:text-nex-gold disabled:opacity-30"><ArrowUp className="h-3.5 w-3.5" /></button>
              <button type="button" disabled={i === fields.length - 1} onClick={() => move(i, 1)} data-testid={`tpl-order-down-${f.id}`} className="p-1 text-nex-muted hover:text-nex-gold disabled:opacity-30"><ArrowDown className="h-3.5 w-3.5" /></button>
            </li>))}
        </ol>)}
    </div>
  );
}
