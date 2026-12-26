#!/usr/bin/env python3
"""What the roadmap SAYS, derived in one place.

Each task's status, the work over the task tree, the §0 counts, and the briefings a
session is handed are all facts about `.dfs/items/<task>.md` (one decision tree per
task, parsed only by `tree.py`) and `.dfs/order.md` (the order tasks are worked
in). Two readers of them must not be two answers: `run.sh` reads its stop
conditions through `--sh`, `tui.py` the whole picture through `--json`, and a
session its state through `--brief`.

Usage:
    python3 <scripts>/state.py --sh <task>          # for eval
    python3 <scripts>/state.py --json               # for the TUI
    python3 <scripts>/state.py --brief <task>       # a work session
    python3 <scripts>/state.py --critic-brief <task> # a critic session
    python3 <scripts>/state.py --review-brief <task> # an implementation review
    python3 <scripts>/state.py --fingerprint [--outside-dfs]
    python3 <scripts>/state.py --foreign-dirt <task>
    python3 <scripts>/state.py --verdicts <task> <critic|review>
"""
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import order as dfs_order            # noqa: E402  (needs this file's own dir on the path)
import paths as dfs_paths           # noqa: E402  (the same)
import tree as dfs_tree            # noqa: E402  (the same)

# A task file is re-read whole by every session on the task, so its size is the
# per-session tax this budget watches. ⚠️ ONE PLACE, because `check.py` refuses
# growth past it and `brief` warns the session that could prune — two numbers would
# let the check and the warning disagree about the same file.
HANDOFF_BUDGET = 10_000
# The budget counts the digest a session reads (`dfs_tree.digest`), not the file, so a file
# may hold the history of a long task. This ceiling is the file's own, for the editor that
# opens it: about four times what the digest of a file of the longest tasks weighs.
FILE_CEILING = 40_000


def read_roadmap() -> str:
    p = dfs_paths.law()
    return p.read_text() if p.exists() else ""


def task_ids():
    return dfs_tree.task_ids()


def items():
    """Every task, in the author's tree order (`order.md`), with depth and segment.

    ⚠️ The list comes back in the tree's DEPTH-FIRST PREORDER, which is the file's
    own order, so nothing here traverses anything. A task nobody has placed yet is a
    root at the end, in the LAST segment — held by every fence, because that is
    where the file says it is. `stop` is whether the fence that opened the item's
    segment is a stop break (`--- stop`), folded over a gap the way the fences are.
    """
    found = {}
    for task in task_ids():
        t = dfs_tree.load(task)
        found[task] = t["name"] or (t["goal"].splitlines()[0] if t["goal"] else "")
    placed = dfs_order.nodes_of(dfs_order.read_text())
    out, seen, seg, stop, filled = [], set(), 0, False, True
    for name, depth in placed:
        if dfs_order.is_break(name):
            # A segment left empty (its items closed and deleted) passes its stop on.
            seg, stop = seg + 1, dfs_order.is_stop(name) or (stop and not filled)
            filled = False
            continue
        if name in found:
            out.append(dict(id=name, goal=found[name], depth=depth, segment=seg, stop=stop))
            seen.add(name)
            filled = True
    after = {}                       # base task -> tagged tasks already put beside it
    for name in sorted(found, key=dfs_order.sort_key("")):
        if name in seen:
            continue
        base = name.partition("@")[0]
        at = next((i for i, it in enumerate(out) if it["id"] == base), None) if "@" in name else None
        if at is None:
            out.append(dict(id=name, goal=found[name], depth=0, segment=seg, stop=stop))
            continue
        # A task begun on a branch (`W1@fx`) that nobody placed sits beside its base
        # task: after the base's subtree, at its depth and in its segment, so it
        # is neither behind every fence nor after every task the author did place.
        b = out[at]
        end = at + 1
        while end < len(out) and out[end]["depth"] > b["depth"]:
            end += 1
        end += after.get(base, 0)    # past the tags of this base put there already
        after[base] = after.get(base, 0) + 1
        out.insert(end, dict(id=name, goal=found[name], depth=b["depth"],
                             segment=b["segment"], stop=b["stop"]))
    return out


def progress(t):
    """What a session can have moved in a task file: nodes, their fields, evidence,
    and the agent's own log entries. The runner's session/end lines do not count."""
    n = 0
    for nd in t["nodes"]:
        n += 1 + len(nd["evidence"]) + len(nd["fields"])
    n += sum(1 for e in t["log"] if e["kind"] in ("raise", "critic", "backtrack"))
    return n


def content(t):
    """What a task tree SAYS, as a set of short hashes: every node, every field value,
    every evidence line, and the agent's own log entries (the kinds `progress` counts).

    ⚠️ The work asks whether a chain MOVED a tree, and a count cannot answer that.
    `dfs_check` refuses a commit that grows a task file past its budget and tells the
    session to move settled history to `.dfs/archive/`, so a session that does good
    work AND obeys that shrinks `progress`. Measured 2026-09-27 on W13: two nodes
    determined, one opened and nine evidence lines added, while the determined
    nodes' Plans and Hypotheses went to the archive; `progress` fell 148 -> 143 and
    the work stopped, blaming the item. A move only REMOVES elements from this set,
    so "something is here that was not" is true of the work and false of the tidy."""
    out = set()

    def put(*parts):
        out.add(hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:16])
    for nd in t["nodes"]:
        put("node", nd["id"])
        for k, v in nd["fields"].items():
            put("field", nd["id"], k, v)
        for ev in nd["evidence"]:
            put("evidence", nd["id"], ev)
    for e in t["log"]:
        if e["kind"] in ("raise", "critic", "backtrack"):
            put("log", e["ts"], e["kind"])
    return out


