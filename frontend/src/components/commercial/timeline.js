// Timeline for the 2-minute commercial (seconds). Scenes = painted stills with motion; texts = kinetic on-screen lines.
const I = (n) => `/commercial/${n}.jpg`;

export const LENGTH = 120.5;

export const SCENES = [
  { from: 0, to: 5, kind: "black" },
  { from: 5, to: 7.6, img: I("gap_intake"), move: "in", tag: "Shelter intake" },
  { from: 7.6, to: 10.4, img: I("gap_rejected"), move: "left", tag: "Application · rejected" },
  { from: 10.4, to: 13.2, img: I("gap_foodline"), move: "right", tag: "Food line" },
  { from: 13.2, to: 16, img: I("gap_phone"), move: "in", tag: "No answer" },
  { from: 16, to: 20, img: I("gap_alone"), move: "out", dim: true },
  { from: 20, to: 35, img: I("disrupt_city"), move: "in", fast: true },
  { from: 35, to: 45, img: I("housing_keys"), move: "in", pillar: ["01", "Housing"] },
  { from: 45, to: 55, img: I("workforce_handshake"), move: "left", pillar: ["02", "Workforce"] },
  { from: 55, to: 65, img: I("community_church"), move: "out", pillar: ["03", "Community"] },
  { from: 65, to: 85, kind: "brand" },
  { from: 85, to: 90, img: I("thrive_work"), move: "in" },
  { from: 90, to: 95, img: I("thrive_home"), move: "right" },
  { from: 95, to: 100, img: I("thrive_giving"), move: "left" },
  { from: 100, to: 101.6, img: I("thrive_work"), move: "in" },
  { from: 101.6, to: 103.2, img: I("thrive_home"), move: "in" },
  { from: 103.2, to: 105, img: I("thrive_giving"), move: "in" },
  { from: 105, to: 119.6, img: I("call_sunrise"), move: "slow" },
  { from: 119.6, to: LENGTH, kind: "black" },
];

// big kinetic lines (style: cold | title | pillar | proof | call | close)
export const TEXTS = [
  { from: 1.6, to: 5, text: "Every year, thousands fall through the cracks.", style: "cold" },
  { from: 26.6, to: 31, kind: "logo" },
  { from: 31, to: 35, text: "PACT Life Pass", style: "title", sub: "A portable care passport you carry and control" },
  { from: 65.2, to: 85, text: "One network.", style: "proof", row: 0 },
  { from: 67.4, to: 85, text: "Three pillars.", style: "proof", row: 1 },
  { from: 69.6, to: 85, text: "Zero silos.", style: "proof", row: 2 },
  { from: 115.2, to: 120.2, kind: "close" },
];

// spoken lines shown as captions (start/end match the mixed soundtrack)
export const CAPTIONS = [
  { from: 21, to: 26.3, text: "What if one secure bridge changed all of that? Not a program. Not a charity. Infrastructure." },
  { from: 38, to: 40.4, text: "Stable housing, coordinated in real time." },
  { from: 47.5, to: 51.5, text: "Workforce readiness, connected directly to employers who are hiring." },
  { from: 57, to: 61, text: "Community support, coordinated across every partner in the network." },
  { from: 72, to: 77.7, text: "Case managers, employers, landlords, churches. All connected. All moving together. For the first time." },
  { from: 88, to: 92.2, text: "This is what comes after the gap. This is what no one built. Until now." },
  { from: 105.2, to: 107.9, text: "If you fund systems — fund the one that works.", big: true },
  { from: 108.6, to: 111.7, text: "If you hire people — hire from people who are ready.", big: true },
  { from: 112, to: 114.7, text: "If you serve communities — serve alongside us.", big: true },
];

// sound-effect hits: a quick flash/shake on screen
export const HITS = [7.6, 10.4, 13.2, 16, 20, 33, 35.2, 41.2, 45, 54, 55, 64.6, 65.2, 67.4, 69.6, 85, 104.6, 119];
