import React, { useEffect, useState } from "react";
import axios from "axios";
import { CheckCircle2, ClipboardCheck, Loader2 } from "lucide-react";
import { PortalScreen } from "@/components/portal/lp/PortalScreen";

const API = `${process.env.REACT_APP_BACKEND_URL}/api/re/portal/resident/weekly-questions`;

function Questions({ d, token, onDone }) {
  const [ans, setAns] = useState({});
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const left = d.questions.length - Object.keys(ans).length;
  const send = async () => {
    setBusy(true); setErr("");
    try { await axios.post(API, { answers: Object.entries(ans).map(([no, option]) => ({ no: Number(no), option })) }, { params: { token } }); onDone(); }
    catch (e) { setErr(e?.response?.data?.detail || "Couldn't send. Try again."); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-6" data-testid="weekly-questions">
      <p className="text-sm text-white/60">Be honest — there are no wrong answers. Your case manager uses this to support you this week.</p>
      {d.questions.map((q) => (
        <fieldset key={q.no} className="space-y-2" data-testid={`wq-${q.no}`}>
          <legend className="text-[11px] uppercase tracking-[0.2em] text-[#d4a017]">{d.groups[q.group]} · {q.no} of {d.questions.length}</legend>
          <div className="font-medium">{q.prompt}</div>
          {q.options.map((o) => (
            <label key={o.id} data-testid={`wq-${q.no}-${o.id}`} className={`flex gap-3 p-3 rounded-lg border cursor-pointer transition-colors ${ans[q.no] === o.id ? "border-[#d4a017] bg-[#d4a017]/10" : "border-white/10 hover:border-white/30"}`}>
              <input type="radio" name={`wq-${q.no}`} checked={ans[q.no] === o.id} onChange={() => setAns({ ...ans, [q.no]: o.id })} className="mt-1 accent-[#d4a017]" />
              <span className="text-sm text-white/90">{o.text}</span>
            </label>
          ))}
        </fieldset>
      ))}
      {err && <p className="text-sm text-red-300" data-testid="wq-error">{err}</p>}
      <button type="button" disabled={left > 0 || busy} onClick={send} data-testid="wq-submit" className="inline-flex items-center gap-2 rounded-full bg-[#d4a017] text-black font-semibold px-5 py-3 disabled:opacity-40">
        {busy && <Loader2 className="h-4 w-4 animate-spin" />}{left > 0 ? `${left} left to answer` : "Send my answers"}
      </button>
    </div>
  );
}

/** Home-tab card: this week's 10 reflection questions (2 per pillar + 2 on how the program is going). */
export default function WeeklyQuestions({ token }) {
  const [d, setD] = useState(null);
  const [open, setOpen] = useState(false);
  const load = () => axios.get(API, { params: { token } }).then((r) => setD(r.data)).catch(() => setD(null));
  useEffect(() => { load(); }, [token]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!d) return null;
  if (!d.due) return (
    <div data-testid="wq-done" className="flex items-center gap-3 rounded-xl border border-white/10 bg-white/[0.03] p-4 text-sm text-white/70">
      <CheckCircle2 className="h-5 w-5 text-emerald-300" /> Weekly check-in questions answered · next ones open {d.next_on}
    </div>
  );
  return (
    <>
      <button type="button" onClick={() => setOpen(true)} data-testid="wq-open" className="w-full flex items-center gap-3 rounded-xl border border-[#d4a017]/50 bg-[#d4a017]/10 p-4 text-left">
        <ClipboardCheck className="h-6 w-6 text-[#d4a017]" /><span><span className="block font-medium">Your weekly check-in questions</span><span className="text-xs text-white/60">10 quick questions about your week · about 3 minutes</span></span>
      </button>
      {open && <PortalScreen title="Weekly check-in" onBack={() => setOpen(false)} testid="wq-screen"><Questions d={d} token={token} onDone={() => { setOpen(false); load(); }} /></PortalScreen>}
    </>
  );
}
