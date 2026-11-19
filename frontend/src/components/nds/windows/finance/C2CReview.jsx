import React, { useState } from "react";
import { ClipboardCheck } from "lucide-react";
import { toast } from "sonner";
import { finApi, finErr } from "@/lib/financeApi";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useAuth } from "@/lib/auth";
import { AREAS } from "./C2CPills";

const PILLS = [...AREAS, ["portal", "Portal"]];
const when = (iso) => new Date(iso).toLocaleString([], { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
const stop = (e) => e.stopPropagation();

/** Staff Review: tick a pill to make it green for this week (clears Friday midnight); ticked pills never become an NCN. */
export function StaffReviewPill({ r, review = {}, onChange }) {
  const { user } = useAuth();
  const can = ["staff", "super_admin"].includes(user?.role);
  const [busy, setBusy] = useState("");
  const n = Object.keys(review).length;
  const flip = async (k) => {
    setBusy(k);
    try { const d = await finApi.post(`/penalties/c2c/${r.id}/review`, { pill: k, checked: !review[k] }); onChange(d.review); }
    catch (e) { toast.error(finErr(e)); } finally { setBusy(""); }
  };
  return (
    <Popover>
      <PopoverTrigger asChild>
        <span role="button" tabIndex={0} onClick={stop} onKeyDown={stop} data-testid={`c2c-review-${r.id}`} title={`Staff Review: tick pills green for this week${n ? ` · ${n} ticked` : ""}`} aria-label="Staff review"
          className={`inline-flex items-center gap-1 shrink-0 px-2 py-0.5 rounded-sm border font-mono text-[9px] tracking-[0.14em] uppercase cursor-pointer transition-colors ${n ? "border-emerald-400/60 text-emerald-300 hover:bg-emerald-500/15" : "border-white/25 text-white/70 hover:bg-white/10"}`}>
          <ClipboardCheck className="h-3 w-3" /> Rev{n ? ` ${n}` : ""}</span>
      </PopoverTrigger>
      <PopoverContent align="end" onClick={stop} className="w-72 bg-[#0b1220] border-white/15 text-white p-3" data-testid={`c2c-review-menu-${r.id}`}>
        <p className="text-xs font-medium mb-1">Staff review · {r.first_name} {r.last_name}</p>
        <p className="text-[11px] text-white/50 mb-2">A ticked pill shows green and can't become an NCN. All ticks clear Friday at midnight.</p>
        <ul className="space-y-1">{PILLS.map(([k, label]) => {
          const on = !!review[k];
          return (
            <li key={k}>
              <label className={`flex items-start gap-2 px-2 py-1.5 rounded-sm border text-xs ${can ? "cursor-pointer" : "cursor-not-allowed opacity-80"} ${on ? "border-emerald-400/50 bg-emerald-500/10 text-emerald-200" : "border-red-400/40 bg-red-500/[0.07] text-red-200"}`}>
                <input type="checkbox" checked={on} disabled={!can || busy === k} onChange={() => flip(k)} data-testid={`c2c-review-${r.id}-${k}`} className="mt-0.5 accent-emerald-500" />
                <span className="flex-1"><span className="block font-medium">{label}</span>{on && <span className="block text-[10px] text-white/50">by {review[k].by?.name} · {when(review[k].at)}</span>}</span>
              </label>
            </li>);
        })}</ul>
        {!can && <p className="text-[11px] text-white/50 mt-2" data-testid="c2c-review-locked">Only people listed as Staff can tick these.</p>}
      </PopoverContent>
    </Popover>
  );
}
