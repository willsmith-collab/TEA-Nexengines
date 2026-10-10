import React, { useCallback, useEffect, useMemo, useState } from "react";
import axios from "axios";
import { API } from "@/lib/auth";
import { DemoModeProvider } from "@/lib/demoMode";
import { GuidedTourProvider } from "@/lib/guidedTour";
import { DemoBrandProvider } from "@/lib/demoBrand";
import TourControlStrip from "@/components/clientDemo/tour/TourControlStrip";
import TourOverlay from "@/components/clientDemo/tour/TourOverlay";
import { EXCHANGE_TOUR_SCRIPT, exchangeAudioUrl } from "@/components/clientDemo/exchange/exchangeTourScript";
import ExchangeHero from "@/components/clientDemo/exchange/ExchangeHero";
import ExchangeIntro from "@/components/clientDemo/exchange/ExchangeIntro";
import ExchangeGovSection from "@/components/clientDemo/exchange/ExchangeGovSection";

const BASE = process.env.REACT_APP_BACKEND_URL;
const TEA_TOUR_COLORS = { ring: "212, 175, 55", ring2: "244, 216, 138", arrow: "#D4AF37" };

export default function ExchangeAlliancePage({ slug = "exchange-alliance", businessName }) {
  const [config, setConfig] = useState(null);
  const [lines, setLines] = useState({});
  const [intro, setIntro] = useState(null);
  const [showIntro, setShowIntro] = useState(true);
  const [heroKey, setHeroKey] = useState(0);
  useEffect(() => {
    axios.get(`${API}/demos/${slug}/intro`).then(({ data }) => setIntro(data)).catch(() => setShowIntro(false));
  }, [slug]);
  const [isAdmin] = useState(() => { try { return !!localStorage.getItem("nex_token"); } catch { return false; } });

  useEffect(() => {
    axios.get(`${API}/demos/${slug}/config`).then(({ data }) => setConfig(data)).catch(() => {});
  }, [slug]);
  const loadLines = useCallback(() => axios.get(`${API}/demos/${slug}/tour-lines`)
    .then(({ data }) => setLines(Object.fromEntries(data.items.map((l) => [l.step, l])))).catch(() => {}), [slug]);
  useEffect(() => { loadLines(); }, [loadLines]);
  const onLineSaved = (line) => setLines((m) => ({ ...m, [line.step]: { ...m[line.step], ...line } }));

  const name = config?.business_name || businessName || "The Exchange Alliance";
  const accent = config?.accent_color || "#D4AF37";
  const script = useMemo(() => EXCHANGE_TOUR_SCRIPT.map((b) => {
    const l = lines[b.step];
    return {
      ...b,
      caption: l?.text || b.caption,
      edited: l?.edited,
      silent: !!l?.placeholder,
      audio: l?.rendered && !l?.placeholder ? exchangeAudioUrl(slug, b.step, l.version) : null,
    };
  }), [lines, slug]);
  const brand = useMemo(() => ({ slug, name, accent, isAdmin, tourColors: TEA_TOUR_COLORS }), [slug, name, accent, isAdmin]);
  const inLine = lines.IN;

  return (
    <DemoBrandProvider value={brand}>
      <DemoModeProvider value>
        <GuidedTourProvider script={script}>
          <TourControlStrip jumps={[]} isAdmin={isAdmin} onRerecorded={loadLines} onReplayIntro={() => setShowIntro(true)} />
          <ExchangeHero key={heroKey} name={name} accent={accent} beats={script} logoUrl={intro?.logo_url ? `${BASE}${intro.logo_url}` : null} />
          <ExchangeGovSection />
          {showIntro && intro && Object.keys(lines).length > 0 && (
            <ExchangeIntro
              logoUrl={intro.logo_url ? `${BASE}${intro.logo_url}` : null}
              musicUrl={`${BASE}/api/static/audio/${slug}-intro-swell.mp3`}
              narrationUrl={inLine?.rendered ? exchangeAudioUrl(slug, "IN", inLine.version) : null}
              onClose={() => { setShowIntro(false); setHeroKey((k) => k + 1); }}
            />
          )}
          <TourOverlay isAdmin={isAdmin} onLineSaved={onLineSaved} />
        </GuidedTourProvider>
      </DemoModeProvider>
    </DemoBrandProvider>
  );
}
