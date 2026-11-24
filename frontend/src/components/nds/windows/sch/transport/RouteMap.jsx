import React, { useEffect, useState } from "react";
import { APIProvider, Map, Marker, useMap } from "@vis.gl/react-google-maps";

function Fit({ points }) {
  const map = useMap();
  useEffect(() => {
    if (!map || !points.length || !window.google) return;
    const b = new window.google.maps.LatLngBounds();
    points.forEach((p) => b.extend(p));
    map.fitBounds(b, 40);
  }, [map, points]);
  return null;
}

/** Depot + numbered stops in route order; drawn as a dashed line in that order. */
function Path({ points }) {
  const map = useMap();
  useEffect(() => {
    if (!map || points.length < 2 || !window.google) return undefined;
    const line = new window.google.maps.Polyline({ path: points, strokeColor: "#d4af37", strokeOpacity: 0.8, strokeWeight: 3, map });
    return () => line.setMap(null);
  }, [map, points]);
  return null;
}

export default function RouteMap({ apiKey, run }) {
  const [pts, setPts] = useState([]);
  useEffect(() => {
    const s = run.stops.filter((x) => x.loc).map((x) => x.loc);
    setPts(run.depot_loc ? [run.depot_loc, ...s, run.depot_loc] : s);
  }, [run]);
  if (!apiKey) return <div data-testid={`transport-map-off-${run.run}`} className="h-64 grid place-items-center border border-white/10 text-xs text-nex-muted">Add the Google Maps key to see the map</div>;
  let n = 0;
  return (
    <div data-testid={`transport-map-${run.run}`} className="h-72 border border-white/10">
      <APIProvider apiKey={apiKey}>
        <Map defaultCenter={run.depot_loc || { lat: 33.82, lng: -78.68 }} defaultZoom={11} gestureHandling="greedy" disableDefaultUI zoomControl style={{ width: "100%", height: "100%" }}>
          {run.depot_loc && <Marker position={run.depot_loc} title={`TEA · ${run.depot_address}`} label={{ text: "T", color: "#000", fontWeight: "700" }} />}
          {run.stops.map((s) => { n += 1; return s.loc && <Marker key={s.address} position={s.loc} title={`${n}. ${s.address}`} label={{ text: String(n), color: "#000", fontWeight: "700" }} />; })}
          <Fit points={pts} />
          <Path points={pts} />
        </Map>
      </APIProvider>
    </div>
  );
}
