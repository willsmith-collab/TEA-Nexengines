import React from "react";
import { Switch } from "@/components/ui/switch";
import { AUD_LABEL } from "@/lib/docsApi";
import { PeoplePicker } from "@/components/docs/PeoplePicker";

/** Builder step 1: which groups sign it (any combination), extra specific people, and auto-send to everyone in those groups. */
export function TemplateWho({ who, setWho }) {
  const toggle = (k) => setWho({ ...who, groups: who.groups.includes(k) ? who.groups.filter((x) => x !== k) : [...who.groups, k] });
  return (
    <div className="space-y-5" data-testid="tpl-who">
      <div className="space-y-2">
        <div className="text-sm text-nex-silver">Which groups sign this document? Pick one or several.</div>
        <div className="grid sm:grid-cols-2 gap-2">
          {Object.entries(AUD_LABEL).map(([k, v]) => (
            <label key={k} className={`flex items-center gap-2 px-3 py-2 border rounded-sm text-sm cursor-pointer ${who.groups.includes(k) ? "border-nex-gold/60 text-nex-silver bg-nex-gold/[0.06]" : "border-white/10 text-nex-muted"}`}>
              <input type="checkbox" checked={who.groups.includes(k)} onChange={() => toggle(k)} data-testid={`tpl-who-group-${k}`} className="accent-amber-400" /> {v}
            </label>))}
        </div>
      </div>
      <div className="space-y-1.5">
        <div className="text-sm text-nex-silver">Specific people {who.groups.length ? "(also sign, even outside these groups)" : "(only these people sign)"}</div>
        <PeoplePicker value={who.picks} onChange={(picks) => setWho({ ...who, picks })} testid="tpl-who-people" />
      </div>
      {!!who.groups.length && <label className="flex items-center gap-2 text-sm text-nex-silver"><Switch checked={who.required} onCheckedChange={(v) => setWho({ ...who, required: v })} data-testid="tpl-who-required" />
        Send automatically to everyone in these groups, now and when someone new joins</label>}
      {!who.groups.length && !who.picks.length && <p className="text-xs text-amber-300" data-testid="tpl-who-empty">Pick at least one group or person.</p>}
      <p className="text-xs text-nex-muted">One signature per person. Each person signs on their own, in any order. PMC signatures are added automatically.</p>
    </div>
  );
}
