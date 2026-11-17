import React, { useState } from "react";
import { toast } from "sonner";
import { KIND_LABEL, peopleApi, peopleErr } from "@/lib/peopleApi";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";

/** A person shows in two groups: pick the one to keep, the others are archived (still linked). */
export function KeepOne({ person, onClose, onDone }) {
  const all = [{ kind: person.kind, id: person.id, name: person.name, subtitle: person.subtitle }, ...person.also_in];
  const [pick, setPick] = useState(null);
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try {
      const d = await peopleApi.post("/keep-one", { kind: pick.kind, id: pick.id });
      toast.success(`${d.kept.name} kept as ${KIND_LABEL[pick.kind]} · ${d.archived.map((x) => KIND_LABEL[x.kind]).join(", ")} record archived`);
      onDone();
    } catch (e) { toast.error(peopleErr(e)); } finally { setBusy(false); }
  };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="bg-[#0b1220] border-white/15 text-white" data-testid="people-keep-one-dialog">
        <DialogHeader><DialogTitle>{person.name} is in more than one group</DialogTitle></DialogHeader>
        <p className="text-sm text-white/70">A person can only be in one place. Pick the group to keep; the other record is archived but stays linked, so nothing is lost.</p>
        <div className="space-y-2">
          {all.map((o) => (
            <label key={`${o.kind}-${o.id}`} className={`flex items-center gap-3 p-3 border rounded-sm cursor-pointer transition-colors ${pick?.id === o.id && pick?.kind === o.kind ? "border-nex-gold bg-nex-gold/10" : "border-white/10 hover:border-white/30"}`} data-testid={`people-keep-${o.kind}-${o.id}`}>
              <input type="radio" name="keep" checked={pick?.id === o.id && pick?.kind === o.kind} onChange={() => setPick(o)} />
              <span className="flex-1"><span className="block">Keep as {KIND_LABEL[o.kind]}</span><span className="block text-xs text-white/50">{o.name} · {o.subtitle}</span></span>
            </label>))}
        </div>
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} className="px-3 py-1.5 text-sm text-white/60 hover:text-white" data-testid="people-keep-cancel">Cancel</button>
          <button type="button" disabled={!pick || busy} onClick={save} data-testid="people-keep-save" className="px-4 py-1.5 border border-nex-gold text-nex-gold rounded-sm text-sm disabled:opacity-40 hover:bg-nex-gold/10">{busy ? "Saving…" : "Keep this one"}</button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
