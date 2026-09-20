import React from "react";
import { PencilRuler } from "lucide-react";
import { useNdsEditor } from "@/lib/ndsEditor";

/**
 * Edit Mode pill — lives in the NDS header next to the LIVE/SANDBOX toggle.
 * When on, KPI/Step/Capability tiles show a hover ring and single-click
 * opens the QuickEdit modal (double-click escalates to the Workbench).
 */
export default function EditModeToggle() {
  const { editMode, setEditMode } = useNdsEditor();
  return (
    <button
      type="button"
      onClick={() => setEditMode(!editMode)}
      data-testid="nds-edit-mode-toggle"
      data-active={editMode}
      className={
        editMode
          ? "inline-flex items-center gap-1.5 px-2.5 py-1.5 bg-nex-gold text-nex-navy font-mono text-[0.6rem] md:text-[0.7rem] tracking-[0.14em] md:tracking-[0.24em] uppercase transition-all duration-200"
          : "inline-flex items-center gap-1.5 px-2.5 py-1.5 border border-white/10 hover:border-nex-gold/50 text-nex-chrome hover:text-nex-gold font-mono text-[0.6rem] md:text-[0.7rem] tracking-[0.14em] md:tracking-[0.24em] uppercase transition-all duration-200"
      }
      title={editMode ? "Editing on — click a card to edit" : "Enable Edit Mode"}
    >
      <PencilRuler className="w-3.5 h-3.5" /> {editMode ? "Editing" : "Edit"}
    </button>
  );
}
