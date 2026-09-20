/**
 * Task-specific action modals fired from clicking a capability tile.
 *
 * Every capability in the master schema carries a `modal_kind` that maps
 * here. Clicking the tile (out of Edit Mode) opens the matching modal that
 * DOES THE JOB — friction audit intake, new contact, SMS send, etc. —
 * instead of opening a schema-label editor.
 *
 * Registry pattern: add a new modal_kind here + wire in the switch below.
 */
import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import axios from "axios";
import { toast } from "sonner";
import { X, ArrowUpRight, Send } from "lucide-react";
import { API, apiClient } from "@/lib/auth";
import { useNdsEditor } from "@/lib/ndsEditor";

/* ── Shell ─────────────────────────────────────────────────────────── */
function ActionShell({ title, subtitle, onClose, children, testId }) {
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = prev;
    };
  }, [onClose]);
  return (
    <div
      className="fixed inset-0 z-50 grid place-items-center p-4 bg-black/60 backdrop-blur-md transition-all duration-200"
      role="dialog"
      aria-modal="true"
      data-testid={testId || "nds-action-modal"}
      onClick={onClose}
    >
      <div
        className="w-full max-w-lg bg-[#0B1220] border border-white/10 text-nex-silver shadow-[0_30px_80px_rgba(0,0,0,0.6)] flex flex-col max-h-[85vh]"
        onClick={(e) => e.stopPropagation()}
      >
        <header className="flex items-start justify-between gap-3 p-5 border-b border-white/10">
          <div className="min-w-0">
            <div className="font-mono text-[0.65rem] tracking-[0.24em] text-nex-gold uppercase">
              // Action
            </div>
            <div className="text-nex-silver font-serif text-xl truncate">{title}</div>
            {subtitle && <div className="text-xs text-nex-muted mt-1">{subtitle}</div>}
          </div>
          <button
            type="button"
            onClick={onClose}
            data-testid="nds-action-close"
            className="w-8 h-8 grid place-items-center hover:bg-white/5 text-nex-chrome"
            aria-label="Close"
          >
            <X className="w-4 h-4" />
          </button>
        </header>
        <div className="flex-1 overflow-y-auto p-5 space-y-4">{children}</div>
      </div>
    </div>
  );
}

const Field = ({ label, children, testId }) => (
  <label className="flex flex-col gap-1" data-testid={testId}>
    <span className="font-mono text-[0.6rem] tracking-[0.24em] text-nex-muted uppercase">{label}</span>
    {children}
  </label>
);
const inputCls = "bg-black/40 border border-white/10 focus:border-nex-gold/60 outline-none px-3 py-2 text-nex-silver font-mono text-sm transition-all duration-200";

