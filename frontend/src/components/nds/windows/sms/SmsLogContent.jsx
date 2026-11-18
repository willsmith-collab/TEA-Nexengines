import React from "react";
import { SentLog } from "@/components/nds/windows/sms/SmsContent";

/** SMS Log card: opens on texts confirmed delivered; the status filter shows sent, failed or skipped too. */
export default function SmsLogContent() {
  return <div className="p-4" data-testid="sms-log-window"><SentLog status="delivered" title="SMS log · delivered texts" /></div>;
}