def _at_head(path: Path) -> str:
    """HEAD's copy of a file under the roadmap's `.dfs`, "" when HEAD has none."""
    state = dfs_paths.state()
    r = subprocess.run(["git", "show", f"HEAD:./{path.relative_to(state)}"], cwd=state,
                       capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else ""


def state_for(task: str):
    """The runner's stop facts and the screen's row, for one task."""
    t = dfs_tree.load(task)
    status, why = dfs_tree.status_of(t)
    fr = dfs_tree.frontier(t)
    since_author = dfs_tree.sessions_since_author(t)
    since_critic = dfs_tree.sessions_since_critic(t)
    raises = dfs_tree.open_raises(t)
    corr = [c for c in dfs_tree.corrections(t) if not c["done"]]
    return dict(
        item=task, status=status, why=why,
        # Node commits HEAD has and the default branch on origin (as last fetched) lacks; 0 when none
        # or when there is no such branch to say.
        ahead=((dfs_tree.unpushed() or (set(), {}))[1]).get(task, 0),
        base=dfs_tree.default_ref(ttl=5.0) or "",
        # Edits to the task's files that are not committed: on no branch, so not on origin.
        # "edits", "log" (log entries beyond the runner's own lines) or "" for neither.
        uncommitted=dfs_tree.uncommitted().get(task, ""),
        sessions=since_author, since_critic=since_critic,
        critic_due=int(since_critic >= dfs_tree.CRITIC_EVERY),
        review_due=int(dfs_tree.review_due(t) and status == "open"
                       and not dfs_tree.open_raises(t)),
        review_rounds=dfs_tree.review_rounds_unsettled(t),
        # Marked a draft: the work never picks it, but a pin or a run by hand works it.
        draft=int(dfs_tree.is_draft(t)),
        # The author required a UI/UX review: the final review's step 7 says to apply it in full.
        ux=int(dfs_tree.is_ux(t)),
        # GitHub mode: the pull request's url once opened ("" before), and whether the
        # Open PR mark applies now (a finished task held for it).
        pr=dfs_tree.pr_url(t), pr_ready=int(dfs_tree.pr_ready(t)),
        # Done, but the item's branch is not merged yet (its worktree is still held): the app
        # says "unmerged" where it would say "done". `status` stays `done` for the runner.
        unmerged=int(dfs_tree.unmerged(t)),
        # No node yet: the work session's job is to lay the tree out, not to build.
        plan=int(not t["nodes"]),
        open_raises=[r["ts"] for r in raises],
        corrections=[c["node"] for c in corr],
        frontier=[nd["id"] for nd in fr],
        accepted=dfs_tree.accepted(t),
        # Done, reviewed and on origin: the list offers to archive it.
        archivable=int(not dfs_tree.archive_blocker(task)),
        progress=progress(t),
        # The screen's `next`: what is workable now, in order.
        next=["%s · %s" % (nd["id"], nd["title"]) for nd in fr],
        outline=dfs_tree.outline(t),
        # The author's pass over this row has something to show them: an open raise,
        # or a finished tree nobody has accepted since it last changed, or an accepted one
        # whose branch a killed chain left unmerged (the second accept).
        standing=(["tree"] if dfs_tree.acceptable(t) else []),
        # The nodes the author should read before accepting: those that state a
        # Hypothesis (or, in an old tree, an Ask). What `rev` counts, beside the raises.
        assumptions=([] if dfs_tree.accepted(t) else dfs_tree.assumed(t)),
    )


def work(items):
    """Fill in each item's `parent`, and what BLOCKS it, over the preorder.

    ⚠️ **A RAISE blocks the whole SUBTREE, not one item.** A child is work that only
    makes sense under its parent, so a question the parent cannot answer is one the
    child cannot either — and that is the whole of the depth-first move this tool is
    named for: a work that meets a blocked node steps sideways onto the next branch
    instead of stopping. `blocked_by` names the ANCESTOR that did it, so a screen can
    say which question to answer rather than only that something is wrong.

    `blocked` (the item's own open RAISE) stays a fact about the item; `blocked_by` is
    a fact about where it sits. Conflating them would make "answer this" and "answer
    something above this" the same instruction.

    ⚠️ **A BREAK holds everything after it until everything before it is DONE**, and
    that is a THIRD question, so it gets a third field: `waiting_on` names the first
    unfinished item on the far side of the fence. Not-done covers blocked as well as
    open — a fence the author drew across the whole forest is not satisfied by a
    branch that merely has nobody asking a question about it. Nesting could not say
    this: it is a claim about every branch above at once, and re-parenting the roadmap
    into one spine to fake it would make every RAISE stall the whole tree, which is
    the exact stall the depth-first move exists to avoid.

    `reachable` is the AND of all three, and stays the only position fact `next_item` reads.

    ⚠️ **A DRAFT holds no fence.** It is a task the author has not released to the
    work, so a fence that waited on it would hold everything after it for work nobody
    has asked for yet. It does not hold its subtree either: only a raise does that.

    ⚠️ All three are facts about the POSITION, not about how the item is getting on:
    a `done` item behind a fence still carries the fence's `waiting_on`, because the
    fence is a fact about the segment and the item is where it is. What to SAY about
    a given row is the screen's decision and it makes it there — neither marker ever
    replaces anything but `open`, since "waiting on W2" about a finished item is
    false, and a fence would otherwise have said it about whole segments at a time.
    """
    stack = []                       # (depth, id) of blocking ancestors
    lineage = {}                     # depth -> the id currently open at it
    seg, gate, pending = 0, None, None
    for it in items:
        # A fence: everything in every earlier segment has to be DONE, so whatever
        # this segment leaves unfinished becomes the gate for the next one. `gate`
        # keeps the FIRST such item rather than the nearest — that is the one a work
        # would pick up next, so it is the one worth naming on a held row.
        if it.get("segment", 0) != seg:
            gate, pending, seg = gate or pending, None, it["segment"]
        while stack and stack[-1][0] >= it["depth"]:
            stack.pop()
        it["parent"] = lineage.get(it["depth"] - 1)
        lineage[it["depth"]] = it["id"]
        it["blocked_by"] = stack[-1][1] if stack else None
        it["waiting_on"] = gate
        it["reachable"] = not stack and gate is None
        if it["status"] == "blocked" or unmerged(it):
            stack.append((it["depth"], it["id"]))
        if it["status"] != "done" and not it.get("draft") and pending is None:
            pending = it["id"]
    return items


def unmerged(it):
    """Whether `it` is finished but not yet in the default branch, GitHub mode's hold: it
    waits for its pull request (`pr_ready`) or has it open (`pr`). A child cut now would
    start from a default branch without its code, so the subtree waits for the merge."""
    return it.get("status") == "done" and bool(it.get("pr") or it.get("pr_ready"))


def next_item(items):
    """What the ORDER says to work: the first item in preorder that is open and whose
    branch nothing is holding. None means every branch is blocked or finished — which
    is a fact worth having, not an error. A draft is never the order's answer: the
    author takes it with the work's pin (`n`) or runs it by hand.

    It is the order's answer alone, which is not quite the work's: a work continues
    the item its last run was on before it reads the order at all (`continue_last`)."""
    return next((it["id"] for it in items
                 if it["reachable"] and it["status"] == "open" and not it.get("draft")), None)


def held_by_parent(by, it, busy=()):
    """Whether `it` waits for an ancestor in `by` (id -> row): one that is open and not a
    draft, or one in `busy`, a chain still on it (see `next_items`)."""
    up = by.get(it.get("parent"))
    while up is not None:
        if up["id"] in busy or unmerged(up) or (up["status"] == "open" and not up.get("draft")):
            return True
        up = by.get(up.get("parent"))
    return False


def next_items(worked, n, busy=(), first=None):
    """Up to `n` tasks for a work running chains side by side, in the order it takes them:
    `first` (a task id or a list of them: the work's pin, the tasks its chains left on a
    cap, its continuation `continue_last`) and then the order's answers, skipping every
    task in `busy` (one a chain is already on).

    ⚠️ **A CHILD WAITS FOR ITS PARENT.** One chain at a time never works a child before
    its parent is done: it keeps on the parent while it can (`continue_last`), and a
    parent's raise holds the child too. Several at once would take the child beside its
    unfinished parent, so a task under an open ancestor is passed over here; a draft
    ancestor holds nothing, as it holds no fence. ⚠️ A parent in `busy` holds its subtree
    even when it is done: its status turns `done` at the review's `ok`, but its chain is
    still merging it, and a child cut before that merge lands starts from a default
    branch without the parent's work (and runs beside an open parent should the merge
    fail and reopen it). Separate branches share nothing and are what runs together.
    With `n` 1, nothing busy and no `first` this is `[next_item]`."""
    by = {i["id"]: i for i in worked}

    def held(it):
        return held_by_parent(by, it, busy)

    lead = [first] if isinstance(first, str) else list(first or ())
    out = []
    for f in lead:
        if f is not None and f not in busy and f not in out:
            out.append(f)
    for it in worked:
        if len(out) >= n:
            break
        if (it["reachable"] and it["status"] == "open" and not it.get("draft")
                and it["id"] not in busy and it["id"] not in out and not held(it)):
            out.append(it["id"])
    return out[:n]


def metrics(trees):
    """The counts the system is judged by, over every task. On the screen, not in a
    script somebody remembers to run."""
    m = dict(tasks=len(trees), nodes=0, confirmed=0, refuted=0, pruned=0, open=0,
             raises=0, open_raises=0, answers=0, corrections=0, backtracks=0, critic_ok=0,
             critic_issues=0, review_ok=0, review_issues=0, parked=0,
             work_sessions=0, critic_sessions=0, review_sessions=0, entries=0, chars=0)
    for t in trees:
        status, pruned = dfs_tree.effective(t)
        m["nodes"] += len(t["nodes"])
        m["pruned"] += len(pruned)
        for nd in t["nodes"]:
            if nd["id"] not in pruned:
                m[status[nd["id"]]] = m.get(status[nd["id"]], 0) + 1
        for e in t["log"]:
            k, a = e["kind"], e["args"]
            if k == "raise":
                m["raises"] += 1
            elif k == "answer":
                m["answers"] += 1
            elif k == "correct":
                m["corrections"] += 1
            elif k == "backtrack":
                m["backtracks"] += 1
            elif k in ("critic", "review"):
                m["%s_%s" % (k, "issues" if a[:1] == ["issues"] else "ok")] += 1
            elif k == "session":
                m["%s_sessions" % (a[0] if a[:1] in (["critic"], ["review"]) else "work")] += 1
        m["open_raises"] += len(dfs_tree.open_raises(t))
        m["entries"] += progress(t)
        # What a session reads by default: the parts. The log file is opened only by name, so
        # it is not counted in `chars` and `tokens`.
        m["chars"] += sum(len(p.read_text()) for p in dfs_tree.part_files(t["task"]))
    m["chars"] += len(read_roadmap())
    m["tokens"] = m["chars"] // 4
    # Retained names the screen already shows.
    m["open_proposals"] = 0
    return m


def full():
    # Every reader below loads each task, some of them more than once: one parse each.
    with dfs_tree.read_scope():
        return _full()


def _full():
    its = items()
    trees = [dfs_tree.load(i["id"]) for i in its]
    raises, entries = [], []
    for t in trees:
        for r in dfs_tree.open_raises(t):
            raises.append(dict(id=r["ts"], item=t["task"],
                               node=r["args"][0] if r["args"] else "",
                               body=r["body"]))
        for e in t["log"]:
            entries.append(dict(id=e["ts"], type=e["kind"].upper(), target=t["task"],
                                disp=" · ".join(e["args"]), body=e["body"]))
        for nd in t["nodes"]:
            entries.append(dict(id=nd["id"], type="NODE", target=t["task"],
                                disp=nd["status"], body="\n".join(nd["raw"][1:])))
    worked = work([dict(i, **state_for(i["id"])) for i in its])
    return dict(items=worked, next_item=continue_last(worked), open_raises=raises,
                open_proposals=[], entries=entries, metrics=metrics(trees),
                contents={t["task"]: sorted(content(t)) for t in trees})


def continue_last(worked):
    """What the runner works on NEXT: the item the last run was on, while that item can
    still be worked, and otherwise `next_item`.

    ⚠️ **A work finishes what it started.** `next_item` reads the order and nothing
    else, so the moment something EARLIER in it becomes workable — a raise answered,
    a done item reopened, an item moved up — the work would leave a half-built tree
    where it stood and begin somewhere else. The item that had the last session is
    the one with an open node, evidence half-gathered, and (after a `cap` or a usage
    limit) work nobody has seen the end of; so it goes first, and the order decides
    where the work goes after it rather than whether it may abandon where it is.

    ⚠️ This SUBSUMES the uncommitted-work resume it grew out of, rather than sitting
    beside it: uncommitted work outside `.dfs/` belongs to whichever task had the
    last session (`foreign_dirt`), so naming that task here is the same answer on a
    dirty tree as on a clean one — one rule, and no second reason for the work to
    name an item.

    When the last run's item CANNOT be worked — finished, blocked by its own raise,
    or held by the tree (an ancestor's raise, a fence) — or is a DRAFT, the order's
    answer stands: a draft the author pinned had its one chain, and the work does not
    take it up again on its own.
    On a dirty tree the item the order names then starts by committing or stashing
    that half-done work (`foreign_dirt`), so the work goes on rather than waiting.
    """
    owner, _ = latest_session()
    row = next((i for i in worked if i["id"] == owner), None)
    if row and row["status"] == "open" and row["reachable"] and not row.get("draft"):
        return owner
    return next_item(worked)


# ── the working tree ────────────────────────────────────────────────────────────

def _git(*args):
    return subprocess.run(["git", *args], capture_output=True,
                          cwd=dfs_paths.work_root()).stdout


def dirty_paths(outside_dfs=True):
    """Changed and untracked paths, `.dfs/` left out: the author's passes and the
    runner write there, and a node's commit takes those along with the code."""
    out = _git("status", "--porcelain", "--untracked-files=all").decode(errors="replace")
    paths = []
    for line in out.splitlines():
        p = line[3:].split(" -> ")[-1].strip().strip('"')
        if outside_dfs and (p == dfs_paths.STATE_DIR_NAME
                            or p.startswith(dfs_paths.STATE_DIR_NAME + "/")):
            continue
        paths.append(p)
    return paths


def fingerprint(outside_dfs=False, exclude_runs=True):
    """A hash of HEAD and everything uncommitted. Equal before and after a session
    means the session changed nothing — the runner's `idle` stop, asked of the repo
    rather than of any one file."""
    h = hashlib.sha256()
    root = dfs_paths.work_root()
    if subprocess.run(["git", "rev-parse", "--git-dir"], capture_output=True,
                      cwd=root).returncode != 0:
        # Not a repository: every file, `.dfs/runs` and (with outside_dfs) `.dfs` left out.
        for f in sorted(root.rglob("*")):
            rel = f.relative_to(root).as_posix()
            if not f.is_file() or rel.startswith(dfs_paths.STATE_DIR_NAME + "/runs/") or (
                    outside_dfs and rel.startswith(dfs_paths.STATE_DIR_NAME + "/")):
                continue
            h.update(rel.encode())
            h.update(f.read_bytes())
        return h.hexdigest()
    h.update(_git("rev-parse", "HEAD"))
    spec = ["--", "."]
    if outside_dfs:
        spec.append(":(exclude)%s" % dfs_paths.STATE_DIR_NAME)
    elif exclude_runs:
        spec.append(":(exclude)%s/runs" % dfs_paths.STATE_DIR_NAME)
    h.update(_git("diff", "HEAD", "--binary", *spec))
    for p in sorted(_git("ls-files", "--others", "--exclude-standard", *spec)
                    .decode(errors="replace").splitlines()):
        h.update(p.encode())
        try:
            h.update((dfs_paths.work_root() / p).read_bytes())
        except OSError:
            pass
    if not outside_dfs and dfs_paths.ignored():
        # ⚠️ A gitignored `.dfs` is invisible to both git calls above, so a session
        # that wrote only its task file (evidence so far, a raise) would read as idle.
        # Read from disk instead, `runs/` still left out: the runner writes there.
        # An item worktree links the main checkout's ignored files in, so links are followed;
        # `worktrees/` is other checkouts' code, not planning.
        state = dfs_paths.state()
        found = []
        for d, dirs, files in os.walk(state, followlinks=True) if state.is_dir() else []:
            dirs[:] = [x for x in dirs if Path(d, x) != dfs_paths.worktrees()]
            found += [Path(d, x) for x in files]
        for f in sorted(found):
            r = f.relative_to(state).as_posix()
            if exclude_runs and r.startswith("runs/"):
                continue
            h.update(("%s/%s" % (dfs_paths.STATE_DIR_NAME, r)).encode())
            try:
                h.update(f.read_bytes())
            except OSError:
                pass
    return h.hexdigest()


def latest_session(skip=()):
    """(task, entry) of the most recent session over every task but `skip`, or (None, None)."""
    best = (None, None)
    for task in task_ids():
        if task in skip:
            continue
        s = dfs_tree.last_session(dfs_tree.load(task))
        if s and (best[1] is None or s["ts"] > best[1]["ts"]):
            best = (task, s)
    return best


def foreign_dirt(task):
    """(paths, owner): the uncommitted paths outside `.dfs/` that are NOT `task`'s
    own unfinished node, and whose they are. In a checkout that tasks take turns in,
    uncommitted work belongs to whichever task had the last session — and to nobody's
    node when that was another task, or when no session has run at all (the dirt is the
    author's). Empty when the tree is clean or the dirt is this task's.

    ⚠️ IN `task`'S OWN WORKTREE only its own chain works, so only its own sessions say
    whose the dirt is. Parallel runs work on other tasks' chains at the same time, and with a
    gitignored roadmap every worktree reads the same `items`, so their sessions were seen
    there too: the dirt of a chain's own capped session was briefed as "NOT this task's:
    the last session was" another's. Likewise in the checkout itself, the tasks that have
    a worktree are worked there, so their sessions never touch this tree and are left out:
    off `main` an in-place task's own capped session ran beside a worktree chain, and the
    dirt was briefed as the worktree task's.

    ⚠️ A chain STARTS over foreign dirt rather than refusing: its first session
    commits or stashes it before touching its node (`brief`), and the runner makes
    that first session a work session (`run.sh`), since a critic or reviewer may
    not change code, and once one of those had run on this task the dirt would read
    as this task's own."""
    dirty = dirty_paths()
    if dfs_paths.in_worktree_of(task):
        owner = task if dfs_tree.last_session(dfs_tree.load(task)) else None
    else:
        owner, _ = latest_session(skip=[t for t in task_ids()
                                        if t != task and dfs_paths.worktree(t)])
    if not dirty or owner == task:
        return [], owner
    return dirty, owner


# ── what a session is handed ────────────────────────────────────────────────────

def _size_note(task, path) -> str:
    if not path.exists():
        return "not written yet"
    n = len(path.read_text()) // 4
    t = dfs_tree.load(task)
    read = len(dfs_tree.digest(t)) // 4
    if t.get("new_format"):
        # The status file holds only the live nodes and the hand-kept lines, and the history
        # is never trimmed: `compact` and `shelve` refuse it, so name what can be shortened.
        over = (" — ⚠ its digest is over the %s-token budget; shorten the hand-kept Decisions "
                "in force and the Not taken lines (the history file keeps every node whole)"
                % f"{HANDOFF_BUDGET:,}") if read > HANDOFF_BUDGET else ""
        return "~%s tokens (its digest, which you read, is ~%s)%s" % (f"{n:,}", f"{read:,}", over)
    over = (" — ⚠ its digest is over the %s-token budget; shorten the live nodes and the "
            "settled nodes' Determinations, and move settled history to the archive "
            "(`tree.py shelve %s`)" % (f"{HANDOFF_BUDGET:,}", task)) if read > HANDOFF_BUDGET else ""
    over = " (its digest, which you read, is ~%s)%s" % (f"{read:,}", over)
    return "~%s tokens%s%s" % (f"{n:,}", over, _compact_note(task))


# What a Log holds that `tree.py compact` could move: the entries before the author's last
# word. Measured over the 119 task files on 2026-10-28, that is 13% of all their bytes, and
# 25% of those over 25 KB (W75 and W93 each have more than 20 KB of it), while the runner's
# `session` and `end` lines are 5.7%: it is the old Log, not the session lines, that a
# long file carries. A session does it, in its node's commit with the archive.
COMPACT_NOTE_TOKENS = 1_000


def _compact_note(task) -> str:
    t = dfs_tree.load(task)
    cut = dfs_tree.log_cutoff(t["log"])
    n = sum(len(e["text"]) for e in t["log"] if e["ts"] < cut and not e.get("archived")) // 4
    if n < COMPACT_NOTE_TOKENS:
        return ""
    return (" — ~%s tokens of its Log are older than the author's last word: "
            "`tree.py compact %s` moves them to the archive, and the archive goes in "
            "the same commit" % (f"{n:,}", task))


def _log_note(task, path) -> str:
    """The sentence that says where the log is, in the briefing's line about the task file:
    in its own file when the task has one (named with its size, never loaded here), else
    in the task file itself."""
    files = [lp for lp in (dfs_tree.log_part(task, g) for g in dfs_tree.part_tags(task))
             if lp.exists()]
    if not files:
        return "its Log what everyone has said about it."
    own = [(dfs_paths.rel(lp), len(lp.read_text()) // 4) for lp in files]
    where = " and ".join("`%s` (~%s tokens)" % (r, f"{n:,}") for r, n in own)
    held = ("its newer log entries are not in it but in %s, and its older ones are in its "
            "`## Log`, which you read with it. " if "Log" in dfs_tree.load(task)["sections"]
            else "its log is not in it but in %s. ") % where
    return (held + "Open the log file only for an entry's full text (a raise, an answer, "
            "a correction), as it is long and the briefing already says where the task stands.")


def _parts_note(task, path):
    """What a session on a branch must know about the task's other parts. Nothing on a
    task only the default branch has written, which is every task until one branches."""
    tag = dfs_paths.branch_tag()
    others = [p for p in dfs_tree.part_files(task) if p != path]
    if not tag and not others:
        return []
    out = ["- **This branch writes only `%s`**: every node you add is `%s.<n>%s`, "
           "numbered one past the highest with that tag (next: `%s`), and every log entry "
           "lands there through `tree.py log`. Editing a node that lives in another "
           "part (to determine it) is allowed; adding to one is not."
           % (dfs_paths.rel(path), task, "@" + tag if tag else "",
              dfs_tree.next_node_id(dfs_tree.load(task), tag))]
    if others:
        out.append("- **Read the task's other parts too**, whole: %s. The task is all of "
                   "them; the Goal is in `%s`." % (
                       ", ".join("`%s`" % dfs_paths.rel(p) for p in others),
                       dfs_paths.rel(dfs_tree.home_path(task))))
    return out


def _ignored_note(task):
    """What a session must do differently when `.dfs` is gitignored. Nothing when it
    is committed, which the skill's rules already describe."""
    if not dfs_paths.ignored():
        return []
    return ["- **`.dfs/` is gitignored here**, so the task file is planning and never "
            "committed: git history alone records the work. Every node still ends in a "
            "commit whose subject starts with its id, staging only the code (`git commit "
            "--allow-empty` for a node that changed no tracked file, a refuted one "
            "included). On a branch the body carries nothing of the node: the merge "
            "commit says the task's details once. An item worked in place has no merge "
            "commit, so its node commit's body carries the node's `Parent:`, `Status:` "
            "and `Determination:` lines verbatim. `dfs_check` cannot compare against HEAD, so a determined node staying "
            "unedited is on you."]


def _author_since_last_ok(t):
    last_ok = max((e["ts"] for e in t["log"] if e["kind"] == "end"
                   and e["args"][:2] == ["work", "ok"]), default="")
    return [e for e in t["log"] if e["kind"] in ("answer", "correct", "delete") and e["ts"] > last_ok]


WEIGH_NOTE = (
    "Only a raise can override the author's words: the author's own text, and the exact words "
    "an agent's text quotes with their source. An agent's text and an unknown one (written "
    "before marks existed) may be questioned: it is a reading of the author, and approval "
    "does not make it theirs. A choice that rests on such a text is a Hypothesis, with its page; "
    "a choice that rests on the author's words cites them. An answer, correction or accept an "
    "agent wrote for the author is still the author's pass and counts as one: only how its "
    "words weigh differs.")

# What the critic and the reviewer check on the same marks; %s is what a finding becomes.
CITE_CHECK = (
    "**Does each node that rests on what the author wants cite the author's words?** A node "
    "whose Approach, Hypothesis or Determination says what the author wants must cite an author "
    "quote (the words and their source, as listed above) or state it as a Hypothesis. An agent's "
    "or unknown text presented as the author's will, as a fact and not as a reading, is a fault: "
    "%s")
WORDS_CAP = 10     # author passes listed; earlier ones are in the log file
WORDS_CHARS = 200  # how much of an entry's text is shown beside its label


def _quote_lines(v, indent="  "):
    """The author's exact words an agent's text quotes, set apart with their source."""
    out = []
    for q in v["quotes"]:
        out += [indent + "The author's words, from %s:" % q["source"]]
        out += [indent + "> " + ln for ln in q["text"].splitlines()]
    return out


def author_words_block(t):
    """The briefing section that says whose words each author text is: the Goal and Background,
    and every answer, correction and accept, each with the label `dfs_tree.voice_label` gives and
    its quotes set apart with their source, under the fixed note on how to weigh them. ⚠️ The
    one place a briefing names a mark, so a work, critic and review session read the same
    labels."""
    out = ["### The author's words, and whose they are", "", WEIGH_NOTE, ""]
    for name in dfs_tree.WRITTEN_SECTIONS:
        if not (t["sections"].get(name) or "").strip():
            continue
        v = dfs_tree.voice_of_section(t, name)
        out += ["- **%s**: %s" % (name, dfs_tree.voice_label(v))] + _quote_lines(v)
    passes = [e for e in t["log"] if e["kind"] in ("answer", "correct", "accept")]
    if len(passes) > WORDS_CAP:
        out += ["- (%d earlier passes are in the log file)" % (len(passes) - WORDS_CAP)]
    for e in passes[-WORDS_CAP:]:
        v = dfs_tree.voice(t, e)
        on = (" on " + e["args"][0]) if e["kind"] == "correct" and e["args"] else ""
        out += ["- %s · %s%s: %s" % (e["ts"], e["kind"], on, dfs_tree.voice_label(v))]
        own = [ln for ln in (e.get("body") or "").splitlines()
               if not (v["quotes"] and ln.startswith(("> ", ">", "-- ")))]
        flat = " ".join(" ".join(own).split())
        if flat and v["who"] != "author":
            out += ["  " + flat[:WORDS_CHARS] + ("…" if len(flat) > WORDS_CHARS else "")]
        out += _quote_lines(v)
    return out + [""]


def _files_of(t, task):
    """The task's files a critic or reviewer reads: each part, and its history file when the
    task is in the history format (the status file alone holds no node's evidence)."""
    out = [dfs_paths.rel(p) for p in dfs_tree.part_files(task)]
    if t.get("new_format"):
        out += [dfs_paths.rel(h) for h in (dfs_tree.history_part(task, tag)
                                           for tag in dfs_tree.part_tags(task)) if h.exists()]
    return out


def _history_block(t, nids, why):
    """The briefing's pull from the history file (`taskhistory.pull`) for each node in `nids`:
    its section, its parents, what it supersedes and its tag neighbours, within the allowance
    each. Only a task in the history format has one; an old task file already holds its nodes."""
    nids = [n for n in dict.fromkeys(nids) if n in dfs_tree.by_id(t)]
    if not t.get("new_format") or not nids:
        return []
    import taskhistory
    out = ["### The history of %s" % why, "",
           "From the task's history file, each node folded to how it stands now, in at most "
           "%s tokens in all: when there are more than fit, the oldest are cut to a title and "
           "a Determination, or to one line. Open any other with `python3 %s/tree.py show %s "
           "<id>`." % (f"{taskhistory.HISTORY_ALLOWANCE:,}", dfs_paths.rel(dfs_paths.SCRIPTS), t["task"]), ""]
    for text in taskhistory.fit(t, nids):
        out += [text, ""]
    return out


def _decision_history(t):
    """For the reviewer: each decision in force, then the history of the nodes it cites (each
    section and the chain it replaced) and the author's answer it cites, quoted from the log."""
    if not t.get("new_format"):
        return []
    import check as dfs_check
    import taskhistory
    lines = dfs_check.decision_lines("## Decisions in force\n" + t["sections"].get("Decisions in force", ""))
    if not lines:
        return []
    nodes = dfs_tree.by_id(t)
    cited = [[i for i in dfs_check.cites(line)[0] if i in nodes] for line in lines]
    answers = [[e["text"] + "\n" for ts in dfs_check.cites(line)[1] for e in t["log"]
                if e["ts"] == ts and e["kind"] == "answer"] for line in lines]
    # The answers and the decision lines are the floor; the nodes' history shares what is left of
    # the allowance, the oldest cut first (`taskhistory.fit`).
    fixed = sum(len(x) for a in answers for x in a) // 4 + sum(len(l) for l in lines) // 4
    texts = iter(taskhistory.fit(t, [i for ids in cited for i in ids],
                                 allowance=max(0, taskhistory.HISTORY_ALLOWANCE - fixed),
                                 with_parents=False, with_tags=False))
    out = ["### The decisions in force, and the history behind each", "",
           "Each decision, then the history of the nodes it cites, in at most %s tokens in all: "
           "when there are more than fit, the oldest nodes are cut to a title and a Determination, "
           "or to one line, and every decision stays. Open one with `python3 %s/tree.py show %s "
           "<id>`." % (f"{taskhistory.HISTORY_ALLOWANCE:,}", dfs_paths.rel(dfs_paths.SCRIPTS), t["task"]), ""]
    for line, ids, ans in zip(lines, cited, answers):
        out += [line, ""]
        for _ in ids:
            out += [next(texts), ""]
        out += ans
    return out


def brief(task: str) -> str:
    """Everything a work session needs before it starts, as text it is HANDED.

    ⚠️ The law is carried VERBATIM, never summarised: a summary of the law is a
    second copy of it. The task file is NOT carried whole: the briefing ends with its
    digest (`dfs_tree.digest`), live nodes whole and settled ones a line each.
    """
    t = dfs_tree.load(task)
    st = state_for(task)
    path = dfs_tree.path_for(task)
    rel = dfs_paths.rel(path)
    tree_word = "Live tree" if t.get("new_format") else "Tree"
    out = [read_roadmap().rstrip(), "",
           "## Your briefing — %s" % task, "",
           "- **Status**: %s — %s" % (st["status"], st["why"]),
           "- **Your task file is `%s`** (%s). Its %s is the state of the work, %s "
           "The digest at the end of this briefing carries the %s, so you need not read "
           "the file whole: open a settled node in full with `python3 %s/tree.py show %s "
           "<id>`, and read the file only where you edit it."
           % (rel, _size_note(task, path), tree_word, _log_note(task, path), tree_word,
              dfs_paths.rel(dfs_paths.SCRIPTS), task),
           ] + _parts_note(task, path) + [
           "- **The tool's scripts are in `%s`**: `<scripts>` in the skill means that "
           "directory." % dfs_paths.rel(dfs_paths.SCRIPTS),
           ] + _ignored_note(task) + [
           "- **If your node completes the tree** (no other live node is open), write "
           "`## Summary` in the task file, above `## Goal`, in the same commit (rewrite "
           "it if one is there): two to four plain sentences saying what the finished "
           "work does, whether the Goal was fully met, and what was left out or done "
           "differently and why. No node ids or commit hashes.",
           "- **Mark the node you work on started** before you change code for it: "
           "`python3 %s/tree.py start %s <node>`. It edits the task file and commits "
           "nothing; the node's commit replaces `started` with its ruling, and a "
           "session cut off mid-node leaves it for the next to see."
           % (dfs_paths.rel(dfs_paths.SCRIPTS), task),
           "- **Session %d** since the author last spoke on this task. The critic "
           "reviews after %d more."
           % (st["sessions"] + 1, max(dfs_tree.CRITIC_EVERY - st["since_critic"] - 1, 0)),
           ""]
    said = _author_since_last_ok(t)
    todo = [c for c in dfs_tree.corrections(t) if not c["done"]]
    if said or todo:
        out += ["### First: what the author and the critic have said since the last "
                "finished session", "",
                "An answer reopens the task: act on it in a node, even when what it "
                "settles is that nothing changes, and commit that node.", ""]
        for e in said:
            if e["kind"] == "answer":
                raise_e = next((r for r in t["log"] if r["ts"] == e["args"][0]), None)
                out += ["- **Answer** to the raise of %s%s (%s):" % (
                    e["args"][0], (" on " + raise_e["args"][0]) if raise_e and raise_e["args"] else "",
                    dfs_tree.voice_label(dfs_tree.voice(t, e)))]
                if raise_e:
                    out += ["  > " + ln for ln in raise_e["body"].splitlines()]
                out += ["  " + ln for ln in e["body"].splitlines()]
            elif e["kind"] == "delete":
                out += ["- **Deleted** by the author at %s: %s, with everything below %s. They are "
                        "gone from the tree and their numbers are not used again; what they said "
                        "was:" % (e["ts"], ", ".join(e["args"]), e["args"][0] if e["args"] else "it")]
                out += ["  > " + ln for ln in e["body"].splitlines()]
        for c in todo:
            if c["disp"] == "backtrack":
                out += ["- **The critic backtracked to %s.** Not yet carried out. %s and "
                        "everything below it is withdrawn: its evidence did not carry its "
                        "determination. Redo its step beside it, under its parent, as a new "
                        "node with `Corrects: %s`; it may come out the same way, but this "
                        "time shown." % (c["node"], c["node"], c["ts"])]
                out += ["  " + ln for ln in c["body"].splitlines()]
                continue
            n = c["node"]
            if c["disp"] == "confirmed":
                # a line written before there was one kind of correction: nothing writes one now
                out += ["- **Correction at %s — the author said it was right (an older kind of "
                        "correction).** Not yet carried out. The siblings made after it are "
                        "pruned. Resume under %s: make a new node with `Corrects: %s`, and name "
                        "in `Prunes:` each node below %s that you cut (it and everything under "
                        "it); the rest stay live." % (n, n, c["ts"], n)]
            else:
                out += ["- **Correction at %s — the author overrules the model's decision there, "
                        "and gives a directive.** Not yet carried out. %s now reads refuted. "
                        "Re-plan the tree from the directive below: make a new node with "
                        "`Corrects: %s`, under the parent of %s or under %s, wherever the "
                        "directive needs it. Nothing is cut for you. You may keep, rework or cut "
                        "%s and everything under it: name in `Prunes:` each node you cut (%s "
                        "itself too; it and everything under it go), and the rest stay live, to "
                        "build on. An open node left under %s is never workable, so do its work "
                        "in your node and cut it, or just cut it. Say in your node's "
                        "Determination what you did with %s and what was under it, and why." % (
                            n, n, c["ts"], n, n, n, n, n, n)]
            e = next((x for x in t["log"] if x["ts"] == c["ts"] and x["kind"] == "correct"), None)
            if e:
                out += ["  Whose words: %s." % dfs_tree.voice_label(dfs_tree.voice(t, e))]
            out += ["  " + ln for ln in c["body"].splitlines()]
        out += [""]
    raises = dfs_tree.open_raises(t)
    if raises:
        out += ["### Open raises — this task is blocked until they are answered", ""]
        out += ["- %s%s: %s" % (r["ts"], (" on " + r["args"][0]) if r["args"] else "",
                                (r["body"].splitlines() or [""])[0]) for r in raises]
        out += [""]
    cut = dfs_tree.cut_off(t)
    dirty = dirty_paths()
    if dirty or cut:
        out += ["### Uncommitted work, and the previous session", ""]
        if cut:
            out += ["The session started %s has no `end`: it was killed outright." % cut["ts"]]
        foreign, owner = foreign_dirt(task)
        if dirty and not foreign:
            out += ["The working tree holds %d uncommitted path%s outside `.dfs/`. They are "
                    "the unfinished work of the current node: review them, then finish and "
                    "commit the node." % (len(dirty), "" if len(dirty) == 1 else "s"), ""]
        elif foreign:
            n = len(foreign)
            out += ["⚠️ **Before anything else, clear this.** The working tree holds %d "
                    "uncommitted path%s outside `.dfs/` that are NOT this task's: the last "
                    "session was %s. Nothing of them may go into your node's commits." % (
                        n, "" if n == 1 else "s",
                        "%s's" % owner if owner else "nobody's, so they are the author's work"),
                    ""]
            out += ["    " + p for p in foreign[:30]]
            if n > 30:
                out += ["    (and %d more)" % (n - 30)]
            out += ["", "Read their diff, then either:", "",
                    "- **commit** them, when they read as a finished change: in a commit of "
                    "their own, staging exactly these paths, whose subject says what the "
                    "change is and whose it was (no node id: it is not a node's), or",
                    "- **stash** them, when they are half-done or you cannot tell what they "
                    "are for: `git stash push --include-untracked -m \"dfs: set aside before "
                    "%s — <what it is>\" -- <the paths>`." % task,
                    "",
                    "Then note which you did, with the commit's sha or the stash's message, "
                    "in the Evidence of the node you are on, so the author can find it, and "
                    "go on with the session as usual."]
        out += [""]
    items_dir = dfs_paths.items()
    arc_dir = dfs_paths.state() / "archive" / "items"
    loose = []   # per part, as `check.py` judges it: a name that part's copy at HEAD already
    for p in dfs_tree.part_files(task):   # carried is not refused, so is not listed
        rel = p.relative_to(items_dir)
        arc = arc_dir / rel
        lg = dfs_tree.log_part(task, dfs_tree.part_of(str(rel))[1])   # the log file names attachments too
        hs = dfs_tree.history_part(task, dfs_tree.part_of(str(rel))[1])   # and so does a moved task's history
        mine = p.read_text() + "\n" + (arc.read_text() if arc.is_file() else "") \
            + "\n" + (lg.read_text() if lg.is_file() else "") + "\n" + (hs.read_text() if hs.is_file() else "")
        held = set(dfs_tree.ATTACHED_REF.findall(
            _at_head(p) + "\n" + _at_head(arc) + "\n" + _at_head(lg) + "\n" + _at_head(hs)))
        loose += [n for n in dfs_tree.untracked_artefacts(mine) if n not in held and n not in loose]
    if loose:
        out += ["### Attachments to commit", "",
                "The task's text names these files in `.dfs/artefacts`, which git does not "
                "hold: the author attached them from the web page, which commits nothing. "
                "Stage them by name in your next node's commit, with the task file; "
                "`check.py` refuses a commit that names one and leaves it out.", ""]
        out += ["    .dfs/artefacts/" + n for n in loose] + [""]
    stale = dfs_tree.unreverted_pruned(t)
    if stale:
        out += ["### Refuted or pruned nodes whose commits are still in the code", "",
                "Revert them, newest first, as part of the node you are on, unless the "
                "evidence says why a change should stay (then write `<sha> stays` in its "
                "Determination). Not with `git revert`: %s Each line's command "
                "reverts the code alone; commit it under your node with `This reverts "
                "commit <sha>.` in the body." % (
                    "it commits under its own subject, which names no node, and refuses "
                    "a dirty tree."
                    if dfs_paths.ignored() else
                    "the commit carries its task file, and reverting that takes a "
                    "determined node's text out."), ""]
        out += ["- %s %s %s\n\n      %s\n" % (nid, sha[:10], subj, dfs_tree.revert_recipe(sha[:10]))
                for nid, sha, subj in stale]
        out += [""]
    out += author_words_block(t)
    if st["outline"]:
        out += ["### The task, as a digest", "",
                "The Goal, every live open node whole, and every other node as one line with "
                "its Determination. This is what you carry on from; the task file holds the "
                "same and more.", "",
                dfs_tree.digest(t).rstrip(), ""]
    in_hand = [nd["id"] for nd in dfs_tree.frontier(t)[:1]] + [c["node"] for c in todo]
    out += _history_block(t, in_hand, "the node in hand")
    return "\n".join(out).rstrip() + "\n"


def _since_last(t, kind):
    """The ts of the last `kind` session before the one now running, or ""."""
    now = (dfs_tree.last_session(t) or {}).get("ts", "~")
    return max((e["ts"] for e in t["log"] if e["kind"] == "session"
                and e["args"][:1] == [kind] and e["ts"] < now), default="")


def _outline_cut(t):
    """How long a Determination the critic's and reviewer's outline of the tree may show: whole for
    an old task file, `DIGEST_DET` characters for a history-format task, whose history file keeps
    each whole (`tree.py show`, and the pulled history of the nodes in question)."""
    return dfs_tree.DIGEST_DET if t.get("new_format") else None


def _record_block(task, kind):
    """How a critic or a reviewer records what it finds. ⚠️ What it finds is WORK, so
    it goes in the tree, where the next session picks it up; a raise blocks the task
    on the author and is kept for what only the author can settle. Every finding used
    to be a raise, and the author spent a pass answering "ok" to bugs."""
    tree_cmd = "python3 %s/tree.py" % dfs_paths.rel(dfs_paths.SCRIPTS)
    rel = dfs_paths.rel(dfs_tree.path_for(task))
    tag = dfs_paths.branch_tag()
    t = dfs_tree.load(task)
    if t.get("new_format"):
        # `rel` is the generated status file here: a section written into it is not read by
        # `load`. A node goes into the history file and the Live tree through `tree.py add`.
        hist = ", ".join(dfs_paths.rel(h) for h in (dfs_tree.history_part(task, g)
                                                    for g in dfs_tree.part_tags(task)) if h.exists())
        node_shape = ["    %s add %s <parent node id, or - for something the Goal asks "
                      "that no node attempted> \"Fix: <the issue, named as what to fix>\" <<'EOF'"
                      % (tree_cmd, task),
                      "    <what is wrong, what you checked and what it showed, and what "
                      "would settle it>",
                      "    EOF", "",
                      "  It gives the node the next id and writes it into the history file "
                      "and the Live tree; it needs only a Parent and an Approach. Never "
                      "write a `### <id> · …` section into `%s` yourself: that file is "
                      "generated, and `load` does not read nodes from it." % rel, ""]
        where = "the task's history file (`%s`), where `tree.py add` puts a new node" % hist
    else:
        node_shape = ["    ### %s · Fix: <the issue, named as what to fix>"
                      % dfs_tree.next_node_id(t, tag),
                      "    Parent: <the node whose work it is in; none for something the "
                      "Goal asks that no node attempted>",
                      "    Status: open",
                      "    Approach: <what is wrong, what you checked and what it showed, and "
                      "what would settle it>", ""]
        where = "`%s`" % rel
    out = ["⚠️ **Fix nothing.** No code edits, no commits: the runner checks that the "
           "working tree outside `.dfs/` is exactly as you found it. What you find is "
           "WORK for the next session, and you put it in %s:" % where, ""]
    if kind == "critic":
        out += ["- **Where a node's evidence does not carry its determination, BACKTRACK** "
                "to the first node where that happens: the earliest, since everything "
                "under it was built on it. It withdraws that node and all below it, and "
                "the next session redoes the step beside it:", "",
                "    %s log %s backtrack <node> <<'EOF'" % (tree_cmd, task),
                "    <what does not hold, what you checked, and what the redo must show>",
                "    EOF", "",
                "- **Where something is missing rather than wrong** (a real alternative "
                "parked or refuted without a fair try, a check nobody ran), add an open node to "
                "the Tree, one past the highest id with this branch's tag:", ""] + node_shape
    else:
        out += ["- **A finding is a node only if it shows the Goal is not met**: "
                "something the Goal asks for that nothing delivers, or a fault in what "
                "was built that its user would meet (a wrong answer, lost data, a check "
                "that passes when it should fail). Each such finding is a new open node "
                "in the Tree, one past the highest id with this branch's tag, titled `Fix: …` "
                "and with the node it repairs as its Parent: siblings are alternatives "
                "everywhere else, and a fix beside the work it fixes reads as one. Adding "
                "it reopens the task, and the next session fixes it:", ""] + node_shape + [
                "- **An assumption a node made without marking it** (item 4 of what to "
                "review) is a node too, once: titled `Hypothesis: …`, with that node as "
                "its Parent and an Approach that names the assumption, what would show it "
                "wrong, and says to state it as a Hypothesis with its page. Add none for "
                "an assumption that a Hypothesis or an open node already carries.", "",
                "- **Everything else is MINOR and never a node of its own**: a wording, a "
                "stale sentence in a doc or comment, a message that names the wrong "
                "reason, a missing test for a guard, a style rule, tidying. NOT minor, "
                "whatever the size of the code: a resource that grows without bound (a "
                "leak, a cache nothing evicts), a failure path nothing handles, and "
                "anything the Goal's own words are about (a thread pool exhausted "
                "by a hung call, when the Goal is not exhausting it). Those are nodes. A node "
                "reopens the task and earns another review, and a review always finds "
                "something smaller, so these must not be what keeps a task open. If you "
                "added a node above, add ONE more for all of them together (`<id> · "
                "Minor findings from the review`, its Approach one line per finding), since "
                "the task is reopened anyway. If you added none, give the verdict `ok` "
                "and list them in its body, one per line: the author reads them when "
                "they accept the task.", ""]
    out += ["  Keep the Approach concise, clear and standalone, in plain, simple English "
            "(short sentences, everyday words): name the file, "
            "function, fault and check themselves, so a session that reads only this "
            "node knows what to do, never just \"see <id>\" or \"as <id> found\".", "",
            "  Leave any Hypothesis and Evidence to the session that takes it up, and do not "
            "edit an existing node: a determined node is history.", "",
            "- **Raise only on the grounds in §0**; anything else is a %s. An issue "
            "with the roadmap tooling itself (roadmap-dfs, the `.dfs` rules, their "
            "hooks) is one of those grounds: raise it, never add it as a node%s:" % (
                "node or a backtrack" if kind == "critic" else "node",
                ", and so is scope drift" if kind == "critic" else ""), "",
            "    %s log %s raise <node> <<'EOF'" % (tree_cmd, task),
            "    <the decision: the options, what each commits the work to, what you "
            "would pick, and the strongest case against it>",
            "    EOF", "",
            "Then log ONE verdict, either of the two below and never both. %s:" % (
                "`issues` if you added a node or raised above, `ok` if you did not"
                if kind == "review" else
                "`issues` if you added a node, backtracked or raised above, `ok` if you did not"),
            "",
            "  If you added nothing, the verdict is `ok`:", "",
            "    %s log %s %s ok <<'EOF'" % (tree_cmd, task, kind),
            "    <%s, one per line, or nothing>" % (
                "the minor findings" if kind == "review" else
                "ONE LINE PER LIVE NODE YOU CHECKED, `<node id>: <what you re-ran or "
                "read, and what it showed>`, then anything the author should know that "
                "is not a finding. An ok that names no node, or that comes from a "
                "session that read and ran nothing, is not accepted"),
            "    EOF", "",
            "  If you added something, the verdict is `issues`, and it is the only one you log:", "",
            "    %s log %s %s issues <<'EOF'" % (tree_cmd, task, kind),
            "    <one line per %s, naming it>" % (
                "node added, backtrack or raise" if kind == "critic" else "node added or raise"),
            "    EOF", ""]
    if kind == "review":
        out += ["`issues` with no open node or raise behind it is refused, and `ok` and "
                "`issues` together would read as two reviews: log the one that is true.", ""]
    return out


def _decision_question(t, task):
    """The critic's sixth question, for a task in the history format only: the hand-kept
    Decisions in force are the one thing no tool derives, so a sample of them is read against
    the Evidence of the nodes they cite. An old-format task has no such section."""
    if not t.get("new_format"):
        return []
    return ["6. **Does the evidence of the nodes a decision cites carry it?** The lines under "
            "Decisions in force in the status file are kept by hand, so a line can be stale "
            "or rest on a node whose evidence does not hold it up. Choose three of them, "
            "not always the newest. For each, open every node it cites with `python3 %s/tree.py "
            "show %s <id>` and ask whether that node's Evidence and Determination say what "
            "the line says. Where they do not, BACKTRACK to that node as for any other, and "
            "name the line in the backtrack. In an `ok`, name each line you sampled by the "
            "node it cites." % (dfs_paths.rel(dfs_paths.SCRIPTS), task)]


def critic_brief(task: str) -> str:
    """What a critic session is handed: the law, what to judge, and the nodes.

    ⚠️ The critic judges JUDGEMENTS and EVIDENCE — whether the tree's reasoning is
    sound — and not the implementation, which the review after completion does. The
    failure modes it looks for are named, because a critic asked only "is this right?"
    re-reads the work in the worker's own frame and agrees with it.
    """
    t = dfs_tree.load(task)
    rel = "`, `".join(_files_of(t, task))
    last = _since_last(t, "critic")
    commits = dfs_tree.node_commits(task)
    status, pruned = dfs_tree.effective(t)
    out = [read_roadmap().rstrip(), "",
           "## What to judge in %s" % task, "",
           "You judge the tree's REASONING: its hypotheses, its evidence, and the "
           "determinations drawn from them. Most nodes only say that something was done "
           "and have neither: judge those on whether the check their Approach named "
           "supports the Determination, and do not ask for a hypothesis they have no "
           "use for. You do not review the implementation, the "
           "code's quality or its correctness — a review after the task is complete does "
           "that. Look at code only to check whether a piece of evidence is TRUE.", "",
           "Read `%s`, then for the nodes below ask:" % rel, "",
           "1. **Is each piece of evidence true, and independent?** Check a claim against "
           "what it cites — re-run the command, `git show` the commit. Then ask whether "
           "it adds support of its own: **spurious evidence chains** look coherent while "
           "each link only restates the one before it (the same test described twice, "
           "a conclusion cited back as its own evidence, a reading of the code offered "
           "as a measurement of it).",
           "2. **Does the evidence entail the determination?** Watch for "
           "**over-trusting self-generated interpretations**: the session's own reading "
           "of a log, a diff or a comment treated as if it were an observation, and a "
           "hypothesis confirmed on reasoning alone, never put where it could fail. A "
           "hypothesis that restates the approach (\"the fix works\") instead of naming "
           "what it assumes has nothing that could fail.",
           "3. **Was a branch pruned too early?** **Premature branch pruning**: a "
           "real alternative refuted or parked on thin or indirect evidence, or never tried "
           "at all, while the branch taken was given every chance.",
           "4. **Is agreement standing in for evidence?** **False convergence**: several "
           "sessions agreeing because they share "
           "the same blind spot, not because anything independent checked it. Ask what "
           "every one of them failed to look at.",
           "5. **Is the work still the Goal's?** **Scope drift**: each node sound on its "
           "own terms while the tree has moved on to something the Goal does not ask for, "
           "typically by hardening the check a previous node built, then the check on "
           "that, one step further out each time. Read the Goal, then ask of each node "
           "what it advanced of it; a Determination that only says the Goal still holds "
           "does not answer that. Look at which paths the nodes' commits touch. Where it "
           "has drifted, raise, naming the first node that left the Goal: whether that "
           "work stays, moves to another task or stops is the author's call.",
          ] + _decision_question(t, task) + [""] + [
           "### Whose words", "", CITE_CHECK % (
               "BACKTRACK to the first node that does it, and name the text and where the node "
               "presents it. A node that cites a quote needs nothing more."), ""
          ] + author_words_block(t) + _record_block(task, "critic") + [
           "### Nodes to judge (%s)" % ("determined since the critic last ran at " + last
                                        if last else "all of them — the critic has not run yet"), ""]
    judged = []
    for nd in sorted(t["nodes"], key=lambda n: n["n"]):
        cs = commits.get(nd["id"], [])
        fresh = (not last or not cs or cs[0][2] >= last)
        if not fresh:
            continue
        judged.append(nd["id"])
        out += ["- %s [%s%s] %s — commits: %s" % (
            nd["id"], "pruned " if nd["id"] in pruned else "", status[nd["id"]], nd["title"],
            ", ".join(sha[:10] for sha, _s, _a in cs) or "none")]
    out += ["", "### The tree", ""] + ["    " + ln for ln in dfs_tree.outline(t, _outline_cut(t))]
    out += [""] + _history_block(t, judged, "the nodes to judge")
    return "\n".join(out).rstrip() + "\n"


def _round_note(t):
    """Which review round this is, and what the one after it does."""
    n = dfs_tree.review_rounds_unsettled(t)
    if not n:
        return []
    last = max(e["ts"] for e in t["log"] if e["kind"] == "review")
    return ["This is review round %d: %d review%s since the author last spoke found "
            "issues, and the fixes are in. Start from the commits made since %s." % (
                n + 1, n, "" if n == 1 else "s", last), ""]


# Step 7 of the review's list, in every brief: the reviewer decides whether the work changed a UI.
# An author's `ux` entry (`dfs_tree.is_ux`) adds UX_ASKED: apply it in full.
UX_STEP = ("7. **Is the UI/UX right?** Apply this when the work changed what a person sees or "
           "does in any UI of the system: the web pages, the terminal screen, and the MCP "
           "tools and their output. When it changed none of them, say so in a line in your "
           "`ok` and move on. Where it did, judge what a person sees and does, not only the "
           "code. Open every screenshot (`.dfs/artefacts/<uuid>.png`) the nodes name, and run "
           "the changed web page, terminal screen or MCP tool yourself where you can. Look "
           "for: a state with no feedback (empty, loading, failed), a label or message that "
           "does not say what happens, an action that is hard to find or cannot be undone, "
           "text that does not fit a 360px phone, and anything that differs from its "
           "neighbours. Add an open node for each finding that shows the Goal is not met; a "
           "lesser one rides in a node beside it or in your `ok`.")
UX_ASKED = (" The author asked for this review of this task (a `ux` entry): apply it in "
            "full, even where the change looks small.")


def review_brief(task: str) -> str:
    """What the implementation review is handed, once a task's tree is complete: the
    goal, the tree, and every commit the task made — the code, judged against the
    goal, which the critic deliberately does not look at."""
    t = dfs_tree.load(task)
    rel = "`, `".join(_files_of(t, task))
    commits = dfs_tree.node_commits(task)
    status, pruned = dfs_tree.effective(t)
    stale = dfs_tree.unreverted_pruned(t)
    out = [read_roadmap().rstrip(), "",
           "## What to review in %s" % task, "",
           "Every live node in `%s` is confirmed: the sessions say the Goal is met. Review "
           "what they BUILT, against the Goal and against this repo's own rules "
           "(AGENTS.md):" % rel, "",
           "1. **Does the change do what the Goal says?** Read the commits below whole. "
           "Name what the Goal asks for that nothing in them delivers.",
           "2. **Is it correct?** Bugs, missed cases, a state the code does not handle, "
           "a test that cannot fail. Run the tests that cover it.",
           "3. **Is anything left behind?** Refuted or pruned work still in the code, "
           "scaffolding, a comment or doc the change made false.",
           "4. **Is every assumption that matters marked?** A node whose work rests on "
           "something the session decided and could not settle (a reading of the Goal, "
           "a design the author might choose differently, scope narrowed) carries a "
           "`Hypothesis:`, which the author reads before accepting. An ordinary choice "
           "the check settles is not one. If a node makes such an assumption without a "
           "Hypothesis, state it once as an open node under that node (a determined node "
           "is history, so it is not edited): its Approach names the node, the assumption "
           "and what would show it wrong, and says to state it as a Hypothesis with its "
           "page. Do not repeat an assumption that a Hypothesis or an open node already "
           "carries.",
           "5. **Is the explanation true?** If the tree's last node names an explanation "
           "page (`.dfs/artefacts/<uuid>.html`, from `docs/explain/*.json`), open it and "
           "read each lens sentence against the code: mark it true, loose (imprecise, or "
           "leaning on another file) or false. A false sentence, or a function whose code "
           "changed while its notes did not, is a finding; `explain.py <notes> --drift` "
           "lists the noted functions that changed since the notes were confirmed. Start your review of failure "
           "and queue paths from the functions a lens lights on the page. End the body of "
           "your log entry with a line `Explanation: N claims, T true, L loose, F false`, "
           "so the notes' errors can be counted round by round. No page named, no line.",
           "6. **Are the task's resources removed?** If the task file has a `## Resources` "
           "section and you come back ok, you are the last session on the task: run each "
           "line's command and mark the line `removed` (begin its text with that word, and "
           "only once the command has run). First check that the port, database "
           "or path still belongs to this task. Something shared with another task stays "
           "until the last of them closes, and nothing the task did not make is ever "
           "removed. A teardown that fails is a finding (an open node): the review is not "
           "ok until every line is `removed` or says why it has to stay. If you find issues "
           "instead, remove nothing, since the task will be worked again.",
           "",
          ]
    out[-1:-1] = [UX_STEP + (UX_ASKED if dfs_tree.is_ux(t) else "")]
    out += _round_note(t) + [
           "### Whose words", "", CITE_CHECK % (
               "add a `Fix:` node for it when the Goal is not met by it (the node's Approach "
               "names the text and where it is presented as the author's will), or a "
               "`Hypothesis:` node when the node only left an assumption unmarked."), ""
           ] + author_words_block(t) + _record_block(task, "review") + [
           "### The task's commits, oldest first", ""]
    for nd in sorted(t["nodes"], key=lambda n: n["n"]):
        for sha, subj, _at in reversed(commits.get(nd["id"], [])):
            tag = "pruned" if nd["id"] in pruned else status[nd["id"]]
            out += ["- %s %s (%s)" % (sha[:10], subj, tag)]
    if stale:
        out += ["", "Refuted or pruned, and not reverted: " +
                ", ".join("%s %s" % (nid, sha[:10]) for nid, sha, _ in stale)]
    out += ["", "### The tree", ""] + ["    " + ln for ln in dfs_tree.outline(t, _outline_cut(t))]
    out += [""] + _decision_history(t)
    return "\n".join(out).rstrip() + "\n"


VERIFIED_TRANSCRIPTS = {"claude"}


def critic_problem(task, transcript="", provider="claude"):
    """Why the critic's latest `ok` should not be believed, or "" when it can be.

    1. It must SHOW ITS WORK: a body that names at least one live node, a line each on
       what was re-run. An `ok` with no body, or none naming a node of the tree, says
       nothing a person could check, and "ok" was the cheapest thing to write.
    2. It must have LOOKED: the transcript must show a read, a search or a command
       (not counting the call that logs the verdict). A transcript that cannot be read
       is not held against it: unknown is not zero.

    Only `ok` is judged. `issues` comes with a node, a backtrack or a raise, which are
    their own evidence."""
    t = dfs_tree.load(task)
    last = next((e for e in reversed(t["log"]) if e["kind"] == "critic"), None)
    if last is None or last["args"][:1] != ["ok"]:
        return ""
    status, pruned = dfs_tree.effective(t)
    live = {nid for nid in status if nid not in pruned}
    named = set(re.findall(dfs_tree.NODE_RE, last["body"] or "")) & live
    if not named:
        return ("its ok names no node of the tree: an ok has to say which live nodes it "
                "checked, a line each on what it re-ran")
    # ⚠️ Only claude's transcript has been checked against the real thing (a critic run as a
    # subagent and its record read back). The other providers' parsers are written from
    # their formats and untested on a live session, and a parser that counts zero where
    # the agent ran things would refuse good verdicts and stop the runner: so for them the
    # first rule stands alone, and this one waits for a real transcript to be checked.
    if transcript and provider in VERIFIED_TRANSCRIPTS:
        import context as dfs_context
        used = dfs_context.tool_uses(transcript, provider)
        if used == 0:
            return ("its ok came from a session that read nothing and ran nothing: the "
                    "transcript has no tool call but the one that logged the verdict")
    return ""


def verdicts(task, kind):
    """How many `kind` entries (critic or review verdicts) the task's log holds, read
    through `load`: a `compact` during the session moves earlier verdicts to the
    archive, and a count of the file alone would then not rise for a new one."""
    return sum(1 for e in dfs_tree.load(task)["log"] if e["kind"] == kind)


def main() -> int:
    args = sys.argv[1:]
    if args and args[0] == "--sh":
        if len(args) < 2:
            print("usage: state.py --sh <task>", file=sys.stderr)
            return 2
        st = state_for(args[1])
        for k in ("status", "why", "sessions", "since_critic", "critic_due", "review_due",
                  "review_rounds", "plan", "progress"):
            print("%s=%s" % (k, shlex.quote(str(st[k]))))
        return 0
    if args and args[0] == "--critic-problem":
        print(critic_problem(args[1], args[2] if len(args) > 2 else "",
                             args[3] if len(args) > 3 else "claude"))
        return 0
    if args and args[0] == "--verdicts":
        if len(args) < 3:
            print("usage: state.py --verdicts <task> <critic|review>", file=sys.stderr)
            return 2
        print(verdicts(args[1], args[2]))
        return 0
    if args and args[0] in ("--brief", "--critic-brief", "--review-brief"):
        if len(args) < 2:
            print("usage: state.py %s <task>" % args[0], file=sys.stderr)
            return 2
        if not dfs_tree.exists(args[1]):
            print("dfs_state: no task file for %s" % args[1], file=sys.stderr)
            return 2
        sys.stdout.write({"--brief": brief, "--critic-brief": critic_brief,
                          "--review-brief": review_brief}[args[0]](args[1]))
        return 0
    if args and args[0] == "--fingerprint":
        print(fingerprint(outside_dfs="--outside-dfs" in args))
        return 0
    if args and args[0] == "--foreign-dirt":
        print("\n".join(foreign_dirt(args[1])[0]))
        return 0
    if args and args[0] == "--json" or not args:
        print(json.dumps(full(), indent=2))
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
