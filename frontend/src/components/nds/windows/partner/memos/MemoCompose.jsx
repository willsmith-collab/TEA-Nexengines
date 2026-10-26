import React, { useEffect, useState } from "react";
import { Send, ArrowLeft, AlertTriangle } from "lucide-react";
import { toast } from "sonner";
import { parApi, parErr } from "@/lib/partnerApi";
import { inputCls, labelCls, GoldButton, ErrorLine } from "@/components/nds/windows/resident/ui";
import { AttachButton, FileChips } from "./MemoFiles";
import { useAuth } from "@/lib/auth";

const rname = (r) => `${r.preferred_name || r.first_name || ""} ${r.last_name || ""}`.trim();

export default function MemoCompose({ side, onDone, onCancel }) {
  const staff = side === "staff";
  const me = useAuth().user?.id;
  const [f, setF] = useState({ to: "", resident_id: "", subject: "", body: "", priority: "normal", send_text: true });
  const [staffList, setStaffList] = useState([]);
  const [files, setFiles] = useState([]);
  const [partners, setPartners] = useState([]);
  const [residents, setResidents] = useState([]);
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  useEffect(() => {
    if (staff) parApi.get("/memos/partners").then((d) => setPartners(d.partners)).catch(() => {});
    parApi.get("/memos/residents").then((d) => setResidents(d.residents)).catch(() => {});
    parApi.get("/memos/staff").then((d) => setStaffList(d.staff)).catch(() => {});
  }, [staff]);
  const [kind, id] = f.to.split(":");
  const partner = kind === "p" ? partners.find((p) => p.id === id) : null;
  const person = kind === "s" ? staffList.find((u) => u.id === id) : null;
  const ok = f.subject.trim() && f.body.trim() && (!staff || id);
  const send = async () => {
    setErr(null); setBusy(true);
    try {
      const m = await parApi.post("/memos", { subject: f.subject, body: f.body, priority: f.priority, send_text: f.send_text && partner?.has_phone !== false,
        partner_id: kind === "p" ? id : null, to_staff_id: kind === "s" ? id : null, resident_id: f.resident_id || null, attachment_ids: files.map((x) => x.id) });
      toast.success(`Memo sent${m.to_staff ? ` to ${m.to_staff.name}` : staff ? "" : " to TEA staff"}${m.sms?.status === "sent" ? " · texted" : ""}`);
      onDone(m);
    } catch (e) { setErr(parErr(e)); } finally { setBusy(false); }
  };
  return (
    <div data-testid="pmemo-compose" className="space-y-3">
      <button type="button" onClick={onCancel} data-testid="pmemo-compose-back" className="inline-flex items-center gap-1 font-mono text-[10px] tracking-[0.22em] uppercase text-nex-gold"><ArrowLeft className="h-3.5 w-3.5" /> Memos</button>
      <div><label className={labelCls}>To</label>
        <select value={f.to} onChange={set("to")} data-testid="pmemo-to" className={inputCls}>
          <option value="">{staff ? "Pick a partner or staff member…" : "Any TEA staff"}</option>
          {staff && <optgroup label="Partners">{partners.map((p) => <option key={p.id} value={`p:${p.id}`}>{p.first_name} {p.last_name}{p.organization ? ` · ${p.organization}` : ""}</option>)}</optgroup>}
          <optgroup label="TEA staff">{staffList.filter((u) => u.id !== me).map((u) => <option key={u.id} value={`s:${u.id}`}>{u.name}{u.title ? ` · ${u.title}` : ""}</option>)}</optgroup>
        </select>
      </div>
      <div><label className={labelCls}>About a resident (optional)</label>
        <select value={f.resident_id} onChange={set("resident_id")} data-testid="pmemo-resident" className={inputCls}>
          <option value="">No resident</option>
          {residents.map((r) => <option key={r.id} value={r.id}>{rname(r)}</option>)}
        </select>
      </div>
      <input value={f.subject} onChange={set("subject")} placeholder="Subject" maxLength={200} data-testid="pmemo-subject" className={inputCls} />
      <textarea rows={6} value={f.body} onChange={set("body")} placeholder={`Message to ${partner ? "the partner" : person ? person.name : "TEA staff"}…`} data-testid="pmemo-body" className={inputCls} />
      <FileChips files={files} onRemove={(id) => setFiles(files.filter((x) => x.id !== id))} testid="pmemo-compose-files" />
      <div className="flex flex-wrap items-center gap-4">
        <AttachButton onAdd={(x) => setFiles((fs) => [...fs, x])} testid="pmemo-attach" />
        <label className={`text-[11px] inline-flex items-center gap-1.5 ${f.priority === "urgent" ? "text-red-300" : "text-nex-muted"}`}>
          <input type="checkbox" checked={f.priority === "urgent"} onChange={(e) => setF({ ...f, priority: e.target.checked ? "urgent" : "normal" })} data-testid="pmemo-urgent" />
          <AlertTriangle className="h-3 w-3" /> Urgent
        </label>
        {staff && (
          <label className="text-[11px] text-nex-muted inline-flex items-center gap-1.5">
            <input type="checkbox" checked={f.send_text && partner?.has_phone !== false} disabled={partner?.has_phone === false} onChange={set("send_text")} data-testid="pmemo-send-text" /> Text them{partner && !partner.has_phone ? " (no phone on file)" : ""}
          </label>
        )}
        <GoldButton onClick={send} disabled={!ok || busy} data-testid="pmemo-send" className="ml-auto"><Send className="h-3 w-3" /> Send memo</GoldButton>
      </div>
      {!staff && <p className="text-[11px] text-nex-muted">{!id ? "TEA staff get a text when your memo arrives." : person?.has_phone ? "They get a text when your memo arrives." : "They'll see it next time they sign in (no phone on file)."}</p>}
      <ErrorLine testId="pmemo-compose-error">{err}</ErrorLine>
    </div>
  );
}
