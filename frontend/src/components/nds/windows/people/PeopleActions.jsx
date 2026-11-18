import React, { useEffect, useState } from "react";
import { Archive, ArrowRightLeft, KeyRound, MoreHorizontal, RotateCcw, UserPlus } from "lucide-react";
import { apiClient, useAuth } from "@/lib/auth";
import { isSuperAdminUser } from "@/lib/placement";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { MovePersonButton } from "@/components/nds/MovePerson";
import { ArchiveButton } from "@/components/console/AccountActions";
import { StaffEditDialog } from "@/components/console/StaffEditDialog";
import { PartnerAddDialog } from "@/components/console/PartnerAddDialog";
import { VendorDialog } from "@/components/console/VendorDialog";
import { AccessMatrix } from "@/components/nds/windows/resident/access/AccessMatrix";

const btn = "inline-flex items-center gap-1 px-2 py-1 rounded-full border font-mono text-[9px] tracking-[0.14em] uppercase transition-colors whitespace-nowrap";
const NEW_USER = {}; // stable ref: StaffEditDialog resets its form whenever `user` changes identity
const TYPES = [["staff", "Staff"], ["partner", "Partner"], ["contract_vendor", "Vendor"]];

/** "+ Add" on the People board: adds to the tab you're on (Everyone asks which type). */
export function AddPersonButton({ kind, onDone }) {
  const { user } = useAuth();
  const [meta, setMeta] = useState(null);
  const [open, setOpen] = useState("");
  const [pick, setPick] = useState(false);
  useEffect(() => { if (open && !meta) apiClient.get("/console/meta").then((r) => setMeta(r.data)).catch(() => setMeta({})); }, [open, meta]);
  if (!isSuperAdminUser(user)) return null;
  const start = (k) => { setPick(false); setOpen(k); };
  const close = () => setOpen("");
  const done = () => { onDone(); };
  return (
    <span className="relative ml-auto">
      <button type="button" data-testid="people-add" onClick={() => (kind ? start(kind) : setPick((x) => !x))} className={`${btn} border-nex-gold/60 text-nex-gold hover:bg-nex-gold/10 px-3 py-1.5`}><UserPlus className="h-3 w-3" /> Add {kind ? TYPES.find(([k]) => k === kind)?.[1] : "person"}</button>
      {pick && <span className="absolute right-0 top-full mt-1 z-20 flex flex-col bg-[#0b1220] border border-white/15 rounded-sm" data-testid="people-add-menu">
        {TYPES.map(([k, l]) => <button key={k} type="button" onClick={() => start(k)} data-testid={`people-add-${k}`} className="px-4 py-2 text-left text-sm hover:bg-white/5">{l}</button>)}</span>}
      {open === "staff" && meta && <StaffEditDialog user={NEW_USER} meta={meta} me={user} onClose={close} onSaved={done} />}
      {open === "partner" && meta && <PartnerAddDialog meta={meta} onClose={close} onSaved={done} />}
      {open === "contract_vendor" && <VendorDialog vendor={null} onClose={close} onSaved={() => { done(); close(); }} />}
    </span>
  );
}

/** Same Access Matrix (the one source of truth), opened for this one person. */
export function AccessButton({ p, ctl }) {
  const [own, setOwn] = useState(false);
  const [open, setOpen] = ctl ? [ctl.open, ctl.setOpen] : [own, setOwn];
  return <>
    {!ctl && <button type="button" onClick={() => setOpen(true)} data-testid={`people-access-${p.id}`} className={`${btn} border-sky-400/50 text-sky-200 hover:bg-sky-500/10 mr-2`}><KeyRound className="h-3 w-3" /> Access</button>}
    {open && <Dialog open onOpenChange={setOpen}>
      <DialogContent className="bg-[#0b1220] border-white/15 text-white max-w-4xl max-h-[88vh] overflow-y-auto" data-testid={`people-access-dialog-${p.id}`}>
        <DialogHeader><DialogTitle>Access · {p.name}</DialogTitle></DialogHeader>
        <AccessMatrix fixed={{ kind: p.kind === "contract_vendor" ? "vendor" : p.kind, id: p.id }} />
      </DialogContent>
    </Dialog>}
  </>;
}

const item = "flex items-center gap-2 text-sm cursor-pointer focus:bg-white/10";

/** Row "⋯" menu: Access, Move, Delete (archive, restorable). Super Admins only. */
export function RowActions({ p, onDone }) {
  const { user } = useAuth();
  const [dlg, setDlg] = useState("");
  if (!isSuperAdminUser(user)) return null;
  const protectedRow = p.kind === "staff" && (p.role === "super_admin" || p.is_owner || p.id === user?.id);
  if (protectedRow) return null;
  const ctl = (k) => ({ open: dlg === k, setOpen: (v) => setDlg(v ? k : "") });
  return (
    <span className="mr-3" data-testid={`people-actions-${p.id}`}>
      <DropdownMenu modal={false}>
        <DropdownMenuTrigger asChild>
          <button type="button" data-testid={`people-menu-${p.id}`} aria-label={`Actions for ${p.name}`} className="h-8 w-8 grid place-items-center rounded-full border border-white/15 text-nex-muted hover:text-nex-gold hover:border-nex-gold/50 transition-colors"><MoreHorizontal className="h-4 w-4" /></button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="bg-[#0b1220] border-white/15 text-nex-silver min-w-[160px]" data-testid={`people-menu-content-${p.id}`}>
          {!p.archived && <DropdownMenuItem onSelect={() => setDlg("access")} data-testid={`people-access-${p.id}`} className={item}><KeyRound className="h-3.5 w-3.5 text-sky-300" /> Access</DropdownMenuItem>}
          {!p.archived && <DropdownMenuItem onSelect={() => setDlg("move")} data-testid={`move-person-${p.id}`} className={item}><ArrowRightLeft className="h-3.5 w-3.5 text-nex-gold" /> Move to…</DropdownMenuItem>}
          <DropdownMenuItem onSelect={() => setDlg("archive")} data-testid={`acct-${p.archived ? "restore" : "archive"}-${p.id}`} className={`${item} ${p.archived ? "" : "text-red-300"}`}>
            {p.archived ? <><RotateCcw className="h-3.5 w-3.5" /> Restore</> : <><Archive className="h-3.5 w-3.5" /> Delete (archive)</>}</DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      {dlg === "access" && <AccessButton p={p} ctl={ctl("access")} />}
      <MovePersonButton kind={p.kind} id={p.id} onDone={onDone} ctl={ctl("move")} />
      <ArchiveButton kind={p.kind} id={p.id} name={p.name} archived={p.archived} onDone={onDone} ctl={ctl("archive")} />
    </span>
  );
}
