import React, { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { apiClient, formatApiError } from "@/lib/auth";
import {
  ArrowLeft, MessageSquare, Send, Loader2, Search, RefreshCw, CheckCircle2,
  AlertTriangle, XCircle, MinusCircle, Radio, Zap, PauseCircle,
} from "lucide-react";
import { toast } from "sonner";

const REFRESH_MS = 10000;

const statusMeta = {
  sent:                { label: "Sent",             color: "text-emerald-300", bg: "bg-emerald-500/10 border-emerald-500/30", Icon: CheckCircle2 },
  gateway_error:       { label: "Gateway error",    color: "text-red-300",     bg: "bg-red-500/10 border-red-500/30",         Icon: XCircle },
  failure:             { label: "Failure",          color: "text-red-300",     bg: "bg-red-500/10 border-red-500/30",         Icon: XCircle },
  invalid_phone:       { label: "Invalid phone",    color: "text-amber-300",   bg: "bg-amber-500/10 border-amber-500/30",     Icon: AlertTriangle },
  no_gateway:          { label: "No gateway",       color: "text-amber-300",   bg: "bg-amber-500/10 border-amber-500/30",     Icon: AlertTriangle },
  skipped_disabled:    { label: "Skipped · disabled", color: "text-nex-muted", bg: "bg-white/5 border-white/10",              Icon: PauseCircle },
  skipped_optout:      { label: "Skipped · opt-out", color: "text-nex-muted",  bg: "bg-white/5 border-white/10",              Icon: MinusCircle },
  skipped_no_phone:    { label: "Skipped · no phone", color: "text-nex-muted", bg: "bg-white/5 border-white/10",              Icon: MinusCircle },
  skipped_category_optout: { label: "Skipped · cat opt-out", color: "text-nex-muted", bg: "bg-white/5 border-white/10",       Icon: MinusCircle },
  queued:              { label: "Queued",           color: "text-nex-chrome",  bg: "bg-white/5 border-white/10",              Icon: Loader2 },
};

const StatusBadge = ({ status }) => {
  const m = statusMeta[status] || { label: status, color: "text-nex-chrome", bg: "bg-white/5 border-white/10", Icon: MessageSquare };
  const { Icon } = m;
  return (
    <span
      className={`inline-flex items-center gap-1.5 px-2 py-1 border ${m.bg} ${m.color} mono-body text-[10px] tracking-[0.1em] uppercase`}
      data-testid={`status-badge-${status}`}
    >
      <Icon size={11} /> {m.label}
    </span>
  );
};

const fmtTime = (iso) => {
  if (!iso) return "—";
  try { return new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }); }
  catch { return iso.slice(0, 16); }
};

