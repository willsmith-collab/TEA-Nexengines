import React from "react";
import "@/App.css";
import { BrowserRouter, Routes, Route } from "react-router-dom";
import { Toaster } from "sonner";

import Header from "@/components/Header";
import Footer from "@/components/Footer";
import ScrollToTop from "@/components/ScrollToTop";

import HomePage from "@/pages/HomePage";
import EnginesPage from "@/pages/EnginesPage";
import DemoPage from "@/pages/DemoPage";
import CaseStudyPage from "@/pages/CaseStudyPage";
import ProgramPage from "@/pages/ProgramPage";
import PricingPage from "@/pages/PricingPage";
import FounderPage from "@/pages/FounderPage";

function App() {
  return (
    <BrowserRouter>
      <ScrollToTop />
      <div className="App min-h-screen">
        <Header />
        <main>
          <Routes>
            <Route path="/" element={<HomePage />} />
            <Route path="/engines" element={<EnginesPage />} />
            <Route path="/demo" element={<DemoPage />} />
            <Route path="/case-study" element={<CaseStudyPage />} />
            <Route path="/program" element={<ProgramPage />} />
            <Route path="/pricing" element={<PricingPage />} />
            <Route path="/founder" element={<FounderPage />} />
          </Routes>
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
    </BrowserRouter>
  );
}

export default App;
