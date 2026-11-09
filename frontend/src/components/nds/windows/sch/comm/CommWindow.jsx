import React from "react";
import CommCenter from "./CommCenter";

export default function CommWindow({ win }) {
  return <div className="h-full overflow-auto"><CommCenter key={win.payload?.cardId || "list"} initialCardId={win.payload?.cardId} /></div>;
}
