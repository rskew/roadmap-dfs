#!/usr/bin/env python3
"""A task's decision tree: the one place its file format means anything.

Each task is one file, `.dfs/items/<task>.md`:

    # W13 · short name

    ## Goal
    <what done looks like, and why>

    ## Background
    <optional: history, the author's notes>

    ## Tree

    ### W13.1 · <title>
    Parent: W13.0                 (optional; absent, or `W13`, means a child of the task)
    Status: open | started | parked | confirmed | refuted
    Approach: <what this node does and how: the files, the change, the check>
    Hypothesis: <optional: an important, questionable assumption, and what would show it wrong>
    Evidence:
    - for: <an observation bearing on an assumption>
    - against: <an observation bearing on an assumption>
    Determination: <what was concluded, and so where the work goes next>
    Corrects: <the ts of the author's `correct` entry this node carries out>
    Prunes: <only with Corrects: the ids below the corrected node that the correction cuts>

The log is not in that file. Its entries are in `.dfs/items/<task>.log.md` (a branch's
part: `<task>/<tag>.log.md`), a title line and then entries only:

    - 2026-09-25T09:00:00Z · session · work
    - 2026-09-25T09:40:00Z · raise · W13.2
      <the question, indented two spaces>

A task moved to the two-file format (`docs/history-format.md`, `tree.py migrate`) has a
history file, `.dfs/items/<task>.history.md`: one section per node, append only, holding
every node's whole story; a field that holds one value takes its last line, `Evidence:`
bullets add up, and `Tags:` and `Supersedes:` are two more fields. Its task file is then
the STATUS file, which a session loads and which stays small: Goal, Summary, Decisions in
force and Not taken (kept by hand, each line citing nodes), and the generated Live tree
(open, started and parked nodes) and Raises. `load` reads the nodes from the history and
the log from the log file alone; a task with no history file reads as it always did.
`compact` and `shelve` have nothing to move in a moved task and refuse it.

A session reads the task file and the briefing, and opens the log file only for an
entry's full text; `load` merges it back, so every derived answer is the same as when the
entries were in the task file under a `## Log` heading, which an older task still has
(`tree.py splitlog <task>` moves it across).

Node ids are `<task>.<n>`, numbered in creation order, and the tree is the `Parent:`
pointers. On a branch other than main or master every id carries the branch's tag
(`W13.4@fix-sync`, `dfs_paths.branch_tag`), and the branch writes only its own PART
of the task, `.dfs/items/<task>/<tag>.md`: the default branch's part is
`.dfs/items/<task>.md`. A task is the union of its parts, so two branches working one
task merge with no conflict unless both edited the same node. Numbers count per tag. Siblings are ALTERNATIVE ways to reach their parent's end, where there is a real
fork: the one being pursued is `open`, the others `parked` with the reason, and
evidence against the pursued one is what says to jump to a sibling. No alternative is
made up to have one. A linear chain of steps is each node naming the one before it. Most nodes only say that something was done, and have no Hypothesis or Evidence. A
Hypothesis is for the few where the session decided something it could not settle
itself and the work now rests on it: the Evidence bears on it, the author reads those
nodes before accepting the tree, and the screen marks them. A node's commit is found by
its subject (`W13.4: ...`), never written in the file, because a commit cannot name
its own hash.

The log is the only thing more than one party writes: the runner (session, end, and
the session-limit raise), the agent (raise), the critic (critic, backtrack), the
reviewer (review), and the author's passes (answer, correct, accept). Every entry is
keyed by its timestamp, so two branches' logs merge by union, and an answer or a
correction names what it settles by that timestamp.

The log is bounded by moving its past, never by editing it: `compact` moves every
entry, in the task file or the log file, older than the author's last word (answer, correct or accept), verbatim, to the
END of the task's archive (`.dfs/archive/items/<task>.md`) under a `**Log**:` line,
and `load` merges them back. So every count read off `load` (sessions since the
author, the critic's cadence, open raises) is the same after a move as before it; a
reader that parses the task FILE alone sees only the log since the author spoke.

A determined node's Approach, Hypothesis and Determination are bounded the same way:
`shelve` moves each, verbatim, to the archive's end as a `**<id> Approach**: <text>` line
and leaves `Approach: archived.` in the file, and `load` puts the words back. A
Determination leaves its first clause, `Confirmed: the washes are tinted (archived.)`, so a
reader of the file alone still sees what it settled. `Plan` is the Approach's old name,
read as it wherever it appears, in a task file or an archive. Status and Parent never
move, so the tree reads the same from the file alone (an old-format task; a moved task's
file holds its live nodes only, and the history holds the rest).
`tree.py digest <task>` prints the task as a session carries on from it: the Goal and every
other section but the Tree and the Log, each live open node whole, and each other node as one
line with its parent and Determination (a moved task: its status file whole). `tree.py show
<task> <id>...` prints nodes whole, shelved fields put back.
If the file is still over the handoff budget afterwards, `shelve` says by how many tokens (and about how
many words), which nodes to shelve next, and what only `compact` or a hand edit can move.

A raise is only for what needs the author: a decision, a fact, or access only they
have. What a critic or a reviewer FINDS is work, so it lands in the tree, not in a
raise: the reviewer adds an open node, and the critic adds one or BACKTRACKS to the
node where the reasoning stopped holding (`backtrack <node>`, which withdraws that
node and everything under it, the way a correction does).

Usage:
    tree.py log <task> <kind> [args...] [--by author|agent:<session>] < body
                                                 append one log entry; --by says who composed an answer,
                                                     correct, accept or wrote text (quotes: `> ` lines, then `-- <source>`)
    tree.py log <task> wrote Goal|Background --by agent:<session>
                                                 record that a session composed the Goal or Background now in
                                                     the file (run after writing it; a later edit voids the mark)
    tree.py log <task> approve|own <ts|Goal|Background> --by author
                                                 the author approved an agent's text (it stays the agent's),
                                                     or confirmed a text as their own words (docs/author-marks.md).
                                                     Only `--by author` counts; an agent's or no mark is refused
    tree.py show <task>                          the tree, one line per node
    tree.py show <task> <id>... [--raw]          nodes whole, shelved fields put back; a moved task: the
                                                     folded section, children, what it replaced or was
                                                     replaced by, and the log entries naming it
                                                     (--raw: the section's lines as written)
    tree.py tag [<task>] <tag>                   every node of the task (or of all moved tasks) with the tag
    tree.py digest <task>                        the task as a session carries on from it
    tree.py add <task> <parent|-> <title> [< approach]   add an open node (a moved task: to its history)
    tree.py start <task> <node>                  mark an open node started (uncommitted; a moved task: in
                                                     the status file's Live tree)
    tree.py compact <task>                       move the log's past to the archive (refused for a moved task)
    tree.py splitlog <task>                      move the task file's whole `## Log` to its log file
    tree.py shelve <task> [<ids>]                move determined nodes' Approach,
                                                     Hypothesis and Determination to the archive
                                                     (refused for a moved task)
    tree.py status <task>                        write a history-format task's status file: its Live tree
                                                     and Raises, from the history and the log
    tree.py migrate <task>                       write an old task's history file (docs/history-format.md)
                                                     and merged log; the old files stay; refuses if a line would be lost
"""
import calendar
import contextlib
import hashlib
import os
import re
import select
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths as dfs_paths            # noqa: E402
import order as dfs_order            # noqa: E402
import review as dfs_review          # noqa: E402

# `parked` is an alternative not being pursued now: not determined, so it may be
# reopened, and neither it nor anything planned under it holds the task open.
# `started` is an open node a session has begun to change code for. It is written to the
# working copy and never committed as it is: the node's commit rules it. Every derivation
# reads it as `open` (`effective`); only `nd["status"]` and the web page tell it apart.
STATUSES = ("open", "started", "parked", "confirmed", "refuted")
DETERMINED = ("confirmed", "refuted")
# Who writes each kind is a convention the checker enforces only by shape; the
# runner, the agent, the critic and the author's passes each append their own.
KINDS = ("session", "end", "raise", "answer", "critic", "review", "correct", "backtrack",
         "accept", "delete", "draft", "ready", "pr", "settled", "held", "ux", "noux", "wrote", "approve", "own")
FIELDS = ("Parent", "Status", "Approach", "Hypothesis", "Evidence", "Determination",
          "Ask", "Corrects", "Prunes")
# Old names still read, as the field they became: determined nodes are history, so
# trees written before a rename keep them.
RENAMED = {"Plan": "Approach"}
# The critic's cadence. The environment override exists for trial runs, where waiting
# five sessions to see the critic once is most of the cost of trying it. Neither review
# rounds nor work sessions without the author have a limit of their own: some tasks
# need extensive review, and the sessions a chain or work is given (its cap) are the
# backstop for a loop, since every fix to a review's findings is a session.
CRITIC_EVERY = int(os.environ.get("DFS_CRITIC_EVERY", 5))     # work sessions between critic reviews

# The log kinds whose head may carry `by=author` or `by=agent:<session>`: who composed the text
# (see `voice`). `parse_log` takes the mark out of `args`, so `args[0]` and `args[1:2]` read as they did.
MARKED_KINDS = ("answer", "correct", "accept", "wrote", "approve", "own")
# The sections of the task file whose author is recorded, by a `wrote` entry beside the file's text.
WRITTEN_SECTIONS = ("Goal", "Background")
BY_RE = re.compile(r"by=(author|agent:[^\s·]+)")

TS_RE = r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ"
LOG_HEAD = re.compile(r"^- (%s) · (\w+)((?: · [^\n]*)?)$" % TS_RE)
TAG_RE = dfs_paths.TAG_RE
# A task id, then a node id: `W13`, `W30@fx`; `W13.4`, `W13.4@fx`, `W30@fx.2@fx`.
TASK_RE = r"[A-Za-z]+\d+(?:@%s)?" % TAG_RE
NODE_RE = r"%s\.\d+(?:@%s)?" % (TASK_RE, TAG_RE)
NODE_HEAD = re.compile(r"^### (%s)\.(\d+)(?:@(%s))? · (.*)$" % (TASK_RE, TAG_RE))
FIELD_RE = re.compile(r"^(%s):\s?(.*)$" % "|".join(FIELDS + tuple(RENAMED)))


def field_name(name):
    """The current name of a field, given it or an old one."""
    return RENAMED.get(name, name)


def split_id(nid):
    """(task, n, tag) of a node id, or None."""
    m = re.fullmatch(r"(%s)\.(\d+)(?:@(%s))?" % (TASK_RE, TAG_RE), nid or "")
    return (m.group(1), int(m.group(2)), m.group(3) or "") if m else None


def node_id(task, n, tag=""):
    return "%s.%d%s" % (task, n, "@" + tag if tag else "")


def order_key(nd):
    """Creation order where it is known: the default branch's nodes, then each tag's,
    each by number. Numbers on two tags were counted independently, so nothing here
    says which of two branches' nodes came first."""
    return (nd.get("tag", "") != "", nd.get("tag", ""), nd["n"])


# ── parts ────────────────────────────────────────────────────────────────────

def part_path(task, tag=""):
    """The file a branch with `tag` writes for `task`, in the task's item worktree when
    it has one."""
    return dfs_paths.task_items(task) / (("%s.md" % task) if not tag else "%s/%s.md" % (task, tag))


def archive_part(task, tag=""):
    base = dfs_paths.task_state(task) / "archive" / "items"
    return base / (("%s.md" % task) if not tag else "%s/%s.md" % (task, tag))


def log_part(task, tag=""):
    """The file a branch with `tag` writes the log of `task` to, beside its part: a plain
    read of the part does not show the log, and `load` merges it back."""
    return dfs_paths.task_items(task) / (("%s.log.md" % task) if not tag else "%s/%s.log.md" % (task, tag))


def part_of(rel):
    """(task, tag) for a path relative to `items/` or `archive/items/`, or None:
    `W13.md` -> (W13, ""), `W13/fx.md` -> (W13, fx). A name starting `_` is a
    template, not a task."""
    parts = Path(rel).parts
    if len(parts) == 1 and re.fullmatch(r"(%s)\.md" % TASK_RE, parts[0]):
        return parts[0][:-3], ""
    if len(parts) == 2 and re.fullmatch(TASK_RE, parts[0]) \
            and re.fullmatch(r"(%s)\.md" % TAG_RE, parts[1]):
        return parts[0], parts[1][:-3]
    return None


def part_tags(task, base=None):
    """The tags `task` has a part for under `base` (default `items/`), default first."""
    base = base or dfs_paths.task_items(task)
    tags = [""] if (base / ("%s.md" % task)).exists() else []
    d = base / task
    if d.is_dir():
        tags += sorted(p.stem for p in d.glob("*.md") if part_of("%s/%s" % (task, p.name)))
    return tags


def missing_in_worktree(task):
    """The worktree `task` is worked in when it has no part of the task though this
    checkout's `items/` has the task file, else None: everything reads the task from its
    worktree, so it would look like a tree with no nodes yet."""
    wt = dfs_paths.worktree(task)
    if wt is None or part_tags(task) or not (dfs_paths.items() / ("%s.md" % task)).is_file():
        return None
    return wt


def task_ids():
    """Every task with a part on disk: a top-level file, a directory of branch parts,
    or both."""
    out = set()
    for p in dfs_paths.items().glob("*"):
        rel = p.name if p.is_file() else None
        if rel and part_of(rel):
            out.add(part_of(rel)[0])
        elif p.is_dir() and re.fullmatch(TASK_RE, p.name) and part_tags(p.name):
            out.add(p.name)
    # A task never committed on the default branch is carried into its worktree and
    # leaves this checkout, so the worktrees are listed too (by their own task only:
    # the rest of a worktree's items are stale copies).
    try:
        wts = [d.name for d in dfs_paths.worktrees().iterdir()]
    except OSError:
        wts = []
    out.update(t for t in wts if re.fullmatch(TASK_RE, t) and dfs_paths.worktree(t) and part_tags(t))
    return sorted(out)


def _ids_in(names):
    return {(part_of(n) or (n,))[0] for n in names if part_of(n) or re.fullmatch(TASK_RE, n)}


def worktree_task_ids():
    """Every task id with a file in some item worktree's `.dfs/items`, its own or one a
    session created there. Inside an item worktree, also every id the main checkout holds
    (committed or not, retired ones too) and every sibling worktree: a session there
    creates tasks, and none of these are in its own `.dfs`. Only for keeping ids apart: a
    worktree's copy of a task this checkout has deleted is stale, so these are not listed
    as tasks."""
    out = set()
    states = list(dfs_paths.worktree_states())
    main = dfs_paths.main_root()
    if main != dfs_paths.work_root():
        mstate = main / dfs_paths.STATE_DIR_NAME
        states.append(mstate)
        try:
            states += sorted(d / dfs_paths.STATE_DIR_NAME for d in (mstate / "worktrees").iterdir()
                             if (d / ".git").exists())
        except OSError:
            pass
        for base in ("deleted", "archived"):
            d = mstate / "archive" / base / "items"
            try:
                out |= _ids_in(p.name for p in d.iterdir())
            except OSError:
                pass
    for st in states:
        try:
            out |= _ids_in(p.name for p in (st / "items").iterdir())
        except OSError:
            continue
    return out


def exists(task):
    return bool(part_tags(task))


def path_for(task):
    """The file THIS branch writes for `task`: what a session edits and commits.
    A task worked in an item worktree is written there, untagged, whatever this checkout has
    out (a detached HEAD during the author's rebase must not stop a raise being logged).
    Raises dfs_paths.NoBranch on a detached HEAD otherwise."""
    return part_path(task, "" if dfs_paths.worktree(task) else dfs_paths.branch_tag())


def part_files(task):
    """Every part of `task` on disk, default first: what a session reads."""
    return [part_path(task, tag) for tag in part_tags(task)]


def home_path(task):
    """The part holding the task's Goal: the default part if it has one, else the
    first part that does. What an editor opens when this branch has no part yet."""
    for p in part_files(task):
        if re.search(r"^## Goal\s*$", p.read_text(), re.M):
            return p
    files = part_files(task)
    return files[0] if files else part_path(task)


# ── parsing ──────────────────────────────────────────────────────────────────

SECTION_HEAD = re.compile(r"^## (\w[\w ]*)\s*$")


def split_sections(text):
    """(title line, {section name: body text}, [section names in order])."""
    title, sections, order, cur = "", {}, [], None
    for line in text.splitlines():
        if cur is None and line.startswith("# ") and not title:
            title = line
            continue
        m = SECTION_HEAD.match(line)
        if m:
            cur = m.group(1).strip()
            sections[cur] = []
            order.append(cur)
            continue
        if cur is not None:
            sections[cur].append(line)
    return title, {k: "\n".join(v).strip("\n") for k, v in sections.items()}, order


