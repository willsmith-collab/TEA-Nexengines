import React, { useEffect, useState } from "react";
import { Trash2, Plus } from "lucide-react";
import { reApi, errMsg, fmtDateTime, pretty } from "@/lib/residentApi";
import { inputCls, GoldButton, GhostButton, Pill, Empty, ErrorLine } from "./ui";

export default function NotesTab({ resident }) {
  const [data, setData] = useState({ notes: null, categories: [] });
  const [body, setBody] = useState("");
  const [category, setCategory] = useState("general");
  const [filter, setFilter] = useState("");
  const [error, setError] = useState(null);

  const load = () => reApi.get("/case-notes", { resident_id: resident.id }).then(setData).catch((e) => setError(errMsg(e)));
  useEffect(() => { load(); }, [resident.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const add = async () => {
    setError(null);
    try { await reApi.post("/case-notes", { resident_id: resident.id, body, category }); setBody(""); load(); }
    catch (e) { setError(errMsg(e)); }
  };
  const remove = async (id) => { await reApi.del(`/case-notes/${id}`); load(); };
  const notes = (data.notes || []).filter((n) => !filter || n.category === filter);

  return (
    <div data-testid="notes-tab" className="space-y-4">
      <div className="space-y-2 p-3 border border-white/10 rounded-sm">
        <textarea data-testid="note-input-body" rows={3} value={body} placeholder="Write a case note…" onChange={(e) => setBody(e.target.value)} className={inputCls} />
        <div className="flex items-center gap-2">
          <select data-testid="note-input-category" value={category} onChange={(e) => setCategory(e.target.value)} className={`${inputCls} !w-auto`}>
            {data.categories.map((c) => <option key={c} value={c}>{pretty(c)}</option>)}
          </select>
          <GoldButton data-testid="note-add" onClick={add} disabled={!body.trim()} className="ml-auto"><Plus className="h-3 w-3" /> Add note</GoldButton>
        </div>
        <ErrorLine testId="note-error">{error}</ErrorLine>
      </div>
      <div className="flex items-center gap-2">
        <select data-testid="notes-filter" value={filter} onChange={(e) => setFilter(e.target.value)} className={`${inputCls} !w-auto`}>
          <option value="">All categories</option>
          {data.categories.map((c) => <option key={c} value={c}>{pretty(c)}</option>)}
        </select>
        <span data-testid="notes-count" className="font-mono text-[10px] tracking-[0.2em] uppercase text-nex-muted">{notes.length} notes</span>
      </div>
      {data.notes && !notes.length ? <Empty testId="notes-empty">No case notes yet.</Empty> : (
        <ul className="space-y-2">
          {notes.map((n) => (
            <li key={n.id} data-testid={`note-${n.id}`} className="p-3 border border-white/5 bg-white/[0.02] rounded-sm">
              <div className="flex items-center gap-2 mb-1.5">
                <Pill>{pretty(n.category)}</Pill>
                <span className="text-[11px] text-nex-muted">{n.author?.name || n.author?.email || "—"} · {fmtDateTime(n.created_at)}</span>
                <GhostButton data-testid={`note-delete-${n.id}`} onClick={() => remove(n.id)} className="ml-auto !px-1.5" aria-label="Delete note"><Trash2 className="h-3 w-3" /></GhostButton>
              </div>
              <p className="text-sm text-nex-silver/90 whitespace-pre-wrap">{n.body}</p>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
