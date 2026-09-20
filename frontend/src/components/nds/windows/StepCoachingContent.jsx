/**
 * StepCoachingContent — coaching + records for a 10-Step tile, rendered
 * inside a FloatingWindow (non-blocking, drag-anywhere). Replaces the old
 * scrim-backed StepCoachingModal.
 *
 * Payload shape: { step: {id,title,coaching,score}, verticalId }
 */
import React, { useEffect, useState } from "react";
import axios from "axios";
import { ArrowUpRight, Plus } from "lucide-react";
import { API } from "@/lib/auth";
import { useNexOs } from "@/lib/nexOs";
import { useNdsEditor } from "@/lib/ndsEditor";

export default function StepCoachingContent({ win }) {
  const { mode } = useNexOs();
  const { fireTileAction } = useNdsEditor();
  const { step, verticalId } = win.payload || {};
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!step || !verticalId) return;
    let alive = true;
    setLoading(true);
    axios.get(`${API}/nex-os/step-records`, { params: { vertical: verticalId, step: step.id, mode } })
      .then((r) => { if (alive) setData(r.data); })
      .catch(() => { if (alive) setData(null); })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [verticalId, step?.id, mode]);

  if (!step) return null;

  return (
    <div className="flex flex-col text-nex-silver">
      {/* Coaching */}
      <div className="p-5 border-b border-white/10">
        <div className="font-mono text-[0.6rem] tracking-[0.24em] text-nex-muted uppercase">
          Step {step.id} · Coaching · {mode.toUpperCase()}
        </div>
        <div className="font-serif text-lg font-bold text-nex-silver mt-1">{step.title}</div>
        <p className="text-nex-silver/85 leading-relaxed text-sm mt-3">
          {data?.coaching || step.coaching || "—"}
        </p>
        <div className="mt-4 flex flex-wrap gap-2">
          <span className="nds-pill nds-pill--gold" style={{ padding: "5px 12px", fontSize: "0.6rem" }}>
            Score {data?.score || step.score || 10} / 10
          </span>
          {step.id === "01" && (
            <button
              type="button"
              onClick={() => fireTileAction({ kind: "brief_intake", title: "New Friction Audit Brief" })}
              className="nds-pill nds-pill--live inline-flex items-center gap-1.5"
              style={{ padding: "5px 12px", fontSize: "0.6rem" }}
              data-testid="nds-step-cta"
            >
              <Plus className="w-3 h-3" /> New Brief
            </button>
          )}
        </div>
      </div>

      {/* Records */}
      <div className="flex-1 min-h-0">
        <div className="px-5 pt-4 pb-2 flex items-center justify-between">
          <span className="font-mono text-[0.6rem] tracking-[0.24em] text-nex-muted uppercase">
            // Records at this step
          </span>
          {data?.records?.length > 0 && (
            <span className="font-mono text-[0.55rem] tracking-widest text-nex-muted uppercase">
              {data.records.length} shown
            </span>
          )}
        </div>
        {loading ? (
          <div className="px-5 py-6 font-mono text-xs text-nex-muted" data-testid="nds-step-records-loading">
            Loading records…
          </div>
        ) : (
          <div className="pb-3">
            {(data?.records || []).map((r) => {
              const linkable = mode === "live" && r.brief_id;
              const Tag = linkable ? "a" : "div";
              const props = linkable
                ? { href: `/admin/brief/${r.brief_id}`, target: "_blank", rel: "noopener noreferrer" }
                : {};
              return (
                <Tag
                  key={r.id}
                  {...props}
                  className={`w-full text-left flex items-center justify-between px-5 py-2.5 border-b border-white/5 hover:bg-white/[0.03] no-underline text-nex-silver ${linkable ? "cursor-pointer" : "cursor-default"}`}
                  data-testid={`nds-step-record-${r.id}`}
                >
                  <div className="min-w-0">
                    <div className="font-medium text-nex-silver truncate text-sm">{r.label}</div>
                    <div className="text-[0.7rem] text-nex-muted truncate">{r.sub}</div>
                  </div>
                  {linkable && <ArrowUpRight className="w-3.5 h-3.5 text-nex-muted shrink-0" />}
                </Tag>
              );
            })}
            {(!data?.records || data.records.length === 0) && (
              <div className="px-5 py-6 font-mono text-xs text-nex-muted" data-testid="nds-step-records-empty">
                No records at this step yet.
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
