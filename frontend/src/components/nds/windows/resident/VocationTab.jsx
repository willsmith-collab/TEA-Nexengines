import React, { useState } from "react";
import { Row } from "./ProfileTab";

const fmt = (iso) => (iso ? new Date(iso).toLocaleDateString() : "—");
const words = (s) => (s ? String(s).replace(/_/g, " ") : "—");
const DOT = { green: "bg-emerald-400", yellow: "bg-amber-400", red: "bg-red-400" };
const labelCls = "font-mono text-[10px] tracking-[0.2em] uppercase text-nex-muted mb-2";

const Sprint = ({ phases }) => (
  <div className="grid sm:grid-cols-2 gap-3">
    {Object.entries(phases || {}).map(([phase, items]) => (
      <div key={phase} data-testid={`vocation-${phase}`} className="border border-white/10 p-3">
        <div className={labelCls}>{words(phase)}</div>
        {Object.entries(items).map(([k, v]) => (
          <div key={k} className="flex items-center gap-2 text-xs text-nex-silver py-0.5">
            <span className={`h-2 w-2 rounded-full ${DOT[v] || "bg-white/30"}`} />{words(k)}<span className="ml-auto text-nex-muted">{v}</span>
          </div>
        ))}
      </div>
    ))}
  </div>
);

const DAY = { mon: "Mon", tue: "Tue", wed: "Wed", thu: "Thu", fri: "Fri", sat: "Sat", sun: "Sun" };
const t12 = (t) => {
  if (!t) return "—";
  const [h, m] = t.split(":").map(Number);
  return `${((h + 11) % 12) + 1}:${String(m).padStart(2, "0")} ${h < 12 ? "AM" : "PM"}`;
};

const Schedules = ({ weeks, count }) => {
  const [open, setOpen] = useState(false);
  return (
    <div data-testid="vocation-schedules-section">
      <button data-testid="vocation-schedules-toggle" onClick={() => setOpen((o) => !o)}
        className="text-sm text-nex-silver hover:text-white transition-colors">
        {count} weekly schedules on file · {open ? "Hide times ▲" : "Show times ▼"}
      </button>
      {open && (
        <div data-testid="vocation-schedules-list" className="mt-2 space-y-2">
          {(weeks || []).map((w) => (
            <div key={w.week} data-testid={`vocation-week-${w.week}`} className="border border-white/10 p-2">
              <div className={labelCls}>Week of {w.week}</div>
              {w.days.length ? w.days.map((d) => (
                <div key={d.day} className="text-xs text-nex-silver py-0.5">
                  {DAY[d.day]} · {t12(d.start)}–{t12(d.end)} · {d.employer || "—"}
                </div>
              )) : <div className="text-xs text-nex-muted">No shifts scheduled</div>}
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

export default function VocationTab({ resident }) {
  const v = resident.vocation;
  if (!v) return <p data-testid="vocation-empty" className="text-sm text-nex-muted">No vocation record yet.</p>;
  return (
    <div data-testid="vocation-tab" className="space-y-5">
      <p className="text-[11px] text-nex-muted">Read-only · imported from the old platform {fmt(v.imported_at)}</p>
      <div className="grid sm:grid-cols-2 gap-3">
        <Row label="Trade track" testId="vocation-track">{words(v.trade_track)}</Row>
        <Row label="Employer" testId="vocation-employer">{v.employer}</Row>
        <Row label="Certifications" testId="vocation-certs">{(v.certifications || []).join(", ")}</Row>
        <Row label="Verified career placement" testId="vocation-verified">{v.verified_career_placement ? "Yes" : "No"}</Row>
        <Row label="Readiness" testId="vocation-readiness">{`${words(v.readiness?.status)}${v.readiness?.notes ? ` — “${v.readiness.notes}”` : ""} (${v.readiness?.updated_by || "—"}, ${fmt(v.readiness?.updated_at)})`}</Row>
        <Row label="Work-ready" testId="vocation-work-ready">{`${v.work_ready?.value ? "Yes" : "No"} (set ${fmt(v.work_ready?.set_at)} by ${v.work_ready?.set_by || "—"})`}</Row>
        <Row label="Vocational sprint" testId="vocation-sprint-status">{`${words(v.sprint?.status)} · ${v.sprint?.days_idle ?? "—"} days idle · last green ${fmt(v.sprint?.last_green)}`}</Row>
      </div>
      <Schedules weeks={v.schedules} count={v.schedule_records} />
      <Sprint phases={v.sprint?.phases} />
      {[["Placements", v.placements, (p) => `${words(p.vocational_track)} · ${words(p.status)} · ${p.placement_partner || "—"}`],
        ["Jobs", v.jobs, (j) => `${j.title} · ${j.employer || "—"} · $${j.hourly_rate}/hr · ${j.status} · since ${fmt(j.started_at)}`]].map(([title, list, line]) => (
        <div key={title} data-testid={`vocation-${title.toLowerCase()}`}>
          <div className={labelCls}>{title}</div>
          {(list || []).length ? list.map((x, i) => <div key={i} className="text-sm text-nex-silver py-1 border-b border-white/5">{line(x)}</div>)
            : <div className="text-sm text-nex-muted">None</div>}
        </div>
      ))}
    </div>
  );
}
