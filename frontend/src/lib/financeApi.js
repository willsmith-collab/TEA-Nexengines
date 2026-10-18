import axios from "axios";

const BASE = `${process.env.REACT_APP_BACKEND_URL}/api/fin`;
const headers = () => {
  const t = localStorage.getItem("nex_token");
  return t ? { Authorization: `Bearer ${t}` } : {};
};

export const finApi = {
  get: (path, params) => axios.get(`${BASE}${path}`, { headers: headers(), params }).then((r) => r.data),
  post: (path, body) => axios.post(`${BASE}${path}`, body, { headers: headers() }).then((r) => r.data),
  upload: (path, file) => {
    const fd = new FormData();
    fd.append("file", file);
    return axios.post(`${BASE}${path}`, fd, { headers: headers() }).then((r) => r.data);
  },
  openFile: (apiUrl) => axios.get(`${process.env.REACT_APP_BACKEND_URL}${apiUrl}`, { headers: headers(), responseType: "blob" })
    .then((r) => window.open(URL.createObjectURL(r.data), "_blank", "noopener")),
  download: (path, params, filename) => axios.get(`${BASE}${path}`, { headers: headers(), params, responseType: "blob" }).then((r) => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(r.data);
    a.download = filename;
    a.click();
    URL.revokeObjectURL(a.href);
  }),
  patch: (path, body) => axios.patch(`${BASE}${path}`, body, { headers: headers() }).then((r) => r.data),
  del: (path, params) => axios.delete(`${BASE}${path}`, { params, headers: headers() }).then((r) => r.data),
};

export const BUCKETS = ["checking", "savings", "loan", "escrow", "program_fee", "payout", "penalty", "payroll", "overhead"];
export const BUCKET_LABEL = { checking: "Cash in Hand", savings: "Savings", loan: "Loan", escrow: "Escrow", program_fee: "Program Fee", payout: "Payout", penalty: "Penalty", payroll: "Payroll", overhead: "Overhead" };

export const finErr = (e) => {
  const d = e?.response?.data?.detail;
  if (Array.isArray(d)) return d.map((x) => x.msg || x).join(", ");
  return (typeof d === "string" && d) || e?.message || "Request failed";
};

export const money = (n) => `${n < 0 ? "−" : ""}$${Math.abs(Number(n) || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

const KEY = (k) => `tea_finance_${k}`;
export const finPref = {
  get: (k, fallback) => localStorage.getItem(KEY(k)) || fallback,
  set: (k, v) => localStorage.setItem(KEY(k), v),
};
