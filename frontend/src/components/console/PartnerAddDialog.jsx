import React, { useState } from "react";
import { UserPlus } from "lucide-react";
import { toast } from "sonner";
import { apiClient, formatApiError } from "@/lib/auth";
import { Btn, Choice, Field, Modal, SecretBox, inputCls } from "./kit";

const BLANK = { first_name: "", last_name: "", email: "", phone: "", organization: "", type: "", notes: "" };

/** Add a partner from System Console · Accounts. They start with no cards until assigned in SA Controls. */
export const PartnerAddDialog = ({ meta, onClose, onSaved }) => {
  const [f, setF] = useState({ ...BLANK, type: meta.partner_types?.[0] || "" });
  const [busy, setBusy] = useState(false);
  const [link, setLink] = useState("");
  const set = (k) => (e) => setF((p) => ({ ...p, [k]: e?.target ? e.target.value : e }));
  const save = async () => {
    setBusy(true);
    try {
      const { data } = await apiClient.post("/console/partners", f);
      setLink(data.invite_url || ""); toast.success(`${data.partner.first_name} added · welcome text with their PIN link sent to ${f.phone} · no cards yet, assign them in SA Controls`); onSaved();
    } catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  return (
    <Modal open onClose={onClose} title="Add partner" testId="partner-add-dialog">
      <div className="space-y-4">
        <div className="grid sm:grid-cols-2 gap-3">
          {["first_name", "last_name", "email", "phone", "organization"].map((k) => (
            <Field key={k} label={k === "phone" ? "Mobile (required · we text their sign-in link)" : k.replace("_", " ")}><input data-testid={`partner-add-${k}`} className={inputCls} value={f[k]} onChange={set(k)} disabled={!!link} /></Field>))}
          <Field label="Partner type"><Choice testId="partner-add-type" value={f.type} onChange={set("type")} options={meta.partner_types || []} /></Field>
        </div>
        <Field label="Notes"><textarea data-testid="partner-add-notes" rows={2} className={inputCls} value={f.notes} onChange={set("notes")} disabled={!!link} /></Field>
        <p className="text-[11px] text-white/50">New partners can't see any cards until you assign them in SA Controls · Access.</p>
        {link && <SecretBox label="PIN setup link (72h) · send this to the partner" value={link} testId="partner-add-link" />}
        <div className="flex justify-end gap-2 pt-2">
          {link ? <Btn data-testid="partner-add-done" onClick={onClose}>Done</Btn>
            : <Btn data-testid="partner-add-save" onClick={save} disabled={busy || !f.first_name.trim() || !f.last_name.trim() || !f.email.includes("@") || !f.phone.trim()}><UserPlus size={12} /> {busy ? "Adding…" : "Add partner"}</Btn>}
        </div>
      </div>
    </Modal>
  );
};
