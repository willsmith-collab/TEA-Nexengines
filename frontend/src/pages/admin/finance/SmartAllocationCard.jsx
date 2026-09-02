import React, { useCallback, useEffect, useState } from "react";
import { apiClient, formatApiError, useAuth } from "@/lib/auth";
import { fmtUsd } from "./FinanceLayout";
import { Loader2, Sliders, DollarSign, Percent, Wallet } from "lucide-react";
import { toast } from "sonner";

/**
 * SmartAllocationCard
 * -------------------
 * Planning-layer widget on the Distributions page. Given the year's
 * revenue, splits it into three target buckets — Operating (master),
 * Growth, Reserve.
 *
 * Two modes:
 *   • Percent  → three sliders that always sum to 100 %. When the
 *     partner drags one, the OTHER two are rescaled proportionally
 *     (weighted by their current share) so the total stays locked at
 *     100. Operating is the anchor bucket and is highlighted "master".
 *   • Dollars  → three free-form dollar inputs. Not constrained to
 *     revenue — the card shows the delta so the partner can see
 *     unallocated headroom or over-allocation.
 *
 * All writes are partner-gated. Config is persisted to a single
 * `allocation_config` row so refresh + reload retain the target.
 */
const KEYS = ["operating", "growth", "reserve"];
const LABELS = { operating: "Operating", growth: "Growth", reserve: "Reserve" };

