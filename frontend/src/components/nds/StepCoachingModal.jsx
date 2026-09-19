import React, { useEffect, useState } from "react";
import axios from "axios";
import { X, ArrowUpRight } from "lucide-react";
import { API } from "@/lib/auth";
import { useNexOs } from "@/lib/nexOs";

/**
 * Tier 2 modal — coaching content on top, live records below.
 * In LIVE mode records are real briefs (click to open in /admin/brief/:id).
 * In SANDBOX mode records are demo placeholders.
 */
export default function StepCoachingModal({ step, verticalId, onClose }) {
  const { mode } = useNexOs();
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    axios.get(`${API}/nex-os/step-records`, { params: { vertical: verticalId, step: step.id, mode } })
      .then((r) => { if (alive) setData(r.data); })
      .catch(() => { if (alive) setData(null); })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [verticalId, step.id, mode]);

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
              STEP {step.id} · COACHING · {mode.toUpperCase()}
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

        {/* Coaching */}
        <div className="p-6 border-b border-nex-navy/8">
          <p className="text-nex-navy/85 leading-relaxed">
            {data?.coaching || step.coaching || "—"}
          </p>
          <div className="mt-4 flex flex-wrap gap-2">
            <span className="nds-pill nds-pill--gold" style={{ padding: "6px 14px" }}>
              Score {data?.score || step.score || 10} / 10
            </span>
            {step.id === "01" && (
              <a
                href="/#friction-audit"
                className="nds-pill nds-pill--live inline-flex items-center gap-1.5"
                style={{ padding: "6px 14px" }}
                data-testid="nds-step-cta"
              >
                + New Brief <ArrowUpRight className="w-3.5 h-3.5" />
              </a>
            )}
          </div>
        </div>

        {/* Records */}
        <div className="flex-1 overflow-y-auto">
          <div className="px-6 pt-5 pb-2 flex items-center justify-between">
            <span className="font-mono text-[0.7rem] tracking-[0.24em] text-nex-navy/50 uppercase">
              // Records at this step
            </span>
            {data?.records?.length > 0 && (
              <span className="font-mono text-[0.65rem] tracking-widest text-nex-navy/40 uppercase">
                {data.records.length} shown
              </span>
            )}
          </div>
          {loading ? (
            <div className="px-6 py-8 font-mono text-sm text-nex-navy/60" data-testid="nds-step-records-loading">
              Loading records…
            </div>
          ) : (
            <div className="pb-4">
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
                    className={`w-full text-left flex items-center justify-between px-6 py-3 border-b border-nex-navy/6 hover:bg-nex-navy/[0.02] no-underline text-nex-navy ${linkable ? "cursor-pointer" : "cursor-default"}`}
                    data-testid={`nds-step-record-${r.id}`}
                  >
                    <div className="min-w-0">
                      <div className="font-medium text-nex-navy truncate">{r.label}</div>
                      <div className="text-xs text-nex-navy/50 truncate">{r.sub}</div>
                    </div>
                    {linkable && <ArrowUpRight className="w-4 h-4 text-nex-navy/40 shrink-0" />}
                  </Tag>
                );
              })}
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
