import { useEffect, useState } from "react";
import { apiClient } from "@/lib/auth";

let loaded = null;

/** One per-user setting saved on the server (GET/PUT /api/me/prefs). `enabled` false keeps the fallback and never saves. */
export function useServerPref(key, fallback, enabled = true) {
  const [v, setV] = useState(fallback);
  useEffect(() => {
    if (!enabled) return;
    loaded = loaded || apiClient.get("/me/prefs").then(({ data }) => data.prefs || {}).catch(() => { loaded = null; return {}; });
    loaded.then((p) => { if (p[key]) setV(p[key]); });
  }, [key, enabled]);
  const set = (next) => {
    setV(next);
    if (!enabled) return;
    loaded = (loaded || Promise.resolve({})).then((p) => ({ ...p, [key]: next }));
    apiClient.put("/me/prefs", { key, value: next }).catch(() => {});
  };
  return [v, set];
}
