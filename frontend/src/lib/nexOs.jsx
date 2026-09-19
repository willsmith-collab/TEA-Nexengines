/**
 * NexOS runtime — vertical selector state + schema + live KPI/feed hydration.
 *
 * All Tier 1-3 components read from useNexOs() so switching verticals
 * re-skins every card & pill without re-mounting the layout.
 */
import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import axios from "axios";
import { API } from "@/lib/auth";

const DEFAULT_VERTICAL = "field_services";

const Ctx = createContext({
  schema: null,
  vertical: DEFAULT_VERTICAL,
  setVertical: () => {},
  currentVertical: null,   // shortcut: the vertical object matching `vertical`
  kpis: [],
  feed: [],
  loading: false,
  reloadSchema: () => {},
  reloadLive: () => {},
});

export const NexOsProvider = ({ children }) => {
  const [schema, setSchema] = useState(null);
  const [vertical, setVertical] = useState(() => {
    try { return localStorage.getItem("nex_os_vertical") || DEFAULT_VERTICAL; }
    catch { return DEFAULT_VERTICAL; }
  });
  const [kpis, setKpis] = useState([]);
  const [feed, setFeed] = useState([]);
  const [loading, setLoading] = useState(false);

  const reloadSchema = useCallback(async () => {
    try {
      const { data } = await axios.get(`${API}/nex-os/schema`);
      setSchema(data.schema);
    } catch { /* silent — components fall back to nothing */ }
  }, []);

  const reloadLive = useCallback(async (v) => {
    const target = v || vertical;
    setLoading(true);
    try {
      const [kRes, fRes] = await Promise.all([
        axios.get(`${API}/nex-os/kpis`, { params: { vertical: target } }),
        axios.get(`${API}/nex-os/live-feed`, { params: { vertical: target } }),
      ]);
      setKpis(kRes.data.kpis || []);
      setFeed(fRes.data.events || []);
    } catch { /* silent */ }
    finally { setLoading(false); }
  }, [vertical]);

  useEffect(() => { reloadSchema(); }, [reloadSchema]);
  useEffect(() => {
    if (!schema) return;
    reloadLive(vertical);
    const t = setInterval(() => reloadLive(vertical), 30000);   // refresh feed every 30s
    return () => clearInterval(t);
  }, [schema, vertical, reloadLive]);

  useEffect(() => {
    try { localStorage.setItem("nex_os_vertical", vertical); } catch {}
  }, [vertical]);

  const currentVertical = useMemo(() => {
    if (!schema) return null;
    return schema.verticals.find((v) => v.id === vertical) || schema.verticals[0];
  }, [schema, vertical]);

  const value = useMemo(() => ({
    schema, vertical, setVertical, currentVertical, kpis, feed, loading,
    reloadSchema, reloadLive,
  }), [schema, vertical, currentVertical, kpis, feed, loading, reloadSchema, reloadLive]);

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
    return `$${n.toFixed(2)}`;
  }
  if (format === "percent") return `${Math.round(n)}%`;
  return n.toLocaleString();
};
