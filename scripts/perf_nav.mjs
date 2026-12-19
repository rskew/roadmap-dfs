// Time the web page's links in headless chromium: from a click to the destination drawn.
//
//   perf_nav.mjs <url> [--task W139] [--second W243] [--cpu 1] [--runs 3] [--hover 0]
//
// <url> is a running `web.py`. Run it through `PERF_WORK=1 PERF_SCRIPT=perf_nav.mjs scripts/perf_page.sh`, which serves a copy of the roadmap
// and finds playwright. For each step it clicks a link and waits until the destination is on
// screen (its own element, with no "Loading…" left and the title naming it), then to the next
// frame. It prints one JSON object: per step the median milliseconds over `--runs`, and the
// `/api/` calls made in between with when each started and how long it took.
//
// For a link to a task it also gives `head`: the milliseconds to the first frame that shows the task's header (its goal, and the
// title naming it), which is drawn from what the page holds, before the task's own read lands. `ms` is the whole task with its nodes.
//
// `--hover MS` rests the pointer on a link to a task for MS ms before the click, as a reader does (0: click with no rest).
//
// A step is `cold` the first time the page goes there and `warm` on later visits in the same page.
import { createRequire } from 'node:module';
const { chromium } = createRequire(import.meta.url)('playwright');

const args = process.argv.slice(2);
const opt = (n, d) => { const i = args.indexOf(n); return i < 0 ? d : args[i + 1]; };
const url = args.find((a, i) => !a.startsWith('--') && !(i > 0 && args[i - 1].startsWith('--')));
const TASK = opt('--task', 'W139');
const OTHER = opt('--second', 'W243');
const CPU = Number(opt('--cpu', '1'));
const RUNS = Number(opt('--runs', '3'));
const HOVER = Number(opt('--hover', '0'));
if (!url) { console.error('usage: perf_nav.mjs <url> [--task W139] [--second W243] [--cpu 1] [--runs 3] [--hover 0]'); process.exit(2); }

// What the page shows on arrival, per view, read in the page. `title` is the header's text.
const READY = {
  list: () => !!document.querySelector('#view button.item[data-act=task]') && !document.querySelector('#view .wait') && location.hash.replace(/^#\/?/, '') === '',
  chats: () => /^Chats/.test(document.querySelector('#title')?.textContent || '') && !document.querySelector('#view .wait') && !!document.querySelector('#view .crow, #view .hint'),
  task: id => !!document.querySelector('#view .row') && !document.querySelector('#view .wait') && (document.querySelector('#title')?.textContent || '').startsWith(id),
};

// Click, then poll each frame for the view's ready test; the time is to the frame after it first held.
const INIT = () => {
  window.__step = (sel, view, id) => new Promise((resolve, reject) => {
    const el = document.querySelector(sel);
    if (!el) return reject(new Error('no link ' + sel));
    performance.clearResourceTimings();
    const t0 = performance.now();
    el.click();
    let head = null;
    const tick = () => {
      if (head === null && view === 'task' && document.querySelector('#view .head h2') && (document.querySelector('#title')?.textContent || '').startsWith(id)) head = performance.now() - t0;
      let ok = false;
      try { ok = window.__ready(view, id); } catch (e) { ok = false; }
      if (ok) return requestAnimationFrame(() => {
        const ms = performance.now() - t0;
        const calls = performance.getEntriesByType('resource').filter(e => e.name.includes('/api/') && !e.name.includes('/events'))
          .map(e => [new URL(e.name).pathname.replace(/\/api\/task\/.*/, '/api/task/<id>'), Math.round(e.startTime - t0), Math.round(e.responseEnd - e.startTime)]);
        resolve({ ms: Math.round(ms), head: head === null ? null : Math.round(head), calls });
      });
      if (performance.now() - t0 > 20000) return reject(new Error('timeout ' + view));
      requestAnimationFrame(tick);
    };
    tick();
  });
};

const median = a => { const s = [...a].sort((x, y) => x - y); return s[Math.floor(s.length / 2)]; };

async function once(browser) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await ctx.newPage();
  if (CPU > 1) await (await ctx.newCDPSession(page)).send('Emulation.setCPUThrottlingRate', { rate: CPU });
  await page.addInitScript(INIT);
  await page.addInitScript(`window.__ready = (view, id) => ({ list: ${READY.list}, chats: ${READY.chats}, task: ${READY.task} })[view](id);`);
  await page.goto(url + '/#/', { waitUntil: 'load' });
  await page.waitForFunction(READY.list, null, { timeout: 30000 });
  await page.waitForTimeout(800);
  const out = [];
  const go = async (name, click, view, id) => {
    if (HOVER > 0 && view === 'task') {      // a link that is not drawn visible (the side rail at this width) gets the event a pointer would send
      if (await page.isVisible(click)) await page.hover(click);
      else await page.dispatchEvent(click, 'pointerover', { bubbles: true, pointerType: 'mouse' });
      await page.waitForTimeout(HOVER);
    }
    const r = await page.evaluate(([c, v, i]) => window.__step(c, v, i), [click, view, id]);
    out.push({ name, ...r });
    await page.waitForTimeout(400);      // the push channel and the after-draw reads settle
  };
  const row = id => `#view button.item[data-act=task][data-id="${id}"]`;
  await go('list>task cold', row(TASK), 'task', TASK);
  await go('task>list cold', '#back', 'list');
  await go('list>task warm', row(TASK), 'task', TASK);
  await go('task>task (rail) cold', `#rail .railitem[data-id="${OTHER}"]`, 'task', OTHER);
  await go('task>task (rail) warm', `#rail .railitem[data-id="${TASK}"]`, 'task', TASK);
  await go('task>list warm', '#back', 'list');
  await go('list>chats cold', '#tabs [data-tab=chats]', 'chats');
  await go('chats>list', '#tabs [data-act=all]', 'list');
  await go('list>chats warm', '#tabs [data-tab=chats]', 'chats');
  await ctx.close();
  return out;
}

const browser = await chromium.launch();
const runs = [];
for (let i = 0; i < RUNS; i++) runs.push(await once(browser));
await browser.close();
const names = runs[0].map(s => s.name);
const res = { url, cpu: CPU, runs: RUNS, task: TASK, steps: {} };
names.forEach((n, i) => {
  const rs = runs.map(r => r[i]);
  res.steps[n] = { ms: median(rs.map(r => r.ms)), ...(rs[0].head !== null ? { head: median(rs.map(r => r.head)) } : {}), all: rs.map(r => r.ms), calls: rs[0].calls.map(c => c.join(' ')) };
});
console.log(JSON.stringify(res, null, 1));
