import React, { useState } from "react";
import { toast } from "sonner";
import { Trash2 } from "lucide-react";
import { peopleApi, peopleErr } from "@/lib/peopleApi";
import { useAuth } from "@/lib/auth";
import { Empty, ErrorBox, Loading, useLoad } from "@/components/nds/windows/finance/parts";
import { GhostButton, GoldButton, inputCls } from "@/components/nds/windows/resident/ui";

/** Staff notes about this person, newest first. */
export default function PersonNotes({ kind, pid, onChanged }) {
  const { user } = useAuth();
  const [state, load] = useLoad(() => peopleApi.get(`/${kind}/${pid}/notes`), [kind, pid]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async (fn, ok) => { setBusy(true); try { await fn(); toast.success(ok); load(); onChanged(); } catch (e) { toast.error(peopleErr(e)); } finally { setBusy(false); } };
  return (
    <div className="space-y-4" data-testid="person-notes">
      <textarea value={text} onChange={(e) => setText(e.target.value)} rows={3} placeholder="Write a note" data-testid="person-notes-input" className={inputCls} />
      <GoldButton disabled={busy || !text.trim()} onClick={() => run(() => peopleApi.post(`/${kind}/${pid}/notes`, { text }).then(() => setText("")), "Note saved")} data-testid="person-notes-add">Add note</GoldButton>
      {state.loading && !state.data ? <Loading testid="person-notes-loading" /> : state.error ? <ErrorBox testid="person-notes-error" error={state.error} onRetry={load} />
        : !state.data.notes.length ? <Empty testid="person-notes-empty">No notes yet.</Empty> : (
          <ul className="space-y-2">{state.data.notes.map((n) => (
            <li key={n.id} data-testid={`person-note-${n.id}`} className="border border-white/10 rounded-sm px-4 py-3">
              <div className="flex items-center gap-2 text-xs text-nex-muted"><span className="flex-1">{n.by?.name} · {new Date(n.at).toLocaleString()}</span>
                {(n.by?.id === user?.id || user?.role === "super_admin") && <GhostButton disabled={busy} onClick={() => run(() => peopleApi.del(`/notes/${n.id}`), "Note deleted")} data-testid={`person-note-delete-${n.id}`}><Trash2 className="h-3 w-3" /></GhostButton>}</div>
              <p className="mt-1 text-sm text-nex-silver whitespace-pre-wrap">{n.text}</p>
            </li>))}</ul>)}
    </div>
  );
}
