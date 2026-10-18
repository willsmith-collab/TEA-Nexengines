() => {
  const iw = window.innerWidth;
  const de = document.documentElement;
  const visible = (el) => { const r = el.getBoundingClientRect(); const cs = getComputedStyle(el); return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none'; };
  // Is the element clipped by an ancestor that hides overflow-x (so it can't cause side scroll)?
  const clippedBy = (el) => {
    let p = el.parentElement;
    while (p && p !== document.body) {
      const cs = getComputedStyle(p);
      if (/(hidden|clip|auto|scroll)/.test(cs.overflowX)) { const r = p.getBoundingClientRect(); if (r.right <= iw + 1) return p; }
      p = p.parentElement;
    }
    return null;
  };
  const desc = (el) => `${el.tagName.toLowerCase()}${el.dataset.testid ? '[data-testid=' + el.dataset.testid + ']' : ''}.${(el.className && el.className.baseVal === undefined ? el.className : '').toString().trim().split(/\s+/).slice(0, 8).join('.')}`;
  const all = Array.from(document.querySelectorAll('body *')).filter(visible);
  const offenders = [];
  const clipped = [];
  for (const el of all) {
    const r = el.getBoundingClientRect();
    if (r.right > iw + 1 || r.left < -1) {
      const pr = el.parentElement ? el.parentElement.getBoundingClientRect() : null;
      const parentOver = pr && (pr.right > iw + 1 || pr.left < -1);
      if (parentOver) continue;
      const c = clippedBy(el);
      const item = `${desc(el)} L=${Math.round(r.left)} R=${Math.round(r.right)} W=${Math.round(r.width)}${c ? ' clippedBy=' + desc(c) : ''}`;
      (c ? clipped : offenders).push(item);
    }
  }
  // Horizontal scroll containers that actually can scroll sideways
  const hscroll = [];
  for (const el of all) {
    const cs = getComputedStyle(el);
    if (/(auto|scroll)/.test(cs.overflowX) && el.scrollWidth > el.clientWidth + 1) {
      const before = el.scrollLeft; el.scrollLeft = 300; const after = el.scrollLeft; el.scrollLeft = before;
      hscroll.push(`${desc(el)} sw=${el.scrollWidth} cw=${el.clientWidth} scrollLeftAfter300=${after}`);
    }
  }
  // Scrollable compact body / phone-screen checks
  const bodies = Array.from(document.querySelectorAll('.nds-compact-body, .phone-screen')).map((b) => { const bl = b.scrollLeft; b.scrollLeft = 300; const a = b.scrollLeft; b.scrollLeft = bl; return `${b.className.split(' ')[0]} sw=${b.scrollWidth} cw=${b.clientWidth} sl300=${a}`; });
  const winBefore = window.scrollX; window.scrollTo(300, window.scrollY); const winAfter = window.scrollX; window.scrollTo(winBefore, window.scrollY);
  const fonts = Array.from(document.querySelectorAll('input:not([type=checkbox]):not([type=radio]):not([type=range]):not([type=hidden]):not([type=file]), select, textarea')).filter(visible).map((e) => ({ id: desc(e), fs: getComputedStyle(e).fontSize })).filter((x) => x.fs !== '16px');
  const nInputs = Array.from(document.querySelectorAll('input:not([type=checkbox]):not([type=radio]):not([type=hidden]), select, textarea')).filter(visible).length;
  return { iw, docSW: de.scrollWidth, bodySW: document.body.scrollWidth, winScrollX300: winAfter, offenders: offenders.slice(0, 25), nClipped: clipped.length, clippedSample: clipped.slice(0, 5), hscroll: hscroll.slice(0, 15), bodies, nInputs, badFonts: fonts.slice(0, 10) };
}
