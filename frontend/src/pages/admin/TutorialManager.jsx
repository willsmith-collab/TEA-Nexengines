import React, { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { apiClient, formatApiError } from "@/lib/auth";
import { ArrowLeft, Upload, Loader2, CheckCircle2, X, Play, Film } from "lucide-react";
import { toast } from "sonner";
import NexWordmark from "@/components/NexWordmark";
import { resetAllTutorials } from "@/lib/tutorials";

const TUTORIAL_SLOTS = [
  { key: "sandbox.overview",  label: "Sandbox Home · Overview",       hint: "First-visit walkthrough of the whole sandbox landing page" },
  { key: "sandbox.crm",       label: "CRM · Customers/Clients/Patients", hint: "Explain the stage pipeline" },
  { key: "sandbox.intake",    label: "Dynamic Intake",                hint: "How the form pipes straight into the CRM" },
  { key: "sandbox.pay",       label: "Stripe Payments",               hint: "Terminal, tap-to-pay, and SMS links" },
  { key: "sandbox.inv",       label: "Automated Invoicing",           hint: "Quote → invoice → paid link" },
  { key: "sandbox.kanban",    label: "Job / Case / Treatment Board",  hint: "Drag cards across the pipeline" },
  { key: "sandbox.analytics", label: "Real-Time Analytics",           hint: "Live KPIs + charts ticking up" },
  { key: "sandbox.sched",     label: "Scheduling",                    hint: "Book any slot in one tap" },
  { key: "sandbox.wf",        label: "Workflow Logic",                hint: "When-this-then-that automation" },
  { key: "sandbox.docs",      label: "Document Vault",                hint: "Upload contracts, photos, forms" },
  { key: "sandbox.notify",    label: "Notifications",                 hint: "Email + SMS broadcast" },
];

const TutorialManager = () => {
  const [items, setItems] = useState({});
  const [busyKey, setBusyKey] = useState(null);

  const load = async () => {
    try {
      const { data } = await apiClient.get("/tutorials");
      setItems(data.items || {});
    } catch (err) { toast.error(formatApiError(err)); }
  };
  useEffect(() => { load(); }, []);

  const upload = async (key, file, title) => {
    if (!file) return;
    if (file.size > 25 * 1024 * 1024) return toast.error("Max 25 MB per clip");
    setBusyKey(key);
    try {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("key", key);
      fd.append("title", title || "");
      await apiClient.post("/admin/tutorials/upload", fd, {
        headers: { "Content-Type": "multipart/form-data" },
      });
      toast.success("Clip uploaded — it'll auto-play for prospects next visit");
      resetAllTutorials();       // so the operator's own browser reshows it
      await load();
    } catch (err) { toast.error(formatApiError(err)); }
    finally { setBusyKey(null); }
  };

  const remove = async (key) => {
    if (!window.confirm("Delete this tutorial clip?")) return;
    try {
      await apiClient.delete(`/admin/tutorials/${key}`);
      toast.success("Deleted");
      await load();
    } catch (err) { toast.error(formatApiError(err)); }
  };

  return (
    <div className="min-h-screen bg-[#0B0F19]">
      <div className="border-b border-nex-border bg-black/40 backdrop-blur">
        <div className="max-w-[1400px] mx-auto px-6 lg:px-10 py-4 flex items-center gap-3">
          <Link to="/admin" className="flex items-center gap-2 text-nex-chrome hover:text-nex-gold">
            <ArrowLeft size={14} /> <NexWordmark size="text-xl" />
          </Link>
          <span className="mono-body text-[10px] tracking-[0.25em] uppercase text-nex-gold">// TUTORIAL VIDEOS</span>
        </div>
      </div>

      <div className="max-w-[1400px] mx-auto px-6 lg:px-10 py-8">
        <div className="mb-6">
          <div className="mono-label mb-2">// 15-SEC WALKTHROUGH LIBRARY</div>
          <h1 className="serif-head text-3xl">Sandbox Tutorial Videos</h1>
          <p className="text-nex-chrome mt-1 text-sm">
            Upload one clip per slot. Files auto-play for prospects when they open that surface.
            Max 25 MB · .mp4, .webm, or .mov · 15–30s recommended.
          </p>
        </div>

        <div className="grid md:grid-cols-2 gap-4">
          {TUTORIAL_SLOTS.map(({ key, label, hint }) => (
            <TutorialSlot
              key={key}
              slot={{ key, label, hint }}
              current={items[key]}
              busy={busyKey === key}
              onUpload={(file, title) => upload(key, file, title)}
              onRemove={() => remove(key)}
            />
          ))}
        </div>
      </div>
    </div>
  );
};

const TutorialSlot = ({ slot, current, busy, onUpload, onRemove }) => {
  const inputRef = useRef(null);
  const [title, setTitle] = useState(current?.title || slot.label);
  useEffect(() => { if (current?.title) setTitle(current.title); }, [current?.title]);

  return (
    <div className="card-industrial corner-tick p-5" data-testid={`tut-slot-${slot.key}`}>
      <div className="flex items-start justify-between mb-3">
        <div>
          <div className="mono-body text-[10px] uppercase tracking-widest text-nex-muted">{slot.key}</div>
          <div className="text-nex-silver font-semibold">{slot.label}</div>
          <div className="mono-body text-[10px] text-nex-muted mt-0.5">{slot.hint}</div>
        </div>
        {current
          ? <span className="mono-body text-[9px] uppercase tracking-widest px-2 py-1 bg-emerald-500/10 border border-emerald-500/40 text-emerald-300 flex items-center gap-1"><CheckCircle2 size={11} /> Live</span>
          : <span className="mono-body text-[9px] uppercase tracking-widest px-2 py-1 border border-nex-border text-nex-muted">Empty</span>}
      </div>

      {current && (
        <video src={current.url} controls className="w-full aspect-video bg-black rounded-md mb-3 border border-nex-border/40" />
      )}

      <div className="grid grid-cols-[1fr_auto] gap-2 mb-2">
        <input value={title} onChange={e => setTitle(e.target.value)} placeholder="Clip title (shown to prospects)" className="input-industrial !py-2 text-xs" data-testid={`tut-title-${slot.key}`} />
      </div>

      <input
        type="file"
        accept=".mp4,.webm,.mov,video/mp4,video/webm,video/quicktime"
        ref={inputRef}
        onChange={e => { const f = e.target.files?.[0]; if (f) onUpload(f, title); e.target.value = ""; }}
        className="hidden"
        data-testid={`tut-file-${slot.key}`}
      />
      <div className="flex gap-2">
        <button
          onClick={() => inputRef.current?.click()}
          disabled={busy}
          data-testid={`tut-upload-${slot.key}`}
          className="tick-btn-primary text-xs !py-2 !px-3 flex-1"
        >
          {busy ? <><Loader2 size={12} className="animate-spin" /> Uploading</> : <><Upload size={12} /> {current ? "Replace clip" : "Upload clip"}</>}
        </button>
        {current && (
          <button onClick={onRemove} data-testid={`tut-delete-${slot.key}`} className="tick-btn-secondary text-xs !py-2 !px-3 text-red-300 hover:border-red-400">
            <X size={12} />
          </button>
        )}
      </div>
      {current && (
        <div className="mono-body text-[9px] text-nex-muted mt-2">
          {(current.size / (1024 * 1024)).toFixed(1)} MB · uploaded by {current.uploaded_by}
        </div>
      )}
    </div>
  );
};

export default TutorialManager;
