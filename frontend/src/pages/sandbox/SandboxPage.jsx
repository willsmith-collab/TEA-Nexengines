import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import axios from "axios";
import { toast } from "sonner";
import {
  Activity, Users, Briefcase, DollarSign, Calendar, FileText, Zap, Bell,
  KanbanSquare, ClipboardList, Layers, Sparkles, ShieldCheck, Lock,
  Package, Database, Bug, Building2, Cable, UserSquare, PanelsTopLeft,
  Trash2, Plus, Loader2, ChevronRight, Timer, RefreshCw, CreditCard,
  CheckCircle2, ArrowRight, Play,
} from "lucide-react";
import NexWordmark from "@/components/NexWordmark";

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;

// -----------------------------------------------------------
// Session countdown badge (public demos live for 48h)
// -----------------------------------------------------------
const useCountdown = (expiresAt) => {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!expiresAt) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [expiresAt]);
  if (!expiresAt) return null;
  const ms = new Date(expiresAt).getTime() - now;
  if (ms <= 0) return "Expired";
  const h = Math.floor(ms / 3600000);
  const m = Math.floor((ms % 3600000) / 60000);
  const s = Math.floor((ms % 60000) / 1000);
  return `${h}h ${m}m ${s}s`;
};

// -----------------------------------------------------------
// Root page (both /sandbox and /admin/sandbox)
// -----------------------------------------------------------
const SandboxPage = ({ isPresenter = false }) => {
  const nav = useNavigate();
  const { sessionId: urlSessionId } = useParams();
  const [session, setSession] = useState(null);
  const [preset, setPreset] = useState(null);
  const [records, setRecords] = useState([]);
  const [activity, setActivity] = useState([]);
  const [industries, setIndustries] = useState([]);
  const [loading, setLoading] = useState(true);
  const [payModal, setPayModal] = useState(null);   // invoice being paid

  // --------- API helpers ---------
  const refresh = useCallback(async (sid) => {
    if (!sid) return;
    try {
      const [s, r, a] = await Promise.all([
        axios.get(`${API}/sandbox/session/${sid}`),
        axios.get(`${API}/sandbox/session/${sid}/records`),
        axios.get(`${API}/sandbox/session/${sid}/activity?limit=25`),
      ]);
      setSession(s.data.session);
      setPreset(s.data.industry_preset);
      setRecords(r.data.items);
      setActivity(a.data.items);
    } catch (err) {
      toast.error("Sandbox session unavailable — starting a fresh one.");
      localStorage.removeItem("nex_sandbox_session");
      window.location.href = "/sandbox";
    }
  }, []);

  // --------- Bootstrap ---------
  useEffect(() => {
    (async () => {
      try {
        const inds = await axios.get(`${API}/sandbox/industries`);
        setIndustries(inds.data.industries);
      } catch { /* ignore */ }

      let sid = urlSessionId || localStorage.getItem("nex_sandbox_session");
      if (!sid) {
        const { data } = await axios.post(`${API}/sandbox/session`, { industry: "field_services" });
        sid = data.session.id;
        localStorage.setItem("nex_sandbox_session", sid);
      }
      await refresh(sid);
      setLoading(false);
    })();
  }, []);

  // Live polling — activity feed feels alive
  useEffect(() => {
    if (!session?.id) return;
    const t = setInterval(() => refresh(session.id), 5000);
    return () => clearInterval(t);
  }, [session?.id, refresh]);

  const switchIndustry = async (key) => {
    if (!session?.id || key === session.industry) return;
    setLoading(true);
    await axios.post(`${API}/sandbox/session/${session.id}/switch`, { industry: key });
    await refresh(session.id);
    setLoading(false);
    toast.success(`Re-skinned to ${industries.find(i => i.key === key)?.label || key}`);
  };

  const purge = async () => {
    if (!session?.id) return;
    if (!window.confirm("Reset the sandbox for a fresh pitch? All demo data will be wiped.")) return;
    try {
      const token = localStorage.getItem("nex_token");
      await axios.post(`${API}/sandbox/session/${session.id}/purge`, {}, {
        headers: { Authorization: `Bearer ${token}` },
      });
      await refresh(session.id);
      toast.success("Sandbox reset · ready for the next prospect");
    } catch (err) {
      toast.error("Sign in as an admin to purge.");
    }
  };

  const countdown = useCountdown(session?.expires_at);
  const kpis = session?.kpis || {};

  const contacts    = records.filter(r => r.kind === "contact");
  const jobs        = records.filter(r => r.kind === "job");
  const invoices    = records.filter(r => r.kind === "invoice");
  const appointments= records.filter(r => r.kind === "appointment");
  const docs        = records.filter(r => r.kind === "document");

  if (loading || !session || !preset) {
    return (
      <div className="min-h-screen bg-[#0B0F19] flex items-center justify-center">
        <Loader2 className="animate-spin text-nex-gold" size={28} />
      </div>
    );
  }

  const t = preset.terminology;

  return (
    <div className="min-h-screen bg-[#0B0F19] text-nex-silver">
      {/* HEADER */}
      <div className="border-b-2 border-nex-gold/40 bg-black/60 backdrop-blur sticky top-0 z-30">
        <div className="max-w-[1500px] mx-auto px-5 lg:px-10 py-4 flex items-center justify-between gap-4">
          <div className="flex items-center gap-4 min-w-0">
            <NexWordmark size="text-xl" />
            <span className="mono-body text-[10px] tracking-[0.3em] uppercase text-nex-gold shrink-0">
              // SANDBOX{isPresenter ? " · PRESENTER" : ""}
            </span>
          </div>
          <div className="flex items-center gap-2 flex-wrap justify-end">
            {/* Industry switcher */}
            {industries.map(i => (
              <button
                key={i.key}
                onClick={() => switchIndustry(i.key)}
                data-testid={`industry-${i.key}`}
                className={`mono-body text-[10px] uppercase tracking-[0.15em] px-3 py-1.5 border transition-colors ${
                  session.industry === i.key
                    ? "border-nex-gold text-nex-gold bg-nex-gold/10"
                    : "border-nex-border text-nex-chrome hover:border-nex-gold hover:text-nex-gold"
                }`}
              >
                {i.label.split(",")[0]}
              </button>
            ))}
            {isPresenter && (
              <button onClick={purge} data-testid="purge-btn"
                className="mono-body text-[10px] uppercase tracking-[0.15em] px-3 py-1.5 border border-red-400/40 text-red-300 hover:bg-red-500/10 flex items-center gap-1">
                <RefreshCw size={12} /> Reset
              </button>
            )}
            {countdown && !isPresenter && (
              <span data-testid="session-countdown" className="mono-body text-[10px] uppercase tracking-[0.15em] px-3 py-1.5 border border-nex-border text-nex-chrome flex items-center gap-1">
                <Timer size={12} className="text-nex-gold" /> {countdown}
              </span>
            )}
          </div>
        </div>
      </div>

      {/* KPI STRIP (live-ticking) */}
      <div className="border-b border-nex-border bg-black/30">
        <div className="max-w-[1500px] mx-auto px-5 lg:px-10 py-4 grid grid-cols-2 md:grid-cols-4 gap-3">
          <Kpi label={preset.kpi_labels.revenue}  value={`$${Math.round(kpis.revenue_usd || 0).toLocaleString()}`} accent="text-nex-gold" testid="kpi-revenue" />
          <Kpi label={preset.kpi_labels.pipeline} value={kpis.open_pipeline ?? 0}                                accent="text-nex-silver" testid="kpi-pipeline" />
          <Kpi label={preset.kpi_labels.active}   value={kpis.staff_active ?? 0}                                 accent="text-emerald-300" testid="kpi-active" />
          <Kpi label={preset.kpi_labels.avg}      value={`$${Math.round(kpis.avg_ticket || 0).toLocaleString()}`} accent="text-cyan-300" testid="kpi-avg" />
        </div>
        <div className="max-w-[1500px] mx-auto px-5 lg:px-10 pb-3 mono-body text-[10px] text-nex-muted">
          {preset.tagline} · session {session.id.slice(0, 8)} · {kpis.actions_total || 0} actions logged
        </div>
      </div>

      {/* MAIN GRID */}
      <div className="max-w-[1500px] mx-auto px-5 lg:px-10 py-8 grid lg:grid-cols-[1fr_320px] gap-6">
        <div className="space-y-6">
          {/* TOP 10 INTERACTIVE */}
          <SectionHeader label="10 · Live Capabilities" note="Interact with any tile — metrics update in real time." />
          <div className="grid md:grid-cols-2 gap-5">
            <TileCRM        preset={preset} session={session} refresh={refresh} contacts={contacts} />
            <TileIntake     preset={preset} session={session} refresh={refresh} />
            <TilePayments   preset={preset} session={session} refresh={refresh} invoices={invoices} onPay={setPayModal} />
            <TileInvoicing  preset={preset} session={session} refresh={refresh} contacts={contacts} />
            <TileKanban     preset={preset} session={session} refresh={refresh} jobs={jobs} />
            <TileAnalytics  preset={preset} kpis={kpis} activity={activity} />
            <TileScheduling preset={preset} session={session} refresh={refresh} appointments={appointments} contacts={contacts} />
            <TileWorkflow   preset={preset} session={session} refresh={refresh} />
            <TileDocs       preset={preset} session={session} refresh={refresh} docs={docs} />
            <TileNotify     preset={preset} session={session} refresh={refresh} />
          </div>

          {/* PREVIEW TILES */}
          <SectionHeader label="10 · Coming in Session" note="Preview surfaces — we activate these live during the pitch." />
          <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-4">
            {PREVIEW_TILES.map(p => <PreviewTile key={p.label} {...p} />)}
          </div>
        </div>

        {/* ACTIVITY FEED */}
        <ActivityFeed activity={activity} />
      </div>

      {/* PAY MODAL */}
      {payModal && (
        <PayModal
          invoice={payModal}
          onClose={() => setPayModal(null)}
          session={session}
          preset={preset}
          refresh={refresh}
        />
      )}
    </div>
  );
};

