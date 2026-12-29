#!/usr/bin/env python3
"""The roadmap's own invariants, checked against HEAD.

Every task file is a decision tree (`tree.py`), and the mechanisms built on it
fail silently when its shape is wrong: an answer naming no raise leaves the task
blocked for ever, a node whose parent does not exist falls off the tree, and an
edited log line or a rewritten determination erases what the author reviews. So:

  refused, even with --warn:
    - a task file whose heading does not name its own id
    - a node in a part that is not its tag's: `W13.4@fx` lives in `items/W13/fx.md`,
      `W13.4` in `items/W13.md`
    - a node or log entry ADDED to a part other than this branch's (`dfs_paths.
      branch_tag`), or added at all on a detached HEAD: each branch writes only its
      own part, which is what lets two branches on one task merge without conflict.
      Skipped while git is committing a merge, which brings other branches' parts. While
      a rebase is in progress, the nodes and log entries of the commit being replayed
      (REBASE_HEAD) count as already there, since they were judged where they were made;
      what a hand-made commit adds beyond them is judged as usual
    - a node id used twice, a Parent that does not exist or comes later, a Status
      that is not open | parked | confirmed | refuted, a Corrects naming no correction
      or backtrack, a Prunes with no Corrects or naming a node that does not exist or is
      neither the corrected node nor below it
    - a log line that is not a well-formed entry, an unknown kind, an answer naming
      no raise, a correction or a backtrack naming no node
    - AGAINST HEAD: a log entry removed or edited (the log only grows; merges may
      reorder it; an entry older than the author's last answer, correction or accept
      may LEAVE when the archive holds it whole under a `**Log**:` line, which is
      `tree.py compact`), a node removed, or a DETERMINED node whose status,
      determination, evidence, approach or hypothesis changed — a determined node is
      history, and what the author makes of it later is a correction in the log,
      never an edit. Two exceptions, which are how a file over its budget shrinks:
      an evidence line may LEAVE the task file when the task's archive
      (`.dfs/archive/items/<task>.md`) holds it verbatim, as one whole item under
      that node's own heading; and an Approach or Hypothesis may become `archived.`, a
      Determination its first clause and `(archived.)`, when the archive's latest
      `**<id> <field>**:` line holds it verbatim (`tree.py shelve`). The archive is then the only copy, so it only grows,
      at its end: HEAD's nonblank lines must open it, in order, since a line's
      heading is the nearest one above it
    - a node, new in this commit or with its Ask changed, that states an `Ask:`
      (`check_no_new_ask`): a choice the author may want the other way is a Hypothesis.
      An Ask already at HEAD stays as committed
    - a live node, new in this commit or with its Hypothesis changed, that states a
      Hypothesis naming no interactive artefact: a `.dfs/artefacts/<name>.html` that
      exists and has an input, button, select, textarea or details with a handler
      (addEventListener or onclick and the like) answering it, a submit button (a
      `<button>` or `<input type="submit">` outside an HTML comment), the template's
      the template's `dfs-correct` button used by its script (buttons that only pick an
      option do not send) and a directive posted to `/artefact-state/` (`check_assumptions`).
      A node already at HEAD is judged as committed, and a merge commit judges none
      (the other branch's commits were judged there)
    - a task file or an archive HEAD holds, deleted (the limit case of the two
      rules above; a staged rename is followed, not refused). A task retired on
      purpose is the author's rewrite of history, committed with --no-verify
    - a task file (or archive) newly naming a file in `.dfs/artefacts` that is on disk but
      not in the index: the author's attached picture or document is uploaded by the web
      server, which commits nothing, so the commit carrying the text must carry the
      file or a push, a clone or `git clean` loses it (`check_attachments`)
    - a task file over the size budget that this commit grew
  warned:
    - a live node, new or with its Hypothesis changed, whose answer page never says what
      would show the assumption wrong (`falsifier_notes`; printed as a note, never refused)
    - a coordinate (`file.js:123`) in a task file this commit changes: it rots with no sign

A commit is judged on what it CHANGES. A shape fault in the first group that HEAD's
copy of the file already has is not this commit's and is not refused, so a rule added
after a task was written does not hold every later commit on it hostage; nor is a name
of an unstaged artefact that HEAD's text already carried.

The commit that ADOPTS a roadmap written before the guard brings task files into git
that HEAD does not hold, and is judged against nothing for those files when the author
says it is one, by committing with DFS_ADOPT=1 in the environment: every finding on them
is printed as grandfathered and none refuses, including the size budget and the artefacts
their text names, which it need not stage. That holds whether git holds no task file or
holds some (a blanket `.*` rule, with a few force-added), but never for a file HEAD holds,
and never off the default branch (`main`, `master`; one with no commit yet counts), neither
on an item branch `dfs/<task>` nor on a branch a session works in place: an adoption is
committed on the default branch. Without it that commit is judged in full, and says so when
it refuses, since a task file HEAD lacks is also new work: a session's first node, committed
on `dfs/<task>` or on a branch worked in place, is no adoption.

⚠️ A GITIGNORED `.dfs` (`dfs_paths.ignored`) holds nothing at HEAD, so every check
AGAINST HEAD above has nothing to compare and passes, and the hook never calls this,
since no commit stages `.dfs`. What still runs is the rest, on the working tree: `run.sh`
prints it after each session there, as a warning. That is the cost of keeping `.dfs` as planning:
an edited determined node is not caught, and the session's own rule is what keeps it.

With --staged (the pre-commit hook passes it) every task file and archive is read
from the INDEX, which is what the commit will hold; without it, from the working
tree. A move staged without its archive copy is refused only under --staged.

Run:  python3 <scripts>/check.py [--warn] [--staged] [--merge]
Exit: 0 clean, 1 violation (0 with --warn when only warnings).
"""
import collections
import difflib
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths as dfs_paths  # noqa: E402
import state as dfs_state  # noqa: E402  (HANDOFF_BUDGET lives with the brief that warns about it)
import tree as dfs_tree   # noqa: E402

# A coordinate is a path carrying a line number. It is the most rot-prone thing a
# handoff can say: it survives no refactor and announces nothing when it breaks.
COORD = re.compile(r"\b[\w./-]+\.(?:js|mjs|ts|tsx|py|hs|sql|l|css|html|sh|md):\d+")


def log_rel(rel):
    """A part's log file, relative to `items/`, as `dfs_tree.log_part` names it:
    `W13.md` -> `W13.log.md`, `W13/fx.md` -> `W13/fx.log.md`."""
    return str(rel)[:-3] + ".log.md"


