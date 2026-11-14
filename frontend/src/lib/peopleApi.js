import axios from "axios";

const BASE = `${process.env.REACT_APP_BACKEND_URL}/api/people`;
const cfg = (params) => ({ headers: { Authorization: `Bearer ${localStorage.getItem("nex_token")}` }, params });

export const peopleApi = {
  get: (p, params) => axios.get(`${BASE}${p}`, cfg(params)).then((r) => r.data),
  post: (p, body) => axios.post(`${BASE}${p}`, body, cfg()).then((r) => r.data),
  put: (p, body) => axios.put(`${BASE}${p}`, body, cfg()).then((r) => r.data),
  del: (p) => axios.delete(`${BASE}${p}`, cfg()).then((r) => r.data),
};
export const KIND_LABEL = { staff: "Staff", partner: "Partner", contract_vendor: "Contract Vendor" };
export const peopleErr = (e) => e?.response?.data?.detail || e?.message || "Something went wrong";