// -----------------------------------------------------------
// Shared primitives
// -----------------------------------------------------------
const Kpi = ({ label, value, accent, testid }) => (
  <div data-testid={testid} className="border border-nex-border p-3">
    <div className="mono-body text-[10px] uppercase tracking-[0.2em] text-nex-muted">{label}</div>
    <div className={`serif-head text-2xl ${accent}`}>{value}</div>
  </div>
);

const SectionHeader = ({ label, note }) => (
  <div className="flex items-end justify-between mt-2">
    <div>
      <div className="mono-label">// {label.toUpperCase()}</div>
      <div className="mono-body text-[10px] text-nex-muted mt-1">{note}</div>
    </div>
  </div>
);

const Tile = ({ testid, Icon, title, subtitle, children }) => (
  <div data-testid={testid} className="card-industrial corner-tick p-5">
    <div className="flex items-start gap-3 mb-3">
      <div className="w-9 h-9 border border-nex-gold/40 bg-nex-gold/10 flex items-center justify-center shrink-0">
        <Icon size={16} className="text-nex-gold" />
      </div>
      <div className="min-w-0">
        <div className="mono-body text-[11px] uppercase tracking-[0.2em] text-nex-silver">{title}</div>
        {subtitle && <div className="mono-body text-[10px] text-nex-muted mt-0.5">{subtitle}</div>}
      </div>
    </div>
    <div>{children}</div>
  </div>
);