/* ── 1. Brief Intake (Engine Briefs + Dynamic Intake) ─────────────── */
function BriefIntakeModal({ onClose, title }) {
  const [saving, setSaving] = useState(false);
  const [f, setF] = useState({
    full_name: "", email: "", phone: "", business_name: "", industry: "",
    team_size: "1-5", bottleneck: "",
  });
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }));

  const submit = async (ev) => {
    ev?.preventDefault();
    if (!f.full_name || !f.email || !f.business_name) {
      toast.error("Name, email and business name are required");
      return;
    }
    setSaving(true);
    try {
      const payload = {
        full_name: f.full_name, email: f.email, phone: f.phone || "",
        business_name: f.business_name, industry: f.industry || "Other",
        team_size: f.team_size, years_in_business: "",
        website: "", service_area: "",
        comms_tools: [], scheduling_tools: [], invoicing_tools: [],
        crm_tools: [], inventory_tools: [], reporting_tools: [],
        tech_frustrations: "",
        bottleneck: f.bottleneck || "General workflow friction",
        secondary_bottleneck: "",
      };
      await axios.post(`${API}/friction-audit`, payload);
      toast.success(`Brief submitted for ${f.business_name}`);
      onClose();
    } catch (e) {
      toast.error(e?.response?.data?.detail || "Submission failed");
    } finally { setSaving(false); }
  };

  return (
    <ActionShell title={title || "New Friction Audit Brief"} subtitle="Adds a real record to the pipeline. Auto-scored + routed to the right engine." onClose={onClose} testId="nds-action-brief-intake">
      <form onSubmit={submit} className="space-y-3">
        <Field label="Full Name *" testId="nds-brief-name">
          <input className={inputCls} value={f.full_name} onChange={set("full_name")} placeholder="Rob Hatch" autoFocus />
        </Field>
        <Field label="Email *" testId="nds-brief-email">
          <input type="email" className={inputCls} value={f.email} onChange={set("email")} placeholder="rob@company.com" />
        </Field>
        <Field label="Phone" testId="nds-brief-phone">
          <input className={inputCls} value={f.phone} onChange={set("phone")} placeholder="214-555-0134" />
        </Field>
        <Field label="Business Name *" testId="nds-brief-business">
          <input className={inputCls} value={f.business_name} onChange={set("business_name")} placeholder="Delgado Refrigeration" />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Industry" testId="nds-brief-industry">
            <input className={inputCls} value={f.industry} onChange={set("industry")} placeholder="HVAC / Trades" />
          </Field>
          <Field label="Team Size">
            <select className={inputCls} value={f.team_size} onChange={set("team_size")}>
              <option>1-5</option><option>6-20</option><option>21-50</option><option>50+</option>
            </select>
          </Field>
        </div>
        <Field label="Primary Bottleneck">
          <textarea className={inputCls} rows={3} value={f.bottleneck} onChange={set("bottleneck")} placeholder="Where is the operator losing money or hours today?" />
        </Field>
        <button type="submit" disabled={saving} data-testid="nds-brief-submit" className="w-full inline-flex items-center justify-center gap-2 px-4 py-3 bg-nex-gold text-nex-navy font-mono text-[0.7rem] tracking-[0.22em] uppercase hover:bg-nex-goldbright disabled:opacity-60 transition-all duration-200">
          <Send className="w-4 h-4" /> {saving ? "Submitting…" : "Submit Brief"}
        </button>
      </form>
    </ActionShell>
  );
}

/* ── 2. New Contact (CRM) ─────────────────────────────────────────── */
function NewContactModal({ onClose, title }) {
  const [saving, setSaving] = useState(false);
  const [f, setF] = useState({ full_name: "", email: "", phone: "", business_name: "", industry: "", stage: "new" });
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }));

  const submit = async (ev) => {
    ev?.preventDefault();
    if (!f.full_name || !f.email) { toast.error("Name and email are required"); return; }
    setSaving(true);
    try {
      await apiClient.post("/crm/contacts", { ...f, source: "os" });
      toast.success(`Contact created · ${f.full_name}`);
      onClose();
    } catch (e) {
      toast.error(e?.response?.data?.detail || "Create failed");
    } finally { setSaving(false); }
  };

  return (
    <ActionShell title={title || "New CRM Contact"} subtitle="Drops into your CRM with a fresh timeline." onClose={onClose} testId="nds-action-new-contact">
      <form onSubmit={submit} className="space-y-3">
        <Field label="Full Name *" testId="nds-contact-name">
          <input className={inputCls} value={f.full_name} onChange={set("full_name")} autoFocus />
        </Field>
        <Field label="Email *" testId="nds-contact-email">
          <input type="email" className={inputCls} value={f.email} onChange={set("email")} />
        </Field>
        <Field label="Phone"><input className={inputCls} value={f.phone} onChange={set("phone")} /></Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Business Name"><input className={inputCls} value={f.business_name} onChange={set("business_name")} /></Field>
          <Field label="Industry"><input className={inputCls} value={f.industry} onChange={set("industry")} /></Field>
        </div>
        <Field label="Stage">
          <select className={inputCls} value={f.stage} onChange={set("stage")}>
            <option value="new">New</option>
            <option value="qualified">Qualified</option>
            <option value="proposal">Proposal</option>
            <option value="won">Won</option>
          </select>
        </Field>
        <button type="submit" disabled={saving} data-testid="nds-contact-submit" className="w-full inline-flex items-center justify-center gap-2 px-4 py-3 bg-nex-gold text-nex-navy font-mono text-[0.7rem] tracking-[0.22em] uppercase hover:bg-nex-goldbright disabled:opacity-60 transition-all duration-200">
          <Send className="w-4 h-4" /> {saving ? "Saving…" : "Create Contact"}
        </button>
      </form>
    </ActionShell>
  );
}

