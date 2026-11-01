// Timeline for the 2-minute commercial (seconds). Scenes are motion-graphic set pieces (same visual language as the live demo tour).
export const LENGTH = 120.5;

export const SCENES = [
  { from: 0, to: 5, kind: "cold" },
  { from: 5, to: 7.6, kind: "intake", tag: "Shelter intake" },
  { from: 7.6, to: 10.4, kind: "rejected", tag: "Job application" },
  { from: 10.4, to: 13.2, kind: "foodline", tag: "Church food line" },
  { from: 13.2, to: 16, kind: "phone", tag: "No answer" },
  { from: 16, to: 20, kind: "alone" },
  { from: 20, to: 26.6, kind: "network" },
  { from: 26.6, to: 31, kind: "logo" },
  { from: 31, to: 35, kind: "lifepass" },
  { from: 35, to: 45, kind: "housing", pillar: ["01", "Housing"] },
  { from: 45, to: 55, kind: "workforce", pillar: ["02", "Workforce"] },
  { from: 55, to: 65, kind: "community", pillar: ["03", "Community"] },
  { from: 65, to: 85, kind: "proof" },
  { from: 85, to: 95, kind: "thrive" },
  { from: 95, to: 105, kind: "journey" },
  { from: 105, to: 115.2, kind: "call" },
  { from: 115.2, to: 119.6, kind: "close" },
  { from: 119.6, to: LENGTH, kind: "black" },
];

// sound-effect hits: a quick flash/shake on screen
export const HITS = [7.6, 10.4, 13.2, 16, 20, 33, 35.2, 41.2, 45, 54, 55, 64.6, 65.2, 67.4, 69.6, 85, 104.6, 119];