def parse_nodes(body, task, pre=None):
    """The nodes of a Tree section. Lines before the first node go to `pre`, so a
    re-render never drops what somebody wrote there."""
    nodes, cur = [], None
    for line in (body or "").splitlines():
        m = NODE_HEAD.match(line)
        if m and m.group(1) == task:
            tag = m.group(3) or ""
            cur = dict(id=node_id(task, int(m.group(2)), tag), n=int(m.group(2)), tag=tag,
                       title=m.group(4).strip(), fields={}, evidence=[], extra=[],
                       raw=[line])
            nodes.append(cur)
            continue
        if cur is None:
            if pre is not None:
                pre.append(line)
            continue
        cur["raw"].append(line)
        fm = FIELD_RE.match(line)
        if fm:
            cur["last"] = field_name(fm.group(1))
            if cur["last"] != "Evidence":
                cur["fields"][cur["last"]] = fm.group(2).strip()
            if cur["last"] == "Approach":
                cur["approach_lines"] = [fm.group(2).strip()]
            continue
        if cur.get("last") == "Evidence" and re.match(r"^\s*- ", line):
            cur["evidence"].append(line.strip()[2:].strip())
        elif line.strip() and cur.get("last") and cur["last"] != "Evidence":
            # A wrapped field value: joined to the field it continues.
            k = cur["last"]
            cur["fields"][k] = (cur["fields"].get(k, "") + " " + line.strip()).strip()
            if k == "Approach":
                cur["approach_lines"].append(line.rstrip())
        elif line.strip() and cur.get("last") == "Evidence" and cur["evidence"]:
            cur["evidence"][-1] += " " + line.strip()
        elif line.strip():
            cur["extra"].append(line)
    for nd in nodes:
        nd.pop("last", None)
        # The Approach keeps its line breaks for display (a bold label and its bullets), while
        # `fields["Approach"]` stays the one joined line every check reads.
        lines = nd.pop("approach_lines", None)
        if lines and len(lines) > 1 and nd["fields"].get("Approach"):
            nd["approach_text"] = "\n".join(l for l in lines if l.strip()).strip()
        while nd["raw"] and not nd["raw"][-1].strip():
            nd["raw"].pop()
        f = nd["fields"]
        nd["status"] = f.get("Status", "open").split()[0].lower() if f.get("Status") else "open"
        # The task is the tree's root, so a Parent naming it says what no Parent says:
        # a session writes `Parent: W13` on a top-level node often enough that refusing
        # it as a missing node only cost a refused commit and hid the node from the tree.
        nd["parent"] = None if f.get("Parent") == task else (f.get("Parent") or None)
    return nodes


def parse_log(body):
    entries, cur = [], None
    for line in (body or "").splitlines():
        m = LOG_HEAD.match(line)
        if m:
            args = [a.strip() for a in m.group(3).split(" · ")[1:]] if m.group(3) else []
            by = ""
            if m.group(2) in MARKED_KINDS:
                marks = [a for a in args if a.startswith("by=")]
                args = [a for a in args if not a.startswith("by=")]
                by = marks[-1][3:] if marks and BY_RE.fullmatch(marks[-1]) else ""
            cur = dict(ts=m.group(1), kind=m.group(2), args=args, body_lines=[],
                       head=line, by=by)
            entries.append(cur)
            continue
        if cur is not None:
            # Anything under an entry is its body, indented or not, so a re-render
            # never drops a line somebody forgot to indent.
            cur["body_lines"].append(line[2:] if line.startswith("  ") else line)
    for e in entries:
        while e["body_lines"] and not e["body_lines"][-1].strip():
            e["body_lines"].pop()
        e["body"] = "\n".join(e["body_lines"]).strip()
        e["text"] = "\n".join([e["head"]] + ["  " + b if b else "" for b in e["body_lines"]])
    return entries


def section_hash(text):
    """The hash a `wrote` entry keeps of a section's text, so an edit after it reads as unknown."""
    return hashlib.sha256((text or "").strip().encode()).hexdigest()[:16]


def _quote_blocks(text):
    """Every block of `> ` lines in a text, as {text, source}; the source is the `-- <source>`
    line right after the block, or "" when there is none."""
    lines, out, i = (text or "").splitlines(), [], 0
    while i < len(lines):
        if not lines[i].startswith(">"):
            i += 1
            continue
        j, words = i, []
        while j < len(lines) and lines[j].startswith(">"):
            words.append(re.sub(r"^> ?", "", lines[j]))
            j += 1
        source = lines[j][3:].strip() if j < len(lines) and lines[j].startswith("-- ") else ""
        if source:
            j += 1
        out.append(dict(text="\n".join(words).strip(), source=source))
        i = j
    return out


def parse_quotes(text):
    """The author's exact words inside an agent's text: a block of `> ` lines followed at once by
    `-- <source>` (a chat turn, a transcript line, a log entry). [{text, source}]. A block with no
    source is no quote: the reader cannot find the words, so they stay the agent's."""
    return [q for q in _quote_blocks(text) if q["source"] and q["text"]]


def voice_segments(text):
    """A text as the screen draws it, in order: [(kind, text, source)], kind `text` or `quote`. A
    quote is a block of `> ` lines with its `-- <source>` line (`parse_quotes`); a block with no source
    stays text, the agent's own."""
    lines, out, plain, i = (text or "").splitlines(), [], [], 0

    def flush():
        if "\n".join(plain).strip():
            out.append(("text", "\n".join(plain).strip("\n"), ""))
        plain.clear()
    while i < len(lines):
        if not lines[i].startswith(">"):
            plain.append(lines[i])
            i += 1
            continue
        j = i
        while j < len(lines) and lines[j].startswith(">"):
            j += 1
        source = lines[j][3:].strip() if j < len(lines) and lines[j].startswith("-- ") else ""
        words = "\n".join(re.sub(r"^> ?", "", l) for l in lines[i:j]).strip()
        if source and words:
            flush()
            out.append(("quote", words, source))
            i = j + 1
        else:
            plain.extend(lines[i:j])
            i = j
    flush()
    return out


def voiced_blocks(v, text):
    """What a screen draws for `text` composed as `v` (a `voice` result): [(role, text)], the role
    `author`, `agent` or `unknown` for the text itself, and for each sourced quote inside an agent's text
    a `quote` block (the author's exact words, drawn as theirs) then a `source` block saying where they
    are from. A paraphrase is the agent's however faithful, so only a sourced quote is the author's."""
    if v["who"] != "agent":
        return [(v["who"], (text or "").strip())]
    out = []
    for kind, words, source in voice_segments(text):
        out += [("quote", words), ("source", "the author's words, from " + source)] if kind == "quote" \
            else [("agent", words)]
    return out or [("agent", "")]


def with_quotes(text, quotes=()):
    """`text` with each quote, {text, source}, added as a `> ` block and its `-- <source>` line."""
    blocks = []
    for q in quotes or ():
        words, source = (q.get("text") or "").strip(), " ".join((q.get("source") or "").split())
        if not words or not source:
            raise ValueError("a quote of the author's words needs its text and its source "
                             "(a chat turn, a transcript line, a log entry)")
        blocks.append("\n".join("> " + l if l else ">" for l in words.splitlines()) + "\n-- " + source)
    return "\n\n".join([t for t in [(text or "").strip()] if t] + blocks)


def check_mark(by, text=""):
    """Refuse a mark a writer cannot stand behind: `by` is `author` or `agent:<session>` with a
    session, and an agent's text holds no block of `> ` lines without its `-- <source>` line
    (the author's quote must say where it is from). Returns `by` ("" for no mark)."""
    by = (by or "").strip()
    if by and not BY_RE.fullmatch("by=" + by):
        raise ValueError("`by` is `author` or `agent:<session>` (a session name with no spaces), not %r" % by)
    if by.startswith("agent:") and any(not q["source"] for q in _quote_blocks(text)):
        raise ValueError("a quote of the author's words (`> ` lines) has no `-- <source>` line after it: "
                         "say where the words are from (a chat turn, a transcript line, a log entry), "
                         "or write them without the `> `, as the agent's own")
    return by


def _voice_of(by, text):
    """Who composed a text from its `by` mark: author, agent (with its session) or unknown. Only an
    agent's text has quotes, since all of an author's text is theirs."""
    if by == "author":
        return dict(who="author", session="", quotes=[])
    if by.startswith("agent:"):
        return dict(who="agent", session=by[6:], quotes=parse_quotes(text))
    return dict(who="unknown", session="", quotes=[])


def _passes(t, kind, target, text_hash=None):
    """The `approve` or `own` entries that name `target`: a log entry's timestamp, or a section's name with
    the hash of the text it was given on (so an edit after it no longer counts). Only an entry marked
    `by=author` counts: one marked `agent:<session>`, or with no mark, is ignored, so an agent cannot
    make a text the author's by writing `own` (a session can still type `--by author`: the mark is a claim)."""
    return [e for e in t["log"] if e["kind"] == kind and e["args"][:1] == [target]
            and e.get("by") == "author"
            and (text_hash is None or e["args"][1:2] == [text_hash])]


def voice(t, entry):
    """The one place that weighs a log entry's words: {who: author | agent | unknown, session,
    quotes: [{text, source}], approved, owned}. An entry with no mark reads unknown, which weighs as
    an agent's. It says who composed the text, not whose pass it is: an answer, a correction or an
    accept counts as the author's pass whoever wrote it (`author_marks`). An `approve` entry sets
    `approved` and changes nothing else: approval is often a skim. Only an `own` entry makes a text the
    author's (`owned`), for an older or unmarked one the author confirms as their own words."""
    v = _voice_of(entry.get("by", ""), entry.get("body", ""))
    owned = bool(_passes(t, "own", entry["ts"]))
    if owned:
        v = dict(who="author", session="", quotes=[])
    return dict(v, approved=bool(_passes(t, "approve", entry["ts"])), owned=owned)


def voice_of_section(t, name):
    """The same for a section of the task file (`Goal`, `Background`), from its last `wrote`
    entry. The entry keeps a hash of the text it wrote: a section edited by hand since, or with no
    entry, reads unknown. The quotes are read from the section's own text. An `own` or `approve`
    entry for the section counts only while the text still has the hash it was given on."""
    text = (t["sections"].get(name) or "").strip()
    if not text:
        return dict(_voice_of("", ""), approved=False, owned=False)
    h = section_hash(text)
    wrote = [e for e in t["log"] if e["kind"] == "wrote" and e["args"][:1] == [name]]
    v = _voice_of(wrote[-1]["by"], text) if wrote and wrote[-1]["args"][1:2] == [h] else _voice_of("", "")
    owned = bool(_passes(t, "own", name, h))
    if owned:
        v = dict(who="author", session="", quotes=[])
    return dict(v, approved=bool(_passes(t, "approve", name, h)), owned=owned)


def voice_label(v):
    """How a screen or a briefing names a `voice` result, in words that start with one of four
    fixed phrases (`author's words`, `agent text`, `approved agent text`, `unknown`) so a
    test or a reader can tell them apart. Approval never turns an agent's or an unknown text
    into the author's words, and the label says so."""
    if v["who"] == "author":
        return "author's words" + (" (confirmed by the author as their own)" if v.get("owned") else "")
    if v["who"] == "agent":
        by = "written for the author by session %s" % v["session"]
        if v.get("approved"):
            return "approved agent text, %s (the author approved it; it still weighs as an agent's)" % by
        return "agent text, %s" % by
    if v.get("approved"):
        return "unknown origin, approved (it still weighs as an agent's text)"
    return "unknown origin (written before marks; it weighs as an agent's text)"


def voice_mark(v):
    """The line a screen puts over a text: a glyph that tells the three apart without colour (◆ the
    author's words, ◇ an agent's, ? unknown), then `voice_label`."""
    return "%s %s" % ({"author": "◆", "agent": "◇"}.get(v["who"], "?"), voice_label(v))


def voice_of_entry(t, ts):
    """`voice` of the answer, correction or accept logged at `ts`, with its `kind`, or None."""
    e = next((e for e in t["log"] if e["ts"] == ts and e["kind"] in ("answer", "correct", "accept")), None)
    return dict(voice(t, e), kind=e["kind"], ts=ts) if e else None


def parse(text, task):
    title, sections, order = split_sections(text)
    name = re.sub(r"^#\s*\S+\s*·\s*", "", title).strip()
    pre = []
    nodes = parse_nodes(sections.get("Tree", ""), task, pre)
    while pre and not pre[-1].strip():
        pre.pop()
    return dict(task=task, title=title, name=name, sections=sections, order=order,
                goal=sections.get("Goal", "").strip(), nodes=nodes,
                tree_pre="\n".join(pre).strip("\n"),
                log=parse_log(sections.get("Log", "")))


def archive_path(task):
    """This branch's archive part for `task`."""
    return archive_part(task, dfs_paths.branch_tag())


ARCHIVE_LOG = "**Log**:"


def archived_log(archive):
    """The log entries an archive holds: whatever follows a `**Log**:` line, up to the
    next heading or bold line that starts a line. An entry's body is indented, so a
    `**` inside one does not end the block."""
    keep, on = [], False
    for line in (archive or "").splitlines():
        if line.startswith(("#", "**")):
            on = line.strip() == ARCHIVE_LOG
        elif on:
            keep.append(line)
    return parse_log("\n".join(keep))


# The fields a determined node may move to the archive, and what it leaves behind.
SHELVED = ("Approach", "Hypothesis", "Determination")
SHELF_STUB = "archived."
# A Determination is read from the task file alone by anything that skips `load`, so what
# it leaves behind keeps its first clause: `<clause> (archived.)`.
DET_TAIL = " (%s)" % SHELF_STUB
DET_CLAUSE = 100


def shelf_stub(field, text):
    """What `field` leaves in the task file when `text` moves to the archive: `archived.`,
    and for a Determination its first clause (up to a `;`, a `,` or the first sentence's
    end, at most DET_CLAUSE characters cut at a word) then `(archived.)`. The same text
    always gives the same stub, which is how `check.py` knows one is honest."""
    if field != "Determination":
        return SHELF_STUB
    flat = " ".join((text or "").split())
    clause = re.match(r"(.*?)(?:[;,]|\.(?:\s|$)|$)", flat).group(1).rstrip(" :")
    if len(clause) > DET_CLAUSE:
        clause = clause[:DET_CLAUSE].rsplit(" ", 1)[0]
    return clause + DET_TAIL


def is_stub(field, value):
    """Whether a task file's `value` for `field` is what `shelf_stub` leaves."""
    v = (value or "").strip()
    return v == SHELF_STUB or (field == "Determination" and v.endswith(DET_TAIL))
ARCHIVE_FIELD = re.compile(r"^\*\*(%s) (%s)\*\*: (.*)$"
                           % (NODE_RE, "|".join(SHELVED + tuple(RENAMED))))


def archived_fields(archive):
    """{node id: {field: text}} for every `**<id> Approach**: <text>` line an archive
    holds. The latest line for a field wins, since the archive only grows."""
    out = {}
    for line in (archive or "").splitlines():
        m = ARCHIVE_FIELD.match(line.rstrip())
        if m:
            out.setdefault(m.group(1), {})[field_name(m.group(2))] = m.group(3).strip()
    return out


def with_archive(t, archive):
    """`t` with the archive's log entries merged into its log, by time, each once, and
    each shelved Approach or Hypothesis put back in place of its stub. A field put back is
    named in the node's `from_archive`, so a reader can say where the words came from."""
    held = archived_fields(archive)
    for nd in t["nodes"]:
        for k, v in held.get(nd["id"], {}).items():
            if is_stub(k, nd["fields"].get(k)):
                nd["fields"][k] = v
                nd.setdefault("from_archive", set()).add(k)
    have = {e["text"].rstrip() for e in t["log"]}
    old = []
    for e in archived_log(archive):
        # Once, even when the archive holds an entry twice (a hand-resolved merge).
        if e["text"].rstrip() not in have:
            have.add(e["text"].rstrip())
            old.append(dict(e, archived=True))
    t["log"] = sorted(old + t["log"], key=lambda e: e["ts"])
    return t


def with_log_file(t, text):
    """`t` with the entries of its log file (`log_part`) merged into its log by time, each
    once: an entry the part still holds, or the archive moved, is not counted twice."""
    if text and text.strip():
        have = {e["text"].rstrip() for e in t["log"]}
        new = []
        for e in parse_log(text):
            if e["text"].rstrip() not in have:
                have.add(e["text"].rstrip())
                new.append(e)
        t["log"] = sorted(t["log"] + new, key=lambda e: e["ts"])
    return t


def history_part(task, tag=""):
    """The history file of a branch's part of `task`, beside its part (docs/history-format.md)."""
    p = log_part(task, tag)
    return p.with_name(p.name[:-len(".log.md")] + ".history.md")


def with_history(t, history, logtext=""):
    """`t`, the parse of a new-format task's status file, with its nodes read from the history
    file and its log from the log file alone (migration merged the archive and the old `## Log`
    into it, so neither is read). The nodes keep the shape `parse_nodes` gives, with the
    history's own `tags`, `supersedes` and `text` beside. `started` is a mark of the status
    file alone: an open node it marks `started` there reads as `started` here."""
    import taskhistory
    marks = {nd["id"] for name in ("Live tree", "Tree")
             for nd in parse_nodes(t["sections"].get(name, ""), t["task"]) if nd["status"] == "started"}
    t["nodes"] = taskhistory.parse(history, t["task"])["nodes"]
    for nd in t["nodes"]:
        if nd["status"] == "open" and nd["id"] in marks:
            nd["status"] = "started"
            nd["fields"]["Status"] = "started"
    t["log"] = []
    t["new_format"] = True
    return with_log_file(t, logtext)


