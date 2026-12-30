#!/usr/bin/env python3
"""The roadmap on a phone: the author's half of the screen (tui.py) as a web page.

    web.py [--host 127.0.0.1] [--port 8765]   serve the roadmap in the current repo

It reads and writes exactly what the terminal screen does, through the same code:
`tree.py` for the task files, `state.py` for the rows, and `tui.py`'s own view
functions (`tree_entries`, `node_card`, `first_sentence`, `age`) for what a node
says, so the two cannot disagree about it. What it does is the review: read the
tree, answer a raise, correct a node, add one, accept a finished tree. It does not
start chains: that spends a subscription and belongs where the terminal is.

The page is kept current by server-sent events (`/api/events`), not by asking: a
watcher stats the task files once a second and a change, from here or from the
terminal or from a chain, is pushed to every open page, naming the tasks whose files
changed, and the page reads what it is showing; an open task is read again only if it is
one of them. A page that has just loaded connects with the number its first reads were made
at (`?since=`), and one that reconnects says what it last heard (`Last-Event-ID`); either is
told at once if things moved on.

A task's page lists the chains that worked it (`runs.py`) and opens one's `console.log` (`/api/run/<name>`,
read by the directory's name and never by a path), and each session it captured (`run-N.json`, by
`?session=run-N`) condensed by the log pane's own renderers, so what the terminal's `l` shows is on the
phone too, a codex session's commands and messages included.

It also steers the work (`work.py`: one engine, the terminal's `w`, `n` and `K`): start it with a
session budget, stop it, choose where it goes next, interrupt a chain.

⚠️ THERE IS NO LOGIN, so it listens on this machine only (127.0.0.1) unless you say
otherwise. `--host 0.0.0.0` (or DFS_WEB_HOST) opens it to the network, and then anyone on
that network can read the roadmap, answer, correct and accept, and, unless `--no-work`,
START AGENTS (the work, the chat), which run with their permission prompts off: that is
remote code execution on this machine, for whoever can reach the port. The same goes for
signing this machine's claude in to another account (the Claude account), which `--no-work`
also refuses. Do it on a network
you trust. Bound to loopback, a request whose `Host` is not a loopback name is refused (a
page on another site can point its own name at 127.0.0.1: DNS rebinding), a write from
another website is refused (it must be JSON, which a page elsewhere cannot send without a
preflight this server never grants, and its `Origin` must be this server's own address).
A TLS proxy's hostname is admitted by name, `--allow-host` or DFS_WEB_ALLOW_HOST, and no other.

THE PROJECT'S COLOUR is `.dfs/theme` (`#rrggbb`), else one made from the name; it marks the
bar, the browser's own bar and the installed app, so two projects are told apart. It is chosen
in the same dialog as the name ("Rename project"), and `--project` in /design.css holds it.
THE PROJECT'S BACKGROUND is `.dfs/background` (a colour for light mode, one for dark) and, apart from
it, a picture for each mode, `.dfs/background-image-light` and `-dark` (`.dfs/background-image` serves a
mode that has none of its own): a png, jpeg, webp or gif of 8 MB or less, set at POST /api/background-image
(base64 in JSON, with a `mode`; the one write allowed a body past 64 KB), served at GET /background-image
(`?mode=light|dark`), and drawn fixed behind the page under a 90% veil of the paper so text keeps its
contrast on any picture.
THE INSTALLED APP'S ICON is `.dfs/icon`, one picture of the same kinds and size (not one for each mode), set at
POST /api/icon (base64 in JSON; empty goes back to the built-in icons) and served at GET /icon and at every
`/icon-*.png` and `/apple-touch-icon.png` while it exists. The manifest lists it, as an "any" icon and a
maskable one, and the page's links carry its version. The project dialog cuts the chosen picture square and posts a 1024 px png.
The built-in icon is drawn in `web/icon.svg`; the 192, 512 and 180 px PNGs (`icon-192`, `icon-512`, `apple-touch-icon`) are
its render in headless Chromium at those sizes, so redraw the svg and render again to change it.

THE PROJECT'S NAME is `.dfs/title`, made from git (the `origin` remote's name, else the
directory's) the first time it is asked for and the name from then on; it is edited on the
page ("Rename project"). One server per project, each on its own `--port`, installs as its
own app. AS AN APP, without the browser bar: iPhone's Share, Add to Home Screen works over
http; Android's Install needs https (or localhost), which means `--cert`/`--key` here, or a
TLS proxy such as `tailscale serve` (bind 127.0.0.1 and name the proxy's hostname with
`--allow-host`, or the Host check refuses it). The worker it installs caches nothing.
INSIDE ANOTHER APP: every link the page makes (its files, `api/...`, the manifest's icons and scope) is relative to
the page's own address, so a reverse proxy may mount the server under a prefix and strip it, such as `/dfs/` (the
trailing slash is part of the address: relative links from `/dfs` would resolve to `/`, so the outer app redirects
`/dfs` to `/dfs/`). The page's writes need the proxy to pass the browser's own `Host` on (nginx's
`proxy_set_header Host $host;`; its default sends the upstream's, and every write is then refused as coming from another
site, since the `Origin` names the outer app), and, bound to loopback, the outer app's name given to `--allow-host`, as above.
CHAT (`chat.py`, a button on a task and on the list) talks about a task or the project with claude,
with full permissions (the screen's flags: Edit, Write and Bash all work) when the page runs the turn;
when a screen serves the page the chats are agents that screen keeps running in the background. The
Chats tab lists them all. It starts agents, so `--no-work` turns it off.
THE CLAUDE ACCOUNT (`login.py`, "Claude account…" in the project dialog) signs this machine's claude in to an
Anthropic account when a login has expired or an account has hit its limit: `GET /api/login` says who is signed in
and where a sign-in is, `POST /api/login/start` runs claude's own `auth login` (through `run.sh --claude-auth`, the
claude the runs start) and returns the link to open, `/code` sends it the code that page shows, `/cancel` and
`/check` end a sign-in or re-read the account. claude writes its own store, which every run and chat reads; nothing
here keeps a secret. It changes what this machine's agents run as, so like the work it is open to whoever can reach
the port, and `--no-work` refuses its writes (403; the account can still be read).
ARTEFACTS (`.dfs/artefacts`) are served sandboxed at `/artefacts/<name>` and linked from the
text that names them. ATTACHMENTS are artefacts the author adds: POST /api/attach (base64 in JSON,
8 MB at most, like the background picture) keeps a picture or a pdf, txt, md, csv, json or log file
as `.dfs/artefacts/<uuid>.<ext>` and returns the markdown reference the page puts in the text being
written, an answer, a correction or a node's approach, which is how it reaches the agent.
"""
import argparse
import base64
import html
import subprocess
import json
import gzip
import hashlib
import os
import queue
import re
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import paths as dfs_paths   # noqa: E402
import order as dfs_order   # noqa: E402
import state as dfs_state   # noqa: E402
import tree as dfs_tree     # noqa: E402
import tui as dfs_tui       # noqa: E402  (its view functions; nothing here starts curses)
import github as dfs_github   # noqa: E402
import runs as dfs_runs     # noqa: E402
import work as dfs_work      # noqa: E402
import chat as dfs_chat      # noqa: E402
import login as dfs_login    # noqa: E402

INDEX = HERE / "web" / "index.html"
STATIC = {"/sw.js": "text/javascript", "/design.css": "text/css", "/design": "text/html", "/icon-192.png": "image/png", "/icon-512.png": "image/png",
          "/icon-1024.png": "image/png", "/icon-maskable-512.png": "image/png", "/icon-maskable-1024.png": "image/png",
          "/apple-touch-icon.png": "image/png"}
ICON_PATHS = {p for p in STATIC if p.startswith(("/icon-", "/apple-touch-icon"))} | {"/icon"}   # where the app icon is asked for
MAX_BODY = 64 * 1024
IMAGE_BODY = dfs_paths.IMAGE_MAX * 4 // 3 + MAX_BODY      # a picture in base64, and the JSON around it
LOCK = threading.Lock()       # one writer at a time: a task file is read, changed, written


class Refused(Exception):
    """A request that cannot be done, with the status to say so."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


# ── what the screen shows ─────────────────────────────────────────────────────

def project_title():
    """What this instance is called: the project's `.dfs/title`, made from git the first
    time it is asked for, and editable on the page."""
    return dfs_paths.project_title()


def icon_query() -> str:
    """`?v=<version>` for a custom icon's links, so a new one is fetched; "" for the built-in."""
    v = dfs_paths.icon_version()
    return "?v=" + v if v else ""


def index_html():
    name = project_title()
    values = {"project_json": json.dumps(name).replace("</", "<\\/"),
              "colour_chosen": "true" if dfs_paths.read_theme() else "false",
              "colour": dfs_paths.project_colour(),
              "background_json": json.dumps(dfs_paths.read_background()),
              "palettes_json": json.dumps(dfs_paths.background_palettes()),
              "background_image_json": json.dumps(dfs_paths.background_image_versions()),
              "icon_json": json.dumps(dfs_paths.icon_version()),
              "icon_query": icon_query(),
              "project": html.escape(name)}
    # One pass, so text a value carries (a title containing "{{colour}}") is never filled in again.
    return re.sub(r"\{\{(\w+)\}\}", lambda m: values.get(m.group(1), m.group(0)), INDEX.read_text()).encode()


def needs_you(it):
    """Whether the task waits on the author. The state carries it per row and as a total; the
    page reads only the total (the header's count), and the row field is what the total sums."""
    return bool(it["status"] == "blocked" or it.get("open_raises")
                or it.get("standing") or it.get("corrections"))


def work_marks(data):
    """Which task a work chain is running on now (item -> its progress), and which the work
    takes next. What the rows say beside the terminal's running and next columns."""
    if WORK["enabled"]:
        snap = worker().snapshot(data)
        return {c["item"]: c["progress"] for c in snap["live"]}, snap["next"]
    return ({r["item"]: dfs_runs.progress(r) for r in dfs_runs.live_runs("work")},
            data.get("next_item"))


def archived_rows():
    """The tasks `archive_task` retired, as list rows after the live ones: `archived` is true,
    and they carry none of the work's marks. Read from `archived_dir()` and kept out of
    `state.full()`, so the work and the runner never see them."""
    rows = []
    for task in dfs_tree.archived_task_ids():
        t = dfs_tree.load_archived(task)
        rows.append(dict(
            id=task, goal=t["name"] or (t["goal"].splitlines() or [""])[0], depth=0, status=dfs_tree.status_of(t)[0],
            why="", rev="", needs_you=False, raises=0, standing=False, assumptions=[], corrections=[],
            waiting_on="", blocked_by="", segment=0, stop=False, ahead=0, base="", uncommitted="",
            archivable=False, draft=False, pr=dfs_tree.pr_url(t), pr_ready=False, running="", next=False,
            archived=True))
    return rows


def archived_json():
    """The archived tasks as list rows, and how many there are: what the list's Show archived
    option draws after the live rows. A read of `archived_dir()` alone, so it is cheap beside
    `state_json`."""
    rows = archived_rows()
    return dict(items=rows, archived_count=len(rows))


_FULL = dict(sig=None, at=0.0, data=None, checked=0.0, bg=False, gen=0)
_FULL_LOCK = threading.Lock()
FULL_TTL = 2.0
FULL_LOOK = 0.25      # a build this young is served as it is, with no look at the files
_WRITING = threading.local()


def refresh_full(force=False):
    """Make the held build current: look at the files (`roadmap_signature`) and rebuild when
    they moved, or the build is older than `FULL_TTL`. Whoever calls waits for a build in
    progress and then finds it done. Returns whether it built."""
    sig = roadmap_signature()
    with _FULL_LOCK:
        gen = _FULL["gen"]
        now = time.monotonic()
        _FULL["checked"] = now
        if not force and _FULL["data"] is not None and _FULL["sig"] == sig and now - _FULL["at"] < FULL_TTL:
            return False
        data = dfs_state.full()
        # A write of the page's own that came in during the build may not be in it: keep it, but as out of date.
        _FULL.update(sig=sig if gen == _FULL["gen"] else None, at=time.monotonic(), data=data)
        return True


