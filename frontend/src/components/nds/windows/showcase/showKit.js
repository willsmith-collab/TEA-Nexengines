import axios from "axios";

const BASE = `${process.env.REACT_APP_BACKEND_URL}/api/sa/showcase`;
const headers = () => ({ Authorization: `Bearer ${localStorage.getItem("nex_token")}` });

export const showApi = {
  get: () => axios.get(BASE, { headers: headers() }).then((r) => r.data),
  prepare: () => axios.post(`${BASE}/prepare`, {}, { headers: headers() }).then((r) => r.data),
  audio: (seg, scene) => axios.get(`${BASE}/audio/${seg}/${scene}`, { headers: headers(), responseType: "blob", timeout: 120000 }).then((r) => URL.createObjectURL(r.data)),
};

const MONEY = new Set(["savings_total", "avg_gross"]);
const fmtNum = (k, v) => (typeof v !== "number" ? v : MONEY.has(k) ? `$${v.toLocaleString()}` : v.toLocaleString());

/** '@served' → live number, '@m.loc' → Marcus series, trailing % or $ adds the unit. */
export function resolve(x, data) {
  if (typeof x !== "string" || !x.startsWith("@")) return x;
  let k = x.slice(1);
  let unit = "";
  if (/[%$]$/.test(k)) { unit = k.slice(-1); k = k.slice(0, -1); }
  const v = k.startsWith("m.") ? data?.marcus?.[k.slice(2)] : data?.[k];
  if (Array.isArray(v)) return v;
  if (unit === "$") return `$${Number(v || 0).toLocaleString()}`;
  return `${fmtNum(k, v)}${unit}`;
}

export const sentences = (t) => (t.match(/[^.!?]+[.!?]+["”’]?\s*|[^.!?]+$/g) || [t]).map((s) => s.trim()).filter(Boolean);

export const GOLD = "#d4a017";
export const ENGINES = [["Resident", "#f472b6"], ["Finance", "#34d399"], ["Pillar", "#a78bfa"], ["Document", "#38bdf8"], ["Partner", "#f59e0b"], ["Scheduler", "#22d3ee"], ["Life Pass", "#fb7185"], ["Main Desk", "#d4a017"]];