/* ── 3. Send SMS ──────────────────────────────────────────────────── */
function SendSmsModal({ onClose, title }) {
  const [saving, setSaving] = useState(false);
  const [f, setF] = useState({ phone: "", message: "", recipient_name: "" });
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }));

  const submit = async (ev) => {
    ev?.preventDefault();
    if (!f.phone || !f.message) { toast.error("Phone and message required"); return; }
    setSaving(true);
    try {
      await apiClient.post("/admin/sms/test", { ...f, recipient_kind: "contact" });
      toast.success("SMS sent");
      onClose();
    } catch (e) {
      toast.error(e?.response?.data?.detail || "Send failed");
    } finally { setSaving(false); }
  };

  return (
    <ActionShell title={title || "Send SMS"} subtitle="Delivered via your SMS provider · logged to the timeline." onClose={onClose} testId="nds-action-send-sms">
      <form onSubmit={submit} className="space-y-3">
        <Field label="Phone *" testId="nds-sms-phone">
          <input className={inputCls} value={f.phone} onChange={set("phone")} placeholder="+1 214-555-0134" autoFocus />
        </Field>
        <Field label="Recipient Name">
          <input className={inputCls} value={f.recipient_name} onChange={set("recipient_name")} placeholder="Rob Hatch" />
        </Field>
        <Field label="Message *" testId="nds-sms-message">
          <textarea className={inputCls} rows={4} value={f.message} onChange={set("message")} placeholder="Your NexEngines confirmation…" />
        </Field>
        <button type="submit" disabled={saving} data-testid="nds-sms-submit" className="w-full inline-flex items-center justify-center gap-2 px-4 py-3 bg-nex-gold text-nex-navy font-mono text-[0.7rem] tracking-[0.22em] uppercase hover:bg-nex-goldbright disabled:opacity-60 transition-all duration-200">
          <Send className="w-4 h-4" /> {saving ? "Sending…" : "Send"}
        </button>
      </form>
    </ActionShell>
  );
}

/* ── 4. Generic deep-link fallback ───────────────────────────────── */
function OpenModuleModal({ onClose, title, description, href }) {
  return (
    <ActionShell title={title} subtitle="Open the full module — every record, every setting." onClose={onClose} testId="nds-action-open-module">
      {description && <p className="text-nex-silver/85 leading-relaxed">{description}</p>}
      {href ? (
        <Link
          to={href}
          onClick={onClose}
          data-testid="nds-open-module-go"
          className="w-full inline-flex items-center justify-center gap-2 px-4 py-3 bg-nex-gold text-nex-navy font-mono text-[0.7rem] tracking-[0.22em] uppercase hover:bg-nex-goldbright transition-all duration-200 no-underline"
        >
          Open Live Module <ArrowUpRight className="w-4 h-4" />
        </Link>
      ) : (
        <div className="w-full px-4 py-3 border border-white/10 bg-white/[0.02] text-center font-mono text-[0.7rem] tracking-[0.22em] uppercase text-nex-muted">
          Coming Soon
        </div>
      )}
    </ActionShell>
  );
}

/* ── Registry ─────────────────────────────────────────────────────── */
const MODAL_COMPONENTS = {
  brief_intake: BriefIntakeModal,
  new_contact:  NewContactModal,
  send_sms:     SendSmsModal,
  open_module:  OpenModuleModal,
};

export default function ActionModalRegistry() {
  const { openAction, closeAction } = useNdsEditor();
  if (!openAction) return null;
  const Comp = MODAL_COMPONENTS[openAction.kind] || OpenModuleModal;
  return (
    <Comp
      title={openAction.title}
      description={openAction.description}
      href={openAction.href}
      onClose={closeAction}
    />
  );
}
