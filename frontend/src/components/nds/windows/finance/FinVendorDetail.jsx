import React from "react";
import { finApi } from "@/lib/financeApi";
import { DetailShell, ErrorBox, Loading, useLoad } from "@/components/nds/windows/finance/parts";
import VendorProfileTab from "@/components/nds/windows/finance/VendorProfileTab";
import VendorInvoicesTab from "@/components/nds/windows/finance/VendorInvoicesTab";
import { LandlordEscrowTab, LandlordReimbursablesTab } from "@/components/nds/windows/finance/LandlordHistoryTabs";

const TABS = [
  { id: "profile", label: "Profile", Tab: VendorProfileTab },
  { id: "invoices", label: "Invoices", Tab: VendorInvoicesTab },
];
const LANDLORD_TABS = [
  ...TABS,
  { id: "escrow", label: "Escrow", Tab: LandlordEscrowTab },
  { id: "reimbursables", label: "Reimbursables", Tab: LandlordReimbursablesTab },
];

export default function FinVendorDetail({ vendorId, onBack, onOpenInvoice }) {
  const [state, load] = useLoad(() => finApi.get(`/vendors/${vendorId}`), [vendorId]);
  if (state.loading && !state.data) return <Loading testid="fin-vendor-detail-loading" />;
  if (state.error) return <ErrorBox testid="fin-vendor-detail-error" error={state.error} onRetry={load} />;
  return <DetailShell prefix="fin-vendor" tabs={state.data.type === "landlord" ? LANDLORD_TABS : TABS} title={state.data.name} backLabel="All vendors" onBack={onBack}
    tabProps={{ vendor: state.data, reload: load, onOpenInvoice }} />;
}