const btnPrimary = "mono-body text-[10px] uppercase tracking-[0.15em] px-3 py-2 bg-nex-gold text-black font-bold hover:bg-nex-gold/90 flex items-center justify-center gap-1 disabled:opacity-50";
const btnSecondary = "mono-body text-[10px] uppercase tracking-[0.15em] px-3 py-2 border border-nex-border text-nex-chrome hover:border-nex-gold hover:text-nex-gold flex items-center justify-center gap-1 disabled:opacity-50";

// -----------------------------------------------------------
// TILES · Interactive
// -----------------------------------------------------------
const TileCRM = ({ preset, session, refresh, contacts }) => {
  const t = preset.terminology;
  return (
    <Tile testid="tile-crm" Icon={Users}
      title={`Unified CRM · ${t.contact_plural}`}
      subtitle={`${contacts.length} live · click any stage to advance`}>
      <div className="space-y-2 max-h-52 overflow-auto pr-1">
        {contacts.map(c => (
          <button key={c.id} data-testid={`crm-row-${c.id}`}
            onClick={async () => {
              const stages = preset.kanban_stages;
              const idx = stages.indexOf(c.data.stage);
              const next = stages[(idx + 1) % stages.length];
              await axios.patch(`${API}/sandbox/session/${session.id}/records/${c.id}`, { data: { stage: next } });
              await refresh(session.id);
              toast.success(`${c.data.name} → ${next}`);
            }}
            className="w-full flex items-center justify-between px-3 py-2 border border-nex-border/60 hover:border-nex-gold hover:bg-nex-gold/5 text-left group">
            <div className="min-w-0">
              <div className="text-sm text-nex-silver truncate">{c.data.name}</div>
              <div className="mono-body text-[10px] text-nex-muted truncate">{c.data.business}</div>
            </div>
            <span className="mono-body text-[9px] uppercase tracking-[0.15em] text-nex-gold shrink-0 flex items-center gap-1">
              {c.data.stage} <ChevronRight size={11} />
            </span>
          </button>
        ))}
      </div>
    </Tile>
  );
};

