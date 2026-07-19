import React, { useEffect, useState, useMemo } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { CalendarCheck2, Users, Sparkles, MessageSquare, Bell, CircleDot } from "lucide-react";

const SCHEDULE = [
  { time: "08:00", client: "Marisol A.", service: "Consultation · 30m", stylist: "Kai", status: "checked_in", auto: "SMS confirmed 07:12" },
  { time: "08:30", client: "Devante W.", service: "Cut & Style · 45m", stylist: "Nia", status: "in_service", auto: "In-chair · scanned 08:34" },
  { time: "09:15", client: "Aiko T.", service: "Color · 90m", stylist: "Kai", status: "in_service", auto: "Reminder sent 08:15" },
  { time: "10:45", client: "Miguel R.", service: "Trim + Beard · 30m", stylist: "Marcus", status: "upcoming", auto: "Reminder queued 09:45" },
  { time: "11:30", client: "Bree L.", service: "Consultation · 30m", stylist: "Nia", status: "upcoming", auto: "SMS confirmed 07:44" },
  { time: "12:00", client: "OPEN SLOT", service: "Auto-fill queued", stylist: "—", status: "gap", auto: "Waitlist: Cheryl D. (offered 11:12)" },
  { time: "13:30", client: "Sasha M.", service: "Highlight · 120m", stylist: "Kai", status: "upcoming", auto: "SMS confirmed 06:58" },
];

const AUTOMATIONS = [
  { t: "07:12", who: "SMS → Marisol A.", msg: "Confirmation sent · reply Y/N", type: "sms" },
  { t: "07:44", who: "SMS → Bree L.", msg: "Confirmation sent · replied Y", type: "sms" },
  { t: "08:15", who: "Reminder → Aiko T.", msg: "Auto-reminder 60m before appt", type: "reminder" },
  { t: "08:34", who: "System", msg: "Devante W. checked in via QR", type: "checkin" },
  { t: "09:03", who: "Follow-up → Marisol A.", msg: "Rebook prompt scheduled +30d", type: "rebook" },
  { t: "09:12", who: "Waitlist → Cheryl D.", msg: "Slot offered · awaiting response", type: "waitlist" },
  { t: "09:41", who: "Review req → Devante W.", msg: "Google review link queued (post-service)", type: "review" },
];

const badgeCls = (t) => ({
  sms: "text-cyan-300 border-cyan-500/40",
  reminder: "text-nex-gold border-nex-gold/50",
  checkin: "text-emerald-300 border-emerald-500/40",
  rebook: "text-purple-300 border-purple-500/40",
  waitlist: "text-yellow-300 border-yellow-500/40",
  review: "text-nex-silver border-white/20",
}[t] || "text-nex-chrome border-white/10");

const rowCls = (s) => ({
  in_service: "bg-emerald-500/5 border-l-2 border-l-emerald-400",
  checked_in: "bg-cyan-500/5 border-l-2 border-l-cyan-400",
  upcoming: "border-l-2 border-l-transparent",
  gap: "bg-yellow-500/5 border-l-2 border-l-yellow-400 italic",
}[s] || "");

