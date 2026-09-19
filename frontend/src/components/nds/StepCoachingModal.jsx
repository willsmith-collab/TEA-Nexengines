import React, { useEffect, useState } from "react";
import axios from "axios";
import { X, ArrowUpRight } from "lucide-react";
import { API } from "@/lib/auth";

/**
 * Tier 2 modal — coaching content on top, live records below.
 * Fetches /api/nex-os/step-records?vertical=&step= on mount.
 */
export default function StepCoachingModal({ step, verticalId, onClose }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    axios.get(`${API}/nex-os/step-records`, { params: { vertical: verticalId, step: step.id } })
      .then((r) => { if (alive) setData(r.data); })
      .catch(() => { if (alive) setData(null); })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [verticalId, step.id]);

  // ESC key + scroll lock
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = prev;
    };
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-50 grid place-items-center p-4 bg-black/60 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      data-testid="nds-step-modal"
      onClick={onClose}
    >
      <div
        className="nds-card w-full max-w-2xl max-h-[85vh] flex flex-col"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-start justify-between p-6 border-b border-nex-navy/10">
          <div>
            <div className="font-mono text-[0.7rem] tracking-[0.24em] text-nex-navy/50 uppercase">
              STEP {step.id} · COACHING
            </div>
            <div className="font-serif text-2xl font-bold text-nex-navy mt-1">
              {step.title}
            </div>
          </div>
          <button
            type="button"
            data-testid="nds-step-modal-close"
            onClick={onClose}
            className="w-9 h-9 grid place-items-center border border-nex-navy/15 hover:border-nex-navy/50 text-nex-navy transition-colors"
            aria-label="Close"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Coaching content */}
        <div className="p-6 border-b border-nex-navy/8">
          <p className="text-nex-navy/85 leading-relaxed">
            {data?.coaching || step.coaching || "—"}
          </p>
          <div className="mt-4 flex flex-wrap gap-2">
            <span className="nds-pill nds-pill--gold" style={{ padding: "6px 14px" }}>
              Score {data?.score || step.score || 10} / 10
            </span>
            <button
              type="button"
              className="nds-pill nds-pill--live"
              style={{ padding: "6px 14px" }}
              data-testid="nds-step-cta"
            >
              {data?.cta || step.cta || "Open"} <ArrowUpRight className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>

        {/* Live records */}
        <div className="flex-1 overflow-y-auto">
          <div className="px-6 pt-5 pb-2 font-mono text-[0.7rem] tracking-[0.24em] text-nex-navy/50 uppercase">
            // Live records at this step
          </div>
          {loading ? (
            <div className="px-6 py-8 font-mono text-sm text-nex-navy/60" data-testid="nds-step-records-loading">
              Loading records…
            </div>
          ) : (
            <div className="pb-4">
              {(data?.records || []).map((r) => (
                <div
                  key={r.id}
                  className="flex items-center justify-between px-6 py-3 border-b border-nex-navy/6 hover:bg-nex-navy/[0.02]"
                  data-testid={`nds-step-record-${r.id}`}
                >
                  <div className="min-w-0">
                    <div className="font-medium text-nex-navy truncate">{r.label}</div>
                    <div className="text-xs text-nex-navy/50 truncate">{r.sub}</div>
                  </div>
                  <ArrowUpRight className="w-4 h-4 text-nex-navy/40 shrink-0" />
                </div>
              ))}
              {(!data?.records || data.records.length === 0) && (
                <div className="px-6 py-8 font-mono text-sm text-nex-navy/60" data-testid="nds-step-records-empty">
                  No records at this step yet.
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