const TileIntake = ({ preset, session, refresh }) => {
  const t = preset.terminology;
  const [name, setName] = useState("");
  const [busi, setBusi] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (!name.trim()) return toast.error(`${t.contact} name required`);
    setBusy(true);
    await axios.post(`${API}/sandbox/session/${session.id}/records`, {
      kind: "contact",
      data: { name: name.trim(), business: busi.trim(), stage: preset.kanban_stages[0] },
    });
    setName(""); setBusi("");
    await refresh(session.id);
    setBusy(false);
    toast.success(`New ${t.contact.toLowerCase()} intake captured`);
  };
  return (
    <Tile testid="tile-intake" Icon={ClipboardList}
      title="Dynamic Intake Form"
      subtitle="Adds directly to the CRM · zero glue code">
      <div className="space-y-2">
        <input data-testid="intake-name"  value={name} onChange={e=>setName(e.target.value)} placeholder={`${t.contact} name`} className="input-industrial !py-2 text-sm" />
        <input data-testid="intake-busi"  value={busi} onChange={e=>setBusi(e.target.value)} placeholder="Business / notes" className="input-industrial !py-2 text-sm" />
        <button data-testid="intake-submit" onClick={submit} disabled={busy} className={btnPrimary + " w-full"}>
          {busy ? <Loader2 size={12} className="animate-spin" /> : <Plus size={12} />} Capture Intake
        </button>
      </div>
    </Tile>
  );
};

const TilePayments = ({ preset, invoices, onPay }) => {
  const t = preset.terminology;
  const open = invoices.filter(i => i.data.status !== "paid");
  return (
    <Tile testid="tile-payments" Icon={CreditCard}
      title="Simulated Stripe Payments"
      subtitle="Test card 4242 · watch the KPIs tick">
      {open.length === 0 ? (
        <div className="mono-body text-[10px] text-nex-muted p-3 text-center border border-dashed border-nex-border">
          No open {t.invoice.toLowerCase()}s. Issue one from Invoicing →
        </div>
      ) : (
        <div className="space-y-2">
          {open.map(i => (
            <button key={i.id} data-testid={`pay-inv-${i.id}`} onClick={() => onPay(i)}
              className="w-full flex items-center justify-between px-3 py-2 border border-nex-gold/40 bg-nex-gold/5 hover:bg-nex-gold/10 text-left">
              <div className="min-w-0">
                <div className="text-sm text-nex-silver truncate">{i.data.contact}</div>
                <div className="mono-body text-[10px] text-nex-muted">{t.invoice} · Test Mode</div>
              </div>
              <div className="mono-body text-[11px] text-nex-gold shrink-0 flex items-center gap-1">
                ${Number(i.data.amount).toLocaleString()} <ArrowRight size={12} />
              </div>
            </button>
          ))}
        </div>
      )}
    </Tile>
  );
};