const SmartAllocationCard = ({ revenue = 0 }) => {
  const { user } = useAuth();
  const [cfg, setCfg] = useState(null);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    try {
      const { data } = await apiClient.get("/finance/allocation-config");
      setCfg(data);
    } catch (err) { toast.error(formatApiError(err)); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const persist = useCallback(async (next) => {
    if (!user?.is_partner) return;
    setSaving(true);
    try {
      await apiClient.patch("/finance/allocation-config", {
        mode:              next.mode,
        operating_pct:     next.operating_pct,
        growth_pct:        next.growth_pct,
        reserve_pct:       next.reserve_pct,
        operating_dollars: next.operating_dollars,
        growth_dollars:    next.growth_dollars,
        reserve_dollars:   next.reserve_dollars,
      });
    } catch (err) { toast.error(formatApiError(err)); }
    finally { setSaving(false); }
  }, [user]);

  if (!cfg) {
    return (
      <div className="card-industrial p-6 mb-6">
        <Loader2 size={16} className="animate-spin text-nex-gold" />
      </div>
    );
  }

  const isPartner = !!user?.is_partner;

  // ────────────── Percent-mode helpers ──────────────
  // When the partner drags one slider, distribute the delta across the
  // OTHER two buckets proportionally to their current values. Guarantees
  // total = 100 at all times without any of them going negative.
  const rebalancePct = (changedKey, newValue) => {
    const others = KEYS.filter((k) => k !== changedKey);
    const currentOthers = others.map((k) => cfg[`${k}_pct`]);
    const remaining = 100 - newValue;
    const otherSum = currentOthers.reduce((a, b) => a + b, 0);
    let next = { ...cfg, [`${changedKey}_pct`]: newValue };
    if (otherSum <= 0) {
      // Edge case: both other buckets were 0. Split remaining evenly.
      const half = remaining / 2;
      next[`${others[0]}_pct`] = half;
      next[`${others[1]}_pct`] = half;
    } else {
      others.forEach((k, i) => {
        const share = currentOthers[i] / otherSum;
        next[`${k}_pct`] = Math.max(0, +(remaining * share).toFixed(2));
      });
    }
    // Rounding correction so the trio sums to EXACTLY 100
    const total = next.operating_pct + next.growth_pct + next.reserve_pct;
    if (Math.abs(total - 100) > 0.01) {
      // Push the rounding pennies onto Operating so the master bucket absorbs drift
      next.operating_pct = +(next.operating_pct + (100 - total)).toFixed(2);
    }
    setCfg(next);
    persist(next);
  };

  const setDollars = (key, value) => {
    const next = { ...cfg, [`${key}_dollars`]: Math.max(0, Number(value) || 0) };
    setCfg(next);
    persist(next);
  };

  const setMode = (mode) => {
    const next = { ...cfg, mode };
    setCfg(next);
    persist(next);
  };

  // ────────────── Derived numbers ──────────────
  const allocated = KEYS.reduce((acc, k) => {
    acc[k] = cfg.mode === "percent"
      ? revenue * (cfg[`${k}_pct`] / 100)
      : cfg[`${k}_dollars`];
    return acc;
  }, {});
  const allocatedTotal = allocated.operating + allocated.growth + allocated.reserve;
  const delta = revenue - allocatedTotal;
  const pctSum = cfg.operating_pct + cfg.growth_pct + cfg.reserve_pct;

  return (
    <div className="card-industrial corner-tick p-5 mb-6" data-testid="smart-allocation-card">
      <div className="flex items-center justify-between mb-4 flex-wrap gap-2">
        <div className="flex items-center gap-2">
          <Sliders size={16} className="text-nex-gold" />
          <div className="mono-label">// SMART ALLOCATION ENGINE</div>
          {saving && <Loader2 size={12} className="animate-spin text-nex-muted" />}
        </div>
        <div className="flex items-center gap-1 border border-nex-border">
          <ModeButton active={cfg.mode === "percent"} onClick={() => setMode("percent")} disabled={!isPartner} testid="allocation-mode-percent">
            <Percent size={11} /> Percent
          </ModeButton>
          <ModeButton active={cfg.mode === "dollars"} onClick={() => setMode("dollars")} disabled={!isPartner} testid="allocation-mode-dollars">
            <DollarSign size={11} /> Dollars
          </ModeButton>
        </div>
      </div>

      {!isPartner && (
        <p className="mono-body text-[10px] uppercase tracking-widest text-nex-muted mb-3">
          Read-only · only partners can edit allocation targets
        </p>
      )}

      <div className="grid md:grid-cols-3 gap-4">
        {KEYS.map((k) => (
          <Bucket
            key={k}
            keyName={k}
            label={LABELS[k]}
            isMaster={k === "operating"}
            mode={cfg.mode}
            pct={cfg[`${k}_pct`]}
            dollars={cfg[`${k}_dollars`]}
            allocated={allocated[k]}
            disabled={!isPartner}
            onPctChange={(v) => rebalancePct(k, Number(v))}
            onDollarChange={(v) => setDollars(k, v)}
          />
        ))}
      </div>

      {/* Live footer with revenue-locked math */}
      <div className="mt-5 pt-5 border-t border-nex-border/60 grid grid-cols-2 md:grid-cols-4 gap-3">
        <FootMetric label="Revenue"            value={fmtUsd(revenue)} testid="allocation-revenue" />
        <FootMetric label="Allocated"          value={fmtUsd(allocatedTotal)} testid="allocation-total" />
        <FootMetric
          label="Unallocated"
          value={fmtUsd(delta)}
          tone={cfg.mode === "dollars" && delta < 0 ? "red" : delta > 0.01 ? "gold" : "muted"}
          testid="allocation-delta"
        />
        <FootMetric
          label={cfg.mode === "percent" ? "% Sum" : "Locked to Revenue"}
          value={cfg.mode === "percent" ? `${pctSum.toFixed(2)} %` : "$ mode"}
          tone={cfg.mode === "percent" && Math.abs(pctSum - 100) > 0.05 ? "red" : "muted"}
          testid="allocation-pct-sum"
        />
      </div>
    </div>
  );
};

const ModeButton = ({ active, onClick, disabled, children, testid }) => (
  <button
    type="button"
    onClick={onClick}
    disabled={disabled}
    data-testid={testid}
    className={`px-3 py-2 mono-body text-[10px] uppercase tracking-widest flex items-center gap-1.5 transition-colors ${
      active ? "bg-nex-gold text-black" : "text-nex-chrome hover:text-nex-silver"
    } disabled:opacity-40 disabled:cursor-not-allowed`}
  >
    {children}
  </button>
);

const Bucket = ({ keyName, label, isMaster, mode, pct, dollars, allocated, disabled, onPctChange, onDollarChange }) => (
  <div className={`p-4 border ${isMaster ? "border-nex-gold/60 bg-nex-gold/[0.03]" : "border-nex-border bg-black/20"}`}>
    <div className="flex items-center justify-between mb-3">
      <div className="flex items-center gap-2">
        <Wallet size={13} className={isMaster ? "text-nex-gold" : "text-nex-chrome"} />
        <span className={`mono-label !text-[9px] ${isMaster ? "text-nex-gold" : ""}`}>
          {label.toUpperCase()}
        </span>
        {isMaster && <span className="mono-body text-[8px] uppercase tracking-widest px-1.5 py-0.5 bg-nex-gold text-black">MASTER</span>}
      </div>
      <span className="mono-body text-[10px] text-nex-muted">{keyName}</span>
    </div>

    {mode === "percent" ? (
      <>
        <input
          type="range"
          min="0"
          max="100"
          step="0.5"
          value={pct}
          onChange={(e) => onPctChange(e.target.value)}
          disabled={disabled}
          data-testid={`alloc-${keyName}-slider`}
          className="w-full accent-nex-gold disabled:opacity-40"
        />
        <div className="flex items-center justify-between mt-2">
          <input
            type="number"
            min="0"
            max="100"
            step="0.5"
            value={pct}
            onChange={(e) => onPctChange(e.target.value)}
            disabled={disabled}
            data-testid={`alloc-${keyName}-input`}
            className="input-industrial w-24"
          />
          <span className="mono-body text-[10px] uppercase tracking-widest text-nex-chrome">%</span>
        </div>
      </>
    ) : (
      <input
        type="number"
        min="0"
        step="1"
        value={dollars}
        onChange={(e) => onDollarChange(e.target.value)}
        disabled={disabled}
        data-testid={`alloc-${keyName}-dollars`}
        className="input-industrial w-full"
      />
    )}

    <div className="mt-3 serif-head text-2xl text-nex-silver">{fmtUsd(allocated)}</div>
    <div className="mono-body text-[10px] uppercase tracking-widest text-nex-muted mt-0.5">Allocated</div>
  </div>
);

const FootMetric = ({ label, value, tone, testid }) => {
  const toneClass = tone === "red" ? "text-red-300" : tone === "gold" ? "text-nex-gold" : tone === "muted" ? "text-nex-chrome" : "text-nex-silver";
  return (
    <div data-testid={testid}>
      <div className="mono-body text-[9px] uppercase tracking-widest text-nex-muted">{label}</div>
      <div className={`serif-head text-lg ${toneClass}`}>{value}</div>
    </div>
  );
};

export default SmartAllocationCard;