const BookingDemo = () => {
  const [tick, setTick] = useState(0);
  const [selectedStylist, setSelectedStylist] = useState("all");

  useEffect(() => {
    const t = setInterval(() => setTick((i) => (i + 1) % AUTOMATIONS.length), 2400);
    return () => clearInterval(t);
  }, []);

  const stylists = ["all", "Kai", "Nia", "Marcus"];
  const filtered = useMemo(
    () => selectedStylist === "all" ? SCHEDULE : SCHEDULE.filter((r) => r.stylist === selectedStylist),
    [selectedStylist],
  );

  return (
    <div className="card-industrial corner-tick relative overflow-hidden">
      {/* Window chrome */}
      <div className="flex items-center justify-between px-5 py-3 border-b border-white/10 bg-[#0B0F19]">
        <div className="flex items-center gap-3">
          <div className="flex gap-1.5">
            <span className="w-2.5 h-2.5 rounded-full bg-red-500/60" />
            <span className="w-2.5 h-2.5 rounded-full bg-yellow-500/60" />
            <span className="w-2.5 h-2.5 rounded-full bg-emerald-500/60" />
          </div>
          <span className="mono-body text-[11px]">nex://booking-engine/lumen-salon/today</span>
        </div>
        <span className="mono-body text-[11px] flex items-center gap-2">
          <CircleDot size={10} className="text-nex-gold animate-pulse-gold" /> LIVE
        </span>
      </div>

      <div className="grid lg:grid-cols-12">
        {/* LEFT — schedule */}
        <div className="lg:col-span-8 border-r border-white/10">
          {/* KPIs */}
          <div className="grid grid-cols-3 border-b border-white/10">
            {[
              { k: "Bookings Today", v: "24", sub: "+6 vs. last Tue" },
              { k: "Utilization", v: "87%", sub: "target 82%", warn: false },
              { k: "No-Show Rate", v: "3.2%", sub: "SMS follow-ups working", good: true },
            ].map((kpi, i) => (
              <div key={i} data-testid={`bd-kpi-${i}`} className={`p-6 ${i > 0 ? "border-l border-white/10" : ""}`}>
                <div className="mono-label mb-2">{kpi.k}</div>
                <div className={`serif-head text-3xl ${kpi.good ? "text-emerald-300" : "text-nex-silver"}`}>{kpi.v}</div>
                <div className="mono-body text-[10px] mt-1">{kpi.sub}</div>
              </div>
            ))}
          </div>

          {/* Stylist filter */}
          <div className="flex items-center justify-between px-6 py-4 border-b border-white/10">
            <div className="flex items-center gap-3">
              <CalendarCheck2 size={16} className="text-nex-gold" />
              <span className="mono-label">// Today's Chair Schedule</span>
            </div>
            <div className="flex gap-2">
              {stylists.map((s) => (
                <button
                  key={s}
                  data-testid={`bd-stylist-${s}`}
                  onClick={() => setSelectedStylist(s)}
                  className={`px-3 py-1 mono-body text-[10px] uppercase tracking-widest border transition-colors ${
                    selectedStylist === s
                      ? "border-nex-gold text-nex-gold bg-nex-gold/10"
                      : "border-white/10 text-nex-chrome hover:border-white/30"
                  }`}
                >
                  {s === "all" ? "All Stylists" : s}
                </button>
              ))}
            </div>
          </div>

          {/* Schedule table */}
          <div>
            <div className="grid grid-cols-12 mono-body text-[10px] uppercase tracking-widest px-4 py-2 bg-[#0B0F19] border-b border-white/10">
              <div className="col-span-2">Time</div>
              <div className="col-span-3">Client</div>
              <div className="col-span-3">Service</div>
              <div className="col-span-2">Stylist</div>
              <div className="col-span-2">Auto</div>
            </div>
            {filtered.map((row) => (
              <div
                key={row.time + row.client}
                data-testid={`bd-row-${row.time}`}
                className={`grid grid-cols-12 px-4 py-3 text-[13px] items-center border-b border-white/5 last:border-b-0 ${rowCls(row.status)}`}
              >
                <div className="col-span-2 mono-body text-nex-gold font-medium">{row.time}</div>
                <div className="col-span-3 text-nex-silver">{row.client}</div>
                <div className="col-span-3 mono-body text-[11px]">{row.service}</div>
                <div className="col-span-2 text-nex-silver">{row.stylist}</div>
                <div className="col-span-2 mono-body text-[10px] text-nex-muted">{row.auto}</div>
              </div>
            ))}
          </div>
        </div>

        {/* RIGHT — automation ledger */}
        <div className="lg:col-span-4">
          <div className="p-6 border-b border-white/10 flex items-center gap-3">
            <Bell size={16} className="text-nex-gold" />
            <span className="mono-label">// Automation Ledger</span>
          </div>
          <div className="p-6 space-y-3 max-h-[540px] overflow-hidden">
            {AUTOMATIONS.map((log, i) => {
              const active = i === tick;
              return (
                <AnimatePresence mode="wait" key={log.t + log.who}>
                  <motion.div
                    initial={{ opacity: 0, x: -8 }}
                    animate={{ opacity: active ? 1 : 0.5, x: 0 }}
                    transition={{ duration: 0.4 }}
                    className={`border-l-2 pl-4 py-1 transition-colors ${active ? "border-nex-gold" : "border-white/10"}`}
                  >
                    <div className="flex items-center gap-3 mb-1">
                      <span className="mono-body text-[10px] text-nex-gold">{log.t}</span>
                      <span className={`mono-body text-[9px] uppercase tracking-widest px-2 py-0.5 border ${badgeCls(log.type)}`}>
                        {log.type}
                      </span>
                    </div>
                    <div className="mono-body text-[11px] text-nex-chrome">{log.who}</div>
                    <div className="text-nex-silver text-sm leading-snug mt-1">{log.msg}</div>
                  </motion.div>
                </AnimatePresence>
              );
            })}
          </div>
          <div className="p-4 border-t border-white/10 flex items-center gap-2">
            <MessageSquare size={12} className="text-nex-chrome" />
            <span className="mono-body text-[10px]">142 auto-messages today · 0 manual</span>
          </div>
        </div>
      </div>
    </div>
  );
};

export default BookingDemo;