const TileInvoicing = ({ preset, session, refresh, contacts }) => {
  const t = preset.terminology;
  const [contact, setContact] = useState("");
  const [amount, setAmount] = useState("");
  const submit = async () => {
    const amt = parseFloat(amount);
    if (!contact || !amt) return toast.error(`${t.contact} + amount required`);
    await axios.post(`${API}/sandbox/session/${session.id}/records`, {
      kind: "invoice",
      data: { contact, amount: amt, status: "unpaid", issued_at: new Date().toISOString() },
    });
    setAmount("");
    await refresh(session.id);
    toast.success(`${t.invoice} issued for $${amt}`);
  };
  return (
    <Tile testid="tile-invoicing" Icon={DollarSign}
      title={`Automated ${t.invoice}`}
      subtitle="Quote → invoice → payment link in seconds">
      <div className="space-y-2">
        <select data-testid="inv-contact" value={contact} onChange={e=>setContact(e.target.value)} className="input-industrial !py-2 text-sm">
          <option value="">Choose {t.contact.toLowerCase()}…</option>
          {contacts.map(c => <option key={c.id} value={c.data.name}>{c.data.name}</option>)}
        </select>
        <div className="flex gap-2">
          <input data-testid="inv-amount" value={amount} onChange={e=>setAmount(e.target.value)} placeholder="$ Amount" type="number" className="input-industrial !py-2 text-sm flex-1" />
          <button data-testid="inv-submit" onClick={submit} className={btnPrimary}>Issue</button>
        </div>
      </div>
    </Tile>
  );
};

const TileKanban = ({ preset, session, refresh, jobs }) => {
  const stages = preset.kanban_stages;
  const advance = async (j) => {
    const idx = stages.indexOf(j.data.stage);
    const next = stages[(idx + 1) % stages.length];
    await axios.patch(`${API}/sandbox/session/${session.id}/records/${j.id}`, { data: { stage: next } });
    await refresh(session.id);
  };
  return (
    <Tile testid="tile-kanban" Icon={KanbanSquare}
      title={`${preset.terminology.job} Board`}
      subtitle="Tap any card to move it forward">
      <div className="grid grid-cols-4 gap-1.5 mt-1">
        {stages.map(s => (
          <div key={s} className="border border-nex-border/50 p-1.5 min-h-[110px]">
            <div className="mono-body text-[9px] uppercase tracking-[0.1em] text-nex-muted mb-1 truncate">{s}</div>
            <div className="space-y-1">
              {jobs.filter(j => j.data.stage === s).map(j => (
                <button key={j.id} data-testid={`kanban-card-${j.id}`} onClick={() => advance(j)}
                  className="w-full text-left px-1.5 py-1 border border-nex-gold/30 bg-nex-gold/5 hover:bg-nex-gold/15">
                  <div className="text-[10px] text-nex-silver truncate">{j.data.title}</div>
                  <div className="mono-body text-[9px] text-nex-gold">${j.data.value}</div>
                </button>
              ))}
            </div>
          </div>
        ))}
      </div>
    </Tile>
  );
};

const TileAnalytics = ({ preset, kpis, activity }) => {
  const bars = activity.slice(0, 12).reverse();
  return (
    <Tile testid="tile-analytics" Icon={Activity}
      title="Real-Time Analytics"
      subtitle="Each action pushes new data live">
      <div className="grid grid-cols-2 gap-2 mb-3">
        <MiniStat label={preset.kpi_labels.revenue} value={`$${Math.round(kpis.revenue_usd || 0).toLocaleString()}`} />
        <MiniStat label="Actions" value={kpis.actions_total || 0} />
      </div>
      <div className="flex items-end gap-1 h-16">
        {bars.length === 0 && <div className="text-[10px] text-nex-muted">Take an action to populate the chart.</div>}
        {bars.map((_, i) => (
          <div key={i} className="flex-1 bg-nex-gold/50 hover:bg-nex-gold transition-all"
               style={{ height: `${20 + (i % 5) * 15 + Math.random() * 20}%` }} />
        ))}
      </div>
    </Tile>
  );
};

const MiniStat = ({ label, value }) => (
  <div className="border border-nex-border/50 px-2 py-1.5">
    <div className="mono-body text-[9px] uppercase text-nex-muted tracking-[0.15em]">{label}</div>
    <div className="text-nex-gold text-sm">{value}</div>
  </div>
);

