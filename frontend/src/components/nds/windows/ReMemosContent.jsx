import React, { useState } from "react";
import { ArrowLeft } from "lucide-react";
import { ResidentPicker } from "@/components/nds/windows/resident/ResidentPicker";
import MemoBoardTab from "@/components/nds/windows/resident/MemoBoardTab";

export default function ReMemosContent() {
  const [res, setRes] = useState(null);
  return (
    <div data-testid="re-memos-content" className="h-full overflow-y-auto p-5 space-y-4">
      {res ? (
        <>
          <button type="button" onClick={() => setRes(null)} data-testid="re-memos-back" className="inline-flex items-center gap-1 font-mono text-[10px] tracking-[0.22em] uppercase text-nex-gold"><ArrowLeft className="h-3.5 w-3.5" /> Residents</button>
          <h3 data-testid="re-memos-resident" className="text-lg font-semibold text-nex-silver">{res.first_name} {res.last_name}</h3>
          <MemoBoardTab resident={res} manage />
        </>
      ) : <ResidentPicker prefKey="memos" onPick={setRes} testid="re-memos-picker" />}
    </div>
  );
}
