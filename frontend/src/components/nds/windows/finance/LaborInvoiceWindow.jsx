import React from "react";
import { useFloatingWindows } from "@/lib/floatingWindows";
import LaborInvoiceForm from "@/components/nds/windows/finance/LaborInvoiceForm";

/** Invoice a resident's employer from the paycheck roster: employer + week prefilled; pick another employer for a 2nd job. */
export default function LaborInvoiceWindow({ win }) {
  const { closeWindow } = useFloatingWindows();
  const done = () => { window.dispatchEvent(new CustomEvent("fin:paycheck-logged")); closeWindow(win.id); };
  return <div className="p-4"><LaborInvoiceForm prefill={win.payload?.prefill} onDone={done} onCancel={() => closeWindow(win.id)} /></div>;
}