def combine(task, parts, here=None):
    """One task from its parts, `[(tag, text, archive text, log text, history text)]` (the last
    two optional; a history of None is an old-format part): every part's nodes, the
    logs merged by time, and the Goal and sections from the default part if it has a
    Goal, else from the first part that does. `here` is the reading branch's tag, which
    the frontier puts first; `t["parts"]` keeps each part as parsed."""
    parsed = {}
    for tag, text, arc, *more in parts:
        hist = more[1] if len(more) > 1 else None
        if hist is not None:
            parsed[tag] = with_history(parse(text or "", task), hist, more[0])
        else:
            parsed[tag] = with_log_file(with_archive(parse(text or "", task), arc or ""),
                                        more[0] if more else "")
        parsed[tag]["part"] = tag
    tags = sorted(parsed, key=lambda g: (g != "", g))
    home = next((g for g in tags if parsed[g]["goal"]), tags[0] if tags else None)
    t = dict(parsed[home]) if home is not None else parse("", task)
    t["nodes"] = [nd for g in tags for nd in parsed[g]["nodes"]]
    # Not de-duplicated across parts: two branches can each log a `session · work` in
    # the same second, and those are two sessions.
    t["log"] = sorted((e for g in tags for e in parsed[g]["log"]), key=lambda e: e["ts"])
    t.update(parts=parsed, home=home, here=here)
    return t


_reading = dfs_paths.reading         # shared, so `dfs_paths.worktree` keeps its answers in the same scope


@contextlib.contextmanager
def read_scope():
    """Inside it, `load` parses each task once and hands every caller the same tree. For a
    pass that only READS many tasks and asks for each several times (`state.full()` loads
    every task six times over): the caller must not edit what `load` returns. The scope is
    per thread, so a request thread's pass never feeds another's, and it ends with the
    block, so a later call reads the files afresh."""
    outer = getattr(_reading, "memo", None)
    if outer is None:
        _reading.memo = {}
    try:
        yield
    finally:
        if outer is None:
            _reading.memo = None


def scoped(name, t, compute):
    """`compute()` for the tree `t`, kept for the rest of the `read_scope` when `t` is a tree that
    scope loaded (so it is not edited), and computed afresh otherwise. One pass asks
    `effective`, `frontier` and `status_of` of each tree many times over."""
    memo = getattr(_reading, "memo", None)
    base = (t["task"], t.get("here"))
    if memo is None or memo.get(base) is not t:
        return compute()
    key = (name,) + base
    if key not in memo:
        memo[key] = compute()
    return memo[key]


def load(task, here=None):
    """The task as every reader should see it: every part, with each log's archived
    past merged back in. `here` defaults to this checkout's tag (None if detached)."""
    def read(p):
        return p.read_text() if p.exists() else ""

    def read_history(g):        # None for an old-format part: the file's existence says which
        p = history_part(task, g)
        return p.read_text() if p.exists() else None
    if here is None:
        here = dfs_paths.branch_tag_or_none()
    memo = getattr(_reading, "memo", None)
    if memo is not None and (task, here) in memo:
        return memo[(task, here)]
    tags = part_tags(task)
    t = combine(task, [(g, read(part_path(task, g)), read(archive_part(task, g)),
                        read(log_part(task, g)), read_history(g)) for g in tags], here)
    if memo is not None:
        memo[(task, here)] = t
    return t


def new_part(task, name=""):
    """A part for a branch that has not written to `task` yet: nodes and log only, the
    Goal stays in the part that has it."""
    return "# %s%s\n\n## Tree\n" % (task, " · " + name if name else "")


def ensure_part(task):
    """This branch's part of `task`, created if the task exists elsewhere."""
    p = path_for(task)
    if not p.exists():
        if not exists(task):
            raise FileNotFoundError(part_path(task))
        p.parent.mkdir(parents=True, exist_ok=True)
        dfs_paths.write_atomically(p, new_part(task, load(task)["name"]))
    return p


def next_node_id(t, tag=None):
    """One past the highest number `tag` (default this branch's) has used in `t`."""
    tag = dfs_paths.branch_tag() if tag is None else tag
    used = [nd["n"] for nd in t["nodes"] if nd.get("tag", "") == tag]
    used += [split_id(i)[1] for i in deleted_ids(t) if split_id(i) and split_id(i)[2] == tag]
    return node_id(t["task"], max(used, default=0) + 1, tag)


def deleted_ids(t):
    """The node ids the author has deleted (`delete_node`), which no number is reused for."""
    return {a for e in t["log"] if e["kind"] == "delete" for a in e["args"]}


def log_cutoff(log):
    """The author's last word: log entries before it may move to the archive."""
    return max((e["ts"] for e in log if e["kind"] in ("answer", "correct", "accept")),
               default="")


def _this_part_log(task):
    """(task file path, its parsed text, log file path, the log file's text) for this
    branch's part of `task`."""
    p = path_for(task)
    tag = "" if dfs_paths.worktree(task) else dfs_paths.branch_tag()
    lp = log_part(task, tag)
    return p, parse(p.read_text(), task), lp, (lp.read_text() if lp.exists() else "")


def _log_file_text(task, entries):
    """A log file: its title line, then the entries as they are, each after a blank line."""
    return "# %s · log\n" % task + "".join("\n" + e["text"].rstrip() + "\n" for e in entries)


def refuse_history(task, what):
    """ValueError when this branch's part of `task` has a history file. `load` reads such a
    part's log from its log file alone and never reads the archive, so what `compact` or
    `shelve` moved there would vanish from every count; the history is never trimmed, and
    the status file holds no log and no settled node, so there is nothing for them to move."""
    tag = "" if dfs_paths.worktree(task) else dfs_paths.branch_tag()
    if history_part(task, tag).exists():
        raise ValueError("%s has a history file (%s): `%s` has nothing to move there, since the "
                         "history is never trimmed and the status file holds no log or settled node"
                         % (task, dfs_paths.rel(history_part(task, tag)), what))


def compact(task):
    """Move every entry of this branch's part's log, whether still in the task file or in
    its log file, that is older than the author's last word to the END of the archive,
    verbatim, under a new `**Log**:` line. Returns how many moved."""
    refuse_history(task, "compact")
    p, t, lp, ltext = _this_part_log(task)
    a = archive_path(task)
    if not p.exists():
        return 0
    arc = a.read_text() if a.exists() else ""
    cut = log_cutoff(load(task)["log"])
    in_log = parse_log(ltext)
    move = sorted((e for e in t["log"] + in_log if e["ts"] < cut), key=lambda e: e["ts"])
    if not move:
        return 0
    t["log"] = [e for e in t["log"] if e["ts"] >= cut]
    a.parent.mkdir(parents=True, exist_ok=True)
    # ⚠ The archive first, the files second: a kill between them leaves the moved
    # entries in both, and the next call moves them again (duplicated, never lost).
    dfs_paths.write_atomically(a, arc.rstrip("\n") + ("\n\n" if arc.strip() else "")
                               + ARCHIVE_LOG + "\n"
                               + "\n".join(e["text"].rstrip() for e in move) + "\n")
    if in_log:
        dfs_paths.write_atomically(lp, _log_file_text(task, [e for e in in_log if e["ts"] >= cut]))
    dfs_paths.write_atomically(p, render(t))
    return len(move)


def split_log(task):
    """Move the whole `## Log` of this branch's part of `task`, verbatim, to its log file
    (`log_part`), and drop the section from the task file. Returns how many entries moved.
    `load` reads the same entries before and after. A Log with text that is no entry has
    nowhere to go in the file, so it is refused."""
    p, t, lp, ltext = _this_part_log(task)
    if not p.exists() or "Log" not in t["order"]:
        return 0
    body = t["sections"].get("Log", "")
    if len(body.strip()) and not t["log"]:
        raise ValueError("the Log of %s holds text that is no entry; move it by hand" % p.name)
    have = {e["text"].rstrip() for e in parse_log(ltext)}
    entries = sorted(parse_log(ltext) + [e for e in t["log"] if e["text"].rstrip() not in have],
                     key=lambda e: e["ts"])
    if entries:
        lp.parent.mkdir(parents=True, exist_ok=True)
        # ⚠ The log file first, the task file second: a kill between the two leaves the
        # entries in both, which `load` counts once, and the next call finishes the move.
        dfs_paths.write_atomically(lp, _log_file_text(task, entries))
    n = len(t["log"])
    t["order"] = [name for name in t["order"] if name != "Log"]
    t["log"] = []
    dfs_paths.write_atomically(p, render(t))
    return n


def _unfield(raw, key, stub=SHELF_STUB):
    """`raw` with the `key:` line and its continuation lines replaced by the stub."""
    out, skipping = [], False
    for line in raw:
        fm = FIELD_RE.match(line)
        if fm:
            skipping = field_name(fm.group(1)) == key
            if skipping:
                out.append("%s: %s" % (key, stub))
                continue
        elif skipping and line.strip():
            continue
        out.append(line)
    return out


def _shelvable(nd):
    """(field, text, stub) for each field of a determined node that `shelve` would move."""
    out = []
    for k in SHELVED:
        v = nd["fields"].get(k)
        stub = shelf_stub(k, v)
        # A Determination no longer than its stub saves nothing: left in place.
        if v and not is_stub(k, v) and (k != "Determination" or len(stub) < len(" ".join(v.split()))):
            out.append((k, v, stub))
    return out