const TileScheduling = ({ preset, session, refresh, appointments, contacts }) => {
  const t = preset.terminology;
  const slots = ["9:00 AM", "11:30 AM", "2:00 PM", "4:15 PM"];
  const [contact, setContact] = useState("");
  const [slot, setSlot] = useState(slots[0]);
  const book = async () => {
    if (!contact) return toast.error(`Pick a ${t.contact.toLowerCase()}`);
    await axios.post(`${API}/sandbox/session/${session.id}/records`, {
      kind: "appointment",
      data: { contact, at: `Today · ${slot}`, service: preset.terminology.appointment },
    });
    await refresh(session.id);
    toast.success(`${t.appointment} confirmed for ${contact} @ ${slot}`);
  };
  return (
    <Tile testid="tile-scheduling" Icon={Calendar}
      title={`${t.appointment} Booking`}
      subtitle="Resource-aware calendar · instant confirmation">
      <div className="space-y-2">
        <select data-testid="sched-contact" value={contact} onChange={e=>setContact(e.target.value)} className="input-industrial !py-2 text-sm">
          <option value="">Pick {t.contact.toLowerCase()}…</option>
          {contacts.map(c => <option key={c.id} value={c.data.name}>{c.data.name}</option>)}
        </select>
        <div className="flex gap-1 flex-wrap">
          {slots.map(s => (
            <button key={s} data-testid={`slot-${s}`} onClick={()=>setSlot(s)}
              className={`mono-body text-[10px] px-2 py-1 border ${slot === s ? "border-nex-gold text-nex-gold bg-nex-gold/10" : "border-nex-border text-nex-chrome hover:border-nex-gold"}`}>
              {s}
            </button>
          ))}
        </div>
        <button data-testid="sched-book" onClick={book} className={btnPrimary + " w-full"}>
          <Calendar size={12} /> Confirm {t.appointment}
        </button>
        {appointments.length > 0 && (
          <div className="mono-body text-[10px] text-nex-muted pt-1">Latest: {appointments[0].data.contact} · {appointments[0].data.at}</div>
        )}
      </div>
    </Tile>
  );
};

const TileWorkflow = ({ preset, session, refresh }) => {
  const [busy, setBusy] = useState(false);
  const trigger = async () => {
    setBusy(true);
    await axios.post(`${API}/sandbox/session/${session.id}/workflow/trigger`, {
      when_field: "stage",
      when_value: preset.kanban_stages[preset.kanban_stages.length - 1],
      then_action: "send_notification",
      then_message: `Auto-notify: ${preset.terminology.job} closed · trigger CSAT SMS`,
    });
    await refresh(session.id);
    setBusy(false);
    toast.success("Workflow rule fired · check activity feed");
  };
  return (
    <Tile testid="tile-workflow" Icon={Zap}
      title="Automated Workflow Logic"
      subtitle={`When "${preset.kanban_stages[preset.kanban_stages.length - 1]}" → Send CSAT`}>
      <div className="mono-body text-[10px] leading-relaxed text-nex-chrome mb-3 p-2 border-l-2 border-nex-gold/60 bg-nex-gold/5">
        <span className="text-nex-gold">WHEN</span> {preset.terminology.job} stage = <span className="text-nex-silver">{preset.kanban_stages[preset.kanban_stages.length - 1]}</span><br />
        <span className="text-nex-gold">THEN</span> auto-send follow-up SMS &amp; email
      </div>
      <button data-testid="wf-trigger" onClick={trigger} disabled={busy} className={btnPrimary + " w-full"}>
        {busy ? <Loader2 size={12} className="animate-spin" /> : <Play size={12} />} Fire Rule
      </button>
    </Tile>
  );
};

const TileDocs = ({ preset, session, refresh, docs }) => {
  const fake = ["Insurance-Cert.pdf", "PO-4471.xlsx", "Photo-Site-A.jpg", "Contract-v2.docx"];
  const upload = async () => {
    const name = fake[Math.floor(Math.random() * fake.length)];
    await axios.post(`${API}/sandbox/session/${session.id}/records`, {
      kind: "document",
      data: { name, size_kb: 120 + Math.floor(Math.random() * 900) },
    });
    await refresh(session.id);
    toast.success(`Filed ${name}`);
  };
  return (
    <Tile testid="tile-docs" Icon={FileText}
      title="Document Vault"
      subtitle="Secure storage · tag any file to a record">
      <button data-testid="doc-upload" onClick={upload} className={btnSecondary + " w-full mb-2"}>
        <Plus size={12} /> Simulate Upload
      </button>
      <div className="space-y-1 max-h-28 overflow-auto">
        {docs.slice(0, 5).map(d => (
          <div key={d.id} className="flex items-center justify-between text-[11px] text-nex-chrome border-b border-nex-border/30 py-1">
            <span className="truncate mr-2">{d.data.name}</span>
            <span className="mono-body text-[9px] text-nex-muted shrink-0">{d.data.size_kb} KB</span>
          </div>
        ))}
        {docs.length === 0 && <div className="mono-body text-[10px] text-nex-muted">No files yet.</div>}
      </div>
    </Tile>
  );
};