const SmsConsolePage = () => {
  const [config, setConfig] = useState(null);
  const [summary, setSummary] = useState(null);
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");   // "" = default (hide disabled)
  const [autoRefresh, setAutoRefresh] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  // Test send widget
  const [testPhone, setTestPhone] = useState("");
  const [testMsg, setTestMsg] = useState("");
  const [testBusy, setTestBusy] = useState(false);
  const [lastTest, setLastTest] = useState(null);
  const timerRef = useRef(null);

  const load = async (silent = false) => {
    if (!silent) setRefreshing(true);
    try {
      const params = new URLSearchParams();
      params.set("limit", "200");
      if (statusFilter) {
        params.set("status", statusFilter);
      } else {
        params.set("hide_disabled", "true");
      }
      if (search.trim()) params.set("search", search.trim());
      const [cfg, sum, logs] = await Promise.all([
        apiClient.get("/admin/sms/config"),
        apiClient.get("/admin/sms/summary?days=7"),
        apiClient.get(`/admin/sms/logs?${params.toString()}`),
      ]);
      setConfig(cfg.data);
      setSummary(sum.data);
      setItems(logs.data.items || []);
    } catch (err) {
      if (!silent) toast.error(formatApiError(err));
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  };

  // Initial + on filter change
  useEffect(() => { load(); /* eslint-disable-next-line */ }, [statusFilter]);

  // Debounced search
  useEffect(() => {
    const t = setTimeout(() => load(true), 350);
    return () => clearTimeout(t);
    // eslint-disable-next-line
  }, [search]);

  // Auto-refresh
  useEffect(() => {
    if (!autoRefresh) return;
    timerRef.current = setInterval(() => load(true), REFRESH_MS);
    return () => clearInterval(timerRef.current);
    // eslint-disable-next-line
  }, [autoRefresh, statusFilter, search]);

  const sendTest = async (e) => {
    e.preventDefault();
    if (!testPhone.trim()) return toast.error("Enter a phone number (E.164, e.g. +15125551234)");
    setTestBusy(true);
    setLastTest(null);
    try {
      const { data } = await apiClient.post("/admin/sms/test", {
        phone: testPhone.trim(),
        message: testMsg.trim() || null,
      });
      setLastTest(data);
      if (data.status === "sent") toast.success(`Test SMS sent to ${testPhone}`);
      else toast.warning(`Status: ${data.status}${data.error ? ` — ${data.error}` : ""}`);
      await load(true);
    } catch (err) {
      toast.error(formatApiError(err));
    } finally {
      setTestBusy(false);
    }
  };

  const isDormant = config && !config.enabled;
  const isMisconfigured = config && config.enabled && !config.has_credentials;

  const statusOptions = useMemo(() => ([
    { value: "",                            label: "Default (hide disabled)" },
    { value: "sent",                        label: "Sent only" },
    { value: "gateway_error,failure",       label: "Errors only" },
    { value: "skipped_disabled",            label: "Skipped · disabled" },
    { value: "skipped_no_phone,invalid_phone,no_gateway", label: "Config issues" },
  ]), []);

  return (
    <div className="min-h-screen bg-[#0B0F19] p-6 md:p-10" data-testid="sms-console-page">
      <div className="max-w-6xl mx-auto">
        <Link to="/admin" className="mono-body text-[11px] text-nex-chrome hover:text-nex-gold inline-flex items-center gap-2 mb-6">
          <ArrowLeft size={14} /> Back to Console
        </Link>

        <div className="flex flex-col md:flex-row md:items-end justify-between gap-4 mb-8">
          <div>
            <div className="mono-label mb-2">// SMS DISPATCH CONSOLE</div>
            <h1 className="serif-head text-3xl md:text-4xl">Live SMS Feed</h1>
            <p className="text-nex-chrome mt-2 text-sm">
              Every outbound message · dual-partner visibility · powered by SMSGate Cloud
            </p>
          </div>
          <div className="flex items-center gap-3">
            <label className="mono-body text-[10px] uppercase tracking-[0.2em] text-nex-chrome inline-flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={autoRefresh}
                onChange={(e) => setAutoRefresh(e.target.checked)}
                className="accent-nex-gold"
                data-testid="sms-auto-refresh-toggle"
              />
              Auto-refresh 10s
            </label>
            <button
              onClick={() => load()}
              disabled={refreshing}
              data-testid="sms-refresh-btn"
              className="tick-btn-secondary text-xs !py-2 !px-3"
            >
              <RefreshCw size={13} className={refreshing ? "animate-spin" : ""} /> Refresh
            </button>
          </div>
        </div>

        {loading ? (
          <div className="text-center py-20"><Loader2 className="animate-spin text-nex-gold mx-auto" /></div>
        ) : (
          <>
            {/* STATUS BANNER */}
            <div
              className={`card-industrial corner-tick p-5 mb-8 flex flex-col md:flex-row md:items-center gap-4 ${isDormant ? "border-amber-500/40" : isMisconfigured ? "border-red-500/40" : "border-emerald-500/30"}`}
              data-testid="sms-status-banner"
            >
              <div className="flex items-center gap-3">
                {isDormant ? (
                  <><PauseCircle className="text-amber-300" size={22} /><span className="mono-label !text-amber-200">// DORMANT</span></>
                ) : isMisconfigured ? (
                  <><AlertTriangle className="text-red-300" size={22} /><span className="mono-label !text-red-200">// MISCONFIGURED</span></>
                ) : (
                  <><Radio className="text-emerald-300 animate-pulse-gold" size={22} /><span className="mono-label !text-emerald-200">// LIVE</span></>
                )}
              </div>
              <div className="flex-1 text-sm text-nex-chrome">
                {isDormant ? (
                  <>SMS engine is <span className="text-amber-300">dormant</span> — set <code className="text-nex-gold">SMS_ENABLED=true</code> plus SMSGate creds in <code>backend/.env</code> to go live.</>
                ) : isMisconfigured ? (
                  <>SMS is enabled but no gateway credentials found. Set <code className="text-nex-gold">SMSGATE_USERNAME</code> and <code className="text-nex-gold">SMSGATE_PASSWORD</code>.</>
                ) : (
                  <>Provider <span className="text-emerald-300">{config?.provider}</span> · Sender label <span className="text-nex-gold">{config?.sender_label || "—"}</span> · Rate limit <span className="text-nex-silver">{config?.queue_delay_seconds}s</span> between sends</>
                )}
              </div>
              <div className="mono-body text-[11px] text-nex-chrome">
                Admin phones: <span className="text-nex-silver">{(config?.admin_phones?.length ?? 0)}</span>
              </div>
            </div>

            {/* SUMMARY METRICS (7-day) */}
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-8" data-testid="sms-summary">
              <SummaryCard label="Total 7d"   value={summary?.total ?? 0} accent="silver" testid="sms-total" />
              <SummaryCard label="Sent"       value={summary?.sent ?? 0}  accent="emerald" testid="sms-sent" />
              <SummaryCard label="Errors"     value={summary?.errors ?? 0} accent="red"    testid="sms-errors" />
              <SummaryCard label="Skipped"    value={summary?.skipped ?? 0} accent="muted" testid="sms-skipped" />
            </div>

            {/* TEST SEND */}
            <form onSubmit={sendTest} className="card-industrial corner-tick p-5 md:p-6 mb-8" data-testid="sms-test-form">
              <div className="flex items-center gap-2 mb-4">
                <Zap className="text-nex-gold" size={16} />
                <div className="mono-label">// TEST DISPATCH</div>
              </div>
              <div className="grid md:grid-cols-[240px_1fr_auto] gap-3">
                <input
                  type="tel"
                  data-testid="sms-test-phone"
                  value={testPhone}
                  onChange={(e) => setTestPhone(e.target.value)}
                  placeholder="+15125551234"
                  className="input-industrial"
                />
                <input
                  type="text"
                  data-testid="sms-test-message"
                  value={testMsg}
                  onChange={(e) => setTestMsg(e.target.value)}
                  placeholder="Optional custom message (defaults to system test payload)"
                  className="input-industrial"
                />
                <button
                  type="submit"
                  disabled={testBusy}
                  data-testid="sms-test-submit"
                  className="tick-btn-primary text-xs !py-2 !px-4 justify-center"
                >
                  {testBusy ? <><Loader2 size={13} className="animate-spin" /> Sending</> : <>Send Test <Send size={13} /></>}
                </button>
              </div>
              {lastTest && (
                <div className="mt-4 mono-body text-[11px] text-nex-chrome flex items-center gap-3" data-testid="sms-test-result">
                  <StatusBadge status={lastTest.status} />
                  {lastTest.provider_message_id && <span>id: <span className="text-nex-silver">{lastTest.provider_message_id}</span></span>}
                  {lastTest.error && <span className="text-red-300">{lastTest.error}</span>}
                </div>
              )}
            </form>

            {/* FILTERS */}
            <div className="flex flex-col md:flex-row gap-3 mb-4" data-testid="sms-filters">
              <div className="relative flex-1">
                <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-nex-muted" />
                <input
                  type="text"
                  data-testid="sms-search"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Search phone, preview, or recipient name"
                  className="input-industrial !pl-9"
                />
              </div>
              <select
                data-testid="sms-status-filter"
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                className="input-industrial md:w-64"
              >
                {statusOptions.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </select>
            </div>

            {/* LOG FEED */}
            <div className="card-industrial corner-tick overflow-hidden" data-testid="sms-log-table">
              {items.length === 0 ? (
                <div className="text-center py-16">
                  <MessageSquare className="text-nex-muted mx-auto mb-3" size={26} />
                  <p className="text-nex-chrome text-sm">
                    {isDormant
                      ? "SMS is dormant. Once activated, every dispatch will stream here in real time."
                      : "No messages match your filters yet."}
                  </p>
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead className="bg-black/30 border-b border-nex-border">
                      <tr className="mono-body text-[10px] uppercase tracking-[0.15em] text-nex-chrome">
                        <th className="text-left px-4 py-3">When</th>
                        <th className="text-left px-4 py-3">Category</th>
                        <th className="text-left px-4 py-3">Recipient</th>
                        <th className="text-left px-4 py-3">Preview</th>
                        <th className="text-left px-4 py-3">Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {items.map((row) => (
                        <tr key={row.id} className="border-b border-nex-border/50 hover:bg-white/[0.02]" data-testid={`sms-row-${row.id}`}>
                          <td className="px-4 py-3 mono-body text-[11px] text-nex-chrome whitespace-nowrap">{fmtTime(row.at)}</td>
                          <td className="px-4 py-3">
                            <span className="mono-body text-[10px] uppercase tracking-[0.1em] text-nex-gold">{row.category || "—"}</span>
                          </td>
                          <td className="px-4 py-3 mono-body text-[11px] text-nex-silver whitespace-nowrap">
                            {row.recipient_phone || "—"}
                            {row.recipient_name && <span className="text-nex-muted ml-2">· {row.recipient_name}</span>}
                          </td>
                          <td className="px-4 py-3 text-nex-chrome max-w-[420px] truncate" title={row.message_preview}>
                            {row.message_preview || "—"}
                          </td>
                          <td className="px-4 py-3">
                            <StatusBadge status={row.status} />
                            {row.error && <div className="mono-body text-[10px] text-red-300 mt-1 truncate max-w-[260px]" title={row.error}>{row.error}</div>}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            <div className="mono-body text-[10px] text-nex-muted text-center mt-4">
              Showing {items.length} of latest dispatches · every send is audited in <code>sms_message_logs</code>
            </div>
          </>
        )}
      </div>
    </div>
  );
};

const SummaryCard = ({ label, value, accent = "silver", testid }) => {
  const accentClass = {
    silver:  "text-nex-silver",
    emerald: "text-emerald-300",
    red:     "text-red-300",
    muted:   "text-nex-muted",
    gold:    "text-nex-gold",
  }[accent] || "text-nex-silver";
  return (
    <div className="card-industrial p-4" data-testid={testid}>
      <div className="mono-label mb-2 !text-[9px]">{label}</div>
      <div className={`serif-head text-3xl ${accentClass}`}>{value}</div>
    </div>
  );
};

export default SmsConsolePage;