def shelve_report(task):
    """What is left to do when the task file is still over the handoff budget, as a list of
    lines (empty when it is under). `check.py` refuses any commit that GROWS a file over the
    budget, so a commit that adds a node to this file must shrink it by at least that much
    more. The size is the check's own count: characters // 4. Words are estimated at the
    file's own words per character. Lists what `shelve` could still move, biggest first,
    then what only a hand edit or `compact` can: Evidence of determined nodes, old log
    entries, the Background."""
    import state as dfs_state   # state imports this module, so not at the top
    p = path_for(task)
    if not p.exists():
        return []
    text = p.read_text()
    budget = dfs_state.FILE_CEILING
    tokens = len(text) // 4
    if tokens <= budget:
        return []
    over = tokens - budget
    words = round(over * 4 * len(text.split()) / max(len(text), 1))
    t = parse(text, task)
    tok = lambda chars: max(chars // 4, 1)
    lines = ["%s is ~%s tokens, still ~%s over the %s budget (about %s words). The check refuses "
             "any commit that grows it, so a commit that adds a node must also shrink it by "
             "that node's size." % (dfs_paths.rel(p), f"{tokens:,}", f"{over:,}",
                                    f"{budget:,}", f"{words:,}")]
    nodes = [nd for nd in sorted(t["nodes"], key=order_key) if nd["status"] in DETERMINED]
    save = sorted(((sum(len(v) - len(stub) for _, v, stub in _shelvable(nd)), nd["id"])
                   for nd in nodes if _shelvable(nd)), reverse=True)
    if save:
        lines.append("Shelve next (about tokens saved): " + ", ".join(
            "%s %s" % (i, f"{tok(c):,}") for c, i in save[:8])
            + "\n  tree.py shelve %s %s" % (task, " ".join(i for _, i in save[:8])))
    else:
        lines.append("No determined node has an Approach, Hypothesis or Determination left to shelve.")
    ev = sorted(((len(nd["fields"].get("Evidence", "")), nd["id"]) for nd in nodes
                 if nd["fields"].get("Evidence", "") not in ("", SHELF_STUB)), reverse=True)
    if ev and tok(ev[0][0]) > 0:
        lines.append("Evidence moves by hand to the archive under a `**<id> Evidence**:` heading: "
                     + ", ".join("%s %s" % (i, f"{tok(c):,}") for c, i in ev[:5]))
    cut = log_cutoff(t["log"])
    old = sum(len(e["text"]) for e in t["log"] if e["ts"] < cut)
    if old:
        lines.append("`tree.py compact %s` would move ~%s tokens of old log entries."
                     % (task, f"{tok(old):,}"))
    if t["log"]:
        lines.append("`tree.py splitlog %s` would move all ~%s tokens of its Log to its log file."
                     % (task, f"{tok(sum(len(e['text']) for e in t['log'])):,}"))
    bg = len(t["sections"].get("Background", ""))
    if bg:
        lines.append("The Background is ~%s tokens." % f"{tok(bg):,}")
    return lines


def shelve(task, ids=()):
    """Move the Approach, Hypothesis and Determination of determined nodes (all of them, or
    `ids`) to the END of the archive, verbatim, each as one `**<id> <field>**: <text>` line,
    and leave `<field>: archived.` in the task file (`shelf_stub`: a Determination keeps its
    first clause). Returns how many fields moved."""
    refuse_history(task, "shelve")
    p, a = path_for(task), archive_path(task)
    t = parse(p.read_text() if p.exists() else "", task)
    arc = a.read_text() if a.exists() else ""
    unknown = set(ids) - {nd["id"] for nd in t["nodes"]}
    if unknown:
        raise ValueError("no node %s in %s, the part this branch writes; a node is "
                         "shelved on the branch that made it"
                         % (", ".join(sorted(unknown)), dfs_paths.rel(p)))
    moved = []
    for nd in sorted(t["nodes"], key=order_key):
        if ids and nd["id"] not in ids:
            continue
        if nd["status"] not in DETERMINED:
            if ids:
                raise ValueError("%s is %s; only a determined node is history"
                                 % (nd["id"], nd["status"]))
            continue
        for k, v, stub in _shelvable(nd):
            moved.append("**%s %s**: %s" % (nd["id"], k, v))
            nd["raw"] = _unfield(nd["raw"], k, stub)
    if not moved:
        return 0
    a.parent.mkdir(parents=True, exist_ok=True)
    # ⚠️ The archive first, the task file second, as in `compact`: a kill between the two
    # leaves the moved text in both, and the next call moves it again (duplicated, never lost).
    dfs_paths.write_atomically(a, arc.rstrip("\n") + ("\n\n" if arc.strip() else "")
                               + "\n\n".join(moved) + "\n")
    dfs_paths.write_atomically(p, render(t))
    return len(moved)


# ── rendering ────────────────────────────────────────────────────────────────

def render(t):
    """The file, canonical: sections in their order, nodes by number, log by time."""
    out = [t["title"] or "# %s" % t["task"], ""]
    names = list(t["order"])
    # Goal only where it already is: a branch's part carries nodes and log alone.
    # No `## Log` unless the file has one: new entries go to the log file (`log_part`).
    for must in (("Goal",) if not t["order"] else ()) + ("Tree",):
        if must not in names:
            names.append(must)
    for name in names:
        out += ["## %s" % name, ""]
        if name == "Tree":
            if t.get("tree_pre"):
                out += [t["tree_pre"], ""]
            for nd in sorted(t["nodes"], key=order_key):
                out += nd["raw"] + [""]
        elif name == "Log":
            for e in sorted(t["log"], key=lambda e: e["ts"]):
                out += [e["text"]]
            out += [""]
        else:
            body = t["sections"].get(name, "")
            out += ([body, ""] if body else [])
    return "\n".join(out).rstrip() + "\n"


def now_ts():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _ts_after(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(
        calendar.timegm(time.strptime(ts, "%Y-%m-%dT%H:%M:%SZ")) + 1))


def make_entry(ts, kind, args=(), body=""):
    head = "- %s · %s%s" % (ts, kind, "".join(" · %s" % a for a in args if a != ""))
    return parse_log("\n".join(
        [head] + ["  " + b if b.strip() else "" for b in (body or "").strip("\n").splitlines()]))[0]


# The page that answers a raise is named on a line of its own in the raise: `Answer with:
# .dfs/artefacts/<name>.html`. A raise may name other pages to look at; only this one can
# answer it (web.py's `/artefact-state/<name>`).
ANSWER_PAGE = re.compile(r"^[ \t]*Answer with:[ \t]*(?:\.dfs/)?(?:artefacts/)?([0-9A-Za-z][0-9A-Za-z._-]*\.html)",
                         re.I | re.M)


# Every HTML page a raise names: by its artefacts path, or by a bare <uuid>.html (the web page links both).
PAGE_REF = re.compile(r"(?:artefacts/([0-9A-Za-z][0-9A-Za-z._-]*\.html)"
                      r"|\b([0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\.html))", re.I)


def named_pages(body):
    """The HTML pages a raise's text names, as file names."""
    return {m.group(1) or m.group(2) for m in PAGE_REF.finditer(body or "")}


def answer_page(body):
    """The file name of the page a raise names as its answer (`Answer with:`), else None."""
    m = ANSWER_PAGE.search(body or "")
    return m.group(1) if m else None


# A page is interactive when it has a control and a handler that answers it: a button
# nothing listens to is a picture. A floor, not a proof of a good page (check.py uses
# the same two for a Hypothesis's page).
_TAGS = "input|button|select|textarea|details"
CONTROL = re.compile(r"<(?:%s)\b|createElement\(\s*['\"](?:%s)['\"]" % (_TAGS, _TAGS), re.I)
HANDLER = re.compile(r"addEventListener\s*\(|\bon(?:click|input|change|submit|toggle|key\w+|"
                     r"pointer\w+|mouse\w+|focus|select)\s*=", re.I)


# The template's own options ("Take the first option: ..."): a page that still carries them
# would send the author a placeholder as their answer.
PLACEHOLDER_OPTION = re.compile(r"value=\"Take the (?:first|second) option: what it commits the work to\.\"")


def has_placeholder_option(page):
    return bool(PLACEHOLDER_OPTION.search(page))


# The button that sends the answer: a text box and a handler alone leave the author nothing to press.
SUBMIT_BUTTON = re.compile(r"<button\b|<input\b[^>]*\btype\s*=\s*[\"']?(?:submit|button)\b"
                           r"|createElement\(\s*['\"]button['\"]", re.I)


_COMMENT = re.compile(r"<!--.*?-->", re.S)


def has_submit_button(page):
    # A button inside an HTML comment is not on the page.
    return bool(SUBMIT_BUTTON.search(_COMMENT.sub("", page)))


# Any button is not a send button: a page's own buttons may only pick an option. The button that
# sends is the one the template's answer form carries, found by its id.
SEND_ID = "dfs-send"
RULE_IDS = ("dfs-correct",)


def has_send_button(page, ids):
    """Whether every id is a `<button id=...>` outside HTML comments that the page's script
    also uses (a second mention of the id), so the button is wired to something."""
    live = _COMMENT.sub("", page)
    return all(re.search(r"<button\b[^>]*\bid\s*=\s*[\"']?%s\b" % re.escape(i), live, re.I)
               and live.count(i) >= 2 for i in ids)


def can_answer(page):
    """Whether a page has a form that records an answer to a raise: a control, a handler,
    a submit button, and the route and field the answer is posted with."""
    return ("/artefact-state/" in page and bool(re.search(r"\banswer\b", page))
            and bool(CONTROL.search(page)) and bool(HANDLER.search(page))
            and has_submit_button(page) and has_send_button(page, (SEND_ID,)))


# ⚠ In the logs of 2026-10-09 to 2026-10-28, 25 of 97 `review · issues` and 4 of 14
# `critic · issues` entries named no node ("none", "No nodes added, no backtrack"), so
# the review tally read 97 issues where 72 had any, and the task read as reopened with
# nothing to do. The id is what makes an `issues` verdict a finding. It must be an id
# of THIS task (`W113.4`): the looser `[A-Za-z]+\d+.\d+` also took `v2.5` or `kiro2.24`.
def finding_id(task):
    return re.compile(r"\b%s(?:@[a-z][a-z0-9]*(?:-[a-z0-9]+)*)?\.\d+\b" % re.escape(task))


def write_log_entry(task, entry):
    """Append one parsed entry to this branch's log file, at its end, creating it with a
    title line. The log only grows, so nothing already in the file is rewritten."""
    p = log_part(task, "" if dfs_paths.worktree(task) else dfs_paths.branch_tag())
    old = p.read_text() if p.exists() else "# %s · log\n" % task
    p.parent.mkdir(parents=True, exist_ok=True)
    dfs_paths.write_atomically(p, old.rstrip("\n") + "\n\n" + entry["text"].rstrip() + "\n")


def _pass_target(task, kind, args):
    """The args of an `approve` or `own` entry: one target, which is a log entry of the author's side
    (answer, correct, accept) by its timestamp, or a section (`Goal`, `Background`), to which the hash of
    its text now is added. Refused when the target is not there."""
    if len(args) != 1:
        raise ValueError("`%s` takes one target: the timestamp of an answer, correction or accept, "
                         "or Goal or Background" % kind)
    t = load(task)
    if args[0] in WRITTEN_SECTIONS:
        text = (t["sections"].get(args[0]) or "").strip()
        if not text:
            raise ValueError("%s has no %s to %s" % (task, args[0], kind))
        return [args[0], section_hash(text)]
    if not any(e["ts"] == args[0] and e["kind"] in ("answer", "correct", "accept") for e in t["log"]):
        raise ValueError("%s has no answer, correction or accept at %r to %s" % (task, args[0], kind))
    return args


def append_log(task, kind, args=(), body="", at=None, by=None, quotes=None):
    """Append one entry, keyed by a timestamp later than every other in this file,
    and re-render: the Log section is found by name, wherever it is. `at` is the time the
    entry records (`YYYY-MM-DDTHH:MM:SSZ`) when that is not now: the runner's `end` of a session
    says when the session stopped, not when its process exited. `by` marks who composed the text
    of an answer, correction, accept or `wrote` entry: `author`, or `agent:<session>` (with
    `quotes`, [{text, source}], the author's exact words, added to the body as `> ` blocks); with
    none the text reads unknown, which weighs as an agent's. The mark never changes whose pass it is."""
    if at is not None and not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", at):
        raise ValueError("a log time is YYYY-MM-DDTHH:MM:SSZ, not %r" % at)
    if kind not in KINDS:
        raise ValueError("unknown log kind %r (one of %s)" % (kind, ", ".join(KINDS)))
    by = check_mark(by, body)
    if (by or quotes) and kind not in MARKED_KINDS:
        raise ValueError("only %s entries record who composed their text, not %r"
                         % (", ".join(MARKED_KINDS), kind))
    if quotes and not by.startswith("agent:"):
        raise ValueError("quotes of the author's words belong in an agent's text: give `by=agent:<session>`")
    if kind == "wrote" and (not by or list(args[:1]) not in [[n] for n in WRITTEN_SECTIONS] or len(args) not in (1, 2)):
        raise ValueError("`wrote` takes a section (%s) and `by`: `tree.py log <task> wrote Background --by agent:<session>`, "
                         "run after the text is written (its hash is added, and a later edit voids the mark)"
                         % ", ".join(WRITTEN_SECTIONS))
    if kind == "wrote" and len(args) == 1:
        text = (load(task)["sections"].get(args[0]) or "").strip()
        if not text:
            raise ValueError("%s has no %s to record: write the text in the task file first, then log `wrote`"
                             % (task, args[0]))
        args = [args[0], section_hash(text)]
    body = with_quotes(body, quotes) if quotes else body
    check_mark(by, body)
    if kind in ("approve", "own"):
        if by != "author":
            raise ValueError("`%s` is the author's: write it with `by=author` (`--by author`), not %s. An agent "
                             "cannot approve a text or confirm it as the author's own words"
                             % (kind, "`by=" + by + "`" if by else "with no mark"))
        args = _pass_target(task, kind, list(args))
    if by:
        args = list(args)
        args.insert(1 if kind == "wrote" else len(args), "by=" + by)
    if kind in ("critic", "review") and list(args[:1]) == ["issues"] and not finding_id(task).search(body):
        raise ValueError("a %s `issues` verdict names no node: a finding is a node (added, "
                         "backtracked or raised), written as its id such as %s.1. With none, "
                         "the verdict is `ok`, and any lesser point goes in its body"
                         % (kind, task))
    page = answer_page(body) if kind == "raise" else None
    if kind == "raise" and named_pages(body) - {page}:
        raise ValueError("the raise names %s, which is not its answer page: a page a raise names must be "
                         "the one `Answer with:` page, which has the submit button, so draw it into that "
                         "page (a screenshot may be a .png)" % ", ".join(sorted(named_pages(body) - {page})))
    if page and not dfs_paths.artefact_file(page).is_file():
        raise ValueError("the raise says to answer with %s, which is not in %s"
                         % (page, dfs_paths.rel(dfs_paths.artefacts())))
    if page and has_placeholder_option(dfs_paths.artefact_file(page).read_text(errors="replace")):
        raise ValueError("the raise says to answer with %s, whose options are still the template's "
                         "placeholders (\"Take the first option: ...\"): write the options as the "
                         "decisions the author chooses between" % page)
    if page and not can_answer(dfs_paths.artefact_file(page).read_text(errors="replace")):
        raise ValueError("the raise says to answer with %s, which cannot answer: the page needs a form, "
                         "a control, a submit button (a <button id=\"dfs-send\"> that the script uses: "
                         "buttons that only pick an option do not send) and a handler that POSTs "
                         "{answer: <text>} to /artefact-state/<its file name> "
                         "(templates/_TEMPLATE_ANSWER.html's answer form does)" % page)
    if kind == "review" and args[:1] == ["issues"]:
        seen = load(task)
        if incomplete(seen) is None and not open_raises(seen):
            raise ValueError("a review's `issues` is for a finding put in the tree as an open node or "
                             "raised, and %s has neither: log `ok` once, with the minor findings in its "
                             "body, or add the node first" % task)
    carry_attachments(task, body)
    ensure_part(task)
    ts = at or now_ts()
    # Later than every entry of the TASK, not just of this part: an answer or a
    # correction names what it settles by timestamp, across parts.
    latest = max((e["ts"] for e in load(task)["log"]), default="")
    if ts <= latest:
        ts = _ts_after(latest)
    write_log_entry(task, make_entry(ts, kind, args, body))
    if kind == "accept":
        # The author taking the finished tree is as good as a passing review: the item's
        # branch, if it has one, goes into the default branch. A merge that cannot go
        # through leaves the accept written and the branch where it is, with an open node
        # or a raise saying why, so the task is not done (`run.sh` does the same).
        # ⚠️ Not while a chain is working the task: the accept is exactly when its review
        # session is running in the worktree, and the merge would remove the directory
        # under it, losing the review's finding and verdict. The chain merges as it stops
        # (`merge_item` at its `done` stop, `settle_accept` at any other), once that session has ended.
        import runs as dfs_runs
        if dfs_runs.live_for(task):
            print("dfs_tree: %s is accepted; the running chain merges it as it stops (accept again if it is killed)" % task,
                  file=sys.stderr)
            return ts
        import branch as dfs_branch
        try:
            result = dfs_branch.merge(task)
            if result == "blocked":
                print("dfs_tree: %s was accepted and merged, but your edits set aside for the merge "
                      "conflict with it; the raise names the stash that keeps them" % task, file=sys.stderr)
            elif result not in ("merged", "held", "none"):
                print("dfs_tree: %s was accepted but not merged (%s); see its tree" % (task, result),
                      file=sys.stderr)
        except dfs_branch.BranchError as e:
            print("dfs_tree: %s was accepted but not merged: %s" % (task, e), file=sys.stderr)
            dfs_branch.raise_unmerged(task, e)
    return ts


def branch_ids():
    """The ids of tasks with a file committed on any local branch, whatever it is checked
    out as. `task_ids` lists only what is on disk here, so a task captured on another
    task's branch (W75's worktree holds W110.md) is invisible to it until that branch
    merges, and its number would be handed out again."""
    root = dfs_paths.work_root()
    bases = [(b, b.relative_to(root).as_posix() + "/") for b in
             (dfs_paths.items(), archived_dir() / "items", deleted_dir() / "items",
              dfs_paths.state() / "archive" / "items")]
    try:
        heads = subprocess.run(["git", "for-each-ref", "--format=%(refname)", "refs/heads"],
                               capture_output=True, text=True, cwd=root).stdout.split()
        out = set()
        for ref in heads:
            names = subprocess.run(["git", "ls-tree", "-r", "--name-only", ref, "--",
                                    *(prefix for _, prefix in bases)],
                                   capture_output=True, text=True, cwd=root).stdout.splitlines()
            for name in names:
                for _, prefix in bases:
                    got = name.startswith(prefix) and part_of(name[len(prefix):])
                    if got:
                        out.add(got[0])
    except OSError:
        return set()
    return out


def next_task_id():
    """The id a new task gets: one past the highest W on ANY branch this checkout can see,
    on disk or committed (`branch_ids`), tagged with this branch's. Raises
    dfs_paths.NoBranch on a detached HEAD."""
    tag = dfs_paths.branch_tag()
    nums = [int(m.group(1)) for m in (re.fullmatch(r"W(\d+)(?:@.*)?", i)
                                          for i in set(task_ids()) | worktree_task_ids() | retired_ids() | branch_ids()) if m]
    return "W%d%s" % (max(nums, default=0) + 1, "@" + tag if tag else "")


def create_task(name, goal="", task=None, draft=False, by=None, quotes=None):
    """Write a new task file: the author's words unchanged and an empty tree (the author adds
    nodes for explicit steps, and the sessions plan, branch and back up from there). `task`
    is an id the author chose (letters then a number, tagged here), else the next one. `draft` logs it a draft, which the work passes
    over until a `ready` entry (`is_draft`). `by` and `quotes` say who composed the Goal (`append_log`):
    a `wrote` entry records it, and with no `by` the Goal reads unknown. Returns the id; ValueError says
    what is wrong."""
    tag = dfs_paths.branch_tag()
    suffix = "@" + tag if tag else ""
    name = " ".join((name or "").split())
    if not name:
        raise ValueError("a task needs a name")
    task = (task or "").strip() or next_task_id()
    if re.fullmatch(r"[A-Za-z]+\d+", task):
        task += suffix
    if not re.fullmatch(r"[A-Za-z]+\d+%s" % re.escape(suffix), task):
        raise ValueError("a task id is letters then a number (W25)%s, not %r"
                         % (", tagged %s on this branch" % suffix if suffix else "", task))
    if exists(task) or task in retired_ids() or task in worktree_task_ids():
        raise ValueError("%s already exists: pick another id" % task)
    by = check_mark(by, goal)
    if quotes and not by.startswith("agent:"):
        raise ValueError("quotes of the author's words belong in an agent's text: give `by=agent:<session>`")
    goal = with_quotes(goal, quotes) if quotes else goal
    path = part_path(task, tag)
    body = ["# %s · %s" % (task, name), "", "## Goal", "", (goal or "").strip() or name, "",
            "## Tree", ""]
    path.parent.mkdir(parents=True, exist_ok=True)
    dfs_paths.write_atomically(path, "\n".join(body).rstrip() + "\n")
    if by:
        record_wrote(task, "Goal", by)
    if draft:
        append_log(task, "draft")
    return task


def record_wrote(task, section, by):
    """Log who composed the text a section of the task's file holds now (`wrote`, with a hash of
    the text, so a later edit reads unknown). The section is read from the file, not passed in."""
    t = load(task)
    text = (t["sections"].get(section) or "").strip()
    if not text:
        raise ValueError("%s has no %s to record" % (task, section))
    return append_log(task, "wrote", [section, section_hash(text)], by=by)


def edit_task(task, name, goal, by=None, quotes=None):
    """Change a task's name and Goal, the author's words, in the part that holds the Goal
    (the title line and the `## Goal` section; nothing else in the file moves). A blank
    goal is refused rather than written as an empty section, and so is one with a line the
    parser reads as a section heading (`## Why`), which would split the file. `by` and `quotes`
    say who composed the Goal, as for `create_task`; the file is checked and written first, so a
    refused mark changes nothing. ValueError says what is wrong."""
    name = " ".join((name or "").split())
    by = check_mark(by, goal)
    if quotes and not by.startswith("agent:"):
        raise ValueError("quotes of the author's words belong in an agent's text: give `by=agent:<session>`")
    goal = (with_quotes(goal, quotes) if quotes else goal or "").strip()
    if not name:
        raise ValueError("a task needs a name")
    if not goal:
        raise ValueError("a task needs a goal")
    for line in goal.splitlines():
        if SECTION_HEAD.match(line):
            raise ValueError("a goal cannot hold a line like %r: it would start a new section "
                             "in the task file" % line.strip())
    if not exists(task):
        raise FileNotFoundError(part_path(task))
    p = home_path(task)
    t = parse(p.read_text(), task)
    t["title"] = "# %s · %s" % (re.match(r"#\s*(\S+)", t["title"] or "# " + task).group(1), name)
    if "Goal" not in t["order"]:
        t["order"].insert(0, "Goal")
    t["sections"]["Goal"] = goal
    carry_attachments(task, goal)
    dfs_paths.write_atomically(p, render(t))
    if by:
        record_wrote(task, "Goal", by)
    return task


def deleted_dir():
    """Where a deleted task's files are kept: `items/` and `archive/items/` mirrored under it."""
    return dfs_paths.state() / "archive" / "deleted"


def archived_dir():
    """Where an archived task's files are kept, laid out as `deleted_dir()` is."""
    return dfs_paths.state() / "archive" / "archived"


def retired_ids():
    """The tasks `delete_task` or `archive_task` has retired. Their numbers are not handed
    out again."""
    out = set()
    for base in (deleted_dir() / "items", archived_dir() / "items"):
        for p in base.glob("*") if base.is_dir() else ():
            got = part_of(p.name) if p.is_file() else (p.name,) if re.fullmatch(TASK_RE, p.name) else None
            if got:
                out.add(got[0])
    return out


def _retire(task, dest, verb):
    """Move every part of `task`, and of its archive, under `dest` (the same relative
    paths) and drop it from `order.md`, its children there taking its place. A rename,
    which is what `check.py` lets through where it refuses a deleted task file. Refused
    (ValueError): an unknown task, one a live chain is working, one already retired.
    Returns the moved paths, relative to `.dfs`."""
    if not exists(task):
        raise ValueError("no task %s" % task)
    import runs as dfs_runs
    if any(r["item"] == task for r in dfs_runs.live_runs()):
        raise ValueError("%s is being worked on by a running session; stop it first" % task)
    if task in retired_ids():
        raise ValueError("%s was %s before, and its files are still under %s"
                         % (task, verb, dfs_paths.rel(dfs_paths.state() / "archive")))
    state = dfs_paths.state()
    wt = dfs_paths.worktree(task)
    if wt:
        import branch as dfs_branch
        try:
            dfs_branch.keep_leftover_work(task, verb)
        except dfs_branch.BranchError as e:
            raise ValueError(str(e))
    # A worked task's live files are its worktree's; the main checkout holds a stale copy
    # of them, or none when the task was never committed there. The worktree's win.
    moves, stale, seen = {}, [], set()
    for base_state in ([wt / dfs_paths.STATE_DIR_NAME] if wt else []) + [state]:
        for sub in ("items", "archive/items"):
            base = base_state / sub
            for src in [base / ("%s.md" % task), base / task] \
                    + ([base / ("%s.log.md" % task), base / ("%s.history.md" % task)]
                       if sub == "items" else []):
                if src.exists() and src.resolve() not in seen:   # a gitignored roadmap's worktree links to ours
                    seen.add(src.resolve())
                    dst = dest / ("items" if sub == "items" else "archive") / src.relative_to(base)
                    if dst in moves:
                        stale.append(src)
                    else:
                        moves[dst] = (src, str(Path(sub) / src.relative_to(base)))
    for dst, (src, _) in moves.items():
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.rename(dst)
    for src in stale:
        shutil.rmtree(src) if src.is_dir() else src.unlink()
    if wt:
        dfs_branch.release(task, verb)
    text = dfs_order.read_text()
    left = dfs_order.removed(dfs_order.nodes_of(text), task)
    if left is not None:
        dfs_order.write_order(left)
    return [rel for _, rel in moves.values()]


def delete_task(task):
    """Delete a task: `_retire` it under `deleted_dir()`. Nothing is erased, so putting the
    files back restores it; a worked task's worktree is removed after its attachments are
    copied back to `.dfs/artefacts` and its other uncommitted work is committed onto its
    branch, kept as `dfs-deleted/<task>`. ValueError says what is wrong."""
    return _retire(task, deleted_dir(), "deleted")


def archived_task_ids():
    """The tasks `archive_task` has retired, whose files are still under `archived_dir()`."""
    out = set()
    base = archived_dir() / "items"
    for p in base.glob("*") if base.is_dir() else ():
        got = part_of(p.name) if p.is_file() else (p.name,) if re.fullmatch(TASK_RE, p.name) else None
        if got and archived_tags(got[0]):
            out.add(got[0])
    return sorted(out)


def archived_tags(task):
    """The tags `task` has a part for among the archived tasks, default first."""
    return part_tags(task, archived_dir() / "items")


def archived_archive_text(task):
    """The archive parts (`archive/<task>.md`) of an archived task, joined as `web.py` does for a live one."""
    base = archived_dir() / "archive"
    paths = [base / (("%s.md" % task) if not g else "%s/%s.md" % (task, g)) for g in archived_tags(task)]
    return "\n\n".join(p.read_text() for p in paths if p.exists())


def load_archived(task):
    """An archived task as `load` gives a live one, read from `archived_dir()`. It is read
    only: no write path in this module looks there. Raises FileNotFoundError for a task that
    is not archived."""
    tags = archived_tags(task)
    if not tags:
        raise FileNotFoundError(task)
    items, arc = archived_dir() / "items", archived_dir() / "archive"

    def read(p):
        return p.read_text() if p.exists() else ""
    def at(base, g):
        return base / (("%s.md" % task) if not g else "%s/%s.md" % (task, g))
    def log_at(g):
        return items / (("%s.log.md" % task) if not g else "%s/%s.log.md" % (task, g))
    def history_at(g):      # None for an old-format part, as in `load`
        p = items / (("%s.history.md" % task) if not g else "%s/%s.history.md" % (task, g))
        return p.read_text() if p.exists() else None
    return combine(task, [(g, read(at(items, g)), read(at(arc, g)), read(log_at(g)), history_at(g))
                          for g in tags], None)


def archive_blocker(task):
    """Why `task` cannot be archived yet, in words, or "" when it can: it is a finished tree
    (done) and its implementation was reviewed or accepted by the author, no commit of it is ahead of the default branch on origin
    (which must be there to compare with) and none of its files has uncommitted edits."""
    if not exists(task):
        return "no task %s" % task
    t = load(task)
    if status_of(t)[0] != "done":
        return "it is not done"
    if not any(e["kind"] in ("review", "accept") for e in t["log"]):
        return "its implementation has not been reviewed"
    got = unpushed()
    if got is None:
        return "there is no origin branch to say it was pushed"
    if got[1].get(task):
        return "%d of its commits are not on %s" % (got[1][task], default_ref(ttl=5.0))
    if uncommitted().get(task):
        return "its files have uncommitted changes"
    return ""


def archive_task(task):
    """Archive a task that `archive_blocker` passes: `_retire` it under `archived_dir()`.
    Moving the files back restores it. ValueError says what is wrong."""
    why = archive_blocker(task)
    if why:
        raise ValueError("%s cannot be archived: %s" % (task, why))
    return _retire(task, archived_dir(), "archived")


def _with_archive_words(raw, loaded):
    """A node's `raw` lines with each field the archive holds put back in place of its stub
    (`loaded` is the node as `load` reads it), so a `delete` entry keeps the words and not
    `archived.`."""
    for key in sorted(loaded.get("from_archive", ())):
        raw = _unfield(raw, key, loaded["fields"].get(key, SHELF_STUB))
    return raw


def delete_node(task, nid):
    """Delete a node and everything under it, whatever its status, from the part that holds
    it. The author's `delete` log entry names every id removed and carries their text
    verbatim, so the file still says what was cut, and `check.py` lets a node leave only
    under such an entry. Refused: an unknown node, one a branch other than this one owns,
    one with a descendant in another part, and one an unanswered raise names (answer it
    first). Returns the ids removed, the node first; ValueError says what is wrong."""
    parts = split_id(nid)
    if not parts or parts[0] != task or not exists(task):
        raise ValueError("no node %s in %s" % (nid, task))
    whole = load(task)
    if nid not in by_id(whole):
        raise ValueError("no node %s in %s" % (nid, task))
    if parts[2] != dfs_paths.branch_tag():
        raise ValueError("%s belongs to the part of branch %s, which only that branch writes"
                         % (nid, parts[2]))
    if history_part(task, parts[2]).exists():
        raise ValueError("%s is in the history format, whose node deleting is not built yet: a node "
                         "is never removed from the history: append a line to its section in `%s` "
                         "that says what is wrong with it" % (task, dfs_paths.rel(history_part(task, parts[2]))))
    p = part_path(task, parts[2])
    t = parse(p.read_text(), task)
    mine = by_id(t)
    cut = [nid] + [nd["id"] for nd in descendants(whole, nid)]
    if any(i not in mine for i in cut):
        raise ValueError("%s has nodes under it in another branch's part; delete those first"
                         % nid)
    named = [e for e in open_raises(whole) if e["args"] and e["args"][0] in cut]
    if named:
        raise ValueError("the raise at %s names %s; answer it first" % (named[0]["ts"], named[0]["args"][0]))
    body = "\n\n".join("\n".join(_with_archive_words(mine[i]["raw"], by_id(whole)[i])) for i in cut)
    t["nodes"] = [nd for nd in t["nodes"] if nd["id"] not in cut]
    latest = max((e["ts"] for e in whole["log"]), default="")
    ts = now_ts()
    if ts <= latest:
        ts = _ts_after(latest)
    # The entry first: a kill between the two leaves the node and its `delete` entry, and
    # the next delete of it writes a second `delete` entry.
    write_log_entry(task, make_entry(ts, "delete", cut, body))
    dfs_paths.write_atomically(p, render(t))
    return cut


# The `(<backend> <kind> <id>)` that ends the Approach of a node `github.watch` made from a pull
# request comment (`(github <kind> <id>)` for GitHub's): by it the comment is known, so the mark must
# outlive an edit of the node. `review.mark_re()` is the pattern for the backends now in force.


def edit_node(task, nid, title, approach=""):
    """Change the title and Approach of an open or parked node, in the part that holds it.
    A pull request comment's node keeps its `(<backend> <kind> <id>)` mark at the end of its
    Approach, put back if the new Approach lacks it. A confirmed or refuted node is history and
    is refused, as is one whose Approach was shelved to the archive. The Approach is one paragraph: line breaks become spaces, as in
    `add_node`. An empty approach removes the field. Returns `nid`;
    ValueError says what is wrong."""
    title = " ".join((title or "").split())
    approach = " ".join((approach or "").split())
    if not title:
        raise ValueError("a node needs a title")
    parts = split_id(nid)
    if not parts or parts[0] != task or not exists(task):
        raise ValueError("no node %s in %s" % (nid, task))
    if history_part(task, parts[2]).exists():
        raise ValueError("%s is in the history format, whose node editing is not built yet: to change "
                         "what a node says, append the line to its section in `%s` (the file only "
                         "grows, and a later line wins)" % (task, dfs_paths.rel(history_part(task, parts[2]))))
    p = part_path(task, parts[2])
    t = parse(p.read_text(), task) if p.exists() else None
    nd = by_id(t).get(nid) if t else None
    if not nd:
        raise ValueError("no node %s in %s" % (nid, task))
    if nd["status"] not in ("open", "started", "parked"):
        raise ValueError("%s is %s, and a determined node is history: add a node instead"
                         % (nid, nd["status"]))
    if nd["fields"].get("Approach") == SHELF_STUB:
        raise ValueError("%s's Approach is in the archive" % nid)
    mark = dfs_review.mark_re().search((nd["fields"].get("Approach") or "").rstrip())
    if mark and not approach.endswith(mark.group(0)):
        approach = ("%s %s" % (approach, mark.group(0))).strip()
    kept, last, at = [], None, None
    for line in nd["raw"][1:]:
        fm = FIELD_RE.match(line)
        if fm:
            last = field_name(fm.group(1))
        if (fm and last == "Approach") or (not fm and last == "Approach" and line.strip()):
            at = len(kept) if at is None else at       # the field, and any wrapped lines
            continue
        kept.append(line)
    if at is None:                      # none yet: after Parent and Status, before the rest
        at = next((i for i, l in enumerate(kept)
                   if not re.match(r"(Parent|Status):", l)), len(kept))
    if approach:
        kept.insert(at, "Approach: %s" % approach)
    carry_attachments(task, approach)
    nd["raw"] = ["### %s · %s" % (nid, title)] + kept
    nd["title"] = title
    dfs_paths.write_atomically(p, render(t))
    return nid


def start_node(task, nid):
    """Mark an open node `started`, in the working copy and nothing else: the session
    that begins to change code for it says so, and the node's own commit then rules it
    confirmed or refuted. A node already started stays so. Returns the id."""
    parts = split_id(nid)
    if not parts or parts[0] != task or not exists(task):
        raise ValueError("no node %s in %s" % (nid, task))
    if history_part(task, parts[2]).exists():       # the mark lives in the status file's Live tree
        import taskhistory
        return taskhistory.start(task, nid)
    p = part_path(task, parts[2])
    t = parse(p.read_text(), task) if p.exists() else None
    nd = by_id(t).get(nid) if t else None
    if not nd:
        raise ValueError("no node %s in %s" % (nid, task))
    if nd["status"] not in ("open", "started"):
        raise ValueError("%s is %s: only an open node can be started" % (nid, nd["status"]))
    if any(l.startswith("Status:") for l in nd["raw"]):
        nd["raw"] = [("Status: started" if l.startswith("Status:") else l) for l in nd["raw"]]
    else:
        at = 1 + (len(nd["raw"]) > 1 and nd["raw"][1].startswith("Parent:"))
        nd["raw"].insert(at, "Status: started")
    nd["status"] = "started"
    nd["fields"]["Status"] = "started"
    dfs_paths.write_atomically(p, render(t))
    return nid


def add_node(task, title, parent=None, approach=""):
    """Add an open node to this branch's part: the author's way of putting work in the
    tree between sessions. It takes the next number this branch has not used, so it
    comes after its parent (a node's parent comes first), and it is the child of
    `parent`, or of the task when there is none. Returns the new id."""
    title = " ".join((title or "").split())
    if not title:
        raise ValueError("a node needs a title")
    if parent and parent not in by_id(load(task)):
        raise ValueError("no node %s in %s to put it under" % (parent, task))
    tag = "" if dfs_paths.worktree(task) else dfs_paths.branch_tag()
    if history_part(task, tag).exists():            # the node goes to the history, never the status file
        import taskhistory
        carry_attachments(task, approach)
        return taskhistory.add(task, title, parent, approach, tag)
    p = ensure_part(task)
    t = parse(p.read_text(), task)
    nid = next_node_id(t)
    raw = ["### %s · %s" % (nid, title)]
    if parent:
        raw.append("Parent: %s" % parent)
    raw.append("Status: open")
    approach = " ".join((approach or "").split())
    if approach:
        raw.append("Approach: %s" % approach)
    carry_attachments(task, approach)
    t["nodes"].append(parse_nodes("\n".join(raw), task)[0])
    dfs_paths.write_atomically(p, render(t))
    return nid


# ── derivation ───────────────────────────────────────────────────────────────

def by_id(t):
    return {nd["id"]: nd for nd in t["nodes"]}


def children(t, nid):
    return [nd for nd in t["nodes"] if nd["parent"] == nid]


def descendants(t, nid):
    out, stack = [], [nid]
    while stack:
        for c in children(t, stack.pop()):
            out.append(c)
            stack.append(c["id"])
    return out


def lineage(t, nid):
    """`nid` and each of its ancestors, as a set of ids: the path up from a node to the task."""
    nodes = by_id(t)
    out = set()
    while nid in nodes and nid not in out:
        out.add(nid)
        nid = nodes[nid]["parent"]
    return out


def corrections(t):
    """The author's corrections and the critic's backtracks, each with whether a node
    has carried it out. A backtrack's `disp` is "backtrack". A correction is written
    `correct <node>` with the author's directive as its body: it always overrules the model's
    decision at the node, so its `disp` is "refuted". Only a line written before there was
    one kind of correction, `correct <node> confirmed`, says "confirmed"; it is history and
    reads as it always did."""
    carried = {nd["fields"].get("Corrects") for nd in t["nodes"]}
    now = {nd["id"]: nd["status"] for nd in t["nodes"]}   # only to read older lines, below
    gone = deleted_ids(t)
    out = []
    for e in t["log"]:
        if e["kind"] not in ("correct", "backtrack") or not e["args"]:
            continue
        disp = ("backtrack" if e["kind"] == "backtrack" else
                "confirmed" if e["args"][1:2] == ["confirmed"] else "refuted")
        node = e["args"][0]
        if node in gone:
            continue   # the node was deleted: nothing is left for a correction to settle
        # Reading an older line as it was written: `correct N confirmed` on a node that already
        # stood confirmed at that point in the log only added the author's words and pruned
        # nothing (the old `keeps` rule). It is kept here, private to those lines, since the log
        # only grows and finished work must not read as cut. No new line is written this way.
        kept = disp == "confirmed" and now.get(node) == "confirmed"
        if disp != "backtrack" and node in now:
            now[node] = disp
        c = dict(ts=e["ts"], node=node, disp=disp, body=e["body"], done=e["ts"] in carried)
        if kept:
            c["keeps"] = True
        out.append(c)
    return out


def superseded_by(t, status=None):
    """{older id: [newer ids]}: a node a confirmed node names in its `Supersedes:`. Derived and
    never stored, so it reverses by itself when the newer node is refuted, and a refuted node
    stays refuted whatever names it (docs/history-format.md). `status` is `effective`'s map."""
    nodes = by_id(t)
    status = status or {nid: nd["status"] for nid, nd in nodes.items()}
    out = {}
    for nd in sorted(t["nodes"], key=order_key):
        if status.get(nd["id"]) != "confirmed":
            continue
        for old in nd.get("supersedes") or ():
            if old in nodes and old != nd["id"] and status.get(old) != "refuted":
                out.setdefault(old, []).append(nd["id"])
    return out


def effective(t):
    """The `_effective` of `t`, kept for the rest of a `read_scope`. The caller must not edit it."""
    return scoped("effective", t, lambda: _effective(t))


def _effective(t):
    """Each node's status once the author's corrections are applied, and whether it
    is PRUNED — below a refuted node, or cut by a `Prunes:` line or a backtrack.

    ⚠️ A correction at N is the author overruling the model's decision at N, with a directive:
    N reads refuted whatever it was determined, and the session that carries the correction
    out re-plans from the directive. It prunes NOTHING by itself: the descendants stay as they
    were, and so do N's siblings (they are what the work may jump to). The session decides,
    node by node, which to cut and which to build on. It cuts one by naming it in `Prunes:` on
    the node that carries the correction out (`Corrects: <ts>`); the node named and everything
    under it are cut. It may name N itself, to drop the overruled node with its subtree, but
    never itself or an ancestor of itself. A `Prunes:` line counts only for the correction
    whose timestamp its node names in `Corrects:`: where two corrections cover one node, each is
    carried out, and cut by, its own carriers. Nothing in the file is edited: a determined node
    is history, and what it means now is derived here.

    One older shape is still read as it was written, because the log only grows: a line
    `correct <node> confirmed` (the author agreeing with a node the model had refuted) makes N
    confirmed and prunes every sibling made after it, the alternatives taken when N was wrongly
    abandoned. Nothing writes one now. Exception, as it was: such a line on a node that already
    stood confirmed (the log read in order) prunes nothing.

    A critic's BACKTRACK at N says neither: N's evidence does not carry its
    determination, so N is withdrawn with everything under it, and the work redoes
    N's step beside it, under its parent. N may well come out the same way; it has to
    be shown this time.
    """
    nodes = by_id(t)
    status = {nid: "open" if nd["status"] == "started" else nd["status"]
              for nid, nd in nodes.items()}
    cut = set()
    corrected = set()    # nodes the author ruled on: their verdict does not cut what is below
    for c in corrections(t):
        if c["node"] not in nodes:
            continue
        nd = nodes[c["node"]]
        if c["disp"] == "backtrack":
            if nd["fields"].get("Corrects") != c["ts"]:
                cut.add(nd["id"])
            cut.update(d["id"] for d in descendants(t, nd["id"])
                       if d["fields"].get("Corrects") != c["ts"])
            continue
        status[c["node"]] = c["disp"] if c["disp"] in DETERMINED else "refuted"
        corrected.add(c["node"])
        below = {d["id"] for d in descendants(t, nd["id"])}
        for carrier in t["nodes"]:
            if carrier["fields"].get("Corrects") == c["ts"]:
                # What the node carrying the correction out names, below the corrected node.
                # It cannot cut itself or an ancestor of itself: that would cut the very work
                # that carries the correction out, and the task would read as done.
                own = lineage(t, carrier["id"])
                for nid in re.findall(r"[\w@.]+", carrier["fields"].get("Prunes", "")):
                    if (nid in below or nid == nd["id"]) and nid not in own:
                        cut.add(nid)
        if c["disp"] == "confirmed" and not c.get("keeps"):     # only a correction of the older shape
            # "Made after" is only known within one tag: another branch's sibling is
            # a parallel alternative, not one taken when N was abandoned.
            for s_ in t["nodes"]:
                if s_["parent"] == nd["parent"] and s_.get("tag", "") == nd.get("tag", "") \
                        and s_["n"] > nd["n"] \
                        and s_["fields"].get("Corrects") != c["ts"]:
                    cut.add(s_["id"])
                    cut.update(d["id"] for d in descendants(t, s_["id"]))
    # A plan that a confirmed node replaced is not live work: an open or parked node it
    # supersedes is cut, and so is what hangs under it. A confirmed one stays confirmed here
    # (it is history the later nodes stand on); `superseded_by` says it was replaced.
    cut.update(old for old in superseded_by(t, status) if status[old] in ("open", "parked"))
    pruned = set(cut)
    for nid, nd in sorted(nodes.items(), key=lambda kv: order_key(kv[1])):
        p = nd["parent"]
        while p and p in nodes:
            if p in pruned or (status.get(p) == "refuted" and p not in corrected):
                pruned.add(nid)
                break
            p = nodes[p]["parent"]
    return status, pruned


def dormant(t):
    """Parked nodes and everything planned under them: live, but not being worked."""
    nodes = by_id(t)
    status, pruned = effective(t)
    out = set()
    for nid, nd in nodes.items():
        p = nid
        while p and p in nodes:
            if status.get(p) == "parked":
                out.add(nid)
                break
            p = nodes[p]["parent"]
    return out - pruned


def frontier(t):
    """The open, unpruned nodes whose ancestors are all confirmed: what is workable
    now, in creation order, THIS branch's own first (`t["here"]`): a branch exists to
    pursue its alternative, while the default branch's open node is still open beside
    it. The first is the current node."""
    nodes = by_id(t)
    status, pruned = effective(t)
    here = t.get("here")
    out = []
    for nd in sorted(t["nodes"], key=lambda n: (here is not None and n.get("tag", "") != here,
                                                 order_key(n))):
        if nd["id"] in pruned or status[nd["id"]] != "open":
            continue
        p, ok = nd["parent"], True
        while p and p in nodes:
            if status[p] != "confirmed":
                ok = False
                break
            p = nodes[p]["parent"]
        if ok:
            out.append(nd)
    return out


def open_raises(t):
    """The raises nobody has answered. A `settled <raise ts>` entry, which the tool writes when
    the cause it raised on is put right (a pull request landed, one reopened), ends a raise as
    an answer does but is not the author speaking: no work session is owed to it."""
    answered = {e["args"][0] for e in t["log"] if e["kind"] in ("answer", "settled") and e["args"]}
    return [e for e in t["log"] if e["kind"] == "raise" and e["ts"] not in answered]


def unacted_answers(t):
    """Answers no work session has acted on yet: none ended `ok` after the answer,
    and the author has not accepted the tree since. An answer REOPENS the task — the
    author spoke because something is to be done — so a work session that hit a
    limit, failed or changed nothing has not acted on it, and a review of the tree
    as it stood would be reviewing the question, not the answer."""
    last_ok = max((e["ts"] for e in t["log"] if e["kind"] == "end"
                   and e["args"][:2] == ["work", "ok"]), default="")
    last_acc = max((e["ts"] for e in t["log"] if e["kind"] == "accept"), default="")
    return [e for e in t["log"] if e["kind"] == "answer"
            and e["ts"] > last_ok and e["ts"] > last_acc]


def answer_for(t, ts):
    return next((e for e in t["log"] if e["kind"] == "answer" and e["args"]
                 and e["args"][0] == ts), None)


def is_draft(t):
    """Whether the author has marked the task a draft: its later `draft` or `ready` entry
    says, and neither means it is not one. A draft is still an open task; only the work's
    own choice passes it over (`dfs_state.next_item`, `continue_last`)."""
    marks = [e for e in t["log"] if e["kind"] in ("draft", "ready")]
    return bool(marks) and marks[-1]["kind"] == "draft"


def is_ux(t):
    """Whether the author requires the task's UI/UX review in full: its later `ux` or `noux`
    entry says, and neither means the reviewer's call. Every final review's brief has the UI/UX
    step; this adds a sentence to it (`dfs_state.review_brief`) and changes nothing else."""
    marks = [e for e in t["log"] if e["kind"] in ("ux", "noux")]
    return bool(marks) and marks[-1]["kind"] == "ux"


def pr_url(t):
    """The url of the task's open pull request, from its last `pr` entry; "" when it has none,
    or its last was merged (work finished after a merge is held for a new one)."""
    marks = [e for e in t["log"] if e["kind"] == "pr"]
    if not marks or not marks[-1]["args"] or pr_merged(t):
        return ""
    return marks[-1]["args"][0]


def pr_merged(t):
    """Whether the task's last pull request is logged as merged (`pr <url> merged`)."""
    marks = [e for e in t["log"] if e["kind"] == "pr"]
    return bool(marks) and marks[-1]["args"][1:2] == ["merged"]


def pr_ready(t):
    """Whether the author's Open PR mark applies: GitHub mode is on, the task is done and its
    branch is held in a worktree, and no pull request has been opened for it yet."""
    return bool(dfs_paths.read_github() and not pr_url(t) and status_of(t)[0] == "done"
                and dfs_paths.worktree(t["task"]))


def unmerged(t):
    """Whether the task is finished but its code is not on the default branch: its status is
    `done` and its item branch is still held in a worktree (the merge removes it). What the app
    says in place of "done"; the status itself stays `done`, which the runner, the order and the
    archive read. A task worked in place has no worktree and nothing to merge."""
    return bool(dfs_paths.worktree(t["task"]) and status_of(t)[0] == "done")


def author_marks(t):
    return [e for e in t["log"] if e["kind"] in ("answer", "correct", "accept")]


def sessions_since_author(t):
    """Work sessions since the author last spoke on this task: an answer, a correction
    or an accept resets it. A count to show, not a limit."""
    last = max((e["ts"] for e in author_marks(t)), default="")
    return sum(1 for e in t["log"] if e["kind"] == "session" and e["args"][:1] == ["work"]
               and e["ts"] > last)


def sessions_since_critic(t):
    last = max((e["ts"] for e in t["log"] if e["kind"] == "session"
                and e["args"][:1] == ["critic"]), default="")
    return sum(1 for e in t["log"] if e["kind"] == "session" and e["args"][:1] == ["work"]
               and e["ts"] > last)


def last_verdict(t, kind):
    v = [e for e in t["log"] if e["kind"] == kind]
    return v[-1] if v else None


def last_session(t):
    s = [e for e in t["log"] if e["kind"] == "session"]
    return s[-1] if s else None


def cut_off(t):
    """The last work session if it has no `end` after it — it was killed outright."""
    last = None
    for e in t["log"]:
        if e["kind"] == "session" and e["args"][:1] == ["work"]:
            last = e
        elif e["kind"] == "end" and last is not None:
            last = None
    return last


def status_of(t):
    """(status, why) — the task's one status, from its tree and its log. Kept for the rest of a
    `read_scope`, like `effective`."""
    return scoped("status_of", t, lambda: _status_of(t))


def _status_of(t):
    raises = open_raises(t)
    if raises:
        return "blocked", "open raise %s" % ", ".join(
            "%s%s" % (r["ts"], (" on " + r["args"][0]) if r["args"] else "") for r in raises)
    answers = unacted_answers(t)
    if answers:
        return "open", "the author answered the raise of %s — act on it first" % (
            answers[0]["args"][0] if answers[0]["args"] else answers[0]["ts"])
    todo = [c for c in corrections(t) if not c["done"]]
    if todo:
        return "open", ("the critic backtracked to %s — redo it first" if todo[0]["disp"]
                        == "backtrack" else "the author corrected %s — carry it out first"
                        ) % todo[0]["node"]
    if not t["nodes"]:
        wt = missing_in_worktree(t["task"])
        if wt:
            return "open", ("its task file is missing in its worktree %s, though this checkout "
                            "has one — not an empty tree" % dfs_paths.rel(wt))
        return "open", "no nodes yet — plan the task"
    fr = frontier(t)
    if fr:
        return "open", "current node %s · %s" % (fr[0]["id"], fr[0]["title"])
    why = incomplete(t)
    if why:
        return "open", why
    if review_due(t):
        return "open", "the tree is complete; the implementation review is due"
    # A review that said `issues` puts each issue in the tree as an open node (which
    # holds the task open through the frontier above) or as a raise (blocked above). One
    # that left neither has nothing to fix, so it is read as the review it is: ok. It
    # used to hold the task open until the author's `accept`, and the next review did the
    # same (W116: four sessions).
    rv = last_verdict(t, "review")
    last_acc = max((e["ts"] for e in t["log"] if e["kind"] == "accept"), default="")
    marks = [e for e in t["log"] if e["kind"] == "pr"]
    shut = bool(marks) and marks[-1]["args"][1:2] == ["closed"]
    held = (("; its pull request is closed unmerged" if shut else "; its pull request is open"
             if pr_url(t) else "; held unmerged for its pull request")
            if dfs_paths.read_github() and dfs_paths.worktree(t["task"]) else
            "; its pull request is merged" if pr_merged(t) else
            "; its branch is not merged yet" if dfs_paths.worktree(t["task"]) else "")
    if last_acc and (not rv or last_acc > rv["ts"]):
        return "done", "every live node confirmed, and accepted by the author" + held
    if rv:
        return "done", "every live node confirmed, and the implementation reviewed" + held
    return "done", "every live node confirmed" + held


def incomplete(t):
    """Why the tree is not complete, or None when it is. A refuted node is a path
    backed out of and a parked one an alternative not taken, so neither holds the task
    open; the tree is complete when no live, non-dormant node is open and at least one
    is confirmed."""
    if not t["nodes"]:
        return "no nodes yet — plan the task"
    if frontier(t):
        return "there is a workable node"
    status, pruned = effective(t)
    asleep = dormant(t)
    live = [nd for nd in t["nodes"] if nd["id"] not in pruned and nd["id"] not in asleep]
    if any(status[nd["id"]] == "open" for nd in live):
        return "no workable node — an open node sits under one that is not confirmed"
    if not any(status[nd["id"]] == "confirmed" for nd in live):
        return "no workable node — every path is refuted or parked; re-plan or unpark one"
    return None


def review_due(t):
    """A tree some session completed has not had its implementation reviewed since the
    last work session. A task finished before the tree existed has no sessions, and
    nothing of its to review here. ⚠️ The author's `accept` counts as that review: it
    takes the code as it is, and a review after it would judge code already taken
    (W13 read review-due for this reason after its accept)."""
    last_work = max((e["ts"] for e in t["log"] if e["kind"] == "end"
                     and e["args"][:1] == ["work"]), default="")
    if not last_work or incomplete(t) or unacted_answers(t) \
            or any(not c["done"] for c in corrections(t)):
        return False
    last_seen = max((e["ts"] for e in t["log"] if e["kind"] in ("review", "accept")),
                    default="")
    return last_seen < last_work


def review_rounds_unsettled(t):
    """Implementation reviews that found issues since the author last spoke and since
    a review last came back ok: the rounds a fix has not settled.

    The count only names the round in the review's brief. It limits nothing: a review's
    issues become nodes, the nodes' fixes complete the tree, and a complete tree is due
    another review, so a loop that never settles is stopped by the chain's cap counting
    the fixes, not by a number of rounds."""
    last = max([e["ts"] for e in author_marks(t)] +
               [e["ts"] for e in t["log"] if e["kind"] == "review"
                and e["args"][:1] == ["ok"]], default="")
    return sum(1 for e in t["log"] if e["kind"] == "review"
               and e["args"][:1] == ["issues"] and e["ts"] > last)


def accepted(t):
    """Whether the author accepted the tree after its last change. A node opened since (the
    merge of an accepted item reopens it with one, which writes no log entry) is a change."""
    if frontier(t):
        return False
    last_acc = max((e["ts"] for e in t["log"] if e["kind"] == "accept"), default="")
    last_work = max((e["ts"] for e in t["log"] if e["kind"] in ("end", "correct", "backtrack")),
                    default="")
    return bool(last_acc) and last_acc >= last_work


def accept_unheld(t):
    """Whether the task's last accept has not been through the merge in GitHub mode: no `held`
    entry (which `branch.merge` writes when it keeps the branch for the pull request) comes
    after it. An accept held back for a running chain stays so until the chain's exit trap
    merges it, and one the chain never merged (it was killed outright) stays so for good."""
    last_acc = max((e["ts"] for e in t["log"] if e["kind"] == "accept"), default="")
    return bool(last_acc) and not any(e["kind"] == "held" and e["ts"] > last_acc for e in t["log"])


def held_for_pr(t):
    """Whether the task's accept went through the merge in GitHub mode, which kept the branch for
    its pull request, and nothing has been worked since: the last `held` entry is after the last
    accept and after the last session end, correction or backtrack."""
    last_acc = max((e["ts"] for e in t["log"] if e["kind"] == "accept"), default="")
    last_held = max((e["ts"] for e in t["log"] if e["kind"] == "held"), default="")
    last_work = max((e["ts"] for e in t["log"] if e["kind"] in ("end", "correct", "backtrack")),
                    default="")
    return bool(last_acc) and last_held > last_acc and last_held > last_work


def acceptable(t):
    """Whether the author may accept the tree now: it is done and not yet accepted, or
    accepted but its item branch is still unmerged with no chain left to merge it. A chain
    killed outright runs no exit trap, so an accept held back for it (`append_log`) would
    otherwise sit done and unmerged with the screen and web page refusing a second accept;
    accepting again finds no live chain and merges. In GitHub mode the worktree is kept on
    purpose until the pull request merges (`branch.merge` returns "held" and logs `held`), so
    an accept that has been through the merge is not offered again there (`held_for_pr`): a
    second accept would only re-push the branch. One held back for a chain killed outright has
    not been through it, and its second accept is what pushes the reviewed fixes."""
    import runs as dfs_runs
    if status_of(t)[0] != "done":
        return False
    if dfs_paths.read_github() and held_for_pr(t):
        return False
    return not accepted(t) or bool(dfs_paths.worktree(t["task"]) and not dfs_runs.live_for(t["task"]))


# The page a node's Hypothesis names as its artefact, by path inside the Hypothesis; the name has
# no slash, so it cannot leave `.dfs/artefacts`. That page may confirm or refute the node
# (web.py's `/artefact-state/<name>`).
ARTEFACT_REF = re.compile(r"\.dfs/artefacts/([\w.-]+\.html)(?![\w-]|\.\w)")


# Any file in `.dfs/artefacts` a text names by path: the author's attached picture or
# document (`web.py` `/api/attach`) as much as a page or screenshot a session made.
ATTACHED_REF = re.compile(r"\.dfs/artefacts/([\w-]+\.[A-Za-z0-9]+)(?![\w-])")


def untracked_artefacts(text, tracked=None):
    """The files in `.dfs/artefacts` that `text` names and that are on disk but not in
    git's index, in the order named. A caller that already holds the index's names under
    `.dfs/artefacts` passes them as `tracked`, and git is not asked. Nothing commits the author's upload (the web
    server never does), so the commit that carries the text naming it must carry it
    too, or a push, a clone or `git clean` loses it. Empty when `.dfs/` is gitignored."""
    root = dfs_paths.artefacts()
    names = [n for n in dict.fromkeys(ATTACHED_REF.findall(text)) if (root / n).is_file()]
    if not names:   # asked first: `ignored()` runs git, and most texts name no file
        return []
    if dfs_paths.ignored():
        return []
    if tracked is not None:
        return [n for n in names if n not in tracked]
    r = subprocess.run(["git", "--literal-pathspecs", "ls-files", "--", *names],
                       capture_output=True, text=True, cwd=root)
    if r.returncode != 0:   # no git here
        return []
    kept = set(r.stdout.split())
    return [n for n in names if n not in kept]


def carry_attachments(task, text):
    """Move the files `text` names in this checkout's `.dfs/artefacts` into `task`'s worktree,
    when it has one. The web server writes an author's attachment (`web.py` `attach`) here,
    before it knows which task the words naming it go to; the words land in the worktree's
    task file, so the file must too, or a session cannot open it, `untracked_artefacts` does
    not list it to commit, and the guard on the default branch refuses the merge for a file
    it never staged. Returns the names moved."""
    wt = dfs_paths.worktree(task)
    if not wt or not text:
        return []
    here, there = dfs_paths.artefacts(), wt / dfs_paths.STATE_DIR_NAME / "artefacts"
    moved = []
    names = [n for n in dict.fromkeys(ATTACHED_REF.findall(text))
             if (here / n).is_file() and not (there / n).exists()]
    if names:   # a file this checkout tracks is the default branch's, not an upload to carry
        r = subprocess.run(["git", "--literal-pathspecs", "ls-files", "--", *names],
                           capture_output=True, text=True, cwd=here)
        tracked = set(r.stdout.split()) if r.returncode == 0 else set()
        names = [n for n in names if n not in tracked]
    for name in names:
        there.mkdir(parents=True, exist_ok=True)
        os.replace(here / name, there / name)
        moved.append(name)
    return moved


def deciding_node(page, tasks=None):
    """The (task, node id) whose Hypothesis names `page` and that is still waiting on the author:
    live, not parked, not yet ruled on (`assumed`). None when no node is."""
    for task in (tasks if tasks is not None else task_ids()):
        t = load(task)
        status, _ = effective(t)
        nodes = by_id(t)
        for nid in assumed(t):
            nd = nodes[nid]
            if status[nid] != "parked" and page in ARTEFACT_REF.findall(nd["fields"].get("Hypothesis") or ""):
                return task, nid
    return None


def assumed(t):
    """The live nodes that rest on an assumption (they state a Hypothesis), in tree order,
    and those of an older tree that put a question to the author (they state an Ask,
    which can no longer be written but still counts). Most nodes only say something was
    done and are neither. A refuted or pruned node's assumption is moot,
    and so is one the author has ruled on: a correction at the node, confirmed or
    refuted, is their answer to what it assumed, so it no longer asks to be looked at."""
    status, pruned = effective(t)
    ruled = {c["node"] for c in corrections(t) if c["disp"] in DETERMINED}
    return [nd["id"] for nd in sorted(t["nodes"], key=order_key)
            if (nd["fields"].get("Hypothesis") or nd["fields"].get("Ask"))
            and status[nd["id"]] != "refuted" and nd["id"] not in pruned
            and nd["id"] not in ruled]


def split_falsifier(text):
    """A Hypothesis as `(the assumption, what would show it wrong)`. The skill asks
    for both in one field, the second after `Wrong if`; `("...", "")` when it has none."""
    m = re.search(r"\bwrong if\b[:,]?\s*", text or "", re.I)
    if not m:
        return (text or "").strip(), ""
    return text[:m.start()].strip(" .;—-") + ".", text[m.end():].strip()


def without_page(text):
    """`text` with the answer-page path a Hypothesis ends with taken out. The path is the
    guard's pointer to the page, not part of what would show the node wrong, so a line that
    wraps or a row that shows the falsifier drops it (the web row keeps the page as a link)."""
    return re.sub(r"\s{2,}", " ", ARTEFACT_REF.sub("", text or "")).strip()


def story(t, nid):
    """What the author has SAID about one node, so the screen can keep it with the
    node instead of in the log pane: the raises on it and their answers, the
    corrections at it (and a determination that now contradicts one), and the
    correction a node carries out.

    ⚠️ A node's Determination is history and is never edited, so after the author
    overrules it the file still says `Confirmed`. `overruled` says so, with the
    author's own reason."""
    nodes = by_id(t)
    nd = nodes.get(nid)
    if nd is None:
        return dict(answered=[], corrections=[], carries=None, overruled=None)
    answers = {e["args"][0]: e for e in t["log"] if e["kind"] == "answer" and e["args"]}
    answered = [(e, answers[e["ts"]]) for e in t["log"]
                if e["kind"] == "raise" and e["args"][:1] == [nid] and e["ts"] in answers]
    corr = [c for c in corrections(t) if c["node"] == nid]
    carries = next((c for c in corrections(t) if c["ts"] == nd["fields"].get("Corrects")), None)
    overruled = None
    for c in corr:
        if c["disp"] in DETERMINED and nd["status"] in DETERMINED and c["disp"] != nd["status"]:
            overruled = c
    return dict(answered=answered, corrections=corr, carries=carries, overruled=overruled)


def notes(t):
    """The critic's and the reviewer's remarks that came with a verdict, newest last:
    `(kind, ts, verdict, body)`. A review's `ok` carries its MINOR findings in the
    body and the skill says the author reads them when they accept the tree, so they
    are listed here for the screen to put in front of the author."""
    return [(e["kind"], e["ts"], e["args"][0] if e["args"] else "", e["body"].strip())
            for e in t["log"]
            if e["kind"] in ("critic", "review") and e["body"].strip()]


def note_sessions(t):
    """`notes(t)` grouped by the session that wrote them, newest session first:
    `[dict(kind, ts, run, notes=[(ts, verdict, body)])]`, the notes in a group in the
    order they were logged. A session is the `session · review|critic · <run>` entry
    that opened it, and `ts` is when it started; a note logged outside one (a review
    run by hand, or after the session's `end`) is a group of its own at its own time."""
    groups, open_ = [], None
    for e in t["log"]:
        if e["kind"] == "session":
            open_ = None
            if e["args"] and e["args"][0] in ("critic", "review"):
                open_ = dict(kind=e["args"][0], ts=e["ts"],
                             run=e["args"][1] if len(e["args"]) > 1 else "", notes=[])
        elif e["kind"] == "end":
            open_ = None
        elif e["kind"] in ("critic", "review") and e["body"].strip():
            note = (e["ts"], e["args"][0] if e["args"] else "", e["body"].strip())
            if open_ is not None and open_["kind"] == e["kind"]:
                if not open_["notes"]:
                    groups.append(open_)
                open_["notes"].append(note)
            else:
                groups.append(dict(kind=e["kind"], ts=e["ts"], run="", notes=[note]))
    return sorted(groups, key=lambda g: g["ts"], reverse=True)


# ── commits ──────────────────────────────────────────────────────────────────

def node_commits(task, cwd=None):
    """{node id: [(sha, subject, committed-at ts)]}, newest first, from subjects
    `<task>.<n>[@<tag>]: <subject>`, on every branch HEAD can reach (the task's item
    worktree's HEAD when it has one, which also reaches the default branch)."""
    try:
        out = subprocess.run(
            ["git", "log", "--format=%H%x09%ct%x09%s", "--extended-regexp",
             "--grep=^%s\\.[0-9]+(@[a-z0-9-]+)?:" % re.escape(task)],
            capture_output=True, text=True,
            cwd=cwd or dfs_paths.worktree(task) or dfs_paths.work_root()).stdout
    except OSError:
        return {}
    found = {}
    for line in out.splitlines():
        sha, ct, subj = (line.split("\t", 2) + ["", ""])[:3]
        m = re.match(r"^(%s\.\d+(?:@%s)?):" % (re.escape(task), TAG_RE), subj)
        if m:
            at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(ct or 0)))
            found.setdefault(m.group(1), []).append((sha, subj, at))
    return found


