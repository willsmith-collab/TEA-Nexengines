import React from "react";

const NexWordmark = ({ className = "", size = "text-4xl" }) => {
  return (
    <span data-testid="nex-wordmark" className={`nex-wordmark ${size} ${className}`}>
      <span className="chrome-text">NE</span>
      <span className="x">X</span>
    </span>
  );
};

export default NexWordmark;
