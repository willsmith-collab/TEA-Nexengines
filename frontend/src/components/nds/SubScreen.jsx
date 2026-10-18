import React, { useState } from "react";
import { createPortal } from "react-dom";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useBackHandler } from "@/lib/backStack";

/** Phone sub-screen: its own full screen with Back (and optional Complete), swipe-from-edge goes back. */
export function SubScreen({ title, onBack, onComplete, completeLabel = "Complete", completeDisabled, children, testid = "sub-screen" }) {
  useBackHandler(onBack);
  return createPortal(
    <div data-testid={testid} className="fixed inset-0 z-[48] bg-[#0B1220] text-nex-silver flex flex-col animate-in fade-in slide-in-from-right-4 duration-200">
      <header className="flex items-center gap-1 pl-1 pr-3 border-b border-white/10 bg-white/[0.03] pt-[env(safe-area-inset-top)]">
        <button type="button" onClick={onBack} data-testid={`${testid}-back`} className="h-11 px-2 inline-flex items-center gap-1 font-mono text-[0.6rem] uppercase tracking-[0.18em] text-nex-chrome hover:text-nex-gold">
          <ChevronLeft className="w-5 h-5" /> Back
        </button>
        <div data-testid={`${testid}-title`} className="flex-1 min-w-0 truncate font-semibold text-sm">{title}</div>
      </header>
      <div className="phone-screen flex-1 min-h-0 min-w-0 overflow-y-auto overflow-x-hidden overscroll-contain touch-pan-y p-4 space-y-4">{children}</div>
      {onComplete && (
        <footer className="border-t border-white/10 p-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
          <button type="button" disabled={completeDisabled} onClick={onComplete} data-testid={`${testid}-complete`}
            className="w-full py-3 rounded-sm bg-nex-gold text-black font-mono text-xs uppercase tracking-[0.2em] font-semibold disabled:opacity-40">{completeLabel}</button>
        </footer>
      )}
    </div>,
    document.body,
  );
}

/** List of big buttons, each opening its own sub-screen. items: [{ id, label, sub }] */
export function PhoneMenu({ items, onPick, testid = "phone-menu" }) {
  return (
    <div data-testid={testid} className="divide-y divide-white/5 border border-white/10 rounded-sm">
      {items.map((it) => (
        <button key={it.id} type="button" onClick={() => onPick(it.id)} data-testid={`${testid}-${it.id}`}
          className="w-full min-w-0 flex items-center gap-3 px-4 py-3.5 text-left hover:bg-nex-gold/5 active:bg-nex-gold/10 transition-colors">
          <span className="flex-1 min-w-0">
            <span className="block text-sm text-nex-silver font-medium truncate">{it.label}</span>
            {it.sub != null && it.sub !== "" && <span className="block text-xs text-nex-muted truncate">{it.sub}</span>}
          </span>
          <ChevronRight className="h-4 w-4 text-nex-muted shrink-0" />
        </button>
      ))}
    </div>
  );
}

/** Phone: menu of sections, each its own screen. sections: [{ id, label, sub, node, complete }] */
export function PhoneSections({ sections, testid = "phone-sections", initial = null }) {
  const [open, setOpen] = useState(initial);
  const cur = sections.find((s) => s.id === open);
  return (
    <>
      <PhoneMenu items={sections} onPick={setOpen} testid={testid} />
      {cur && <SubScreen title={cur.label} onBack={() => setOpen(null)} onComplete={cur.complete ? () => setOpen(null) : undefined} testid={`${testid}-screen`}>{cur.node}</SubScreen>}
    </>
  );
}