def _refresh_behind():
    try:
        refresh_full()
    except Exception:
        pass            # the next read tries again
    finally:
        _FULL["bg"] = False


def full_cached():
    """`state.full()` for the page's reads. Every render asks for the list and the work, and
    each builds the whole state (about half a second on a hundred tasks, two seconds on a
    thousand), so a read must not wait on one. It is answered from the last build; once that
    is `FULL_LOOK` old, one rebuild starts behind the read when the files the pages watch
    (`roadmap_signature`) moved or `FULL_TTL` has passed (what the files do not show: git, a
    clock; the list's ahead, uncommitted and pr fields lag by that much). A change made to the
    files from outside is told to the pages by `watch`, which rebuilds before it does, so the
    page's next read finds it. Only a read with nothing held, a read after a write of the
    page's own (`handle_any` empties `sig`), and a read made while a write is handled (the
    work's answer to a click) wait for a build. The result is read, never edited. Writes read
    `state.full()` afresh."""
    held = _FULL["data"]
    if held is None or _FULL["sig"] is None or getattr(_WRITING, "on", False):
        refresh_full()
        return _FULL["data"]
    if time.monotonic() - _FULL["checked"] >= FULL_LOOK and not _FULL["bg"]:
        _FULL["bg"] = True
        threading.Thread(target=_refresh_behind, daemon=True).start()
    return held


def state_json():
    """The task list: the rows `state.py --json` gives the terminal, plus `rev` and how many
    tasks are archived (`archived_json` has those)."""
    data = full_cached()
    running, nxt = work_marks(data)
    items = []
    for it in data["items"]:
        items.append(dict(
            id=it["id"], goal=it["goal"], depth=it.get("depth", 0), status=it["status"],
            why=humanize(it.get("why", "")), rev=dfs_tui.review_cell(it), needs_you=needs_you(it),
            raises=len(it.get("open_raises") or ()), standing=bool(it.get("standing")),
            assumptions=list(it.get("assumptions") or ()),
            corrections=list(it.get("corrections") or ()),
            waiting_on=it.get("waiting_on") or "", blocked_by=it.get("blocked_by") or "",
            segment=it.get("segment", 0), stop=bool(it.get("stop")), ahead=it.get("ahead", 0), base=it.get("base") or "origin/main",
            uncommitted=it.get("uncommitted") or "", archivable=bool(it.get("archivable")),
            draft=bool(it.get("draft")), pr=it.get("pr") or "", pr_ready=bool(it.get("pr_ready")),
            unmerged=bool(it.get("unmerged")),
            running=running.get(it["id"], ""), next=it["id"] == nxt))
    return dict(items=items, archived_count=len(dfs_tree.archived_task_ids()), next_item=data.get("next_item"),
                needs_you=sum(1 for i in items if i["needs_you"]),
                colour=dfs_paths.project_colour(), colour_chosen=bool(dfs_paths.read_theme()),
                background=dfs_paths.read_background(), palettes=dfs_paths.background_palettes(),
                background_image=dfs_paths.background_image_versions(), icon=dfs_paths.icon_version())


_commit_cache = {}


def commits_for(task):
    """`git log` is too slow to run on every request: keyed by the task files' mtimes."""
    tags = dfs_tree.part_tags(task)
    key = []
    for g in tags:
        for p in (dfs_tree.part_path(task, g), dfs_tree.archive_part(task, g),
                  dfs_tree.history_part(task, g)):      # a history-format task's nodes are in the last
            try:
                st = p.stat()
                key.append((st.st_mtime_ns, st.st_size))
            except OSError:
                key.append(0)
    hit = _commit_cache.get(task)
    if hit and hit[0] == key:
        return hit[1]
    got = dfs_tree.node_commits(task)
    _commit_cache[task] = (key, got)
    return got


def archive_text(task):
    tags = dfs_tree.part_tags(task)
    paths = [dfs_tree.archive_part(task, g) for g in tags]
    return "\n\n".join(p.read_text() for p in paths if p.exists())


ISO = __import__("re").compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")


def humanize(text):
    """A status line with its timestamps as ages: `open raise 2026-10-02T08:20:00Z on W9.3`
    is `open raise 4d ago on W9.3`. The timestamp is the raise's identity, not what to read."""
    return ISO.sub(lambda m: dfs_tui.age(m.group(0)), text or "")


def plain(card):
    """The card without the terminal's glyphs: the page says `confirmed`, not a tick."""
    out = []
    for block in card:
        role, text = block[0], block[1]
        if role == "meta":
            text = text.split(" ", 1)[1] if " " in text else text
        elif role == "label":
            text = text.replace("⚑ ", "")
        out.append([role, text] + list(block[2:]))      # a mark block carries who, approved and owned
    return out


evidence_lines = dfs_tui.evidence_lines     # the Accept dialog and the terminal's assumptions view share it


def voice_json(v, target):
    """Who composed a text, for the page: `who` (author, agent or unknown), its `session`, whether the author
    `approved` it or confirmed it as `owned`, the `label` in words, and the `target` the page posts to approve or
    own it (a log entry's timestamp, or Goal or Background)."""
    return dict(who=v["who"], session=v["session"], approved=v["approved"], owned=v["owned"],
                label=dfs_tree.voice_mark(v), target=target)


def raise_json(r):
    return dict(ts=r["ts"], age=dfs_tui.age(r["ts"]),
                on=r["args"][0] if r["args"] else "", body=r["body"].strip())


def skim_for(t, nd):
    """The one line under a node: what the author overruled, else the verdict."""
    story = dfs_tree.story(t, nd["id"])
    if story["overruled"]:
        why = (story["overruled"]["body"].strip().splitlines() or [""])[0]
        return "overruled by you: " + dfs_tui.first_sentence(why)
    return dfs_tui.first_sentence(nd["fields"].get("Determination"))


ART_NAME = r"[0-9A-Za-z][0-9A-Za-z._-]*"
RUN_NAME = r"[0-9A-Za-z][0-9A-Za-z._@-]*"
ART_TYPES = {".html": "text/html", ".png": "image/png", ".svg": "image/svg+xml",
             ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
             ".webp": "image/webp"}
# What the author attaches beside a picture: plain documents, served as what they are and never
# sniffed into a page (`send` says `nosniff`), under the same sandbox as everything in `.dfs/artefacts`.
FILE_TYPES = {".pdf": "application/pdf", ".txt": "text/plain",
              ".md": "text/plain", ".csv": "text/plain",
              ".json": "text/plain", ".log": "text/plain"}
PICTURES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}


def segment(path, prefix, pattern, what):
    """The one URL segment after `prefix`, percent-decoded: the page writes each id with
    encodeURIComponent, so `W1@fx` arrives as `W1%40fx`. Decoded after the split, so an
    encoded `/` stays inside its segment, and refused unless it is all `pattern`."""
    raw = path[len(prefix):]
    try:
        name = unquote(raw, errors="strict")
    except UnicodeDecodeError:
        name = ""
    if "/" in raw or not re.fullmatch(pattern, name):
        raise Refused("no such %s" % what, 404)
    return name


# An artefact is a page an AGENT wrote, opened from the same address as the controls that
# start agents. So it is served sandboxed: an opaque origin, no network, no way to reach
# `/api` as this page (and a cross-origin write is refused, `same_origin`). The checker
# (artefact_check.sh) already holds them to self-contained, which is all they need.
# One thing a page may do: `connect-src 'self'` lets it reach `/artefact-state/<itself>` (the route; the page, served at
# `artefacts/<itself>`, asks for it as `../artefact-state/<itself>`, so a prefix another app mounts this under still holds), which
# keeps what the reader left on it and, from the page the raise names, records the answer. Every
# `/api` write still needs JSON from this server's own origin, and a sandboxed page has neither
# (JSON asks a preflight this server never grants; its origin is `null`).
# How the template once built its address, from the root. `Handler.artefact` serves a page saying it as the relative
# address instead. Every page made before the template went relative has it, so this stays while such pages are kept
# (it matches this one spelling only; a page that wrote it another way keeps the root path and fails under a prefix).
OLD_STATE_URL = b"'/artefact-state/' + location.pathname"
ART_CSP = ("sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; "
           "style-src 'unsafe-inline'; img-src data: 'self'; font-src data:; connect-src 'self'")


def strings(obj):
    """Every string inside a nested structure: the prose to scan for artefact names."""
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from strings(v)
    elif isinstance(obj, (list, tuple, set)):
        for v in obj:
            yield from strings(v)


def artefact_title(path):
    try:
        head = path.read_text(errors="replace")[:4096]
    except OSError:
        return ""
    m = re.search(r"<title[^>]*>(.*?)</title>", head, re.S | re.I)
    return html.unescape(" ".join(m.group(1).split())) if m else ""


_made_cache = {}


def made_at(path):
    """When an artefact was made, as epoch seconds: the git author time of the commit that added
    the file (the author time survives a rebase, the committer time does not), else the file's
    own mtime for one git does not know (not committed yet, or `.dfs` gitignored). A git answer is
    kept by path and mtime, since the file is the same while neither changes; a fallback is not,
    so a file that is committed later gets its git time."""
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return 0
    hit = _made_cache.get(path)
    if hit and hit[0] == mtime:
        return hit[1]
    try:
        out = subprocess.run(["git", "log", "--diff-filter=A", "-1", "--format=%at", "--", path.name],
                             capture_output=True, text=True, cwd=path.parent).stdout.strip()
    except OSError:
        out = ""
    if out.isdigit():
        _made_cache[path] = (mtime, int(out))
        return int(out)
    return mtime // 10**9


PRIME_MADE = 5      # uncached artefacts in one folder before one `git log` of the folder is used


