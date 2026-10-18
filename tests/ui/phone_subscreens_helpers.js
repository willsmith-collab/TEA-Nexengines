// Helpers used by iteration_125 phone/tablet checks (run via page.evaluate in Playwright, viewport 390x844).
// 1) Edge swipe: page.evaluate(SWIPE, [x0, x1, y0, y1]) -> back fires when x0<=28, dx>70, dy<dx*0.6
export const SWIPE = `([x0,x1,y0,y1])=>{const mk=(x,y)=>new Touch({identifier:1,target:document.body,clientX:x,clientY:y});
 document.body.dispatchEvent(new TouchEvent('touchstart',{touches:[mk(x0,y0)],changedTouches:[mk(x0,y0)],bubbles:true}));
 document.body.dispatchEvent(new TouchEvent('touchend',{touches:[],changedTouches:[mk(x1,y1)],bubbles:true}));}`;

// 2) Phone tables audit: which tables became cards, narrow cells (td width < 120px means a Tailwind w-[..] on td squeezes the card)
export const TABLE_AUDIT = `()=>[...document.querySelectorAll('table')].map(t=>({tid:t.dataset.testid||'',cards:t.getAttribute('data-phone-cards'),
 narrowCells:[...t.querySelectorAll(':scope>tbody>tr:first-child>td')].filter(td=>getComputedStyle(td).display!=='none'&&td.getBoundingClientRect().width<120).length,
 docSW:document.documentElement.scrollWidth}))`;

// 3) Sub-screen sideways overflow: phone-screen scrollWidth must equal clientWidth
export const SUBSCREEN_SW = `(tid)=>{const s=document.querySelector('[data-testid='+tid+'] .phone-screen');return s?[s.scrollWidth,s.clientWidth]:null}`;
