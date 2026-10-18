// Phones: every <table> with a header row turns into stacked cards (CSS in index.css).
// Key columns (name, status, date, amount, actions) stay visible; the rest open with "More".
const MQ = "(max-width: 767px)";
const KEY = /name|resident|vendor|landlord|title|status|date|day|week|amount|total|balance|due|score|paid|pay|when|last|period|inflow|outflow|net|gross|cost|price|fee/i;

function setAttr(el, k, v) {
  if (el.getAttribute(k) !== v) el.setAttribute(k, v);
}

function label(table) {
  const heads = [...table.querySelectorAll(":scope > thead th")].map((th) => th.textContent.trim());
  if (!heads.length) return;
  const key = heads.map((h, i) => i === 0 || KEY.test(h));
  table.querySelectorAll(":scope > tbody > tr").forEach((tr) => {
    let extras = 0;
    [...tr.children].forEach((td, i) => {
      setAttr(td, "data-label", td.colSpan > 1 ? "" : heads[i] || "");
      const keep = key[i] || td.colSpan > 1 || !!td.querySelector("button,a,input,select,textarea");
      setAttr(td, "data-extra", keep ? "0" : "1");
      if (!keep && td.textContent.trim()) extras += 1;
    });
    setAttr(tr, "data-extras", String(extras));
  });
  setAttr(table, "data-phone-cards", "1");
}

export function installPhoneTables() {
  if (typeof window === "undefined" || !window.matchMedia) return;
  const mq = window.matchMedia(MQ);
  let queued = false;
  const scan = () => { queued = false; if (mq.matches) document.querySelectorAll("table").forEach(label); };
  const queue = () => { if (!queued) { queued = true; requestAnimationFrame(scan); } };
  new MutationObserver(queue).observe(document.body, { childList: true, subtree: true, characterData: true });
  mq.addEventListener("change", queue);
  queue();
  // Tap the "More" strip at the bottom of a card to show / hide the other columns.
  document.addEventListener("click", (e) => {
    const tr = e.target;
    if (!mq.matches || tr.tagName !== "TR" || !tr.closest("table[data-phone-cards]") || tr.getAttribute("data-extras") === "0") return;
    if (e.clientY < tr.getBoundingClientRect().bottom - 36) return;
    e.stopPropagation();
    e.preventDefault();
    if (tr.hasAttribute("data-open")) tr.removeAttribute("data-open"); else tr.setAttribute("data-open", "");
  }, true);
}