_unpushed_seen = {}


def _git_out(cwd, *args):
    try:
        r = subprocess.run(["git", *args], capture_output=True, text=True, cwd=cwd)
    except OSError:
        return None
    return r.stdout.strip() if r.returncode == 0 else None


_default_ref_seen = {}


def default_ref(cwd=None, ttl=0.0):
    """The remote ref the default branch is on, as `origin/main` or `origin/master`, or
    None when there is none to compare with. Read from git: where `origin/HEAD` points,
    else `init.defaultBranch`, else whichever of `main` and `master` origin has. Up to
    three git processes, so a caller that asks once per task (`state.state_for`) passes a
    `ttl` and gets the answer kept that many seconds, like `unpushed`."""
    cwd = str(cwd or dfs_paths.work_root())
    hit = _default_ref_seen.get(cwd)
    if ttl and hit and time.monotonic() - hit[0] < ttl:
        return hit[1]
    got = _default_ref(cwd)
    _default_ref_seen[cwd] = (time.monotonic(), got)
    return got


def _default_ref(cwd):
    head = _git_out(cwd, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD")
    names = [head] if head else []
    configured = _git_out(cwd, "config", "--get", "init.defaultBranch")
    names += ["origin/%s" % b for b in ([configured] if configured else [])
              + list(dfs_paths.DEFAULT_BRANCHES)]
    for name in names:
        if _git_out(cwd, "rev-parse", "--verify", "--quiet", "refs/remotes/" + name):
            return name
    return None


def unpushed(cwd=None, ttl=5.0):
    """`(shas, {task: count})` for the node commits HEAD has and the default branch on
    origin (`default_ref`) lacks, or None when there is none here to compare with. That
    ref is as last fetched: nothing here touches the network. Kept `ttl` seconds, since
    the screens ask on every draw and a push moves no file their own caches are keyed by.
    Asked of this work root (no `cwd`), it also counts the commits on each item worktree's
    branch, which the main checkout's HEAD does not hold until the merge."""
    own = _unpushed_commits(str(cwd or dfs_paths.work_root()), ttl)
    if own is None:
        return None
    found = dict(own)
    if cwd is None:
        for s in dfs_paths.worktree_states():
            found.update(_unpushed_commits(str(s.parent), ttl) or {})
    tasks = {}
    for task in found.values():
        if task:
            tasks[task] = tasks.get(task, 0) + 1
    return set(found), tasks


def _unpushed_commits(key, ttl):
    """{sha: task or None} for the commits at `key`'s HEAD that origin's default branch
    lacks; None when there is nothing to compare with."""
    hit = _unpushed_seen.get(key)
    if hit and time.monotonic() - hit[0] < ttl:
        return hit[1]
    got = None
    base = default_ref(key)
    try:
        r = base and subprocess.run(["git", "log", "--format=%H%x09%s", "%s..HEAD" % base],
                                    capture_output=True, text=True, cwd=key)
        if r and r.returncode == 0:
            got = {}
            for line in r.stdout.splitlines():
                sha, _, subj = line.partition("\t")
                m = re.match(r"^(%s)\.\d+(?:@%s)?:" % (TASK_RE, TAG_RE), subj)
                got[sha] = m.group(1) if m else None
    except OSError:
        pass
    _unpushed_seen[key] = (time.monotonic(), got)
    return got


_uncommitted_seen = {}


# The log entries the runner writes for a session it ran: they say that a session
# happened, not what it found, so a file they alone changed holds no unsaved work.
RUNNER_KINDS = ("session", "end")


def _edit_kind(old, new):
    """What a task file's change from `old` to `new` holds: "edits" when anything
    outside the Log changed, "log" when only log entries other than the runner's
    came or went, "" when nothing but the runner's `session` and `end` lines did."""
    t0, s0, _ = split_sections(old)
    t1, s1, _ = split_sections(new)
    if t0 != t1 or {k: v for k, v in s0.items() if k != "Log"} != \
            {k: v for k, v in s1.items() if k != "Log"}:
        return "edits"
    a, b = parse_log(s0.get("Log")), parse_log(s1.get("Log"))
    seen = {e["text"] for e in a} ^ {e["text"] for e in b}
    return "log" if any(e["kind"] not in RUNNER_KINDS for e in a + b if e["text"] in seen) else ""


def _log_edit_kind(old, new):
    """What a log file's change from `old` to `new` holds, as `_edit_kind` says it of a
    task file: "log" when an entry other than the runner's came or went, else ""."""
    a, b = parse_log(old), parse_log(new)
    seen = {e["text"] for e in a} ^ {e["text"] for e in b}
    return "log" if any(e["kind"] not in RUNNER_KINDS for e in a + b if e["text"] in seen) else ""


def uncommitted(cwd=None, ttl=5.0):
    """{task: what}: the tasks whose files under `items/` have edits `git` has not
    committed (modified, staged or new), work that is on no branch yet, so on origin/main
    least of all. `what` is "edits" for anything but log entries, "log" when the only
    change is log entries the runner did not write (a review's notes, a raise), and the
    runner's own `session` and `end` lines alone make no entry: they are why one chain
    leaves every task it touched differing from HEAD. Empty when `.dfs/` is gitignored
    or there is no git here. Kept `ttl` seconds like `unpushed`."""
    if cwd is None:     # this work root, and each item worktree's own edits
        got = dict(uncommitted(dfs_paths.work_root(), ttl))
        for st in dfs_paths.worktree_states():
            for task, what in uncommitted(st.parent, ttl).items():
                if what and got.get(task) != "edits":
                    got[task] = what
        return got
    key = str(cwd or dfs_paths.work_root())
    hit = _uncommitted_seen.get(key)
    if hit and time.monotonic() - hit[0] < ttl:
        return hit[1]
    got = {}
    try:
        r = subprocess.run(["git", "status", "--porcelain", "-z", "--no-renames",
                            "--untracked-files=all", "--", "%s/items" % dfs_paths.STATE_DIR_NAME],
                           capture_output=True, text=True, cwd=key)
        if r.returncode == 0:
            for entry in r.stdout.split("\0"):
                m = re.search(r"(?:^|/)items/(%s)(?:\.log\.md|\.history\.md|\.md|/)" % TASK_RE, entry[3:])
                if not m:
                    continue
                what = "edits"
                if entry[3:].endswith(".log.md"):   # a log file holds entries and nothing else
                    old = subprocess.run(["git", "show", "HEAD:" + entry[3:]],
                                         capture_output=True, text=True, cwd=key)
                    try:
                        what = _log_edit_kind(old.stdout if old.returncode == 0 else "",
                                              (Path(key) / entry[3:]).read_text())
                    except OSError:
                        what = "log"
                elif entry[3:].endswith(".history.md"):
                    pass    # a history file holds nodes and nothing else: any change to it is an edit
                elif entry[:2] in (" M", "M ", "MM"):
                    old = subprocess.run(["git", "show", "HEAD:" + entry[3:]],
                                         capture_output=True, text=True, cwd=key)
                    try:
                        if old.returncode == 0:
                            what = _edit_kind(old.stdout, (Path(key) / entry[3:]).read_text())
                    except OSError:
                        pass
                if what and got.get(m.group(1)) != "edits":
                    got[m.group(1)] = what
    except OSError:
        pass
    _uncommitted_seen[key] = (time.monotonic(), got)
    return got


def reverted_shas(cwd=None):
    try:
        out = subprocess.run(["git", "log", "--format=%B", "--grep=This reverts commit"],
                             capture_output=True, text=True,
                             cwd=cwd or dfs_paths.work_root()).stdout
    except OSError:
        return set()
    return set(re.findall(r"This reverts commit ([0-9a-f]{7,40})", out))


def revert_recipe(sha):
    """The command that reverts a node commit's code and leaves `.dfs` alone.
    A node's commit carries its task file, so `git revert` would take the
    determined node's own text out with the code; and `git revert --no-commit`
    refuses to start while the task file is dirty, which it is once the session
    has written the node doing the revert. `--3way` conflicts where later
    commits moved the same lines, as a revert would. It commits nothing: the
    session commits it under its own node, with `This reverts commit <sha>.` in
    the body, which is what `reverted_shas` reads."""
    return "git diff %s^ %s -- . ':(exclude).dfs' | git apply -R --3way --index" % (sha, sha)


def kept_shas(t):
    """Commits a Determination says stay (`<sha> stays`), which are not reverted."""
    return set(m for nd in t["nodes"]
               for m in re.findall(r"\b([0-9a-f]{7,40}) stays\b",
                                   nd["fields"].get("Determination", "")))


def _git(cwd, *args, stdin=None):
    """Stdout of one git command, or None when it fails (or git is missing)."""
    try:
        r = subprocess.run(["git", *args], capture_output=True, text=True, cwd=cwd, input=stdin)
    except OSError:
        return None
    return r.stdout if r.returncode == 0 else None


def code_patch_id(cwd, before, after):
    """The git patch-id of the code change from `before` to `after` (`.dfs` left out), or
    None when there is none (an empty change, or a revision git cannot find). A patch-id
    is the same after a rebase, which gives every commit a new hash."""
    diff = _git(cwd, "diff", before, after, "--", ".", ":(exclude).dfs")
    if not diff or not diff.strip():
        return None
    out = _git(cwd, "patch-id", "--stable", stdin=diff)
    return out.split()[0] if out and out.split() else None


def unreverted_pruned(t, cwd=None):
    """Pruned or refuted nodes whose commits are still in the code, per git,
    less those a Determination says stay or a commit says it reverts.
    A rebase gives every commit a new hash, so the hashes written down no longer name
    the commits. A commit that no hash names is settled all the same when its code
    change (the patch-id) is the reverse of a reverting commit's, or equals that of a
    recorded commit git still holds, or when it has the subject of such a commit."""
    status, pruned = effective(t)
    commits = node_commits(t["task"], cwd)
    reverted = reverted_shas(cwd)
    gone = reverted | kept_shas(t)
    where = cwd or dfs_paths.worktree(t["task"]) or dfs_paths.work_root()
    left = []
    for nd in sorted(t["nodes"], key=order_key):
        if nd["id"] in pruned or status[nd["id"]] == "refuted":
            for sha, subj, _at in commits.get(nd["id"], []):
                if not any(sha.startswith(g) or g.startswith(sha) for g in gone):
                    left.append((nd["id"], sha, subj))
    if not left:
        return []
    ids, subjects = set(), set()        # what the settled commits look like now
    for g in gone:                      # a recorded hash git still holds (a rebase keeps it a while)
        full = (_git(where, "rev-parse", "--verify", "--quiet", g + "^{commit}") or "").strip()
        if full and not any(full == c[0] for cs in commits.values() for c in cs):
            subj = (_git(where, "log", "-1", "--format=%s", full) or "").strip()
            if subj:
                subjects.add(subj)
            pid = code_patch_id(where, full + "^", full)
            if pid:
                ids.add(pid)
    for full in (_git(where, "log", "--format=%H", "--grep=This reverts commit") or "").split():
        pid = code_patch_id(where, full, full + "^")    # the reverse of a revert is what it undid
        if pid:
            ids.add(pid)
    out = []
    for nid, sha, subj in left:
        pid = code_patch_id(where, sha + "^", sha)
        if subj in subjects or (pid and pid in ids):
            continue
        out.append((nid, sha, subj))
    return out


# ── the one-line views ───────────────────────────────────────────────────────

def outline(t, det_limit=None):
    """The tree as indented lines: id, effective status, title, determination. `det_limit` cuts a
    Determination longer than that many characters at a word (a history-format task keeps every
    one whole in its history file, so a briefing that lists all of them cuts them and says where
    the rest is)."""
    status, pruned = effective(t)
    asleep = dormant(t)
    nodes = by_id(t)
    sup = superseded_by(t, status)
    depth = {}
    for nd in sorted(t["nodes"], key=order_key):
        p = nd["parent"]
        depth[nd["id"]] = depth.get(p, -1) + 1 if p in nodes else 0
    lines = []

    def work(parent, d):
        for nd in sorted((n for n in t["nodes"]
                          if (n["parent"] if n["parent"] in nodes else None) == parent),
                         key=order_key):
            st = ("superseded" if nd["id"] in sup else
                  "pruned" if nd["id"] in pruned else
                  status[nd["id"]] if status[nd["id"]] != "open" or nd["id"] not in asleep
                  else "dormant")
            det = nd["fields"].get("Determination", "")
            if det_limit and len(det) > det_limit:
                det = det[:det_limit].rsplit(" ", 1)[0] + " …"
            lines.append("%s%s [%s] %s%s" % ("  " * d, nd["id"], st, nd["title"],
                                             (" — " + det) if det else ""))
            work(nd["id"], d + 1)
    work(None, 0)
    return lines


def node_text(nd):
    """A node as written in the task file, each shelved field put back from the archive
    (`load` has already merged it into `fields` and named it in `from_archive`)."""
    back = nd.get("from_archive", ())
    out = []
    for line in nd["raw"]:
        m = FIELD_RE.match(line)
        k = field_name(m.group(1)) if m else None
        out.append("%s: %s" % (m.group(1), nd["fields"][k]) if k in back else line)
    return "\n".join(out)


# A settled node's Determination in the digest, at most this many characters. Shelved
# Determinations come back whole through `load`, and a task whose verdicts are long would
# otherwise have a digest larger than its file (W75's was).
DIGEST_DET = 240


FOLD_ORDER = ("Parent", "Tags", "Supersedes", "Status", "Approach", "Hypothesis", "Evidence",
              "Determination", "Ask", "Corrects", "Prunes")


def folded_text(nd):
    """A history node as it stands now: each field once, as `taskhistory.parse` folded it
    (the last line of a field that holds one value wins, `Evidence:` bullets all kept).
    `nd["text"]` is the section as written, which `show --raw` prints."""
    out = ["### %s · %s" % (nd["id"], nd["title"])]
    for k in FOLD_ORDER:
        if k == "Evidence":
            if nd["evidence"]:
                out += ["Evidence:"] + ["- " + e for e in nd["evidence"]]
        elif nd["fields"].get(k):
            out.append("%s: %s" % (k, nd["fields"][k]))
    return "\n".join(out)


def supersession_chain(t, nid, status=None):
    """The ids of every node `nid` replaced and was replaced by, oldest first, `nid` in its
    place. The first link each way is followed, and a loop in a hand-written file ends it."""
    nodes = by_id(t)
    newer = superseded_by(t, status)
    back, cur = [], nid
    while True:
        prev = next((x for x in (nodes[cur].get("supersedes") or ()) if x in nodes and x not in back
                     and x != nid), None)
        if prev is None:
            break
        back.append(prev)
        cur = prev
    fwd, cur = [], nid
    while newer.get(cur):
        nxt = next((x for x in newer[cur] if x not in fwd and x != nid and x not in back), None)
        if nxt is None:
            break
        fwd.append(nxt)
        cur = nxt
    return back[::-1] + [nid] + fwd


def names_node(entry, nid, t):
    """Whether a log entry is about `nid`: its head or body holds the id as a whole word, or it
    answers a raise that does."""
    pat = re.compile(r"(?<![\w.@])%s(?![\w@]|\.\d)" % re.escape(nid))
    if pat.search(entry["text"]):
        return True
    if entry["kind"] == "answer" and entry["args"]:
        raised = next((e for e in t["log"] if e["ts"] == entry["args"][0]), None)
        return bool(raised and pat.search(raised["text"]))
    return False


def one_line(nd, st):
    det = " ".join(nd["fields"].get("Determination", "").split())
    return "%s [%s] %s%s" % (nd["id"], st, nd["title"], (" — " + det) if det else "")


def show_node(t, nid, raw=False):
    """Everything the task knows of one node: its text, its children, the chain of nodes it
    replaced or was replaced by (read oldest first from either end) and every log entry that
    names it."""
    nodes = by_id(t)
    status, _pruned = effective(t)
    sup = superseded_by(t, status)
    nd = nodes[nid]
    out = [nd["text"].rstrip("\n") if raw and nd.get("text") else
           folded_text(nd) if nd.get("text") else node_text(nd)]
    shown = lambda i: "superseded" if i in sup else status[i]
    if nid in sup:
        out.append("\nSuperseded by: " + ", ".join(sup[nid]))
    kids = sorted((n for n in t["nodes"] if n["parent"] == nid), key=order_key)
    if kids:
        out += ["", "Children:"] + ["  " + one_line(k, shown(k["id"])) for k in kids]
    chain = supersession_chain(t, nid, status)
    if len(chain) > 1:
        out += ["", "Supersession chain, oldest first:"] + [
            "  %s%s" % (one_line(nodes[i], shown(i)), "   <- this node" if i == nid else "") for i in chain]
    said = [e for e in t["log"] if e["kind"] not in ("session", "end") and names_node(e, nid, t)]
    if said:
        out += ["", "Log:"] + [e["text"] for e in said]
    return "\n".join(out)


def tagged(t, tag):
    """The nodes of `t` carrying `tag`, oldest first."""
    return sorted((nd for nd in t["nodes"] if tag in (nd.get("tags") or ())), key=order_key)


def digest(t):
    """The task as a session can carry on from it: every section but the Tree and the Log
    whole, each live open node whole, and every other node (determined, parked, pruned or
    waiting under a parked one) as one line with its parent and Determination.

    Determined nodes are most of a long task file (the Approach text alone is half), and a
    session working the next node does not need them in full: the Determination says what
    each settled. `node_text` gives any one back whole, so nothing is hidden, only not
    carried by default."""
    out = [t["title"] or "# %s" % t["task"], ""]
    for name in t["order"]:
        body = t["sections"].get(name, "")
        if name == "Raises" and t.get("new_format"):
            # The file's Raises is written by `tree.py status` and goes stale when a raise or an
            # answer is logged; the log, which `load` read, is what is true now.
            import taskhistory
            body = "\n".join(taskhistory.raises_lines(t))
        if name not in ("Tree", "Log") and body:
            out += ["## %s" % name, "", body, ""]
    if "Live tree" in t["sections"]:
        # A status file (docs/history-format.md): its Live tree and Raises are already the digest, so
        # what a session reads is the file, and no node of the history adds to it.
        return "\n".join(out).rstrip() + "\n"
    status, pruned = effective(t)
    asleep = dormant(t)
    out += ["## Tree (digest)", "",
            "Settled nodes are one line each; `tree.py show %s <id>` prints one whole." % t["task"], ""]
    if t.get("tree_pre"):
        out += [t["tree_pre"], ""]
    for nd in sorted(t["nodes"], key=order_key):
        nid, st = nd["id"], status[nd["id"]]
        if nid not in pruned and nid not in asleep and st == "open":
            out += ([""] if out[-1] else []) + [node_text(nd), ""]
            continue
        label = "pruned" if nid in pruned else st if st != "open" else "dormant"
        parent = nd["parent"]
        det = " ".join(nd["fields"].get("Determination", "").split())
        if len(det) > DIGEST_DET:   # a long one is cut at a word; `show` has the rest
            det = det[:DIGEST_DET].rsplit(" ", 1)[0] + " …"
        out.append("- %s [%s] %s%s%s" % (nid, label, nd["title"],
                                         " · Parent: %s" % parent if parent else "",
                                         " — " + det if det else ""))
    return "\n".join(out).rstrip() + "\n"


BODY_WAIT = 1.0     # seconds to wait for a body to start, and for a quiet writer to go on


def body_wait(env=None):
    """The wait: DFS_BODY_WAIT (seconds) if it is a number above zero, else BODY_WAIT."""
    env = os.environ if env is None else env
    try:
        seconds = float(env.get("DFS_BODY_WAIT", ""))
    except ValueError:
        return BODY_WAIT
    return seconds if seconds > 0 else BODY_WAIT


def read_body(stream=None, wait=None):
    """The text sent on stdin, or "" when none is sent.

    A terminal sends none. An agent's shell hands over a pipe that stays open and is never
    written, so a plain `read()` waits for ever. This waits `wait` seconds (DFS_BODY_WAIT,
    else BODY_WAIT) for the first bytes, then reads to the end of input, and stops early if
    the writer goes quiet for that long. A heredoc, a file redirect and `echo ... |` arrive
    well inside it. When it stops with the writer still open, it says so on stderr, so a slow
    piped body is not lost without a word."""
    stream = sys.stdin if stream is None else stream
    wait = body_wait() if wait is None else wait
    try:
        if stream.isatty():
            return ""
        fd = stream.fileno()
    except (AttributeError, ValueError, OSError):
        return stream.read()            # not a real file (a test's stand-in): read it
    chunks = []
    ended = False
    while select.select([fd], [], [], wait)[0]:
        chunk = os.read(fd, 65536)
        if not chunk:
            ended = True
            break
        chunks.append(chunk)
    if not ended:
        print("dfs_tree: stdin was still open after %gs; read %d byte%s and went on. "
              "Set DFS_BODY_WAIT (seconds) to wait longer for a slow writer."
              % (wait, sum(map(len, chunks)), "" if sum(map(len, chunks)) == 1 else "s"),
              file=sys.stderr)
    return b"".join(chunks).decode("utf-8", errors="replace")


def main(argv):
    try:
        return _main(argv)
    except (ValueError, FileNotFoundError, dfs_paths.NoBranch) as e:
        print("dfs_tree: %s" % e, file=sys.stderr)
        return 2


def task_of_log_target(target):
    """The task a `log` command writes to. A node id (`W13.4`) given in the task's place is
    taken as its task, with a note on stderr; one the task does not have is refused. Anything
    else is returned as it came, so a missing task keeps its own error."""
    split = split_id(target)
    if exists(target) or not split or not exists(split[0]):
        return target
    if target not in {nd["id"] for nd in load(split[0])["nodes"]}:
        raise ValueError("%s has no node %s" % (split[0], target))
    print("dfs_tree: %s is a node id; logging to its task %s" % (target, split[0]), file=sys.stderr)
    return split[0]


def _main(argv):
    if len(argv) >= 3 and argv[1] == "log":
        task, kind, args = task_of_log_target(argv[2]), argv[3] if len(argv) > 3 else "", argv[4:]
        by = None
        for i, a in enumerate(args):          # `--by agent:<session>` or `--by=...`: who composed the text
            if a == "--by" or a.startswith("--by="):
                by = a[5:] if a != "--by" else (args[i + 1] if i + 1 < len(args) else "")
                args = args[:i] + args[i + (1 if a != "--by" else 2):]
                break
        body = read_body()
        print(append_log(task, kind, args, body, os.environ.get("DFS_LOG_AT") or None, by=by))
        return 0
    if len(argv) >= 5 and argv[1] == "add":
        approach = read_body()
        print(add_node(argv[2], " ".join(argv[4:]), None if argv[3] == "-" else argv[3], approach))
        return 0
    if len(argv) == 4 and argv[1] == "start":
        print("dfs_tree: %s started" % start_node(argv[2], argv[3]))
        return 0
    if len(argv) == 3 and argv[1] == "compact":
        print("dfs_tree: moved %d log entries to %s"
              % (compact(argv[2]), dfs_paths.rel(archive_path(argv[2]))))
        return 0
    if len(argv) == 3 and argv[1] == "splitlog":
        print("dfs_tree: moved %d log entries to %s"
              % (split_log(argv[2]), dfs_paths.rel(log_part(argv[2], "" if dfs_paths.worktree(argv[2]) else dfs_paths.branch_tag()))))
        return 0
    if len(argv) >= 3 and argv[1] == "shelve":
        n = shelve(argv[2], tuple(argv[3:]))
        print("dfs_tree: moved %d Approach and Hypothesis field%s to %s"
              % (n, "" if n == 1 else "s", dfs_paths.rel(archive_path(argv[2]))))
        for line in shelve_report(argv[2]):
            print("dfs_tree: " + line)
        return 0
    if len(argv) == 3 and argv[1] == "migrate":
        import taskhistory                  # imports this module, so not at the top
        for tag, r in taskhistory.migrate_task(argv[2], write=True).items():
            print("dfs_tree: %s: %d nodes, %d log entries, nothing lost"
                  % (dfs_paths.rel(taskhistory.history_part(argv[2], tag)),
                     r["history"].count("\n### "), len(r["log"])))
        return 0
    if len(argv) == 3 and argv[1] == "status":
        import taskhistory
        for tag in part_tags(argv[2]):
            if history_part(argv[2], tag).exists():
                taskhistory.write_status(argv[2], tag)
                print("dfs_tree: wrote the Live tree and Raises of %s" % dfs_paths.rel(part_path(argv[2], tag)))
        return 0
    if len(argv) == 3 and argv[1] == "show":
        t = load(argv[2])
        print("\n".join(outline(t)) or "(no nodes)")
        return 0
    if len(argv) == 3 and argv[1] == "digest":
        print(digest(load(argv[2])), end="")
        return 0
    if len(argv) >= 4 and argv[1] == "show":
        t = load(argv[2])
        nodes = by_id(t)
        raw = "--raw" in argv[3:]
        ids = [a for a in argv[3:] if a != "--raw"]
        for nid in ids:
            if nid not in nodes:
                raise ValueError("%s has no node %s" % (argv[2], nid))
        print("\n\n".join(show_node(t, nid, raw) for nid in ids))
        return 0
    if len(argv) in (3, 4) and argv[1] == "tag":
        tag = argv[-1]
        tasks = [argv[2]] if len(argv) == 4 else [k for k in task_ids() if history_part(k).exists()]
        found = []
        for k in tasks:
            t = load(k)
            status, _ = effective(t)
            sup = superseded_by(t, status)
            found += [folded_text(nd) + "\nStatus now: %s" % ("superseded" if nd["id"] in sup else status[nd["id"]])
                      if nd.get("text") else node_text(nd) for nd in tagged(t, tag)]
        print("\n\n".join(found) or "(no node tagged %s)" % tag)
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