def prime_made(paths):
    """Fill `made_at`'s cache for `paths` with ONE `git log` of their folder when five or more
    are not kept yet: each `made_at` on its own starts a git process that walks the history to
    the commit adding that file (8 ms each; 12 artefacts were a third of a cold task read). The
    log lists every added file newest first, so the first time a name appears is the commit
    `git log -1` would give (`--no-renames`, so a moved file is an addition in both). A file the
    log does not show is left for `made_at` to answer: one git process each, and an artefact git
    does not know (untracked, or ignored) is never kept, so five or more of them in a folder start
    this full-history log on every cold read and it finds nothing. `core.quotepath=false` keeps
    a name with non-ASCII letters as written, so that it matches."""
    by_dir = {}
    for p in paths:
        try:
            mtime = p.stat().st_mtime_ns
        except OSError:
            continue
        hit = _made_cache.get(p)
        if not (hit and hit[0] == mtime):
            by_dir.setdefault(p.parent, []).append((p, mtime))
    for folder, todo in by_dir.items():
        if len(todo) < PRIME_MADE:
            continue
        try:
            out = subprocess.run(["git", "-c", "core.quotepath=false", "log", "--diff-filter=A", "--no-renames", "--format=\x01%at",
                                  "--name-only", "--relative", "--", "."],
                                 capture_output=True, text=True, cwd=folder, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        first, at = {}, None
        for line in out.splitlines():
            if line.startswith("\x01"):
                at = line[1:]
            elif line and at is not None and "/" not in line:
                first.setdefault(line, at)
        for p, mtime in todo:
            if first.get(p.name, "").isdigit():
                _made_cache[p] = (mtime, int(first[p.name]))


ART_NAMED = r"(%s\.(?:html|png|jpe?g|gif|webp|svg|pdf|txt|md|csv|json|log))\b" % ART_NAME
_ART_EXT = re.compile(r"\.(?:html|png|jpe?g|gif|webp|svg|pdf|txt|md|csv|json|log)", re.I)
_ART_CLASS = frozenset("0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ._-")
_ART_RUN = re.compile(r"[0-9A-Za-z._-]*")


def art_names(text):
    """`re.findall(ART_NAMED, text, re.I)`, found by looking only at the words that hold a file
    extension. The one regex tried every letter of a megabyte of prose as the start of a name (137 ms
    for a large task); this scans for the extensions first and runs it on the word around each, which
    gives the same names in the same order."""
    out, end = [], 0
    for m in _ART_EXT.finditer(text):
        if m.start() < end:
            continue            # in the word already read
        start = m.start()
        while start and text[start - 1] in _ART_CLASS:
            start -= 1
        end = _ART_RUN.match(text, m.start()).end()
        out += re.findall(ART_NAMED, text[start:end + 1], re.I)       # one more letter, for the `\b` after an extension
    return out


def artefacts_for(text, nodes=()):
    """The artefacts a task's prose names (as the screen's `v` pane finds them: by scanning
    for `<name>.html`, and for a screenshot `<name>.png` and the other picture types) that
    exist in `.dfs/artefacts` or an item worktree's, newest first (by `made_at`; artefacts made in the
    same second keep the order the prose names them). Each: file, title, kind ("page" or "image")
    made (epoch seconds, from `made_at`) and node: the id of the node that made it, which is the first of `nodes` (pairs of a node id
    and the prose it holds, in tree order) to name the file, or "" when no node does."""
    on_disk = {}
    for root in [dfs_paths.artefacts()] + [s / "artefacts" for s in dfs_paths.worktree_states()]:
        try:
            for p in sorted(root.iterdir()):
                if ((p.suffix.lower() in ART_TYPES or p.suffix.lower() in FILE_TYPES)
                        and not p.name.startswith(("_", ".")) and p.is_file()):
                    on_disk.setdefault(p.name, p)
        except OSError:
            pass
    named = []
    for name in art_names(text):
        if name in on_disk and name not in named:
            named.append(name)
    made = {}
    for nid, prose in nodes:
        for name in art_names(prose):
            made.setdefault(name, nid)

    def label(n):   # what the author called an attachment: the text of `[label](.dfs/artefacts/<n>)`
        m = re.search(r"\[([^\]\n]+)\]\((?:\.dfs/)?artefacts/%s\)" % re.escape(n), text)
        return m.group(1).strip() if m else ""

    def entry(n):
        suffix = on_disk[n].suffix.lower()
        page = suffix == ".html"
        return dict(file=n, title=(artefact_title(on_disk[n]) if page else label(n) if suffix in FILE_TYPES else "") or n,
                    kind="page" if page else "file" if suffix in FILE_TYPES else "image", node=made.get(n, ""),
                    made=made_at(on_disk[n]))
    prime_made([on_disk[n] for n in named])
    return [entry(n) for n in sorted(named, key=lambda n: made_at(on_disk[n]), reverse=True)]


def made_by(t, rows, raised=None):
    """Each live node of a task page's `rows`, in tree order, with the prose it holds: its own
    fields (Approach, Hypothesis, Evidence, Determination) and the bodies of every raise on it.
    `raised` maps a node id to those bodies, answered or not, since a row holds only the open
    ones. Not the card, which also carries the status line, the commit subjects and the
    author's answers, and not the log at large: only what the node itself says."""
    nodes, raised = dfs_tree.by_id(t), raised or {}
    return [(r["id"], "\n".join(strings([nodes[r["id"]]["fields"], raised.get(r["id"], [])])))
            for r in rows if r["kind"] == "node" and r["status"] != "pruned"]


def raised_on(t):
    """`{node id: [body of each raise on it]}` from the task's log, whether answered or not."""
    out = {}
    for e in t["log"]:
        if e["kind"] == "raise" and e["args"]:
            out.setdefault(e["args"][0], []).append(e["body"])
    return out


_task_cache = {}
TASK_CACHE_TTL = 60.0       # what the file stamps do not show (git: commits, when an artefact was made)
TASK_CACHE_RACY = 0.05      # a file this young may be written again in the same clock tick: never trusted


def _stat_stamp(path):
    """(mtime, size) of a file or directory, None when it is not there."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def _task_stamps(task):
    """What `task_json` reads from disk, as stamps: every part of the task (its tree, archive, log and
    history), the artefact directories, and what else the answer turns on (the branch, GitHub mode, the
    item worktree). Stat only. None while any of it is too new to trust."""
    tags = dfs_tree.part_tags(task)
    paths = []
    for g in tags:
        paths += [dfs_tree.part_path(task, g), dfs_tree.archive_part(task, g),
                  dfs_tree.log_part(task, g), dfs_tree.history_part(task, g)]
    paths += [dfs_paths.artefacts()] + [s / "artefacts" for s in dfs_paths.worktree_states()]
    stamps = [_stat_stamp(p) for p in paths]
    return (tuple(tags), tuple(str(p) for p in paths), tuple(stamps), dfs_paths.branch_tag_or_none(),
            dfs_paths.read_github(), str(dfs_paths.worktree(task))), stamps


def _task_trusted(stamps):
    """Whether no stamp is as new as the clock can tell apart: a write in the same tick as the one a
    build saw keeps the mtime, and only the size would show it, which a rewrite may keep too."""
    limit = time.time_ns() - int(TASK_CACHE_RACY * 1e9)
    return all(s is None or s[0] < limit for s in stamps)


def accept_voice(t):
    """The voice of the author's last accept, for the page's header line: an accept an agent wrote for them
    still unblocks and counts as theirs, and this says who composed it."""
    last = [e for e in t["log"] if e["kind"] == "accept"]
    return voice_json(dfs_tree.voice(t, last[-1]), last[-1]["ts"]) if last else None


def task_json(task, include_archived=False):
    """One task for the page, from the last answer while the files it was made from are as they were
    (`_task_stamps`; the chains `runs` are always read afresh). Building one is 0.1 to 0.4 s for a
    large task, and a link to it waits on that. An answer is kept only when its files are older than
    `TASK_CACHE_RACY` and for `TASK_CACHE_TTL`; the artefacts it names are checked by their own
    stamps on each read. A task that is not live (an archived one) is not kept."""
    if not dfs_tree.exists(task):       # the page asks with `archived=1`, which a live task ignores
        _task_cache.pop(task, None)     # a deleted or archived task keeps no entry
        return _task_build(task, include_archived)
    key, stamps = _task_stamps(task)
    hit = _task_cache.get(task)
    if hit and hit["key"] == key and time.monotonic() - hit["at"] < TASK_CACHE_TTL \
            and all(_stat_stamp(p) == st for p, st in hit["files"]):
        return dict(hit["data"], runs=runs_for(task))
    began = time.monotonic()
    data = _task_build(task, False)
    if _task_trusted(stamps) and _task_stamps(task)[0] == key:
        roots = [dfs_paths.artefacts()] + [s / "artefacts" for s in dfs_paths.worktree_states()]
        files = []
        for a in data["artefacts"]:
            for root in roots:
                if (root / a["file"]).is_file():
                    files.append((root / a["file"], _stat_stamp(root / a["file"])))
                    break
        if all(st is None or st[0] < time.time_ns() - int(TASK_CACHE_RACY * 1e9) for _p, st in files):
            _task_cache[task] = dict(key=key, at=began, data=data, files=files)
    return data


def _task_build(task, include_archived=False):
    """One task for the page. A live task is read as ever. With `include_archived`, a task that
    is not live is looked for among the archived ones (read from `archived_dir()`), and the
    answer says `archived: true`; nothing the page posts reaches it, since `dfs_tree.exists` is
    false for it."""
    archived = False
    if dfs_tree.exists(task):
        t = dfs_tree.load(task)
        archive, commits = archive_text(task), commits_for(task)
    elif include_archived and task in dfs_tree.archived_task_ids():
        archived = True
        t = dfs_tree.load_archived(task)
        archive, commits = dfs_tree.archived_archive_text(task), dfs_tree.node_commits(task)
    else:
        raise Refused("no task %s" % task, 404)
    status, why = dfs_tree.status_of(t)
    accepted = dfs_tree.accepted(t)
    dfs_tui.prime_commit_paths([c[0] for cs in commits.values() for c in cs[:dfs_tui.READ_COMMITS]])
    rows = []
    for row in dfs_tui.tree_entries(t):
        if row["kind"] == "section":
            rows.append(dict(kind="section", key=row["key"], name=row["name"],
                             text=row["text"], open=row["open_default"],
                             voice=voice_json(row["voice"], row["name"]) if row.get("voice") else None,
                             parts=[list(p) for p in row.get("parts") or []]))
        elif row["kind"] == "raise":
            rows.append(dict(kind="raise", key=row["key"], **raise_json(row["raise_"])))
        else:
            nd, st = row["node"], row["status"]
            f = nd["fields"]
            story = dfs_tree.story(t, nd["id"])
            # Without the raises: the page draws those itself, with the Answer button.
            card = dfs_tui.node_card(t, dict(row, raises=[]), archive, commits.get(nd["id"], ()))
            rows.append(dict(
                kind="node", key=nd["id"], id=nd["id"], title=nd["title"], status=st,
                depth=row["depth"], indent=row["indent"], kids=row["kids"], chain=row["chain"],
                parent=nd["parent"] or "",
                progress=row["progress"],
                skim=skim_for(t, nd),
                editable=st in ("open", "parked") and nd["fields"].get("Approach") != dfs_tree.SHELF_STUB,
                approach=nd["fields"].get("Approach", ""),
                raises=[raise_json(r) for r in row["raises"]],
                under=row["under"],
                assumes=row["assumes"], ask=row["asks"],
                wrong=dfs_tree.split_falsifier(dfs_tree.without_page(f.get("Hypothesis")))[1],
                page=next(iter(dfs_tree.ARTEFACT_REF.findall(f.get("Hypothesis") or "")), ""),
                answered=bool(story["answered"]), overruled=bool(story["overruled"]),
                card=plain(card[1:])))      # [1:]: the heading is the row
    nodes = dfs_tree.by_id(t)
    held = dfs_tui.archived_evidence(archive)
    assumed = []
    for nid in ([] if accepted else dfs_tree.assumed(t)):
        f = nodes[nid]["fields"]
        assumption, wrong = dfs_tree.split_falsifier(dfs_tree.without_page(f.get("Hypothesis")))
        assumed.append(dict(task=task, id=nid, title=nodes[nid]["title"],
                            assumption=assumption, wrong=wrong, ask=f.get("Ask", ""),
                            evidence=evidence_lines(nodes[nid], held.get(nid, ()))))
    return dict(id=task, goal=t["name"] or (t["goal"].splitlines() or [""])[0],
                name=t["name"], goal_text=t["goal"], runs=runs_for(task),
                artefacts=artefacts_for("\n".join(strings(t)), made_by(t, rows, raised_on(t))),
                status=status, why=humanize(why), accepted=accepted,
                acceptable=dfs_tree.acceptable(t), rows=rows, assumed=assumed,
                notes=[dict(kind=g["kind"], heading=dfs_tui.note_heading(g),
                            body="\n\n".join(b for _ts, _v, b in g["notes"]))
                       for g in dfs_tree.note_sessions(t)],
                sessions=dfs_tree.sessions_since_author(t), draft=dfs_tree.is_draft(t),
                ux=dfs_tree.is_ux(t),
                accept_voice=accept_voice(t) if accepted else None,
                pr=dfs_tree.pr_url(t), pr_ready=dfs_tree.pr_ready(t), archived=archived)


RUN_LISTED = 12             # the newest chains a task page lists
RUN_CHUNK = 128 * 1024     # the most of a run's log one answer carries


def run_entry(r):
    """What the page needs of one chain: no path, only the directory's name, which `run_log`
    finds again among the run directories rather than joining onto a root."""
    return dict(name=os.path.basename(r["dir"]), item=r["item"], state=r["state"],
                progress=dfs_runs.progress(r), mode=r["mode"], agent=r["agent"],
                started=r["started"], finished=r["finished"], stop=r["stop"], rc=r["rc"],
                peak=r["peak"], turns=r["turns"], has_log=bool(r["console"]), sessions=run_sessions(r),
                messages=[dict(text=m["text"], state=m["state"], sent=m["sent"], delivered=m.get("delivered"))
                          for m in dfs_runs.messages(r["dir"])],
                takes_messages=bool(r["live"] and dfs_runs.takes_messages(r)))


MESSAGE_CHARS = 4000        # the page's box stops here (maxlength), and so does the endpoint


def run_message(body):
    """The author's message to a live chain's session, left in its inbox: the session
    reads it at its next tool call, or as it stops (inbox.py). It starts nothing, so it
    is not off with the work."""
    name = need(body, "run", "a run")
    text = need(body, "message", "a message")
    if len(text) > MESSAGE_CHARS:
        raise Refused("a message is at most %d characters" % MESSAGE_CHARS)
    run = next((r for r in dfs_runs.run_dirs() if os.path.basename(r["dir"]) == name), None)
    if run is None:
        raise Refused("no such run", 404)
    if not run["live"]:
        raise Refused("that chain has ended: there is no session to send to", 409)
    if not dfs_runs.takes_messages(run):
        raise Refused(dfs_runs.refusal(run), 409)
    try:
        dfs_runs.post_message(run["dir"], text)
    except OSError as e:
        raise Refused("could not leave the message: %s" % e, 500)
    HUB.notify()
    return run_entry(run)


SESSION_NAME = r"run-[0-9]+"
SESSION_ROWS = 3000         # the most of a session's rows one answer carries: its tail


def run_sessions(r):
    """The sessions a chain has captured, `run-1` first: each `run-N.json` beside its console.

    ⚠️ **THE CONSOLE IS NOT THE SESSION.** It is the runner's own lines, and under codex
    that is all it is for the whole run: `exec --json` streams the session into its
    `run-N.json`, so a page that opened the console alone showed a codex run as four lines
    of the runner and nothing of what the session did."""
    try:
        names = os.listdir(r["dir"])
    except OSError:
        return []
    found = [n[:-len(".json")] for n in names if re.fullmatch(SESSION_NAME + r"\.json", n)
             and os.path.getsize(os.path.join(r["dir"], n)) > 0]
    return sorted(found, key=lambda n: int(n.split("-")[1]))


def session_rows(path, agent):
    """One session's capture as (session id, rows of [text, role]), by the terminal log pane's own
    renderers, so the page and the screen condense a session alike."""
    result, events = dfs_tui.read_result(path)
    # A stream that is one line (a run that died on its first event) parses as one object,
    # which `read_result` takes for claude's result.
    if result is not None and agent != "claude":
        result, events = None, [result]
    if result is not None:
        sid = str(result.get("session_id") or "")
        text = str(result.get("result") or "")
        role = "err" if result.get("is_error") else "say"
        if not text.strip():
            return sid, [("  (no result text)", "dim")]
        if role == "err":
            return sid, [("  " + text.strip(), role)]  # one error is one row, its lines and blank lines inside it
        # Blank lines stay, so an answer's paragraphs and code blocks keep their breaks.
        return sid, [("  " + ln if ln.strip() else "  ", role) for ln in text.splitlines()]
    if agent == "kiro":
        return dfs_tui.kiro_session_id(events), dfs_tui.kiro_result_lines(events)
    if agent == "opencode":
        return dfs_tui.opencode_session_id(events), dfs_tui.opencode_result_lines(events)
    return dfs_tui.codex_session_id(events), dfs_tui.codex_result_lines(events, blank=True)


def session_messages(rows):
    """A session's rows as chat messages, for the page to draw as the in-app chat does.

    Rows are lines, each with a role; a message is a run of rows of one kind:
    `say` rows are one `agent` message, a `you` row is a `you` message, `think` rows are one
    `think` note, `run` and `out` rows are one `tool` message (`lines`, and `count` for the
    commands run), an `err` row is an `error`, and `head` and `dim` rows are a `note`. A
    message of another kind begins a new one, so two answers with a command between them stay
    two. An agent row loses only the two-space prefix the terminal pane draws rows with, so
    the indentation of a nested list or a code block, and the blank lines between paragraphs,
    stay. A `you` row also loses its `you: ` label, which the page shows as the speaker."""
    kind = dict(say="agent", you="you", think="think", run="tool", out="tool", err="error",
                head="note", dim="note")
    out = []
    for text, role in rows:
        k = kind.get(role, "note")
        if k == "note" and not text.strip():
            continue                                 # the blank row the head leaves, not a message
        if role == "err" and out and out[-1]["role"] == "tool" and text.lstrip().startswith("←"):
            k = "tool"                               # a failed command's output belongs to the command
        # A `you` row, and each error, stands alone; a tool message and a run of the others join.
        if not out or out[-1]["role"] != k or k in ("you", "error"):
            out.append(dict(role=k, lines=[], count=0))
        m = out[-1]
        body = text.strip()
        if k == "agent":
            body = (text[2:] if text.startswith("  ") else text).rstrip()
        if k == "you" and body.startswith("you: "):
            body = body[len("you: "):]
        if k == "think":
            body = re.sub(r"^(?:…|~)\s*", "", body)
        elif k == "error":
            body = (body[1:] if body.startswith("⨯") else body).strip()
        m["lines"].append(body)
        if role == "run":
            m["count"] += 1
    for m in out:
        if m["role"] == "tool":
            continue                                 # a tool message is its `lines` and `count`
        m["text"] = "\n".join(m.pop("lines")).strip("\n")
        del m["count"]
    return out


def run_session(run, session):
    """One session of a chain, condensed: the tail of its rows, and how many were cut before them."""
    if session not in run_sessions(run):
        raise Refused("no such session in that run", 404)
    agent = run["agent"] or "claude"
    try:
        sid, rows = session_rows(os.path.join(run["dir"], session + ".json"), agent)
    except OSError as e:
        raise Refused("cannot read that session: %s" % e, 500)
    cut = max(0, len(rows) - SESSION_ROWS)
    shown = [(dfs_tui.strip_ansi(t), role) for t, role in rows[cut:]]
    return dict(run_entry(run), session=session, sid=sid, cut=cut,
                rows=[list(r) for r in shown], messages=session_messages(shown))


def runs_for(task):
    """The newest chains that worked this task, newest first."""
    return [run_entry(r) for r in dfs_runs.run_dirs() if r["item"] == task][:RUN_LISTED]


def run_log(name, start=None, session=None):
    """A chain's console log. With no `start` the last `RUN_CHUNK` bytes, from a line start;
    with one, what has been written since that byte, so a live log is followed by asking
    again from the `end` the last answer gave. With a `session` (`run-2`), that session's
    capture condensed instead (`run_session`). `name` is matched against the run directories
    that exist, never joined onto a path, and `session` against the sessions found in it."""
    run = next((r for r in dfs_runs.run_dirs() if os.path.basename(r["dir"]) == name), None)
    if run is None:
        raise Refused("no such run", 404)
    if session is not None:
        return run_session(run, session)
    if not run["console"]:
        return dict(run_entry(run), text="", start=0, end=0)
    try:
        size = os.stat(run["console"]).st_size
        first = start is None or start > size   # first look, or the file is not the one we saw
        if first:
            start = max(0, size - RUN_CHUNK)
        with open(run["console"], "rb") as fh:
            fh.seek(start)
            data = fh.read(RUN_CHUNK)
    except OSError as e:
        raise Refused("cannot read that log: %s" % e, 500)
    if first and start and b"\n" in data:
        cut = data.index(b"\n") + 1            # a cut tail begins at a line, not mid-line
        start, data = start + cut, data[cut:]
    if run["live"] and not data.endswith(b"\n") and b"\n" in data:
        data = data[:data.rindex(b"\n") + 1]   # a half-written line waits for the next ask
    return dict(run_entry(run), text=data.decode("utf-8", "replace"), start=start, end=start + len(data))


def assumptions_json():
    """Every open assumption (an old Ask counts) in every task not yet accepted. The page no longer shows this
    list (each task has its own Flagged view); the endpoint stays for API clients."""
    out = []
    for it in dfs_state.items():
        out += task_json(it["id"])["assumed"]
    return dict(assumed=out)


# ── what the author writes (the same log entries tui.py writes) ──────────────

def read_mark(body):
    """Who composed the text a request posts: `by` is `author`, or `agent` with the `session` that
    wrote it, and `quotes` is [{text, source}], the author's exact words inside an agent's text.
    Returns (by, quotes) as `dfs_tree.append_log` takes them; a request with no `by` has no mark, which
    reads unknown and weighs as an agent's text. A malformed one is a 400."""
    by, quotes = body.get("by"), body.get("quotes")
    if by is None:
        if quotes or body.get("session"):
            raise Refused("`by` says who composed the text: author, or agent with a session")
        return None, None
    if by == "author":
        mark = "author"
    elif by == "agent":
        session = body.get("session")
        if not isinstance(session, str) or not session.strip():
            raise Refused("an agent's text names its `session`")
        mark = "agent:" + session.strip()
    else:
        raise Refused("`by` is author or agent, not %r" % (by,))
    if quotes is not None and (not isinstance(quotes, list) or not all(
            isinstance(q, dict) and isinstance(q.get("text"), str) and isinstance(q.get("source"), str)
            for q in quotes)):
        raise Refused("`quotes` is a list of {text, source}")
    try:
        dfs_tree.check_mark(mark)
    except ValueError as e:
        raise Refused(str(e))
    return mark, quotes or None


def need(body, key, what):
    v = body.get(key)
    if not isinstance(v, str) or not v.strip():
        raise Refused("%s is needed" % what)
    return v.strip()


def set_title(body):
    try:
        name = dfs_paths.write_title(need(body, "title", "a name"))
    except ValueError as e:
        raise Refused(str(e))
    except OSError as e:
        raise Refused("could not write %s: %s" % (dfs_paths.rel(dfs_paths.title_file()), e), 500)
    HUB.notify()
    return dict(title=name)


def set_background(body):
    """Choose the page background for light mode (`light`) and for dark mode (`dark`), each
    `#rrggbb`, or clear one with an empty string so that mode keeps the design's paper; a
    mode left out is unchanged. The project's colour, which marks the top, is not touched."""
    given = {m: body[m] for m in dfs_paths.MODES if m in body}
    if not given or not all(isinstance(v, str) for v in given.values()):
        raise Refused("a light or a dark background is needed")
    try:
        have = dfs_paths.write_background(**given)
    except ValueError as e:
        raise Refused(str(e))
    except OSError as e:
        raise Refused("could not write %s: %s" % (dfs_paths.rel(dfs_paths.background_file()), e), 500)
    HUB.notify()
    return dict(background=have, palettes=dfs_paths.background_palettes())


def attach(body):
    """Keep a picture or file the author attaches to what they write (`name`, and `data` in
    base64) as `.dfs/artefacts/<uuid>.<ext>`, and give back the reference to put in the text:
    `![name](.dfs/artefacts/<uuid>.png)` for a picture, which the page draws in place, and
    `[name](.dfs/artefacts/<uuid>.pdf)` for a file. The text carries it, to the page and to the
    agent that reads the answer or correction, so nothing else records it. A picture is held to
    its bytes (a png named .png), a document to its extension; 8 MB at most."""
    import uuid
    name = need(body, "name", "the file's name")
    ext = os.path.splitext(name)[1].lower()
    if ext not in PICTURES and ext not in FILE_TYPES:
        raise Refused("attach a picture (png, jpeg, gif, webp) or a pdf, txt, md, csv, json or log file", 415)
    try:
        data = base64.b64decode(need(body, "data", "the file"), validate=True)
    except (ValueError, TypeError):
        raise Refused("that is not base64")
    if not data:
        raise Refused("that file is empty")
    if len(data) > dfs_paths.IMAGE_MAX:
        raise Refused("an attachment is 8 MB or smaller", 413)
    if ext in PICTURES and dfs_paths.image_type(data) != ART_TYPES[ext]:
        raise Refused("that is not a %s picture" % ext[1:], 415)
    if ext == ".jpeg":
        ext = ".jpg"
    file = "%s%s" % (uuid.uuid4(), ext)
    try:
        dfs_paths.write_atomically(dfs_paths.artefacts() / file, data)
    except OSError as e:
        raise Refused("could not write %s: %s" % (file, e), 500)
    label = " ".join(re.sub(r"[\[\]]", " ", os.path.basename(name)).split()) or file
    ref = "%s[%s](.dfs/artefacts/%s)" % ("!" if ext in PICTURES else "", label, file)
    return dict(file=file, ref=ref)


def set_background_image(body):
    """Set the picture behind the page (`image`, a png, jpeg, webp or gif in base64) or clear it
    with an empty string, for the `mode` "light" or "dark", or for both when there is none. The
    background colours are not touched."""
    value, mode = body.get("image"), body.get("mode", "")
    if not isinstance(value, str):
        raise Refused("an image is needed")
    if not isinstance(mode, str):
        raise Refused("a mode is light or dark")
    try:
        data = base64.b64decode(value, validate=True) if value else b""
        dfs_paths.write_background_image(data, mode)
    except ValueError as e:
        raise Refused(str(e) if "background image" in str(e) or "a mode" in str(e) else "that is not base64")
    except OSError as e:
        raise Refused("could not write %s: %s" % (dfs_paths.rel(dfs_paths.background_image_file()), e), 500)
    HUB.notify()
    return dict(background_image=dfs_paths.background_image_versions())


def set_icon(body):
    """Set the installed app's icon (`image`, a png, jpeg, webp or gif in base64) or go back to
    the built-in one with an empty string."""
    value = body.get("image")
    if not isinstance(value, str):
        raise Refused("an image is needed")
    try:
        data = base64.b64decode(value, validate=True) if value else b""
        dfs_paths.write_icon(data)
    except ValueError as e:
        raise Refused(str(e) if "an icon" in str(e) else "that is not base64")
    except OSError as e:
        raise Refused("could not write %s: %s" % (dfs_paths.rel(dfs_paths.icon_file()), e), 500)
    HUB.notify()
    return dict(icon=dfs_paths.icon_version())


def set_theme(body):
    """Choose the project's colour (`#rrggbb`), or clear the choice with an empty string
    so it follows the name again."""
    value = body.get("colour")
    if not isinstance(value, str):
        raise Refused("a colour is needed")
    try:
        colour = dfs_paths.write_theme(value)
    except ValueError as e:
        raise Refused(str(e))
    except OSError as e:
        raise Refused("could not write %s: %s" % (dfs_paths.rel(dfs_paths.theme_file()), e), 500)
    HUB.notify()
    return dict(colour=colour, chosen=bool(dfs_paths.read_theme()))


def new_task(body):
    """A new task, as `run --open` writes one: a name and the goal in the author's words, with
    an empty tree (steps are added as nodes after); `draft` makes it one the work passes
    over."""
    name = need(body, "name", "a name")
    goal = body.get("goal") or ""
    if not isinstance(goal, str) or len(goal) > 20000:
        raise Refused("the goal is text")
    draft = body.get("draft", False)
    if not isinstance(draft, bool):
        raise Refused("draft is true or false")
    by, quotes = read_mark(body)
    with LOCK:
        try:
            task = dfs_tree.create_task(name, goal, task=body.get("id") or None,
                                        draft=draft, by=by, quotes=quotes)
        except (ValueError, dfs_paths.NoBranch) as e:
            raise Refused(str(e), 409)
    HUB.notify()
    return dict(added=task)


MOVES = {"up", "down", "out", "in", "break", "stop", "place"}

# Why a move that cannot be made cannot: the terminal's own words (tui.py reorder,
# reparent, toggle_break), since it is the same rule refusing. The list is drawn upside
# down (the last task in the work order is the top row), and up and down are on that
# screen, as the terminal's keys are: up is later in order.md, and "first" is the top row.
MOVE_REFUSAL = {
    "up": "is already first among its siblings", "down": "is already last among its siblings",
    "out": "is already at the root",
    "in": "has no sibling below it in this section to go under",
    "place": "cannot go there: a drag stays among its own siblings",
}


def reorder(body):
    """Move one task in `.dfs/order.md`, as the terminal's `[` `]` `{` `}` `b` `B` do.

    The whole tree is read from the derivation, moved by `order.py`, and written whole
    (`write_order`), so the fences survive. A move that cannot be made is a 409 saying
    why, and the file is not touched.
    """
    item = need(body, "item", "the task")
    move = body.get("move")
    if move not in MOVES:
        raise Refused("a move is one of %s" % ", ".join(sorted(MOVES)))
    with LOCK:
        items = dfs_state.full()["items"]
        nodes = dfs_order.tree_of(items)
        if dfs_order.index_of(nodes, item) is None:
            raise Refused("no task %s" % item, 404)
        if move == "break":
            had = dfs_order.has_break_after(nodes, item)
            after = dfs_order.break_toggled(nodes, item)
            refusal = ("is nested — a break separates whole branches, never cuts one"
                       if dict(nodes).get(item) else
                       "is the top item — a break above it would gate nothing")
        elif move == "stop":
            after = dfs_order.stop_toggled(nodes, item)
            refusal = ("is nested — a break separates whole branches, never cuts one"
                       if dict(nodes).get(item) else
                       "is the top item — a break above it would gate nothing")
        else:
            if move == "place":
                target, where = need(body, "target", "the task to go beside"), body.get("where")
                if where not in ("before", "after"):
                    raise Refused("where is before or after")
                if dfs_order.index_of(nodes, target) is None:
                    raise Refused("no task %s" % target, 404)
            after = {"up": lambda: dfs_order.moved(nodes, item, 1),
                     "down": lambda: dfs_order.moved(nodes, item, -1),
                     "out": lambda: dfs_order.outdented(nodes, item),
                     "in": lambda: dfs_order.indented(nodes, item),
                     "place": lambda: dfs_order.placed(nodes, item, target, where == "after")}[move]()
            refusal = MOVE_REFUSAL[move]
        if after is None:
            raise Refused("%s %s" % (item, refusal), 409)
        try:
            dfs_order.write_order(after)
        except OSError as e:
            raise Refused("could not write %s: %s" % (dfs_paths.rel(dfs_paths.order()), e), 500)
    HUB.notify()
    return state_json()


def answering_raise(page):
    """The open raise that names `page` as its answer (`Answer with:`), as (task, entry), else None."""
    for task in dfs_tree.task_ids():
        for r in dfs_tree.open_raises(dfs_tree.load(task)):
            if dfs_tree.answer_page(r["body"]) == page:
                return task, r
    return None


_page_index = {"key": None, "value": None}
_PAGE_INDEX_LOCK = threading.Lock()


def _page_index_key():
    """What the index below is made from, as stamps: the task files `roadmap_signature` stats (not the order, the
    work's log or a chain's meta.json, which no page name turns on) and the branch tag the tasks are read under.
    None while any stamp is too new to trust (`TASK_CACHE_RACY`)."""
    sig = [(p, st) for p, st in roadmap_signature() if p != "order" and p != "activity" and not p.endswith("meta.json")]
    limit = time.time_ns() - int(TASK_CACHE_RACY * 1e9)
    return (tuple(sig), dfs_paths.branch_tag_or_none()), all(st[0] < limit for _p, st in sig)


def page_index():
    """Which task answers to each page: `raises[page]` is the (task, entry) `answering_raise` finds and `nodes[page]` the
    (task, node id) `dfs_tree.deciding_node` finds, the first of each in task order. Every page that opens asks both, and
    each reads and parses every task (0.2 to 0.5 s on 260 tasks, more as the project grows), so the answer is kept for as
    long as the task files are as they were (`_page_index_key`); a build from files too new to trust is not kept. Calls
    that arrive together wait for the one build."""
    key, trusted = _page_index_key()
    with _PAGE_INDEX_LOCK:
        if _page_index["key"] is not None and _page_index["key"] == key:
            return _page_index["value"]
        raises, nodes = {}, {}
        for task in dfs_tree.task_ids():
            t = dfs_tree.load(task)
            for r in dfs_tree.open_raises(t):
                page = dfs_tree.answer_page(r["body"])
                if page:
                    raises.setdefault(page, (task, r))
            status, _ = dfs_tree.effective(t)
            by = dfs_tree.by_id(t)
            for nid in dfs_tree.assumed(t):
                if status[nid] != "parked":
                    for page in dfs_tree.ARTEFACT_REF.findall(by[nid]["fields"].get("Hypothesis") or ""):
                        nodes.setdefault(page, (task, nid))
        built = {"raises": raises, "nodes": nodes}
        _page_index.update(key=key if trusted and _page_index_key()[0] == key else None, value=built)
        return built


def record_correction(task, nid, why, by=None, quotes=None):
    """The author's correction of a node, as the web form and an assumption's page both give it:
    `correct <node>` with the directive as its body. It always overrules the model's decision, and
    cuts nothing: the session that carries it out decides what is kept."""
    t = dfs_tree.load(task)
    if nid not in dfs_tree.by_id(t):
        raise Refused("a node is needed")
    if not isinstance(why, str) or not why.strip():
        raise Refused("a directive is needed")
    try:
        dfs_tree.append_log(task, "correct", [nid], why.strip(), by=by, quotes=quotes)
    except ValueError as e:
        raise Refused(str(e))


def older_verdict(verdict):
    """A page or form made before there was one correction may still send `verdict: "refuted"`,
    which is the one correction. "confirmed" is no longer a ruling: the author gives a directive."""
    if verdict == "confirmed":
        raise Refused("confirming is gone: give a directive saying what the work should do instead")
    if verdict not in (None, "refuted"):
        raise Refused("a correction has a directive and no other verdict")


def artefact_state(page, body=None):
    """What `/artefact-state/<page>` (reached from the page as `../artefact-state/<page>`) says and does. Without a body it tells the page what the reader
    left on it (`state`), the raise it answers (`raise`, while that is open) and the node whose
    Hypothesis names it while that waits on the author (`node`). A body `{state, answer}` keeps the
    state, and records `answer` as the author's answer to the raise the page is named for; a body
    `{state, directive}` is instead the author's correction of that node. A page made before there
    was one correction posts `{verdict: "refuted", answer}`, which is read the same way."""
    if not re.fullmatch(ART_NAME, page) or not page.lower().endswith(".html") \
            or not dfs_paths.artefact_file(page).is_file():
        raise Refused("no such page", 404)
    f = dfs_paths.artefact_state() / (page + ".json")
    answered = None
    if body is not None:
        by, quotes = read_mark(body)
        with LOCK:
            found = ruling = None
            if "directive" in body or "verdict" in body:
                older_verdict(body.get("verdict"))
                directive = body["directive"] if "directive" in body else body.get("answer")
                ruling = dfs_tree.deciding_node(page)
                if not ruling:
                    raise Refused("no node waiting on the author names this page in its Hypothesis", 409)
                if not isinstance(directive, str) or not directive.strip():
                    raise Refused("a directive is needed")
            elif "answer" in body:
                text = body["answer"]
                if not isinstance(text, str) or not text.strip():
                    raise Refused("an answer is needed")
                found = answering_raise(page)
                if not found:
                    raise Refused("no open raise names this page to answer with", 409)
            if "state" in body:
                f.parent.mkdir(parents=True, exist_ok=True)
                tmp = f.with_suffix(".tmp")
                tmp.write_text(json.dumps(body["state"]))
                tmp.replace(f)
            if found:
                task, r = found
                try:
                    dfs_tree.append_log(task, "answer", [r["ts"]], text.strip(), by=by, quotes=quotes)
                except ValueError as e:
                    raise Refused(str(e))
                answered = dict(task=task, ts=r["ts"])
            if ruling:
                record_correction(*ruling, directive, by, quotes)
                answered = dict(task=ruling[0], node=ruling[1])
        if answered:
            HUB.notify()
    index = page_index()        # not a scan of every task, which each page's first look would pay
    found = index["raises"].get(page)
    try:
        saved = json.loads(f.read_text())
    except (OSError, ValueError):
        saved = None
    node = index["nodes"].get(page)
    return {"state": saved, "answered": answered,
            "raise": dict(task=found[0], ts=found[1]["ts"]) if found else None,
            "node": dict(task=node[0], id=node[1]) if node else None}


def act(name, body):
    task = need(body, "task", "the task")
    if not dfs_tree.exists(task):
        raise Refused("no task %s" % task, 404)
    t = dfs_tree.load(task)
    nodes = dfs_tree.by_id(t)
    if name == "open_pr":
        # as the terminal's `P`: GitHub mode's Open PR mark, which pushes the held branch and runs
        # `gh pr create`; the url is in the log entry it writes. The push can take minutes under
        # the git lock, and an accept or delete holds LOCK while it waits for that lock, so the
        # push runs outside LOCK, which is taken only afterwards for the entry (never both ways).
        # The page may name who asked (`requested_by`, its proxy username); it goes to the backend
        # as an unchecked claim.
        try:
            url = dfs_github.push_pr(task, *([body["requested_by"]] if body.get("requested_by") else []))
            with LOCK:
                dfs_tree.append_log(task, "pr", [url])
        except (dfs_github.GithubError, dfs_github.dfs_branch.BranchError, ValueError,
                OSError, dfs_paths.NoBranch) as e:
            raise Refused(str(e), 409)
        HUB.notify()
        return dict(task=task_json(task))
    by, quotes = read_mark(body)
    with LOCK:
        if name == "answer":
            ts = need(body, "ts", "the raise")
            if ts not in {r["ts"] for r in dfs_tree.open_raises(t)}:
                raise Refused("that raise is not open (already answered?)", 409)
            try:
                dfs_tree.append_log(task, "answer", [ts], need(body, "body", "an answer"), by=by, quotes=quotes)
            except ValueError as e:
                raise Refused(str(e))
        elif name == "correct":
            nid = need(body, "node", "the node")
            older_verdict(body.get("verdict"))
            record_correction(task, nid, need(body, "body", "a directive"), by, quotes)
        elif name == "accept":
            if not dfs_tree.acceptable(t):
                raise Refused("%s is not a finished tree waiting to be accepted" % task, 409)
            try:
                dfs_tree.append_log(task, "accept", by=by, quotes=quotes)
            except ValueError as e:
                raise Refused(str(e))
        elif name in ("approve", "own"):
            # The author approves an agent's text (it stays the agent's) or confirms an older one as
            # their own words: `target` is the timestamp of an answer, correction or accept, or Goal or Background.
            # Only `by: "author"` counts (the page's buttons send it); an agent's or no mark is a 400.
            if by != "author":
                raise Refused("`%s` is the author's: send `by: \"author\"`. An agent cannot approve a text "
                              "or confirm it as the author's own words" % name)
            try:
                dfs_tree.append_log(task, name, [need(body, "target", "the text")], by=by)
            except ValueError as e:
                raise Refused(str(e), 409)
        elif name == "edit_task":
            try:
                dfs_tree.edit_task(task, need(body, "name", "a name"), need(body, "goal", "a goal"),
                                   by=by, quotes=quotes)
            except (ValueError, dfs_paths.NoBranch) as e:
                raise Refused(str(e), 409)
        elif name == "edit_node":
            nid = need(body, "node", "the node")
            if nid not in nodes:
                raise Refused("no node %s" % nid, 404)
            try:
                dfs_tree.edit_node(task, nid, need(body, "title", "a title"), body.get("approach") or "")
            except (ValueError, dfs_paths.NoBranch) as e:
                raise Refused(str(e), 409)
        elif name == "draft":
            # as the terminal's `s`: a log entry the work's choice reads; asking for the state it is in writes nothing
            want = body.get("draft")
            if not isinstance(want, bool):
                raise Refused("draft is true or false")
            if want != dfs_tree.is_draft(t):
                try:
                    dfs_tree.append_log(task, "draft" if want else "ready")
                except (ValueError, dfs_paths.NoBranch) as e:
                    raise Refused(str(e), 409)
                # a work chain already on it would work it to the end
                if want and WORK["worker"] is not None:
                    WORK["worker"].draft_marked(task)
        elif name == "ux":
            # the UI/UX review option: a log entry the final review's brief reads; asking for the state it is in writes nothing
            want = body.get("ux")
            if not isinstance(want, bool):
                raise Refused("ux is true or false")
            if want != dfs_tree.is_ux(t):
                try:
                    dfs_tree.append_log(task, "ux" if want else "noux")
                except (ValueError, dfs_paths.NoBranch) as e:
                    raise Refused(str(e), 409)
        elif name == "delete_task":
            try:
                dfs_tree.delete_task(task)
            except (ValueError, dfs_paths.NoBranch) as e:
                raise Refused(str(e), 409)
            HUB.notify()
            return dict(deleted=task)
        elif name == "archive_task":
            try:
                dfs_tree.archive_task(task)
            except (ValueError, dfs_paths.NoBranch) as e:
                raise Refused(str(e), 409)
            HUB.notify()
            return dict(archived=task)
        elif name == "delete_node":
            nid = need(body, "node", "the node")
            if nid not in nodes:
                raise Refused("no node %s" % nid, 404)
            try:
                gone = dfs_tree.delete_node(task, nid)
            except (ValueError, dfs_paths.NoBranch) as e:
                raise Refused(str(e), 409)
            HUB.notify()
            return dict(deleted=gone, task=task_json(task))
        elif name == "add":
            parent = body.get("parent") or None
            if parent and parent not in nodes:
                raise Refused("no node %s" % parent)
            try:
                nid = dfs_tree.add_node(task, need(body, "title", "a title"), parent,
                                        body.get("approach") or "")
            except (ValueError, dfs_paths.NoBranch) as e:
                raise Refused(str(e), 409)
            HUB.notify()
            return dict(added=nid, task=task_json(task))
        else:
            raise Refused("no such action", 404)
    HUB.notify()
    return dict(task=task_json(task))


# ── the work ──────────────────────────────────────────────────────────────────

WORK = {"enabled": True, "worker": None}


LOGIN = dfs_login.Login()


def login_act(name, body):
    """The page's "Claude account": sign this machine's claude in (login.py). It replaces the login
    every run and chat uses, so it is off with the work; reading the account is not."""
    if not WORK["enabled"] and name != "login/check":
        raise Refused("signing in is off: this server was started with --no-work", 403)
    try:
        if name == "login/start":
            LOGIN.start(console=bool(body.get("console")))
        elif name == "login/code":
            LOGIN.code(need(body, "code", "the code"))
        elif name == "login/cancel":
            LOGIN.cancel()
        elif name == "login/check":
            LOGIN.refresh()
        else:
            raise Refused("not found", 404)
    except ValueError as e:
        raise Refused(str(e), 409)
    return login_state()


def login_state():
    return dict(LOGIN.state(), enabled=WORK["enabled"])


def worker():
    return _the_worker()


def _the_worker():
    if WORK["worker"] is None:
        WORK["worker"] = dfs_work.HeadlessWork(on_change=lambda: HUB.notify())
    return WORK["worker"]


CHAT = {"chats": None}


def chats():
    if CHAT["chats"] is None:
        CHAT["chats"] = dfs_chat.Chats(on_change=lambda: HUB.notify(), worker=lambda: WORK["worker"])
    return CHAT["chats"]


def chat_act(name, body=None, scope=None):
    """A chat about a task or the project. It starts an agent, so it is off with the work."""
    if not WORK["enabled"]:
        raise Refused("chat is off: this server was started with --no-work", 403)
    try:
        if name == "chat/send":
            return chats().send(need(body, "scope", "a scope"), body.get("message"))
        if name == "chat/answer":
            return chats().answer(need(body, "scope", "a scope"), body.get("answers"))
        if name == "chat/open":
            return chats().open(need(body, "scope", "a scope"), fresh=bool(body.get("fresh")), summary=bool(body.get("summary")))
        if name == "chat/interrupt":
            return chats().interrupt(need(body, "scope", "a scope"))
        if name == "chat/compact":
            return chats().compact(need(body, "scope", "a scope"))
        if name == "chat/end":
            return chats().end(need(body, "scope", "a scope"))
        if name == "chat/unarchive":
            return chats().unarchive(need(body, "scope", "a scope"))
        if name == "chat/new":
            return chats().add(need(body, "task", "a task"), archive_old=bool(body.get("archive_old")))
        if name == "chat/model":
            return chats().set_model(need(body, "scope", "a scope"), body.get("model", ""))
        if name == "chat/title":
            return chats().set_title(need(body, "scope", "a scope"), body.get("title", ""))
        if name == "chat":
            return chats().state(scope)
        if name == "chats":
            return dict(chats=chats().list())
    except ValueError as e:
        raise Refused(str(e), 409)
    raise Refused("no such action", 404)


def _chats_behind():
    """Read every chat once at the server's start: the Chats list parses each conversation, which is
    seconds for a project with many long ones, and the rows it keeps (`chat.Chats.list`) are what
    every later visit answers from."""
    try:
        chats().list()
    except Exception:
        pass            # the first visit reads them


def work_json():
    if WORK["enabled"]:
        return dict(worker().snapshot(full_cached()), enabled=True)
    # Off, the page still shows which task a chain is on and which is next, from the files.
    running, nxt = work_marks(full_cached())
    return dict(enabled=False, next=nxt, live=[dict(item=i, progress=p) for i, p in running.items()])


def work_act(name, body):
    """Start, stop and steer the work: what `w`, `n` and `K` do in the terminal."""
    if not WORK["enabled"]:
        raise Refused("the work controls are off: this server was started with --no-work", 403)
    w = worker()
    try:
        if name == "work/start":
            w.start(body.get("budget"), body.get("parallel", 1), body.get("stop_on_limit", False))
        elif name == "work/stop":
            w.stop()
        elif name == "work/pin":
            w.pin(body.get("item") or None)
        elif name == "work/agent":
            w.set_agent(body.get("agent"))
        elif name == "work/model":
            w.set_model(body.get("role"), body.get("model", ""), body.get("item") or None)
        elif name == "chain/stop":
            w.stop_chain(need(body, "item", "the task"))
        else:
            raise Refused("no such action", 404)
    except ValueError as e:
        raise Refused(str(e), 409)
    HUB.notify()
    return work_json()


# ── pushing changes ───────────────────────────────────────────────────────────

class Hub:
    """Who is listening on `/api/events`, and what to tell them. A change is a counter that
    goes up, with the ids of the tasks whose files changed (`None`: anything, or a write that
    does not say). The page rereads what it shows; it need not reread a task that did not
    change."""

    def __init__(self):
        self.lock = threading.Lock()
        self.clients = set()
        self.version = int(time.time() * 1000)  # a restarted server never repeats a number a page holds

    def subscribe(self, last=None):
        """A listener and the number now. A page that reconnects says the number it last heard
        (`Last-Event-ID`), and a new one the number its first reads were made at (`?since=`, see
        `Handler.events`); either is told at once if things moved on. A page that says neither is
        told nothing, but is given the number to hold."""
        q = queue.Queue()
        with self.lock:
            self.clients.add(q)
            if last is not None and last != str(self.version):
                q.put((self.version, None))
            return q, self.version

    def unsubscribe(self, q):
        with self.lock:
            self.clients.discard(q)

    def notify(self, tasks=None):
        with self.lock:
            self.version += 1
            for q in self.clients:
                q.put((self.version, tasks))


def merge_changes(a, b):
    """Two changes as one: the newer number, and the tasks of both (`None` swallows the rest)."""
    return (b[0], None if a[1] is None or b[1] is None else sorted(set(a[1]) | set(b[1])))


# A task's file is `items/W13.md`, and a branch's part of it is `items/W13/<tag>.md` (or, tagged in the name, `items/W13@tag.md`): all the same task.
# The id must be followed by nothing but the file name, so a repo that sits under a directory such as `~/items/app2/` is
# not read as the task `app2`: only the `items/` that holds the file matches.
TASK_FILE = re.compile(r"[/\\]items[/\\]([A-Za-z]+\d+)(?:@[^./\\]+)?(?:\.[^/\\]*|[/\\][^/\\]+)\Z")


def changed_tasks(before, after):
    """The task ids whose files differ between two signatures, or `None` when something else
    that a task page shows moved (a chain's progress), which no task id names."""
    old, new = dict(before), dict(after)
    tasks = set()
    for key in {k for k in old.keys() | new.keys() if old.get(k) != new.get(k)}:
        m = TASK_FILE.search(key)
        if m:
            tasks.add(m.group(1))
        elif key not in ("order", "activity"):      # the order and the work's log move the list and the work, not a task
            return None
    return sorted(tasks)


HUB = Hub()


def stamp(path):
    """A file's mtime and size. The size too, since a rewrite within one clock tick of the last
    keeps the mtime, and then only a changed size shows it."""
    st = os.stat(path)
    return (st.st_mtime_ns, st.st_size)


def roadmap_signature():
    """What the pages show, as the mtime and size of the files it is read from: the task parts,
    their archives and the order file. Stat only; nothing is read or parsed."""
    sig = []
    roots = [dfs_paths.items(), dfs_paths.state() / "archive" / "items"]
    for s in dfs_paths.worktree_states():
        roots += [s / "items", s / "archive" / "items"]
    for root in roots:
        for dirpath, _dirs, files in os.walk(root):
            for f in files:
                p = os.path.join(dirpath, f)
                try:
                    sig.append((p, stamp(p)))
                except OSError:
                    pass
    try:
        sig.append(("order", stamp(dfs_paths.order())))
    except OSError:
        pass
    # What the work did (and so who started, stopped or pinned it, from the screen or
    # the page): the activity log both write.
    try:
        sig.append(("activity", stamp(os.path.join(dfs_runs.run_root(), "activity.log"))))
    except OSError:
        pass
    # A chain's progress (`run 2 of 5`) is its meta.json; its console is not watched, it
    # changes every line. Only the run directories `runs.run_dirs` reads: one root is the
    # temp directory, and walking all of it every second was most of an idle server's work.
    for d in dfs_runs.run_paths():
        p = os.path.join(d, "meta.json")
        try:
            sig.append((p, stamp(p)))
        except OSError:
            pass
    return sorted(sig)


def watch(stop, interval=1.0):
    last = roadmap_signature()
    while not stop.wait(interval):
        now = roadmap_signature()
        if now != last:
            tasks, last = changed_tasks(last, now), now
            try:
                refresh_full()      # build before telling the pages, so what they read next is not the old state
            except Exception:
                pass
            HUB.notify(tasks)


# ── the server ────────────────────────────────────────────────────────────────

def gzippable(ctype, data):
    """Text worth compressing: a page, a stylesheet, a script, a svg or JSON, and big enough that the
    header and the work pay for themselves. Pictures are already compressed."""
    return len(data) >= 1024 and (ctype.startswith("text/") or ctype.endswith(("json", "javascript", "svg+xml")))


def accepts_gzip(header):
    """Whether an `Accept-Encoding` value takes gzip. A named coding (`gzip`, `x-gzip`) decides, whatever
    `*` says (RFC 9110); `*` speaks for it only when it is not named. `q=0` refuses."""
    named, star = None, None
    for part in header.split(","):
        name, _, params = part.partition(";")
        name = name.strip().lower()
        if name not in ("gzip", "x-gzip", "*"):
            continue
        q = re.search(r"q\s*=\s*([0-9.]+)", params)
        try:
            ok = float(q.group(1)) > 0 if q else True
        except ValueError:
            ok = False
        if name == "*":
            star = ok if star is None else star
        else:
            named = ok if named is None else named
    return named if named is not None else bool(star)


class Handler(BaseHTTPRequestHandler):
    server_version = "roadmap-web"
    KEEPALIVE = 15
    read_at = None      # the hub's number a read was begun at, sent with its answer (`handle_any`)

    def log_message(self, fmt, *args):         # the terminal belongs to the person running it
        pass

    def send(self, status, body, ctype="application/json", extra=(), validate=False):
        """Answer with `body`. `validate` is for a file that changes rarely and is large to send (an artefact, a
        picture): it gets a weak ETag (a hash of the bytes) and `no-cache`, so the browser keeps its copy but asks
        each time whether it is still current, and a repeat that matches costs a 304 with no body."""
        data = body if isinstance(body, bytes) else body.encode()
        if validate and status == 200:
            tag = 'W/"%s"' % hashlib.sha1(data).hexdigest()
            extra = [*extra, ("ETag", tag), ("Cache-Control", "no-cache")]
            seen = [t.strip() for t in self.headers.get("If-None-Match", "").split(",")]
            if tag in seen or "*" in seen:
                data, status = b"", 304
        self.send_response(status)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if "text" in ctype or "json" in ctype else ""))
        if status != 304 and gzippable(ctype, data) and accepts_gzip(self.headers.get("Accept-Encoding", "")):
            data = gzip.compress(data, 1)      # level 1: about 3 ms for the largest task, a quarter of the bytes
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Vary", "Accept-Encoding")
        if self.read_at is not None:
            self.send_header("X-Roadmap-Version", str(self.read_at))
        if status != 304:
            self.send_header("Content-Length", str(len(data)))
        if not any(k == "Cache-Control" for k, _ in extra):
            self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def json(self, status, obj, extra=()):
        self.send(status, json.dumps(obj, default=str), extra=extra)

    def artefact_api(self, method, path):
        """`/artefact-state/<page>`: the one thing a sandboxed page may reach. It answers anyone who
        asks (`Access-Control-Allow-Origin: *`, since the page's origin is opaque) and reads a plain
        text body, which needs no preflight; a write from another website is still refused."""
        cors = [("Access-Control-Allow-Origin", "*")]
        try:
            body = None
            if method != "GET":
                if self.headers.get("Origin") not in (None, "", "null") and not self.same_origin():
                    raise Refused("that request came from another site", 403)
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    raise Refused("Content-Length is not a number")
                if n > MAX_BODY:
                    raise Refused("too large", 413)
                try:
                    body = json.loads(self.rfile.read(n) or b"{}")
                except ValueError:
                    raise Refused("that is not JSON")
                if not isinstance(body, dict):
                    raise Refused("that is not JSON")
            return self.json(200, artefact_state(segment(path, "/artefact-state/", ART_NAME, "page"), body), cors)
        except (ValueError, dfs_paths.NoBranch) as e:
            return self.json(409, dict(error=str(e)), cors)
        except Refused as e:
            return self.json(e.status, dict(error=str(e)), cors)

    def artefact(self, name):
        """One file of `.dfs/artefacts`, by bare name: no path, no dotfile, a known type."""
        p = dfs_paths.artefact_file(name) if re.fullmatch(ART_NAME, name) else dfs_paths.artefacts() / name
        ctype = ART_TYPES.get(p.suffix.lower()) or FILE_TYPES.get(p.suffix.lower())
        if not re.fullmatch(ART_NAME, name) or ctype is None or not p.is_file():
            raise Refused("no such artefact", 404)
        # a browser will not draw a pdf in a sandbox, so a pdf is handed over to open in the phone's own viewer
        down = [("Content-Disposition", 'attachment; filename="%s"' % name)] if p.suffix.lower() == ".pdf" else []
        body = p.read_bytes()
        if p.suffix.lower() == ".html":
            # Pages made from the template before it went relative post to a path from the root, which an app that
            # mounts this one under a prefix does not pass on: say the same thing relative to the page (artefacts/<name>).
            body = body.replace(OLD_STATE_URL, b"'../artefact-state/' + location.pathname")
        return self.send(200, body, ctype, validate=True,
                         extra=[("Content-Security-Policy", ART_CSP)] + down)

    def same_origin(self):
        """A write names where it came from: refused when that is another site."""
        origin = self.headers.get("Origin")
        if not origin:
            return True
        return urlparse(origin).netloc == self.headers.get("Host", "")

    def events(self):
        """Server-sent events: `change` whenever the roadmap does (with the tasks that changed),
        and a comment every few seconds so a proxy or a sleeping phone notices a dead connection."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        # A reconnect says the last number it heard. A new page says the number its first reads were made at (it
        # connects when they have landed), so a change made between those reads and this connection is told too.
        since = parse_qs(urlparse(self.path).query).get("since", [None])[0]
        q, version = HUB.subscribe(self.headers.get("Last-Event-ID") or (since if since and since.isascii() and since.isdigit() else None))
        try:
            # The number the page starts from, with no event: the browser keeps it as its last id, so a page that has
            # heard no change still says where it was when it reconnects, and is told what it missed.
            self.wfile.write(b"retry: 2000\nid: %d\n\n" % version)
            self.wfile.flush()
            while True:
                try:
                    v = q.get(timeout=self.KEEPALIVE)
                    # Coalesce a burst (a chain writing a task three times) into one.
                    while True:
                        try:
                            v = merge_changes(v, q.get_nowait())
                        except queue.Empty:
                            break
                    self.wfile.write(("id: %d\nevent: change\ndata: %s\n\n" % (v[0], json.dumps(dict(v=v[0], tasks=v[1])))).encode())
                except queue.Empty:
                    self.wfile.write(b": keepalive\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            HUB.unsubscribe(q)

    def host_ok(self):
        """Bound to loopback, only a loopback NAME is a request meant for this server: a
        page on another site can point its own name at 127.0.0.1 and talk to it as itself
        (DNS rebinding), and the `Host` it sends is its own."""
        if not self.server.loopback:
            return True
        host = self.headers.get("Host", "")
        name = host[1:host.index("]")] if host.startswith("[") and "]" in host else host.rsplit(":", 1)[0] if host.count(":") == 1 else host
        return name in LOOPBACK or name.lower() in ALLOW_HOSTS

    def handle_any(self, method):
        url = urlparse(self.path)
        self.read_at = None      # a connection can carry many requests
        try:
            if not self.host_ok():
                raise Refused("this server answers to its own address only", 421)
            if url.path.startswith("/artefact-state/"):
                return self.artefact_api(method, url.path)
            if method == "GET":
                # The number a read is made at, taken before it is built. A change is announced once its file is
                # written, so a read has every change announced up to this number; the page asks after the rest.
                self.read_at = HUB.version if url.path.startswith("/api/") and url.path != "/api/events" else None
                return self.get(url.path)
            if not self.same_origin():
                raise Refused("that request came from another site", 403)
            if "application/json" not in self.headers.get("Content-Type", ""):
                raise Refused("JSON only", 415)
            n = int(self.headers.get("Content-Length") or 0)
            if n > (IMAGE_BODY if url.path in ("/api/background-image", "/api/icon", "/api/attach") else MAX_BODY):
                raise Refused("too large", 413)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                raise Refused("that is not JSON")
            if not isinstance(body, dict) or not url.path.startswith("/api/"):
                raise Refused("not found", 404)
            name = url.path[len("/api/"):]
            if name == "title":
                return self.json(200, set_title(body))
            if name == "theme":
                return self.json(200, set_theme(body))
            if name == "background":
                return self.json(200, set_background(body))
            if name == "background-image":
                return self.json(200, set_background_image(body))
            if name == "icon":
                return self.json(200, set_icon(body))
            if name == "attach":
                return self.json(200, attach(body))
            if name == "new":
                return self.json(200, new_task(body))
            if name == "order":
                return self.json(200, reorder(body))
            if name == "run/message":
                return self.json(200, run_message(body))
            if name.startswith("chat/"):
                return self.json(200, chat_act(name, body))
            if name.startswith("login/"):
                return self.json(200, login_act(name, body))
            if name.startswith(("work/", "chain/")):
                return self.json(200, work_act(name, body))
            return self.json(200, act(name, body))
        except Refused as e:
            return self.json(e.status, dict(error=str(e)))
        except (OSError, FileNotFoundError, dfs_paths.NoBranch) as e:
            return self.json(500, dict(error=str(e)))
        except Exception as e:
            # Whatever else goes wrong is still answered, in JSON: a request left to die closes the socket with
            # no reply, which a proxy in front shows as 502 and the page as "error 502".
            import traceback    # only here: it costs the start-up 50 ms (it pulls in `inspect`)
            traceback.print_exc()
            return self.json(500, dict(error="the server failed: %s: %s" % (type(e).__name__, e)))

    def flag(self, name):
        """Whether the request's query has `?<name>=1`."""
        return parse_qs(urlparse(self.path).query).get(name, [""])[0] == "1"

    def get(self, path):
        if path in ("/", "/index.html"):
            return self.send(200, index_html(), "text/html")
        if path == "/api/events":
            return self.events()
        if path == "/api/work":
            return self.json(200, work_json())
        if path == "/api/chats":
            return self.json(200, chat_act("chats"))
        if path.startswith("/api/chat/"):
            return self.json(200, chat_act("chat", scope=segment(path, "/api/chat/", dfs_chat.SCOPE.pattern, "chat")))
        if path == "/api/login":
            return self.json(200, login_state())
        if path == "/api/state":
            return self.json(200, state_json())
        if path == "/api/archived":
            return self.json(200, archived_json())
        if path == "/api/assumptions":
            return self.json(200, assumptions_json())
        if path.startswith("/api/task/"):
            return self.json(200, task_json(segment(path, "/api/task/", dfs_tree.TASK_RE, "task"),
                                            include_archived=self.flag("archived")))
        if path.startswith("/api/run/"):
            query = parse_qs(urlparse(self.path).query)
            from_, session = query.get("from", [""])[0], query.get("session", [None])[0]
            if session is not None and not re.fullmatch(SESSION_NAME, session):
                raise Refused("no such session in that run", 404)
            return self.json(200, run_log(segment(path, "/api/run/", RUN_NAME, "run"), int(from_) if from_.isdigit() else None, session))
        if path == "/background-image":
            mode = parse_qs(urlparse(self.path).query).get("mode", [""])[0]
            image = dfs_paths.read_background_image(mode if mode in dfs_paths.MODES else "")
            if image is None:
                raise Refused("no background image", 404)
            return self.send(200, image[0], image[1], validate=True)
        if path.startswith("/artefacts/"):
            return self.artefact(segment(path, "/artefacts/", ART_NAME, "artefact"))
        custom = dfs_paths.read_icon()
        if custom and path in ICON_PATHS:
            return self.send(200, custom[0], custom[1], validate=True)
        if path in STATIC:
            return self.send(200, (HERE / "web" / (path[1:] + (".html" if path == "/design" else ""))).read_bytes(), STATIC[path])
        if path == "/manifest.json":
            custom = dfs_paths.read_icon()
            # the picture fills its square, so it is offered as maskable too: without that Android sets it on a white
            # backing inside its bubble, which shows as a white ring
            icons = [dict(src="icon" + icon_query(), sizes=z + "x" + z, type=custom[1], **kw)
                     for z, kw in (("192", {}), ("512", {}), ("1024", {}), ("512", dict(purpose="maskable")),
                                   ("1024", dict(purpose="maskable")))] if custom else [
                     dict(src="icon-192.png", sizes="192x192", type="image/png"),
                     dict(src="icon-512.png", sizes="512x512", type="image/png"),
                     dict(src="icon-1024.png", sizes="1024x1024", type="image/png"),
                     dict(src="icon-maskable-512.png", sizes="512x512", type="image/png",
                          purpose="maskable"),
                     dict(src="icon-maskable-1024.png", sizes="1024x1024", type="image/png",
                          purpose="maskable")]
            return self.json(200, dict(name=project_title(), short_name=project_title()[:12], id=".", start_url=".",
                                       scope=".", display="standalone", orientation="portrait",
                                       background_color="#f5f4ef", theme_color=dfs_paths.project_colour(),
                                       icons=icons))
        raise Refused("not found", 404)

    def do_GET(self):
        try:
            self.handle_any("GET")
        except (BrokenPipeError, ConnectionResetError):
            pass            # the page went away (navigated, closed): nobody to tell

    def do_POST(self):
        # The page reads again at once after a write of its own, and must see it: the held build is out of date
        # from here, and a read made while the write is handled (the work's answer) waits for a fresh one.
        _WRITING.on = True
        try:
            self.handle_any("POST")
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            _WRITING.on = False
            if not urlparse(self.path).path.startswith("/api/chat/"):      # a chat message moves no file the list shows
                _FULL.update(sig=None, gen=_FULL["gen"] + 1)


