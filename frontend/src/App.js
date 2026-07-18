import React from "react";
import "@/App.css";
import { BrowserRouter, Routes, Route } from "react-router-dom";
import { Toaster } from "sonner";

import Header from "@/components/Header";
import Hero from "@/components/Hero";
import TrustBar from "@/components/TrustBar";
import EnginesMatrix from "@/components/EnginesMatrix";
import LiveDemo from "@/components/LiveDemo";
import CaseStudy from "@/components/CaseStudy";
import EmpowermentTimeline from "@/components/EmpowermentTimeline";
import Pricing from "@/components/Pricing";
import FrictionAudit from "@/components/FrictionAudit";
import Founder from "@/components/Founder";
import Footer from "@/components/Footer";

const Landing = () => {
  return (
    <div className="App min-h-screen">
      <Header />
      <main>
        <Hero />
        <TrustBar />
        <EnginesMatrix />
        <LiveDemo />
        <CaseStudy />
        <EmpowermentTimeline />
        <Pricing />
        <FrictionAudit />
        <Founder />
      </main>
      <Footer />
      <Toaster
        position="top-right"
        theme="dark"
        toastOptions={{
          style: {
            background: "#0F172A",
            border: "1px solid #334155",
            color: "#E2E8F0",
            fontFamily: "'JetBrains Mono', monospace",
            fontSize: "12px",
            borderRadius: "0",
          },
        }}
      />
    </div>
  );
};

function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<Landing />} />
      </Routes>
    </BrowserRouter>
  );
}

export default App;
