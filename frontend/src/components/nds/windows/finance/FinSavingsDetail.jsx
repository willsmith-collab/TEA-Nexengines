import React from "react";
import { DetailShell } from "@/components/nds/windows/finance/parts";
import SavingsBalanceTab from "@/components/nds/windows/finance/SavingsBalanceTab";
import SavingsRequestsTab from "@/components/nds/windows/finance/SavingsRequestsTab";

const TABS = [
  { id: "balance", label: "Balance", Tab: SavingsBalanceTab },
  { id: "requests", label: "Requests", Tab: SavingsRequestsTab },
];

export default function FinSavingsDetail({ resident, onBack }) {
  return <DetailShell prefix="fin-savings" tabs={TABS} resident={resident} onBack={onBack} />;
}