const TileNotify = ({ preset, session, refresh }) => {
  const [channel, setChannel] = useState("email");
  const send = async () => {
    await axios.post(`${API}/sandbox/session/${session.id}/records`, {
      kind: "notification",
      data: { channel, body: `${preset.terminology.contact} broadcast · ${new Date().toLocaleTimeString()}` },
    });
    // Log via workflow-style activity so it shows in feed
    await axios.post(`${API}/sandbox/session/${session.id}/workflow/trigger`, {
      when_field: "channel",
      when_value: channel,
      then_action: `notify_${channel}`,
      then_message: `Broadcast ${channel} to all ${preset.terminology.contact_plural.toLowerCase()}`,
    });
    await refresh(session.id);
    toast.success(`${channel.toUpperCase()} broadcast dispatched`);
  };
  return (
    <Tile testid="tile-notify" Icon={Bell}
      title="Notifications & Alerts"
      subtitle="Email · SMS · triggered on any status change">
      <div className="flex gap-1 mb-2">
        {["email", "sms"].map(c => (
          <button key={c} onClick={()=>setChannel(c)} data-testid={`notify-ch-${c}`}
            className={`flex-1 mono-body text-[10px] px-2 py-1.5 border ${channel === c ? "border-nex-gold text-nex-gold bg-nex-gold/10" : "border-nex-border text-nex-chrome hover:border-nex-gold"}`}>
            {c.toUpperCase()}
          </button>
        ))}
      </div>
      <button data-testid="notify-send" onClick={send} className={btnPrimary + " w-full"}>
        <Bell size={12} /> Broadcast Now
      </button>
    </Tile>
  );
};

// -----------------------------------------------------------
// PREVIEW TILES · 10 "coming in session"
// -----------------------------------------------------------
const PREVIEW_TILES = [
  { Icon: Sparkles,    label: "Natural-Language UI Mods",     desc: "Prompt the platform to add a column, hide a field, or re-brand a button — live." },
  { Icon: UserSquare,  label: "Client / Patient Portals",     desc: "External surfaces for prospects to review jobs, approve quotes, upload files." },
  { Icon: ShieldCheck, label: "Role-Based Access (RBAC)",     desc: "Distinct views for Admin, Field Staff, and Client — enforced end-to-end." },
  { Icon: Database,    label: "Custom Schema on the Fly",     desc: "Add fields, tables, and relations without a migration or a developer." },
  { Icon: Lock,        label: "Native Auth · SSO · OTP",      desc: "Google, magic link, PIN, or hardware key — all first-class." },
  { Icon: Timer,       label: "Staff Time & Activity Logs",   desc: "Clock-in, job timers, billable-hour reconciliation." },
  { Icon: Package,     label: "Inventory & Service Catalog",  desc: "Stock levels, service packages, dynamic pricing tiers." },
  { Icon: Bug,         label: "Instant Logic Debugging",      desc: "Change business rules live — no dev push, no downtime." },
  { Icon: Building2,   label: "Multi-Location · Multi-Tenant",desc: "Branches, franchises, and divisions from one login." },
  { Icon: Cable,       label: "API & Legacy Connectivity",    desc: "Bridge to old databases, POS systems, and vendor APIs." },
];

