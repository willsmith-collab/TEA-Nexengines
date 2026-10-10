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

export default function ExchangeAlliancePage({ slug = "exchange-alliance", businessName }) {
  const [config, setConfig] = useState(null);
  const [lines, setLines] = useState({});
  const [isAdmin] = useState(() => { try { return !!localStorage.getItem("nex_token"); } catch { return false; } });

  useEffect(() => {
    axios.get(`${API}/demos/${slug}/config`).then(({ data }) => setConfig(data)).catch(() => {});
  }, [slug]);
  const loadLines = useCallback(() => axios.get(`${API}/demos/${slug}/tour-lines`)
    .then(({ data }) => setLines(Object.fromEntries(data.items.map((l) => [l.step, l])))).catch(() => {}), [slug]);
  useEffect(() => { loadLines(); }, [loadLines]);
  const onLineSaved = (line) => setLines((m) => ({ ...m, [line.step]: { ...m[line.step], ...line } }));

  const name = config?.business_name || businessName || "The Exchange Alliance";
  const accent = config?.accent_color || "#10b981";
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
  const brand = useMemo(() => ({ slug, name, accent, isAdmin }), [slug, name, accent, isAdmin]);

  return (
    <DemoBrandProvider value={brand}>
      <DemoModeProvider value>
        <GuidedTourProvider script={script}>
          <TourControlStrip jumps={[]} isAdmin={isAdmin} onRerecorded={loadLines} />
          <ExchangeHero name={name} accent={accent} beats={script} />
          <TourOverlay isAdmin={isAdmin} onLineSaved={onLineSaved} />
        </GuidedTourProvider>
      </DemoModeProvider>
    </DemoBrandProvider>
  );
}
