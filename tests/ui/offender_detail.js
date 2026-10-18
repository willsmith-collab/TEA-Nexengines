() => {
  const iw = innerWidth; const out = [];
  for (const el of document.querySelectorAll('body *')) {
    const r = el.getBoundingClientRect();
    if (!(r.width > 0 && r.height > 0)) continue;
    if (r.right > iw + 1) {
      const pr = el.parentElement.getBoundingClientRect();
      if (pr.right > iw + 1) continue;
      const t = el.closest('[data-testid]');
      out.push({ file: el.getAttribute('x-file-name') + ':' + el.getAttribute('x-line-number'), testid: t && t.dataset.testid, R: Math.round(r.right), W: Math.round(r.width), text: (el.innerText || '').slice(0, 60), cls: el.className.toString().slice(0, 140), parentCls: el.parentElement.className.toString().slice(0, 140), parentFile: el.parentElement.getAttribute('x-file-name') + ':' + el.parentElement.getAttribute('x-line-number') });
    }
  }
  return out.slice(0, 6);
}