const PreviewTile = ({ Icon, label, desc }) => (
  <div className="card-industrial corner-tick p-4 hover:border-nex-gold/60 transition-colors">
    <div className="flex items-start gap-3">
      <div className="w-9 h-9 border border-nex-border flex items-center justify-center shrink-0">
        <Icon size={15} className="text-nex-chrome" />
      </div>
      <div className="min-w-0">
        <div className="mono-body text-[10px] uppercase tracking-[0.2em] text-nex-silver">{label}</div>
        <div className="mono-body text-[10px] text-nex-muted mt-1 leading-relaxed">{desc}</div>
        <div className="mono-body text-[9px] uppercase tracking-[0.2em] text-nex-gold mt-2">Live demo · coming in session</div>
      </div>
    </div>
  </div>
);

// -----------------------------------------------------------
// ACTIVITY FEED (sticky right rail)
// -----------------------------------------------------------
const ActivityFeed = ({ activity }) => (
  <aside className="lg:sticky lg:top-40 h-fit">
    <div className="card-industrial corner-tick p-4">
      <div className="flex items-center gap-2 mb-3">
        <span className="w-1.5 h-1.5 rounded-full bg-nex-gold animate-pulse-gold" />
        <div className="mono-label">// LIVE SYSTEM FEED</div>
      </div>
      <div className="space-y-2 max-h-[560px] overflow-auto pr-1" data-testid="activity-feed">
        {activity.length === 0 && <div className="mono-body text-[10px] text-nex-muted">Nothing yet — take an action.</div>}
        {activity.map(a => (
          <div key={a.id} className="border-l-2 border-nex-gold/40 pl-2 py-1">
            <div className="text-[11px] text-nex-silver leading-tight">
              <span className="text-nex-gold">{a.verb}</span> <span className="text-nex-chrome">{a.subject}</span>
            </div>
            <div className="mono-body text-[9px] text-nex-muted mt-0.5">
              {new Date(a.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}
              {a.meta?.amount && <> · ${Number(a.meta.amount).toLocaleString()}</>}
            </div>
          </div>
        ))}
      </div>
    </div>
  </aside>
);

// -----------------------------------------------------------
// PAY MODAL (fake Stripe test-card flow)
// -----------------------------------------------------------
const PayModal = ({ invoice, onClose, session, preset, refresh }) => {
  const [card, setCard] = useState("4242 4242 4242 4242");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const pay = async () => {
    setBusy(true);
    await new Promise(r => setTimeout(r, 900));   // fake network latency
    await axios.post(`${API}/sandbox/session/${session.id}/pay`, {
      invoice_id: invoice.id,
      card_last4: card.replace(/\D/g, "").slice(-4),
    });
    setBusy(false); setDone(true);
    await refresh(session.id);
    setTimeout(onClose, 1400);
  };
  return (
    <div className="fixed inset-0 bg-black/70 backdrop-blur-sm z-50 flex items-center justify-center px-4" onClick={onClose}>
      <div className="card-industrial corner-tick p-6 w-full max-w-md" onClick={e => e.stopPropagation()} data-testid="pay-modal">
        <div className="mono-label mb-2">// STRIPE TEST MODE</div>
        <div className="serif-head text-2xl mb-1">Charge {preset.terminology.contact}</div>
        <div className="mono-body text-[11px] text-nex-muted mb-4">
          {invoice.data.contact} · <span className="text-nex-gold">${Number(invoice.data.amount).toLocaleString()}</span>
        </div>
        {done ? (
          <div className="text-center py-6">
            <CheckCircle2 size={56} className="text-emerald-300 mx-auto mb-3" />
            <div className="mono-body text-[11px] uppercase tracking-[0.2em] text-emerald-300">Payment Successful</div>
            <div className="mono-body text-[10px] text-nex-muted mt-1">KPIs updating in real time…</div>
          </div>
        ) : (
          <>
            <label className="mono-body text-[10px] uppercase tracking-[0.15em] text-nex-muted">Card Number</label>
            <input data-testid="pay-card-input" value={card} onChange={e=>setCard(e.target.value)} className="input-industrial mt-1 mb-4" />
            <button data-testid="pay-submit" onClick={pay} disabled={busy} className={btnPrimary + " w-full !py-3"}>
              {busy ? <><Loader2 size={13} className="animate-spin" /> Processing</> : <>Pay ${Number(invoice.data.amount).toLocaleString()}</>}
            </button>
            <div className="mono-body text-[9px] text-nex-muted mt-2 text-center">Test-mode only · no real card is charged</div>
          </>
        )}
      </div>
    </div>
  );
};

export default SandboxPage;