LOOPBACK = ("127.0.0.1", "localhost", "::1")
ALLOW_HOSTS = set()      # names besides loopback a loopback-bound server answers to: a TLS proxy's


def default_host():
    """This machine only, unless DFS_WEB_HOST says otherwise: there is no login."""
    return os.environ.get("DFS_WEB_HOST") or "127.0.0.1"


class Server(ThreadingHTTPServer):
    daemon_threads = True          # an open event stream must not hold the process up

    @property
    def loopback(self):
        return self.server_address[0] in LOOPBACK


def make_server(host, port):
    return Server((host, port), Handler)


def lan_address():
    """The address a phone would use: the one this machine's default route leaves by."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))            # nothing is sent; this only picks a route
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


HTTPS_ROUTES = """\
The page on a phone: Chrome on Android offers Install only over https (or on localhost).

  # a TLS proxy on the tailnet: the server stays on loopback, the proxy forwards its own name
  python3 scripts/web.py --allow-host <machine>.<tailnet>.ts.net
  tailscale serve --bg <port>   # the port --port gives (DFS_WEB_PORT, 8765 if unset)

  # or serve https yourself, with a certificate the phone trusts (mkcert, a real domain)
  python3 scripts/web.py --host 0.0.0.0 --cert cert.pem --key key.pem

