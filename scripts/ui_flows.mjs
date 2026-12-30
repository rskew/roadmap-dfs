// The web page's core flows, driven in a real browser: node ui_flows.mjs <flow> <url> <fixture-dir>
// Run by test_ui.py, which builds the fixture, serves it, and judges what the flow wrote to
// disk. A flow throws on the first thing that is wrong, and prints nothing on success.
import { createRequire } from "node:module";
import fs from "node:fs";
import path from "node:path";

const require = createRequire(import.meta.url);
const { chromium, devices } = require("playwright");
const [flow, URL_, DIR] = process.argv.slice(2);

function assert(cond, msg) { if (!cond) throw new Error(msg); }
// a gate that never opens fails the flow in seconds, saying which, rather than hanging it
const within = (p, what, ms = 8000) => Promise.race([p, new Promise((_, no) => setTimeout(() => no(new Error(`${what}: never happened in ${ms} ms`)), ms))]);
function same(a, b, msg) { assert(JSON.stringify(a) === JSON.stringify(b), `${msg}: ${JSON.stringify(a)} != ${JSON.stringify(b)}`); }
// a list render replaces the rows, and a row measured in that instant has no box: ask again
// The page measures the bar and the Work box into --bar-h and --pin-h once it has drawn them; the pin flows start from there.
const pinned = page => page.waitForFunction(() => { const s = document.documentElement.style; return parseFloat(s.getPropertyValue("--bar-h")) > 0 && parseFloat(s.getPropertyValue("--pin-h")) > 0; });
async function boxOf(page, sel) { for (let i = 0; i < 40; i++) { const e = await page.$(sel); const r = e && await e.boundingBox(); if (r) return r; await page.waitForTimeout(50); } throw new Error("no box for " + sel); }

function chromiumPath() {
  if (process.env.DFS_UI_CHROMIUM) return process.env.DFS_UI_CHROMIUM;
  const root = process.env.PLAYWRIGHT_BROWSERS_PATH;
  if (root && fs.existsSync(root)) {
    for (const d of fs.readdirSync(root).filter(d => d.startsWith("chromium-")).sort().reverse()) {
      const p = path.join(root, d, "chrome-linux", "chrome");
      if (fs.existsSync(p)) return p;
    }
  }
  return undefined;
}

const PHONE = { ...devices["iPhone 13"] };
const NARROW = { viewport: { width: 320, height: 640 }, hasTouch: true, isMobile: true };
const DESKTOP = { viewport: { width: 1280, height: 800 } };
const FHD = { viewport: { width: 1920, height: 1080 } };
const QHD = { viewport: { width: 2560, height: 1440 } };
const UHD = { viewport: { width: 3840, height: 2160 } };

// ── what a page is audited for, in either theme ───────────────────────────────────────
const AUDIT = () => {
  const lum = c => { const [r, g, b] = c.map(v => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; }); return .2126 * r + .7152 * g + .0722 * b; };
  const parse = s => { const m = s.match(/rgba?\(([^)]+)\)/); if (!m) return null; const p = m[1].split(/[ ,\/]+/).map(Number); return { c: p.slice(0, 3), a: p.length > 3 ? p[3] : 1 }; };
  const bgOf = el => { const stack = []; for (let e = el; e; e = e.parentElement) { const p = parse(getComputedStyle(e).backgroundColor); if (p && p.a > 0) { stack.push(p); if (p.a >= 1) break; } } let base = [255, 255, 255]; for (const p of stack.reverse()) base = base.map((v, i) => Math.round(p.c[i] * p.a + v * (1 - p.a))); return base; };
  const out = { overflow: document.documentElement.scrollWidth > innerWidth + 1, low: [], small: [] };
  const seen = new Set();
  for (const el of document.querySelectorAll("body *")) {
    const cs = getComputedStyle(el); if (cs.visibility === "hidden" || cs.display === "none" || +cs.opacity === 0) continue;
    const r = el.getBoundingClientRect(); if (r.width < 1 || r.height < 1) continue;
    if ([...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) {
      const fg = parse(cs.color), bg = bgOf(el);
      if (fg && !el.closest(":disabled,[disabled]")) {
        const L1 = lum(fg.c), L2 = lum(bg), cr = (Math.max(L1, L2) + .05) / (Math.min(L1, L2) + .05);
        const big = parseFloat(cs.fontSize) >= 24 || (parseFloat(cs.fontSize) >= 18.66 && +cs.fontWeight >= 700);
        const key = el.tagName + el.className + cs.color + bg.join();
        if (cr < (big ? 3 : 4.5) && !seen.has(key)) { seen.add(key); out.low.push(`${el.className || el.tagName} "${el.textContent.trim().slice(0, 24)}" ${cr.toFixed(1)}:1`); }
      }
    }
    if (el.matches("button,a,select,input,textarea,[role=button]") && (r.width < 40 || r.height < 40)
        && !(el.tagName === "A" && cs.display === "inline")) {      // a link in a sentence is as big as its words
      const k = el.tagName + el.className + el.id;
      if (!seen.has(k)) { seen.add(k); out.small.push(`${el.tagName}.${el.className || el.id} ${Math.round(r.width)}x${Math.round(r.height)} "${(el.textContent || "").trim().slice(0, 18)}"`); }
    }
  }
  return out;
};

const PAGES = [];
async function open(browser, opts, scheme = "light") {
  // DFS_UI_AUTH=user:password: the viewer is reached through a proxy that asks for basic auth, as the author's is.
  const [user, ...pass] = (process.env.DFS_UI_AUTH || "").split(":");
  const login = user ? { httpCredentials: { username: user, password: pass.join(":") } } : {};
  const ctx = await browser.newContext({ ...opts, ...login, colorScheme: scheme });
  const page = await ctx.newPage();
  PAGES.push(page);
  const errors = [];
  page.on("pageerror", e => errors.push(String(e)));
  // What an artefact's own page logs is not the web page's: the fixture's tries the API on purpose, from the
  // opaque origin `null`, and the browser reports the refusal against the API's address.
  const theirs = m => /\/artefacts\//.test(m.location().url || "") || /origin 'null'/.test(m.text()) || /\/api\/work\/start$/.test(m.location().url || "");
  page.on("console", m => { if (m.type() === "error" && !theirs(m)) errors.push(m.text()); });
  await page.goto(URL_);
  await page.waitForSelector(".item");
  return { ctx, page, errors };
}
const bg = page => page.evaluate(() => getComputedStyle(document.body).backgroundColor);
// A task opens with its branches folded. Most flows are about the nodes, so `task` opens the task and unfolds every
// branch; the flow that is about the fold (folded_by_default) clicks the item itself.
async function unfoldAll(page) {
  await page.evaluate(() => { S.folded[S.task.id] = new Set(); S.sig = ""; render(true); });
  await page.waitForFunction(() => ![...document.querySelectorAll("#view .fold:not(.none)")].some(b => b.textContent === "+"));
}
async function task(page, id) { await page.click(`.item[data-id=${id}]`); await page.waitForSelector(".row"); await unfoldAll(page); }
// Back to the list from wherever: the bar's Back on a phone, the header's on a wide screen.
async function toList(page) {
  for (let i = 0; i < 3 && !(await page.$(".item")); i++) {
    await page.evaluate(() => document.querySelector("#sheet [data-act=close]")?.click());
    // Clicked by selector, not through a handle: the page redraws as it settles, and a handle taken before
    // that is detached by the time it is clicked.
    const up = (await page.$("#tabs [data-act=up]")) ? "#tabs [data-act=up]" : "#back:not([hidden])";
    if (await page.locator(up).isVisible()) await page.click(up, { timeout: 2000 }).catch(() => {});
    await page.waitForTimeout(150);
  }
  await page.waitForSelector(".item");
}
async function dialog(page) { await page.waitForSelector("dialog[open]"); }
async function openWork(page) {
  if (!(await page.$("#workbox[open]"))) await page.click("#workbox summary");
  await page.waitForSelector("#nextsel");
}

