import React, { useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { reApi, errMsg } from "@/lib/residentApi";
import { pillarApi } from "@/lib/pillarApi";
import ProfileTab from "@/components/nds/windows/resident/ProfileTab";
import MemoBoardTab from "@/components/nds/windows/resident/MemoBoardTab";
import CheckInsTab from "@/components/nds/windows/resident/CheckInsTab";
import CalendarTab from "@/components/nds/windows/resident/CalendarTab";
import FinancialTab from "@/components/nds/windows/resident/FinancialTab";
import ReviewsTab from "@/components/nds/windows/resident/ReviewsTab";
import PillarResidentDetail from "@/components/nds/windows/pillar/PillarResidentDetail";
import { LifePassPin } from "@/components/nds/windows/pillar/LifePassPin";

const PILLAR = { case_mgmt: "PILLAR_1_INNER", life_skills: "PILLAR_2_VOCATION", spiritual: "PILLAR_3_SPIRIT", checkin_pillar: "PILLAR_4_DAILY", pillar_verification: "PILLAR_1_INNER", pillar_assignment: "PILLAR_1_INNER" };
const TAB = { review: ReviewsTab, rent: FinancialTab, money: FinancialTab, schedule: CalendarTab, weekly_checkin: CheckInsTab, room: ProfileTab, room_ready: ProfileTab, property: ProfileTab, intake: ProfileTab, memos: MemoBoardTab };

export const canFixHere = (key) => key in PILLAR || key in TAB || key === "portal";

/** The one part of a resident's file a "Who needs what" card is about, opened right in the side panel. */
export function FixPanel({ cardKey, residentId, residentName, onChanged }) {
  const [resident, setResident] = useState(null);
  const [pillars, setPillars] = useState(null);
  const [error, setError] = useState(null);
  const load = () => reApi.get(`/residents/${residentId}`).then(setResident).catch((e) => setError(errMsg(e)));
  useEffect(() => {
    if (PILLAR[cardKey]) pillarApi.get("/pillars").then((d) => setPillars(d.pillars)).catch((e) => setError(errMsg(e)));
    else if (TAB[cardKey]) load();
  }, [cardKey, residentId]); // eslint-disable-line react-hooks/exhaustive-deps
  const changed = () => { if (TAB[cardKey]) load(); onChanged?.(); };
  if (error) return <p className="text-xs text-red-300" data-testid="rd-fix-error">{error}</p>;
  if (cardKey === "portal") return <LifePassPin residentId={residentId} />;
  if (PILLAR[cardKey]) {
    const p = pillars?.find((x) => x.id === PILLAR[cardKey]);
    return p ? <PillarResidentDetail residentId={residentId} residentName={residentName} pillar={p} pillars={pillars} onChanged={onChanged} onBack={null} /> : <Loader2 className="h-4 w-4 animate-spin" />;
  }
  const Tab = TAB[cardKey];
  return resident ? <Tab resident={resident} onChanged={changed} manage /> : <Loader2 className="h-4 w-4 animate-spin" />;
}