A self-signed certificate the phone does not trust will not do: Chrome refuses to install
from it. --allow-host can be given more than once, or as DFS_WEB_ALLOW_HOST, comma-separated;
the page the terminal screen serves takes it only as DFS_WEB_ALLOW_HOST.
"""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=HTTPS_ROUTES)
    ap.add_argument("--host", default=default_host(),
                    help="127.0.0.1 (this machine only, the default) or 0.0.0.0 (the network: "
                         "no login, and the work and the chat start agents, and the page can sign "
                         "this machine's claude in to another account)")
    ap.add_argument("--port", type=int, default=int(os.environ.get("DFS_WEB_PORT", 8765)))
    ap.add_argument("--no-work", "--no-walk", dest="no_work", action="store_true",
                    help="no work controls: the page can read and write the roadmap but "
                         "cannot start an agent or sign claude in to another account (the chat is "
                         "off too); --no-walk is the old name, kept as an alias")
    ap.add_argument("--allow-host", action="append", default=[], metavar="NAME",
                    help="a hostname a TLS proxy in front of this loopback server forwards "
                         "(e.g. the ts.net name `tailscale serve` gives); repeatable, or "
                         "DFS_WEB_ALLOW_HOST, comma-separated")
    ap.add_argument("--cert", help="a TLS certificate (PEM): serve https, which an installed "
                                   "app needs on any address but localhost")
    ap.add_argument("--key", help="the certificate's private key (PEM)")
    args = ap.parse_args(argv)
    if bool(args.cert) != bool(args.key):
        raise SystemExit("web: --cert and --key go together")
    if not dfs_paths.has_roadmap():
        raise SystemExit("web: " + dfs_paths.missing_message())
    # the screen that comes back after a reboot closes what the reboot killed (tui.UI does the same)
    _the_worker().close_lost_runs()
    handle = serve(args.host, args.port, work_enabled=not args.no_work,
                   cert=args.cert, key=args.key, allow_hosts=args.allow_host)
    print("roadmap web: " + handle.url)
    if not handle.public:
        print("  this machine only; --host 0.0.0.0 opens it to the network")
    if handle.url.startswith("http:") and handle.public:
        print("  to install it as an app, a browser wants https (or localhost): --cert/--key, "
              "or see web.py --help")
    if handle.public:
        print("  no login: anyone on this network can answer, correct and accept"
              + (", and start agents (the work, the chat), which run with their permission "
                 "prompts off, or sign claude in to another account. --no-work removes that; --host 127.0.0.1 keeps it to "
                 "this machine."
                 if WORK["enabled"] else ". --host 127.0.0.1 keeps it to this machine."))
    try:
        while handle.thread.is_alive():
            handle.thread.join(1)
    except KeyboardInterrupt:
        pass
    handle.stop()
    return 0


class Handle:
    """A running server: where it is, whether the network can reach it, and how to stop it."""

    def __init__(self, server, thread, stop, url, public):
        self.server, self.thread, self._stop, self.url, self.public = server, thread, stop, url, public

    def notify(self):
        """Tell the pages to read again: for a change they cannot see in the files, as when
        the terminal screen whose work they read has caught up with them."""
        HUB.notify()

    def stop(self):
        self._stop.set()
        self.server.shutdown()
        self.server.server_close()


def serve(host, port, worker=None, work_enabled=True, tries=1, cert=None, key=None, allow_hosts=()):
    """Start the page's server on threads of this process and return its `Handle`.

    `worker` is the work the page controls: none, and it makes its own (`worker.Worker`);
    the terminal screen passes its own, so the page and the screen share ONE work.
    `tries` > 1 takes the next free port when `port` is in use (one screen per project).
    `allow_hosts` adds to DFS_WEB_ALLOW_HOST (comma-separated), which the terminal screen's page
    takes by that alone."""
    WORK["enabled"] = work_enabled
    ALLOW_HOSTS.clear()
    names = list(allow_hosts) + os.environ.get("DFS_WEB_ALLOW_HOST", "").split(",")
    ALLOW_HOSTS.update(n.strip().lower() for n in names if n.strip())
    if worker is not None:
        WORK["worker"] = worker
    server, last = None, None
    for p in range(port, port + max(1, tries)) if port else [0]:
        try:
            server = make_server(host, p)
            break
        except OSError as e:
            last = e
    if server is None:
        raise last
    if cert:
        import ssl
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
    stop = threading.Event()
    threading.Thread(target=watch, args=(stop,), daemon=True).start()
    threading.Thread(target=_refresh_behind, daemon=True).start()      # the first page load finds a build held
    if work_enabled:
        threading.Thread(target=_chats_behind, daemon=True).start()     # and the first visit to Chats finds every chat read
        threading.Thread(target=_the_worker().loop, args=(stop,), daemon=True).start()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    shown = lan_address() if host in ("0.0.0.0", "::") else host
    url = "%s://%s:%d/" % ("https" if cert else "http", shown, server.server_address[1])
    return Handle(server, thread, stop, url, host not in ("127.0.0.1", "localhost", "::1"))


if __name__ == "__main__":
    sys.exit(main())