const FLOWS = {
  // Esc backs out one level at a time on a wide screen: node, task, list; and in a form it closes the form only.
  escape: async browser => {
    const { ctx, page, errors } = await open(browser, DESKTOP);
    const hash = () => page.evaluate(() => location.hash);
    await page.goto(URL_ + "#/t/W9/W9.2"); await page.waitForSelector(".row");
    await page.evaluate(() => document.activeElement && document.activeElement.blur());
    await page.keyboard.press("Escape"); await page.waitForFunction(() => location.hash === "#/t/W9" && !S.node);
    await page.keyboard.press("Escape"); await page.waitForSelector(".item");
    assert(!/#\/t\//.test(await hash()), `Esc on the task left it for the list, at ${await hash()}`);
    await page.keyboard.press("Escape"); await page.waitForTimeout(150);
    assert(!/#\/t\//.test(await hash()), "Esc on the list stays on the list");
    await task(page, "W9"); await page.click("[data-act=add]"); await dialog(page);
    await page.keyboard.press("Escape"); await page.waitForFunction(() => !document.querySelector("dialog[open]"));
    assert(/#\/t\/W9$/.test(await hash()), `Esc in a form closed only the form, at ${await hash()}`);
    // The artefact viewer and a run's log have a Back button, so Esc is it: it lands on the task they were opened from.
    await page.click(".tile >> nth=0"); await page.waitForSelector("iframe.artview");
    await page.evaluate(() => document.activeElement && document.activeElement.blur());
    assert(/#\/a\/W9\//.test(await hash()), `the viewer is open, at ${await hash()}`);
    await page.keyboard.press("Escape"); await page.waitForSelector(".arts");
    assert(/#\/t\/W9$/.test(await hash()) && !(await page.$("iframe.artview")), `Esc on an artefact goes back to its task, at ${await hash()}`);
    // The run row can draw zero-width where no font gives its text a width, so follow its link from the page rather than click a box playwright must see.
    await page.waitForSelector("a.runrow", { state: "attached" }); await page.$eval("a.runrow", a => a.click()); await page.waitForSelector("#runlog");
    await page.evaluate(() => document.activeElement && document.activeElement.blur());
    assert(/#\/r\/W9\//.test(await hash()), `the run log is open, at ${await hash()}`);
    await page.keyboard.press("Escape"); await page.waitForSelector("a.runrow", { state: "attached" });
    assert(/#\/t\/W9$/.test(await hash()) && !(await page.$("#runlog")), `Esc on a run log goes back to its task, at ${await hash()}`);
    same(errors, [], "no page errors");
    await ctx.close();
  },

  // j/k and the arrows step the same way down the list and down a task's tree, with focus on the row; Left and Right fold.
  keys: async browser => {
    const { ctx, page, errors } = await open(browser, DESKTOP);
    const hash = () => page.evaluate(() => location.hash);
    const wait = async (what, fn, arg) => { try { await page.waitForFunction(fn, arg, { timeout: 4000 }); } catch (e) { throw new Error(`${what}; at ${await hash()}, focus on ${await page.evaluate(() => document.activeElement.outerHTML.slice(0, 80))}`); } };
    const onItem = () => page.evaluate(() => document.activeElement.dataset.id || "");
    const ids = await page.$$eval("#view button.item[data-act=task]", a => a.map(e => e.dataset.id));
    assert(ids.length > 3, "the fixture lists tasks");
    for (const [key, want] of [["j", 0], ["j", 1], ["ArrowDown", 2], ["k", 1], ["ArrowUp", 0], ["k", 0]]) {
      await page.keyboard.press(key);
      same(await onItem(), ids[want], `${key} on the list focuses ${ids[want]}`);
    }
    await page.keyboard.press("j"); await page.keyboard.press("Enter");
    await page.waitForSelector(".row");
    same(await hash(), "#/t/" + ids[1], "Enter opens the focused task");
    // Unfolded before the link is followed: a link inside the open task draws at once, and an unfold after it would redraw
    // the rows and drop the focus the draw has just put on W9.2.
    await unfoldAll(page);
    await page.goto(URL_ + "#/t/W9/W9.2"); await page.waitForSelector(".row");
    await wait("step 2",() => document.activeElement.matches('.main[data-id="W9.2"]'));
    const nodes = await page.$$eval("#view .row .main", a => a.map(e => e.dataset.id));
    const at = nodes.indexOf("W9.2");
    await page.keyboard.press("j");
    await wait("step 3",n => location.hash === "#/t/W9/" + n && document.activeElement.matches(`.main[data-id="${n}"]`), nodes[at + 1]);
    await page.keyboard.press("ArrowDown");
    await wait("step 4",n => location.hash === "#/t/W9/" + n && document.activeElement.matches(`.main[data-id="${n}"]`), nodes[at + 2]);
    await page.keyboard.press("ArrowUp"); await page.keyboard.press("k");
    await wait("step 5",n => location.hash === "#/t/W9/" + n && document.activeElement.matches(`.main[data-id="${n}"]`), nodes[at]);
    // Left folds a node that has children, Right unfolds it, and focus stays on its row.
    const parent = await page.$eval("#view .row:has(.fold:not(.none)) .main", e => e.dataset.id);
    await page.focus(`#view .main[data-id="${parent}"]`);
    const count = () => page.$$eval("#view .row", a => a.length);
    const before = await count();
    await page.evaluate(() => { window.__dp = []; addEventListener("keydown", e => window.__dp.push([e.key, e.defaultPrevented])); });      // added after the page's handler, so it sees what that did
    await page.keyboard.press("ArrowLeft");
    await wait("step 6",n => document.querySelectorAll("#view .row").length < n, before);
    await wait("Left gives focus back", p => document.activeElement.dataset.id === p, parent);
    same(await page.evaluate(() => document.activeElement.dataset.id), parent, "Left keeps focus on the folded row");
    await page.keyboard.press("ArrowRight");
    await wait("step 7",n => document.querySelectorAll("#view .row").length === n, before);
    await wait("Right gives focus back", p => document.activeElement.dataset.id === p, parent);
    same(await page.evaluate(() => document.activeElement.dataset.id), parent, "Right keeps focus on the unfolded row");
    same(await page.evaluate(() => window.__dp.filter(([k]) => /^Arrow(Left|Right)$/.test(k))), [["ArrowLeft", true], ["ArrowRight", true]], "Left and Right that fold or unfold do not also scroll the page");
    // A select on the list keeps its own arrow keys and type-ahead: they change its option, not the focused task.
    await page.goto(URL_); await page.waitForSelector(".item");
    await openWork(page);
    assert((await page.$$("#nextsel option")).length > 1, "the work box offers more than one Next");
    await page.focus("#nextsel");
    const sel = () => page.$eval("#nextsel", e => e.value);
    const first = await sel();
    await page.keyboard.press("ArrowDown");
    assert((await sel()) !== first, "ArrowDown on the Next select changes its option");
    await page.waitForTimeout(600);        // the change posts the choice and the box is drawn again; focus must come back to it
    assert(await page.evaluate(() => document.activeElement.id === "nextsel"), "and focus stays on the select, not " + await page.evaluate(() => document.activeElement.outerHTML.slice(0, 90)));
    await page.keyboard.press("j");
    assert(await page.evaluate(() => document.activeElement.id === "nextsel"), "j on a select does not move focus to a task");
    same(errors, [], "no page errors");
    await ctx.close();
  },

  // `/` focuses the search field on the list and on a task; typing keeps the rows that hold every word; Esc clears it.
  find: async browser => {
    const { ctx, page, errors } = await open(browser, DESKTOP);
    const shown = sel => page.$$eval(sel, a => a.filter(e => !e.closest("[hidden]")).map(e => e.dataset.id));
    const focusedField = () => page.evaluate(() => document.activeElement && document.activeElement.id === "find-q");
    const all = await shown("#view button.item[data-act=task]");
    assert(all.length > 3, "the fixture lists tasks");
    await page.keyboard.press("/");
    assert(await focusedField(), "/ focuses the search field on the list");
    const word = await page.$eval(`#view button.item[data-id="${all[1]}"] .goal`, e => e.textContent.trim().split(/\s+/).sort((a, b) => b.length - a.length)[0].toLowerCase());
    const want = await page.$$eval("#view button.item[data-act=task]", (a, w) => a.filter(e => (e.querySelector(".iid").textContent + " " + e.querySelector(".goal").textContent).toLowerCase().includes(w)).map(e => e.dataset.id), word);
    await page.fill("#find-q", word);        // fill sets the value and fires `input`; this chromium's keyboard drops all but the last character typed into a field
    same(await shown("#view button.item[data-act=task]"), want, `typing "${word}" keeps the tasks that hold it`);
    assert(want.includes(all[1]) && want.length < all.length, "and it is a real filter");
    await page.fill("#find-q", word + " zzzqq");
    same(await shown("#view button.item[data-act=task]"), [], "a word nothing holds leaves no task");
    assert(/No task matches/.test(await page.textContent("#find-n")), "and the field says so");
    await page.keyboard.press("Escape");
    same(await shown("#view button.item[data-act=task]"), all, "Esc clears the filter");
    assert(!(await focusedField()) && (await page.inputValue("#find-q")) === "", "and leaves the field empty and unfocused");
    assert(!/#\/t\//.test(await page.evaluate(() => location.hash)), "Esc in the field does not leave the list");
    // Enter leaves the field for the first task left, and j goes on from it.
    await page.keyboard.press("/"); await page.fill("#find-q", word); await page.keyboard.press("Enter");
    same(await page.evaluate(() => document.activeElement.dataset.id), want[0], "Enter focuses the first task left");
    // On a task: nodes by id or title, folded ones included.
    await page.goto(URL_ + "#/t/W9"); await page.waitForSelector(".row"); await unfoldAll(page);
    const ids = await page.$$eval("#view .row .main", a => a.map(e => e.dataset.id));
    const folded = await page.$eval("#view .row:has(.fold:not(.none)) .fold", e => e.dataset.id);
    await page.click(`#view .fold[data-id="${folded}"]`); await page.waitForFunction(n => document.querySelectorAll("#view .row").length < n, ids.length);
    await page.evaluate(() => document.activeElement && document.activeElement.blur());
    const hidden = await page.evaluate(f => S.task.rows.find(r => r.kind === "node" && r.parent === f).id, folded);
    await page.keyboard.press("/");
    assert(await focusedField(), "/ focuses the search field on a task");
    await page.fill("#find-q", hidden);
    await page.waitForFunction(i => [...document.querySelectorAll("#view .row .main")].some(e => e.dataset.id === i), hidden);
    assert((await shown("#view .row .main")).includes(hidden), "a node under a folded one is found");
    assert(await focusedField(), "typing in a task's field keeps focus through the redraw");
    // A key typed mid-word redraws the task and the caret stays where it was (a typed key fires `input` the same way; the keyboard cannot type here).
    const caret = await page.evaluate(() => { const f = FIND.input; f.setSelectionRange(2, 2); f.dispatchEvent(new Event("input")); return [document.activeElement === f, f.selectionStart, f.selectionEnd]; });
    same(caret, [true, 2, 2], "an input event in the middle of the query keeps focus and the caret through the redraw");
    await page.keyboard.press("Escape");
    await page.waitForFunction(n => document.querySelectorAll("#view .row").length === n, (await page.$$("#view .row")).length);
    same((await page.$$("#view .row")).length < ids.length, true, "Esc restores the fold");
    assert(/#\/t\/W9$/.test(await page.evaluate(() => location.hash)), "and stays on the task");
    // Leaving the task for another view clears the search: coming back to the task starts with nothing typed.
    const whole = (await page.$$("#view .row")).length;      // the fold from above is still in place
    await page.keyboard.press("/"); await page.fill("#find-q", hidden);
    await page.waitForFunction(q => S.q === q, hidden);
    await page.evaluate(() => { location.hash = "#/chats"; });
    await page.waitForFunction(() => lastView === "chats:" && !document.querySelector("#view .row"));
    await page.evaluate(() => { location.hash = "#/t/W9"; });
    await page.waitForSelector("#view .row");
    same(await page.inputValue("#find-q"), "", "coming back to the task finds the search field empty");
    same(await page.evaluate(() => S.q), "", "and no query set");
    same((await page.$$("#view .row")).length, whole, "and the task drawn whole, not filtered");
    same(errors, [], "no page errors");
    await ctx.close();
  },

  // `?` lists the keys the page binds, from the table its handler reads; Esc closes the list and leaves the screen where it was.
  help: async browser => {
    const { ctx, page, errors } = await open(browser, DESKTOP);
    const hash = () => page.evaluate(() => location.hash);
    const open_ = () => page.$("dialog[open] dl.keys");
    await page.evaluate(() => document.activeElement && document.activeElement.blur());
    await page.keyboard.press("?");
    await page.waitForSelector("dialog[open] dl.keys");
    const shown = await page.$$eval("dialog[open] dl.keys dt", a => a.map(e => e.textContent.trim()));
    const table = await page.evaluate(() => KEYS.map(k => k.show.trim()));
    same(shown, table, "the dialog lists every key in the table");
    for (const k of ["/", "Esc", "?", "n", "c"]) assert(shown.includes(k), `${k} is listed`);
    const says = await page.$$eval("dialog[open] dl.keys dd", a => a.map(e => e.textContent));
    assert(says.some(s => /search is set/.test(s) && /Fold/.test(s)), "← says it does nothing while a search is set");
    assert(says.some(s => /artefact's own frame/.test(s)), "Esc says it is inert inside an artefact's frame");
    await page.keyboard.press("Escape"); await page.waitForFunction(() => !document.querySelector("dialog[open]"));
    same(await hash(), "", "Esc closed only the key list, on the list");
    // The table is what the handler reads: a key moved in it moves in the page.
    await page.evaluate(() => { KEYS.find(k => k.id === "help").keys = ["h"]; });
    await page.keyboard.press("?"); await page.waitForTimeout(150);
    assert(!(await open_()), "? opens nothing once the table gives help another key");
    await page.keyboard.press("h"); await page.waitForSelector("dialog[open] dl.keys");
    await page.keyboard.press("Escape"); await page.waitForFunction(() => !document.querySelector("dialog[open]"));
    await page.goto(URL_ + "#/t/W9/W9.2"); await page.waitForSelector(".row");
    await page.evaluate(() => document.activeElement && document.activeElement.blur());
    await page.keyboard.press("h"); await page.waitForSelector("dialog[open] dl.keys");
    await page.keyboard.press("Escape"); await page.waitForFunction(() => !document.querySelector("dialog[open]"));
    same(await hash(), "#/t/W9/W9.2", "Esc closed only the key list, on a node");
    same(errors, [], "no page errors");
    await ctx.close();
  },

  // The list, its filter, the project's name, and nothing in the console.
  async list(b) {
    const { page, errors } = await open(b, PHONE);
    assert((await page.$$(".item")).length === 9, "nine tasks in the fixture");
    const name = fs.readFileSync(path.join(DIR, ".dfs", "title"), "utf8").trim();
    same(await page.title(), name, "the tab is named after the project");
    assert((await page.textContent("#title")).startsWith(name), "so is the header");
    // A done task is one line: its goal is cut, not wrapped, and no why sits under it.
    for (const row of await page.$$(".item.done")) {
      same(await row.$eval(".goal", g => getComputedStyle(g).whiteSpace), "nowrap", "a done task's goal is one line");
      assert(!(await row.$(".why")), "a done task has no why line");
    }
    // A done row's goal always has a whole line to itself; the status and tags (unpushed commits, uncommitted
    // edits) sit on the line under it, however few they are.
    const bare = await page.$eval(".item.done", row => {
      const g = row.querySelector(".goal").getBoundingClientRect(), m = row.querySelector(".meta").getBoundingClientRect(), r = row.querySelector(".body").getBoundingClientRect();
      return { goalW: g.width, rowW: r.width, below: m.top >= g.bottom - 1 };
    });
    assert(bare.goalW >= bare.rowW - 1 && bare.below, "a done row's goal takes the body's whole width and the status sits under it: " + JSON.stringify(bare));
    const crowded = await page.$eval(".item.done", row => {
      const meta = row.querySelector(".meta"), goal = row.querySelector(".goal");
      // fixed widths stand in for the text: this browser may draw none, and the tags must be wide
      for (const t of ["3 not on main", "+ uncommitted edits, not on main"]) meta.insertAdjacentHTML("beforeend", `<span class="tag" style="display:inline-block;width:150px">${t}</span>`);
      const g = goal.getBoundingClientRect(), m = meta.getBoundingClientRect(), r = row.querySelector(".body").getBoundingClientRect();
      return { goalW: g.width, rowW: r.width, below: m.top >= g.bottom - 1, overflow: m.right > r.right + 1 };
    });
    assert(crowded.goalW >= crowded.rowW - 1, "a crowded done row gives its goal the body's whole width: " + JSON.stringify(crowded));
    assert(crowded.below && !crowded.overflow, "the tags wrap under the goal, inside the row: " + JSON.stringify(crowded));
    // A tag longer than the row wraps inside it: nowrap made it wider than the phone, which zoomed the page out and
    // carried the fixed bottom bar and the add button off to the right.
    const wide = await page.$eval(".item:not(.done)", row => {
      const meta = row.querySelector(".meta"), body = row.querySelector(".body");
      meta.insertAdjacentHTML("beforeend", `<span class="tag">+ uncommitted log entries and edits to the task files, not on origin/main</span>`);
      const t = meta.lastElementChild.getBoundingClientRect(), r = body.getBoundingClientRect();
      return { tagRight: t.right, bodyRight: r.right, scrollW: document.documentElement.scrollWidth, innerW: innerWidth };
    });
    assert(wide.tagRight <= wide.bodyRight + 1 && wide.scrollW <= wide.innerW, "a long tag wraps inside its row and the page does not scroll sideways: " + JSON.stringify(wide));
    same(errors, [], "no page errors");
  },

  // A task opens with its branches folded: only the nodes that have no folded parent are drawn, a fold button unfolds, and a
  // page opened on a node under a fold opens the way to it.
  async folded_by_default(b) {
    const { page, errors } = await open(b, PHONE);
    await page.click(".item[data-id=W9]"); await page.waitForSelector(".row");
    const drawn = await page.$$eval("#view .row .main", a => a.map(e => e.dataset.id));
    const rows = await page.evaluate(() => S.task.rows.filter(r => r.kind === "node").map(r => ({ id: r.id, parent: r.parent, kids: r.kids })));
    const branches = rows.filter(r => r.kids).map(r => r.id);
    assert(branches.length > 0, "the fixture has a branch");
    const shown = branches.filter(id => drawn.includes(id));      // a branch under a fold is not drawn, so it has no button yet
    same(await page.$$eval("#view .fold:not(.none)", a => a.map(e => e.dataset.id).sort()), shown.slice().sort(), "every branch drawn has a fold button");
    same(await page.$$eval("#view .fold:not(.none)", a => [...new Set(a.map(e => e.textContent))]), ["+"], "and every one is folded");
    const hiddenIds = rows.filter(r => r.parent && branches.includes(r.parent) && !drawn.includes(r.id)).map(r => r.id);
    assert(hiddenIds.length > 0 && drawn.length < rows.length, "the children of a branch are not drawn");
    // A fold button opens one branch and leaves the others as they were.
    const first = shown[0];
    await page.click(`#view .fold[data-id="${first}"]`);
    await page.waitForFunction(n => document.querySelectorAll("#view .row").length > n, drawn.length);
    same(await page.$eval(`#view .fold[data-id="${first}"]`, e => e.textContent), "−", "the branch is unfolded");
    const open_ = await page.$$eval("#view .fold:not(.none)", a => a.filter(e => e.textContent === "−").map(e => e.dataset.id));
    same(open_, [first], "the other branches stay folded");
    // A page opened on a node under a fold draws it: the way to it is unfolded.
    const deep = rows.find(r => r.parent && branches.includes(r.parent) && !drawn.includes(r.id));
    await page.goto(URL_ + "#/t/W9/" + deep.id); await page.reload(); await page.waitForSelector(".row");
    assert((await page.$$eval("#view .row .main", a => a.map(e => e.dataset.id))).includes(deep.id), "a node opened by link is drawn");
    same(errors, [], "no page errors");
  },

  // The UI/UX review override on a task: it says what it will do, writes one entry, and reads back.
  async ux_option(b) {
    const { page, errors } = await open(b, PHONE);
    await task(page, "W9");
    same((await page.textContent("[data-act=ux]")).trim(), "Require UI/UX review", "off: the button offers it");
    await page.click("[data-act=ux]");
    await page.waitForFunction(() => document.querySelector("[data-act=ux]")?.textContent.includes("required"), null, { timeout: 4000 })
      .catch(() => { throw new Error("the switch did not turn on"); });
    same(await page.getAttribute("[data-act=ux]", "aria-pressed"), "true", "on: the button is pressed");
    if (process.env.DFS_UI_SHOT) await page.screenshot({ path: process.env.DFS_UI_SHOT });
    same(errors, [], "no page errors");
  },

  // A task: its tree, folds, and the blocked and tinted rows.
  async task_tree(b) {
    const { page, errors } = await open(b, PHONE);
    assert((await page.getAttribute(".item[data-id=W9]", "class")).includes("blocks"), "a blocked task is tinted");
    assert((await page.getAttribute(".item[data-id=W1]", "class")).includes("assumes"), "one with an assumption is too");
    await task(page, "W9");
    assert((await page.$$(".row")).length >= 8, "the tree is there");
    assert(await page.$(".row.hasraise"), "a raise marks its row");
    const before = (await page.$$(".row")).length;
    await page.click(".row .fold:not(.none) >> nth=0");
    await page.waitForFunction(n => document.querySelectorAll(".row").length < n, before, { timeout: 4000 })
      .catch(() => { throw new Error("folding hides what is under it"); });
    same(errors, [], "no page errors");
  },

  // A child is drawn right of its parent, a chain step included, and siblings share a left edge.
  async indent(b) {
    const { page, errors } = await open(b, PHONE);
    await task(page, "W9");
    const left = await page.$$eval(".row", rows => rows.map(r => ({ id: r.querySelector(".nid").textContent.replace("↳", "").trim(), x: r.getBoundingClientRect().left })));
    const tree = await (await page.request.get(URL_ + "/api/task/W9")).json();
    const nodes = tree.rows.filter(r => r.kind === "node");
    const x = Object.fromEntries(left.map(l => [l.id, l.x]));
    let kids = 0, sibs = 0;
    for (const n of nodes) {
      if (!n.parent || x[n.parent] === undefined || x[n.id] === undefined) continue;
      assert(x[n.id] > x[n.parent], `${n.id} is drawn right of its parent ${n.parent}`); kids++;
      for (const m of nodes) if (m.parent === n.parent && x[m.id] !== undefined) { same(x[m.id], x[n.id], `${m.id} and ${n.id} share a column`); sibs++; }
    }
    assert(kids > 0, "the fixture has a child to check");
    await page.evaluate(() => document.querySelector(".tree").scrollIntoView());
    if (process.env.DFS_UI_SHOT) await page.screenshot({ path: process.env.DFS_UI_SHOT });
    same(errors, [], "no page errors");
  },

  // Every live node carries a mark before its id, not only a rule's colour: a tick for complete, a filled o for
  // started, an empty o for not begun. A refuted or parked node has none and keeps its chip.
  async progress(b) {
    const { page, errors } = await open(b, PHONE);
    await task(page, "W9");
    const tree = await (await page.request.get(URL_ + "/api/task/W9")).json();
    const nodes = tree.rows.filter(r => r.kind === "node");
    const want = { done: ["mk done", "complete"], started: ["mk started", "started"], open: ["mk open", "not started"] };
    const seen = new Set();
    for (const r of nodes) {
      const mark = await page.$$eval(`.row:has(.fold[data-id="${r.id}"]) .mk`, a => a.map(e => [e.className, e.getAttribute("aria-label")]));
      if (!want[r.progress]) { same(mark, [], `${r.id} (${r.status}) has no mark`); continue; }
      same(mark, [want[r.progress]], `${r.id} is marked ${r.progress}`); seen.add(r.progress);
    }
    same([...seen].sort(), ["done", "open", "started"], "the fixture shows all three marks");
    // A node only the author confirmed has nothing built behind it: no tick, and a chip saying so.
    const ruled = nodes.filter(r => r.progress === "ruled").map(r => r.id);
    same(ruled, ["W9.11"], "the author-confirmed node is read as ruled, not done");
    same(await page.$$eval('.row:has(.fold[data-id="W9.11"]) .chips .tag', a => a.map(e => e.textContent)), ["confirmed by you, not built"], "W9.11 says it is not built");
    const fill = await page.$$eval(".row .mk", a => Object.fromEntries(a.map(e => [e.className, getComputedStyle(e).backgroundColor])));
    assert(fill["mk started"] !== "rgba(0, 0, 0, 0)" && fill["mk open"] === "rgba(0, 0, 0, 0)", "a started mark is filled in and an open one is empty");
    await page.evaluate(() => document.querySelector('.row:has(.fold[data-id="W9.9"])').scrollIntoView({ block: "center" }));
    if (process.env.DFS_UI_SHOT) await page.screenshot({ path: process.env.DFS_UI_SHOT });
    same(errors, [], "no page errors");
  },

  // Each screen's page scroll is kept: Back to the list, and a reload, land where the reader was.
  async scroll_memory(b) {
    const { page, errors } = await open(b, { viewport: { width: 360, height: 260 }, hasTouch: true });
    const y = () => page.evaluate(() => Math.round(window.scrollY));
    const settle = () => page.waitForTimeout(400);
    const room = () => page.evaluate(() => document.documentElement.scrollHeight - innerHeight);
    assert(await room() > 150, "the list is taller than this window, or there is nothing to scroll");
    await page.evaluate(() => window.scrollTo(0, 120)); await settle();
    same(await y(), 120, "the list scrolled");
    await page.evaluate(() => document.querySelector(".item[data-id=W9]").click());
    await page.waitForSelector(".row"); await settle();
    same(await y(), 0, "a screen never seen opens at the top");
    assert(await room() > 60, "the tree is taller than this window");
    await page.evaluate(() => window.scrollTo(0, 60)); await settle();
    same(await y(), 60, "the tree scrolled");
    await page.goBack(); await page.waitForSelector(".item"); await settle();
    same(await y(), 120, "Back to the list lands where it was left");
    await page.reload(); await page.waitForSelector(".item"); await settle();
    same(await y(), 120, "a reload keeps the list's place");
    await page.evaluate(() => document.querySelector(".item[data-id=W9]").click());
    await page.waitForSelector(".row"); await settle();
    same(await y(), 60, "and the tree's, on the way back in");
    same(errors, [], "no page errors");
  },

  // A long list of mostly finished tasks is laid out only near the screen, and a row never drawn is a guess in height (contain-intrinsic-size),
  // so the place Back restores (a pixel offset measured when the rows were real) must still show the same rows after the page has been
  // rebuilt, and after a reload.
  async scroll_deep(b) {
    const { page, errors } = await open(b, { viewport: { width: 360, height: 640 }, hasTouch: true });
    const items = path.join(DIR, ".dfs", "items");
    const src = { done: fs.readFileSync(path.join(items, "W2.md"), "utf8"), open: fs.readFileSync(path.join(items, "W9.md"), "utf8") };
    for (let n = 100; n < 260; n++) {
      const t = n % 5 === 0 ? "open" : "done", from = t === "done" ? "W2" : "W9";
      fs.writeFileSync(path.join(items, `W${n}.md`), src[t].replace(new RegExp(`\\b${from}\\b`, "g"), `W${n}`));
    }
    await page.reload(); await page.waitForFunction(() => document.querySelectorAll("#view button.item[data-act=task]").length > 150, null, { timeout: 8000 });
    const settle = () => page.waitForTimeout(500);
    // the row at the top of the window: its id and how far its top is from the window's top
    const top = () => page.evaluate(() => {
      const h = document.querySelector("#bar")?.getBoundingClientRect().bottom || 0;
      const row = [...document.querySelectorAll("#view button.item[data-act=task]")].find(e => e.getBoundingClientRect().bottom > h + 4);
      return { id: row.dataset.id, off: Math.round(row.getBoundingClientRect().top - h), y: Math.round(scrollY) };
    });
    // the same row, to within 2px of where it was: a font's fractional row heights round to a pixel more or less
    const sameRow = (a, b, msg) => same([a.id, Math.abs(a.off - b.off) <= 2], [b.id, true], msg + " " + JSON.stringify([a.id, a.off, b.id, b.off]));
    // read down the list, a screen at a time, so the rows passed are measured as a reader would
    for (let i = 0; i < 40; i++) { await page.evaluate(() => window.scrollBy(0, innerHeight * .8)); await page.waitForTimeout(30); }
    const target = await page.evaluate(() => { const a = [...document.querySelectorAll("#view button.item[data-act=task]")]; return a[Math.floor(a.length * .8)].dataset.id; });
    await page.evaluate(id => document.querySelector(`#view button.item[data-id="${id}"]`).scrollIntoView({ block: "start" }), target);
    await settle();
    const before = await top();
    // a push redraws the list under the reader: the rows are new (and guesses in height again), and the one at the top stays at the top
    await page.evaluate(() => drawTasks(true)); await settle();
    const pushed = await top();
    sameRow(pushed, before, "a redraw of the list keeps the rows at the top");
    await page.evaluate(id => document.querySelector(`#view button.item[data-id="${id}"]`).click(), before.id);
    await page.waitForSelector(".row"); await settle();
    await page.goBack(); await page.waitForSelector(".item"); await settle();
    const back = await top();
    sameRow(back, before, "Back to a deep place in the list shows the same rows");
    await page.reload(); await page.waitForSelector(".item"); await settle();
    const again = await top();
    sameRow(again, before, "a reload shows the same rows");
    same(errors, [], "no page errors");
  },
  // The installed page gets the browser's own pull-to-refresh, so on the task list nothing of the page's may stop it: no
  // overscroll-behavior or touch-action on the page, the body or the bar, and no touch on the bar cancelled. (The drag stays
  // short of the page's own pull, which reloads from 72px: pull_bar.)
  async native_pull(b) {
    const { page, errors } = await open(b, { viewport: { width: 360, height: 260 }, hasTouch: true, isMobile: true });
    const cdp = await page.context().newCDPSession(page);
    same(await page.evaluate(() => [document.documentElement, document.body, document.querySelector("#bar")]
      .map(e => getComputedStyle(e).overscrollBehaviorY + "/" + getComputedStyle(e).touchAction).join(" ")),
      "auto/auto auto/auto auto/auto", "nothing on the page, the body or the bar limits overscroll or touch");
    await page.evaluate(() => { window.__prevented = 0; addEventListener("touchmove", e => { if (e.defaultPrevented) window.__prevented++; }, { passive: true }); });
    const bar = await boxOf(page, "#bar"), x = bar.x + 40, y0 = bar.y + bar.height / 2;
    await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y: y0 }] });
    for (let d = 10; d <= 60; d += 10) await cdp.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x, y: y0 + d }] });
    await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    same(await page.evaluate(() => window.__prevented), 0, "a drag down from the bar cancels no touch");
    same(errors, [], "no page errors");
  },

  // A drag down from the top bar of the task list reloads the page, and the page cancels no touch to do it (the browser's own
  // pull, where there is one, is left alone). The pull counts from the moment the page is at its top.
  async pull_bar(b) {
    const { page, errors } = await open(b, { viewport: { width: 360, height: 260 }, hasTouch: true, isMobile: true });
    const cdp = await page.context().newCDPSession(page);
    const touch = (type, x, y) => cdp.send("Input.dispatchTouchEvent", { type, touchPoints: type === "touchEnd" ? [] : [{ x, y }] });
    const arm = () => page.evaluate(() => { window.__alive = true; window.__prevented = 0;
      addEventListener("touchmove", e => { if (e.defaultPrevented) window.__prevented++; }, { passive: true }); });
    const strip = () => page.evaluate(() => { const e = document.querySelector("#pull"); return e.hidden ? "" : e.textContent; });
    const reloaded = () => page.evaluate(() => window.__alive === undefined);
    // drag down `by` px from the bar, in 10px steps, saying what the strip read just before letting go
    const drag = async by => {
      const bar = await boxOf(page, "#bar"), x = bar.x + bar.width / 2, y0 = bar.y + bar.height / 2;
      await touch("touchStart", x, y0);
      for (let d = 10; d <= by; d += 10) { await touch("touchMove", x, y0 + d); await page.waitForTimeout(16); }
      const said = await strip();
      await touch("touchEnd");
      await page.waitForTimeout(500);
      return said;
    };
    await arm();
    same(await drag(40), "Pull to refresh", "a short drag at the top says to pull further");
    same([await strip(), await reloaded()], ["", false], "and letting go short of the line does nothing");
    same(await drag(130), "Release to refresh", "a long drag at the top says to let go");
    await page.waitForFunction(() => window.__alive === undefined); await page.waitForSelector(".item");
    await arm();
    await page.evaluate(() => window.scrollTo(0, 120)); await page.waitForTimeout(300);
    await drag(100);
    same(await reloaded(), false, "a drag that only brings a scrolled list back to its top does not reload");
    await page.evaluate(() => window.scrollTo(0, 120)); await page.waitForTimeout(300);
    await drag(300);
    await page.waitForFunction(() => window.__alive === undefined); await page.waitForSelector(".item");
    await arm();
    await page.evaluate(() => document.querySelector(".item[data-id=W9]").click());
    await page.waitForSelector(".row");
    await drag(130);
    same(await reloaded(), false, "a pull on a task's own screen does nothing");
    same(await page.evaluate(() => window.__prevented), 0, "no touch was cancelled");
    same(errors, [], "no page errors");
  },

  // The chat log and the node sheet are scroll areas of their own, and each is remembered too.
  async scroll_memory_areas(b) {
    const { page, errors } = await open(b, { viewport: { width: 360, height: 260 }, hasTouch: true });
    // the chat's answers are the tool's own and need an agent: a long conversation is handed to the page instead
    const state = { messages: Array.from({ length: 40 }, (_, i) => ({ role: i % 2 ? "agent" : "you", text: `line ${i} of a long talk` })), busy: false, busy_for: 0, live: false, elsewhere: false, note: "" };
    await page.route("**/api/chat/**", r => r.fulfill({ contentType: "application/json", body: JSON.stringify(state) }));
    const settle = () => page.waitForTimeout(400);
    const top = sel => page.$eval(sel, e => Math.round(e.scrollTop));
    await task(page, "W9");
    await page.evaluate(() => document.querySelector(".row.hasraise .main").click());
    await page.waitForSelector("#sheet.open .sheet-body");
    const room = await page.$eval(".sheet-body", e => e.scrollHeight - e.clientHeight);
    assert(room > 30, `the sheet's body is taller than its window (${room})`);
    await page.$eval(".sheet-body", e => { e.scrollTop = 30; }); await settle();
    await page.click("#sheet [data-act=next]"); await settle();
    same(await top(".sheet-body"), 0, "a node not yet read opens at its top");
    await page.click("#sheet [data-act=prev]"); await settle();
    same(await top(".sheet-body"), 30, "stepping back to a read node lands where it was left");
    await page.click("#sheet [data-act=close]"); await page.waitForSelector("#sheet:not(.open)", { state: "attached" });
    await page.click("#tabs [data-act=chat]"); await page.waitForSelector("#chat[open]");
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg").length === 40);
    const log = () => page.$eval("#chat-log", e => ({ at: Math.round(e.scrollTop), end: e.scrollHeight - e.clientHeight }));
    const l0 = await log();
    assert(l0.end > 200 && Math.abs(l0.at - l0.end) < 3, "a chat opens at its end");
    await page.$eval("#chat-log", e => { e.scrollTop = 150; }); await settle();
    await page.click("[data-act=chatclose]"); await settle();
    await page.click("#tabs [data-act=chat]"); await page.waitForSelector("#chat[open]");
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg").length === 40); await settle();
    same((await log()).at, 150, "a chat reopens where it was scrolled to");
    await page.$eval("#chat-log", e => { e.scrollTop = e.scrollHeight; }); await settle();
    await page.click("[data-act=chatclose]"); await settle();
    await page.click("#tabs [data-act=chat]"); await page.waitForSelector("#chat[open]");
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg").length === 40); await settle();
    const l1 = await log();
    assert(Math.abs(l1.at - l1.end) < 3, "one left at its end opens at its end");
    same(errors, [], "no page errors");
  },

  // A chat names the agent it runs under, in its header and in the list of chats.
  async chat_agent(b) {
    const { page, errors } = await open(b, { viewport: { width: 360, height: 520 }, hasTouch: true });
    const state = { messages: [{ role: "you", text: "where are we?" }, { role: "agent", text: "W81.10 is open." }], busy: false, busy_for: 0, live: false, elsewhere: false, note: "", agent: "codex" };
    await page.route("**/api/chat/**", r => r.fulfill({ contentType: "application/json", body: JSON.stringify(state) }));
    await page.route("**/api/chats", r => r.fulfill({ contentType: "application/json", body: JSON.stringify({ chats: [{ scope: "W9", role: "agent", last: "W81.10 is open.", updated: Date.now() / 1000, live: false, busy: false, agent: "codex" }] }) }));
    await task(page, "W9");
    await page.click("#tabs [data-act=chat]"); await page.waitForSelector("#chat[open]");
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg").length === 2);
    same(await page.$eval("#chat-agent", e => e.hidden ? "" : e.textContent), "codex", "the chat's header names the agent it runs under");
    if (process.env.DFS_SHOT) await page.screenshot({ path: process.env.DFS_SHOT });
    state.agent = "";
    await page.click("[data-act=chatclose]"); await page.click("#tabs [data-act=chat]");
    await page.waitForFunction(() => document.querySelector("#chat-agent").hidden);
    await page.click("[data-act=chatclose]");
    await page.evaluate(() => { location.hash = "#/chats"; });
    await page.waitForSelector(".chatrow");
    assert((await page.$eval(".chatrow .meta", e => e.textContent)).includes("codex"), "the list of chats names each agent");
    same(errors, [], "no page errors");
  },

  // An ended project chat that made way for a new one is kept as project_<n>: the list files it under Archived, labelled "chat <n>", and its sheet says so.
  async chat_project_archived(b) {
    const { page, errors } = await open(b, { viewport: { width: 360, height: 640 }, hasTouch: true });
    const state = { messages: [{ role: "you", text: "hello" }, { role: "agent", text: "I read it." }], busy: false, busy_for: 0, live: false, elsewhere: false, note: "", agent: "claude", ended: true };
    const now = Date.now() / 1000;
    const chat = (scope, ended) => ({ scope, role: "agent", last: "I read it.", updated: now, live: false, busy: false, agent: "claude", ended });
    await page.route("**/api/chat/**", r => r.fulfill({ contentType: "application/json", body: JSON.stringify(state) }));
    await page.route("**/api/chats", r => r.fulfill({ contentType: "application/json", body: JSON.stringify({ chats: [chat("project", false), chat("project_2", true), chat("project_3", true)] }) }));
    await task(page, "W9");
    await page.evaluate(() => { location.hash = "#/chats"; });
    await page.waitForSelector(".chatrow");
    same(await page.$$eval(".chatrow", rs => rs.map(r => r.dataset.scope)), ["project", "project_2", "project_3"], "the new project chat and the two kept ones are listed");
    same(await page.$$eval(".endedchats .chatrow", rs => rs.map(r => r.dataset.scope)), ["project_2", "project_3"], "the kept project chats are under Archived");
    same(await page.$$eval(".endedchats .chatrow .tag", rs => rs.map(r => r.textContent).filter(x => x.startsWith("chat "))), ["chat 2", "chat 3"], "each is labelled with its number");
    same(await page.$$eval(".chatrow .iid", rs => rs.map(r => r.textContent)), ["All", "All", "All"], "all three are about the project, not a task");
    same(await page.$$eval(".crow .chatitem", rs => rs.length), 0, "none links to a task");
    await page.$eval(".endedchats", e => { e.open = true; });
    await page.click(".chatrow[data-scope=project_2]"); await page.waitForSelector("#chat[open]");
    assert((await page.$eval("#chat-title", e => e.textContent)).endsWith("chat 2"), "the sheet of a kept project chat says which one it is");
    await page.click("[data-act=chatclose]");
    await page.click(".chatrow[data-scope=project]"); await page.waitForSelector("#chat[open]");
    assert(!(await page.$eval("#chat-title", e => e.textContent)).includes("chat "), "the project chat itself has no number");
    same(errors, [], "no page errors");
  },

  // An agent's reply is markdown: a pipe table is drawn as a table (aligned, scrolling on a phone), with headings, quotes,
  // rules and italics; what the reply holds can never become an element.
  async chat_markdown(b) {
    const { page, errors } = await open(b, PHONE);
    const reply = "## Status\n\nSome *italic*, _under_ and **bold** text, and [a link](https://example.com/*b*).\n\n| Task | Open | Note |\n|:--|--:|:-:|\n| W9 | 2 | `x\\|y` |\n| <script>window.hacked=1</script> | 10 |\n\n> quoted\n\n---\n- last";
    const state = { messages: [{ role: "you", text: "status?" }, { role: "agent", text: reply }], busy: false, busy_for: 0, live: false, elsewhere: false, note: "", agent: "claude" };
    await page.route("**/api/chat/**", r => r.fulfill({ contentType: "application/json", body: JSON.stringify(state) }));
    await task(page, "W9");
    await page.click("#tabs [data-act=chat]"); await page.waitForSelector("#chat[open]");
    const msg = page.locator("#chat-log .msg.agent .what");
    await msg.locator("table.md").waitFor();
    same(await msg.locator("table.md th").allTextContents(), ["Task", "Open", "Note"], "the header cells");
    same(await msg.locator("table.md tbody tr").count(), 2, "the body rows");
    same(await msg.locator("table.md tbody tr").first().locator("td").allTextContents(), ["W9", "2", "x|y"], "a row's cells, an escaped pipe kept");
    same(await msg.locator("table.md tbody tr").nth(1).locator("td").count(), 3, "a short row is padded to the header");
    same(await msg.locator("table.md th").nth(1).evaluate(e => getComputedStyle(e).textAlign), "right", "a `--:` column is right-aligned");
    assert((await msg.textContent()).includes("<script>window.hacked=1</script>"), "markup in a cell is shown, not run");
    assert(!(await page.evaluate(() => window.hacked || document.querySelector("#chat-log script"))), "and never becomes an element");
    same(await msg.locator("h4.md").textContent(), "Status", "heading");
    same(await msg.locator("i").allTextContents(), ["italic", "under"], "italic, in both forms; a * in a link's URL is not one");
    same(await msg.locator("a[href='https://example.com/*b*']").textContent(), "a link", "a link whose URL holds *b* is still a link");
    same(await msg.locator("blockquote.md").textContent(), "quoted", "quote");
    same(await msg.locator("hr.md").count(), 1, "rule");
    same(await msg.locator("ul.md li").count(), 1, "the list after the rule");
    const w = await page.evaluate(() => { const l = document.querySelector("#chat-log"); return [l.scrollWidth, l.clientWidth]; });
    assert(w[0] <= w[1], "the table does not widen the log: " + w);
    same(errors, [], "no page errors");
  },

  // A chat can be given a title, in its header: it is saved when Enter is pressed, drawn in the list of chats, and the list
  // can be filtered by it, so a chat is found by what it is for.
  async chat_title(b) {
    const { page, errors } = await open(b, { viewport: { width: 360, height: 640 }, hasTouch: true });
    const state = { messages: [{ role: "you", text: "where are we?" }, { role: "agent", text: "W81.10 is open." }], title: "", busy: false, busy_for: 0, live: false, elsewhere: false, note: "", agent: "claude" };
    const posted = [];
    await page.route("**/api/chat/**", r => {
      if (r.request().method() === "POST" && r.request().url().endsWith("/api/chat/title")) { const t = JSON.parse(r.request().postData()).title; posted.push(t); state.title = t; }
      r.fulfill({ contentType: "application/json", body: JSON.stringify(state) });
    });
    const chats = () => [
      { scope: "W9", title: state.title, role: "agent", last: "W81.10 is open.", updated: Date.now() / 1000, live: false, busy: false, agent: "claude", ended: false },
      { scope: "project", title: "", role: "agent", last: "Nothing else is open.", updated: Date.now() / 1000 - 60, live: false, busy: false, agent: "claude", ended: false }];
    await page.route("**/api/chats", r => r.fulfill({ contentType: "application/json", body: JSON.stringify({ chats: chats() }) }));
    await task(page, "W9");
    await page.click("#tabs [data-act=chat]"); await page.waitForSelector("#chat[open]");
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg").length === 2);
    same(await page.$eval("#chat-titlebox", e => e.value), "", "a chat with no title has an empty box");
    await page.click("#chat-titlebox");
    await page.keyboard.type("  Find the flaky   test  ");
    await page.keyboard.press("Enter");
    await page.waitForFunction(() => /Title saved/.test(document.body.textContent));
    same(posted, ["Find the flaky test"], "Enter saves the title, as one trimmed line");
    same(await page.$eval("#chat-titlebox", e => e.value), "Find the flaky test", "the box shows the saved title");
    if (process.env.DFS_SHOT) await page.screenshot({ path: process.env.DFS_SHOT });
    await page.click("#chat-titlebox"); await page.click("#chat-log");
    same(posted.length, 1, "leaving the box with nothing changed saves nothing");
    await page.click("[data-act=chatclose]");
    await page.evaluate(() => { location.hash = "#/chats"; });
    await page.waitForSelector(".chatrow");
    same(await page.$eval(".chatrow .ctitle", e => e.textContent), "Find the flaky test", "the list of chats leads its row with the title");
    same(await page.$$eval(".chatrow", e => e.length), 2, "both chats show with no filter");
    await page.click("#chats-find"); await page.keyboard.type("flaky");
    same(await page.$$eval(".chatrow", e => e.length), 1, "the filter keeps the chat whose title holds the words");
    same(await page.evaluate(() => document.activeElement.id), "chats-find", "the box keeps the keyboard while the rows redraw");
    // The list redraws every 4 seconds and on a push: the box must stay the same element, focused, with its text and caret.
    await page.evaluate(() => { document.querySelector("#chats-find").dataset.mark = "same"; });
    await page.evaluate(() => render(true)); await page.waitForTimeout(300);
    same(await page.evaluate(() => { const a = document.activeElement; return [a.id, a.dataset.mark, a.value, a.selectionStart]; }), ["chats-find", "same", "flaky", 5], "a refresh of the list keeps the filter box, its focus, text and caret");
    same(await page.$$eval(".chatrow", e => e.length), 1, "and the rows are still filtered after the refresh");
    await page.keyboard.type(" nonesuch");
    same(await page.$$eval(".chatrow", e => e.length), 0, "a word no chat holds leaves none");
    assert((await page.textContent("#chatrows")).includes("No chat matches"), "and says so");
    same(errors, [], "no page errors");
  },

  // A question the agent asked through its own question tool comes with the message as `question`: the page draws it under the
  // message's words, with its header and each option's label and description, and a question with no words of its own still shows.
  async chat_question(b) {
    const { ctx, page, errors } = await open(b, { viewport: { width: 360, height: 520 }, hasTouch: true });
    const question = [{ text: "Which database should the app use?", header: "Database", multi: false,
                        options: [{ label: "SQLite", description: "One file, no server." }, { label: "Postgres", description: "" }] }];
    const state = { messages: [{ role: "you", text: "set up storage" }, { role: "agent", text: "I need one choice.", question }, { role: "agent", text: "", question: [{ text: "Sure?", header: "", multi: true, options: [] }] }],
                    busy: false, busy_for: 0, live: false, elsewhere: false, note: "", agent: "" };
    await page.route("**/api/chat/**", r => r.fulfill({ contentType: "application/json", body: JSON.stringify(state) }));
    await task(page, "W9");
    await page.click("#tabs [data-act=chat]"); await page.waitForSelector("#chat[open]");
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg").length === 3);
    same(await page.$$eval("#chat-log .ask", e => e.length), 2, "each question is a card on the page");
    same(await page.$eval("#chat-log .msg.agent .ask .ask-text", e => e.textContent), "Which database should the app use?", "the card says the question");
    same(await page.$$eval("#chat-log .msg.agent .ask li strong", e => e.map(x => x.textContent)), ["SQLite", "Postgres"], "the card lists the options");
    assert(/One file, no server\./.test(await page.$eval("#chat-log .msg.agent .ask li", e => e.textContent)), "an option's description is shown with it");
    assert(/Database/.test(await page.$eval("#chat-log .msg.agent .ask", e => e.textContent)), "the question's header is shown");
    assert(/More than one/.test(await page.$$eval("#chat-log .ask", e => e[e.length - 1].textContent)), "a question that takes several answers says so");
    // Only the question that ends the chat has buttons; a tap sends the option's words through the same route as typed words.
    same(await page.$$eval("#chat-log .ask-pick", e => e.length), 0, "no buttons while the question is not the last thing said");
    state.messages = [state.messages[0], { role: "agent", text: "I need one choice.", question }];
    const sent = [];
    await page.route("**/api/chat/send", r => { sent.push(JSON.parse(r.request().postData()).message); r.fulfill({ contentType: "application/json", body: JSON.stringify(state) }); });
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .ask-pick").length === 2, null, { timeout: 6000 });
    await page.click("#chat-log .ask-pick >> nth=1");
    for (let i = 0; i < 100 && !sent.length; i++) await page.waitForTimeout(50);
    same(sent, ["Postgres"], "a tap on an option sends its label as the author's message");
    // A chat on the screen gets the words typed into the agent's own question prompt: claude's takes them for one pick-one question,
    // codex's and opencode's were not seen to, so their options are listed and the terminal answers.
    for (const [agent, picks] of [["claude", 2], ["codex", 0], ["opencode", 0]]) {
      Object.assign(state, { live: true, screen: true, agent });
      await page.waitForFunction(n => document.querySelectorAll("#chat-log .ask-pick").length === n, picks, { timeout: 6000 });
      assert((await page.textContent("#chat-log .ask")).includes("in the screen's terminal") === !picks, `a screen chat of ${agent}: ${picks} buttons, and the terminal said only when there are none`);
    }
    same(errors.length, 0, "no page errors");
    await ctx.close();
  },

  // A screen claude's dialog with several questions or a multiple-choice one is answered by one form on the page (`questionCard`,
  // `chatAnswer`) that posts the picks to /api/chat/answer: here at 360px, with a tap on each control, as a phone does.
  async chat_question_form(b) {
    const { ctx, page, errors } = await open(b, { viewport: { width: 360, height: 640 }, hasTouch: true });
    const long = "Which database should the app use, and where should it keep its one file when it runs on the phone?";
    const question = [
      { text: long, header: "Database", multi: false, options: [{ label: "SQLite", description: "One file, no server." }, { label: "Postgres", description: "" }] },
      { text: "Which extras?", header: "Extras", multi: true, options: [{ label: "Backups", description: "" }, { label: "Metrics", description: "Counters and a page." }] }];
    const state = { messages: [{ role: "you", text: "set up storage" }, { role: "agent", text: "Two choices.", question }],
                    busy: false, busy_for: 0, live: true, screen: true, elsewhere: false, note: "", agent: "claude" };
    await page.route("**/api/chat/**", r => r.fulfill({ contentType: "application/json", body: JSON.stringify(state) }));
    const posted = [];
    await page.route("**/api/chat/answer", r => {
      posted.push(JSON.parse(r.request().postData()));
      state.messages = [state.messages[0], { ...state.messages[1], answered: true }];
      r.fulfill({ contentType: "application/json", body: JSON.stringify(state) });
    });
    await task(page, "W9");
    await page.click("#tabs [data-act=chat]"); await page.waitForSelector("#chat[open]");
    await page.waitForSelector("#chat-log form.ask-form");
    same(await page.$$eval("#chat-log .ask-pick", e => e.length), 0, "a form, not buttons that send words");
    same(await page.$$eval("#chat-log fieldset.ask-q", e => e.length), 2, "one fieldset for each question");
    same(await page.$$eval("#chat-log fieldset.ask-q:nth-of-type(1) input[type=radio]", e => e.length), 3, "a pick-one question: its two options and Something else, as radio buttons");
    same(await page.$$eval("#chat-log fieldset.ask-q:nth-of-type(2) input[type=checkbox]", e => e.length), 3, "a multiple-choice question: its two options and Something else, as checkboxes");
    assert(!(await page.textContent("#chat-log .ask-form")).includes("in the screen's terminal"), "the form does not send the reader to the terminal");
    // What is drawn is inside the screen: no sideways scroll, and each choice and the button as tall as a finger needs.
    const fit = await page.evaluate(() => {
      const log = document.querySelector("#chat-log"), edge = log.getBoundingClientRect().right, out = [];
      for (const el of document.querySelectorAll("#chat-log .ask-form label.ask-choice, #chat-log .ask-form input.ask-other, #chat-log .ask-form button[type=submit]")) {
        const r = el.getBoundingClientRect();
        if (r.right > edge + 1 || r.left < 0) out.push(`${el.className || el.tagName} sticks out: ${Math.round(r.left)}..${Math.round(r.right)} of ${Math.round(edge)}`);
        if (r.height < 40) out.push(`${el.className || el.tagName} is ${Math.round(r.height)}px tall`);
      }
      return { out, wide: log.scrollWidth > log.clientWidth + 1 || document.documentElement.scrollWidth > innerWidth + 1 };
    });
    same(fit.out, [], "every choice and the button fit the screen and are tall enough");
    assert(!fit.wide, "the form does not scroll sideways");
    // An unanswered question sends nothing.
    await page.click("#chat-log .ask-form button[type=submit]");
    await page.waitForFunction(() => document.querySelector("#toast").classList.contains("err") && /every question/.test(document.querySelector("#toast").textContent));
    same(posted.length, 0, "nothing is sent while a question has no answer");
    // Something else ticked with no words sends nothing either.
    await page.click("#chat-log fieldset.ask-q:nth-of-type(1) input[value='1']");
    await page.click("#chat-log fieldset.ask-q:nth-of-type(2) input[value=other]");
    await page.click("#chat-log .ask-form button[type=submit]");
    await page.waitForFunction(() => /Type your own answer/.test(document.querySelector("#toast").textContent));
    same(posted.length, 0, "an own answer with no words sends nothing");
    // Picks and own words go as one answer for each question.
    await page.click("#chat-log fieldset.ask-q:nth-of-type(2) input[value='0']");
    await page.fill("#chat-log fieldset.ask-q:nth-of-type(2) input.ask-other", "  Kiwi,   a ripe\none ");
    await page.click("#chat-log .ask-form button[type=submit]");
    for (let i = 0; i < 100 && !posted.length; i++) await page.waitForTimeout(50);
    same(posted.length, 1, "one post");
    same(posted[0], { scope: "W9", answers: [{ pick: [1] }, { other: "Kiwi, a ripe one", pick: [0] }] }, "the picks and the words, one answer for each question");
    await page.waitForFunction(() => !document.querySelector("#chat-log form.ask-form") && /sent to claude's question dialog/.test(document.querySelector("#chat-log").textContent));
    same(errors.length, 0, errors.join("; "));
    await ctx.close();
  },

  // Each chat message has a Copy button that puts that message's own text on the clipboard: an agent's reply as the markdown
  // it wrote, not as drawn. Where the page has no `navigator.clipboard` (plain http on a LAN) a selected box and execCommand do it.
  async chat_copy(b) {
    const { ctx, page, errors } = await open(b, { viewport: { width: 360, height: 520 }, hasTouch: true });
    await ctx.grantPermissions(["clipboard-read", "clipboard-write"]);
    const reply = "Here is **bold** and a list:\n\n- one\n- two\n\n```\nrun it\n```";
    const state = { messages: [{ role: "you", text: "where are we?" }, { role: "agent", text: reply }, { role: "error", text: "no answer" }], busy: true, busy_for: 3, live: false, elsewhere: false, note: "", agent: "" };
    await page.route("**/api/chat/**", r => r.fulfill({ contentType: "application/json", body: JSON.stringify(state) }));
    await task(page, "W9");
    await page.click("#tabs [data-act=chat]"); await page.waitForSelector("#chat[open]");
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg").length === 4);
    same(await page.$$eval("#chat-log .msg .copy", e => e.length), 3, "each message has a Copy button, the Working line does not");
    same(await page.$$eval("#chat-log .msg .copy", e => e.map(x => x.getAttribute("aria-label"))), ["Copy this message from you", "Copy this message from the agent", "Copy this message from the error line"], "each Copy button's name says whose message it copies");
    const size = await page.$eval("#chat-log .msg .copy", e => { const r = e.getBoundingClientRect(); return [r.width, r.height]; });
    assert(size[0] >= 44 && size[1] >= 44, `the Copy button is big enough to touch (${size})`);
    const read = () => page.evaluate(() => navigator.clipboard.readText());
    await page.click("#chat-log .msg.agent .copy");
    same(await read(), reply, "Copy puts the agent's reply on the clipboard as the text it wrote");
    await page.waitForFunction(() => document.querySelector("#toast").textContent === "Copied.");
    await page.click("#chat-log .msg.you .copy");
    same(await read(), "where are we?", "Copy on a message of the reader's puts that message on the clipboard");
    await page.click("#chat-log .msg.error .copy");
    same(await read(), "no answer", "Copy on an error line puts its text on the clipboard");
    if (process.env.DFS_SHOT) await page.screenshot({ path: process.env.DFS_SHOT });
    // A busy turn is polled every 1.5s and its seconds change each time. The buttons must not be rebuilt for that: the one with
    // focus stays the same element, still focused, and Enter on it copies its message.
    await page.focus("#chat-log .msg.agent .copy");
    await page.evaluate(() => { document.querySelector("#chat-log .msg.agent .copy").dataset.mark = "same"; });
    state.busy_for = 7;
    await page.waitForFunction(() => /Working on it \(7 seconds\)/.test(document.querySelector("#chat-log .msg.wait").textContent), null, { timeout: 6000 });
    same(await page.evaluate(() => document.activeElement.dataset.mark || ""), "same", "a poll of a busy turn leaves the focused Copy button as it was");
    await page.evaluate(() => navigator.clipboard.writeText("x"));
    await page.keyboard.press("Enter");
    await page.waitForFunction(() => document.querySelector("#toast").textContent === "Copied.");
    same(await read(), reply, "Enter on the focused Copy button copies its message after a poll");
    // A new message does replace the log; the Copy button that had focus gets it back, on the same message.
    state.messages = [...state.messages, { role: "agent", text: "more" }];
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg").length === 5, null, { timeout: 6000 });
    same(await page.evaluate(() => document.activeElement.dataset.act + ":" + document.activeElement.dataset.i), "chatcopy:1", "after a redraw focus is back on the same message's Copy button");
    // the page with no clipboard of its own: the fallback copies through a selected box, which goes again afterwards
    await page.evaluate(() => {
      Object.defineProperty(navigator, "clipboard", { value: undefined, configurable: true });
      window.__copied = null;
      document.execCommand = cmd => { window.__copied = cmd === "copy" ? document.activeElement.value : null; return cmd === "copy"; };
    });
    await page.click("#chat-log .msg.agent .copy");
    same(await page.evaluate(() => window.__copied), reply, "without navigator.clipboard the fallback copies the same text");
    same(await page.$$eval("#chat textarea[aria-hidden]", e => e.length), 0, "the fallback leaves no box behind");
    await page.evaluate(() => { document.execCommand = () => false; });
    await page.click("#chat-log .msg.you .copy");
    await page.waitForFunction(() => document.querySelector("#toast").classList.contains("err") && /Could not copy/.test(document.querySelector("#toast").textContent));
    // with no dialog open the box goes to the page itself, and the fallback still copies and leaves nothing behind
    await page.click("[data-act=chatclose]");
    await page.waitForFunction(() => !document.querySelector("dialog[open]"));
    await page.evaluate(() => { document.execCommand = cmd => { window.__copied = cmd === "copy" ? document.activeElement.value : null; return cmd === "copy"; }; window.__copied = null; });
    await page.evaluate(() => copyText("from the page"));
    same(await page.evaluate(() => window.__copied), "from the page", "with no dialog open the fallback copies through a box on the page");
    same(await page.$$eval("textarea[aria-hidden]", e => e.length), 0, "and leaves no box behind");
    same(errors, [], "no page errors");
  },

  // A picture attached in the chat box: the button, a paste and a drop each upload it (a file of a type the server refuses is
  // toasted), its reference goes in the message, and the sent message draws the picture, in the project chat too.
  async chat_attach(b) {
    const { page, errors } = await open(b, { viewport: { width: 360, height: 520 }, hasTouch: true });
    const png = await page.screenshot({ clip: { x: 0, y: 0, width: 120, height: 80 } });
    const state = { messages: [], busy: false, busy_for: 0, live: false, elsewhere: false, note: "", agent: "claude" };
    let sent = null;
    await page.route("**/api/chat/**", r => {
      if (r.request().method() === "POST" && /\/api\/chat\/send$/.test(r.request().url())) {
        sent = JSON.parse(r.request().postData()).message;
        state.messages = [{ role: "you", text: sent }, { role: "agent", text: "I see it." }];
      }
      r.fulfill({ contentType: "application/json", body: JSON.stringify(state) });
    });
    await page.evaluate(() => { location.hash = "#/chats"; });
    await page.waitForSelector("[data-act=chat][data-scope=project]");
    await page.click("[data-act=chat][data-scope=project]"); await page.waitForSelector("#chat[open]");
    assert(await page.isVisible("#chat-form .attach button"), "the chat box has a paperclip button");
    const box = () => page.inputValue("#chat-input");
    const refs = () => box().then(v => (v.match(/!\[[^\]]*\]\(\.dfs\/artefacts\/[0-9a-f-]+\.png\)/g) || []).length);
    await page.fill("#chat-input", "Look at this:");
    await page.setInputFiles("#chat-form .attach input[type=file]", { name: "the bar.png", mimeType: "image/png", buffer: png });
    await page.waitForFunction(() => /!\[the bar\.png\]\(\.dfs\/artefacts\/[0-9a-f-]+\.png\)$/.test(document.querySelector("#chat-input").value));
    assert((await box()).startsWith("Look at this: ![the bar.png]("), "the reference follows the text, a space between");
    for (const kind of ["paste", "drop"]) {
      const before = await refs();
      await page.evaluate(([kind, b64]) => {
        const dt = new DataTransfer();
        dt.items.add(new File([Uint8Array.from(atob(b64), c => c.charCodeAt(0))], "image.png", { type: "image/png" }));
        const init = { bubbles: true, cancelable: true };
        const el = document.querySelector("#chat-input");
        el.dispatchEvent(kind === "paste" ? new ClipboardEvent("paste", { ...init, clipboardData: dt }) : new DragEvent("drop", { ...init, dataTransfer: dt }));
      }, [kind, png.toString("base64")]);
      await page.waitForFunction(n => (document.querySelector("#chat-input").value.match(/\]\(\.dfs\/artefacts\//g) || []).length > n, before);
    }
    same(await refs(), 3, "the button, a paste and a drop each added a picture");
    const before = await box();
    await page.evaluate(() => {
      const dt = new DataTransfer(); dt.items.add(new File(["hello"], "notes.txt", { type: "text/plain" }));
      document.querySelector("#chat-input").dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer: dt }));
    });
    await page.waitForFunction(() => /\[notes\.txt\]\(\.dfs\/artefacts\/[0-9a-f-]+\.txt\)/.test(document.querySelector("#chat-input").value));
    assert((await box()).startsWith(before), "a text file dropped in the chat is attached after what was there");
    assert((await page.getAttribute("#chat-form .attach input[type=file]", "accept")).includes(".pdf"), "the chat's picker offers files, not pictures alone");
    const before2 = await box();
    await page.evaluate(() => {
      const dt = new DataTransfer(); dt.items.add(new File(["MZ"], "tool.exe", { type: "application/octet-stream" }));
      document.querySelector("#chat-input").dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer: dt }));
    });
    await page.waitForFunction(() => /attach a picture/.test(document.querySelector("#toast").textContent));
    same(await box(), before2, "a file of a type the server refuses is not attached");
    const room = await page.evaluate(() => { const f = document.querySelector("#chat-form").getBoundingClientRect(); return f.bottom <= innerHeight + 1 && f.width <= innerWidth + 1; });
    assert(room, "the box with its paperclip fits the phone's screen");
    const row = await page.evaluate(() => { const r = s => document.querySelector(s).getBoundingClientRect(), c = r("#chat-form .attach button"), x = r("#chat-send"), t = r("#chat-input");
      return { sameRow: Math.abs((c.top + c.bottom) / 2 - (x.top + x.bottom) / 2) < 4 || (c.top < x.bottom && c.bottom > x.top), before: c.right <= x.left + 1, after: c.left >= t.right - 1, high: c.height, send: x.height, form: r("#chat-form").height, text: t.height }; });
    assert(row.sameRow && row.before && row.after, "the paperclip sits beside Send on the box's row: " + JSON.stringify(row));
    assert(row.form < row.text + 40, "the Attach line is gone: the form is no taller than the box and its padding: " + JSON.stringify(row));
    assert(!await page.$("#chat-form .attach .hint"), "the chat's attach has no hint line");
    if (process.env.DFS_SHOT) await page.screenshot({ path: process.env.DFS_SHOT });
    await page.click("#chat-send");
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg.you a.chatimg img").length === 3);
    await page.waitForFunction(() => [...document.querySelectorAll("#chat-log .msg.you img")].every(i => i.complete && i.naturalWidth > 0));
    assert(sent && sent.startsWith("Look at this:"), "the message that was sent carries the references");
    same(await page.$eval("#chat-log .msg.you .what", e => e.textContent.trim()), "Look at this:", "the references are drawn as pictures, not shown as text");
    if (process.env.DFS_SHOT) await page.screenshot({ path: process.env.DFS_SHOT.replace(/\.png$/, "-drawn.png") });
    same(errors, [], "no page errors");
  },

  // A usage limit is drawn as its own line above the box, with when it lifts, and goes when the state no longer has it.
  async chat_backend(b) {
    const { page, errors } = await open(b, { viewport: { width: 360, height: 520 }, hasTouch: true });
    const state = { messages: [{ role: "you", text: "where are we?" }, { role: "error", text: "You've hit your session limit · resets 3pm (UTC)" }], busy: false, busy_for: 0, live: false, elsewhere: false, note: "", agent: "claude",
                    backend: { limit: true, resets: "resets 3pm (UTC)", reset_at: Date.now() / 1000 + 3600, agent: "claude" } };
    await page.route("**/api/chat/**", r => r.fulfill({ contentType: "application/json", body: JSON.stringify(state) }));
    await task(page, "W9");
    await page.click("#tabs [data-act=chat]"); await page.waitForSelector("#chat[open]");
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg").length === 2);
    const line = await page.$eval("#chat-backend", e => ({ hidden: e.hidden, text: e.textContent, below: e.getBoundingClientRect().top >= document.querySelector("#chat-log").getBoundingClientRect().bottom - 1, above: e.getBoundingClientRect().bottom <= document.querySelector("#chat-form").getBoundingClientRect().top + 1 }));
    assert(!line.hidden && line.text.includes("usage limit") && line.text.includes("resets 3pm (UTC)"), "the page says the backend is at its usage limit and when it resets: " + line.text);
    assert(line.below && line.above, "the line sits between the log and the box");
    if (process.env.DFS_SHOT) await page.screenshot({ path: process.env.DFS_SHOT });
    state.backend = null; state.messages = state.messages.slice(0, 1).concat([{ role: "agent", text: "W81.10 is open." }]);
    await page.click("[data-act=chatclose]"); await page.click("#tabs [data-act=chat]");
    await page.waitForFunction(() => document.querySelector("#chat-log").textContent.includes("W81.10"));
    assert(await page.$eval("#chat-backend", e => e.hidden), "the line goes when the state has no limit");
    same(errors, [], "no page errors");
  },

  // The chat's top bar offers the agent's models for claude and kiro, none for codex; a choice is posted, and a running agent's list is fixed.
  async chat_model(b) {
    const { page, errors } = await open(b, { viewport: { width: 720, height: 520 } });
    const state = { messages: [{ role: "you", text: "where are we?" }, { role: "agent", text: "W9.2 is open." }], busy: false, busy_for: 0, live: false, elsewhere: false, note: "", agent: "claude",
                    model: "sonnet", model_choices: ["opus", "sonnet", "haiku"] };
    const posted = [];
    await page.route("**/api/chat/**", r => {
      if (r.request().method() === "POST" && r.request().url().endsWith("/api/chat/model")) { const m = JSON.parse(r.request().postData()).model; posted.push(m); state.model = m; }
      r.fulfill({ contentType: "application/json", body: JSON.stringify(state) });
    });
    await task(page, "W9");
    await page.click("#tabs [data-act=chat]"); await page.waitForSelector("#chat[open]");
    await page.waitForFunction(() => !document.querySelector("#chat-model").hidden);
    same(await page.$eval("#chat-model", e => [...e.options].map(o => o.value)), ["", "opus", "sonnet", "haiku"], "the agent's own first, then its models");
    same(await page.$eval("#chat-model", e => e.value), "sonnet", "the list shows the chat's model");
    if (process.env.DFS_SHOT) await page.screenshot({ path: process.env.DFS_SHOT });
    await page.selectOption("#chat-model", "haiku");
    await page.waitForFunction(() => /haiku/.test(document.querySelector("#toast").textContent));
    same(posted, ["haiku"], "the choice is posted");
    // A chat that chose none runs on the work's default chat model, and its first option says so.
    state.model = ""; state.model_default = "sonnet";
    await page.click("[data-act=chatclose]"); await page.click("#tabs [data-act=chat]");
    await page.waitForFunction(() => /Default: sonnet/.test(document.querySelector("#chat-model option")?.textContent || ""));
    same(await page.$eval("#chat-model", e => e.value), "", "no choice of its own: the first option is the default");
    same(await page.$eval("#chat-model", e => e.selectedOptions[0].textContent), "Default: sonnet", "the list shows the default as the chat's choice");
    if (process.env.DFS_SHOT) await page.screenshot({ path: process.env.DFS_SHOT.replace(/\.png$/, "-default.png") });
    state.model_default = "";
    state.live = true;
    await page.click("[data-act=chatclose]"); await page.click("#tabs [data-act=chat]");
    await page.waitForFunction(() => document.querySelector("#chat-model").disabled);
    assert(/fixed/.test(await page.$eval("#chat-log", e => e.textContent)), "the log says a running agent's model is fixed");
    state.live = false; state.agent = "codex"; state.model = ""; state.model_choices = [];
    await page.click("[data-act=chatclose]"); await page.click("#tabs [data-act=chat]");
    await page.waitForFunction(() => document.querySelector("#chat-model").hidden);
    same(errors, [], "no page errors");
  },

  // A request that never gets an answer (a phone's browser after another app was on top) must not wipe the chat or
  // stop its poll: the conversation stays under a notice, the page asks again, and it reads at once on coming back.
  async chat_lost(b) {
    const { page } = await open(b, { viewport: { width: 360, height: 520 }, hasTouch: true });
    const state = { messages: [{ role: "you", text: "where are we?" }, { role: "agent", text: "W81.10 is open." }], busy: false, busy_for: 0, live: false, elsewhere: false, note: "", agent: "" };
    let down = false, asked = 0, posted = 0;
    await page.route("**/api/chat/**", r => { asked++; if (r.request().method() === "POST") posted++; return down ? r.abort("failed") : r.fulfill({ contentType: "application/json", body: JSON.stringify(state) }); });
    await task(page, "W9");
    await page.click("#tabs [data-act=chat]"); await page.waitForSelector("#chat[open]");
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg").length === 2);
    down = true;
    await page.evaluate(() => { clearTimeout(CHAT.busyT); chatLoad(); });      // the poll that fires as the page wakes
    await within(page.waitForFunction(() => !document.querySelector("#chat-lost").hidden), "the notice for a server that cannot be reached", 6000);
    same(await page.$$eval("#chat-log .msg", e => e.length), 2, "the conversation stays while the server cannot be reached");
    assert(!(await page.$eval("#chat-log", e => e.textContent.includes("Failed to fetch"))), "the log does not show the browser's own message");
    const before = asked;
    for (let i = 0; i < 160 && asked <= before; i++) await page.waitForTimeout(50);
    assert(asked > before, "the page asks again while the server cannot be reached");
    down = false;
    await page.evaluate(() => { clearTimeout(CHAT.busyT); document.dispatchEvent(new Event("visibilitychange")); });   // back from the other app
    await within(page.waitForFunction(() => document.querySelector("#chat-lost").hidden), "the notice leaves once the server answers", 6000);
    same(await page.$$eval("#chat-log .msg", e => e.length), 2, "the conversation is still there");
    // a message that got no answer stays in the box, and the page does not send it again
    down = true;
    await page.fill("#chat-input", "hello again");
    const sends = posted; await page.click("#chat-send");
    await page.waitForFunction(() => /may or may not have gone/.test(document.querySelector("#toast").textContent));
    same(await page.$eval("#chat-input", e => e.value), "hello again", "the unsent message is kept");
    await page.waitForTimeout(1500);
    same(posted - sends, 1, "a send the server did not answer is sent once, not again");
  },

  // Archive marks a conversation done: the list of chats keeps what is going apart from what is over.
  async chat_end(b) {
    const { page, errors } = await open(b, { viewport: { width: 360, height: 640 }, hasTouch: true });
    const state = { messages: [{ role: "you", text: "where are we?" }, { role: "agent", text: "W81.10 is open." }], busy: false, busy_for: 0, live: false, elsewhere: false, note: "", agent: "claude", ended: false };
    const chats = [{ scope: "W9", role: "agent", last: "W81.10 is open.", updated: Date.now() / 1000, live: false, busy: false, agent: "claude", ended: false },
                   { scope: "project", role: "agent", last: "All done.", updated: Date.now() / 1000 - 90, live: false, busy: false, agent: "claude", ended: true }];
    let ended = 0;
    await page.route("**/api/chat/**", r => {
      if (r.request().url().endsWith("/api/chat/end")) { ended++; state.ended = true; chats[0].ended = true; }
      return r.fulfill({ contentType: "application/json", body: JSON.stringify(state) });
    });
    await page.route("**/api/chats", r => r.fulfill({ contentType: "application/json", body: JSON.stringify({ chats }) }));
    await task(page, "W9");
    await page.click("#tabs [data-act=chat]"); await page.waitForSelector("#chat[open]");
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg").length === 2);
    await page.click("#chat [data-act=chatend]");
    // ending a chat goes back like Back does: the dialog closes and the task it was opened from is still showing
    await page.waitForFunction(() => !document.querySelector("#chat[open]"));
    same(ended, 1, "Archive asks the server to archive the chat");
    same(await page.evaluate(() => location.hash), "#/t/W9", "Archive from a task stays on the task, not the Chats list");
    await page.evaluate(() => { location.hash = "#/chats"; });   // a phone's task screen has no Chats tab
    await page.waitForSelector(".endedchats");
    same(await page.$$eval("#view > .crow", e => e.length), 0, "nothing in progress is left above the Archived group");
    same(await page.$eval(".endedchats summary", e => e.textContent.trim()), "Archived (2)", "the Archived group counts the archived chats");
    assert((await page.$eval("#title", e => e.textContent)).includes("0 going"), "the title counts only the chats in progress");
    await page.click(".endedchats summary"); await page.waitForTimeout(4500);
    assert(await page.$eval(".endedchats", e => e.open), "an open Archived group stays open through the list's redraws");
    same(await page.$$eval(".endedchats .chatrow", e => e.length), 2, "the archived chats are inside it");
    if (process.env.DFS_SHOT) await page.screenshot({ path: process.env.DFS_SHOT });
    // each line links the item its chat is about; the project chat is about none
    same(await page.$$eval(".chatitem", e => e.map(x => [x.getAttribute("href"), x.textContent.trim()])), [["#/t/W9", "W9"]], "only the item's chat has a link, to that item");
    same(await page.$$eval(".crow", e => e.map(x => x.querySelectorAll("a").length).sort()), [0, 1], "the project row has no link and the item's row has one");
    same(await page.$$eval(".chatrow a", e => e.length), 0, "no link sits inside a row's button");
    await page.click(".chatitem");
    await page.waitForFunction(() => location.hash === "#/t/W9");
    await page.waitForSelector("#tabs [data-act=chat]");
    assert(!(await page.$("#chat[open]")), "the link opens the item, not the chat");
    // a chat opened from the Chats list is archived on a page already at #/chats: no hashchange follows, so the list is redrawn at once
    state.ended = false; chats[0].ended = false; ended = 0;
    await page.evaluate(() => { location.hash = "#/chats"; }); await page.waitForSelector(".chatrow");
    await page.click("#view > .crow .chatrow[data-scope=W9]"); await page.waitForSelector("#chat[open]");
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg").length === 2);
    await page.click("#chat [data-act=chatend]");
    await page.waitForFunction(() => !document.querySelector("#chat[open]"));
    same(ended, 1, "Archive from the list asks the server to archive the chat once");
    // no wait for the 4-second poll
    await page.waitForFunction(() => document.querySelectorAll("#view > .crow").length === 0, null, { timeout: 2000 });
    same(await page.$eval(".endedchats summary", e => e.textContent.trim()), "Archived (2)", "from the list too, the archived chat is counted under Archived at once");
    // an archived chat opened again cannot be archived again
    // the Archived group was opened earlier in this flow and the page keeps it open, so press its summary only when it is shut
    if (!(await page.$eval(".endedchats", e => e.open))) await page.click(".endedchats summary");
    await page.click(".endedchats .chatrow[data-scope=W9]"); await page.waitForSelector("#chat[open]");
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg").length === 2);
    assert(await page.$eval("#chat [data-act=chatend]", e => e.hidden), "an archived chat has no Archive button: Unarchive stands in its place");
    same(errors, [], "no page errors");
  },

  // An archived chat has an Unarchive button where Archive was: it puts the chat back in progress and leaves it open.
  async chat_unarchive(b) {
    const { page, errors } = await open(b, { viewport: { width: 360, height: 640 }, hasTouch: true });
    const state = { messages: [{ role: "you", text: "where are we?" }, { role: "agent", text: "W81.10 is open." }], busy: false, busy_for: 0, live: false, elsewhere: false, note: "", agent: "claude", ended: true };
    let unarchived = 0;
    await page.route("**/api/chat/**", r => {
      if (r.request().url().endsWith("/api/chat/unarchive")) { unarchived++; state.ended = false; }
      return r.fulfill({ contentType: "application/json", body: JSON.stringify(state) });
    });
    await task(page, "W9");
    await page.click("#tabs [data-act=chat]"); await page.waitForSelector("#chat[open]");
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg").length === 2);
    const shown = sel => page.$eval(sel, e => e.offsetParent !== null);
    assert(await shown("#chat [data-act=chatunarchive]"), "an archived chat shows Unarchive");
    assert(!(await shown("#chat [data-act=chatend]")), "an archived chat does not show Archive");
    await page.click("#chat [data-act=chatunarchive]");
    await page.waitForFunction(() => document.querySelector("#chat [data-act=chatend]").offsetParent !== null);
    same(unarchived, 1, "Unarchive asks the server once");
    assert(await page.$eval("#chat", e => e.open), "Unarchive leaves the chat open");
    assert(!(await shown("#chat [data-act=chatunarchive]")), "a chat in progress does not show Unarchive");
    assert(await page.$eval("#chat [data-act=chatend]", e => !e.disabled), "a chat in progress can be archived");
    same(errors, [], "no page errors");
  },

  // A chat with unsent text in its box is listed under Drafts, even when archived, and goes back to its group when the text is cleared.
  async chat_drafts(b) {
    const { page, errors } = await open(b, { viewport: { width: 360, height: 640 }, hasTouch: true });
    const state = { messages: [{ role: "you", text: "where are we?" }, { role: "agent", text: "W81.10 is open." }], busy: false, busy_for: 0, live: false, elsewhere: false, note: "", agent: "claude", ended: true };
    const chats = [{ scope: "W9", role: "agent", last: "W81.10 is open.", updated: Date.now() / 1000, live: false, busy: false, agent: "claude", ended: true },
                   { scope: "project", role: "agent", last: "All done.", updated: Date.now() / 1000 - 90, live: false, busy: false, agent: "claude", ended: true }];
    await page.route("**/api/chat/**", r => r.fulfill({ contentType: "application/json", body: JSON.stringify(state) }));
    await page.route("**/api/chats", r => r.fulfill({ contentType: "application/json", body: JSON.stringify({ chats }) }));
    await page.evaluate(() => { location.hash = "#/chats"; }); await page.waitForSelector(".endedchats");
    same(await page.$$eval(".draftchats", e => e.length), 0, "no Drafts section while no chat has unsent text");
    await page.click(".endedchats summary"); await page.click(".endedchats .chatrow[data-scope=W9]"); await page.waitForSelector("#chat[open]");
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg").length === 2);
    await page.fill("#chat-input", "check the retry");
    await page.click("#chat [data-act=chatclose]"); await page.waitForFunction(() => !document.querySelector("#chat[open]"));
    await page.waitForSelector(".draftchats .chatrow[data-scope=W9]", { timeout: 2000 });
    same(await page.$eval(".draftchats .break", e => e.textContent.trim()), "Drafts (1)", "an archived chat with unsent text is under Drafts");
    assert((await page.$eval(".draftchats .chatrow .why.draft", e => e.textContent)).includes("check the retry"), "the row shows the draft");
    same(await page.$$eval(".chatrow[data-scope=W9]", e => e.length), 1, "the chat is not listed again under Archived");
    same(await page.$eval(".endedchats summary", e => e.textContent.trim()), "Archived (1)", "Archived counts only the chats without a draft");
    if (process.env.DFS_SHOT) await page.screenshot({ path: process.env.DFS_SHOT });
    await page.click(".draftchats .chatrow"); await page.waitForSelector("#chat[open]");
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg").length === 2);
    same(await page.inputValue("#chat-input"), "check the retry", "the draft is back in the box when the chat is opened");
    // cleared in the page: after a close and reopen of the sheet, headless input from the driver does not reach the box
    await page.evaluate(() => { const e = document.querySelector("#chat-input"); e.value = ""; e.dispatchEvent(new Event("input", { bubbles: true })); });
    await page.click("#chat [data-act=chatclose]"); await page.waitForFunction(() => !document.querySelector("#chat[open]"));
    await page.waitForFunction(() => !document.querySelector(".draftchats"), null, { timeout: 2000 });
    same(await page.$eval(".endedchats summary", e => e.textContent.trim()), "Archived (2)", "with the text cleared the chat is back under Archived");
    same(errors, [], "no page errors");
  },

  // The chat's Top button goes to the top of the message being read, and on again to the one before.
  async chat_top(b) {
    const { page, errors } = await open(b, { viewport: { width: 360, height: 520 }, hasTouch: true });
    const long = n => Array.from({ length: n }, (_, i) => `row ${i} of an answer`).join("\n");
    const state = { messages: [{ role: "you", text: "first" }, { role: "agent", text: long(60) }, { role: "you", text: "second" }, { role: "agent", text: long(60) }], busy: false, busy_for: 0, live: false, elsewhere: false, note: "" };
    await page.route("**/api/chat/**", r => r.fulfill({ contentType: "application/json", body: JSON.stringify(state) }));
    const settle = () => page.waitForTimeout(700);
    await task(page, "W9");
    await page.click("#tabs [data-act=chat]"); await page.waitForSelector("#chat[open]");
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg").length === 4); await settle();
    same(await page.$eval("[data-act=chattop]", e => e.textContent.trim()), "↑", "the Top button is the up arrow alone, since a word reads as the top of the whole chat");
    if (process.env.DFS_SHOT) await page.screenshot({ path: process.env.DFS_SHOT });
    // where each message starts, and where the log is, in the log's own scroll coordinates
    const at = () => page.$eval("#chat-log", log => {
      const box = log.getBoundingClientRect().top, pad = parseFloat(getComputedStyle(log).paddingTop);
      return { y: Math.round(log.scrollTop), tops: [...log.querySelectorAll(".msg:not(.wait)")].map(m => Math.round(m.getBoundingClientRect().top - box + log.scrollTop - pad)) };
    });
    let s = await at();
    assert(s.tops[3] > 200, "the last answer is far down the log " + JSON.stringify(s));
    // the input is focused when the chat opens, so the first tap on Top closes the keyboard: the visual viewport resizes
    // in the same breath, and must not pin the log back to its end
    await page.$eval("[data-act=chattop]", b => { b.click(); window.visualViewport.dispatchEvent(new Event("resize")); }); await settle();
    same((await at()).y, s.tops[3], "at its end, Top goes to the top of the last message, though the viewport resizes as it is pressed");
    await page.click("[data-act=chattop]"); await settle();
    same((await at()).y, s.tops[2], "already there, Top goes to the message before");
    await page.$eval("#chat-log", (e, y) => { e.scrollTo(0, y + 120); }, s.tops[1]); await settle();
    await page.click("[data-act=chattop]"); await settle();
    same((await at()).y, s.tops[1], "in the middle of an answer, Top goes to that answer's top");
    // a turn in progress redraws every poll as "Working on it (n seconds)"; that must not carry the reader back to the end
    state.busy = true; state.busy_for = 1;
    await page.waitForSelector("#chat-log .msg.wait"); await settle();
    await page.$eval("#chat-log", (e, y) => { e.scrollTo(0, y + 120); }, s.tops[1]); await settle();
    await page.click("[data-act=chattop]"); await settle();
    same((await at()).y, s.tops[1], "while the agent is busy, Top still goes to that answer's top");
    state.busy_for = 2; await page.waitForFunction(() => /Working on it \(2 seconds\)/.test(document.querySelector("#chat-log .wait").textContent));
    await settle();
    same((await at()).y, s.tops[1], "a redraw of the working line leaves the reader where Top put them");
    // short messages last: the reader's question under the working line, then short answers that start below the top of
    // the view, where the log cannot scroll to them. Each press of Top must still move up, to the nearest message above the view.
    const toEnd = () => page.$eval("#chat-log", e => { e.scrollTo(0, e.scrollHeight); });
    const nearest = ({ y, tops }) => Math.max(...tops.filter(v => v <= y - 4));
    const press = async () => { const before = await at(); await page.click("[data-act=chattop]"); await settle(); return [(await at()).y, nearest(before)]; };
    state.messages.push({ role: "you", text: "third" });
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg:not(.wait)").length === 5); await toEnd(); await settle();
    let [y, want] = await press();
    same(y, want, "at its end under a short question, Top goes to the nearest message above the view");
    state.busy = false;
    state.messages.push({ role: "agent", text: "short" }, { role: "you", text: "fourth" }, { role: "agent", text: "tiny" });
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg:not(.wait)").length === 8); await toEnd(); await settle();
    const t = await at();
    assert(t.tops[6] > t.y && t.tops[7] > t.y, "the last two messages both start below the top of the view");
    for (let n = 0; n < 3; n++) { [y, want] = await press(); same(y, want, `press ${n + 1} after short messages, Top goes to the nearest message above the view`); }
    assert(y < t.y - 100, "and has left the end");
    // a chat that fits the view has nowhere to go: Top leaves it at the top and breaks nothing
    state.messages = [{ role: "you", text: "hi" }];
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg:not(.wait)").length === 1); await settle();
    same((await press())[0], 0, "in a chat that fits the view, Top leaves it where it is");
    same(await page.$$eval("#chat .chat-nav button", e => e.map(x => x.dataset.act)), ["chattop", "chatend", "chatunarchive", "chatlist", "chatclose"], "the chat's bar: Up, End, Unarchive (hidden), Chats, Back");
    // a note above the first message: a reader scrolled into it is taken up to the top of the log, never down to the first message
    state.note = "A note that is long enough to run over a good many lines of the narrow view, so that the log can be scrolled while only it is in sight. ".repeat(6);
    state.messages = [{ role: "you", text: "first" }, { role: "agent", text: long(60) }];
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg:not(.wait)").length === 2 && /A note/.test(document.querySelector("#chat-log").textContent)); await settle();
    const first = (await at()).tops[0];
    assert(first > 60, `the first message starts below a note (${first})`);
    await page.$eval("#chat-log", (e, y) => { e.scrollTo(0, y); }, Math.round(first / 2)); await settle();
    same((await press())[0], 0, "inside a note above the first message, Top goes up to the top of the log");
    // five buttons in a 320px-wide chat: each is tap-sized, inside the screen and shows its whole label
    // (and the same at two wider phone widths, since the nav's padding and no-wrap rule hold at every width)
    for (const width of [320, 360, 414]) {
      await page.setViewportSize({ width, height: 520 }); await settle();
      const nav = await page.$$eval(".chat-nav button", bs => bs.filter(e => !e.hidden).map(e => { const r = e.getBoundingClientRect(); return { act: e.dataset.act, x: r.x, w: r.width, clipped: e.scrollWidth > e.clientWidth || (() => { const g = document.createRange(); g.selectNodeContents(e); return g.getClientRects().length > 1; })() }; }));
      same(nav.map(n => n.act), ["chattop", "chatend", "chatlist", "chatclose"], `the chat's nav has its four buttons at ${width}px`);
      for (const n of nav) assert(n.w >= 44 && n.x >= 0 && n.x + n.w <= width && !n.clipped, `${width}px: ${n.act} is at least 44px wide, inside the screen and its label is on one line, not clipped (x ${Math.round(n.x)}, ${Math.round(n.w)}px, clipped ${n.clipped})`);
    }
    // Back to four messages, at the end, with the keyboard open: the viewport is shorter. The tap on Top blurs the field
    // and the keyboard goes, so the browser itself grows the viewport (a real resize, not a hand-made event) while Top's
    // smooth scroll is still running. The log must not be pinned back to its end.
    state.note = ""; state.busy = false; state.messages = [{ role: "you", text: "first" }, { role: "agent", text: long(60) }, { role: "you", text: "second" }, { role: "agent", text: long(60) }];
    await page.setViewportSize({ width: 360, height: 520 });
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg:not(.wait)").length === 4); await settle();
    const k = await at();
    await page.focus("#chat-input"); await page.setViewportSize({ width: 360, height: 300 }); await settle(); await toEnd(); await settle();
    assert((await page.$eval("#chat-log", e => e.scrollHeight - e.scrollTop - e.clientHeight)) < 4, "the log is at its end with the keyboard open");
    await page.$eval("[data-act=chattop]", b => { document.activeElement.blur(); b.click(); });
    await page.setViewportSize({ width: 360, height: 520 }); await settle();
    same((await at()).y, k.tops[3], "with the keyboard closing as Top is pressed (a real viewport resize), Top goes to the top of the last message");
    // a poll that redraws the log while Top is still scrolling must not pin it to the end either
    await page.setViewportSize({ width: 360, height: 520 }); await toEnd(); await settle();
    state.busy = true; state.busy_for = 5;
    await page.$eval("[data-act=chattop]", b => { b.click(); chatLoad(); });
    await page.waitForFunction(() => /Working on it \(5 seconds\)/.test(document.querySelector("#chat-log .wait")?.textContent || "")); await settle();
    same((await at()).y, k.tops[3], "a poll redraw drawn while Top is scrolling does not pin the log to its end");
    // once the scroll has ended the hold is gone: a redraw at the end follows it again
    await toEnd(); await settle();
    state.busy_for = 6; await page.evaluate(() => chatLoad());
    await page.waitForFunction(() => /Working on it \(6 seconds\)/.test(document.querySelector("#chat-log .wait").textContent)); await settle();
    assert((await page.$eval("#chat-log", e => e.scrollHeight - e.scrollTop - e.clientHeight)) < 4, "after Top's scroll has ended, a reader at the end is carried along by a redraw again");
    // two quick presses of Top: the second takes over the hold, and the scroll's end still lifts it
    await page.setViewportSize({ width: 360, height: 520 }); await toEnd(); await settle();
    await page.click("[data-act=chattop]"); await page.waitForTimeout(100); await page.click("[data-act=chattop]"); await settle();
    assert((await page.$eval("#chat-log", e => e.scrollHeight - e.scrollTop - e.clientHeight)) > 100, "two quick presses of Top leave the end");
    await toEnd(); await settle();
    state.busy_for = 7; await page.evaluate(() => chatLoad());
    await page.waitForFunction(() => /Working on it \(7 seconds\)/.test(document.querySelector("#chat-log .wait").textContent)); await settle();
    assert((await page.$eval("#chat-log", e => e.scrollHeight - e.scrollTop - e.clientHeight)) < 4, "after two quick presses and the scroll's end, a redraw at the end follows it again");
    same(errors, [], "no page errors");
  },

  // The chat log carries a reader to the end only when within 80px of it or just after sending; a failed send carries no one.
  async chat_follow(b) {
    const { page, errors } = await open(b, { viewport: { width: 360, height: 520 }, hasTouch: true });
    const long = n => Array.from({ length: n }, (_, i) => `row ${i} of an answer`).join("\n");
    const state = { messages: [{ role: "you", text: "first" }, { role: "agent", text: long(60) }], busy: false, busy_for: 0, live: false, elsewhere: false, note: "", failSend: false };
    await page.route("**/api/chat/**", r => {
      if (r.request().url().includes("/send")) {
        if (state.failSend) return r.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ error: "no agent" }) });
        state.messages.push({ role: "you", text: "sent" });
      }
      return r.fulfill({ contentType: "application/json", body: JSON.stringify(state) });
    });
    await task(page, "W9");
    await page.click("#tabs [data-act=chat]"); await page.waitForSelector("#chat[open]");
    const count = n => page.waitForFunction(k => document.querySelectorAll("#chat-log .msg").length === k, n);
    await count(2); await page.waitForTimeout(700);
    const from_end = () => page.$eval("#chat-log", e => Math.round(e.scrollHeight - e.scrollTop - e.clientHeight));
    const scroll_to = async gap => { await page.$eval("#chat-log", (e, g) => { e.scrollTo(0, e.scrollHeight - e.clientHeight - g); }, gap); await page.waitForTimeout(400); };
    // an agent message lands; the quiet poll (4s) draws it
    const lands = async text => { state.messages.push({ role: "agent", text }); await count(state.messages.length); await page.waitForTimeout(500); };
    assert((await from_end()) < 4, "a chat opens at its end");
    // the steps below mean nothing unless the log really scrolls: with no font installed `68ch` is 0px, the messages have no width and the log never overflows
    const room = await page.$eval("#chat-log", e => e.scrollHeight - e.clientHeight);
    assert(room > 600, `the log overflows enough for the 50, 120 and 300px steps to be real (${room}px of room)`);
    await scroll_to(50); let was = await page.$eval("#chat-log", e => Math.round(e.scrollTop));
    await lands("lands near the end");
    assert((await from_end()) < 4, `a reader 50px from the end is carried to a new message (${await from_end()} from the end)`);
    await scroll_to(120); was = await page.$eval("#chat-log", e => Math.round(e.scrollTop));
    await lands("lands while reading up");
    same(await page.$eval("#chat-log", e => Math.round(e.scrollTop)), was, "a reader 120px from the end stays put when an answer lands");
    // sending carries a scrolled-up reader to their own question
    await scroll_to(300);
    await page.fill("#chat-input", "hello"); await page.click("#chat-send"); await count(state.messages.length); await page.waitForTimeout(500);
    assert((await from_end()) < 4, `a reader scrolled up who sends is carried to the end (${await from_end()} from the end)`);
    // a send that fails carries no one, now or on the next unrelated redraw
    await scroll_to(300); was = await page.$eval("#chat-log", e => Math.round(e.scrollTop));
    state.failSend = true;
    await page.fill("#chat-input", "again"); await page.click("#chat-send");
    await page.waitForTimeout(700);
    same(await page.$eval("#chat-log", e => Math.round(e.scrollTop)), was, "a failed send leaves the reader where they were");
    await lands("lands after a failed send");
    same(await page.$eval("#chat-log", e => Math.round(e.scrollTop)), was, "and so does the next redraw");
    same(errors.filter(e => !e.includes("status of 500")), [], "no page errors but the failed send's own");
  },

  // The node sheet: prev and next move, and stay exactly where they are.
  async node_sheet(b) {
    const { page, errors } = await open(b, PHONE);
    await task(page, "W1");
    await page.click(".row .main >> nth=0");
    await page.waitForSelector("#sheet.open");
    const box = async sel => JSON.stringify(await page.$eval(sel, e => { const r = e.getBoundingClientRect(); return [r.x, r.y, r.width, r.height].map(Math.round); }));
    const prev0 = await box("#sheet [data-act=prev]"), next0 = await box("#sheet [data-act=next]");
    for (let i = 0; i < 4; i++) {
      await page.click("#sheet [data-act=next]"); await page.waitForTimeout(120);
      same([await box("#sheet [data-act=prev]"), await box("#sheet [data-act=next]")], [prev0, next0], `step ${i}: Prev/Next stay put`);
    }
    await page.click("#sheet [data-act=close]");
    await page.waitForFunction(() => !document.querySelector("#sheet.open"), null, { timeout: 4000 })
      .catch(() => { throw new Error("close closes it"); });
    same(errors, [], "no page errors");
  },

  // Opening a node, stepping to the next and closing the sheet only move the route inside a task the page
  // already holds whole: none of them reads the task again, and each draws at once.
  async node_open_reads(b) {
    const { page, errors } = await open(b, PHONE);
    await task(page, "W1");
    await page.waitForTimeout(1500);
    const reqs = [];
    page.on("request", r => { const u = new URL(r.url()).pathname; if (u.startsWith("/api/") && u !== "/api/events") reqs.push(u); });
    await page.click(".row .main >> nth=0");
    await page.waitForSelector("#sheet.open");
    await page.click("#sheet [data-act=next]");
    await page.waitForTimeout(300);
    await page.click("#sheet [data-act=close]");
    await page.waitForFunction(() => !document.querySelector("#sheet.open"), null, { timeout: 4000 });
    await page.waitForTimeout(500);
    assert(!reqs.some(u => u.startsWith("/api/task/")), "opening, stepping and closing a node read the task again: " + JSON.stringify(reqs));
    same(errors, [], "no page errors");
  },

  // Folding and unfolding a branch, by its button and by Left and Right, changes only what is drawn: the page already
  // holds the whole task, so none of them reads anything, and the rows change at once.
  async fold_reads(b) {
    const { page, errors } = await open(b, PHONE);
    await task(page, "W9");
    await page.waitForTimeout(1500);
    const reqs = [];
    page.on("request", r => { const u = new URL(r.url()).pathname; if (u.startsWith("/api/") && u !== "/api/events") reqs.push(u); });
    const id = await page.$eval("#view .row:has(.fold:not(.none)) .fold", e => e.dataset.id);
    const count = () => page.$$eval("#view .row", a => a.length);
    const before = await count();
    await page.click(`#view .fold[data-id="${id}"]`);
    await page.waitForFunction(n => document.querySelectorAll("#view .row").length < n, before, { timeout: 4000 });
    await page.click(`#view .fold[data-id="${id}"]`);
    await page.waitForFunction(n => document.querySelectorAll("#view .row").length === n, before, { timeout: 4000 });
    await page.focus(`#view .main[data-id="${id}"]`);
    await page.keyboard.press("ArrowLeft");
    await page.waitForFunction(n => document.querySelectorAll("#view .row").length < n, before, { timeout: 4000 });
    await page.keyboard.press("ArrowRight");
    await page.waitForFunction(n => document.querySelectorAll("#view .row").length === n, before, { timeout: 4000 });
    await page.waitForTimeout(500);
    same(reqs, [], "folding and unfolding read nothing");
    same(errors, [], "no page errors");
  },

  // A node with an open raise is settled by answering it: its card and its menu offer no Correct.
  async no_correct_on_raise(b) {
    const { page, errors } = await open(b, PHONE);
    await task(page, "W9");
    const id = await page.getAttribute(".row.hasraise .main", "data-id");
    await page.click(".row.hasraise .main");
    await page.waitForSelector("#sheet.open");
    assert(await page.locator("#sheet [data-act=answer]").count() === 1, "the raise is answered from the card");
    assert(await page.locator("#sheet [data-act=correct]").count() === 0, "a node with a raise offers no Correct");
    await page.keyboard.press("c");
    assert(await page.locator("dialog[open]").count() === 0, "the c shortcut opens no correction on it");
    await page.click("#sheet [data-act=close]");
    // The close draws at once from the task held, so there is no sheet left for Escape to close (it would leave the task).
    await page.waitForFunction(() => !document.querySelector("#sheet.open"));
    const desk = await open(b, DESKTOP);
    await task(desk.page, "W9");
    const menu = async sel => {
      // Scrolled to first: the menu closes on a scroll event, which arrives after the click's own scroll-into-view.
      const main = desk.page.locator(sel + " .main[data-act=node]").first();
      await main.scrollIntoViewIfNeeded();
      await desk.page.waitForTimeout(200);
      await main.click({ button: "right" });
      await desk.page.waitForSelector("#ctx:not([hidden]) button");
      const n = await desk.page.locator("#ctx [data-act=correct]").count();
      await desk.page.keyboard.press("Escape");
      return n;
    };
    assert(await menu(".row.hasraise") === 0, "its menu offers no Correct either");
    assert(await menu(".row:not(.hasraise)") === 1, "a node without a raise keeps Correct");
    // Answering the raise gives Correct back (last: it removes the raise the checks above need).
    await page.click(".row.hasraise .main");
    await page.waitForSelector("#sheet.open");
    await page.click("#sheet [data-act=answer]"); await dialog(page);
    await page.fill("dialog textarea", "Spinning disks. Test on one.");
    await page.click("dialog button[value=ok]");
    await page.waitForFunction(() => !document.querySelector(".row.hasraise"));
    if (!(await page.$("#sheet.open"))) {
      await page.click(".row .main[data-act=node][data-id=" + JSON.stringify(id) + "]");
      await page.waitForSelector("#sheet.open");
    }
    assert(await page.locator("#sheet [data-act=correct]").count() === 1, "once the raise is answered the card offers Correct again");
    same(desk.errors, [], "no page errors on desktop");
    same(errors, [], "no page errors");
  },

  // Answer a raise: the log gets the same entry the terminal writes.
  async answer(b) {
    const { page, errors } = await open(b, PHONE);
    await task(page, "W9");
    await page.click(".row.hasraise .main");
    await page.waitForSelector("#sheet.open");
    await page.click("#sheet [data-act=answer]"); await dialog(page);
    await page.fill("dialog textarea", "Spinning disks. Test on one.");
    await page.click("dialog button[value=ok]");
    await page.waitForFunction(() => !document.querySelector(".row.hasraise"));
    same(errors, [], "no page errors");
  },

  // The page a raise names ("Answer with:") replaces the answer dialog: a tap on the raise node opens it in full, it records the
  // answer itself (a sandboxed frame, yet its POST to /artefact-state reaches the server), and the task shows the raise closed.
  // Nothing else the page sends does.
  async answer_page(b) {
    const { page, errors } = await open(b, PHONE);
    await task(page, "W9");
    assert(/answer page/.test(await page.textContent(".row.hasraise .chips")), "the raise node is marked as having a page");
    await page.click(".row.hasraise .main");
    await page.waitForSelector("iframe.artview");
    assert(/#\/a\/W9\/c0ffee-choose\.html$/.test(page.url()), "a tap opens the page in full: " + page.url());
    assert(await page.locator("dialog[open]").count() === 0, "and no dialog");
    const frame = page.frames().find(f => f.url().includes("/artefacts/c0ffee-choose.html"));
    assert(frame, "the named page is the frame");
    same(await frame.evaluate(() => fetch("/api/work/start", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })
      .then(r => "reached " + r.status, () => "blocked")), "blocked", "the page still cannot reach the API");
    if (process.env.DFS_SHOT) await page.screenshot({ path: process.env.DFS_SHOT });   // for a node's screenshot
    await page.evaluate(() => postMessage({ dfs: "answered" }, "*"));
    await page.waitForTimeout(200);
    assert(await page.locator("iframe.artview").count() === 1, "a message from another window does not leave the page");
    assert(await page.locator("[data-act=card]").count() === 1, "the node's own text is a tap away");
    await page.frameLocator("iframe.artview").locator("#send").click();
    await page.waitForFunction(() => /#\/t\/W9$/.test(location.hash), null, { timeout: 5000 });
    await page.waitForFunction(() => !document.querySelector(".row.hasraise"), null, { timeout: 5000 });
    same(errors, [], "no page errors");
  },

  // The page a node's Hypothesis names rules on the node itself, from beside the refute/confirm form.
  async rule_page(b) {
    const { page, errors } = await open(b, PHONE);
    await task(page, "W9");
    await page.click("[data-id='W9.2'].main");
    await page.waitForSelector("#sheet.open");
    await page.click("#sheet [data-act=correct]"); await dialog(page);
    assert(await page.locator("dialog #answerpage").count() === 1, "the node's page opens beside the form");
    await page.frameLocator("dialog #answerpage").locator("#refute").click();
    await page.waitForFunction(() => !document.querySelector("dialog[open]"), null, { timeout: 5000 });
    await page.waitForFunction(() => /overruled by you/.test(document.body.textContent), null, { timeout: 5000 });
    same(errors, [], "no page errors");
  },

  // Correct: the form says what will happen before it is sent, then writes the one correction.
  async correct(b) {
    const { page, errors } = await open(b, PHONE);
    await task(page, "W9");
    await page.click("[data-id='W9.2'].main");
    await page.waitForSelector("#sheet.open");
    await page.click("#sheet [data-act=correct]"); await dialog(page);
    const help = await page.textContent("#correcthelp");
    assert(/reads as refuted/.test(help) && /Nothing is cut for you/.test(help) && /keeps, reworks or cuts/.test(help), "the form says what will happen before it is sent");
    assert(await page.locator("dialog input[name=verdict], dialog #parkbox").count() === 0, "there is no Confirm, Refute or park choice");
    await page.fill("dialog textarea", "WAL is wrong on this disk.");
    await page.click("dialog button[value=ok]");
    await page.waitForFunction(() => /overruled by you/.test(document.body.textContent));
    same(errors, [], "no page errors");
  },

  // A picture attached to a correction: the Attach button uploads it, its reference goes in the text, and the
  // correction draws it under the node once written.
  async attach(b) {
    const { page, errors } = await open(b, PHONE);
    const png = await page.screenshot({ clip: { x: 0, y: 0, width: 120, height: 80 } });
    await task(page, "W9");
    await page.click("[data-id='W9.2'].main");
    await page.waitForSelector("#sheet.open");
    await page.click("#sheet [data-act=correct]"); await dialog(page);
    await page.fill("dialog textarea", "Look at this:");
    assert(await page.isVisible("dialog .attach button"), "the box has an Attach button");
    await page.setInputFiles("dialog .attach input[type=file]", { name: "the bar.png", mimeType: "image/png", buffer: png });
    await page.waitForFunction(() => /!\[the bar\.png\]\(\.dfs\/artefacts\/[0-9a-f-]+\.png\)$/.test(document.querySelector("dialog textarea").value));
    assert((await page.inputValue("dialog textarea")).startsWith("Look at this: ![the bar.png]("), "the reference follows the text, a space between");
    // a picture pasted, and one dropped, into the box are attached the same way
    for (const kind of ["paste", "drop"]) {
      const before = (await page.inputValue("dialog textarea")).match(/\]\(\.dfs\/artefacts\//g).length;
      await page.evaluate(([kind, b64]) => {
        const dt = new DataTransfer();
        dt.items.add(new File([Uint8Array.from(atob(b64), c => c.charCodeAt(0))], "image.png", { type: "image/png" }));
        const init = { bubbles: true, cancelable: true };
        const box = document.querySelector("dialog textarea");
        box.dispatchEvent(kind === "paste" ? new ClipboardEvent("paste", { ...init, clipboardData: dt }) : new DragEvent("drop", { ...init, dataTransfer: dt }));
      }, [kind, png.toString("base64")]);
      await page.waitForFunction(n => document.querySelector("dialog textarea").value.match(/\]\(\.dfs\/artefacts\//g).length > n, before);
    }
    assert(/!\[pasted-[\d-]+\.png\]\(\.dfs\/artefacts\/[0-9a-f-]+\.png\)/.test(await page.inputValue("dialog textarea")), "a pasted picture is named for when it was pasted");
    // a plain link to a page the task has keeps the author's words
    await page.fill("dialog textarea", (await page.inputValue("dialog textarea")) + " And [my notes](.dfs/artefacts/7f3a9c1e-fsync.html).");
    if (process.env.DFS_SHOT) await page.screenshot({ path: process.env.DFS_SHOT });
    await page.click("dialog button[value=ok]");
    await page.waitForFunction(() => /overruled by you/.test(document.body.textContent));
    assert(await page.locator("a.art", { hasText: /^my notes$/ }).count() > 0, "a link to a page is drawn with the author's words");
    await page.waitForFunction(() => [...document.querySelectorAll("img[src^='artefacts/']")].some(i => i.complete && i.naturalWidth > 0));
    if (process.env.DFS_SHOT) {
      await page.evaluate(() => { document.querySelector("#sheet [data-act=close]")?.click(); document.querySelector("img[src^='artefacts/']").scrollIntoView({ block: "center" }); });
      await page.waitForTimeout(300);
      await page.screenshot({ path: process.env.DFS_SHOT.replace(/\.png$/, "-drawn.png") });
    }
    same(errors, [], "no page errors");
  },

  // The answer template's own form answers a raise with the option chosen and the author's words.
  async template_answer(b) {
    const { page, errors } = await open(b, PHONE);
    await task(page, "W9");
    await page.click(".row.hasraise .main");
    await page.waitForSelector("iframe.artview");
    const f = page.frameLocator("iframe.artview");
    await f.locator("#dfs-answerbox").waitFor({ state: "visible" });
    assert(await f.locator("#dfs-rulebox").isHidden(), "no node waits on this page, so no Confirm or Refute");
    await f.locator("#dfs-send").click();
    assert(/Choose an option/.test(await f.locator("#dfs-answer-status").textContent()), "an empty answer is not sent");
    assert(await page.locator("iframe.artview").count() === 1, "and nothing was recorded");
    await f.locator("label.opt", { hasText: "The second option" }).click();
    await f.locator("#dfs-note").fill("Test on one.");
    await f.locator("#dfs-send").click();
    await page.waitForFunction(() => /#\/t\/W9$/.test(location.hash), null, { timeout: 5000 });
    await page.waitForFunction(() => !document.querySelector(".row.hasraise"), null, { timeout: 5000 });
    same(errors, [], "no page errors");
  },

  // Behind a proxy that wants basic auth (DFS_UI_AUTH, URL_ is the proxy's): the frame is cross-site to the browser and
  // sends no credentials, yet the answer form must still load its state, show the send button and record the answer.
  async proxied_answer(b) {
    const { page, errors } = await open(b, PHONE);
    await task(page, "W9");
    await page.click(".row.hasraise .main");
    await page.waitForSelector("iframe.artview");
    const f = page.frameLocator("iframe.artview");
    await f.locator("#dfs-answerbox").waitFor({ state: "visible", timeout: 5000 });
    await f.locator("label.opt", { hasText: "The second option" }).click();
    await f.locator("#dfs-note").fill("Test on one.");
    await f.locator("#dfs-send").click();
    await page.waitForFunction(() => /#\/t\/W9$/.test(location.hash), null, { timeout: 5000 });
    await page.waitForFunction(() => !document.querySelector(".row.hasraise"), null, { timeout: 5000 });
    same(errors, [], "no page errors");
  },

  // The answer form's buttons are on screen with the frame unscrolled, however long the page above the form is, at phone and desktop width.
  async send_in_view(b) {
    for (const [name, size] of [["phone", PHONE], ["desktop", DESKTOP]]) {
      const { ctx, page, errors } = await open(b, size);
      await task(page, "W9");
      await page.click(".row.hasraise .main");
      await page.waitForSelector("iframe.artview");
      const f = page.frameLocator("iframe.artview");
      await f.locator("#dfs-send").waitFor({ state: "visible", timeout: 5000 });
      const frame = page.frames().find(x => x.url().includes("/artefacts/c0ffee-ans.html"));
      const at = await frame.evaluate(() => { const r = document.getElementById("dfs-send").getBoundingClientRect();
        return { scrolled: scrollY, top: r.top, bottom: r.bottom, left: r.left, right: r.right, h: innerHeight, w: innerWidth, tall: document.documentElement.scrollHeight }; });
      assert(at.tall > at.h * 2, `${name}: the page above the form is long (${at.tall} in ${at.h})`);
      assert(at.scrolled === 0, `${name}: the frame is not scrolled`);
      assert(at.top >= 0 && at.bottom <= at.h && at.left >= 0 && at.right <= at.w, `${name}: the send button is inside the frame: ${JSON.stringify(at)}`);
      const hit = await frame.evaluate(() => { const r = document.getElementById("dfs-send").getBoundingClientRect(); const e = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return e && e.id; });
      assert(hit === "dfs-send", `${name}: nothing covers the send button (${hit})`);
      if (process.env.DFS_SHOT) await page.screenshot({ path: process.env.DFS_SHOT.replace(/(\.png)?$/, `-${name}.png`) });
      same(errors, [], `${name}: no page errors`);
      await ctx.close();
    }
  },

  // A lookup the proxy cannot serve says why on the page, not only that the server did not answer.
  async proxied_failed(b) {
    const { page } = await open(b, PHONE);
    await task(page, "W9");
    await page.click(".row.hasraise .main");
    await page.waitForSelector("iframe.artview");
    const f = page.frameLocator("iframe.artview");
    const frame = page.frames().find(x => x.url().includes("/artefacts/c0ffee-ans.html"));
    await frame.waitForFunction(() => /502/.test(document.getElementById("dfs-where").textContent), null, { timeout: 5000 });
    assert(await f.locator("#dfs-answerbox").isHidden(), "there is nothing to send while the state could not be read");
  },

  // The assumption template's own Correct button waits for a directive, then records the correction.
  async correct_page(b) {
    const { page, errors } = await open(b, PHONE);
    await task(page, "W9");
    await page.click("[data-id='W9.9'].main");
    await page.waitForSelector("#sheet.open");
    await page.click("#sheet [data-act=correct]"); await dialog(page);
    const f = page.frameLocator("dialog #answerpage");
    await f.locator("#dfs-rulebox").waitFor({ state: "visible" });
    assert(await f.locator("#dfs-confirm, #dfs-refute, #dfs-parkbox").count() === 0, "the page offers no Confirm, Refute or park box");
    await f.locator("#dfs-correct").click();
    assert(/what the work should do/i.test(await f.locator("#dfs-rule-status").textContent()), "Correct is held until a directive is given");
    assert(await page.locator("dialog[open]").count() === 1, "and nothing was recorded");
    await f.locator("#dfs-note").fill("Spinning disks are fine; keep it.");
    await f.locator("#dfs-correct").click();
    await page.waitForFunction(() => !document.querySelector("dialog[open]"), null, { timeout: 5000 });
    same(errors, [], "no page errors");
  },

  // A keyboard leaves a short screen: the action buttons of a form are still on it, unscrolled.
  async keyboard(b) {
    const { page, errors } = await open(b, PHONE);
    await page.setViewportSize({ width: 390, height: 330 });        // what is left above the keys
    await task(page, "W9");
    await page.click("[data-id='W9.2'].main"); await page.waitForSelector("#sheet.open");
    await page.click("#sheet [data-act=correct]"); await dialog(page);
    for (const sel of ["dialog button[value=ok]", "dialog button[value=cancel]"]) {
      const r = await page.$eval(sel, e => { const b = e.getBoundingClientRect(); return { top: b.top, bottom: b.bottom }; });
      assert(r.top >= 0 && r.bottom <= 330, `${sel} is in view above the keys (${Math.round(r.top)}..${Math.round(r.bottom)} of 330)`);
    }
    await page.fill("dialog textarea", "WAL is wrong on this disk.");
    await page.click("dialog button[value=ok]");
    await page.waitForFunction(() => /overruled by you/.test(document.body.textContent));
    same(errors, [], "no page errors");
  },

  // The Claude account, from the project's dialog: the link claude gives, a code it refuses in its own words,
  // then one it takes, and who is signed in now (the server runs test_login's stub of `claude auth`).
  async account(b) {
    const { page, errors } = await open(b, PHONE);
    await page.click("[data-act=rename]"); await dialog(page);
    await page.click("[data-act=account]");
    await page.waitForSelector("#acct-start");
    assert(/Not signed in/.test(await page.textContent("#acct-who")), "it says nobody is signed in");
    await page.click("#acct-start");
    await page.waitForSelector("#acct-link");
    assert(/\/oauth\/authorize\?/.test(await page.getAttribute("#acct-link", "href")), "the link is claude's own");
    if (process.env.DFS_UI_SHOTS) await page.screenshot({ path: path.join(process.env.DFS_UI_SHOTS, "account.png") });
    await page.fill("#acct-code", "made#up"); await page.click("#acct-send");
    await page.waitForSelector("#acct-error");
    assert(/Login failed/.test(await page.textContent("#acct-error")), "claude's refusal is shown");
    await page.click("#acct-start");
    await page.waitForSelector("#acct-code");
    await page.fill("#acct-code", "good#code"); await page.press("#acct-code", "Enter");
    await page.waitForFunction(() => /Signed in as a@example.com, max plan/.test(document.querySelector("#acct-who")?.textContent || ""));
    assert(await page.$("dialog[open]"), "the dialog stays open on what it did");
    same(errors, [], "no page errors");
  },

  // A name longer than the field wraps, so a phone's text never scrolls sideways away from the caret; Enter
  // saves it and a pasted line break is a space.
  async namefield(b) {
    const { page, errors } = await open(b, PHONE);
    await task(page, "W3");
    await page.click("[data-act=edittask]"); await dialog(page);
    const long = "A very long task name that runs well past the right edge of a phone field and keeps on going";
    await page.fill("#en", long);
    await page.focus("#en"); await page.keyboard.press("End");
    const m = await page.$eval("#en", e => ({ tag: e.tagName, sw: e.scrollWidth, cw: e.clientWidth, h: e.getBoundingClientRect().height, lh: parseFloat(getComputedStyle(e).lineHeight), top: e.scrollTop }));
    assert(m.tag === "TEXTAREA" && m.sw <= m.cw, `the name wraps instead of scrolling sideways (${JSON.stringify(m)})`);
    const drawn = await page.$eval("#en", e => { const c = document.createElement("canvas").getContext("2d"); c.font = getComputedStyle(e).font; return c.measureText(e.value).width > e.clientWidth; });
    assert(!drawn || m.h > m.lh * 1.5, `the field grows to show the whole name (${JSON.stringify(m)})`);   // a box with no fonts draws no width to wrap
    assert(m.top === 0, `the field itself does not scroll (${m.top})`);
    if (process.env.DFS_UI_SHOTS) await page.screenshot({ path: path.join(process.env.DFS_UI_SHOTS, "namefield.png") });
    await page.fill("#en", "Stop cache\nstampedes");
    await page.keyboard.press("Enter");
    await page.waitForFunction(() => !document.querySelector("dialog[open]"));
    await page.waitForFunction(() => /Stop cache stampedes/.test(document.body.textContent));
    same(errors, [], "no page errors");
  },

  // Delete a node from its sheet, then the whole task: each asks first, and the task leaves the list.
  async delete(b) {
    const { page, errors } = await open(b, PHONE);
    await task(page, "W3");
    await page.click("[data-act=add]"); await dialog(page);
    await page.fill("#t", "Throwaway step");
    await page.click("dialog button[value=ok]");
    await page.waitForFunction(() => /Throwaway step/.test(document.body.textContent));
    await page.click(".main:has-text('Throwaway step')"); await page.waitForSelector("#sheet.open");
    await page.click("#sheet [data-act=deletenode]"); await dialog(page);
    await page.click("dialog button[value=cancel]");
    await page.waitForFunction(() => !document.querySelector("dialog[open]"));
    assert(/Throwaway step/.test(await page.textContent("body")), "cancelling keeps the node");
    await page.click("#sheet [data-act=deletenode]"); await dialog(page);
    await page.click("dialog button[value=ok]");
    await page.waitForFunction(() => !document.querySelector("dialog[open]") && !/Throwaway step/.test(document.body.textContent));
    await page.click("[data-act=deletetask]"); await dialog(page);
    assert(/Delete W3\?/.test(await page.textContent("dialog")), "the dialog names the task");
    if (process.env.DFS_UI_SHOTS) await page.screenshot({ path: path.join(process.env.DFS_UI_SHOTS, "delete.png") });
    await page.click("dialog button[value=ok]");
    await page.waitForSelector(".item[data-id=W2]");
    assert(!(await page.$(".item[data-id=W3]")), "W3 has left the list");
    same(errors, [], "no page errors");
  },

  // Archive a finished task from the list: only a done, reviewed and pushed task has the button, on the left of its row.
  async archive(b) {
    const { page, errors } = await open(b, PHONE);
    await page.waitForSelector(".item[data-id=W4]");
    same(await page.$$eval("[data-act=archive]", els => els.map(e => e.dataset.id)), ["W2", "W4"], "only the finished, reviewed, pushed tasks offer it");
    const at = await page.$eval("[data-act=archive][data-id=W4]", e => [e.getBoundingClientRect().right, e.nextElementSibling.querySelector(".goal").getBoundingClientRect().left]);
    assert(at[0] <= at[1] + 1, "the button sits in the left column of its row");
    if (process.env.DFS_UI_SHOTS) await page.screenshot({ path: path.join(process.env.DFS_UI_SHOTS, "archive.png") });
    await page.click("[data-act=archive][data-id=W4]"); await dialog(page);
    assert(/Archive W4\?/.test(await page.textContent("dialog")), "the dialog names the task");
    await page.click("dialog button[value=cancel]");
    await page.waitForFunction(() => !document.querySelector("dialog[open]"));
    assert(await page.$(".item[data-id=W4]"), "cancelling keeps the task");
    await page.click("[data-act=archive][data-id=W4]"); await dialog(page);
    await page.click("dialog button[value=ok]");
    await page.waitForFunction(() => !document.querySelector(".item[data-id=W4]"));
    same(await page.$$eval("[data-act=archive]", els => els.map(e => e.dataset.id)), ["W2"], "the other finished task keeps its button");
    same(errors, [], "no page errors");
  },

  // Show archived: the button draws the archived task after the live ones and is kept across a reload; the archived task
  // opens read-only, and its right-click menu offers only Open; a live task's menu keeps its write actions.
  async archivedview(b) {
    const { page, errors } = await open(b, DESKTOP);
    const menu = async () => {
      await page.click(".row .main[data-act=node]", { button: "right" });
      await page.waitForSelector("#ctx:not([hidden]) button");
      const acts = await page.$$eval("#ctx button", els => els.map(e => e.dataset.act));
      await page.keyboard.press("Escape");
      return acts;
    };
    assert(!(await page.$(".item[data-id=W4]")), "an archived task is not listed until the option is on");
    await page.click("[data-act=archived]");
    await page.waitForSelector(".item[data-id=W4]");
    await page.reload(); await page.waitForSelector(".item[data-id=W4]");
    await task(page, "W4");
    await page.waitForSelector(".archived-note");
    same(await page.$$("[data-act=accept], [data-act=edittask], [data-act=deletetask]"), [], "an archived task offers no write control");
    same(await menu(), ["node"], "an archived task's node menu offers only Open");
    await page.goto(URL_); await page.waitForSelector(".item[data-id=W3]");
    await task(page, "W3");
    const live = await menu();
    for (const a of ["node", "correct", "add", "deletenode"]) assert(live.includes(a), "a live task's node menu keeps " + a);
    await page.goto(URL_); await page.waitForSelector(".item[data-id=W3]");
    await page.click("[data-act=archived]");
    await page.waitForFunction(() => !document.querySelector(".item[data-id=W4]"));
    same(errors, [], "no page errors");
  },

  // A tap on the archive button while the list moves under the finger (a redraw gave a row above another height)
  // is still the archive button's: its click is aimed at release, where a row now lies, and must not open that row.
  async archive_moved(b) {
    const { page, errors } = await open(b, PHONE);
    await page.waitForSelector("[data-act=archive][data-id=W4]");
    const cdp = await page.context().newCDPSession(page);
    const box = await boxOf(page, "[data-act=archive][data-id=W4]");
    const at = { x: box.x + box.width / 2, y: box.y + box.height / 2 };
    await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [at] });
    await page.$eval(".item", el => { el.style.paddingBottom = "76px"; });      // the list moves down under the finger
    await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    await dialog(page);
    assert(/Archive W4\?/.test(await page.textContent("dialog")), "the pressed button's dialog opened, not the row under it");
    assert(!/#\/t\//.test(page.url()), "no task was opened");
    same(errors, [], "no page errors");
  },

  // Add a node under another.
  async add(b) {
    const { page, errors } = await open(b, PHONE);
    await task(page, "W3");
    await page.click("[data-act=add]"); await dialog(page);
    await page.fill("#t", "Cover the stampede with a test");
    await page.click("dialog button[value=ok]");
    await page.waitForFunction(() => /Cover the stampede with a test/.test(document.body.textContent));
    same(errors, [], "no page errors");
  },

  // Accept a finished tree.
  async accept(b) {
    const { page, errors } = await open(b, PHONE);
    await task(page, "W4");
    await page.click("[data-act=accept]"); await dialog(page);
    await page.click("dialog button[value=ok]");
    await page.waitForFunction(() => !document.querySelector("[data-act=accept]"));
    same(errors, [], "no page errors");
  },

  // The work, through the controls the page offers (a recording worker stands behind them).
  async work(b) {
    const { page, errors } = await open(b, PHONE);
    await openWork(page);
    await page.selectOption("#nextsel", "W2");
    await page.selectOption("#agentsel", "codex");
    // Every field is in the box: the budget and chains beside Next and Agent. Start work still asks, with nothing to fill in.
    await page.fill("#workbox #bud", "7");
    await page.fill("#workbox #par", "2");
    await page.evaluate(() => { document.activeElement.blur(); drawTasks(); });
    same(await page.$eval("#bud", el => el.value), "7", "a redraw of the list keeps what was typed in the box");
    // A push while a number is being typed leaves the field alone: the next digit goes after the last, not in front of it.
    await page.click("#bud"); await page.keyboard.press("Control+a"); await page.keyboard.type("1");
    await page.evaluate(() => render(false)); await page.waitForTimeout(150);
    await page.keyboard.type("2");
    same(await page.$eval("#bud", el => el.value), "12", "a push between two digits does not reorder them");
    // What the held box missed is drawn once focus leaves the field.
    await page.evaluate(() => { S.work.agent = "held-agent"; drawTasks(true); });
    assert(!/held-agent/.test(await page.textContent("#workbox")), "the box is held while a number is typed in it");
    await page.evaluate(() => document.activeElement.blur());
    await page.waitForFunction(() => /held-agent/.test(document.querySelector("#workbox")?.textContent || ""));
    same(await page.$eval("#bud", el => el.value), "12", "and the draw after it keeps the number");
    await page.evaluate(() => { S.work.agent = "codex"; drawTasks(); });
    await page.fill("#workbox #bud", "7");
    await page.evaluate(() => document.activeElement.blur());
    // Start work asks nothing more: the numbers in the box are used at once, and the box folds away.
    await page.evaluate(() => { workSeen({ on: true }); });
    same(await page.evaluate(() => S.workDraft), null, "a work running drops what was typed in the box");
    await page.evaluate(() => { S.workDraft = { budget: "7", parallel: "2" }; drawTasks(); });
    assert(/permission prompts/i.test(await page.textContent("#workhow")), "the box says what a work does");
    for (const id of ["#bud", "#par"]) {
      await page.focus(id); await page.keyboard.press("Enter");
      await page.waitForFunction(() => /Working/.test(document.querySelector("#workbox")?.textContent || ""));
      assert(!(await page.$("dialog[open]")), `Enter in ${id} starts the work with no dialog`);
      assert(!(await page.$("#workbox[open]")), "starting collapses the box");
      await page.click("#workbox summary"); await page.waitForSelector("[data-act=workstop]");
      await page.click("[data-act=workstop]");
      await page.waitForFunction(() => /Work is off/.test(document.querySelector("#workbox")?.textContent || ""));
      await page.click("#workbox summary"); await page.waitForSelector("#bud");
      await page.fill("#workbox #bud", "7"); await page.fill("#workbox #par", "2");
    }
    assert(!(await page.isChecked("#stoplim")), "a work does not stop at a usage limit unless told to");
    await page.check("#stoplim");
    await page.evaluate(() => { document.activeElement.blur(); drawTasks(); });
    assert(await page.isChecked("#stoplim"), "a redraw keeps the stop-at-a-limit box ticked");
    await page.click("[data-act=workstart]");
    await page.waitForFunction(() => /Working/.test(document.querySelector("#workbox")?.textContent || ""));
    assert(!(await page.$("dialog[open]")), "Start work opens no dialog");
    assert(!(await page.$("#workbox[open]")), "Start work collapses the box");
    assert(/7/.test(await page.textContent("#workbox")), "the budget shows");
    assert(/2 at a time/.test(await page.textContent("#workbox")), "the chains went with it");
    assert(/stops at a usage limit/.test(await page.textContent("#workbox")), "the work says it stops at a usage limit");
    await openWork(page);
    await page.click("[data-act=workstop]");
    await page.waitForFunction(() => /Work is off/.test(document.querySelector("#workbox")?.textContent || ""));
    assert(!(await page.$("#workbox[open]")), "Stop after this run collapses the box");
    assert(!/stopped/i.test(await page.textContent("#toast")), "Stop after this run shows no toast");
    same(errors, [], "no page errors");
  },

  // A running chain shows what it runs on as it recorded it, not the Agent field (the next chain's): kind of session, agent, model.
  async workchain(b) {
    const { page, errors } = await open(b, PHONE);
    // Set and read in one go, so a poll cannot put the real work back between the two.
    const shown = await page.evaluate(() => {
      workSeen({ on: true });
      S.work.on = true;
      S.work.agent = "codex";
      const draw = c => { S.work.chains = [Object.assign({ item: "W1", run: "2", cap: "5", progress: "run 2/5", live: true }, c)]; drawTasks(true); return document.querySelector("#workbox .chain")?.textContent || ""; };
      return [draw({ agent: "claude", kind: "work", model: "sonnet" }), draw({ agent: "codex", kind: "work", model: "" }), draw({ agent: "claude", kind: "", model: "" }),
              document.querySelector("#agentsel").value];
    });
    assert(/W1 run 2\/5.*work.*claude, sonnet/.test(shown[0]), "the chain says the kind of session, agent and model it runs on: " + shown[0]);
    assert(/codex, its own model/.test(shown[1]), "an agent told no model says it uses its own: " + shown[1]);
    assert(!/own model/.test(shown[2]) && /claude/.test(shown[2]), "a chain that has not begun a session names no model: " + shown[2]);
    same(shown[3], "codex", "the Agent field still shows the next chain's agent");
    if (process.env.W151_SHOT) { await openWork(page); await page.evaluate(() => { S.work.chains = [Object.assign({ item: "W1", run: "2", cap: "5", progress: "run 2/5", live: true, agent: "claude", kind: "work", model: "sonnet" })]; drawTasks(true); }); await page.screenshot({ path: process.env.W151_SHOT }); }
    same(errors, [], "no page errors");
  },

  // A task chooses its own plan and implement models on its screen; the empty option gives it the instance default again.
  async taskmodels(b) {
    const { page, errors } = await open(b, DESKTOP);
    await page.goto(URL_ + "#/t/W1"); await page.waitForSelector(".row");
    await page.waitForSelector(".taskmodels");
    assert(await page.locator("#model-task-W1-plan").count() === 1, "the task view has a Plan model drop-down");
    assert(/Instance default/.test(await page.locator("#model-task-W1-plan option").first().textContent()), "its empty option says it is the instance default");
    await page.click(".taskmodels summary");
    await page.selectOption("#model-task-W1-plan", "haiku");
    await page.waitForFunction(() => (S.work.task_models || {}).W1?.plan === "haiku");
    assert(await page.locator("#model-task-W1-plan").inputValue() === "haiku", "the task's choice stays shown after the redraw");
    await page.selectOption("#model-task-W1-plan", "");
    await page.waitForFunction(() => !(S.work.task_models || {}).W1);
    assert(await page.locator("#model-task-W1-plan").inputValue() === "", "clearing it shows the instance default again");
    // A name typed in the task's Other box is the task's own, not the instance's, and the drop-down then shows it.
    const before = await page.evaluate(() => JSON.stringify(S.work.models));
    await page.waitForTimeout(400);      // the redraw the last choice began lands first, or it would blank the box
    await page.click(".taskmodels summary");      // clearing the choice closed the details
    await page.selectOption("#model-task-W1-plan", { label: "Other (type a name)..." });
    await page.waitForSelector("#model-task-W1-plan-other"); await page.waitForTimeout(400);
    // Typing needs a browser that can insert text; set the value and send the change the Enter key sends.
    await page.evaluate(() => { const e = document.querySelector("#model-task-W1-plan-other"); e.value = "my-own-model"; e.dispatchEvent(new Event("change", { bubbles: true })); });
    await page.waitForFunction(() => (S.work.task_models || {}).W1?.plan === "my-own-model");
    same(await page.evaluate(() => JSON.stringify(S.work.models)), before, "a name typed on a task leaves the instance's models alone");
    await page.waitForFunction(() => document.querySelector("#model-task-W1-plan")?.value === "my-own-model", null, { timeout: 5000 }).catch(() => {});
    assert(await page.locator("#model-task-W1-plan").inputValue() === "my-own-model", "the task's own unlisted name is shown selected");
    await page.selectOption("#model-task-W1-plan", "");
    await page.waitForFunction(() => !(S.work.task_models || {}).W1);
    same(errors, [], "no page errors");
  },

  // The work box offers a Chat model beside Plan and Implement (the default of every chat that chose none); a task has none.
  async workchatmodel(b) {
    const { page, errors } = await open(b, DESKTOP);
    await openWork(page);
    assert(await page.locator("#model-chat").count() === 1, "the work box has a Chat model drop-down");
    same(await page.locator("label[for=model-chat]").textContent(), "Chat model", "its label");
    await page.selectOption("#model-chat", "haiku");
    await page.waitForFunction(() => S.work.models.chat === "haiku");
    assert(await page.locator("#model-chat").inputValue() === "haiku", "the choice stays shown after the redraw");
    assert(/Chats run on haiku/.test(await page.textContent("#toast")), "the toast says chats run on it from their next message");
    if (process.env.DFS_SHOT) await page.screenshot({ path: process.env.DFS_SHOT });
    await page.goto(URL_ + "#/t/W1"); await page.waitForSelector(".taskmodels");
    assert(await page.locator("#model-task-W1-chat").count() === 0, "a task has no chat model of its own");
    await page.goto(URL_); await openWork(page);
    await page.selectOption("#model-chat", "");
    await page.waitForFunction(() => S.work.models.chat === "");
    same(errors, [], "no page errors");
  },

  // The work's controls stay in reach on a list taller than the screen: the box sticks under the bar, the rows pass under it,
  // open it scrolls in itself, and a row focus brings back into view is not left under it.
  async workpin(b) {
    for (const [name, opts] of [["phone", { viewport: { width: 390, height: 600 }, hasTouch: true, isMobile: true }], ["desktop", { viewport: { width: 1280, height: 500 } }]]) {
    const ctx = await b.newContext(opts);
    const page = await ctx.newPage(); PAGES.push(page);
    const errors = []; page.on("pageerror", e => errors.push(String(e)));
    await page.goto(URL_); await page.waitForSelector("#workbox"); await pinned(page);
    assert(await page.evaluate(() => document.documentElement.scrollHeight > innerHeight + 200), "the task list is taller than the screen");
    const at = () => page.evaluate(() => {
      const bar = document.querySelector("#bar").getBoundingClientRect(), box = document.querySelector("#workbox").getBoundingClientRect();
      const s = document.querySelector("#workbox > summary").getBoundingClientRect(), x = s.left + s.width / 2, y = s.top + s.height / 2;
      return { bar: bar.bottom, top: box.top, bottom: box.bottom, h: innerHeight, mine: !!document.elementFromPoint(x, y)?.closest("#workbox"),
        under: [...document.querySelectorAll(".item")].some(r => { const q = r.getBoundingClientRect(); return q.top < box.bottom && q.bottom > box.top; }) };
    });
    await page.evaluate(() => scrollTo(0, document.documentElement.scrollHeight));
    await page.waitForTimeout(150);
    let p = await at();
    assert(Math.abs(p.top - p.bar) <= 2, `scrolled to the end, the Work box sits under the bar (box at ${p.top}, bar ends at ${p.bar})`);
    assert(p.under && p.mine, "rows pass under the box, which is drawn over them");
    // Reaching the pinned box from the keyboard leaves the list where it is: focus the summary, open it, Tab through its controls.
    const y0 = await page.evaluate(() => scrollY);
    await page.focus("#workbox > summary"); await page.waitForTimeout(100);
    assert(await page.evaluate(() => scrollY) === y0, `${name}: focusing the Work summary does not scroll the list`);
    await page.keyboard.press("Enter"); await page.waitForSelector("#nextsel"); await page.waitForTimeout(100);
    const y1 = await page.evaluate(() => scrollY);   // opening makes the page taller, and the end of it moves
    const stops = await page.evaluate(() => document.querySelectorAll("#workbox select, #workbox button").length);
    assert(stops >= 3, `${name}: the open box has controls to Tab through (${stops})`);
    for (let i = 0; i < stops; i++) {
      await page.keyboard.press("Tab"); await page.waitForTimeout(100);
      const f = await page.evaluate(() => ({ y: scrollY, in: !!document.activeElement.closest("#workbox") }));
      assert(f.in && f.y === y1, `${name}: Tab ${i + 1} stays in the box without scrolling the list (scrollY ${f.y}, was ${y1})`);
    }
    // A push from the server redraws the list; the control being Tabbed to in the box keeps focus through it.
    const was = await page.evaluate(() => document.activeElement.outerHTML.slice(0, 120));
    await page.evaluate(() => render(true)); await page.waitForTimeout(150);
    same(await page.evaluate(() => document.activeElement.closest("#workbox") ? document.activeElement.outerHTML.slice(0, 120) : "lost to " + document.activeElement.tagName), was, `${name}: a redraw leaves focus on the control in the Work box`);
    p = await at();
    assert(Math.abs(p.top - p.bar) <= 2 && p.bottom - p.top <= 0.6 * p.h, `open, it stays put and takes at most 60% of the screen (${p.bottom - p.top} of ${p.h})`);
    if (await page.$eval("#nextsel", e => e.value) !== "W2") await page.selectOption("#nextsel", "W2");   // picking the pinned one again takes the pin away, and the other width left W2 pinned
    await page.waitForFunction(() => /W2/.test(document.querySelector("#workbox .brief")?.textContent || ""));
    await page.click("#workbox summary");
    await page.waitForFunction(() => !document.querySelector("#workbox[open]"));
    // The first row, focused from the end of the list, comes into view below the box, not under it.
    const clear = await page.evaluate(() => {
      const r = document.querySelector(".item"); r.focus(); r.scrollIntoView({ block: "nearest" });
      return { row: r.getBoundingClientRect().top, box: document.querySelector("#workbox").getBoundingClientRect().bottom };
    });
    assert(clear.row >= clear.box - 0.5, `the first row comes into view at ${clear.row}, below the box ending at ${clear.box}`);
    // Dragging a row to reorder scrolls the list up when the pointer is held just under the box, not only above it.
    await page.click("[data-act=reorder]"); await page.waitForSelector(".moves");
    await page.evaluate(() => scrollTo(0, document.documentElement.scrollHeight)); await page.waitForTimeout(150);
    const drag = await page.evaluate(() => {
      const g = [...document.querySelectorAll("[data-grip]")].map(e => e.getBoundingClientRect()).filter(r => r.top > 250 && r.bottom < innerHeight - 130).pop();
      return { x: g.left + g.width / 2, y: g.top + g.height / 2, under: document.querySelector("#workbox").getBoundingClientRect().bottom + 8, at: scrollY };
    });
    await page.evaluate(() => document.addEventListener("pointerdown", e => { window.dragPointer = e.pointerId; }, { once: true, capture: true }));
    await page.mouse.move(drag.x, drag.y); await page.mouse.down(); await page.mouse.move(drag.x, drag.under, { steps: 4 });
    await page.waitForTimeout(400);
    const up = await page.evaluate(() => scrollY);
    // Cancel the drag rather than release it: the list has scrolled, so a release is a real drop, which writes the fixture's order
    // and makes the page redraw (replacing the focused control) a second later, in the middle of the Tab loops that follow.
    await page.evaluate(() => document.dispatchEvent(new PointerEvent("pointercancel", { pointerId: window.dragPointer, bubbles: true })));
    await page.mouse.up();
    assert(up < drag.at - 50, `${name}: held just under the Work box, a dragged row scrolls the list up (${drag.at} to ${up})`);
    // Still in reorder mode: a grip and a Move-out button lying just under the box come into view below it, focused as the pad
    // does (focus, then scrollIntoView) and as Shift+Tab does (the browser's own scroll to the control it lands on). Each is read
    // at once, before a poll can redraw the list.
    const found = () => { const e = document.activeElement, q = e.getBoundingClientRect();
      return { top: q.top, box: document.querySelector("#workbox").getBoundingClientRect().bottom, what: e.getAttribute("aria-label") || e.tagName }; };
    // scroll so control `i` of `sel` sits `dy` under the box's bottom edge (negative: partly under it), and focus it without scrolling
    const place = (sel, i, dy, andThen) => page.evaluate(([sel, i, dy, andThen]) => {
      const box = document.querySelector("#workbox").getBoundingClientRect().bottom, els = [...document.querySelectorAll(sel)].filter(e => e.getBoundingClientRect().height > 0);
      const el = els[Math.min(i, els.length - 1)]; scrollTo(0, scrollY + el.getBoundingClientRect().top - box - dy); el.focus({ preventScroll: true });
      if (andThen) { el.scrollIntoView({ block: "nearest", inline: "nearest" }); const q = el.getBoundingClientRect(); return { top: q.top, box, what: el.getAttribute("aria-label") }; }
    }, [sel, i, dy, andThen]);
    for (const sel of ["[data-grip]", "[data-move]"]) {
      await page.evaluate(() => scrollTo(0, document.documentElement.scrollHeight)); await page.waitForTimeout(100);
      const r = await place(sel, 2, -20, true);
      assert(r.top >= r.box - 0.5, `${name}: ${sel} focused by the pad (${r.what}) comes into view at ${r.top}, below the box ending at ${r.box}`);
    }
    // Shift+Tab up the reorder list from its last grip: every control it lands on is below the box, not under it.
    await page.evaluate(() => scrollTo(0, document.documentElement.scrollHeight)); await page.waitForTimeout(100);
    await page.evaluate(() => [...document.querySelectorAll("[data-grip]")].pop().focus());
    for (let i = 0; i < 12; i++) {
      await page.keyboard.press("Shift+Tab");
      const r = await page.evaluate(found);
      if (r.top < r.box - 0.5) assert(false, `${name}: Shift+Tab ${i + 1} up the reorder list lands on ${r.what} at ${r.top}, under the box ending at ${r.box}`);
    }
    same(errors, [], "no page errors");
    await ctx.close();
    }
    // With the box open on a short screen, the strip it leaves still has a y where a dragged row is held without scrolling the list.
    for (const [name, opts] of [["landscape phone", { viewport: { width: 844, height: 390 }, hasTouch: true, isMobile: true }], ["short desktop", { viewport: { width: 1280, height: 500 } }]]) {
      const ctx = await b.newContext(opts);
      const page = await ctx.newPage(); PAGES.push(page);
      await page.goto(URL_); await page.waitForSelector("#workbox"); await pinned(page);
      await page.click("#workbox summary"); await page.waitForSelector("#nextsel");
      await page.click("[data-act=reorder]"); await page.waitForSelector(".moves");
      const g = await page.evaluate(() => {   // scroll so a grip lies just under the box, and take hold of it there
        const box = document.querySelector("#workbox").getBoundingClientRect().bottom, el = document.querySelectorAll("[data-grip]")[3];
        scrollTo(0, scrollY + el.getBoundingClientRect().top - box - 6);
        const r = el.getBoundingClientRect();
        return { x: r.left + r.width / 2, y: r.top + r.height / 2, box, h: innerHeight };
      });
      await page.evaluate(() => document.addEventListener("pointerdown", e => { window.dragPointer = e.pointerId; }, { once: true, capture: true }));
      await page.mouse.move(g.x, g.y); await page.mouse.down();
      const still = [];
      for (let y = Math.ceil(g.box) + 4; y < g.h - 2; y += 6) {
        await page.mouse.move(g.x, y); const a = await page.evaluate(() => scrollY);
        await page.waitForTimeout(120);
        if (await page.evaluate(() => scrollY) === a) still.push(y);
      }
      await page.evaluate(() => document.dispatchEvent(new PointerEvent("pointercancel", { pointerId: window.dragPointer, bubbles: true })));
      await page.mouse.up();
      assert(still.length > 0, `${name}: with the Work box open (ending at ${Math.round(g.box)} of ${g.h}), some y under it holds a dragged row without scrolling the list`);
      await ctx.close();
    }
  },

  // The thumbs: what you press to move is in the bottom of the screen, Back always at the right, under the right thumb, what moves you on the left.
  async thumbs(b) {
    for (const [name, opts] of [["phone", PHONE], ["narrow", NARROW]]) {
      const { ctx, page, errors } = await open(b, opts);
      const H = () => page.evaluate(() => innerHeight), W = () => page.evaluate(() => innerWidth);
      const box = async sel => page.$eval(sel, e => { const r = e.getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height, b: r.bottom }; });
      const low = async (sel, what) => {
        const r = await box(sel), h = await H();
        assert(r.y > h * 0.7, `${name}: ${what} is in the lower third (y ${Math.round(r.y)} of ${h})`);
        assert(r.h >= 44, `${name}: ${what} is tap-sized (${Math.round(r.h)}px)`);
        assert(r.w >= 44 && r.x >= 0 && r.x + r.w <= await W(), `${name}: ${what} is at least 44px wide and inside the viewport (x ${Math.round(r.x)}, ${Math.round(r.w)}px wide)`);
        return r;
      };
      // a thin line along the bar's foot, on its buttons' lower edge, so the thumb sees where they end and the gesture handle begins
      const line = async (bar, btn, what) => {
        const r = await page.evaluate(([bar, btn]) => {
          const e = document.querySelector(bar), s = getComputedStyle(e, "::after");
          return { content: s.content, h: parseFloat(s.height), y: e.getBoundingClientRect().bottom - parseFloat(s.bottom), btn: document.querySelector(btn).getBoundingClientRect().bottom };
        }, [bar, btn]);
        assert(r.content !== "none" && r.h >= 1 && r.h <= 2 && Math.abs(r.y - r.btn) <= 1, `${name}: a thin line under ${what}, on its buttons' lower edge (${JSON.stringify(r)})`);
      };
      // the list: All, Reorder and Chats in the bar, no filter strip above the rows and no Assumptions tab
      await low("#tabs [data-act=all]", "All"); await low("#tabs [data-act=reorder]", "Reorder"); await low("#tabs [data-tab=chats]", "Chats tab");
      await line("#tabs", "#tabs [data-act=all]", "the bar");
      assert(!(await page.$(".filters")) && !(await page.$("[data-tab=assumptions]")), `${name}: the filters live in the bar and the Assumptions tab is gone`);
      assert(await page.$eval("#back", e => getComputedStyle(e).display === "none"), `${name}: no Back up in the header`);
      // a task: Chat and Flagged on the left, Back at the right
      await task(page, "W9");
      const back = await low("#tabs [data-act=up]", "Back");
      const chat = await low("#tabs [data-act=chat]", "Chat"), flagged = await low("#tabs [data-act=nextflag]", "Flagged");
      assert(chat.x < flagged.x && flagged.x < back.x, `${name}: Chat, then Flagged, then Back, left to right`);
      assert(back.x + back.w > (await W()) * 0.7, `${name}: Back is under the right thumb`);
      // a node: its bar replaces it, Prev and Next on the left, Back at the right
      await page.click("#tabs [data-act=nextflag]"); await page.waitForSelector("#sheet.open");
      const nb = await low("#sheet [data-act=close]", "node Back"), np = await low("#sheet [data-act=prev]", "Prev");
      const nn = await low("#sheet [data-act=next]", "Next"), nf = await low("#sheet [data-act=nextflag]", "node Flagged");
      await line("#sheet .sheet-nav", "#sheet [data-act=close]", "the node's bar");
      assert(np.x < nn.x && nn.x < nf.x && nf.x < nb.x, `${name}: Prev, Next, Flagged, Back, left to right`);
      assert(np.x < (await W()) / 3, `${name}: Prev is under the left thumb`);
      assert(nb.x + nb.w > (await W()) * 0.7, `${name}: Back is under the right thumb`);
      const where = async () => (await page.textContent("#sheet .where")).trim();
      const first = await where();
      await page.click("#sheet [data-act=next]"); await page.waitForFunction(w => document.querySelector("#sheet .where").textContent.trim() !== w, first);
      await page.click("#sheet [data-act=prev]"); await page.waitForFunction(w => document.querySelector("#sheet .where").textContent.trim() === w, first);
      // back, back: the node, then the task
      await page.click("#sheet [data-act=close]");
      await page.waitForFunction(() => !document.querySelector("#sheet.open") && document.querySelector("#tabs [data-act=up]"));
      await page.click("#tabs [data-act=up]"); await page.waitForSelector(".item");
      assert(await page.$("#tabs [data-act=all][aria-current=page]"), `${name}: the bar is back, All current`);
      // the chat: Back at the bottom
      await page.click("#tabs [data-tab=chats]"); await page.click("[data-act=chat][data-scope=project]"); await page.waitForSelector("#chat[open]");
      await low("#chat [data-act=chatclose]", "chat Back");
      await line("#chat .chat-nav", "#chat [data-act=chatclose]", "the chat's bar");
      await page.click("#chat [data-act=chatclose]"); await page.waitForFunction(() => !document.querySelector("#chat[open]"));
      same(errors, [], `${name}: no page errors`);
      await ctx.close();
    }
    // a wide screen keeps its Back in the header and its tabs at the top
    const { ctx, page, errors } = await open(b, DESKTOP);
    await task(page, "W9");
    assert(await page.$eval("#back", e => getComputedStyle(e).display !== "none"), "desktop: Back is in the header");
    assert((await page.$eval("#tabs", e => e.getBoundingClientRect().y)) < 60, "desktop: the tabs are at the top");
    assert(await page.$eval("#tabs", e => getComputedStyle(e, "::after").content === "none"), "desktop: no line under the tabs at the top");
    await ctx.close();
  },

  // Chat: a basic conversation about a task, then about the project.
  async chat(b) {
    const { page, errors } = await open(b, PHONE);
    await task(page, "W9");
    await page.click("#tabs [data-act=chat]");
    await page.waitForSelector("#chat[open]");
    // a new chat starts no agent: it is empty and offers Summarise, and stays empty until the author writes or taps it
    await page.waitForSelector("#chat [data-act=chatsummary]");
    await page.waitForTimeout(600);
    assert(!(await page.$("#chat-log .msg")), "opening a chat says nothing: no agent was started");
    // the author's first message starts it, with the task's framing shown first as the prompt
    await page.fill("#chat-input", "Where is the journal mode decided?");
    await page.click("#chat-send");
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg.agent").length >= 1, null, { timeout: 20000 });
    assert(/You are talking with the author about task W9/.test(await page.$eval("#chat-log .msg", m => m.classList.contains("prompt") ? m.textContent : "")), "the framing is shown first, as the prompt");
    same(await page.$$eval("#chat-log .msg.you", e => e.length), 1, "and what you said follows it, once");
    assert(!(await page.$("#chat [data-act=chatsummary]")), "a chat that has begun no longer offers Summarise");
    if (process.env.DFS_SHOT) {      // for a node's screenshot: the top of the log, where the prompt is
      const at = await page.$eval("#chat-log", l => { const y = l.scrollTop; l.scrollTop = 0; return y; });
      await page.screenshot({ path: process.env.DFS_SHOT });
      await page.$eval("#chat-log", (l, y) => { l.scrollTop = y; }, at);
    }
    assert(await page.$("#chat-log .msg.you"), "what you said is kept");
    assert(await page.$("#chat-log .msg.agent b"), "bold is bold");
    assert(await page.$("#chat-log .msg.agent code"), "code is code");
    assert(!(await page.$eval("#chat-send", e => e.disabled)), "and you can ask again");
    await page.fill("#chat-input", "and then?");
    await page.keyboard.press("Control+Enter");
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg.agent").length >= 2, null, { timeout: 20000 });
    await page.reload(); await page.waitForSelector(".row");          // the route is still W9
    await page.click("#tabs [data-act=chat]"); await page.waitForSelector("#chat[open]");
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg").length === 5, null, { timeout: 5000 });
    await page.click("#chat [data-act=chatend]"); await page.waitForFunction(() => !document.querySelector("#chat[open]"));    // archive the old chat; Chat + on the node starts the next
    await page.click("#tabs [data-act=chatnew]"); await page.waitForSelector("#chat[open]");
    await page.waitForSelector("#chat [data-act=chatsummary]");    // a new one is empty again
    assert(!(await page.$("#chat-log .msg")), "the new chat has said nothing");
    await page.click("#chat [data-act=chatsummary]");               // Summarise asks for the opening summary: the prompt, then the agent, and nobody has spoken
    await page.waitForFunction(() => { const m = document.querySelectorAll("#chat-log .msg"); return m.length === 2 && m[0].classList.contains("prompt") && m[1].classList.contains("agent") && !document.querySelector("#chat-log .msg.you"); }, null, { timeout: 20000 });
    await page.click("[data-act=chatclose]");
    await toList(page);
    await page.click("#tabs [data-tab=chats]"); await page.click("[data-act=chat][data-scope=project]"); await page.waitForSelector("#chat[open]");
    assert(/Chat · /.test(await page.textContent("#chat-title")), "the project has its own");
    same(errors, [], "no page errors");
  },

  // A new chat has no text of the page's own at its top: what shows first is the prompt the agent was opened with.
  async chatempty(b) {
    const { page, errors } = await open(b, PHONE);
    const state = { scope: "W9", messages: [], busy: true, busy_for: 1, live: false, elsewhere: false, note: "" };
    await page.route("**/api/chat/**", r => r.fulfill({ contentType: "application/json", body: JSON.stringify(state) }));
    await task(page, "W9");
    await page.click("#tabs [data-act=chat]"); await page.waitForSelector("#chat[open]");
    await page.waitForSelector("#chat-log .msg.wait");
    same(await page.$$eval("#chat-log > :not(.chat-newest)", e => e.map(x => x.className)), ["msg wait"], "before the prompt is recorded, only the wait is drawn");
    assert(!/Ask about|full permissions/.test(await page.textContent("#chat-log")), "the page's own paragraph is gone");
    state.messages = [{ role: "prompt", text: "You are talking with the author about task W9: read .dfs/ROADMAP.md." }];
    await page.waitForSelector("#chat-log .msg.prompt", { timeout: 10000 });
    same(await page.$$eval("#chat-log > :not(.chat-newest)", e => e.map(x => x.className)), ["msg prompt", "msg wait"], "the prompt is the chat's first message");
    same(await page.textContent("#chat-log .msg.prompt .who"), "Prompt", "labelled as the prompt");
    same(await page.textContent("#chat-log .msg.prompt .what"), state.messages[0].text, "in full, as the agent was given it");
    same(errors, [], "no page errors");
  },

  // An empty chat under an agent the page cannot run says so, and offers no Summarise; under one it can run, it offers both typing and Summarise.
  async chat_unstartable(b) {
    const { page, errors } = await open(b, PHONE);
    const state = { scope: "W9", messages: [], busy: false, busy_for: 0, live: false, elsewhere: false, note: "", agent: "gemini", startable: false };
    await page.route("**/api/chat/**", r => r.fulfill({ contentType: "application/json", body: JSON.stringify(state) }));
    await task(page, "W9");
    await page.click("#tabs [data-act=chat]"); await page.waitForSelector("#chat[open]");
    await page.waitForFunction(() => /cannot start a chat under gemini/.test(document.querySelector("#chat-log").textContent), null, { timeout: 10000 });
    assert(!(await page.$("#chat [data-act=chatsummary]")), "no Summarise is offered for a chat the page cannot run");
    assert(!/Type a message/.test(await page.textContent("#chat-log")), "and it does not say to type");
    await page.click("[data-act=chatclose]");
    state.startable = true; state.agent = "claude";
    await page.click("#tabs [data-act=chat]"); await page.waitForSelector("#chat[open]");
    await page.waitForSelector("#chat [data-act=chatsummary]", { timeout: 10000 });
    assert(/Type a message/.test(await page.textContent("#chat-log")), "a chat the page can run says to type, and offers Summarise");
    same(errors, [], "no page errors");
  },

  // Stop: shown only while the agent is answering, and pressing it asks the server to stop that chat.
  async chatstop(b) {
    const { page, errors } = await open(b, PHONE);
    const state = { scope: "W9", messages: [{ role: "you", text: "a long question" }], busy: true, busy_for: 12, live: false, elsewhere: false, note: "" };
    const stops = [];
    await page.route("**/api/chat/**", async r => {
      const u = r.request().url();
      if (u.endsWith("/api/chat/interrupt")) { stops.push(r.request().postDataJSON()); state.busy = false; state.messages.push({ role: "note", text: "Stopped before it answered." }); }
      await r.fulfill({ contentType: "application/json", body: JSON.stringify(state) });
    });
    await task(page, "W9");
    await page.click("#tabs [data-act=chat]"); await page.waitForSelector("#chat[open]");
    await page.waitForFunction(() => !document.querySelector("#chat-stop").hidden);
    assert(await page.$eval("#chat-send", e => e.disabled), "while it answers, Send waits");
    await page.click("#chat-stop");
    await page.waitForFunction(() => document.querySelector("#chat-stop").hidden);
    same(stops, [{ scope: "W9" }], "Stop asks the server to stop W9's chat");
    assert(await page.$("#chat-log .msg.note"), "the log says it was stopped");
    assert(!(await page.$eval("#chat-send", e => e.disabled)), "and you can send again");
    same(errors, [], "no page errors");
  },

  // The chat box on a desktop keyboard: Enter sends, Shift+Enter adds a line, an unsent draft survives closing, a long draft grows the box.
  async chat_keys(b) {
    const { page, errors } = await open(b, DESKTOP);
    const state = { scope: "W9", messages: [{ role: "agent", text: "hello" }], busy: false, busy_for: 0, live: false, elsewhere: false, note: "" };
    const sends = [];
    await page.route("**/api/chat/**", async r => {
      if (r.request().url().endsWith("/api/chat/send")) { sends.push(r.request().postDataJSON().message); state.messages.push({ role: "you", text: "sent" }); }
      await r.fulfill({ contentType: "application/json", body: JSON.stringify(state) });
    });
    await task(page, "W9");
    const openChat = async () => { await page.click("button.desk[data-act=chat]"); await page.waitForSelector("#chat[open]"); await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg").length >= 1); };
    await openChat();
    const h0 = await page.$eval("#chat-input", e => e.offsetHeight);
    // the page cancels a key's default (a new line) only when it sends; a synthetic keydown shows which
    const cancelled = shift => page.$eval("#chat-input", (e, sh) => { const k = new KeyboardEvent("keydown", { key: "Enter", shiftKey: sh, bubbles: true, cancelable: true }); e.dispatchEvent(k); return k.defaultPrevented; }, shift);
    await page.fill("#chat-input", "line one");
    assert(!(await cancelled(true)), "Shift+Enter is left to add a line");
    await page.waitForTimeout(300);
    same(sends, [], "Shift+Enter sends nothing");
    await page.$eval("#chat-input", e => { e.value = Array.from({ length: 8 }, (_, i) => "row " + i).join("\n"); e.dispatchEvent(new Event("input", { bubbles: true })); });
    const h1 = await page.$eval("#chat-input", e => e.offsetHeight); assert(h1 > h0, "a long draft grows the text box");
    await page.fill("#chat-input", "an unsent draft");
    await page.click("[data-act=chatclose]"); await page.waitForFunction(() => !document.querySelector("#chat[open]"));
    await openChat();
    same(await page.inputValue("#chat-input"), "an unsent draft", "an unsent draft is back when the chat reopens");
    await page.press("#chat-input", "Enter");
    await page.waitForFunction(() => document.querySelector("#chat-input").value === "");
    same(sends, ["an unsent draft"], "Enter sends the draft");
    await page.click("[data-act=chatclose]"); await page.waitForFunction(() => !document.querySelector("#chat[open]"));
    await openChat();
    same(await page.inputValue("#chat-input"), "", "a sent draft is not kept");
    same(errors, [], "no page errors");
  },

  // Up and Down in the chat box step through the messages sent in that chat, and give the draft back after the newest.
  // Keys are sent as synthetic keydowns and the caret is set by hand (this chromium's keyboard moves no caret): the page
  // cancels the key's default only when it steps, so `defaultPrevented` says whether it did.
  async chat_recall(b) {
    const { page, errors } = await open(b, DESKTOP);
    const state = { scope: "W9", messages: [{ role: "agent", text: "hello" }, { role: "you", text: "first question" }, { role: "agent", text: "answer" }, { role: "you", text: "second\nquestion" }, { role: "agent", text: "more" }], busy: false, busy_for: 0, live: false, elsewhere: false, note: "" };
    await page.route("**/api/chat/**", r => r.fulfill({ contentType: "application/json", body: JSON.stringify(state) }));
    await task(page, "W9");
    await page.click("button.desk[data-act=chat]"); await page.waitForSelector("#chat[open]");
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg").length >= 5);
    const box = () => page.inputValue("#chat-input");
    const caret = n => page.$eval("#chat-input", (e, n) => { const at = n === "end" ? e.value.length : n; e.setSelectionRange(at, at); }, n);
    // An edit as the page sees it: the new text and an input event (the typing of this chromium is not steady after a recall).
    const edit = text => page.$eval("#chat-input", (e, text) => { e.value = text; e.dispatchEvent(new Event("input", { bubbles: true })); }, text);
    const key = (k, init = {}) => page.$eval("#chat-input", (e, [k, init]) => { const ev = new KeyboardEvent("keydown", { key: k, bubbles: true, cancelable: true, ...init }); e.dispatchEvent(ev); return ev.defaultPrevented; }, [k, init]);
    await page.fill("#chat-input", "my draft");
    await caret("end");
    assert(!(await key("ArrowUp")), "Up with the caret at the end of a draft is left to move the caret");
    same(await box(), "my draft", "and the draft stays");
    await caret(0);
    assert(await key("ArrowUp", { shiftKey: true }) === false, "Shift+Up is left to select");
    assert(await key("ArrowUp"), "Up at the start of a draft steps");
    same(await box(), "second\nquestion", "to the last message sent");
    same(await page.$eval("#chat-input", e => e.selectionStart), "second\nquestion".length, "with the caret at its end");
    assert(!(await key("ArrowUp")), "Up on the last line of a two-line message is left to move the caret");
    await caret(3);
    assert(await key("ArrowUp"), "Up on its first line steps back");
    same(await box(), "first question", "to the one before");
    assert(await key("ArrowUp"), "Up at the oldest is held");
    same(await box(), "first question", "and shows the same");
    assert(await key("ArrowDown"), "Down steps forward");
    same(await box(), "second\nquestion", "to the newer one");
    await caret(3);
    assert(!(await key("ArrowDown")), "Down on the first line of a two-line message is left to move the caret");
    await caret("end");
    assert(await key("ArrowDown"), "Down past the newest steps");
    same(await box(), "my draft", "and gives the draft back");
    assert(!(await key("ArrowDown")), "Down with nothing recalled is a plain key");
    await page.fill("#chat-input", ""); await caret(0);
    assert(await key("ArrowUp"), "Up in an empty box steps");
    same(await box(), "second\nquestion", "to the last message");
    // A message that arrives before the one showing (a steer is put into the middle of the log) must not shift the place.
    state.messages.unshift({ role: "you", text: "oldest steer" });
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg").length >= 6, null, { timeout: 10000 });
    same(await box(), "second\nquestion", "a redraw leaves the recalled message in the box");
    await caret(0);
    assert(await key("ArrowUp"), "Up after the redraw steps");
    same(await box(), "first question", "to the message before the one showing, not past it");
    await edit("second\nquestion!"); await caret("end");
    assert(!(await key("ArrowDown")), "an edited message is a draft again: Down no longer steps");
    await edit(""); await caret(0);
    state.messages = [{ role: "agent", text: "hello" }];
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg").length === 1, null, { timeout: 10000 });
    assert(await key("ArrowUp"), "Up in a chat with nothing sent is held");
    same(await box(), "", "and the box stays empty");
    same(errors, [], "no page errors");
  },

  // The chat box on a touch screen: Enter is a new line, the input row keeps its width when Stop shows, and Newest returns a scrolled-up log to its end.
  async chat_touch(b) {
    const { page, errors } = await open(b, { ...PHONE, viewport: { width: 360, height: 640 } });
    const state = { scope: "W9", messages: Array.from({ length: 40 }, (_, i) => ({ role: i % 2 ? "you" : "agent", text: `message ${i}` })), busy: false, busy_for: 0, live: false, elsewhere: false, note: "" };
    const sends = [];
    await page.route("**/api/chat/**", async r => {
      if (r.request().url().endsWith("/api/chat/send")) sends.push(1);
      await r.fulfill({ contentType: "application/json", body: JSON.stringify(state) });
    });
    await task(page, "W9");
    await page.click("#tabs [data-act=chat]"); await page.waitForSelector("#chat[open]");
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg").length === 40); await page.waitForTimeout(700);
    await page.fill("#chat-input", "a");
    assert(!(await page.$eval("#chat-input", e => { const k = new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }); e.dispatchEvent(k); return k.defaultPrevented; })), "on a touch screen Enter is left to add a line");
    await page.waitForTimeout(300);
    same(sends, [], "and sends nothing");
    const shown = () => page.$eval(".chat-newest", e => e.classList.contains("on") && getComputedStyle(e.querySelector("button")).display !== "none");
    assert(!(await shown()), "at the end of the log there is no Newest button");
    await page.$eval("#chat-log", e => { e.scrollTo(0, 0); }); await page.waitForTimeout(400);
    assert(await shown(), "scrolled away from the end, Newest shows");
    await page.click("[data-act=chatbottom]");
    await within(page.waitForFunction(() => { const e = document.querySelector("#chat-log"); return e.scrollHeight - e.scrollTop - e.clientHeight < 4; }), "Newest takes the log to its end");
    assert(!(await shown()), "and goes away");
    const w = () => page.$eval("#chat-input", e => Math.round(e.getBoundingClientRect().width));
    const idle = await w();
    state.busy = true; state.busy_for = 3;
    await page.waitForFunction(() => !document.querySelector("#chat-stop").hidden, null, { timeout: 15000 });
    same(await w(), idle, "the text box keeps its width when Stop takes Send's place");
    same(errors, [], "no page errors");
  },

  // The Enter that confirms an input-method candidate is the input method's: Safari sends it with isComposing false and keyCode 229.
  async chat_ime(b) {
    const { page, errors } = await open(b, DESKTOP);
    const state = { scope: "W9", messages: [{ role: "agent", text: "hello" }], busy: false, busy_for: 0, live: false, elsewhere: false, note: "" };
    const sends = [];
    await page.route("**/api/chat/**", async r => {
      if (r.request().url().endsWith("/api/chat/send")) { sends.push(r.request().postDataJSON().message); state.messages.push({ role: "you", text: "sent" }); }
      await r.fulfill({ contentType: "application/json", body: JSON.stringify(state) });
    });
    await task(page, "W9");
    await page.click("button.desk[data-act=chat]"); await page.waitForSelector("#chat[open]");
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg").length >= 1);
    await page.fill("#chat-input", "konnichi");
    const enter = init => page.$eval("#chat-input", (e, i) => { const k = new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true, ...i }); e.dispatchEvent(k); return k.defaultPrevented; }, init);
    assert(!(await enter({ keyCode: 229, isComposing: false })), "an Enter with keyCode 229 is left to the input method");
    assert(!(await page.$eval("#chat-input", e => { e.dispatchEvent(new CompositionEvent("compositionend")); const k = new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }); e.dispatchEvent(k); return k.defaultPrevented; })), "and so is an Enter right after compositionend");
    await page.waitForTimeout(200);
    same(sends, [], "neither sends");
    assert(await enter({}), "a plain Enter later still sends");
    await page.waitForFunction(() => document.querySelector("#chat-input").value === "");
    same(sends, ["konnichi"], "the draft went once");
    same(errors, [], "no page errors");
  },

  // Enter sends from the keyboard, but not while a turn runs: Send is disabled then, and Enter must wait with it.
  async chat_enter_busy(b) {
    const { page, errors } = await open(b, DESKTOP);
    const state = { scope: "W9", messages: [{ role: "you", text: "a long question" }], busy: true, busy_for: 12, live: false, elsewhere: false, note: "" };
    const sends = [];
    await page.route("**/api/chat/**", async r => {
      if (r.request().url().endsWith("/api/chat/send")) { sends.push(r.request().postDataJSON()); state.messages.push({ role: "you", text: "sent" }); }
      await r.fulfill({ contentType: "application/json", body: JSON.stringify(state) });
    });
    await task(page, "W9");
    await page.click("button.desk[data-act=chat]"); await page.waitForSelector("#chat[open]");
    await page.waitForFunction(() => !document.querySelector("#chat-stop").hidden);
    await page.fill("#chat-input", "the next thing"); await page.press("#chat-input", "Enter"); await page.waitForTimeout(500);
    same(sends, [], "Enter does not send while a turn runs");
    same(await page.inputValue("#chat-input"), "the next thing", "and the draft stays");
    assert(!(await page.$("#toast.err")), "and says nothing of an error");
    assert(/Waiting for the answer/.test(await page.textContent("#toast")), "but says why nothing was sent");
    state.busy = false;
    await page.waitForFunction(() => !document.querySelector("#chat-send").disabled, null, { timeout: 15000 });
    await page.press("#chat-input", "Enter");
    await page.waitForFunction(() => document.querySelector("#chat-input").value === "");
    same(sends, [{ scope: "W9", message: "the next thing" }], "once the turn is over, Enter sends the draft");
    same(errors, [], "no page errors");
  },

  // Chats: start several, leave each, find them in the Chats section, pick one up again.
  async chats(b) {
    const { page, errors } = await open(b, PHONE);
    await task(page, "W9");
    await page.click("#tabs [data-act=chat]"); await page.waitForSelector("#chat[open]");
    await page.fill("#chat-input", "first about W9");
    await page.click("#chat-send");
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg.agent").length >= 1, null, { timeout: 20000 });
    await page.click("#chat [data-act=chatlist]");                       // leave it, to the list of chats
    await page.waitForFunction(() => !document.querySelector("#chat[open]") && document.querySelector("#tabs [data-tab=chats][aria-current=page]"));
    await page.waitForSelector(".chatrow");
    // a second, about the project, begun from here
    await page.click("[data-act=chat][data-scope=project]"); await page.waitForSelector("#chat[open]");
    await page.fill("#chat-input", "and about the project");
    await page.click("#chat-send");
    await page.waitForFunction(() => document.querySelectorAll("#chat-log .msg.agent").length >= 1, null, { timeout: 20000 });
    await page.click("#chat [data-act=chatclose]");
    await page.waitForFunction(() => document.querySelectorAll(".chatrow").length === 2, null, { timeout: 8000 });
    const rows = await page.$$eval(".chatrow", e => e.map(x => x.dataset.scope));
    same(rows.sort(), ["W9", "project"], "both conversations are listed");
    // the first is still there, where it was left
    await page.click(".chatrow[data-scope=W9]"); await page.waitForSelector("#chat[open]");
    await page.waitForFunction(() => /first about W9/.test(document.querySelector("#chat-log")?.textContent || ""), null, { timeout: 5000 });
    assert(!(await page.$eval("#chat-send", e => e.disabled)), "and can be gone on with");
    const nav = await page.$$eval("#chat .chat-nav button", e => e.map(x => x.dataset.act));
    same(nav, ["chattop", "chatend", "chatunarchive", "chatcompact", "chatlist", "chatclose"], "the chat's bar: Up, End, Unarchive (hidden), Compact, Chats, Back at the right");
    await page.click("#chat [data-act=chatclose]");
    same(errors, [], "no page errors");
  },

  // Light and dark: the switch flips the page, shows the mode you are in, and remembers.
  async theme(b) {
    const { page, errors } = await open(b, PHONE, "light");
    const light = await bg(page);
    assert((await page.$$eval("#theme circle", e => e.length)) === 1, "a sun in light mode");
    await page.click("#theme");
    const dark = await bg(page);
    assert(dark !== light, "the page changed");
    assert(/^M20/.test(await page.$eval("#theme path", e => e.getAttribute("d"))), "a moon in dark mode");
    await page.reload(); await page.waitForSelector(".item");
    same(await bg(page), dark, "and it was remembered");
    await page.click("#theme");
    same(await bg(page), light, "and switches back");
    same(errors, [], "no page errors");
  },

  // The project's name is editable in the page and lives in .dfs/title.
  async rename(b) {
    const { page, errors } = await open(b, PHONE);
    await page.click("[data-act=rename]"); await dialog(page);
    await page.fill("#pn", "Gateway core");
    await page.click("dialog button[value=ok]");
    await page.waitForFunction(() => document.title === "Gateway core");
    assert((await page.textContent("#title")).startsWith("Gateway core"), "the header follows");
    same(errors, [], "no page errors");
  },

  // The project's colour is chosen in the same dialog and lives in .dfs/theme: the bar's
  // stripe and the browser's theme-color follow it at once.
  async colour(b) {
    const { page, errors } = await open(b, PHONE);
    await page.click("[data-act=rename]"); await dialog(page);
    assert(await page.isChecked("#pa"), "it follows the name until one is chosen");
    await page.fill("#pc", "#aa3355");
    assert(!(await page.isChecked("#pa")), "choosing a colour stops following the name");
    await page.click("dialog button[value=ok]");
    await page.waitForFunction(() => document.querySelector('meta[name=theme-color]').content === "#aa3355");
    const stripe = await page.evaluate(() => getComputedStyle(document.querySelector("#bar")).borderTopColor);
    same(stripe, "rgb(170, 51, 85)", "the bar wears it");
    same(errors, [], "no page errors");
  },

  // The page's background is chosen in the same dialog, one for light mode and one for dark, and
  // lives in .dfs/background apart from the colour: the paper follows the mode the switch picks,
  // the bar's stripe stays the project's colour, and clearing both returns the design's paper.
  // A picture behind the page is chosen in the same dialog, one for light mode and one for dark, and lives in
  // .dfs/background-image-light and -dark: the page draws the mode's own under a veil, the switch changes it,
  // the files that hold the colours are untouched, and removing one puts the paper back in that mode alone.
  async picture(b) {
    const { page, errors } = await open(b, PHONE);
    const file = process.env.DFS_PICTURE;
    const fs = await import("node:fs");
    const buf = file ? fs.readFileSync(file) : Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==", "base64");
    const gif = Buffer.from("R0lGODlhAQABAIAAAAUEBAAAACwAAAAAAQABAAACAkQBADs=", "base64");
    const veil = () => page.evaluate(() => { const c = getComputedStyle(document.body, "::before"); return [c.content, c.backgroundImage, c.position, c.zIndex]; });
    const mode = m => page.evaluate(m => { document.documentElement.dataset.theme = m; localStorage.setItem("theme", m); paintBackground(); }, m);
    await mode("light");
    assert((await veil())[0] === "none", "no picture, nothing is drawn behind the page");
    await page.click("[data-act=rename]"); await dialog(page);
    assert(await page.isDisabled("#pr-light") && await page.isDisabled("#pr-dark"), "there is no picture to remove yet");
    await page.setInputFiles("#pi-light", { name: "wall.png", mimeType: "image/png", buffer: buf });
    assert(!(await page.isChecked("#pr-light")) && await page.isDisabled("#pr-dark"), "choosing a picture for light mode is not removing one, and leaves dark alone");
    await page.click("dialog button[value=ok]");
    await page.waitForFunction(() => document.documentElement.hasAttribute("data-picture"));
    const [content, image, position, z] = await veil();
    assert(content !== "none" && image.includes("/background-image?mode=light&v=") && image.includes("linear-gradient"), "the light picture is drawn under a veil, got " + image);
    same([position, z], ["fixed", "-1"], "behind the page, fixed");
    const got = () => page.evaluate(async () => { const r = await fetch(getComputedStyle(document.documentElement).getPropertyValue("--picture").match(/url\("(.*)"\)/)[1]); return [r.status, r.headers.get("content-type"), (await r.arrayBuffer()).byteLength]; });
    same(await got(), [200, "image/png", buf.length], "the page's picture is the one chosen");
    assert(await page.isVisible(".item"), "the tasks are still there");
    await page.waitForSelector("dialog[open]", { state: "hidden" });
    await mode("dark");
    same((await veil())[0], "none", "dark mode has no picture of its own, so the paper shows");
    await page.click("[data-act=rename]"); await dialog(page);
    await page.setInputFiles("#pi-dark", { name: "night.gif", mimeType: "image/gif", buffer: gif });
    await page.click("dialog button[value=ok]");
    await page.waitForFunction(() => document.documentElement.hasAttribute("data-picture"));
    assert((await veil())[1].includes("mode=dark"), "the dark picture is drawn in dark mode");
    same(await got(), [200, "image/gif", gif.length], "and it is the other one");
    await page.waitForSelector("dialog[open]", { state: "hidden" });
    await mode("light");
    same(await got(), [200, "image/png", buf.length], "switching back, light mode shows its own again");
    if (process.env.DFS_SHOT) await page.screenshot({ path: process.env.DFS_SHOT });
    await page.reload(); await page.waitForSelector(".item");
    assert(await page.evaluate(() => document.documentElement.hasAttribute("data-picture")), "it survives a reload");
    await page.click("[data-act=rename]"); await dialog(page);
    const [over, fixed, fill] = await page.evaluate(() => { const c = getComputedStyle(document.querySelector("dialog[open]")); return [c.backgroundImage, c.backgroundAttachment, c.backgroundColor]; });
    assert(over.includes("linear-gradient") && over.includes("/background-image?mode=light&v="), "a dialog shows the picture under its veil, got " + over);
    same(fixed, "fixed, fixed", "fixed to the viewport, so it lines up with the page's picture");
    assert(fill !== "rgba(0, 0, 0, 0)", "a picture with clear pixels shows the panel, not the rows, got " + fill);
    assert(!(await page.isDisabled("#pr-light")) && !(await page.isDisabled("#pr-dark")), "now each can be removed");
    await page.check("#pr-light");
    await page.click("dialog button[value=ok]");
    await page.waitForFunction(() => !document.documentElement.hasAttribute("data-picture"));
    same((await veil())[0], "none", "removed, the paper is back in light mode");
    await page.waitForSelector("dialog[open]", { state: "hidden" });
    await mode("dark");
    assert((await veil())[1].includes("mode=dark"), "and dark mode keeps its picture");
    await page.click("[data-act=rename]"); await dialog(page);
    await page.check("#pr-dark");
    await page.click("dialog button[value=ok]");
    await page.waitForFunction(() => !document.documentElement.hasAttribute("data-picture"));
    same((await veil())[0], "none", "removed from both, the paper is back");
    same(errors, [], "no page errors");
  },

  // The installed app's icon is chosen in the same dialog and lives in .dfs/icon: the page cuts the picture
  // square and posts a png, the home-screen link and the manifest carry its version, and "use the built-in
  // icon" puts the shipped one back.
  async icon(b) {
    const { page, errors } = await open(b, PHONE);
    const buf = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==", "base64");
    const link = () => page.evaluate(() => document.querySelector('link[rel="apple-touch-icon"]').getAttribute("href"));
    same(await link(), "/apple-touch-icon.png", "the built-in icon until one is chosen");
    await page.click("[data-act=rename]"); await dialog(page);
    assert(await page.isDisabled("#pk-off"), "there is no icon to remove yet");
    await page.setInputFiles("#pk", { name: "logo.png", mimeType: "image/png", buffer: buf });
    assert(!(await page.isChecked("#pk-off")), "choosing a picture is not removing one");
    await page.click("dialog button[value=ok]");
    await page.waitForFunction(() => document.querySelector('link[rel="apple-touch-icon"]').getAttribute("href").includes("?v="));
    const got = await page.evaluate(async () => { const r = await fetch("/icon"); const b = new Uint8Array(await r.arrayBuffer());
      const w = (b[16] << 24 | b[17] << 16 | b[18] << 8 | b[19]) >>> 0; return [r.status, r.headers.get("content-type"), w]; });
    same(got, [200, "image/png", 1024], "the icon is served as a 1024 px png");
    const manifest = await page.evaluate(async () => (await (await fetch("/manifest.json")).json()).icons.map(i => i.src));
    assert(manifest.every(s => s.startsWith("/icon?v=")), "the manifest names the custom icon, got " + manifest);
    await page.waitForSelector("dialog[open]", { state: "hidden" });
    await page.reload(); await page.waitForSelector(".item");
    assert((await link()).includes("?v="), "it survives a reload");
    await page.click("[data-act=rename]"); await dialog(page);
    assert(!(await page.isDisabled("#pk-off")), "now it can be removed");
    await page.check("#pk-off");
    await page.click("dialog button[value=ok]");
    await page.waitForFunction(() => document.querySelector('link[rel="apple-touch-icon"]').getAttribute("href") === "/apple-touch-icon.png");
    // not fetch() in the page: a 404 there is logged as a console error, which `errors` counts
    same((await page.request.get(new URL("/icon", page.url()).href)).status(), 404, "the custom icon is gone");
    same(errors, [], "no page errors");
  },

  async background(b) {
    const { page, errors } = await open(b, PHONE);
    const stripe = () => page.evaluate(() => document.documentElement.style.getPropertyValue("--project"));
    await page.evaluate(() => { document.documentElement.dataset.theme = "light"; localStorage.setItem("theme", "light"); });
    const line = await stripe(), paper = await bg(page);
    await page.click("[data-act=rename]"); await dialog(page);
    assert(await page.isChecked("#pd-light") && await page.isChecked("#pd-dark"), "each mode is the design's paper until one is chosen");
    await page.fill("#pb-light", "#fff2cc"); await page.fill("#pb-dark", "#10243a");
    assert(!(await page.isChecked("#pd-light")) && !(await page.isChecked("#pd-dark")), "choosing a background stops using the paper");
    await page.click("dialog button[value=ok]");
    await page.waitForFunction(() => getComputedStyle(document.body).backgroundColor === "rgb(255, 242, 204)");
    same(await stripe(), line, "the project's colour stays what it was");
    assert(await page.evaluate(() => getComputedStyle(document.querySelector("#bar")).borderTopWidth !== "0px"), "and the bar keeps its stripe");
    assert(await page.isVisible("#theme"), "the light/dark switch stays");
    await page.waitForSelector("dialog[open]", { state: "hidden" });
    await page.click("#theme");
    await page.waitForFunction(() => getComputedStyle(document.body).backgroundColor === "rgb(16, 36, 58)");
    const ink = await page.evaluate(() => getComputedStyle(document.body).color);
    assert(ink !== "rgb(26, 29, 33)", "the text is light on the dark background, got " + ink);
    if (process.env.DFS_SHOT) await page.screenshot({ path: process.env.DFS_SHOT });
    await page.reload(); await page.waitForSelector(".item");
    same(await bg(page), "rgb(16, 36, 58)", "it survives a reload without a flash of the paper");
    await page.click("#theme");
    await page.waitForFunction(() => getComputedStyle(document.body).backgroundColor === "rgb(255, 242, 204)");
    await page.click("[data-act=rename]"); await dialog(page);
    await page.check("#pd-light"); await page.check("#pd-dark");
    await page.click("dialog button[value=ok]");
    await page.waitForFunction(p => getComputedStyle(document.body).backgroundColor === p, paper);
    same(errors, [], "no page errors");
  },

  // Reorder: the list's Reorder switch gives each row Break and Stop break buttons and a grip on its right to drag it by.
  // A drag writes order.md and redraws the list, a move that cannot be made says why, and switching it off restores the rows.
  // Going back from a task shows the list and stays on it: the screens drawn after Back are the list alone.
  async backflash(b) {
    for (const how of ["bar", "browser"]) {
      const { page } = await open(b, PHONE);
      await page.evaluate(() => {
        window.__seen = [];
        const note = () => { const v = document.querySelector("#view"); const k = v.querySelector(".item") ? "list" : v.querySelector(".row") ? "task" : "other"; const s = window.__seen; if (s[s.length - 1] !== k) s.push(k); };
        new MutationObserver(note).observe(document.querySelector("#view"), { childList: true, subtree: true });
        window.__note = note;
      });
      await task(page, "W9");
      await page.evaluate(() => { window.__seen.length = 0; window.__note(); });
      if (how === "bar") await page.click("#tabs [data-act=up]"); else await page.goBack();
      await page.waitForTimeout(1200);
      same(await page.evaluate(() => window.__seen), ["task", "list"], how + ": the task, then the list alone, after Back");
      assert(await page.$(".item"), how + ": ends on the list");
      // The list is the entry the task was opened from, so Back leaves no task entry ahead of it to be stepped onto:
      // another Back goes before the app, not to the task and then (by the bar) to the list again.
      await page.evaluate(() => { window.__seen.length = 0; });
      await page.goBack();
      await page.waitForTimeout(600);
      assert(!(await page.evaluate(() => (window.__seen || []).includes("task"))), how + ": a second Back after Back drew the task");
    }
  },
  // A push names the tasks it changed: an open task is read again only when it is one of them, and a page that has
  // just loaded draws once (the server tells a new listener nothing, as it has just read everything).
  async push_scope(b) {
    const { page } = await open(b, PHONE);
    await task(page, "W9");
    await page.waitForTimeout(1500);
    const reqs = [];
    page.on("request", r => { const u = new URL(r.url()).pathname; if (u.startsWith("/api/") && u !== "/api/events") reqs.push(u); });
    const touch = id => { const f = path.join(DIR, ".dfs", "items", id + ".md"); const now = new Date(); fs.utimesSync(f, now, now); };
    touch("W1");
    await page.waitForTimeout(3000);
    assert(reqs.length > 0 && reqs.every(u => !u.startsWith("/api/task/")), "a change to another task read the open task again: " + JSON.stringify(reqs));
    reqs.length = 0;
    touch("W9");
    await page.waitForTimeout(3000);
    assert(reqs.some(u => u.startsWith("/api/task/W9")), "a change to the open task did not read it again: " + JSON.stringify(reqs));
  },
  // A change to the open task that is pushed while a later push replaces its read, or whose read fails, is still shown by the next push.
  async push_stale(b) {
    const { page } = await open(b, PHONE);
    await task(page, "W9");
    await page.waitForTimeout(1500);
    const file = id => path.join(DIR, ".dfs", "items", id + ".md");
    const touch = id => { const now = new Date(); fs.utimesSync(file(id), now, now); };
    const retitle = to => fs.writeFileSync(file("W9"), fs.readFileSync(file("W9"), "utf8").replace(/^(### W9\.1 · ).*$/m, "$1" + to));
    const shown = async text => { try { await page.waitForFunction(t => document.body.textContent.includes(t), text, { timeout: 5000 }); return true; } catch (e) { return false; } };
    // 1. the read of W9 is held while another task's push arrives and replaces it
    let hold = true, release; const gate = new Promise(r => { release = r; });
    await page.route("**/api/task/W9*", async r => { if (hold) await gate; await r.continue(); });
    let held = 0, works = 0;
    page.on("request", r => { const u = new URL(r.url()).pathname; if (u.startsWith("/api/task/W9")) held++; if (u === "/api/work") works++; });
    retitle("Held then replaced"); touch("W9");
    for (let i = 0; i < 100 && !held; i++) await page.waitForTimeout(100);
    assert(held, "the push for the open task did not read it");
    const w = works; touch("W1");
    for (let i = 0; i < 100 && works === w; i++) await page.waitForTimeout(100);
    assert(works > w, "the push for the other task did not render");
    hold = false; release();
    assert(await shown("Held then replaced"), "a change to the open task was lost when a later push replaced its read");
    // 2. the read of W9 fails once, and the next push is for another task
    await page.unroute("**/api/task/W9*");
    let fail = true;
    await page.route("**/api/task/W9*", r => fail ? r.abort() : r.continue());
    retitle("Failed then pushed"); touch("W9");
    await page.waitForTimeout(1500);
    fail = false;
    touch("W1");
    assert(await shown("Failed then pushed"), "a change to the open task was lost when its read failed");
  },
  // A change made after the page's first reads and before its event stream connects (held here) is still shown once it connects,
  // and the page made one set of reads.
  async push_gap(b) {
    const ctx = await b.newContext({ ...PHONE });
    const page = await ctx.newPage();
    PAGES.push(page);
    let release; const gate = new Promise(r => { release = r; });
    let connected = 0; const reads = [];
    await page.route("**/api/events*", async r => { connected++; await gate; await r.continue(); });
    page.on("request", r => { const u = new URL(r.url()).pathname; if (u.startsWith("/api/") && u !== "/api/events") reads.push(u); });
    await page.goto(URL_ + "#/t/W9");
    await page.waitForSelector(".row");
    await page.waitForTimeout(1000);
    const file = path.join(DIR, ".dfs", "items", "W9.md");
    fs.writeFileSync(file, fs.readFileSync(file, "utf8").replace(/^(### W9\.1 · ).*$/m, "$1Changed in the gap"));
    await page.waitForTimeout(2500);        // the watcher announces it while the stream is still held
    assert(!(await page.evaluate(() => document.body.textContent.includes("Changed in the gap"))), "the page showed the change before it was told");
    const before = reads.length; release();
    try { await page.waitForFunction(() => document.body.textContent.includes("Changed in the gap"), null, { timeout: 5000 }); }
    catch (e) { assert(false, "a change made between the first reads and the connection was not shown (reads " + JSON.stringify(reads) + ")"); }
    assert(connected === 1, "the page connected " + connected + " times");
    assert(reads.slice(0, before).filter(u => u === "/api/state").length <= 2 && reads.slice(0, before).filter(u => u === "/api/task/W9").length === 1, "the first load made more than one set of reads: " + JSON.stringify(reads.slice(0, before)));
  },
  // A followed link draws from its own data: the task does not wait on /api/work, nor the chat list on /api/state.
  // Both reads are held until the screen is drawn, then let go, and the late work still reaches the task.
  async nav_no_wait(b) {
    const ctx = await b.newContext({ ...PHONE });
    const page = await ctx.newPage();
    PAGES.push(page);
    let hold = true; const held = [];
    await page.route(u => /\/api\/(work|state)$/.test(new URL(u).pathname), r => hold ? held.push(r) : r.continue());
    await page.goto(URL_ + "#/t/W9");
    try { await page.waitForSelector("#view .row", { timeout: 8000 }); }
    catch (e) { assert(false, "the task did not draw while /api/work was held"); }
    await page.evaluate(() => { location.hash = "#/chats"; });
    try { await page.waitForSelector("#view .crow, #view .hint", { timeout: 8000 }); }
    catch (e) { assert(false, "the chats did not draw while /api/state and /api/work were held"); }
    hold = false; for (const r of held) r.continue();
    await page.evaluate(() => { location.hash = "#/t/W9"; });
    await page.waitForSelector("#view .row", { timeout: 8000 });
    await ctx.close();
  },
  // The work read lands after the task has drawn: the bar's Chat buttons and the task's "Work here next" button both
  // come from it, so both appear when it lands. The reply is patched so the task is a candidate whatever the fixture holds.
  async nav_late_work(b) {
    const ctx = await b.newContext({ ...PHONE });
    const page = await ctx.newPage();
    PAGES.push(page);
    const held = [];
    await page.route(u => new URL(u).pathname === "/api/work", r => held.push(r));
    await page.goto(URL_ + "#/t/W9");
    try { await page.waitForSelector("#view .row", { timeout: 8000 }); }
    catch (e) { assert(false, "the task did not draw while /api/work was held"); }
    assert(!(await page.$("#tabs [data-act=chat]")) && !(await page.$("[data-act=workhere]")), "the task showed Chat or Work here next before the work read landed, so the case did not happen");
    for (const r of held) {
      const res = await r.fetch(); const w = await res.json();
      w.enabled = true; w.candidates = (w.candidates || []).filter(c => c.id !== "W9").concat([{ id: "W9", goal: "x" }]); w.pinned = null;
      await r.fulfill({ response: res, contentType: "application/json", body: JSON.stringify(w) });
    }
    try { await page.waitForSelector("#tabs [data-act=chat]", { timeout: 8000 }); }
    catch (e) { assert(false, "the Chat button did not appear when the work read landed after the task drew"); }
    try { await page.waitForSelector("[data-act=workhere]", { timeout: 8000 }); }
    catch (e) { assert(false, "Work here next did not appear when the work read landed after the task drew"); }
    await ctx.close();
  },
  // A link to a task starts the task's read before the click: when the pointer rests on its row, the click finds the answer
  // already held and the task draws at once. The read is held for 400 ms, so a click that waits for it cannot draw sooner.
  // A change made between the rest and the click shows: a push drops the held answer.
  async nav_prefetch(b) {
    const ctx = await b.newContext({ ...DESKTOP });
    const page = await ctx.newPage();
    PAGES.push(page);
    let delay = 400, asked = 0;
    await page.route(u => new URL(u).pathname === "/api/task/W9", r => { asked++; setTimeout(() => r.continue().catch(() => {}), delay); });
    await page.goto(URL_ + "#/");
    const row = "#view button.item[data-act=task][data-id=W9]";
    await page.waitForSelector(row);
    await page.waitForTimeout(500);
    // The click is made in the page (a Playwright click rests the pointer first, which is the thing under test).
    const clickToDrawn = () => page.evaluate(() => new Promise((resolve, reject) => {
      const t0 = performance.now(); document.querySelector("#view button.item[data-act=task][data-id=W9]").click();
      const tick = () => document.querySelector("#view .row") && !document.querySelector("#view .wait") ? resolve(Math.round(performance.now() - t0))
        : performance.now() - t0 > 8000 ? reject(new Error("the task never drew")) : requestAnimationFrame(tick);
      tick();
    }));
    await page.hover(row);
    await page.waitForTimeout(700);      // past the held read
    const fast = await clickToDrawn();
    assert(asked === 1, "the click read the task again instead of taking the read begun on the pointer's rest: " + asked + " reads");
    assert(fast < 200, "a link to a task, rested on first, took " + fast + " ms to draw: it waited for the read");
    // A read held for more than 5 s is not used: after the rest and 6 s, the click waits for its own read, so the 400 ms hold shows.
    await page.evaluate(() => { location.hash = "#/"; }); await page.waitForSelector(row);
    await page.hover(row); await page.waitForTimeout(700); await page.mouse.move(5, 5); await page.waitForTimeout(5600);
    asked = 0;
    const slow = await clickToDrawn();
    assert(slow >= 350, "a read held for 6 s was used: the link drew in " + slow + " ms, under the 400 ms the read takes");
    // A change made after the rest: its push drops the answer held, so the click reads the task again and shows it.
    // (The pointer is moved off the row first: a list redrawn under it would rest on the new row and read again by itself.)
    await page.evaluate(() => { location.hash = "#/"; }); await page.waitForSelector(row);
    delay = 0; asked = 0;
    await page.hover(row); await page.waitForTimeout(500);
    assert(asked === 1, "the rest did not start a read: " + asked);
    await page.mouse.move(5, 5);
    const file = path.join(DIR, ".dfs", "items", "W9.md");
    fs.writeFileSync(file, fs.readFileSync(file, "utf8").replace(/^(### W9\.1 · ).*$/m, "$1Changed after the rest"));
    await page.waitForTimeout(3500);      // the watcher announces it and the page hears
    await page.evaluate(() => document.querySelector("#view button.item[data-act=task][data-id=W9]").click());
    try { await page.waitForFunction(() => document.body.textContent.includes("Changed after the rest"), null, { timeout: 5000 }); }
    catch (e) { assert(false, "a change made after the pointer rested on the row was hidden by the read held from before it"); }
    await ctx.close();
  },
  // A link to a task does not wait for the task's read to show the task: the header (goal, why, status) is drawn at once from the
  // list the page holds, and the nodes draw over it when the read lands. The read is held for 400 ms and the click has no rest,
  // so only a header drawn from held state can be on screen within a frame or two.
  async nav_head_first(b) {
    const ctx = await b.newContext({ ...DESKTOP });
    const page = await ctx.newPage();
    PAGES.push(page);
    let fail = false;
    await page.route(u => new URL(u).pathname === "/api/task/W9", r => fail
      ? r.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ error: "boom" }) })
      : setTimeout(() => r.continue().catch(() => {}), 400));
    await page.goto(URL_ + "#/");
    const row = "#view button.item[data-act=task][data-id=W9]";
    await page.waitForSelector(row);
    await page.waitForTimeout(500);
    const goal = await page.$eval(row + " .goal", e => e.textContent.trim());
    const seen = await page.evaluate(() => new Promise((resolve, reject) => {
      const t0 = performance.now(); document.querySelector("#view button.item[data-act=task][data-id=W9]").click();
      const tick = () => {
        const h = document.querySelector("#view .head h2");
        if (h && !document.querySelector("#view .row")) return resolve({ ms: Math.round(performance.now() - t0), goal: h.textContent.trim(), wait: !!document.querySelector("#view .wait"), title: document.querySelector("#title").textContent });
        if (performance.now() - t0 > 8000) return reject(new Error("no header before the nodes"));
        requestAnimationFrame(tick);
      };
      tick();
    })).catch(e => assert(false, e.message));
    assert(seen.ms < 200, "the header took " + seen.ms + " ms to draw: it waited for the task's read");
    assert(seen.wait, "the header was drawn without a loading mark, so it reads as the whole task");
    assert(seen.title.startsWith("W9"), "the title did not name the task before its read landed: " + seen.title);
    assert(goal && seen.goal.includes(goal.slice(0, 20)), "the header showed a different goal: " + seen.goal);
    // The whole task then draws over it, with its nodes and no loading mark.
    await page.waitForFunction(() => document.querySelector("#view .row") && !document.querySelector("#view .wait"), null, { timeout: 8000 });
    // A read that fails leaves the error where the header was, not the header alone.
    await page.evaluate(() => { location.hash = "#/"; });
    await page.waitForSelector(row);
    fail = true;
    await page.evaluate(() => document.querySelector("#view button.item[data-act=task][data-id=W9]").click());
    try { await page.waitForSelector("#view .wait[role=alert]", { timeout: 8000 }); }
    catch (e) { assert(false, "a failed task read left the header with no error"); }
    await ctx.close();
  },
  // A page whose first reads failed shows "Could not load", then draws once its stream connects, with no Retry.
  // The task route reads /api/task/<id> and /api/work (not /api/state). Two cases: every read fails, so the page holds no
  // number to ask `?since=` from; and only the work fails, which the task does not wait on: it draws from its own read.
  async push_failed_load(b) {
    for (const [name, broken] of [["every read", /\/api\/(task|work|state)/], ["the work only", /\/api\/work/]]) {
      const ctx = await b.newContext({ ...PHONE });
      const page = await ctx.newPage();
      PAGES.push(page);
      let fail = true; const since = [];
      // The server answers again once the stream asks to connect, so the read that follows it cannot meet a failure.
      // The alert is recorded as it is drawn: it is gone again when the page reads and draws, and has no height here
      // (a one-line message where no font is installed), so it cannot be waited on as visible.
      await page.addInitScript(() => { window.__alert = false; new MutationObserver(() => { if (document.querySelector("#view .wait[role=alert]")) window.__alert = true; }).observe(document, { childList: true, subtree: true }); });
      await page.route(u => broken.test(new URL(u).pathname), r => fail ? r.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ error: "boom" }) }) : r.continue());
      page.on("request", r => { const u = new URL(r.url()); if (u.pathname === "/api/events") { since.push(u.searchParams.get("since")); fail = false; } });
      await page.goto(URL_ + "#/t/W9");
      try { await page.waitForSelector("#view .row", { timeout: 8000 }); }
      catch (e) { assert(false, name + ": the page stayed on Could not load after its stream connected (since " + JSON.stringify(since) + ")"); }
      if (name === "the work only") {
        // The work read only decorates a task, so its failure leaves the task drawn and says nothing.
        assert(!(await page.evaluate(() => window.__alert)), name + ": a failed work read stopped the task from drawing");
        await ctx.close(); continue;
      }
      assert(await page.evaluate(() => window.__alert), name + ": the page never showed Could not load, so the case did not happen");
      assert(since.includes("0"), name + ": the stream of a page that failed to load never asked since=0 (" + JSON.stringify(since) + ")");
      await ctx.close();
    }
  },
  async reorder(b) {
    const { page, errors } = await open(b, PHONE);
    const box = sel => boxOf(page, sel);
    const ids = () => page.$$eval(".item .iid", es => es.map(e => e.textContent.trim()));
    const before = await ids();
    assert(before.length >= 3 && !(await page.$(".moves")), "the list has no moves until Reorder is on");
    await page.click("[data-act=reorder]");
    await page.waitForSelector(".moves");
    same(await page.$$eval(".moves .btn, .grip", es => es.filter(e => e.getBoundingClientRect().height < 44 || e.getBoundingClientRect().width < 44).length), 0, "every move and grip is tap-sized");
    // a row is short: its reason line is not drawn, and its goal and tags take one line each (two 44px lines of moves at most, plus padding)
    same(await page.$$eval(".item.reorder .why", es => es.filter(e => getComputedStyle(e).display !== "none").length), 0, "no Reorder row draws its reason line");
    same(await page.$$eval(".item.reorder", es => es.filter(e => e.getBoundingClientRect().height > 190).length), 0, "no Reorder row is taller than 190px");
    same(await page.$$eval(".item.reorder", es => es.filter(e => !e.title.includes(e.querySelector(".goal").textContent)).length), 0, "a row's title carries its whole goal, which the row may cut");
    assert(!(await page.$("[data-move=up], [data-move=down], [data-move=out], [data-move=in]")), "up, down, out and in buttons are gone");
    assert(!(await page.$("button.item")), "a row is not a button while the moves are on it");
    // the grip sits at the right edge of its row
    const edge = await page.$eval(`[data-grip=${before[0]}]`, g => { const r = g.getBoundingClientRect(), row = g.closest("[data-row]").getBoundingClientRect(); return row.right - r.right; });
    assert(edge >= 0 && edge < 20, "the grip is at the row's right edge, " + edge + "px in");
    // drag the first row down past the middle of the second: it lands after it
    const grip = await box(`[data-grip=${before[0]}]`);
    const second = await box(`[data-row=${before[1]}]`);
    await page.mouse.move(grip.x + grip.width / 2, grip.y + grip.height / 2);
    await page.mouse.down();
    await page.mouse.move(grip.x + grip.width / 2, second.y + second.height * 0.9, { steps: 6 });
    assert(await page.$(".item.drop-before, .item.drop-after"), "a line shows where it will land");
    if (process.env.DFS_SHOT) await page.screenshot({ path: process.env.DFS_SHOT });
    await page.mouse.up();
    await page.waitForFunction(first => document.querySelector(".item .iid").textContent.trim() !== first, before[0], { timeout: 8000 });
    await page.waitForFunction(() => !document.querySelector(".item.pending"), null, { timeout: 8000 });
    assert(fs.existsSync(path.join(DIR, ".dfs", "order.md")), "the drag is written to order.md");
    same((await ids()).slice(0, 2).join(), [before[1], before[0]].join(), "the dragged task now follows the one it was dropped past");
    assert(!(await page.$(".item.dragging, .item.drop-after, .item.drop-before")), "the drag leaves no marks");
    // dropped where it started, nothing moves
    const g2 = await box(`[data-grip=${before[0]}]`);
    await page.mouse.move(g2.x + g2.width / 2, g2.y + g2.height / 2);
    await page.mouse.down(); await page.mouse.move(g2.x + g2.width / 2, g2.y + g2.height / 2 + 4, { steps: 2 }); await page.mouse.up();
    same((await ids()).slice(0, 2).join(), [before[1], before[0]].join(), "a drag that ends where it began changes nothing");
    // without a pointer, the focused grip moves on the arrow keys
    await page.focus(`[data-grip=${before[0]}]`);
    await page.keyboard.press("ArrowUp");
    await page.waitForFunction(first => document.querySelector(".item .iid").textContent.trim() === first, before[0], { timeout: 8000 });
    same(await page.evaluate(() => document.activeElement.dataset.grip), before[0], "the grip keeps focus after the key moves the row");
    await page.keyboard.press("ArrowUp");
    await page.waitForSelector("#toast.err");
    assert((await page.textContent("#toast")).includes("first"), "a refused move says why");
    // the right arrow nests the row under the task below it on the screen, and the left arrow lifts it out again
    const depth = id => page.evaluate(i => S.state.items.find(x => x.id === i).depth, id);
    same(await depth(before[0]), 0, "the top row starts at the root");
    await page.focus(`[data-grip=${before[0]}]`);
    await page.keyboard.press("ArrowRight");
    await page.waitForFunction(i => S.state.items.find(x => x.id === i).depth === 1 && !S.inflight, before[0], { timeout: 8000 });
    await page.keyboard.press("ArrowLeft");
    await page.waitForFunction(i => S.state.items.find(x => x.id === i).depth === 0 && !S.inflight, before[0], { timeout: 8000 });
    // a drag sideways with no gap chosen does the same: right nests it, left lifts it out
    for (const [dx, want] of [[60, 1], [-60, 0]]) {
      const g = await box(`[data-grip=${before[0]}]`);
      await page.mouse.move(g.x + g.width / 2, g.y + g.height / 2);
      await page.mouse.down(); await page.mouse.move(g.x + g.width / 2 + dx, g.y + g.height / 2, { steps: 4 }); await page.mouse.up();
      await page.waitForFunction(([i, d]) => S.state.items.find(x => x.id === i).depth === d && !S.inflight, [before[0], want], { timeout: 8000 });
    }
    await page.click("[data-act=reorder]");
    assert(await page.$("button.item") && !(await page.$(".moves")), "switching Reorder off restores the rows");
    same(errors.filter(e => !/status of 409/.test(e)), [], "no page errors but the refused move's 409");
  },

  // A drop is drawn where it landed, marked as saving, while the server is still writing; a refused one is put back.
  async reorderpending(b) {
    const { page, errors } = await open(b, PHONE);
    const ids = () => page.$$eval(".item .iid", es => es.map(e => e.textContent.trim()));
    const before = await ids();
    await page.click("[data-act=reorder]");
    await page.waitForSelector(".moves");
    const box = sel => boxOf(page, sel);
    const drag = async () => {
      const grip = await box(`[data-grip=${before[0]}]`);
      const second = await box(`[data-row=${before[1]}]`);
      await page.mouse.move(grip.x + grip.width / 2, grip.y + grip.height / 2);
      await page.mouse.down();
      await page.mouse.move(grip.x + grip.width / 2, second.y + second.height * 0.9, { steps: 6 });
      await page.mouse.up();
    };
    // the reply is held back: the new order and the mark are already on the page
    let release; const held = new Promise(r => { release = r; });
    await page.route("**/api/order", async r => { await held; await r.continue(); });
    await drag();
    await page.waitForSelector(".item.pending");
    same((await ids()).slice(0, 2).join(), [before[1], before[0]].join(), "the dropped row is drawn in its new place before the server answers");
    same(await page.$eval(".item.pending .iid", e => e.textContent.trim()), before[0], "the dropped row is the one marked");
    assert((await page.textContent(".item.pending")).includes("saving"), "the mark says it is saving");
    if (process.env.DFS_SHOT) await page.screenshot({ path: process.env.DFS_SHOT });
    assert(!(await page.$(".item.dragging")), "the drop leaves no drag marks");
    release();
    await page.waitForFunction(() => !document.querySelector(".item.pending"), null, { timeout: 8000 });
    same((await ids()).slice(0, 2).join(), [before[1], before[0]].join(), "the written order is the one that was drawn");
    await page.unroute("**/api/order");
    // a list render that lands while a move is being written does not draw over it, and the reply still wins
    let release3; const held3 = new Promise(r => { release3 = r; });
    await page.route("**/api/order", async r => { await held3; await r.continue(); });
    await page.focus(`[data-grip=${before[0]}]`);
    await page.keyboard.press("ArrowUp");
    await page.waitForSelector(".item.pending");
    same((await ids()).slice(0, 2).join(), [before[0], before[1]].join(), "the nudge is drawn before the server answers");
    await page.evaluate(() => render(false));
    await page.waitForFunction(() => S.stale, null, { timeout: 8000 });
    same((await ids()).slice(0, 2).join(), [before[0], before[1]].join(), "a list read that lands mid-write leaves the drawn order alone");
    assert(await page.$(".item.pending"), "and the saving mark stays");
    release3();
    await page.waitForFunction(() => !document.querySelector(".item.pending") && !S.stale, null, { timeout: 8000 });
    same((await ids()).slice(0, 2).join(), [before[0], before[1]].join(), "the written order stands once the write is done");
    await page.unroute("**/api/order");
    // break has no preview, but the row says it is saving all the same
    for (const act of ["break", "break"]) {
      let rel; const hold = new Promise(r => { rel = r; });
      await page.route("**/api/order", async r => { await hold; await r.continue(); });
      await page.click(`[data-row=${before[1]}] [data-move=${act}]`);
      await page.waitForSelector(".item.pending");
      same(await page.$eval(".item.pending .iid", e => e.textContent.trim()), before[1], act + " marks the row it moves");
      assert((await page.textContent(".item.pending")).includes("saving"), act + " says it is saving");
      rel();
      await page.waitForFunction(() => !document.querySelector(".item.pending"), null, { timeout: 8000 });
      await page.unroute("**/api/order");
    }
    // and back to the order the refused drag below starts from
    await page.focus(`[data-grip=${before[0]}]`);
    await page.keyboard.press("ArrowDown");
    await page.waitForFunction(first => document.querySelector(".item .iid").textContent.trim() === first && !document.querySelector(".item.pending"), before[1], { timeout: 8000 });
    // refused: the order comes back and the reason is told
    await page.route("**/api/order", r => r.fulfill({ status: 409, contentType: "application/json", body: JSON.stringify({ error: "it cannot go there" }) }));
    const g = await box(`[data-grip=${before[0]}]`);
    const first = await box(`[data-row=${before[1]}]`);
    await page.mouse.move(g.x + g.width / 2, g.y + g.height / 2);
    await page.mouse.down();
    await page.mouse.move(g.x + g.width / 2, first.y + first.height * 0.2, { steps: 6 });
    await page.mouse.up();
    await page.waitForSelector("#toast.err");
    await page.waitForFunction(() => !document.querySelector(".item.pending"), null, { timeout: 8000 });
    same((await ids()).slice(0, 2).join(), [before[1], before[0]].join(), "a refused move puts the order back");
    // refused and the list cannot be read back: the list from before the move is drawn, and the toast says it may be stale
    await page.route("**/api/state", r => r.abort());
    await page.evaluate(() => { document.querySelector("#toast").className = ""; });
    await page.evaluate(id => { moveTask(id, "up"); }, before[0]);
    await page.waitForFunction(() => /out of date/.test(document.querySelector("#toast").textContent), null, { timeout: 8000 });
    await page.waitForFunction(() => !document.querySelector(".item.pending"), null, { timeout: 8000 });
    same((await ids()).slice(0, 2).join(), [before[1], before[0]].join(), "a refused move whose list cannot be read back still draws the old order");
    await page.unroute("**/api/state");
    // a move made while a refused one is being read back is not drawn over by the read-back
    // let the page settle first: the server's push for the earlier writes makes list reads of its own, and only the read-back that follows the refusal is held
    await page.waitForFunction(() => !S.inflight && !S.stale && !document.querySelector(".item.pending"), null, { timeout: 8000 });
    await page.waitForTimeout(400);
    let readBack, readSeen, sendLast;
    let refused = false, held1 = false, writes = 0;
    const readGate = new Promise(r => { readBack = r; }), lastGate = new Promise(r => { sendLast = r; });
    const readHeld = new Promise(r => { readSeen = r; });
    await page.route("**/api/state", async r => {
      if (!refused || held1) return r.continue();
      held1 = true; readSeen();
      await readGate; await r.continue();
    });
    await page.route("**/api/order", async r => {
      if (writes++ === 0) { refused = true; return r.fulfill({ status: 409, contentType: "application/json", body: JSON.stringify({ error: "it cannot go there" }) }); }
      await lastGate; await r.continue();
    });
    await page.evaluate(id => { moveTask(id, "up"); }, before[0]);   // called, not pressed: a list render between a focus and a key would drop the key
    await within(readHeld, "the refused move's list was not read back");
    same(await page.evaluate(() => S.inflight), 1, "the refused move's list is being read back");
    await page.evaluate(id => { moveTask(id, "up"); }, before[2]);
    const drawnNow = (await ids()).slice(0, 3).join();
    same(drawnNow, [before[0], before[2], before[1]].join(), "the move made during the read-back is drawn at once");
    readBack();
    // the read-back is done when only the second move is left in flight
    await page.waitForFunction(() => S.inflight === 1, null, { timeout: 8000 });
    same((await ids()).slice(0, 3).join(), drawnNow, "the late read-back does not draw the old place over it");
    assert(await page.$(`.item.pending [data-grip=${before[2]}], .item.pending .iid`), "and the row is still marked saving");
    sendLast();
    await page.waitForFunction(() => !document.querySelector(".item.pending") && !S.inflight, null, { timeout: 8000 });
    await page.unroute("**/api/state");
    await page.unroute("**/api/order");
    // a move made during a read-back and answered before the read lands is not drawn over by it either: its reply is the list
    await page.waitForFunction(() => !S.inflight && !S.stale && !document.querySelector(".item.pending"), null, { timeout: 8000 });
    await page.waitForTimeout(400);
    let firstRead, laterReads, readSeen2;
    let refused2 = false, held2 = false, writes2 = 0;
    const gateA = new Promise(r => { firstRead = r; }), gateB = new Promise(r => { laterReads = r; });
    const seen2 = new Promise(r => { readSeen2 = r; });
    await page.route("**/api/state", async r => {
      if (!refused2) return r.continue();
      if (!held2) { held2 = true; readSeen2(); await gateA; return r.continue(); }
      await gateB; await r.continue();   // the push for the second move's write makes a read of its own, held so the page's own choice shows
    });
    await page.route("**/api/order", async r => {
      if (writes2++ === 0) { refused2 = true; return r.fulfill({ status: 409, contentType: "application/json", body: JSON.stringify({ error: "it cannot go there" }) }); }
      await r.continue();
    });
    const cur2 = await ids();
    await page.evaluate(id => { moveTask(id, "up"); }, cur2[1]);
    await within(seen2, "the refused move's list was not read back (second time)");
    await page.evaluate(id => { moveTask(id, "up"); }, cur2[2]);
    await page.waitForFunction(() => S.inflight === 1 && !document.querySelector(".item.pending"), null, { timeout: 8000 });
    const truth = (await (await page.request.get(URL_ + "/api/state")).json()).items.map(x => x.id).slice(0, 3).join();
    same((await ids()).slice(0, 3).join(), truth, "the reply to a move made during a read-back is drawn once it lands");
    firstRead();
    await page.waitForFunction(() => !S.inflight, null, { timeout: 8000 });
    same((await ids()).slice(0, 3).join(), truth, "the read that began before that move does not draw over its reply");
    laterReads();
    await page.waitForFunction(() => !S.stale, null, { timeout: 8000 });
    same((await ids()).slice(0, 3).join(), truth, "and the list stands once the later reads land");
    await page.unroute("**/api/state");
    await page.unroute("**/api/order");
    // two moves of one row in flight: the mark stays until the second is written, not just the first
    const gates = []; let calls = 0;
    await page.route("**/api/order", async r => { await gates[calls++]; await r.continue(); });
    let open1, open2; gates.push(new Promise(r => { open1 = r; }), new Promise(r => { open2 = r; }));
    await page.focus(`[data-grip=${before[0]}]`);
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press("ArrowUp");
    await page.waitForFunction(() => S.inflight === 2, null, { timeout: 8000 });
    // moves made back to back can reach the server in either order, so the second is not sent until the first is answered
    await page.waitForTimeout(300);
    same(calls, 1, "the second move is not sent while the first is unanswered");
    open1();
    await page.waitForFunction(() => S.inflight === 1, null, { timeout: 8000 });
    assert(await page.$(".item.pending"), "the row is still marked saving while its second move is unwritten");
    for (let i = 0; i < 80 && calls < 2; i++) await page.waitForTimeout(50);
    same(calls, 2, "the second move is sent once the first is answered");
    open2();
    await page.waitForFunction(() => !document.querySelector(".item.pending") && !S.inflight, null, { timeout: 8000 });
    await page.unroute("**/api/order");
    // a move still being written when the reader goes to Chats does not put the task list's state over the chats view's
    const cur = await ids();
    let open3; const gate3 = new Promise(r => { open3 = r; });
    await page.route("**/api/order", async r => { await gate3; await r.continue(); });
    await page.focus(`[data-grip=${cur[0]}]`);
    await page.keyboard.press("ArrowDown");
    await page.waitForFunction(() => S.inflight === 1, null, { timeout: 8000 });
    await page.evaluate(() => { location.hash = "#/chats"; });
    await page.waitForFunction(first => route().view === "chats" && S.chats && S.state.items[0].id === first, cur[0], { timeout: 8000 });
    await page.route("**/api/state", r => r.abort());   // the chats view's own poll cannot replace the state being judged
    await page.evaluate(() => { S.state = { ...S.state, loadedByChats: true }; });
    open3();
    await page.waitForFunction(() => !S.inflight, null, { timeout: 8000 });
    assert(await page.evaluate(() => S.state.loadedByChats), "a late reply does not overwrite the chats view's state");
    await page.unroute("**/api/state");
    await page.unroute("**/api/order");
    same(errors.filter(e => !/status of 409|Failed to load resource/.test(e)), [], "no page errors but the 409 and the aborted reads");
  },

  // A root-level nudge onto or across a break is drawn where the server puts it: a break is a sibling at the root.
  async reorderbreak(b) {
    const { page, errors } = await open(b, PHONE);
    const ids = () => page.$$eval(".item .iid", es => es.map(e => e.textContent.trim()));
    const all = await ids();
    const [a, c, ...tail] = all;
    // the ids are in screen order, the work order upside down: the file lists them last first, with the break under the task it holds
    fs.writeFileSync(path.join(DIR, ".dfs", "order.md"), `${tail.reverse().map(t => `- ${t}\n`).join("")}- ${c}\n\n---\n\n- ${a}\n`);
    await page.reload();
    await page.waitForSelector(".item");
    // the list as drawn: each task id, and "|" where a break is
    const shape = () => page.$$eval("#view .item, #view .break", es => es.map(e => e.classList.contains("break") ? "|" : e.querySelector(".iid").textContent.trim()).join(" "));
    same((await shape()).split(" ").slice(0, 3).join(" "), `${a} | ${c}`, "the break is drawn between the first two tasks");
    await page.click("[data-act=reorder]");
    await page.waitForSelector(".moves");
    let release; const held = new Promise(r => { release = r; });
    await page.route("**/api/order", async r => { await held; await r.continue(); });
    // up: the task under the break steps across it, to the end of the segment above
    await page.focus(`[data-grip=${c}]`);
    await page.keyboard.press("ArrowUp");
    await page.waitForSelector(".item.pending");
    const drawn = await shape();
    same(drawn.split(" ").slice(0, 3).join(" "), `${a} ${c} |`, "up across the break is drawn with the task above the break");
    release();
    await page.waitForFunction(() => !document.querySelector(".item.pending"), null, { timeout: 8000 });
    same(await shape(), drawn, "the written order is the one that was drawn");
    await page.unroute("**/api/order");
    // down: back onto the break's far side, and the same again
    let release2; const held2 = new Promise(r => { release2 = r; });
    await page.route("**/api/order", async r => { await held2; await r.continue(); });
    await page.focus(`[data-grip=${c}]`);
    await page.keyboard.press("ArrowDown");
    await page.waitForSelector(".item.pending");
    const back = await shape();
    same(back.split(" ").slice(0, 3).join(" "), `${a} | ${c}`, "down across the break is drawn with the task below the break");
    release2();
    await page.waitForFunction(() => !document.querySelector(".item.pending"), null, { timeout: 8000 });
    same(await shape(), back, "the written order is the one that was drawn, going down");
    same(errors, [], "no page errors");
  },

  // A drag can land either side of a break: the gap just above it is the end of the segment above, and the gap just under it
  // the start of the one below, so the task beside a break crosses it by one gap, and any task reaches the end of a segment.
  async reorderbreakdrag(b) {
    // a phone tall enough to hold the list: no drag reaches an edge where the list scrolls (the plus button is not drawn in reorder mode, so it never covers a grip)
    const { page, errors } = await open(b, { ...PHONE, viewport: { width: PHONE.viewport.width, height: 1400 } });
    const ids = () => page.$$eval(".item .iid", es => es.map(e => e.textContent.trim()));
    const [a, c, d, e, ...tail] = await ids();
    // the ids are in screen order, the work order upside down: the file lists them last first
    fs.writeFileSync(path.join(DIR, ".dfs", "order.md"), `${tail.reverse().map(t => `- ${t}\n`).join("")}- ${e}\n- ${d}\n\n---\n\n- ${c}\n- ${a}\n`);
    await page.reload();
    await page.waitForSelector(".item");
    const shape = () => page.$$eval("#view .item, #view .break", es => es.map(e => e.classList.contains("break") ? "|" : e.querySelector(".iid").textContent.trim()).slice(0, 5).join(" "));
    same(await shape(), `${a} ${c} | ${d} ${e}`, "the break is drawn after the first two tasks");
    await page.click("[data-act=reorder]");
    await page.waitForSelector(".moves");
    const box = sel => page.$eval(sel, el => { const r = el.getBoundingClientRect(); return { x: r.x, y: r.y, width: r.width, height: r.height }; });
    // hold the task's grip and let go at `frac` of the way down the break's row
    const drag = async (id, frac, line) => {
      // the list still: the one the last drop pushed may be redrawn after its reply
      for (let was = null, now; was !== (now = await page.$eval("#view .break", e => e.getBoundingClientRect().top)); was = now) await page.waitForTimeout(200);
      const grip = await box(`[data-grip=${id}]`), fence = await box("#view .break");
      await page.mouse.move(grip.x + grip.width / 2, grip.y + grip.height / 2);
      await page.mouse.down();
      await page.mouse.move(grip.x + grip.width / 2, fence.y + fence.height * frac, { steps: 6 });
      // a pointermove is delivered on the next frame, so the line the last step draws comes after the move resolves
      await page.waitForSelector(line, { timeout: 2000 }).catch(() => null);
      const shown = await page.$$eval(".drop-before, .drop-after", es => es.map(e => e.dataset.row + "." + e.className.match(/drop-\w+/)[0]).join() || "no line");
      assert(await page.$(line), `holding ${id} at ${frac} of the break shows ${line}, not ${shown}`);
      await page.mouse.up();
      await page.waitForFunction(() => !document.querySelector(".item.pending"), null, { timeout: 8000 });
    };
    // the first task under the break, let go just above it: the last task of the segment above
    await drag(d, 0.25, `[data-row=${c}].drop-after`);
    same(await shape(), `${a} ${c} ${d} | ${e}`, "dragged up to just above the break, the task ends the segment above it");
    if (process.env.DFS_SHOT) { const f = await box("#view .break"); await page.screenshot({ path: process.env.DFS_SHOT, clip: { x: 0, y: Math.max(0, f.y - 420), width: PHONE.viewport.width, height: 640 } }); }
    // and back, let go just under it: the first task of the segment below
    await drag(d, 0.75, `[data-row=${e}].drop-before`);
    same(await shape(), `${a} ${c} | ${d} ${e}`, "dragged down to just under the break, the task starts the segment below it");
    // a task further down reaches the end of the segment above in one drag
    await drag(e, 0.25, `[data-row=${c}].drop-after`);
    same(await shape(), `${a} ${c} ${e} | ${d}`, "a task from lower down lands at the end of the segment above the break");
    same(errors, [], "no page errors");
  },

  // Switching Reorder on or off keeps the list where the reader was: the rows grow a strip of moves, and the row
  // at the top of the screen stays at the top of the screen instead of the page keeping its offset into new content.
  async reorderkeepsscroll(b) {
    for (let n = 20; n < 32; n++) fs.writeFileSync(path.join(DIR, ".dfs", "items", `W${n}.md`), `# W${n} · Task ${n}\n\n## Goal\n\nTask ${n} is here to make the list long enough to scroll.\n\n## Tree\n`);
    const { page, errors } = await open(b, PHONE);
    const top = () => page.evaluate(() => {
      const r = [...document.querySelectorAll("#view [data-id], #view [data-row]")].find(e => e.getBoundingClientRect().bottom > 1);
      return { id: r.dataset.row || r.dataset.id, y: Math.round(r.getBoundingClientRect().top) };
    });
    await page.evaluate(() => window.scrollTo(0, 600));
    const scrolled = await page.evaluate(() => window.scrollY);
    assert(scrolled > 100, "the list scrolls on a phone, got " + scrolled);
    const was = await top();
    await page.click("[data-act=reorder]");
    await page.waitForSelector(".moves");
    const on = await top();
    if (process.env.DFS_SHOT) await page.screenshot({ path: process.env.DFS_SHOT });
    same(on.id, was.id, "the row at the top of the screen is the same row in Reorder");
    assert(Math.abs(on.y - was.y) <= 2, `and it has not moved on screen: ${was.y} then ${on.y}`);
    await page.click("[data-act=reorder]");
    await page.waitForSelector("button.item");
    const off = await top();
    same(off.id, was.id, "the row at the top of the screen is the same row when Reorder is switched off");
    assert(Math.abs(off.y - was.y) <= 2, `and it has not moved on screen: ${was.y} then ${off.y}`);
    same(errors, [], "no page errors");
  },

  // A pull from the top bar reloads the page; in Reorder, with the list scrolled, it comes back in Reorder at the same place,
  // and a plain reload after that does not keep Reorder.
  async reorderpullkeepsscroll(b) {
    for (let n = 20; n < 32; n++) fs.writeFileSync(path.join(DIR, ".dfs", "items", `W${n}.md`), `# W${n} · Task ${n}\n\n## Goal\n\nTask ${n} is here to make the list long enough to scroll.\n\n## Tree\n`);
    const { page, errors } = await open(b, { viewport: { width: 360, height: 640 }, hasTouch: true, isMobile: true });
    const cdp = await page.context().newCDPSession(page);
    const touch = (type, x, y) => cdp.send("Input.dispatchTouchEvent", { type, touchPoints: type === "touchEnd" ? [] : [{ x, y }] });
    const top = () => page.evaluate(() => {
      const r = [...document.querySelectorAll("#view [data-id], #view [data-row]")].find(e => e.getBoundingClientRect().bottom > 1);
      return { id: r.dataset.row || r.dataset.id, y: Math.round(r.getBoundingClientRect().top) };
    });
    await page.click("[data-act=reorder]");
    await page.waitForSelector(".moves");
    await page.evaluate(() => window.scrollTo(0, 600)); await page.waitForTimeout(300);
    const was = await top(), y = await page.evaluate(() => window.scrollY);
    assert(y > 100, "the list scrolls in Reorder, got " + y);
    await page.evaluate(() => { window.__alive = true; });
    const bar = await boxOf(page, "#bar"), x = bar.x + bar.width / 2, y0 = bar.y + bar.height / 2;
    await touch("touchStart", x, y0);
    for (let d = 10; d <= 1200; d += 10) { await touch("touchMove", x, y0 + d); await page.waitForTimeout(8); }
    await touch("touchEnd");
    await page.waitForFunction(() => window.__alive === undefined); await page.waitForSelector(".moves");
    await page.waitForTimeout(400);
    const now = await top();
    same(now.id, was.id, "after the pull the row at the top of the screen is the same row");
    assert(Math.abs(now.y - was.y) <= 2, `and it has not moved on screen: ${was.y} then ${now.y}`);
    await page.reload(); await page.waitForSelector("button.item");
    assert(!(await page.$(".moves")), "a plain reload after it is out of Reorder again");
    same(errors, [], "no page errors");
  },

  // All in the bar leaves Reorder: pressed in reorder mode, and from the Chats screen after Reorder was on.
  async allleavesreorder(b) {
    const { page, errors } = await open(b, PHONE);
    const all = "#tabs [data-act=all][aria-current=page]";
    await page.click("[data-act=reorder]");
    await page.waitForSelector(".moves");
    await page.click("#tabs [data-act=all]");
    await page.waitForSelector("button.item");
    assert(!(await page.$(".moves")), "All takes the list out of Reorder");
    assert(await page.$(all), "All is current after it");
    await page.click("[data-act=reorder]");
    await page.waitForSelector(".moves");
    await page.click("#tabs [data-tab=chats]");
    await page.waitForFunction(() => !document.querySelector(".moves"));
    await page.click("#tabs [data-act=all]");
    await page.waitForSelector("button.item");
    assert(!(await page.$(".moves")), "All from Chats shows the list out of Reorder");
    assert(await page.$(all), "All is current after coming from Chats");
    same(errors, [], "no page errors");
  },

  // All and Reorder pressed from the Chats screen take you back to the list.
  async barfromchats(b) {
    const { page, errors } = await open(b, PHONE);
    for (const sel of ["#tabs [data-act=all]", "#tabs [data-act=reorder]"]) {
      await page.click("#tabs [data-tab=chats]");
      await page.waitForFunction(() => !document.querySelector(".item"));
      await page.click(sel);
      await page.waitForFunction(() => location.hash === "" || location.hash === "#/");
      assert(await page.$("#tabs [data-act=all]"), `${sel} from Chats leaves the list bar showing`);
    }
    // The loop left Reorder on; from Chats, pressing Reorder opens the list in Reorder, not out of it.
    await page.waitForSelector(".moves");
    await page.click("#tabs [data-tab=chats]");
    await page.waitForFunction(() => !document.querySelector(".item"));
    await page.click("#tabs [data-act=reorder]");
    await page.waitForFunction(() => location.hash === "" || location.hash === "#/");
    assert(await page.$(".moves"), "Reorder from Chats, with Reorder already on, opens the list in Reorder");
    assert(await page.$("#tabs [data-act=reorder][aria-current=page]"), "the Reorder cell is current");
    same(errors, [], "no page errors");
  },

  // A task a chain is running on says so, and so does the one the work takes next: on its list row and on its own screen.
  async worktags(b) {
    const ctx = await b.newContext({ ...PHONE });
    const page = await ctx.newPage(); PAGES.push(page);
    const errors = [];
    page.on("pageerror", e => errors.push(String(e)));
    await page.route("**/api/state", async route => {
      const body = await (await route.fetch()).json();
      for (const it of body.items) { it.running = it.id === "W3" ? "run 2/5" : ""; it.next = it.id === "W2"; }
      await route.fulfill({ json: body });
    });
    await page.route("**/api/work", async route => {
      const body = await (await route.fetch()).json();
      await route.fulfill({ json: { ...body, enabled: true, live: [{ item: "W3", progress: "run 2/5" }], next: "W2" } });
    });
    await page.goto(URL_);
    await page.waitForSelector(".item");
    const tags = id => page.$$eval(`.item[data-id=${id}] .tag`, els => els.map(e => e.textContent));
    assert((await tags("W3")).includes("running run 2"), "the running task's row says so");
    assert((await tags("W2")).includes("next"), "the next task's row says so");
    assert(!(await tags("W3")).includes("next") && !(await tags("W2")).some(t => /^running/.test(t)), "and no other row does");
    await page.click(".item[data-id=W3]");
    await page.waitForSelector(".worktags");
    same(await page.textContent(".worktags"), "running run 2", "the task's own screen says it is running");
    await page.goto(URL_ + "/#/t/W2");
    await page.waitForFunction(() => document.querySelector(".worktags")?.textContent === "next");
    same(errors, [], "no page errors");
    await ctx.close();
  },

  // A new task from the plus button, and the title renamed by clicking it.
  async newtask(b) {
    const { page, errors } = await open(b, PHONE);
    const btn = await page.$eval("[data-act=newtask]", e => { const r = e.getBoundingClientRect(), t = document.querySelector("#tabs").getBoundingClientRect(); return { h: r.height, fixed: getComputedStyle(e).position === "fixed", right: innerWidth - r.right, aboveTabs: r.bottom <= t.top, low: r.top > innerHeight / 2 }; });
    assert(btn.h >= 44 && btn.fixed && btn.right < 40 && btn.aboveTabs && btn.low, "the button is tap-sized and floats at the bottom right, above the tab bar");
    assert(!(await page.$("#tabs [data-act=newtask]")), "the tab bar has no Add task tab: it is the plus button");
    assert((await page.$eval("[data-act=newtask]", e => e.textContent.trim() + "|" + e.getAttribute("aria-label"))) === "+|Add task", "the button is a plus with an accessible name");
    assert(!(await page.$("[data-act=chat][data-scope=project]")), "the task list has no project chat button");
    // a wide screen has its tab bar at the top: the same plus sits at the bottom right with nothing under it
    const wide = await open(b, DESKTOP);
    const wbtn = await wide.page.$eval("[data-act=newtask]", e => { const r = e.getBoundingClientRect(); return { h: r.height, fixed: getComputedStyle(e).position === "fixed", right: innerWidth - r.right, low: innerHeight - r.bottom < 60, text: e.textContent.trim() }; });
    assert(wbtn.h >= 44 && wbtn.fixed && wbtn.right < 60 && wbtn.low && wbtn.text === "+", "on a wide screen the plus floats at the bottom right");
    await wide.ctx.close();
    // reorder mode has no plus, so it never covers a row's drag grip
    await page.click("[data-act=reorder]");
    await page.waitForSelector(".item.reorder .grip");
    assert(!(await page.$("[data-act=newtask]")), "reorder mode draws no plus button, which would cover a drag grip");
    await page.click("[data-act=all]");
    await page.waitForSelector("[data-act=newtask]");
    await page.click("[data-act=newtask]"); await dialog(page);
    await page.fill("#nn", "Cache the lookups");
    await page.fill("#ng", "Hits above 90%.");
    assert(!(await page.$("dialog textarea[name=todos]")), "the form asks for no first steps: nodes are added to the task after");
    if (process.env.DFS_SHOT) await page.screenshot({ path: process.env.DFS_SHOT });   // for a node's screenshot
    await page.click("dialog button[value=ok]");
    await page.waitForFunction(() => [...document.querySelectorAll(".item .goal")].some(e => /Cache the lookups/.test(e.textContent)), null, { timeout: 8000 });
    assert(!(await page.$(".row")), "creating the task leaves the list open, not the new task");
    // the title is the control: click it to rename
    await page.click("#title .rename"); await dialog(page);
    assert((await page.inputValue("#pn")).length > 0, "the form has the name");
    await page.keyboard.press("Escape");
    assert(!(await page.$("[data-act=rename]:not(#title .rename)")), "there is no second rename button");
    same(errors, [], "no page errors");
  },

  // A task is made a draft from the new-task form's box, and marked a draft and ready again from its own screen.
  async draft(b) {
    const { page, errors } = await open(b, PHONE);
    const tag = id => page.$eval(`.item[data-id=${id}] .meta`, e => /\bdraft\b/.test(e.textContent)).catch(() => null);
    assert((await tag("W3")) === false, "a plain task's row does not say draft");
    await page.click("[data-act=newtask]"); await dialog(page);
    await page.fill("#nn", "Maybe later");
    await page.check("#ndr");
    if (process.env.DFS_UI_SHOTS) await page.screenshot({ path: path.join(process.env.DFS_UI_SHOTS, "draft-form.png") });
    await page.click("dialog button[value=ok]");
    await page.waitForFunction(() => [...document.querySelectorAll(".item")].some(e => /Maybe later/.test(e.textContent) && /\bdraft\b/.test(e.querySelector(".meta").textContent)), null, { timeout: 8000 });
    await task(page, "W3");
    same((await page.textContent("[data-act=draft]")).trim(), "Mark as draft", "an ordinary task offers to be a draft");
    await page.click("[data-act=draft]");
    await page.waitForFunction(() => /ready/.test(document.querySelector("[data-act=draft]")?.textContent || ""), null, { timeout: 8000 });
    if (process.env.DFS_UI_SHOTS) await page.screenshot({ path: path.join(process.env.DFS_UI_SHOTS, "draft-task.png") });
    await toList(page);
    await page.waitForSelector(".item[data-id=W3]");
    assert((await tag("W3")) === true, "the list row says draft once marked");
    assert(await page.$eval(".item[data-id=W3]", e => e.classList.contains("draft") && getComputedStyle(e.querySelector(".tag.draft")).backgroundColor !== "rgba(0, 0, 0, 0)"), "a draft's row is marked and its badge is filled");
    assert(await page.$eval(".item[data-id=W3]", e => getComputedStyle(e, "::before").backgroundImage.includes("gradient")), "a draft's stripe is drawn by its own pseudo-element, which hover does not reset");
    const rowBg = () => page.$eval(".item[data-id=W3]", e => getComputedStyle(e).backgroundColor);
    await page.mouse.move(0, 0);
    const resting = await rowBg();
    await page.hover(".item[data-id=W3]");
    assert((await rowBg()) !== resting, "hovering a draft row repaints it with the hover wash");
    assert(await page.$eval(".item[data-id=W3]", e => getComputedStyle(e, "::before").backgroundImage.includes("gradient") && getComputedStyle(e, "::before").position === "absolute"), "a hovered draft row still draws its stripe");
    if (process.env.DFS_UI_SHOTS) await page.screenshot({ path: path.join(process.env.DFS_UI_SHOTS, "draft-list.png") });
    await task(page, "W3");
    await page.click("[data-act=draft]");
    await page.waitForFunction(() => document.querySelector("[data-act=draft]")?.textContent.trim() === "Mark as draft", null, { timeout: 8000 });
    await toList(page);
    await page.waitForSelector(".item[data-id=W3]");
    assert((await tag("W3")) === false, "marked ready, the row no longer says draft");
    same(errors, [], "no page errors");
  },

  // An artefact named in a raise is linked and served sandboxed: its script cannot reach the API.
  async artefacts(b, ctx0) {
    const { ctx, page, errors } = await open(b, PHONE);
    await task(page, "W9");
    assert((await page.textContent(".arts")).includes("Where the fsync lands"), "the task lists it");
    same(await page.getAttribute(".arts a.from", "href"), "#/t/W9/W9.3", "its tile links to the node whose raise names it");
    assert((await page.textContent(".arts a.from")).includes("W9.3"), "and says which node");
    await page.click(".row.hasraise .main");
    await page.waitForSelector("#sheet.open");
    assert((await page.$$("#sheet a.art")).length >= 1, "the raise links it inline");
    // It opens in this page's own viewer, under the app's bar: an installed app has no browser Back for a bare file.
    await page.click("#sheet a.art >> nth=0");
    await page.waitForSelector("iframe.artview");
    assert(/#\/a\/W9\//.test(page.url()), "the viewer has its own address: " + page.url());
    assert(!(await page.$("a.art[target]")), "no artefact link opens a window of its own");
    const frame = page.frames().find(f => f.url().includes("/artefacts/"));
    await frame.waitForSelector("#r"); await page.waitForTimeout(400);
    same(await frame.title(), "Where the fsync lands", "it opens");
    same(await frame.textContent("#r"), "blocked", "its script could not reach the page's API");
    assert((await page.textContent("#title")).includes("Where the fsync lands"), "the bar names it");
    // Back, in the bar, returns to the screen it was opened from.
    await page.click("#tabs [data-act=up]");
    await page.waitForSelector("#sheet.open");
    assert(!(await page.$("iframe.artview")), "Back leaves the viewer");
    assert(/#\/t\/W9\/W9\.3/.test(page.url()), "and lands on the card it was opened from: " + page.url());
    await page.keyboard.press("Escape"); await page.waitForSelector(".arts");
    // Opened afresh (a reload, a pasted address), Back has no history to use and goes to the task.
    await page.click(".tile >> nth=0");
    await page.waitForSelector("iframe.artview");
    await page.reload(); await page.waitForSelector("iframe.artview");
    await page.click("#tabs [data-act=up]");
    await page.waitForSelector(".arts");
    assert(/#\/t\/W9/.test(page.url()), "after a reload Back goes to the task: " + page.url());
    // An artefact named in a chat reply opens the viewer from inside the modal chat: the chat must give way to it.
    const state = { messages: [{ role: "agent", text: "See 7f3a9c1e-fsync.html for where the fsync lands." }], busy: false, busy_for: 0, live: false, elsewhere: false, note: "" };
    await page.route("**/api/chat/**", r => r.fulfill({ contentType: "application/json", body: JSON.stringify(state) }));
    await page.click("#tabs [data-act=chat]"); await page.waitForSelector("#chat[open] .msg.agent a.art");
    await page.click("#chat a.art");
    await page.waitForSelector("iframe.artview");
    assert(!(await page.$("#chat[open]")), "the chat closes so the viewer shows");
    assert(await page.isVisible("iframe.artview"), "the viewer is on top, not behind the chat");
    await page.click("#tabs [data-act=up]");
    await page.waitForSelector(".arts");
    assert(!(await page.$("iframe.artview")) && /#\/t\/W9/.test(page.url()), "Back from it lands on the task: " + page.url());
    // The browser's own Back, then the same tile again: the page keeps the artefact's key, and the task page has `.hint`
    // lines of its own, so neither may stop the viewer being drawn the second time.
    for (const round of [1, 2]) {
      await page.click(".tile >> nth=0"); await page.waitForSelector("iframe.artview", { timeout: 3000 });
      await page.goBack(); await page.waitForSelector(".arts");
      assert(!(await page.$("iframe.artview")) && /#\/t\/W9$/.test(page.url()), `the browser's Back leaves the viewer (round ${round}): ${page.url()}`);
    }
    same(errors, [], "no page errors");
  },

  // Prose is markdown: `code`, **bold**, links, lists and fences are drawn in a section and a node's
  // card, and what the file holds can never become an element of the page.
  async richtext(b) {
    const f = path.join(DIR, ".dfs", "items", "W9.md");
    let t = fs.readFileSync(f, "utf8");
    t = t.replace("## Background\n\n", "## Background\n\nRead `journal_mode` and **both** [docs](https://example.com/x?a=1&b=2) <script>window.hacked=1</script>\n- first `item`\n- second\n```sh\nsqlite3 a.db '.mode'\n```\n");
    t = t.replace("Create a sessions table", "Create a `sessions` table, **not** a file per session,");
    t = t.replace("Choose the SQLite journal mode", "Choose the `SQLite` journal mode");
    fs.writeFileSync(f, t);
    const { page, errors } = await open(b, PHONE);
    await task(page, "W9");
    same(await page.locator(".line code", { hasText: "SQLite" }).first().textContent(), "SQLite", "a node title draws inline code, markers gone");
    const bg = page.locator("details.sec", { hasText: "Background" });
    if (!(await bg.getAttribute("open"))?.toString().length && (await bg.evaluate(e => !e.open))) await bg.locator("summary").click();
    same(await bg.locator(".body code").first().textContent(), "journal_mode", "inline code");
    same(await bg.locator(".body b").first().textContent(), "both", "bold");
    same(await bg.locator(".body a[href^='https://example.com']").getAttribute("href"), "https://example.com/x?a=1&b=2", "link");
    same(await bg.locator(".body ul.md li").count(), 2, "list items");
    same(await bg.locator(".body pre").textContent(), "sqlite3 a.db '.mode'", "fenced block");
    assert((await bg.textContent()).includes("<script>window.hacked=1</script>"), "markup in the text is shown, not run");
    assert(!(await page.evaluate(() => window.hacked || document.querySelector("#view script"))), "and never becomes an element");
    await page.click(".line:has-text('journal mode')");
    await page.waitForSelector("#sheet.open, #sheet .sheet-body");
    same(await page.locator("#sheet .sheet-body code").first().textContent(), "sessions", "the card draws inline code");
    same(await page.locator("#sheet .sheet-body b").first().textContent(), "not", "and bold");
    same(errors, [], "no page errors");
  },

  // A slow read shows "loading" and the stripe after a beat and clears them when it lands; a fast one shows nothing.
  // Back to the list draws it from what the page holds, at its old scroll, without waiting on the list's reads.
  async backinstant(b) {
    for (const how of ["bar", "browser"]) {
      const { page, errors } = await open(b, { viewport: { width: 360, height: 260 }, hasTouch: true });
      const y = () => page.evaluate(() => Math.round(window.scrollY));
      await page.evaluate(() => window.scrollTo(0, 120)); await page.waitForTimeout(400);
      await page.evaluate(() => document.querySelector(".item[data-id=W9]").click());   // a click that does not scroll the list first
      await page.waitForSelector(".row"); await page.waitForTimeout(400);
      let release;
      const held = new Promise(r => { release = r; });
      const hold = async route => { await held; await route.continue(); };
      await page.route("**/api/state", hold); await page.route("**/api/work", hold);
      if (how === "bar") await page.click("#tabs [data-act=up]"); else await page.goBack();
      await page.waitForSelector(".item[data-id=W9]", { timeout: 500 });
      same(await y(), 120, how + ": the list is back where it was left while its reads are held");
      release();
      await page.waitForFunction(() => document.querySelector("#loading").hidden, null, { timeout: 5000 });
      assert(await page.$(".item[data-id=W9]"), how + ": the list stays once the reads land");
      same(await y(), 120, how + ": and keeps its place");
      same(errors, [], how + ": no page errors");
    }
  },
  // A long list is laid out only near the screen (content-visibility: auto on its rows), and every row is still on the page: the keys
  // reach the last one and bring it into view, and the reorder rows, whose places the drag reads, are laid out whole.
  async listlazy(b) {
    const { page, errors } = await open(b, { viewport: { width: 360, height: 260 }, hasTouch: true });
    const cv = sel => page.$$eval(sel, a => a.map(e => getComputedStyle(e).contentVisibility));
    const cards = await cv("#view button.item[data-act=task]");
    assert(cards.length > 3 && cards.every(v => v === "auto"), "every task row skips its layout off screen: " + cards);
    const last = await page.$$eval("#view button.item[data-act=task]", a => a[a.length - 1].dataset.id);
    await page.evaluate(id => document.querySelector(`#view button.item[data-id="${id}"]`).focus(), last);
    await page.waitForFunction(id => { const r = document.activeElement.getBoundingClientRect(); return document.activeElement.dataset.id === id && r.bottom > 0 && r.top < innerHeight; }, last, { timeout: 3000 });
    await page.keyboard.press("k");
    assert(await page.evaluate(id => document.activeElement.dataset.id !== id, last), "k steps up from the last row");
    await page.click("[data-act=reorder]"); await page.waitForSelector(".moves");
    const moved = await cv("#view .item");
    assert(moved.length > 3 && moved.every(v => v === "visible"), "the reorder rows are laid out whole: " + moved);
    same(errors, [], "no page errors");
  },
  async loading(b) {
    const ctx = await b.newContext({ ...PHONE });
    const page = await ctx.newPage(); PAGES.push(page);
    const errors = [];
    page.on("pageerror", e => errors.push(String(e)));
    let release;
    const held = new Promise(r => { release = r; });
    await page.route("**/api/state", async route => { await held; await route.continue(); });
    await page.goto(URL_);
    assert(/Loading/.test(await page.textContent("#view")), "the empty page says Loading");
    await page.waitForFunction(() => !document.querySelector("#loading").hidden, null, { timeout: 3000 });
    same(await page.getAttribute("#view", "aria-busy"), "true", "the view is busy");
    await page.waitForFunction(() => getComputedStyle(document.querySelector("#stripe")).opacity === "1", null, { timeout: 3000 });
    release();
    await page.waitForSelector(".item");
    await page.waitForFunction(() => document.querySelector("#loading").hidden, null, { timeout: 3000 });
    same(await page.getAttribute("#view", "aria-busy"), "false", "the view is no longer busy");
    assert(await page.evaluate(() => !document.documentElement.dataset.loading), "the stripe is gone");
    same(errors, [], "no page errors");
    await ctx.close();
  },

  // A first load that fails stops saying "Loading…": the page shows the error and a Retry that draws once the server answers.
  async loadfail(b) {
    const ctx = await b.newContext({ ...PHONE });
    const page = await ctx.newPage(); PAGES.push(page);
    let fail = true;
    await page.route("**/api/state", async route => {
      if (fail) await route.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ error: "the roadmap is unreadable" }) });
      else await route.continue();
    });
    await page.goto(URL_);
    await page.waitForSelector("#view [data-act=retry]", { timeout: 3000 });
    const text = await page.textContent("#view");
    assert(!/Loading/.test(text), "the page no longer says Loading");
    assert(text.includes("the roadmap is unreadable"), "it shows the error");
    fail = false;
    await page.click("[data-act=retry]");
    await page.waitForSelector(".item", { timeout: 3000 });
    await ctx.close();
  },

  // A task lists its runs, and a run's log opens as a screen of its own that grows while the chain writes.
  async run_log(b) {
    const { page, errors } = await open(b, PHONE);
    await task(page, "W9");
    await page.waitForSelector("details.runs");
    assert(!(await page.$("details.runs[open]")) === false, "a task with a live chain shows its runs open");
    same(await page.$$eval("a.runrow", rows => rows.length), 2, "both runs are listed");
    const audit = async what => { const r = await page.evaluate(AUDIT); assert(!r.overflow && !r.low.length && !r.small.length, `${what}: ${r.overflow ? "scrolls sideways; " : ""}${r.low.join("; ")} ${r.small.join("; ")}`); };
    await audit("the task with its runs");
    const row = await page.$("a.runrow:has(.tag.settled)");
    assert(row, "the live chain is marked");
    await row.click();
    await page.waitForSelector("#runlog");
    await page.waitForFunction(() => document.querySelector("#runlog").textContent.includes("── run 2/5"), null, { timeout: 4000 });
    assert((await page.textContent("#runhead")).includes("live"), "the head says the chain is live");
    await audit("the log");
    fs.appendFileSync(path.join(DIR, ".dfs", "runs", "dfs_run_live", "console.log"), "   exit 0 · 9 turns · session abc\n");
    await page.waitForFunction(() => document.querySelector("#runlog").textContent.includes("9 turns"), null, { timeout: 8000 })
      .catch(() => { throw new Error("a live log grows by itself"); });
    assert((await page.textContent("#runlog")).startsWith("$ run.sh W9 5"), "what was shown is kept, not redrawn from a later point");
    if (process.env.DFS_UI_SHOT) await page.screenshot({ path: process.env.DFS_UI_SHOT });
    await page.click("#tabs [data-act=up]");
    await page.waitForSelector(".row");
    // A run opened again, the live one just left or a finished one a second time, draws its console, not an empty box.
    for (const [row, text] of [["a.runrow:has(.tag.settled)", "9 turns"], ["a.runrow:not(:has(.tag.settled))", "17 turns"], ["a.runrow:not(:has(.tag.settled))", "17 turns"]]) {
      await page.click(row);
      await page.waitForFunction(t => (document.querySelector("#runlog") || {}).textContent?.includes(t), text, { timeout: 4000 })
        .catch(() => { throw new Error(`a run opened again shows its console (${text})`); });
      await page.click("#tabs [data-act=up]");
      await page.waitForSelector(".row");
    }
    await page.goto(URL_ + "/#/r/W9/dfs_run_nope");
    await page.waitForSelector(".hint");
    assert((await page.textContent(".hint")).includes("No such run"), "an unknown run says so");
    same(errors.filter(e => !/404/.test(e)), [], "no page errors");
  },

  // A live claude run's log has a box that leaves a line for its session, listed under the log as waiting; a finished run has none.
  async run_message(b) {
    const { page, errors } = await open(b, PHONE);
    await task(page, "W9");
    await page.click("a.runrow:has(.tag.settled)");
    await page.waitForSelector("#runmsg-form:not([hidden])");
    await page.fill("#runmsg-input", "Use the other table");
    await page.click("#runmsg-form button");
    await page.waitForSelector("#runmsg-list .msg");
    assert((await page.textContent("#runmsg-list")).includes("waiting"), "the sent line is listed as waiting");
    assert((await page.textContent("#runmsg-list")).includes("Use the other table"), "the sent line is shown");
    same(await page.inputValue("#runmsg-input"), "", "the box is emptied once the line is sent");
    await page.fill("#runmsg-input", "half typed");
    await new Promise(r => setTimeout(r, 2500));
    same(await page.inputValue("#runmsg-input"), "half typed", "a poll does not wipe a line being typed");
    const r = await page.evaluate(AUDIT);
    assert(!r.overflow && !r.low.length && !r.small.length, `the box: ${r.overflow ? "scrolls sideways; " : ""}${r.low.join("; ")} ${r.small.join("; ")}`);
    if (process.env.DFS_UI_SHOT) await page.screenshot({ path: process.env.DFS_UI_SHOT });
    await page.click("#tabs [data-act=up]");
    await page.waitForSelector(".row");
    await page.click("a.runrow:not(:has(.tag.settled))");
    await page.waitForSelector("#runlog");
    assert((await page.$("#runmsg-form:not([hidden])")) === null, "a finished run has no box");
    same(errors.filter(e => !/404/.test(e)), [], "no page errors");
  },

  // A codex run's sessions are tabs beside its console, each drawn as the terminal's log pane draws it, and a live one grows.
  async run_session(b) {
    const { page, errors } = await open(b, PHONE);
    await task(page, "W9");
    await page.click("a.runrow");
    await page.waitForSelector(".runtabs a");
    same(await page.$$eval(".runtabs a", a => a.map(x => x.textContent)), ["Console", "Session 1"], "the console and the one session are tabs");
    await page.click(".runtabs a:has-text('Session 1')");
    await page.waitForFunction(() => document.querySelector("#runlog .msg.agent"), null, { timeout: 4000 });
    assert((await page.textContent("#runlog .msg.agent")).includes("Reading the task file first."), "what codex said is an Agent message");
    same(await page.$$eval("#runlog .msg.agent .who", a => a.map(x => x.textContent)), ["Agent", "Agent"], "the speaker is named, as in the chat");
    // An answer keeps its code block's indentation and its paragraph breaks.
    same(await page.textContent("#runlog .msg.agent pre"), "def f():\n    return 1", "a code block keeps its indentation");
    assert(/Plan:.*Then stop\./s.test((await page.$$eval("#runlog .msg.agent .what", a => a.map(x => x.textContent)))[1]), "the answer's paragraphs are drawn");
    // Thinking and an error are drawn as their own messages, and the head's blank row is not one.
    same(await page.$$eval("#runlog .msg.think .who", a => a.map(x => x.textContent)), ["Thinking"], "thinking is named and muted");
    assert((await page.textContent("#runlog .msg.error")).includes("The table is locked."), "an error is its own message");
    same(await page.$$eval("#runlog .msg.note .what", a => a.filter(x => !x.textContent.trim()).length), 0, "no note is drawn blank");
    // The command is folded into one closed line, "Ran 1 command", and opens to show what ran.
    same(await page.textContent("#runlog details.msg.tool > summary"), "Ran 1 command", "the command is one fold");
    assert(!(await page.$eval("#runlog details.msg.tool", d => d.open)), "a fold is closed at first");
    await page.click("#runlog details.msg.tool > summary");
    assert((await page.textContent("#runlog details.msg.tool pre")).includes("→ exec  sed -n '1,40p' .dfs/items/W9.md"), "the command codex ran is inside the fold");
    same(await page.getAttribute(".runtabs a[aria-current=true]", "href"), "#/r/W9/dfs_run_codex/run-1", "the open session is the current tab");
    assert((await page.textContent("#runhead")).includes("session 01a14374"), "the head names the codex thread");
    const r = await page.evaluate(AUDIT);
    assert(!r.overflow && !r.low.length && !r.small.length, `the session: ${r.overflow ? "scrolls sideways; " : ""}${r.low.join("; ")} ${r.small.join("; ")}`);
    fs.appendFileSync(path.join(DIR, ".dfs", "runs", "dfs_run_codex", "run-1.json"),
      JSON.stringify({ type: "item.completed", item: { id: "item_9", type: "agent_message", text: "W9.12 is confirmed." } }) + "\n");
    await page.waitForFunction(() => document.querySelector("#runlog").textContent.includes("W9.12 is confirmed."), null, { timeout: 8000 })
      .catch(() => { throw new Error("a live session grows by itself"); });
    assert(await page.$eval("#runlog details.msg.tool", d => d.open), "a fold the reader opened stays open when the session grows");
    if (process.env.DFS_UI_SHOT) await page.screenshot({ path: process.env.DFS_UI_SHOT });
    // Back on a session reached from the console returns to the task, not to the console, and Back there reaches the list.
    await page.click("#tabs [data-act=up]");
    await page.waitForFunction(() => location.hash === "#/t/W9" && document.querySelector(".row"), null, { timeout: 4000 })
      .catch(async () => { throw new Error("Back on a session goes to its task, not " + await page.evaluate(() => location.hash)); });
    await page.click("#tabs [data-act=up]");
    await page.waitForSelector(".item[data-id=W9]");
    await page.goto(URL_ + "/#/r/W9/dfs_run_codex/run-7");
    await page.waitForSelector(".hint");
    assert((await page.textContent(".hint")).includes("No such session"), "an unknown session says so");
    same(errors.filter(e => !/404/.test(e)), [], "no page errors");
  },

  // A change made elsewhere (a chain, the terminal) reaches an open page by itself.
  async live(b) {
    const { page, errors } = await open(b, PHONE);
    assert(!(await page.getAttribute(".item[data-id=W3]", "class")).includes("blocks"), "W3 is not blocked");
    fs.appendFileSync(path.join(DIR, ".dfs", "items", "W3.md"),
      "\n- 2026-10-01T09:00:00Z · raise · W3.1\n  Which cache backend do we target?\n");
    await page.waitForFunction(() => document.querySelector(".item[data-id=W3]")?.className.includes("blocks"), null, { timeout: 8000 });
    same(errors, [], "no page errors");
  },

  // The design system's own specimen: it must pass what it asks of the page, in both themes.
  async design(b) {
    for (const [name, opts] of [["phone", PHONE], ["narrow", NARROW], ["desktop", DESKTOP], ["1920", FHD], ["2560", QHD]]) {
      for (const scheme of ["light", "dark"]) {
        const ctx = await b.newContext({ ...opts, colorScheme: scheme });
        const page = await ctx.newPage(); PAGES.push(page);
        const errors = [];
        page.on("pageerror", e => errors.push(String(e)));
        page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
        await page.goto(URL_ + "/design"); await page.waitForSelector("#colours .sw");
        const a = await page.evaluate(AUDIT);
        assert(!a.overflow, `${name}/${scheme}: /design scrolls sideways`);
        assert(!a.low.length, `${name}/${scheme}: /design low contrast: ${a.low.join("; ")}`);
        assert(!a.small.length, `${name}/${scheme}: /design small targets: ${a.small.join("; ")}`);
        const measured = await page.$$eval("#colours span, #colours .pair", n => n.map(e => e.textContent).filter(t => /:1/.test(t)));
        assert(measured.length >= 8, "the specimen measures the colours it names");
        for (const t of measured) { const r = parseFloat(t.match(/([\d.]+):1/)[1]); assert(r >= 4.5, `${name}/${scheme}: ${t} is under 4.5 to 1`); }
        await page.click("#d-dialog"); await page.waitForSelector("dialog[open]"); await page.keyboard.press("Escape");
        same(errors, [], `${name}/${scheme}: no page errors`);
        await ctx.close();
      }
    }
  },

  // A big screen: the page uses the width (a rail of tasks, the tree, the node), type scales with it, and a
  // pointer and a keyboard reach what a thumb does.
  async wide(b) {
    for (const [name, opts, minType] of [["1920", FHD, 18.5], ["2560", QHD, 21.5], ["3840", UHD, 29]]) {
      const { ctx, page, errors } = await open(b, opts);
      const px = sel => page.evaluate(s => parseFloat(getComputedStyle(document.querySelector(s)).fontSize), sel);
      assert(await px("body") >= minType, `${name}: body type ${await px("body")}px has grown`);
      await task(page, "W9");
      await page.waitForSelector("#rail .railitem");
      const w = await page.evaluate(() => ({ layout: document.querySelector("#layout").offsetWidth, rail: document.querySelector("#rail").offsetWidth, view: document.querySelector("#view").offsetWidth }));
      assert(w.layout > opts.viewport.width * .95, `${name}: the layout uses the screen, ${w.layout}px of ${opts.viewport.width}`);
      assert(w.rail > 150 && w.view > w.rail, `${name}: a rail beside a wider tree (${w.rail}, ${w.view})`);
      assert((await page.getAttribute("#rail .railitem[data-id=W9]", "aria-current")) === "true", `${name}: the rail marks the task you are in`);
      assert((await page.$$("#rail .railitem")).length >= 3, `${name}: the rail lists the tasks`);
      // Enter on the bare page opens the first node; c rules on it; Escape closes it
      await page.keyboard.press("Enter"); await page.waitForSelector("#sheet.open");
      await page.keyboard.press("c"); await dialog(page); await page.keyboard.press("Escape");
      await page.waitForFunction(() => document.activeElement === document.body || document.activeElement.matches(".row .main"));     // the closed dialog gives its focus back, to the open node's row
      await page.keyboard.press("Escape"); await page.waitForFunction(() => !document.querySelector("#sheet.open"));
      // right-click: the node's actions at the pointer; Escape closes the menu and leaves the page as it was
      await page.click(".row .main", { button: "right" });
      await page.waitForSelector("#ctx:not([hidden])");
      assert((await page.$$("#ctx button")).length >= 4, `${name}: the menu offers the node's actions`);
      await page.keyboard.press("Escape");
      assert(await page.evaluate(() => document.querySelector("#ctx").hidden), `${name}: Escape closes the menu`);
      await page.click(".row .main", { button: "right" });
      await page.click("#ctx [data-act=card]"); await page.waitForSelector("#sheet.open");
      // a click on another task in the rail goes there
      const other = await page.evaluate(() => [...document.querySelectorAll("#rail .railitem")].map(e => e.dataset.id).find(i => i !== "W9"));
      await page.click(`#rail .railitem[data-id=${other}]`);
      await page.waitForFunction(t => location.hash.startsWith("#/t/" + t), other);
      same(errors, [], `${name}: no page errors`);
      await ctx.close();
    }
    const { ctx, page } = await open(b, DESKTOP);
    await task(page, "W9");
    assert(await page.evaluate(() => getComputedStyle(document.querySelector("#rail")).display === "none"), "a laptop has no rail");
    await ctx.close();
  },

  // A branch-tagged task (`W1@serve-real-records`, beside the main branch's W1): at a phone's width and a laptop's its number
  // keeps its column and its tag the goal's, in the list and the rail, never past the row's edge or the screen's.
  async tagged(b) {
    const id = "W1@serve-real-records";
    const fits = (page, sel) => page.evaluate(([sel, id]) => {
      const row = document.querySelector(`${sel}[data-id="${id}"]`);
      if (!row) return "no row";
      const iid = row.querySelector(".iid"), tag = row.querySelector(".itag"), goal = row.querySelector(".goal");
      if (!tag || iid.textContent.trim() + tag.textContent !== id) return "the row shows " + row.textContent.trim().slice(0, 40);
      const box = el => { const r = document.createRange(); r.selectNodeContents(el); const t = [...r.getClientRects()]; return { left: Math.min(...t.map(x => x.left)), right: Math.max(...t.map(x => x.right)) }; };
      const n = box(iid), t = box(tag), g = goal.getBoundingClientRect(), edge = row.getBoundingClientRect().right;
      if (n.right > g.left + 1) return `the number runs to ${n.right}px, under the goal at ${g.left}px`;
      if (t.left < g.left - 1 || t.right > edge + 1) return `the tag runs ${t.left}-${t.right}px, out of the goal's column ${g.left}-${edge}px`;
      if (document.documentElement.scrollWidth > innerWidth) return "the page is wider than the screen";
      return "";
    }, [sel, id]);
    for (const [name, opts] of [["320", NARROW], ["phone", PHONE], ["1280", DESKTOP], ["1920", FHD]]) {
      const { ctx, page, errors } = await open(b, opts);
      same(await fits(page, ".item"), "", `${name}: the list row`);
      await page.$eval(`.item[data-id="${id}"]`, e => e.scrollIntoView({ block: "center" }));
      if (process.env.DFS_UI_SHOTS) await page.screenshot({ path: path.join(process.env.DFS_UI_SHOTS, `tagged-${name}.png`) });
      if (name === "1920") {
        await task(page, "W9"); await page.waitForSelector("#rail .railitem");
        same(await fits(page, "#rail .railitem"), "", `${name}: the rail row`);
        if (process.env.DFS_UI_SHOTS) await page.screenshot({ path: path.join(process.env.DFS_UI_SHOTS, `tagged-${name}-rail.png`) });
      }
      same(errors, [], `${name}: no page errors`);
      await ctx.close();
    }
    // It opens by its id, and so does its node: from the list, after a reload, by an encoded address, and Back.
    const { ctx, page, errors } = await open(b, PHONE);
    const node = id + ".1", at = () => page.evaluate(() => decodeURIComponent(location.hash));
    await page.click(`.item[data-id="${id}"]`); await page.waitForSelector(".row");
    same(await at(), "#/t/" + id, "the task's address");
    assert((await page.textContent("#view")).includes("Serve the records from the store"), "the tagged task, not W1, is open");
    await page.click(".row .main"); await page.waitForSelector("#sheet.open");
    same(await at(), `#/t/${id}/${node}`, "the node's address");
    await page.reload(); await page.waitForSelector("#sheet.open");
    assert((await page.textContent("#sheet")).includes("Read from the store"), "a reload opens the node again");
    await page.goBack(); await page.waitForFunction(() => !document.querySelector("#sheet.open"));
    same(await at(), "#/t/" + id, "Back closes the node and stays in the task");
    await page.goto(`${URL_}/#/t/${encodeURIComponent(id)}/${encodeURIComponent(node)}`); await page.waitForSelector("#sheet.open");
    assert((await page.textContent("#sheet")).includes("Read from the store"), "an encoded address opens the node");
    same(errors, [], "opening a tagged task: no page errors");
    await ctx.close();
  },

  // Scrolling by the wheel or the page keys (what a pad's stick is mapped to) selects the control in the middle of the screen,
  // and the page has room to scroll the first and the last control there. Tab leaves the selection alone; a touch screen has none of it.
  async mid(b) {
    const { ctx, page, errors } = await open(b, DESKTOP);
    const state = () => page.evaluate(() => {
      const bar = document.querySelector("#bar").getBoundingClientRect().bottom, c = (bar + innerHeight) / 2;
      const all = [...document.querySelectorAll("#view button.item")], mid = r => Math.round(r.top + r.height / 2 - c);
      const a = document.activeElement, r = a.getBoundingClientRect();
      return { y: scrollY, n: all.length, first: mid(all[0].getBoundingClientRect()), last: mid(all[all.length - 1].getBoundingClientRect()),
        firstTop: Math.round(all[0].getBoundingClientRect().top - bar), at: all.indexOf(a), hasMid: a.classList.contains("mid"), off: Math.round(r.top + r.height / 2 - c), inside: r.top <= c && r.bottom >= c };
    });
    const settle = async () => { let y = -1; for (let i = 0; i < 20; i++) { const n = await page.evaluate(() => scrollY); if (n === y) return; y = n; await page.waitForTimeout(80); } };
    const s0 = await state();
    assert(s0.firstTop < 200, `a list opens with its first task near the top, not in the middle (${s0.firstTop}px under the bar)`);
    assert(s0.n >= 3, "the fixture has a few tasks to scroll through");
    await page.mouse.move(600, 400); await page.mouse.wheel(0, 300);
    await page.waitForFunction(() => document.activeElement.classList.contains("mid"));
    await settle(); await page.waitForTimeout(100);
    const s1 = await state();
    assert(s1.hasMid && s1.inside, `after the wheel the task in the middle is selected (it is ${s1.off}px off the middle)`);
    // End: the last task is scrolled to the middle and selected
    await page.keyboard.press("End"); await settle(); await page.waitForTimeout(100);
    const s2 = await state();
    assert(Math.abs(s2.last) <= 2, `End scrolls the last task to the middle (${s2.last}px off)`);
    assert(s2.at === s2.n - 1 && s2.hasMid, "and it is the one selected");
    // Home: the first
    await page.keyboard.press("Home"); await settle(); await page.waitForTimeout(100);
    const s3 = await state();
    assert(Math.abs(s3.first) <= 2 && s3.y === 0, `Home scrolls the first task to the middle (${s3.first}px off, at ${s3.y})`);
    assert(s3.at === 0 && s3.hasMid, "and it is the one selected");
    // Enter presses the selected task
    await page.keyboard.press("Enter"); await page.waitForSelector(".row");
    assert(await page.evaluate(() => location.hash.startsWith("#/t/")), "Enter opens the selected task");
    // the same in the tree of nodes, and Tab does not send the selection back to the middle
    await page.mouse.wheel(0, 200); await settle(); await page.waitForTimeout(100);
    assert(await page.evaluate(() => document.activeElement.matches(".row > .main.mid")), "in a tree the node in the middle is selected");
    await page.keyboard.press("Tab"); await settle(); await page.waitForTimeout(300);
    assert(await page.evaluate(() => !document.querySelector(".mid")), "Tab moves the selection off the middle's choice and it stays moved");
    same(errors, [], "no page errors");
    await ctx.close();

    const phone = await open(b, PHONE);
    await phone.page.evaluate(() => scrollBy(0, 200)); await phone.page.waitForTimeout(300);
    assert(await phone.page.evaluate(() => !document.querySelector(".mid") && !document.querySelector("#view").style.getPropertyValue("--mid-top")), "a touch screen selects nothing by scrolling and keeps no room");
    await phone.ctx.close();
  },

  // Every screen, both themes, five widths (a phone, a narrow one, a laptop, a monitor, a big monitor): nothing overflows, text can be read, targets can be hit.
  async layout(b) {
    for (const [name, opts] of [["phone", PHONE], ["narrow", NARROW], ["desktop", DESKTOP]]) {
      for (const scheme of ["light", "dark"]) {
        const { ctx, page, errors } = await open(b, opts, scheme);
        const check = async what => {
          await page.waitForTimeout(150);
          const a = await page.evaluate(AUDIT);
          assert(!a.overflow, `${name}/${scheme}/${what}: scrolls sideways`);
          assert(!a.low.length, `${name}/${scheme}/${what}: low contrast: ${a.low.join("; ")}`);
          assert(!a.small.length, `${name}/${scheme}/${what}: small targets: ${a.small.join("; ")}`);
        };
        await check("list");
        await task(page, "W9"); await check("task");
        await page.click(".row.hasraise .main"); await page.waitForSelector("#sheet.open"); await check("node");
        await page.click("#sheet [data-act=correct]"); await dialog(page); await check("correct form");
        await page.keyboard.press("Escape");
        await page.evaluate(() => document.querySelector("#sheet [data-act=close]")?.click());
        await toList(page);
        await page.click("#tabs [data-tab=chats]"); await check("chats");
        await page.click("#tabs [data-act=all]"); await page.waitForSelector(".item");
        assert(!(await page.$("[data-act=chat][data-scope=project]")), "the task list has no project chat button");
        await page.click("#tabs [data-tab=chats]"); await page.click("[data-act=chat][data-scope=project]"); await page.waitForSelector("#chat[open]"); await check("chat");
        same(errors, [], `${name}/${scheme}: no page errors`);
        await ctx.close();
      }
    }
  },
};

const fn = FLOWS[flow];
if (!fn) { console.error("no flow " + flow + "; have " + Object.keys(FLOWS).join(", ")); process.exit(2); }
const browser = await chromium.launch({ executablePath: chromiumPath(), args: ["--no-sandbox"] });
try {
  await fn(browser);
} catch (e) {
  console.error(`${flow}: ${e.message.split("\n")[0]}`);
  if (process.env.DFS_UI_SHOTS && PAGES.length) {     // what the page looked like when it went wrong
    try { await PAGES[PAGES.length - 1].screenshot({ path: path.join(process.env.DFS_UI_SHOTS, flow + "-failed.png") }); } catch (_) {}
  }
  process.exitCode = 1;
} finally {
  await browser.close();
}
