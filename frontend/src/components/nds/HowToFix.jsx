import React, { useState } from "react";
import axios from "axios";
import { ArrowUpRight, Lightbulb, Loader2, Sparkles, Wand2 } from "lucide-react";
import { useFloatingWindows } from "@/lib/floatingWindows";
import { FIX_GUIDES } from "@/lib/fixGuides";
import { FIX_FLOWS } from "@/lib/fixFlows";

/** "How to fix" under any flag: written numbered steps, a Take me there button, and an AI explanation for anything unusual. */
export function HowToFix({ code, ctx = {}, details = "", testid, children }) {
  const g = FIX_GUIDES[code] || (children ? { title: "This problem", steps: [] } : null);
  const [open, setOpen] = useState(false);
  const [ai, setAi] = useState(null);
  const [busy, setBusy] = useState(false);
  const { openWindow } = useFloatingWindows();
  if (!g) return null;
  const id = testid || `fix-${code}`;
  const target = g.go?.(ctx);
  const guide = g.guide?.(ctx) || (ctx.problemId && FIX_FLOWS[code] ? ["fix_guided", { title: `Fix it with me · ${g.title}`, problemId: ctx.problemId }] : null);
  const ask = async () => {
    setBusy(true);
    try {
      const r = await axios.post(`${process.env.REACT_APP_BACKEND_URL}/api/fix/explain`, { code, title: g.title, details: String(details).slice(0, 2000) },
        { headers: { Authorization: `Bearer ${localStorage.getItem("nex_token")}` } });
      setAi(r.data.steps);
    } catch (e) { setAi([e?.response?.data?.detail || "Couldn't get help right now. Try again in a minute."]); } finally { setBusy(false); }
  };
  return (
    <div data-testid={id} className="text-xs">
      <button type="button" onClick={() => setOpen((o) => !o)} data-testid={`${id}-toggle`} aria-expanded={open}
        className="inline-flex items-center gap-1 font-mono text-[10px] tracking-[0.16em] uppercase text-amber-300 hover:text-amber-200">
        <Lightbulb className="h-3 w-3" /> How to fix {open ? "▲" : "▼"}
      </button>
      {open && (
        <div data-testid={`${id}-panel`} className="mt-2 p-3 border border-amber-400/30 bg-amber-500/[0.05] rounded-sm space-y-2">
          <div className="text-amber-100 font-medium">{g.title}</div>
          <ol data-testid={`${id}-steps`} className="list-decimal pl-4 space-y-1 text-nex-silver/90">{g.steps.map((s) => <li key={s}>{s}</li>)}</ol>
          {ai && <div data-testid={`${id}-ai`} className="pt-2 border-t border-white/10"><div className="font-mono text-[9px] tracking-[0.18em] uppercase text-nex-muted mb-1">For this specific case</div>
            <ol className="list-decimal pl-4 space-y-1 text-nex-silver/90">{ai.map((s) => <li key={s}>{s}</li>)}</ol></div>}
          <div className="flex flex-wrap gap-2 pt-1">
            {guide && <button type="button" onClick={() => openWindow(...guide)} data-testid={`${id}-guide`}
              className="inline-flex items-center gap-1 px-2.5 py-1 border border-emerald-400/60 text-emerald-300 font-mono text-[9px] tracking-[0.16em] uppercase rounded-sm hover:bg-emerald-500/10"><Wand2 className="h-3 w-3" /> Fix it with me</button>}
            {target && <button type="button" onClick={() => openWindow(...target)} data-testid={`${id}-go`}
              className="inline-flex items-center gap-1 px-2.5 py-1 border border-nex-gold/60 text-nex-gold font-mono text-[9px] tracking-[0.16em] uppercase rounded-sm hover:bg-nex-gold/10"><ArrowUpRight className="h-3 w-3" /> Take me there</button>}
            {code === "system_glitch" && ctx.problemId && <button type="button" disabled={busy} data-testid={`${id}-resolve`}
              onClick={async () => { setBusy(true); try { await axios.post(`${process.env.REACT_APP_BACKEND_URL}/api/problems/glitch/${ctx.problemId.split(":")[1]}/resolve`, {}, { headers: { Authorization: `Bearer ${localStorage.getItem("nex_token")}` } }); setAi(["Marked resolved."]); window.dispatchEvent(new Event("problems:changed")); } catch (e) { setAi([e?.response?.data?.detail || "Couldn't resolve"]); } finally { setBusy(false); } }}
              className="inline-flex items-center gap-1 px-2.5 py-1 border border-emerald-400/60 text-emerald-300 font-mono text-[9px] tracking-[0.16em] uppercase rounded-sm hover:bg-emerald-500/10">Mark resolved</button>}
            {!ai && <button type="button" disabled={busy} onClick={ask} data-testid={`${id}-explain`}
              className="inline-flex items-center gap-1 px-2.5 py-1 border border-white/15 text-nex-muted font-mono text-[9px] tracking-[0.16em] uppercase rounded-sm hover:text-nex-silver disabled:opacity-50">
              {busy ? <Loader2 className="h-3 w-3 animate-spin" /> : <Sparkles className="h-3 w-3" />} Explain this case</button>}
            {children}
          </div>
        </div>
      )}
    </div>
  );
}
