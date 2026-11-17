import React from "react";
import axios from "axios";
import WorkWeekEditor from "@/components/portal/lp/WorkWeekEditor";

const LP = `${process.env.REACT_APP_BACKEND_URL}/api/lp`;
const auth = () => ({ headers: { Authorization: `Bearer ${localStorage.getItem("nex_token")}` } });
const lpStaff = { get: (p, params) => axios.get(`${LP}${p}`, { ...auth(), params }).then((x) => x.data), put: (p, b) => axios.put(`${LP}${p}`, b, auth()).then((x) => x.data) };

/** Staff update a resident's work week from the Paycheck Intake schedule pill; the intake board refreshes on save. */
export default function WorkScheduleWindow({ win }) {
  const { residentId, startWeek } = win.payload || {};
  return (
    <div className="p-4" data-testid="res-work-schedule-window">
      <WorkWeekEditor staff api={lpStaff} rid={residentId} startWeek={startWeek ? new Date(`${startWeek}T12:00:00`) : undefined}
        onSaved={() => window.dispatchEvent(new CustomEvent("fin:paycheck-logged"))} />
    </div>
  );
}
