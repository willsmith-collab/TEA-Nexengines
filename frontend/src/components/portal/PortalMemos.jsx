import React, { useEffect, useState } from "react";
import axios from "axios";

const API = `${process.env.REACT_APP_BACKEND_URL}/api/re`;
const when = (v) => new Date(v).toLocaleString();

const PortalMemo = ({ m, token, onDone }) => {
  const [reply, setReply] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const send = async () => {
    setBusy(true); setErr(null);
    try { await axios.post(`${API}/portal/memos/${m.id}/replies`, { body: reply }, { params: { token } }); setReply(""); onDone(); }
    catch (e) { setErr(e?.response?.status === 409 ? "This message was closed by staff." : "Couldn't send your reply. Please try again."); onDone(); }
    finally { setBusy(false); }
  };
  return (
    <div data-testid={`portal-memo-${m.id}`} className="rounded-xl border border-white/10 bg-white/[0.03] p-4 space-y-2">
      <div className="text-sm font-semibold">{m.subject}</div>
      <div className="text-xs text-white/50">{m.author?.name} · {when(m.created_at)}</div>
      <p className="text-sm text-white/80 whitespace-pre-wrap">{m.body}</p>
      {(m.replies || []).map((r) => (
        <p key={r.id} className={`text-xs pl-3 border-l ${r.by_kind === "resident" ? "border-emerald-400/50 text-emerald-100/80" : "border-amber-300/40 text-white/60"}`}>
          {r.by_kind === "resident" ? "You" : r.author?.name} · {when(r.at)} — {r.body}
        </p>
      ))}
      <div className="flex gap-2 pt-1">
        <input value={reply} onChange={(e) => setReply(e.target.value)} placeholder="Write a reply…" data-testid={`portal-memo-reply-${m.id}`}
          className="flex-1 rounded-lg bg-white/5 border border-white/10 px-3 py-2 text-sm outline-none focus:border-amber-300/50" />
        <button type="button" disabled={busy || !reply.trim()} onClick={send} data-testid={`portal-memo-reply-send-${m.id}`}
          className="rounded-full bg-amber-300 text-black px-4 text-sm font-semibold disabled:opacity-40 transition-opacity">Reply</button>
      </div>
      {err && <p data-testid={`portal-memo-error-${m.id}`} className="text-xs text-red-300">{err}</p>}
    </div>
  );
};

export default function PortalMemos({ token }) {
  const [memos, setMemos] = useState(null);
  const load = () => axios.get(`${API}/portal/memos`, { params: { token } }).then((r) => setMemos(r.data.memos)).catch(() => setMemos([]));
  useEffect(() => { load(); }, [token]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!memos || !memos.length) return null;
  return (
    <section data-testid="portal-memos" className="space-y-3">
      <h2 className="text-lg font-semibold">Messages from staff</h2>
      {memos.map((m) => <PortalMemo key={m.id} m={m} token={token} onDone={load} />)}
    </section>
  );
}
