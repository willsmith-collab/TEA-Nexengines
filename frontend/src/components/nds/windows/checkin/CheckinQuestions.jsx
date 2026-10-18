import React, { useEffect, useState } from "react";
import { reApi } from "@/lib/residentApi";
import { usePhone } from "@/lib/compactLayout";
import { PhoneMenu, SubScreen } from "@/components/nds/SubScreen";

/** The 10 weekly check-in questions inside the staff form: the specialist asks the resident and taps the answer they give. */
export default function CheckinQuestions({ seed, onChange }) {
  const phone = usePhone();
  const [d, setD] = useState(null);
  const [ans, setAns] = useState(() => Object.fromEntries((seed?.answers || []).map((a) => [a.no, a.option])));
  useEffect(() => { reApi.get("/checkin-questions").then(setD).catch(() => setD(null)); }, []);
  useEffect(() => {
    const list = Object.entries(ans).map(([no, option]) => ({ no: Number(no), option }));
    onChange(list.length === 10 ? { answers: list } : {});
  }, [ans]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!d) return null;
  const n = Object.keys(ans).length;
  if (phone) return <PhoneQuestions d={d} ans={ans} setAns={setAns} n={n} seed={seed} />;
  return (
    <section data-testid="re-ck-questions" className="space-y-3 border border-white/10 rounded-sm p-3">
      <div className="flex items-center justify-between">
        <div className="font-mono text-[10px] tracking-[0.2em] uppercase text-nex-gold">Check-in questions · ask the resident</div>
        <span data-testid="re-ck-questions-count" className={`font-mono text-[10px] ${n === 10 ? "text-emerald-300" : n ? "text-amber-300" : "text-nex-muted"}`}>
          {n}/10 answered{n > 0 && n < 10 ? " · finish all 10 to save them" : ""}
        </span>
      </div>
      {seed && <p data-testid="re-ck-questions-seed" className="text-[11px] text-nex-muted">Pre-filled from the answers {seed.source === "staff" ? "recorded" : "the resident gave on their portal"} on {seed.submitted_at.slice(0, 10)} — change any that are different now.</p>}
      <div className="grid gap-3 md:grid-cols-2">
        {d.questions.map((q) => (
          <div key={q.no} data-testid={`re-ck-q-${q.no}`} className="space-y-1.5">
            <div className="text-[10px] uppercase tracking-[0.16em] text-nex-muted">{d.groups[q.group]} · {q.no}</div>
            <div className="text-sm text-nex-silver">{q.prompt}</div>
            <div className="flex flex-col gap-1">
              {q.options.map((o) => (
                <button key={o.id} type="button" onClick={() => setAns({ ...ans, [q.no]: o.id })} data-testid={`re-ck-q-${q.no}-${o.id}`} aria-pressed={ans[q.no] === o.id}
                  className={`text-left text-xs px-2 py-1.5 border rounded-sm transition-colors ${ans[q.no] === o.id ? "border-nex-gold bg-nex-gold/10 text-nex-silver" : "border-white/10 text-nex-muted hover:border-white/30"}`}>{o.text}</button>
              ))}
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}

/** Phone: questions open on their own screen, one at a time; tapping an answer moves to the next one. */
function PhoneQuestions({ d, ans, setAns, n, seed }) {
  const [i, setI] = useState(null);
  const q = i == null ? null : d.questions[i];
  const pick = (o) => {
    const next = { ...ans, [q.no]: o.id };
    setAns(next);
    const after = d.questions.findIndex((x, j) => j > i && next[x.no] == null);
    if (after >= 0) setI(after);
  };
  return (
    <>
      <PhoneMenu testid="re-ck-questions-phone" onPick={() => setI(Math.max(0, d.questions.findIndex((x) => ans[x.no] == null)))}
        items={[{ id: "open", label: `Check-in questions · ${n}/10 answered`, sub: n === 10 ? "All answered — tap to change any" : seed ? "Pre-filled — tap to check each answer" : "Ask the resident each question" }]} />
      {q && (
        <SubScreen testid="re-ck-q-screen" title={`Question ${i + 1} of ${d.questions.length}`} onBack={() => setI(null)} onComplete={() => setI(null)} completeLabel={n === 10 ? "Complete" : `Complete · ${n}/10 answered`}>
          <div data-testid={`re-ck-q-${q.no}`} className="space-y-3">
            <div className="text-[10px] uppercase tracking-[0.16em] text-nex-muted">{d.groups[q.group]} · {q.no}</div>
            <div className="text-base text-nex-silver">{q.prompt}</div>
            <div className="flex flex-col gap-2">
              {q.options.map((o) => (
                <button key={o.id} type="button" onClick={() => pick(o)} data-testid={`re-ck-q-${q.no}-${o.id}`} aria-pressed={ans[q.no] === o.id}
                  className={`text-left text-sm px-3 py-3 border rounded-sm transition-colors ${ans[q.no] === o.id ? "border-nex-gold bg-nex-gold/10 text-nex-silver" : "border-white/10 text-nex-muted"}`}>{o.text}</button>
              ))}
            </div>
            <div className="flex justify-between pt-2">
              <button type="button" disabled={i === 0} onClick={() => setI(i - 1)} data-testid="re-ck-q-prev" className="font-mono text-[10px] uppercase tracking-[0.18em] text-nex-muted disabled:opacity-30">‹ Previous</button>
              <button type="button" disabled={i === d.questions.length - 1} onClick={() => setI(i + 1)} data-testid="re-ck-q-next" className="font-mono text-[10px] uppercase tracking-[0.18em] text-nex-gold disabled:opacity-30">Next ›</button>
            </div>
          </div>
        </SubScreen>
      )}
    </>
  );
}
