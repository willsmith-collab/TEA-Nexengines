/** What the super admin is looking at: the top floating window (title + visible text), or the main desk. */
export function readScreen() {
  const wins = [...document.querySelectorAll("[data-window-id]")].filter((w) => w.offsetParent !== null || w.getClientRects().length);
  const top = wins.sort((a, b) => (Number(b.style.zIndex) || 0) - (Number(a.style.zIndex) || 0))[0];
  const clean = (el) => {
    if (!el) return "";
    const c = el.cloneNode(true);
    c.querySelectorAll("[data-phi], input[type=password], script, style, svg").forEach((n) => n.remove());
    return (c.innerText || "").replace(/\n{3,}/g, "\n\n").trim().slice(0, 7000);
  };
  if (top) {
    const kind = (top.getAttribute("data-testid") || "").replace("nds-floating-window-", "") || "window";
    const handle = top.querySelector("[data-testid^=nds-floating-window-handle-]");
    const title = (handle?.innerText || kind).split("\n").filter(Boolean).slice(0, 2).join(" · ").slice(0, 160);
    return { kind, title, text: clean(top), path: window.location.pathname };
  }
  return { kind: "desk", title: "Main desk", text: clean(document.querySelector("main") || document.body), path: window.location.pathname };
}
