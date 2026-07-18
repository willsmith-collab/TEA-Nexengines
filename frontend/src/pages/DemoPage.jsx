import React from "react";
import LiveDemo from "@/components/LiveDemo";
import PageCTA from "@/components/PageCTA";

const DemoPage = () => (
  <div className="pt-24">
    <LiveDemo />
    <PageCTA
      heading="Want an engine like this — tuned to your business?"
      sub="This demo runs on generic trades data. Your engine ships with your brand, your SKUs, your workflow — deployed in 14 days."
      secondary={{ to: "/pricing", label: "See Pricing" }}
    />
  </div>
);

export default DemoPage;
