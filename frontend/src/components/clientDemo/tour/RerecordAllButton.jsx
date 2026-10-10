import React, { useState } from "react";
import { Loader2, RefreshCw } from "lucide-react";
import { toast } from "sonner";
import { apiClient } from "@/lib/auth";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent,
  AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from "@/components/ui/alert-dialog";

export const rerecordAllBeats = async () => {
  const { data } = await apiClient.post(`/admin/tour/render-veroogle`, null, { timeout: 240000 });
  return data;
};

export default function RerecordAllButton({ onDone }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);

  const run = async () => {
    setOpen(false);
    setBusy(true);
    try {
      const data = await rerecordAllBeats();
      toast.success(`Re-recorded ${data.count} beats in the current voice`);
      await onDone?.();
    } catch (e) {
      toast.error(e?.response?.data?.detail || "Re-record failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        disabled={busy}
        data-testid="veroogle-tour-rerecord-all"
        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white/5 hover:bg-amber-500/10 text-slate-300 hover:text-amber-300 border border-white/10 hover:border-amber-500/40 font-mono text-[11px] font-semibold tracking-[0.14em] uppercase whitespace-nowrap transition-colors disabled:opacity-60"
      >
        {busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}
        {busy ? "Recording…" : "Re-record all"}
      </button>
      <AlertDialog open={open} onOpenChange={setOpen}>
        <AlertDialogContent data-testid="veroogle-tour-rerecord-dialog" className="bg-[#0C1322] border-white/10 text-slate-100">
          <AlertDialogHeader>
            <AlertDialogTitle>Re-record every beat?</AlertDialogTitle>
            <AlertDialogDescription className="text-slate-400">
              Every narration line will be re-recorded in the current ElevenLabs voice, keeping your edited wording. This uses ElevenLabs credits and takes about 30–60 seconds.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="veroogle-tour-rerecord-cancel">Cancel</AlertDialogCancel>
            <AlertDialogAction data-testid="veroogle-tour-rerecord-confirm" onClick={run}>
              Re-record all
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}
