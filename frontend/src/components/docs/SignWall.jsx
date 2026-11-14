import React, { useCallback, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { Lock, LogOut } from "lucide-react";
import { SignList } from "@/components/docs/SignList";

/** Full-screen wall: while any document marked "Lock access until signed" is waiting for this person, nothing else opens.
 *  Uses the regular signing list, so the fill-in-your-details step and every blank work exactly as usual. */
export function SignWall({ api, base, skip, onSignOut }) {
  const [locked, setLocked] = useState(0);
  const check = useCallback(() => api.get(base).then((d) => setLocked(d.locked || 0)).catch(() => {}), [api, base]);
  useEffect(() => { if (!skip) check(); }, [check, skip]);
  useEffect(() => {
    if (skip || !locked) return undefined;
    const t = setInterval(check, 8000);
    return () => clearInterval(t);
  }, [check, locked, skip]);
  if (skip || !locked) return null;
  return createPortal(
    <div data-testid="sign-wall" className="fixed inset-0 z-[9500] bg-[#070b14]/[0.98] backdrop-blur-md overflow-y-auto">
      <div className="max-w-3xl mx-auto px-5 py-10 space-y-6">
        <div className="flex items-start gap-3">
          <Lock className="h-6 w-6 text-red-300 mt-1 shrink-0" />
          <div className="flex-1">
            <h1 className="text-2xl sm:text-3xl text-white font-semibold">Please sign to continue</h1>
            <p className="text-sm text-white/60 mt-1" data-testid="sign-wall-count">{locked} document{locked === 1 ? "" : "s"} must be signed before you can use the site. Open each one below, fill in any details it asks for, and sign. This unlocks on its own when you're done.</p>
          </div>
          {onSignOut && <button type="button" onClick={onSignOut} data-testid="sign-wall-signout" className="inline-flex items-center gap-1 text-xs text-white/50 hover:text-white"><LogOut className="h-3.5 w-3.5" />Sign out</button>}
        </div>
        <SignList api={api} base={base} prefix="sign-wall" onCount={() => check()} />
      </div>
    </div>,
    document.body,
  );
}
