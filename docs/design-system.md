# The design system

The roadmap's web page is one small system, written down so the next change starts from it
rather than from the last screenshot. The tokens and components are `scripts/web/design.css`;
`/design` (served by `web.py`) shows all of it, in either theme, and measures the colours
live. The page's own layout is in `index.html` and uses nothing but those tokens.

## Foundation

The law of the look is five ideas from modernism, held as ideas and not as a style. A change to the
system is judged against them, not against how it looks.

1. **Function decides form.** A thing looks as it does because of what it is for. Nothing is drawn
   that does not do a job.
2. **Economy.** Few values, each used for one thing. A value that appears twice is a token (rule 3
   below), and a new look is made from the tokens before it is made from a new value.
3. **Structure shown.** The layout is how the information is built: rows, rules and space say what
   belongs together. Nothing hides the structure behind ornament.
4. **Truth to the medium.** The page is text on a screen, so it uses the system's own type, plain
   colour and square edges, and it does not imitate paper, glass or depth.
5. **Open to all.** Contrast, tap size and reach are floors that every theme and screen meets, not
   options.

What follows is how those ideas look today. The look may change; the five ideas decide how.

## Today's look: calm Bauhaus

Quiet paper, hairline rules, the system's own type. Colour is **for meaning, never for
decoration**, and there are three meanings:

| meaning | colour | says | used as |
|---|---|---|---|
| settled | blue | decided, confirmed, done | text, a status stripe, a tag |
| attention | red | waits on you: a raise, a blocker, a refusal | text, a tint, a card, an error |
| assumption | amber | rests on a choice nobody could settle | text, a tint, a ruled block |

Each has an **ink** (text), a **wash** (the tint a whole row or card takes) and, for amber, a
**fill**. Red wins over amber where both apply: a blocker is more urgent than an assumption.
The wash tints a node-tree row; a task-list or rail row that rests on an assumption is left unfilled
(the page shows through) and carries the amber stripe alone.
One more colour is not a meaning but a name: **`--project`**, the project's own colour
(`.dfs/theme`, else made from its name), set by the server on `<html>`. It marks which
project this is (the stripe along the top of the bar, the browser's `theme-color`, the
installed app) and is never used for status or text. `--project-mark` is how it is drawn:
as it is on paper, lightened in the dark theme so it still shows. The `theme-color` meta is
the project colour in both themes, not the paper of the dark one, so the browser bar tells
projects apart.
A project may also have a **background picture** for each mode (`.dfs/background-image-light` and `-dark`;
`.dfs/background-image` serves a mode with none of its own): `body::before` draws the one of the mode the page
is in, fixed behind the page under a 90% veil of `--paper`, so the picture shows at 10% and text keeps 10:1 (body) and
4:1 (muted) on a worst-case black or white pixel. It adds no colour of its own, and the opaque surfaces
(the bar, the sheet, dialogs) stay paper.
The installed app's **icon** is likewise the project's own: `.dfs/icon` (one picture, not one for each mode) replaces the
built-in icons in the manifest and the home-screen link, chosen in the same dialog.
Everything else is paper, panel, ink, muted and two rules. Square corners, no shadows, no
icons but the theme switch and the dfs mark (`.mark`, the app icon's drawing in ink: a stepped path with a node, a stopped branch and an end, top left of the bar). There is no flourish: the project stripe is identity, not decoration.

## Tokens

- **Colour**: `--paper --panel --sel --ink --muted --line --faint` and the three meanings
  (`--settled --attention --assumption`, each `-wash`; `--assumption-fill`). Text is held to
  4.5 to 1 on the surface it is used on, in both themes; `/design` prints the ratios.
- **Type**: five sizes, `--fs-label 12` (labels, tags), `--fs-control 13` (labels on a
  control), `--fs-small 15`, `--fs-body 17`, `--fs-title 22`; two weights, `--w-text 400` (what is
  read) and `--w-strong 600` (what is named or chosen); three trackings, `--track-label .14em`,
  `--track-control .1em` and `--track-body .005em`. Labels are tracked and only ever small. The
  font is the system's own. A size, weight or tracking is never written by hand.
- **Space**, a 4px base: `--s1 … --s6` = 4 8 12 16 24 32.
- **Rules**: `--rule 1` (a rule), `--rule-strong 2` (the current tab),
  `--rule-status 3` (what a node came to). **Shape**: `--radius 0`.
- **Reach**: `--hit 44`, the smallest thing a thumb is asked to press. `--measure 68ch`, the
  longest line of prose.
- **Scale**, `--z`: 1 up to 1700px wide, then 1.12, 1.3, 1.55 and 1.75 at 1700, 2300, 3000 and 3600px.
  Type, space and `--hit` (and the bar) are written as the sizes above times `--z`, so a monitor or a
  TV gets bigger things, not more of them. From 1500px a task shows three panes (the tasks, the tree,
  the node) and the 1180px page cap goes.

## Scrolling for a controller

A pad's stick reaches the page as the wheel or the page keys, so scrolling selects: while the wheel, `Home`, `End`,
`PageUp` / `PageDown` or the arrows scroll a list of tasks or a tree of nodes, the control nearest the middle of what is
visible (between the bar, the pinned Work box and the tabs) takes focus and `.mid`, a ring that shows without a keyboard,
and Enter presses it. `#view` keeps room above the first control and below the last (`--mid-top`, `--mid-bot`, set by
`midLayout`) so each can be scrolled to the middle; a screen not seen before is first drawn scrolled past the room above.
Tab and a click are left alone, and a screen with no hovering pointer has none of it.

## Components

`.btn` (default, `.primary` the one thing the screen wants done, `.danger`), `.textbtn`,
`.textlink`, `.iconbtn` (the theme switch only), `.mark` (the dfs mark, in the bar), `a.art` / `.link` (a link in prose), `.tag`
(plain, `.settled`, `.attention`, `.assumption`), `.field`, `.seg` (a choice of one among
few), `details.sec` (a ruled row that opens), `.raise` (attention card), `.asm` (assumption
block), `.actions`, `dialog`, `#toast`.

## Rules

1. A colour that does not mean one of the three things is not used.
2. Nothing smaller than `--hit` is pressed, except a link inside a sentence, which is as
   big as its words.
3. A value that appears twice is a token; a token that appears once is a decision to look at.
4. Both themes are the same system with different values: a component never names a colour,
   only a token, so it is checked once.
5. Change the system in `design.css`, look at `/design`, then change the page. `test_ui.py`
   audits `/design` and every screen of the page, both themes, three widths, for overflow,
   contrast and tap targets.
6. Speed of the web page is timed in headless chromium by `scripts/perf_page.sh` (and `perf_page.mjs`): it
   serves a copy of the roadmap and prints the first draw of the list and of a task (`--task`), draw times
   and long tasks. Rerun it before and after a change that touches what the page loads or redraws.
   `PERF_SCRIPT=perf_nav.mjs PERF_WORK=1 scripts/perf_page.sh` times the page's links instead (a click to the
   destination drawn, cold and warm), with the chat controls on; `PERF_GROW=N` adds N copies of every task to the
   copy, to time a larger roadmap. A link to a task shows two times: `head`, the task's header drawn at once from
   what the page holds, and `ms`, the whole task with its nodes once its read lands; `--hover MS` rests the pointer first.
