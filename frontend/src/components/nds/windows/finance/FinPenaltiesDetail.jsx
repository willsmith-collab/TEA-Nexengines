import React from "react";
import { DetailShell } from "@/components/nds/windows/finance/parts";
import PenaltiesTab from "@/components/nds/windows/finance/PenaltiesTab";
import PenaltyHistoryTab from "@/components/nds/windows/finance/PenaltyHistoryTab";

const TABS = [
  { id: "penalties", label: "Penalties", Tab: PenaltiesTab },
  { id: "history", label: "History", Tab: PenaltyHistoryTab },
];

export default function FinPenaltiesDetail({ resident, onBack }) {
  return <DetailShell prefix="fin-penalties" tabs={TABS} resident={resident} onBack={onBack} />;
}
