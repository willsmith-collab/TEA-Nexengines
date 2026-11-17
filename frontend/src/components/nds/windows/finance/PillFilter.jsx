import React from "react";
import { ChevronDown, Filter } from "lucide-react";
import { DropdownMenu, DropdownMenuCheckboxItem, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { AREAS } from "@/components/nds/windows/finance/C2CPills";

const ALL = [...AREAS, ["portal", "Portal login"], ["sms", "SMS"]];

/** Pick which NCN-board pills to show on every row (none picked = all). */
export function PillFilter({ value, onChange }) {
  const flip = (k) => onChange(value.includes(k) ? value.filter((x) => x !== k) : [...value, k]);
  const label = !value.length ? "All pills" : value.length <= 2 ? ALL.filter(([k]) => value.includes(k)).map(([, l]) => l).join(" + ") : `${value.length} pills`;
  return (
    <div className="px-5 pt-3 flex items-center gap-2" data-testid="ncn-pill-filter">
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <button type="button" data-testid="ncn-pill-filter-trigger" className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full border border-nex-gold/50 text-nex-gold font-mono text-[10px] tracking-[0.16em] uppercase hover:bg-nex-gold/10 transition-colors">
            <Filter className="h-3 w-3" /> Show: {label} <ChevronDown className="h-3 w-3" />
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" className="bg-[#0b1220] border-white/15 text-white w-56" data-testid="ncn-pill-filter-menu">
          {ALL.map(([k, l]) => (
            <DropdownMenuCheckboxItem key={k} checked={value.includes(k)} onSelect={(e) => e.preventDefault()} onCheckedChange={() => flip(k)} data-testid={`ncn-pill-filter-${k}`}>{l}</DropdownMenuCheckboxItem>))}
          <DropdownMenuSeparator className="bg-white/10" />
          <DropdownMenuItem disabled={!value.length} onSelect={() => onChange([])} data-testid="ncn-pill-filter-clear">Show all pills</DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      {value.length > 0 && <button type="button" onClick={() => onChange([])} data-testid="ncn-pill-filter-reset" className="font-mono text-[10px] uppercase text-nex-muted hover:text-white">Clear</button>}
    </div>
  );
}
