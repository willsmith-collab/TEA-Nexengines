import React, { useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { reApi, errMsg } from "@/lib/residentApi";
import { ReviewCard } from "./reviewParts";

export default function ReviewsTab({ resident }) {
  const [rows, setRows] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => {
    reApi.get(`/residents/${resident.id}/reviews`).then((d) => setRows(d.reviews)).catch((e) => setErr(errMsg(e)));
  }, [resident.id]);
  if (err) return <p data-testid="reviews-tab-error" className="text-sm text-red-300">{err}</p>;
  if (!rows) return <div className="flex items-center gap-2 text-nex-muted"><Loader2 className="h-4 w-4 animate-spin" /> Loading reviews…</div>;
  return (
    <div data-testid="reviews-tab" className="space-y-3">
      <p className="text-[11px] text-nex-muted">Weekly touchpoint reviews. Run a new review from the Pillar Board.</p>
      {rows.length ? <ul className="space-y-3">{rows.map((r) => <ReviewCard key={r.id} r={r} />)}</ul>
        : <p data-testid="reviews-tab-empty" className="text-sm text-nex-muted">No reviews yet.</p>}
    </div>
  );
}
