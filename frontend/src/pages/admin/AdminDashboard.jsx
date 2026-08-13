import React, { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { apiClient, useAuth, formatApiError } from "@/lib/auth";
import NexWordmark from "@/components/NexWordmark";
import { LIFE_LOGO } from "@/lib/assets";
import {
  LogOut, Inbox, CheckCircle2, XCircle, DollarSign, Search, ExternalLink, Loader2, Layers, KeyRound, Users,
} from "lucide-react";
import { toast } from "sonner";

const STATUS_COLORS = {
  new: "text-cyan-300 border-cyan-500/40 bg-cyan-500/5",
  reviewed: "text-nex-silver border-white/20 bg-white/5",
  accepted: "text-nex-gold border-nex-gold/50 bg-nex-gold/5",
  paid: "text-emerald-300 border-emerald-500/40 bg-emerald-500/5",
  rejected: "text-red-400 border-red-500/40 bg-red-500/5",
};

const FILTERS = ["all", "new", "reviewed", "accepted", "paid", "rejected"];

const AdminDashboard = () => {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState("all");
  const [search, setSearch] = useState("");

  const load = async () => {
    setLoading(true);
    try {
      const { data } = await apiClient.get("/admin/briefs");
      setItems(data.items || []);
    } catch (e) {
      toast.error(formatApiError(e));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const filtered = useMemo(() => {
    let out = items;
    if (filter !== "all") out = out.filter((x) => (x.status || "new") === filter);
    if (search.trim()) {
      const q = search.trim().toLowerCase();
      out = out.filter(
        (x) =>
          x.business_name?.toLowerCase().includes(q) ||
          x.full_name?.toLowerCase().includes(q) ||
          x.email?.toLowerCase().includes(q) ||
          x.industry?.toLowerCase().includes(q),
      );
    }
    return out;
  }, [items, filter, search]);

  const stats = useMemo(() => {
    const s = { total: items.length, new: 0, accepted: 0, paid: 0, rejected: 0 };
    items.forEach((x) => {
      const st = x.status || "new";
      if (s[st] !== undefined) s[st]++;
    });
    return s;
  }, [items]);

  const doLogout = () => {
    logout();
    navigate("/admin/login");
    toast.success("Signed out.");
  };

  return (
    <div className="min-h-screen bg-[#0B0F19]">
      {/* Top bar */}
      <div className="border-b border-white/10 bg-[#0A0E17] sticky top-0 z-40 backdrop-blur-xl">
        <div className="max-w-[1500px] mx-auto px-6 lg:px-10 h-16 flex items-center justify-between">
          <Link to="/admin" className="flex items-center gap-4">
            <img src={LIFE_LOGO} alt="" className="h-9 w-9 object-contain" />
            <div className="w-px h-8 bg-nex-border" />
            <div className="flex items-center gap-3">
              <NexWordmark size="text-xl" />
              <span className="mono-body text-[10px] tracking-[0.25em] uppercase text-nex-gold">// Owner Console</span>
            </div>
          </Link>
          <div className="flex items-center gap-4">
            <Link to="/admin/previews" data-testid="nav-previews" className="mono-body text-[11px] uppercase tracking-[0.2em] text-nex-chrome hover:text-nex-gold">
              <Layers size={12} className="inline mr-1" /> Previews
            </Link>
            <Link to="/admin/users" data-testid="nav-staff" className="mono-body text-[11px] uppercase tracking-[0.2em] text-nex-chrome hover:text-nex-gold">
              <Users size={12} className="inline mr-1" /> Staff
            </Link>
            <Link to="/admin/billing" data-testid="nav-billing" className="mono-body text-[11px] uppercase tracking-[0.2em] text-nex-chrome hover:text-nex-gold">
              <DollarSign size={12} className="inline mr-1" /> Billing
            </Link>
            <Link to="/admin/settings" data-testid="nav-settings" className="mono-body text-[11px] uppercase tracking-[0.2em] text-nex-chrome hover:text-nex-gold">
              <KeyRound size={12} className="inline mr-1" /> Settings
            </Link>
            <span className="mono-body text-[11px] text-nex-chrome hidden md:inline">{user?.email}</span>
            <button onClick={doLogout} data-testid="logout-btn" className="tick-btn-secondary text-xs !py-2 !px-3">
              <LogOut size={13} /> Sign Out
            </button>
          </div>
        </div>
      </div>

      <div className="max-w-[1500px] mx-auto px-6 lg:px-10 py-10">
        {/* Header + stats */}
        <div className="flex flex-col lg:flex-row lg:items-end justify-between gap-6 mb-10">
          <div>
            <div className="mono-label mb-3">// Engine Briefs · Owner Dashboard</div>
            <h1 className="serif-head text-4xl md:text-5xl">Every lead, every stack, every friction.</h1>
          </div>
          <div className="grid grid-cols-5 gap-3">
            {[
              { k: "total", label: "Total", cls: "text-nex-silver" },
              { k: "new", label: "New", cls: "text-cyan-300" },
              { k: "accepted", label: "Accepted", cls: "text-nex-gold" },
              { k: "paid", label: "Paid", cls: "text-emerald-300" },
              { k: "rejected", label: "Rejected", cls: "text-red-400" },
            ].map(({ k, label, cls }) => (
              <div key={k} data-testid={`stat-${k}`} className="border border-white/10 p-3 min-w-[70px]">
                <div className="mono-body text-[9px] uppercase tracking-widest text-nex-muted">{label}</div>
                <div className={`serif-head text-2xl ${cls}`}>{stats[k]}</div>
              </div>
            ))}
          </div>
        </div>

        {/* Filters + search */}
        <div className="flex flex-col md:flex-row md:items-center gap-4 mb-6">
          <div className="flex gap-2 flex-wrap">
            {FILTERS.map((f) => (
              <button
                key={f}
                data-testid={`filter-${f}`}
                onClick={() => setFilter(f)}
                className={`px-3 py-1.5 text-[12px] mono-body uppercase tracking-widest border transition-colors ${
                  filter === f
                    ? "border-nex-gold text-nex-gold bg-nex-gold/10"
                    : "border-white/10 text-nex-chrome hover:border-white/30"
                }`}
              >
                {f}
              </button>
            ))}
          </div>
          <div className="relative flex-1 max-w-md">
            <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-nex-muted" />
            <input
              data-testid="search-input"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search by business, name, email, industry..."
              className="input-industrial pl-9 !py-2 text-sm"
            />
          </div>
        </div>

        {/* Briefs list */}
        {loading ? (
          <div className="py-20 text-center mono-body text-[12px] text-nex-chrome">
            <Loader2 size={16} className="animate-spin inline mr-2" /> Loading briefs...
          </div>
        ) : filtered.length === 0 ? (
          <div className="py-20 text-center">
            <Inbox size={32} className="mx-auto text-nex-muted mb-3" />
            <div className="mono-body text-[12px] text-nex-chrome">No briefs match — the pipeline is quiet.</div>
          </div>
        ) : (
          <div className="card-industrial">
            <div className="grid grid-cols-12 mono-body text-[10px] uppercase tracking-widest px-4 py-3 bg-[#0B0F19] border-b border-white/10 text-nex-muted">
              <div className="col-span-3">Business</div>
              <div className="col-span-2">Contact</div>
              <div className="col-span-2">Engine · Score</div>
              <div className="col-span-2">Submitted</div>
              <div className="col-span-1 text-center">Status</div>
              <div className="col-span-2 text-right">Actions</div>
            </div>
            {filtered.map((b) => {
              const status = b.status || "new";
              const dt = new Date(b.submitted_at);
              return (
                <div
                  key={b.id}
                  data-testid={`brief-row-${b.id}`}
                  className="grid grid-cols-12 px-4 py-4 items-center text-sm border-b border-white/5 last:border-b-0 hover:bg-white/[0.02] transition-colors"
                >
                  <div className="col-span-3">
                    <div className="text-nex-silver font-medium">{b.business_name}</div>
                    <div className="mono-body text-[11px]">{b.industry} · {b.team_size}</div>
                  </div>
                  <div className="col-span-2">
                    <div className="text-nex-silver">{b.full_name}</div>
                    <a href={`mailto:${b.email}`} className="mono-body text-[11px] text-nex-gold hover:underline">{b.email}</a>
                  </div>
                  <div className="col-span-2">
                    <div className="text-nex-silver">{b.engine_recommendation}</div>
                    <div className="mono-body text-[11px] gold-text font-bold">{b.friction_score}/100</div>
                  </div>
                  <div className="col-span-2 mono-body text-[11px]">
                    {dt.toLocaleDateString()} <span className="text-nex-muted">·</span> {dt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
                  </div>
                  <div className="col-span-1 text-center">
                    <span className={`inline-block px-2 py-1 mono-body text-[9px] uppercase tracking-widest border ${STATUS_COLORS[status] || STATUS_COLORS.new}`}>
                      {status}
                    </span>
                  </div>
                  <div className="col-span-2 text-right">
                    <Link
                      to={`/admin/brief/${b.id}`}
                      data-testid={`open-brief-${b.id}`}
                      className="inline-flex items-center gap-1.5 text-nex-gold hover:text-nex-goldbright text-xs font-semibold"
                    >
                      Open <ExternalLink size={12} />
                    </Link>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
};

export default AdminDashboard;
