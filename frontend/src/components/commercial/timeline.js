// Timeline for the 2-minute commercial (seconds). Scenes are motion-graphic set pieces (same visual language as the live demo tour).
export const LENGTH = 120.5;

export const SCENES = [
  { from: 0, to: 4.5, kind: "cold" },
  { from: 4.5, to: 8, kind: "intake", tag: "Shelter intake" },
  { from: 8, to: 11, kind: "rejected", tag: "Job application" },
  { from: 11, to: 14.5, kind: "foodline", tag: "Church food line" },
  { from: 14.5, to: 17.5, kind: "phone", tag: "No answer" },
  { from: 17.5, to: 20, kind: "alone" },
  { from: 20, to: 26.5, kind: "network" },
  { from: 26.5, to: 30, kind: "logo" },
  { from: 30, to: 37, kind: "lifepass" },
  { from: 37, to: 47, kind: "housing", pillar: ["01", "Housing"] },
  { from: 47, to: 57, kind: "workforce", pillar: ["02", "Workforce"] },
  { from: 57, to: 67, kind: "community", pillar: ["03", "Community"] },
  { from: 67, to: 81, kind: "proof" },
  { from: 81, to: 93.5, kind: "thrive" },
  { from: 93.5, to: 105, kind: "journey" },
  { from: 105, to: 114.8, kind: "call" },
  { from: 114.8, to: 119.6, kind: "close" },
  { from: 119.6, to: LENGTH, kind: "black" },
];

// sound-effect hits: a quick flash/shake on screen
export const HITS = [8, 11, 14.5, 17.5, 20, 32, 37.2, 43.2, 47, 56, 57, 66.6, 67.2, 69.4, 71.6, 81, 104.6, 119];