class Snapshot:
    """What one run of the guard asks git, asked once.

    The guard reads HEAD's and the index's copy of every file of every task (task, log,
    archive, history) and asks where a staged rename came from. Done one `git show` at a
    time that is thousands of processes. Here HEAD's tree, the index and the staged renames
    are listed once each, and the blobs come through one `git cat-file --batch` that stays
    open. Paths are relative to the roadmap's own directory, as `HEAD:./name` spelled them.
    `main` makes one and drops it when it returns; outside `main` the helpers ask git for
    each file, as they always did."""

    def __init__(self, state: Path):
        self.state = state
        self.head = self._listing(["ls-tree", "-r", "-z", "HEAD", "--", "."], tree=True)
        self.index = self._listing(["ls-files", "-s", "-z", "--", "."], tree=False)
        self.indexed = self._run(["rev-parse", "--git-dir"]).returncode == 0
        self.blobs = {}
        self.batch = None
        self._renames = None

    def _run(self, args):
        return subprocess.run(["git"] + args, cwd=self.state, capture_output=True)

    def _listing(self, args, tree):
        """`{path: blob id}` from an `ls-tree -r` (`mode type id<TAB>path`) or an
        `ls-files -s` (`mode id stage<TAB>path`, stage 0 only) listing; empty when git
        fails, as with no HEAD yet."""
        r = self._run(args)
        out = {}
        for rec in r.stdout.split(b"\0") if r.returncode == 0 else ():
            meta, _, name = rec.partition(b"\t")
            f = meta.decode().split()
            if len(f) != 3:
                continue
            if tree and f[1] == "blob" or not tree and f[2] == "0" and f[0] != "160000":
                out[os.fsdecode(name)] = f[2] if tree else f[1]
        return out

    def artefact_names(self):
        """The names the index holds directly under `.dfs/artefacts`, or None where there
        is no git to ask (the callers then ask for themselves)."""
        if not self.indexed:
            return None
        return {k[len("artefacts/"):] for k in self.index
                if k.startswith("artefacts/") and "/" not in k[len("artefacts/"):]}

    def read(self, listing, rel):
        """The text of `rel` in a listing, or None when it is not there."""
        sha = listing.get(str(rel))
        if sha is None:
            return None
        if sha not in self.blobs:
            self.blobs[sha] = self._blob(sha)
        return self.blobs[sha]

    def _blob(self, sha):
        if self.batch is None:
            self.batch = subprocess.Popen(["git", "cat-file", "--batch"], cwd=self.state,
                                          stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.batch.stdin.write(sha.encode() + b"\n")
        self.batch.stdin.flush()
        head = self.batch.stdout.readline().split()
        if len(head) != 3:   # `<id> missing`
            return None
        data = self.batch.stdout.read(int(head[2]) + 1)[:-1]
        # what `subprocess.run(..., text=True)` made of the bytes of one `git show`
        return data.decode().replace("\r\n", "\n").replace("\r", "\n")

    def renames(self):
        """`(prefix, [(from, to)])`: the staged renames, as git names them (from the top
        of the repo), and the path from there to the roadmap's directory."""
        if self._renames is None:
            prefix = self._run(["rev-parse", "--show-prefix"])
            pairs = []
            if prefix.returncode == 0:
                r = self._run(["diff", "--cached", "-M", "--diff-filter=R", "--name-status", "HEAD"])
                for line in r.stdout.decode().splitlines():
                    parts = line.split("\t")
                    if len(parts) == 3:
                        pairs.append((parts[1], parts[2]))
            self._renames = (prefix.stdout.decode().strip() if prefix.returncode == 0 else None, pairs)
        return self._renames

    def close(self):
        if self.batch is not None:
            self.batch.stdin.close()
            self.batch.wait()
            self.batch.stdout.close()
            self.batch = None


_snap = None


def at_head(path: Path):
    """HEAD's copy, or None when the file is not in HEAD yet.

    Asked of the roadmap's OWN checkout, and spelled `HEAD:./<name>` so the answer
    does not depend on where in that repo the roadmap folder sits — it is meant to
    be lifted out, and `HEAD:<repo-relative path>` would have to be rewritten when
    it is.
    """
    state = dfs_paths.state()
    rel = path.relative_to(state)
    if _snap is not None:
        text = _snap.read(_snap.head, rel)
        if text is not None:
            return text
    else:
        r = subprocess.run(["git", "show", f"HEAD:./{rel}"], cwd=state,
                           capture_output=True, text=True)
        if r.returncode == 0:
            return r.stdout
    was = renamed_from(rel)
    if was:
        if _snap is not None:
            prefix = _snap.renames()[0]
            if was.startswith(prefix):   # inside the roadmap's directory: in the listing
                return _snap.read(_snap.head, was[len(prefix):])
        r = subprocess.run(["git", "show", f"HEAD:{was}"], cwd=state,
                           capture_output=True, text=True)
        return r.stdout if r.returncode == 0 else None
    return None


def staged(path: Path):
    """The index's copy, or None when the file is not staged at all."""
    rel = path.relative_to(dfs_paths.state())
    if _snap is not None:
        return _snap.read(_snap.index, rel)
    r = subprocess.run(["git", "show", f":./{rel}"], cwd=dfs_paths.state(),
                       capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


def _parts(paths, sub):
    """The task parts among `paths` (relative to `.dfs`), as paths relative to `sub`."""
    out = set()
    for p in paths:
        if p.startswith(sub + "/") and dfs_tree.part_of(p[len(sub) + 1:]):
            out.add(p[len(sub) + 1:])
    return out


def staged_names(sub: str):
    """The task parts the index holds under `.dfs/<sub>`: `W13.md`, `W13/fx.md`."""
    r = subprocess.run(["git", "ls-files", "--", f"{sub}/"], cwd=dfs_paths.state(),
                       capture_output=True, text=True)
    return _parts(r.stdout.split(), sub)


def head_names(sub: str):
    """The task parts HEAD holds under `.dfs/<sub>`: a file this commit deletes is
    still one to judge, or deleting it would be the one edit nothing checks."""
    r = subprocess.run(["git", "ls-tree", "-r", "--name-only", "HEAD", "--", f"{sub}/"],
                       cwd=dfs_paths.state(), capture_output=True, text=True)
    return _parts(r.stdout.split(), sub)


def disk_names(sub: str):
    base = dfs_paths.state() / sub
    return _parts((str(p.relative_to(dfs_paths.state())) for p in base.glob("**/*.md")), sub)


def merging():
    """Whether git is committing a merge, which brings in other branches' parts:
    `--merge` from the pre-merge-commit hook, which git runs before it writes
    MERGE_HEAD, or MERGE_HEAD for a conflicted merge finished by `git commit`."""
    if "--merge" in sys.argv:
        return True
    r = subprocess.run(["git", "rev-parse", "-q", "--verify", "MERGE_HEAD"],
                       cwd=dfs_paths.state(), capture_output=True, text=True)
    return r.returncode == 0


def rebasing():
    """Whether git is replaying commits in a rebase (`git rebase`, or `--continue` after a
    conflict): the commit in front of you was judged when it was first made. The rebase runs
    on a detached HEAD, and onto a base that may not hold the task file yet, so every node
    reads as added by it."""
    for marker in ("rebase-merge", "rebase-apply"):
        r = subprocess.run(["git", "rev-parse", "--git-path", marker],
                           cwd=dfs_paths.state(), capture_output=True, text=True)
        path = Path(r.stdout.strip())
        if r.returncode == 0 and r.stdout.strip() and \
                (path if path.is_absolute() else dfs_paths.state() / path).exists():
            return True
    return False


def replayed_base(task, head, replayed):
    """What a hand-made commit at a rebase stop is judged against for the writer,
    Hypothesis and Ask rules: HEAD's copy plus the nodes and log entries of the commit
    being replayed (`replayed`, REBASE_HEAD's copy, or None) that HEAD lacks. They were
    judged where they were made; anything else the commit adds is judged as usual."""
    if not replayed:
        return head
    if not head:
        return replayed
    base, extra = dfs_tree.parse(head, task), dfs_tree.parse(replayed, task)
    had_nodes = {nd["id"] for nd in base["nodes"]}
    had_log = {e["text"].rstrip() for e in base["log"]}
    base["nodes"] += [nd for nd in extra["nodes"] if nd["id"] not in had_nodes]
    base["log"] += [e for e in extra["log"] if e["text"].rstrip() not in had_log]
    return dfs_tree.render(base)


def replayed_log(head_log, replayed):
    """The log file a hand-made commit at a rebase stop is judged against: HEAD's copy
    plus the entries of the commit being replayed (`replayed`, REBASE_HEAD's copy of the
    log file, or None) that HEAD lacks, as `replayed_base` does for the task file."""
    if not replayed or not replayed.strip():
        return head_log
    had = {e["text"].rstrip() for e in dfs_tree.parse_log(head_log)}
    new = [e["text"] for e in dfs_tree.parse_log(replayed) if e["text"].rstrip() not in had]
    return "\n".join([head_log.rstrip()] * bool(head_log.strip()) + new) + "\n" if new else head_log


def replayed_copy(path: Path):
    """REBASE_HEAD's copy of `path`: the commit a rebase stopped on, or None."""
    state = dfs_paths.state()
    r = subprocess.run(["git", "show", f"REBASE_HEAD:./{path.relative_to(state)}"],
                       cwd=state, capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


def check_writer(task, tag, here, text, head, logtext="", head_log=""):
    """What this commit ADDED to a part that is not this branch's: the one rule that
    keeps two branches from writing the same file. `here` is None on a detached HEAD,
    where nothing may be added at all."""
    if here == tag:
        return []
    now = dfs_tree.with_log_file(dfs_tree.parse(text or "", task), logtext)
    was = dfs_tree.with_log_file(dfs_tree.parse(head or "", task), head_log)
    had_nodes = {nd["id"] for nd in was["nodes"]}
    had_log = {e["text"].rstrip() for e in was["log"]}
    added = [nd["id"] for nd in now["nodes"] if nd["id"] not in had_nodes]
    added += ["the log entry at %s" % e["ts"] for e in now["log"]
              if e["text"].rstrip() not in had_log]
    if not added:
        return []
    if here is None:
        return ["this commit adds %s on a detached HEAD, which has no tag to write under. "
                "Commit from a branch" % ", ".join(added)]
    return ["this commit adds %s to the part of %s, and this branch writes only its own "
            "(%s). Add it there, with ids tagged %s" % (
                ", ".join(added), "the default branch" if not tag else "branch tag " + tag,
                dfs_paths.rel(dfs_tree.part_path(task, here)),
                "@" + here if here else "with nothing (the default branch)")]


def renamed_sources():
    """The paths, relative to `.dfs`, that a staged rename moves away from."""
    if _snap is not None:
        prefix, pairs = _snap.renames()
        return {old[len(prefix):] for old, _ in pairs if old.startswith(prefix)} if pairs else set()
    state = dfs_paths.state()
    prefix = subprocess.run(["git", "rev-parse", "--show-prefix"], cwd=state,
                            capture_output=True, text=True).stdout.strip()
    r = subprocess.run(["git", "diff", "--cached", "-M", "--diff-filter=R",
                        "--name-status", "HEAD"], cwd=state,
                       capture_output=True, text=True)
    return {parts[1][len(prefix):] for parts in (ln.split("\t") for ln in r.stdout.splitlines())
            if len(parts) == 3 and parts[1].startswith(prefix)}


def check_archive(task, now, head):
    """The archive holds the only copy of what moved into it, so it only grows, and
    only at its END: HEAD's nonblank lines must open the new archive, in order.
    Order is part of the record, because `archived_evidence` gives each line to the
    nearest heading above it; a reorder, or a heading wedged into a node's section,
    would hand one node's evidence to another with every line still present."""
    was = [ln.rstrip() for ln in head.splitlines() if ln.strip()]
    got = [ln.rstrip() for ln in now.splitlines() if ln.strip()]
    diff = next((k for k, ln in enumerate(was) if k >= len(got) or got[k] != ln), None)
    if diff is None:
        return []
    return ["the archive's line %d at HEAD (%r) is not where HEAD had it: removed, "
            "edited, moved, or something was inserted before it; the archive is the "
            "only copy of what moved into it, so it only grows, at its end"
            % (diff + 1, was[diff][:60])]


def renamed_from(rel: Path):
    """Where this file was in HEAD, when the commit in front of you MOVES it.

    ⚠️ Without this the guard fails open exactly when the roadmap is relocated: no
    copy at the new path means no HEAD to compare against, so the append-only check
    is skipped and every standing id reads as one this commit is adding. The state
    directory can move — out of the tool folder, into `.dfs`, or with a repo being
    reorganised — so its own move is a case the check has to survive rather than a
    one-off. Only a STAGED rename is followed: an unstaged move is not yet a commit
    to judge.
    """
    if _snap is not None:
        prefix, pairs = _snap.renames()
        want = None if prefix is None else prefix + str(rel)
        return next((old for old, new in pairs if new == want), None)
    state = dfs_paths.state()
    prefix = subprocess.run(["git", "rev-parse", "--show-prefix"], cwd=state,
                            capture_output=True, text=True)
    if prefix.returncode != 0:
        return None
    want = prefix.stdout.strip() + str(rel)
    r = subprocess.run(["git", "diff", "--cached", "-M", "--diff-filter=R",
                        "--name-status", "HEAD"], cwd=state,
                       capture_output=True, text=True)
    for line in r.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) == 3 and parts[2] == want:
            return parts[1]
    return None


def read_tokens(task, text, archive="", logtext=""):
    """The tokens a session reads of one part of a task: its digest (`dfs_tree.digest`),
    counted as the check counts a file, four characters to a token."""
    t = dfs_tree.with_log_file(dfs_tree.with_archive(dfs_tree.parse(text, task), archive), logtext)
    return len(dfs_tree.digest(t)) // 4


def handoff_verdict(now_tok: int, was_tok: int, budget: int):
    """What a handoff's size says about the commit in front of you: refuse, note, or nothing.

    A TRANSITION, not a count — the same rule the ids below are held to. Three of these
    files are already over the budget, so a flat `<= budget` would refuse every commit
    that touched one and be switched off inside a day. What is refused is a commit that
    makes an over-budget file WORSE; a file over it that shrinks or holds still is a
    note, which is the state a session is expected to work out of and improve.

    ⚠️ Crossing the budget refuses too, and falls out of the same expression: a file
    under it in HEAD and over it now has grown, by definition.
    """
    if now_tok > budget and now_tok > was_tok:
        return "refuse"
    if now_tok > budget:
        return "note"
    return None


def check_shape(task, text, archive="", tag="", whole=None, logtext=""):
    """What is wrong with one part of a task, as a list of sentences. What an entry
    names (an answer's raise, a Corrects' correction, a Parent) is looked up in
    `whole`, the task with every part combined (`dfs_tree.combine`), since it may be in
    another branch's part; alone, the part is the whole task."""
    bad = []
    t = dfs_tree.with_log_file(dfs_tree.with_archive(dfs_tree.parse(text, task), archive), logtext)
    w = whole or t
    if not re.match(r"^# %s(?![\w@.-])" % re.escape(task), t["title"] or ""):
        bad.append("its heading is %r, which does not name %s" % (t["title"], task))
    seen, nums = set(), {nd["id"]: nd for nd in w["nodes"]}
    gone = dfs_tree.deleted_ids(w)
    for nd in t["nodes"]:
        if nd["id"] in seen:
            bad.append("node %s is defined twice" % nd["id"])
        seen.add(nd["id"])
        if nd.get("tag", "") != tag:
            bad.append("node %s is in the part of %s; it belongs in %s" % (
                nd["id"], "tag " + tag if tag else "the default branch",
                dfs_paths.rel(dfs_tree.part_path(task, nd.get("tag", "")))))
        if nd["status"] not in dfs_tree.STATUSES:
            bad.append("%s has Status %r (one of %s)" % (
                nd["id"], nd["fields"].get("Status"), ", ".join(dfs_tree.STATUSES)))
    corrections = {e["ts"] for e in w["log"] if e["kind"] in ("correct", "backtrack")}
    for nd in t["nodes"]:
        p = nd["parent"]
        if p and p not in nums:
            bad.append("%s names Parent %s, which does not exist" % (nd["id"], p))
        elif p and nums[p].get("tag", "") == nd.get("tag", "") and nums[p]["n"] >= nd["n"]:
            bad.append("%s names Parent %s, made after it — a node's parent comes first"
                       % (nd["id"], p))
        c = nd["fields"].get("Corrects")
        if c and c not in corrections:
            bad.append("%s says Corrects %s, and no correction or backtrack has that timestamp"
                       % (nd["id"], c))
        pr = nd["fields"].get("Prunes")
        if pr:
            ids = re.findall(r"[\w@.]+", pr)
            if not c:
                bad.append("%s says Prunes, but has no Corrects: only the node that carries a "
                           "correction out cuts what is below the corrected node" % nd["id"])
            else:
                corrected = next((e["args"][0] for e in w["log"] if e["ts"] == c
                                  and e["kind"] == "correct" and e["args"]), None)
                # The corrected node itself may be named: it is dropped with its subtree.
                below = ({corrected} | {d["id"] for d in dfs_tree.descendants(w, corrected)}
                         if corrected in nums else set())
                if corrected is None:
                    bad.append("%s says Prunes, but its Corrects %s is not an author's "
                               "correction (a backtrack already withdraws what is below)"
                               % (nd["id"], c))
                    ids = []
                for i in ids:
                    if i not in nums:
                        bad.append("%s says Prunes %s, which does not exist" % (nd["id"], i))
                    elif i not in below:
                        bad.append("%s says Prunes %s, which is neither %s, the node the "
                                   "correction at %s corrected, nor below it" % (nd["id"], i, corrected, c))
                    elif i in dfs_tree.lineage(w, nd["id"]):
                        bad.append("%s says Prunes %s, which is %s: the node that carries a "
                                   "correction out cannot cut itself or an ancestor of itself"
                                   % (nd["id"], i, "itself" if i == nd["id"]
                                      else "an ancestor of it"))
                if not ids:
                    bad.append("%s says Prunes with no node id" % nd["id"])
    raises = {e["ts"] for e in w["log"] if e["kind"] == "raise"}
    for i, line in enumerate(logtext.splitlines()):   # a node or section here would be read by nobody
        if line.startswith("#") and not (i == 0 and line.startswith("# ")):   # only the title
            bad.append("the log file holds the heading %r: it is entries only" % line[:40])
    for line in (t["sections"].get("Log", "") + "\n" + logtext).splitlines():
        if line.startswith("- ") and not dfs_tree.LOG_HEAD.match(line):
            bad.append("log line %r is not `- <ts> · <kind> · <args>`" % line[:60])
    for e in t["log"]:
        if e["kind"] not in dfs_tree.KINDS:
            bad.append("log entry %s has unknown kind %r" % (e["ts"], e["kind"]))
        if e["kind"] in ("answer", "settled") and (not e["args"] or e["args"][0] not in raises):
            bad.append("the %s at %s names no raise" % (e["kind"], e["ts"]))
        if e["kind"] in ("correct", "backtrack"):
            if not e["args"] or (e["args"][0] not in nums and e["args"][0] not in gone):
                bad.append("the %s at %s names no node" % (
                    "correction" if e["kind"] == "correct" else "backtrack", e["ts"]))
            elif e["kind"] == "correct" and len(e["args"]) > 1 \
                    and e["args"][1] not in ("confirmed", "refuted"):
                bad.append("the correction at %s says %r (confirmed | refuted)"
                           % (e["ts"], e["args"][1]))
    return bad


ARCHIVE_NODE = re.compile(r"^(?:#+\s+|\*\*)(%s)(?![\w@.-])" % dfs_tree.NODE_RE)


def archived_evidence(archive):
    """Each node's evidence as the archive holds it: {node id: {item text}}.

    A node's section starts at a heading or bold line that opens with its id
    (`**W13.1 Evidence**:`, `## W13.1`) and ends at the next heading or bold line.
    An item is a `- ` line with its continuation lines joined and whitespace
    collapsed, and is compared WHOLE: a moved line must be one item under its own
    node, never a substring of the archive, or `for: it ran` would count as held
    by any other node's `for: it ran on nothing`."""
    held, node, item = {}, None, None
    for line in archive.splitlines():
        s = line.strip()
        if s.startswith("#") or s.startswith("**"):
            m = ARCHIVE_NODE.match(s)
            node, item = (m.group(1) if m else None), None
        elif s.startswith("- ") and node:
            item = [s[2:]]
            held.setdefault(node, []).append(item)
        elif s and item is not None:
            item.append(s)
        else:
            item = None
    return {n: {" ".join(" ".join(it).split()) for it in items}
            for n, items in held.items()}


def check_history(task, text, head, archive="", logtext="", head_log=""):
    """What this commit rewrote that it may only have added to.

    `archive` is the task's `.dfs/archive/items/<task>.md`. A determined node's
    evidence line that is gone from the task file is MOVED, not rewritten, when the
    archive holds it word for word as one whole item under that node's own section
    (whitespace aside, since a parsed line has its continuations joined; see
    `archived_evidence`). The author's answer to W13's raise of 2026-09-27 chose
    this over exempting the runner's log lines or committing with --no-verify:
    without it a task file over its budget can neither shrink nor grow, so no node
    on it has a legal commit. Status and Parent stay immutable; they are what the
    tree and the critic read.

    A determined node's Approach and Hypothesis move the same way, by the author's answer
    to W19's raise of 2026-09-28: the field becomes `archived.` only when the
    archive's latest `**<id> <field>**:` line holds HEAD's wording verbatim, which is
    what `dfs_tree.load` puts back. So does its Determination (W115), which becomes
    `dfs_tree.shelf_stub`: its first clause then `(archived.)`. Any other change to
    either is an edit of history."""
    bad = []
    held = archived_evidence(archive)
    now = dfs_tree.with_log_file(dfs_tree.parse(text, task), logtext)
    was = dfs_tree.with_log_file(dfs_tree.parse(head, task), head_log)
    now_log = {e["text"].rstrip() for e in now["log"]}
    moved = {e["text"].rstrip() for e in dfs_tree.archived_log(archive)}
    # A fresh parse, not `dict(now)`: `with_archive` writes shelved Approaches
    # and Hypotheses back into the nodes it is given, and a shallow copy shares them with
    # `now`, which then reads as a commit that un-shelved every one of them.
    cut = dfs_tree.log_cutoff(dfs_tree.with_log_file(
        dfs_tree.with_archive(dfs_tree.parse(text, task), archive), logtext)["log"])
    for e in was["log"]:
        key = e["text"].rstrip()
        if key in now_log or (key in moved and e["ts"] < cut):
            continue
        bad.append("the log entry %s · %s was removed or edited; the log only grows, and "
                   "only an entry older than the author's last word (%s) may leave, "
                   "whole, to the archive's `**Log**:` (`tree.py compact`)"
                   % (e["ts"], e["kind"], cut or "none yet"))
    now_nodes = dfs_tree.by_id(now)
    for nd in was["nodes"]:
        cur = now_nodes.get(nd["id"])
        if cur is None:
            if nd["id"] in dfs_tree.deleted_ids(now):
                continue
            bad.append("node %s was removed; a node is history — refute it instead, or "
                       "delete it with a `delete` entry naming it (`tree.py` delete_node)"
                       % nd["id"])
            continue
        if nd["status"] not in dfs_tree.DETERMINED:
            continue
        for k in ("Status", "Parent"):
            if (cur["fields"].get(k) or "") != (nd["fields"].get(k) or ""):
                bad.append("%s was %s at HEAD and this commit changed its %s. A determined "
                           "node is history; a later view of it is a correction in the log"
                           % (nd["id"], nd["status"], k))
        shelf = dfs_tree.archived_fields(archive).get(nd["id"], {})
        for k in dfs_tree.SHELVED:
            was_v, now_v = nd["fields"].get(k) or "", cur["fields"].get(k) or ""
            if now_v == was_v:
                continue
            if now_v == dfs_tree.shelf_stub(k, was_v) and \
                    " ".join(shelf.get(k, "").split()) == " ".join(was_v.split()):
                continue
            bad.append("%s was %s at HEAD and this commit changed its %s. A determined "
                       "node's %s may only become `%s`, with the archive's latest "
                       "`**%s %s**:` line holding it verbatim (`tree.py shelve %s`)"
                       % (nd["id"], nd["status"], k, k, dfs_tree.shelf_stub(k, was_v),
                          nd["id"], k, task))
        missing = [ev for ev in nd["evidence"] if ev not in cur["evidence"]
                   and " ".join(ev.split()) not in held.get(nd["id"], ())]
        if missing:
            bad.append("%s was %s at HEAD and this commit removed or edited its evidence "
                       "(%r), and its part's archive does not hold it verbatim"
                       % (nd["id"], nd["status"], missing[0][:60]))
    return bad


# An assumption's artefact is named by its path inside the Hypothesis (`dfs_tree.ARTEFACT_REF`).
# Interactive is the page having a control and a handler that answers it: a looked-at
# picture is a raise's artefact, not an assumption's, and a button nothing listens to is a
# picture. A floor, not a proof of a good page: the author's reading of the page judges that.
ARTEFACT_REF = dfs_tree.ARTEFACT_REF
CONTROL = dfs_tree.CONTROL
HANDLER = dfs_tree.HANDLER

# And it must be able to correct: reach `/artefact-state/<its file>` and send a `directive`, which is
# how the author corrects the node from the page (web.py `artefact_state`).
SUBMITS_DIRECTIVE = re.compile(r"/artefact-state/")


def can_rule(page):
    return bool(SUBMITS_DIRECTIVE.search(page) and re.search(r"\bdirective\b", page))


def check_assumptions(task, text, head, read, archive="", head_archive=""):
    """A Hypothesis must name an interactive artefact (`.dfs/artefacts/<name>.html`).

    Judged on a live node that is new in this commit, whose Hypothesis changed since
    HEAD, or that was parked at HEAD and is open again: a node already at HEAD with
    its Hypothesis unchanged is history and keeps the wording it was committed with.
    A parked or refuted node's assumption is moot (`dfs_tree.assumed`) and is not
    judged. `read` gives a file's text as it will be committed (None when absent).
    HEAD's text is read with HEAD's archive (`head_archive`), as the current text is
    with its own: a Hypothesis shelved since HEAD is the same Hypothesis."""
    bad = []
    t = dfs_tree.with_archive(dfs_tree.parse(text, task), archive)
    was = ({nd["id"]: nd for nd in
            dfs_tree.with_archive(dfs_tree.parse(head, task), head_archive)["nodes"]}
           if head else {})
    for nd in t["nodes"]:
        h = (nd["fields"].get("Hypothesis") or "").strip()
        if not h or h == dfs_tree.SHELF_STUB or nd["status"] in ("parked", "refuted"):
            continue
        old = was.get(nd["id"])
        if old and (old["fields"].get("Hypothesis") or "").strip() == h \
                and old["status"] not in ("parked", "refuted"):
            continue
        names = ARTEFACT_REF.findall(h)
        if not names:
            bad.append("%s states a Hypothesis and names no artefact. Draw an interactive "
                       "page that explains the assumption and lets the author decide it, "
                       "and name it in the Hypothesis as `.dfs/artefacts/<uuid>.html` "
                       "(templates/_TEMPLATE_ANSWER.html)" % nd["id"])
            continue
        why = []
        for name in names:
            page = read(dfs_paths.artefacts() / name)
            if page is None:
                why.append("%s does not exist" % name)
            elif dfs_tree.has_placeholder_option(page):
                why.append("%s still has the template's placeholder options (\"Take the first "
                           "option: ...\"): write them as the decisions, or delete the fieldset "
                           "when the Correct button says it all" % name)
            elif CONTROL.search(page) and HANDLER.search(page) and not can_rule(page):
                why.append("%s cannot correct its node (it must POST {directive: <what to do "
                           "instead>} to /artefact-state/<its file name>, as "
                           "templates/_TEMPLATE_ANSWER.html does)" % name)
            elif not CONTROL.search(page) or not HANDLER.search(page):
                why.append("%s is not interactive (it needs an <input>, <button>, <select>, "
                           "<textarea> or <details> and a handler that answers it: "
                           "addEventListener or an onclick-style attribute)" % name)
            elif not dfs_tree.has_submit_button(page):
                why.append("%s has no submit button (a <button> or an <input type=\"submit\"> "
                           "outside an HTML comment), so the author cannot send a correction from it: "
                           "templates/_TEMPLATE_ANSWER.html's Correct button does" % name)
            elif not dfs_tree.has_send_button(page, dfs_tree.RULE_IDS):
                why.append("%s has buttons but none that sends a correction: it needs <button id=\"dfs-correct\"> "
                           "that its script uses (buttons that only pick an option do not send), "
                           "as templates/_TEMPLATE_ANSWER.html's does" % name)
            else:
                break
        else:
            bad.append("%s names no usable artefact for its Hypothesis: %s"
                       % (nd["id"], "; ".join(why)))
    return bad


def coordinates(text):
    """Each coordinate (`file.js:123`) in the task file's prose, as (line number, hit):
    not in the log, nor on a comment or heading line."""
    in_log, found = False, []
    for n, line in enumerate(text.splitlines(), 1):
        if line.startswith("## "):
            in_log = line.strip() == "## Log"
        if in_log or line.lstrip().startswith(("<", "#")):
            continue
        found += [(n, hit) for hit in COORD.findall(line)]
    return found


def old_coordinates(head, text):
    """For each line number of `text`, the coordinates of the lines of `head` it is aligned
    with: the line itself when unchanged, or the old lines of the block it replaces. A
    coordinate on a line `text` adds, wherever it stands, is this commit's."""
    old, new = head.splitlines(), text.splitlines()
    held = {}
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag in ("equal", "replace"):
            hits = {h for line in old[i1:i2] for h in COORD.findall(line)}
            for j in range(j1, j2):
                held[j + 1] = hits
    return held


def check_attachments(text, head=None):
    """One refusal per file in `.dfs/artefacts` that `text` names and that git's index
    does not hold. Nothing else stages the author's upload; see `dfs_tree.untracked_artefacts`.
    A name `head` (HEAD's text) already carried is not this commit's to carry: the commit
    that wrote it was judged, and refusing it again would hold every later commit hostage
    to a file nobody is attaching now."""
    had = set(dfs_tree.ATTACHED_REF.findall(head or ""))
    return ["names .dfs/artefacts/%s, which is on disk but not staged. Stage it with this "
            "file (`git add .dfs/artefacts/%s`): the author attached it, and nothing else "
            "will commit it" % (n, n)
            for n in dfs_tree.untracked_artefacts(text, _snap.artefact_names() if _snap else None)
            if n not in had]


def check_no_new_ask(task, text, head):
    """No node may gain or change an `Ask:`. A choice the author may want the other way
    is a Hypothesis, which says what would show it wrong and carries evidence and an
    artefact; an Ask has none of those, so nothing can refute it. An Ask already at HEAD,
    unchanged, is history and still parses, displays and counts; deleting one is allowed."""
    was = ({nd["id"]: nd for nd in dfs_tree.parse(head, task)["nodes"]} if head else {})
    bad = []
    for nd in dfs_tree.parse(text, task)["nodes"]:
        ask = (nd["fields"].get("Ask") or "").strip()
        old = was.get(nd["id"])
        if ask and (not old or (old["fields"].get("Ask") or "").strip() != ask):
            bad.append("%s adds an Ask. Write it as a Hypothesis instead: the assumption, "
                       "`Wrong if` what would show it wrong, evidence, and an artefact "
                       "(templates/_TEMPLATE_ANSWER.html)" % nd["id"])
    return bad


# A node that points at another instead of saying the thing. SKILL.md: a session, the
# critic and the screen each read ONE node without the rest of the tree.
BACKREF = re.compile(r"^\s*(see|as in|same as|as for|fix what|the other|per|like)\b|"
                     r"\b(see|as in|same as|what) %s\b" % dfs_tree.NODE_RE, re.I)


def standalone_notes(task, text, head=None, archive=""):
    """Notes (not violations) on nodes new in `text`, against the standalone rule: an
    Approach that is a pointer ("Fix what W9.6 found", "See W9.6.") or too short to
    say what to do. A node with no Approach at all (one the author added by hand) is left
    alone. Advice only: the guard does not refuse a commit for it."""
    t = dfs_tree.with_archive(dfs_tree.parse(text, task), archive)
    old = {nd["id"] for nd in dfs_tree.parse(head, task)["nodes"]} if head else set()
    out = []
    for nd in t["nodes"]:
        if nd["id"] in old:
            continue
        for field in ("Approach", "Determination"):
            v = (nd["fields"].get(field) or "").strip()
            if not v or v == "archived.":
                continue
            if BACKREF.search(v) or (field == "Approach" and len(v) < 25):
                out.append("%s %s reads as a pointer or too short to stand alone: %r. "
                           "Name the file, the fault and the check itself." % (
                               nd["id"], field, v[:50]))
    return out


# "Wrong if ...", or the same said as a ruling: "Refute this if ...", "Refuted if ...",
# "If you want X, refute the node". Not any "refuted ... if" in running prose.
FALSIFIER_ON_PAGE = re.compile(
    r"wrong if|would (?:show|prove)[^.<]{0,30}wrong"
    r"|\brefute (?:this|it|the (?:node|assumption|hypothesis))\b[^.<]{0,30}\bif\b|\brefuted if\b"
    r"|\bif you (?:want|meant|mean|need)\b[^.<]{0,80}\brefute", re.I)
# What the author sees of a page is its text: a phrase only in a comment, script or style is not on it.
HIDDEN_IN_PAGE = re.compile(r"<!--.*?-->|<(script|style)\b.*?</\1\s*>", re.S | re.I)


def falsifier_notes(task, text, head, read, archive="", head_archive=""):
    """Notes (not violations) on a live Hypothesis, new or changed in `text`, whose named
    answer page never says what would show the assumption wrong. The web page's correct
    form shows only the page, so a page without it asks the author to rule without the test.
    Judged on the same nodes as `check_assumptions`. Advice only: the guard does not
    refuse a commit for it, and a page that does not exist is that check's to refuse."""
    t = dfs_tree.with_archive(dfs_tree.parse(text, task), archive)
    was = ({nd["id"]: nd for nd in
            dfs_tree.with_archive(dfs_tree.parse(head, task), head_archive)["nodes"]}
           if head else {})
    out = []
    for nd in t["nodes"]:
        h = (nd["fields"].get("Hypothesis") or "").strip()
        if not h or h == dfs_tree.SHELF_STUB or nd["status"] in ("parked", "refuted"):
            continue
        old = was.get(nd["id"])
        if old and (old["fields"].get("Hypothesis") or "").strip() == h \
                and old["status"] not in ("parked", "refuted"):
            continue
        pages = [read(dfs_paths.artefacts() / n) for n in ARTEFACT_REF.findall(h)]
        pages = [p for p in pages if p is not None]
        if pages and not any(FALSIFIER_ON_PAGE.search(HIDDEN_IN_PAGE.sub('', p)) for p in pages):
            out.append("%s's answer page never says what would show the assumption wrong. "
                       "The web page's correct form shows only the page: put the `Wrong if` "
                       "test on it, in words the author can check." % nd["id"])
    return out


# ── the history format (docs/history-format.md): a task with a history file ──
# Its nodes live in the history file and its status file is small, so the rules above read
# a "virtual" old-format text built from the two, and the rules below hold what is only true
# of the new format: the hand-kept lines to the history, the generated tree to the history,
# and the history to its own past.

def history_rel(rel):
    """A part's history file, relative to `items/`: `W13.md` -> `W13.history.md`."""
    return str(rel)[:-3] + ".history.md"


def virtual_text(task, text, hist):
    """An old-format text for a part with a history: the status file's hand-kept sections,
    then a `## Tree` of every history node as it stands now, so the node rules can read it.
    `text` itself when the part has no history."""
    if hist is None or text is None:
        return text
    import taskhistory
    head, secs = taskhistory._split_status(text)
    out = list(head)
    for name, lines in secs:
        if name not in taskhistory.GENERATED + taskhistory.LEGACY:
            out += lines
    nodes = taskhistory.parse(hist, task)["nodes"]
    out += ["", "## Tree", ""]
    for nd in nodes:
        # `Tags:` and `Supersedes:` are the new format's: the old reader would run them into the line above
        out += [l for l in dfs_tree.folded_text(nd).split("\n")
                if not l.startswith(("Tags:", "Supersedes:"))] + [""]
    return "\n".join(out) + "\n"


def virtual_text_kept(task, text):
    """A status file without its generated sections: what a session keeps by hand."""
    import taskhistory
    head, secs = taskhistory._split_status(text)
    return "\n".join(head + [l for n, ls in secs if n not in taskhistory.GENERATED for l in ls])


def decision_lines(text, section="Decisions in force"):
    """The `- ` lines of a status file's `## Decisions in force` (or of `section`)."""
    out, on = [], False
    for line in (text or "").splitlines():
        m = dfs_tree.SECTION_HEAD.match(line)
        if m:
            on = m.group(1).strip() == section
        elif on and line.startswith("- "):
            out.append(line)
    return out


def cites(line):
    """(node ids, answer timestamps) in the parenthesis that ends a decision line."""
    m = re.search(r"\(([^()]*)\)\s*$", line)
    c = m.group(1) if m else ""
    ids = re.findall(r"(?<![\w@.-])%s(?![\w@.-])" % dfs_tree.NODE_RE, c)
    return ids, re.findall(r"\banswer ([0-9TZ:-]+)", c)


def check_decisions(task, text, head, whole, head_whole):
    """What is wrong with the decision lines of a status file against the history (`whole`):
    a line must cite a node or answer that exists (1), every cited node confirmed, and one of
    them not superseded, since a line may cite the chain of nodes that shaped it (2); and a
    line unchanged since HEAD may not cite a node this commit made superseded (3), because
    the commit that confirms a node with `Supersedes:` must rewrite the lines it retires."""
    bad = []
    nodes = dfs_tree.by_id(whole)
    # the status the tools show, with the author's corrections applied, not the file's Status line
    status, _ = dfs_tree.effective(whole)
    sup = dfs_tree.superseded_by(whole, status)
    old_sup = dfs_tree.superseded_by(head_whole, dfs_tree.effective(head_whole)[0]) if head_whole else {}
    answers = {e["ts"] for e in whole["log"] if e["kind"] == "answer"}
    old_lines = set(decision_lines(head)) if head else set()
    for line in decision_lines(text):
        ids, ans = cites(line)
        what = "decision %r" % line[2:50]
        if not ids and not ans:
            bad.append("%s cites no node or answer, so nothing can check it; end it with (<node id>, <date>)" % what)
            continue
        gone = [i for i in ids if i not in nodes] + ["answer " + a for a in ans if a not in answers]
        if gone:
            bad.append("%s cites %s, which does not exist" % (what, ", ".join(gone)))
            continue
        unconfirmed = [i for i in ids if status[i] != "confirmed"]
        if unconfirmed:
            bad.append("%s cites %s, which is not confirmed" % (what, ", ".join(unconfirmed)))
            continue
        fresh = [i for i in ids if i in sup and i not in old_sup]
        if fresh and line in old_lines:
            bad.append("%s still cites %s, which %s now supersedes; rewrite the line or remove it"
                       % (what, fresh[0], ", ".join(sup[fresh[0]])))
        elif ids and not ans and all(i in sup for i in ids):
            bad.append("%s cites only superseded nodes (%s); cite the node that replaced them or remove the line"
                       % (what, ", ".join(ids)))
    for line in decision_lines(text, "Not taken"):
        ids, _ans = cites(line)
        what = "not taken %r" % line[2:50]
        if not ids:
            bad.append("%s cites no node, so nothing can check it; end it with (<refuted node id>, <date>)" % what)
            continue
        gone = [i for i in ids if i not in nodes]
        if gone:
            bad.append("%s cites %s, which does not exist" % (what, ", ".join(gone)))
        elif not any(status[i] == "refuted" for i in ids):
            bad.append("%s cites %s, none of which is refuted; a Not taken line cites the refuted node"
                       % (what, ", ".join(ids)))
    return bad


def check_live_tree(task, tag, text, whole):
    """Every open, started or parked node of the part is in the status file's Live tree, and
    nothing else is (`taskhistory.live_ids`): a stale tree hides work or shows work that is done."""
    import taskhistory
    nodes = dfs_tree.by_id(whole)
    want = {i for i in taskhistory.live_ids(whole) if nodes[i].get("tag", "") == tag}
    have = {nd["id"] for nd in dfs_tree.parse_nodes(dfs_tree.parse(text, task)["sections"].get("Live tree", ""), task)}
    bad = []
    if want - have:
        bad.append("the Live tree lacks %s, which is open, started or parked; `tree.py status %s` writes it"
                   % (", ".join(sorted(want - have)), task))
    if have - want:
        bad.append("the Live tree holds %s, which is not open, started or parked; `tree.py status %s` writes it"
                   % (", ".join(sorted(have - want)), task))
    return bad


def check_history_grows(hist, head_hist, merge=False):
    """The history file only grows: every nonblank line HEAD held is still there, in order.
    A merge may interleave the two sides, so there each line need only be kept as often."""
    new = [l for l in hist.splitlines() if l.strip()]
    old = [l for l in head_hist.splitlines() if l.strip()]
    if merge:
        short = list((collections.Counter(old) - collections.Counter(new)).elements())
        miss = short[0] if short else None
    else:
        i, miss = 0, None
        for line in old:
            while i < len(new) and new[i] != line:
                i += 1
            if i == len(new):
                miss = line
                break
            i += 1
    return [] if miss is None else [
        "the history file lost or changed the line %r. It only grows: a line is added "
        "at the end of its node's section, and a change is a new line that says so" % miss[:60]]


def main() -> int:
    """Judge the commit, asking git once for what it holds (`Snapshot`)."""
    global _snap
    if not dfs_paths.has_roadmap():
        return 0
    _snap = Snapshot(dfs_paths.state())
    # whether git ignores `.dfs` is one answer for the whole run, and the guard asks it for
    # each task file that names an attachment (`dfs_tree.untracked_artefacts`)
    asked, real_ignored = [], dfs_paths.ignored

    def ignored_once():
        if not asked:
            asked.append(real_ignored())
        return asked[0]
    dfs_paths.ignored = ignored_once
    try:
        return _judge()
    finally:
        dfs_paths.ignored = real_ignored
        _snap.close()
        _snap = None


def _judge() -> int:
    warn_only = "--warn" in sys.argv
    # Silent when this directory has no roadmap: the guard runs from a repo's
    # pre-commit hook, and a repo with no roadmap is not a violation.
    if not dfs_paths.has_roadmap():
        return 0
    from_index = "--staged" in sys.argv

    def read(path):
        if from_index:
            return staged(path)
        return path.read_text() if path.exists() else None

    def names(sub):
        return staged_names(sub) if from_index else disk_names(sub)

    fatal, bad = [], []
    items_dir = dfs_paths.items()
    arc_dir = dfs_paths.state() / "archive" / "items"
    moved = renamed_sources()
    now_items = names("items")
    for rel in sorted(names("archive/items") | head_names("archive/items") | now_items):
        arc = arc_dir / rel
        was = at_head(arc)
        if was is not None and "archive/items/%s" % rel in moved:
            continue   # moved away whole, as `tree.py delete_task` does: the copy is the record
        if was is not None:
            fatal += ["%s: %s" % (dfs_paths.rel(arc), b)
                      for b in check_archive(dfs_tree.part_of(rel)[0], read(arc) or "", was)]
    for rel in sorted(head_names("items") - now_items):
        if "items/%s" % rel not in moved:
            fatal.append("%s was deleted. A task file's log and determined nodes are "
                         "history, and a deleted file is every node removed at once"
                         % dfs_paths.rel(items_dir / rel))
    try:
        here = dfs_paths.branch_tag()
        # ⚠ A detached HEAD has no part of its own to write, a stopped rebase included: the
        # tag finds a rebasing item's task file (W265) but must not widen this rule.
        if dfs_paths.branch() is None:
            here = None
    except dfs_paths.NoBranch as e:
        here = None
        if dfs_paths.branch() is not None:   # two branches with one tag, not detached
            fatal.append(str(e))
    # also: the other parent's commits were judged there. A rebase replays commits that
    # were judged where they were made: they are exempt, a hand-made commit's own additions
    # are not (`replayed_base`)
    judge_writer = not merging()
    in_rebase = rebasing()
    # A commit that first brings a committed roadmap's task files into git has nothing to
    # judge them against: what they hold was written before the guard saw them, under
    # whatever rules stood then. Their findings are grandfathered, shown and not refused,
    # and every later commit is judged on what it changes. But a task file HEAD lacks is
    # also new work: a new roadmap's first node, committed on an item branch `dfs/<task>`,
    # on a branch a session works in place when the checkout is off main, or in a repo
    # with no commit; a task written from the screen is first committed with its first
    # node (`branch.py` `carry_uncommitted`). Nothing in the commit tells the two apart,
    # so the author says so: an adoption is committed with DFS_ADOPT=1 in the environment
    # and no other commit is one.
    # A roadmap git already holds in part (a blanket `.*` rule that hides all but the
    # task files someone force-added) is adopted the same way: the author's DFS_ADOPT=1
    # grandfathers each staged task file HEAD does not hold, and never one it does.
    # A session's first node of a new task lands on an item branch `dfs/<task>`, or in place on
    # whatever branch the checkout is on when it is off main, so an adoption is committed
    # nowhere else than the default branch: off it the variable does nothing and the hint is
    # not printed. A default branch with no commit yet still adopts, since that is where a
    # roadmap is first committed; the author's DFS_ADOPT=1 is what tells it from a first node.
    off_default = dfs_paths.branch() not in dfs_paths.DEFAULT_BRANCHES
    declared = (from_index and not dfs_paths.ignored() and not off_default
                and os.environ.get("DFS_ADOPT") == "1")
    adds_new = False
    grand = []
    tasks = {}
    for rel in now_items:
        task, tag = dfs_tree.part_of(rel)
        tasks.setdefault(task, {})[tag] = rel
    for task in sorted(tasks):
        # a part with a history file is new format (`virtual_text`); its history is None otherwise
        parts = {tag: (read(items_dir / rel) or "", read(arc_dir / rel) or "",
                       read(items_dir / log_rel(rel)) or "", read(items_dir / history_rel(rel)))
                 for tag, rel in tasks[task].items()}
        whole = dfs_tree.combine(task, [(g, x, a, lg, h) for g, (x, a, lg, h) in parts.items()])
        # what HEAD held of the task, to judge its copy by the rules of its own whole
        old_parts = [(g, at_head(items_dir / tasks[task][g]),
                      at_head(arc_dir / tasks[task][g]) or "",
                      at_head(items_dir / log_rel(tasks[task][g])) or "",
                      at_head(items_dir / history_rel(tasks[task][g]))) for g in parts]
        head_whole = dfs_tree.combine(task, [(g, x, a, lg, h) for g, x, a, lg, h in old_parts if x is not None])
        for tag, (text, arc, logtext, hist) in sorted(parts.items()):
            held = len(fatal), len(bad)
            path = items_dir / tasks[task][tag]
            rel = dfs_paths.rel(path)
            head = at_head(path)
            head_arc = at_head(arc_dir / tasks[task][tag]) or ""
            head_log = at_head(items_dir / log_rel(tasks[task][tag])) or ""
            head_hist = at_head(items_dir / history_rel(tasks[task][tag]))
            new_fmt, head_new = hist is not None, head is not None and head_hist is not None
            vtext, varc = (virtual_text(task, text, hist), "") if new_fmt else (text, arc)
            vhead, vharc = (virtual_text(task, head, head_hist), "") if head_new else (head, head_arc)
            adopting = declared and head is None
            adds_new = adds_new or (from_index and head is None)
            shape = check_shape(task, vtext, varc, tag, whole, logtext)
            if head is not None:   # a fault HEAD already had is not this commit's
                had = collections.Counter(check_shape(task, vhead, vharc, tag, head_whole, head_log))
                fresh = []
                for b in shape:   # counted: a second fault with the same text is new
                    if had[b] > 0:
                        had[b] -= 1
                    else:
                        fresh.append(b)
                shape = fresh
            fatal += ["%s: %s" % (rel, b) for b in shape]
            fatal += ["%s %s" % (rel, b) for b in check_attachments(
                text + "\n" + arc + "\n" + logtext + "\n" + (hist or ""),
                None if head is None else head + "\n" + head_arc + "\n" + head_log + "\n" + (head_hist or ""))]
            if head is not None and new_fmt == head_new:   # the commit that moves a task to the new format has no like to judge by
                fatal += ["%s: %s" % (rel, b) for b in check_history(task, vtext, vhead, varc, logtext, head_log)]
            if head_new and not new_fmt:
                fatal.append("%s: the history file was deleted; it is the task's whole record" % rel)
            if new_fmt:
                held_bad = collections.Counter(
                    check_decisions(task, head, None, head_whole, None) if head_new else ())
                for b in check_decisions(task, text, head if head_new else None, whole, head_whole):
                    if held_bad[b] > 0:
                        held_bad[b] -= 1
                    else:
                        fatal.append("%s: %s" % (rel, b))
                fatal += ["%s: %s" % (rel, b) for b in check_live_tree(task, tag, text, whole)]
                if head_new:
                    fatal += ["%s: %s" % (dfs_paths.rel(items_dir / history_rel(tasks[task][tag])), b)
                              for b in check_history_grows(hist, head_hist, not judge_writer)]
            wbase = replayed_base(task, head, replayed_copy(path)) if in_rebase and not new_fmt else vhead
            wlog = (replayed_log(head_log, replayed_copy(items_dir / log_rel(tasks[task][tag])))
                    if in_rebase else head_log)
            if judge_writer:   # a merge brings in nodes judged on their own branch
                fatal += ["%s: %s" % (rel, b)
                          for b in check_assumptions(task, vtext, wbase, read, varc, vharc)]
            if judge_writer:
                fatal += ["%s: %s" % (rel, b) for b in check_no_new_ask(task, vtext, wbase)]
            if judge_writer and (here is not None or dfs_paths.branch() is None):
                fatal += ["%s: %s" % (rel, b) for b in check_writer(task, tag, here, vtext, wbase, logtext, wlog)]
            # What a session reads is the digest (live nodes whole, settled ones a line), so that
            # is what the 10,000-token budget counts; the file itself has a much larger ceiling.
            now_tok = read_tokens(task, text, arc, logtext)
            was_tok = read_tokens(task, head, head_arc, head_log) if head is not None else 0
            kept = lambda x: len(virtual_text_kept(task, x)) // 4
            budget = dfs_state.HANDOFF_BUDGET
            verdict = handoff_verdict(now_tok, was_tok, budget)
            file_now = len(text) // 4
            file_was = (len(head) // 4) if head is not None else 0
            file_verdict = handoff_verdict(file_now, file_was, dfs_state.FILE_CEILING)
            if file_verdict == "refuse" and verdict != "refuse":
                verdict, now_tok, was_tok, budget = file_verdict, file_now, file_was, dfs_state.FILE_CEILING
            if verdict == "refuse" and adopting:
                verdict = "note"
            # The status file is the one size rule of a new-format task, and it bounds what is kept
            # by hand: adding a node grows the generated Live tree only, so it is never refused for size.
            if verdict == "refuse" and new_fmt and head_new and kept(text) <= kept(head):
                verdict = "note"
            if verdict == "refuse":
                grew = ("ADDS it" if head is None
                        else f"GREW it (~{was_tok:,} before)")
                what = ("the file's size" if budget == dfs_state.FILE_CEILING
                        else "the digest a session reads of it")
                fatal.append(
                    f"{rel} is ~{now_tok:,} tokens, over the {budget:,} budget, and this commit\n"
                    f"    {grew}. It is {what} that is over: a session carries on from the\n"
                    "    digest of a task, live nodes whole and each settled node a line. Shorten the live nodes and\n"
                    "    the settled nodes' Determinations, or move settled history to\n"
                    "    .dfs/archive/ (`tree.py shelve %s` moves determined nodes'\n"
                    "    Approaches and Hypotheses there)." % task)
            elif verdict == "note":
                print(f"dfs_check: note — {rel} is ~{now_tok:,} tokens, over the "
                      f"{budget:,} budget. Not grown here.")
            for note in standalone_notes(task, vtext, vhead, varc):
                print(f"dfs_check: note — {rel}: {note}")
            if judge_writer:
                for note in falsifier_notes(task, vtext, wbase, read, varc, vharc):
                    print(f"dfs_check: note — {rel}: {note}")
            held_hits = old_coordinates(head, text) if head is not None else {}
            for n, hit in coordinates(text) if text != head else ():
                if hit in held_hits.get(n, ()):   # on a line HEAD's copy held, or an edit of one
                    continue
                bad.append(f"{rel} line {n} carries a coordinate, '{hit}'. Name a thing by "
                           "what makes it that thing; a line number rots with no sign.")
            if adopting:
                grand += fatal[held[0]:] + bad[held[1]:]
                del fatal[held[0]:], bad[held[1]:]
    tasks = now_items

    if grand:
        print("dfs_check: note — DFS_ADOPT is set, so this commit adopts the task files git does\n"
              "  not hold yet and what they already hold is grandfathered: the %d finding%s below %s\n"
              "  not refused, and every later commit is judged only on what it changes."
              % (len(grand), "" if len(grand) == 1 else "s", "is" if len(grand) == 1 else "are"))
        for g in grand:
            print(f"    - {g}")

    if not bad and not fatal:
        print("dfs_check: clean (%d task file%s)" % (len(tasks), "" if len(tasks) == 1 else "s"))
        return 0
    print("dfs_check: the roadmap broke its own rules.\n")
    for b in fatal + bad:
        print(f"  - {b}")
    if adds_new and fatal and not declared and not dfs_paths.ignored() and not off_default:
        print("\n  If this commit adopts task files written before the guard, commit it again with\n"
              "  DFS_ADOPT=1 in the environment, and the old findings of the files git does not\n"
              "  hold yet are not refused.")
    if warn_only and not fatal:
        print("\n  (warning only — not blocking this commit)")
        return 0
    if warn_only:
        print("\n  (--warn covers only the warnings above)")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
