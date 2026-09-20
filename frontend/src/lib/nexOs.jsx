/**
 * NexOS runtime — vertical selector state + LIVE/SANDBOX mode toggle +
 * schema/KPI/feed hydration for the NexEngines Core Layout.
 *
 * Every network call carries the current `mode` so the whole OS re-skins
 * atomically when the operator flips LIVE → SANDBOX or picks a vertical.
 */
import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import axios from "axios";
import { API } from "@/lib/auth";

const DEFAULT_VERTICAL = "all_engines";
const DEFAULT_MODE = "live";
const VALID_MODES = ["live", "sandbox"];

const Ctx = createContext({
  schema: null,
  vertical: DEFAULT_VERTICAL,
  setVertical: () => {},
  mode: DEFAULT_MODE,
  setMode: () => {},
  currentVertical: null,
  kpis: [],
  feed: [],
  stepBadges: {},
  loading: false,
  reloadSchema: () => {},
  reloadLive: () => {},
});

const readStored = (key, fallback, validator) => {
  try {
    const v = localStorage.getItem(key);
    if (v && (!validator || validator(v))) return v;
  } catch {}
  return fallback;
};

export const NexOsProvider = ({ children }) => {
  const [schema, setSchema] = useState(null);
  const [vertical, setVertical] = useState(() => readStored("nex_os_vertical", DEFAULT_VERTICAL));
  const [mode, setMode] = useState(() => readStored("nex_os_mode", DEFAULT_MODE, (m) => VALID_MODES.includes(m)));
  const [kpis, setKpis] = useState([]);
  const [feed, setFeed] = useState([]);
  const [stepBadges, setStepBadges] = useState({});
  const [opsKpis, setOpsKpis] = useState({});
  const [capMetrics, setCapMetrics] = useState({});
  const [loading, setLoading] = useState(false);

  const reloadSchema = useCallback(async () => {
    try {
      const { data } = await axios.get(`${API}/nex-os/schema`);
      setSchema(data.schema);
      const ids = (data.schema?.verticals || []).map((v) => v.id);
      if (ids.length && !ids.includes(vertical)) {
        setVertical(ids[0]);
      }
    } catch { /* silent */ }
  }, [vertical]);

  const reloadOps = useCallback(async () => {
    try {
      const [{ data: kpiData }, { data: metricData }] = await Promise.all([
        axios.get(`${API}/nex-os/ops-kpis`),
        axios.get(`${API}/nex-os/capability-metrics`),
      ]);
      setOpsKpis(kpiData.kpis || {});
      setCapMetrics(metricData.metrics || {});
    } catch { /* silent */ }
  }, []);

  const reloadLive = useCallback(async (v, m) => {
    const targetV = v || vertical;
    const targetM = m || mode;
    setLoading(true);
    try {
      const params = { vertical: targetV, mode: targetM };
      const [kRes, fRes, sRes] = await Promise.all([
        axios.get(`${API}/nex-os/kpis`,        { params }),
        axios.get(`${API}/nex-os/live-feed`,   { params }),
        axios.get(`${API}/nex-os/step-counts`, { params }),
      ]);
      setKpis(kRes.data.kpis || []);
      setFeed(fRes.data.events || []);
      setStepBadges(sRes.data.badges || {});
    } catch { /* silent */ }
    finally { setLoading(false); }
  }, [vertical, mode]);

  useEffect(() => { reloadSchema(); reloadOps(); }, [reloadSchema, reloadOps]);

  useEffect(() => {
    if (!schema) return;
    reloadLive(vertical, mode);
    const t = setInterval(() => {
      reloadLive(vertical, mode);
      reloadOps();
    }, 30000);
    return () => clearInterval(t);
  }, [schema, vertical, mode, reloadLive, reloadOps]);

  useEffect(() => { try { localStorage.setItem("nex_os_vertical", vertical); } catch {} }, [vertical]);
  useEffect(() => { try { localStorage.setItem("nex_os_mode", mode); } catch {} }, [mode]);

  const currentVertical = useMemo(() => {
    if (!schema) return null;
    return schema.verticals.find((v) => v.id === vertical) || schema.verticals[0];
  }, [schema, vertical]);

  const value = useMemo(() => ({
    schema, vertical, setVertical, mode, setMode, currentVertical,
    kpis, feed, stepBadges, opsKpis, capMetrics, loading, reloadSchema, reloadLive, reloadOps,
  }), [schema, vertical, mode, currentVertical, kpis, feed, stepBadges, opsKpis, capMetrics, loading, reloadSchema, reloadLive, reloadOps]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
};

export const useNexOs = () => useContext(Ctx);

/** Format helper — mirrors backend "format" hint. */
export const formatKpi = (v, format) => {
  if (v === null || v === undefined) return "—";
  const n = Number(v);
  if (Number.isNaN(n)) return String(v);
  if (format === "currency") {
    if (Math.abs(n) >= 1000) {
      return `$${n.toLocaleString(undefined, { maximumFractionDigits: 0 })}`;
    }
    if (n === 0) return "$0";
    return `$${n.toFixed(2)}`;
  }
  if (format === "percent") return `${Math.round(n)}%`;
  return n.toLocaleString();
};
