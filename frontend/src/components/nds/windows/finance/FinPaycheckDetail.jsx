import React from "react";
import { DetailShell } from "@/components/nds/windows/finance/parts";
import PaychecksTab from "@/components/nds/windows/finance/PaychecksTab";
import SplitTab from "@/components/nds/windows/finance/SplitTab";
import OutsideIncomeTab from "@/components/nds/windows/finance/OutsideIncomeTab";

const TABS = [
  { id: "paychecks", label: "Paychecks", Tab: PaychecksTab },
  { id: "split", label: "Split", Tab: SplitTab },
  { id: "outside_income", label: "Outside income", Tab: OutsideIncomeTab },
];

export default function FinPaycheckDetail({ resident, onBack }) {
  return <DetailShell prefix="fin-paycheck" tabs={TABS} resident={resident} onBack={onBack} />;
}
