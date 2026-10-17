import React from "react";
import { useFloatingWindows } from "@/lib/floatingWindows";
import PaycheckForm from "@/components/nds/windows/finance/PaycheckForm";

/** Staff "Log paycheck" in its own window; saving closes it and refreshes Paycheck Intake. */
export default function PaycheckFormWindow({ win }) {
  const { closeWindow } = useFloatingWindows();
  const done = () => {
    window.dispatchEvent(new CustomEvent("fin:paycheck-logged"));
    if (win.id === "tab-main") { window.close(); return; }
    closeWindow(win.id);
  };
  return <div className="p-4"><PaycheckForm residentId={win.payload?.residentId} onDone={done} onCancel={() => closeWindow(win.id)} /></div>;
}
