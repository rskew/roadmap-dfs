#!/usr/bin/env python3
"""The runner's loop, driven end to end against a stub agent, in a real git repo.

What it pins is the part no session decides: that the runner records each session in
the task's Log, runs a critic after every CRITIC_EVERY work sessions, never raises by a
count of sessions without the author, stops when a session moved nothing, clears a dirty
tree that is not this task's, and fails a critic that touched the code.

Run:  python3 roadmap-dfs/scripts/test_chain.py
"""
import calendar
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNNER = HERE / "run.sh"
sys.path.insert(0, str(HERE))
import tree as dfs_tree  # noqa: E402

ROADMAP = "# Roadmap\n\n## §0 How work is done\n\nEach task is a decision tree.\n"

TASK = """# W1 · the only thing

## Goal

The only thing.

## Tree

### W1.1 · the step
Status: open
Hypothesis: it can be done.
Evidence:

## Log
"""

# One recipe word per invocation, critic or not, in order:
#   work       add one evidence line to W1.1 (the repo moves)
#   code       change a tracked file outside .dfs, leave it uncommitted
#   confirm    confirm W1.1 and commit it as `W1.1: ...` (the task is done)
#   nothing    change nothing
#   raise      raise on W1.1 through tree.py
#   ok         a critic verdict of ok
#   rok        a review verdict of ok
#   rissue     a review raise plus an issues verdict
#   fix        add and confirm W1.2 with a commit
#   rnode      a review that adds an open node and gives an issues verdict
#   fixn       confirm the open node and commit it under its id
#   raccept    the author's accept from the main checkout ($MAIN_ROOT) while this review runs,
#              then `rnode`: a finding and an issues verdict
#   racceptfail the author's accept as `raccept` logs it, then the session exits 1
#   racceptsilent the author's accept as `raccept` logs it, then no verdict and no finding
#   racceptkill the author's accept as `raccept` logs it, then the chain is killed outright (no trap)
#   rminor     a review verdict of ok carrying a minor finding
#   issue      a critic raise plus an issues verdict
#   meddle     a critic that edits code and gives a verdict
#   rmeddle    a review that edits code and gives a verdict of ok
#   okbare     a critic ok that names no node (the plain `ok` recipe names W1.1)
#   silent     a critic that changes nothing and gives no verdict
#   noverdict  a critic that raises on W1.1 but gives no verdict
#   limit      die on a 429
#   lower      `work`, then lower the chain's cap to this run, as the TUI's `w` does
#   resolvemain confirm the open node, committing it, after rebasing the branch onto main
#              the way the node asks (keeping the branch's side of a conflict)
#   codenew    add new.txt in the worktree, uncommitted (`confirm` commits it)
#   termexit   as `sleeper`, but exits 143 the moment it is sent TERM (an agent that dies with the chain's group)
#   killed130  as `killed`, but exit 130
#   killed     change the code, then exit 143 as an agent killed alone does (the chain itself was not signalled)
#   sleeper    record its own pid and wait a minute, to be interrupted
#   hang       change app.txt, run the Stop hook it was given, then wait on a background child
#              the way claude does (W188), and finish only once that child is gone
#   stash      stash app.txt, as a briefing listing it as not this task's says to
STUB = r"""#!/usr/bin/env bash
set -euo pipefail
n=$(( $(cat "$COUNT_FILE") + 1 )); echo "$n" > "$COUNT_FILE"
prompt="$(cat)"   # the briefing is stdin (W255), not an argument
printf '%s' "$prompt" | wc -c > "$KINDS_FILE.promptsize"
kind=work; case "$prompt" in *"You are the critic"*) kind=critic ;; *"You are the implementation reviewer"*) kind=review ;; esac
echo "$kind" >> "$KINDS_FILE"
echo "$kind $(printf '%s\n' "$@" | grep -A1 -x -e '--model' | tail -1)" >> "$KINDS_FILE.models"
echo "${RUNDIR:-<unset>}" > "$KINDS_FILE.rundir"
echo "${DFS_INBOX:-<unset>}" > "$KINDS_FILE.inbox"
echo "$(printf '%s\n' "$@" | grep -A1 -x -e '--settings' | tail -1)" > "$KINDS_FILE.settings"
printf '%s\n' "$@" > "$KINDS_FILE.argv"
pwd -P > "$KINDS_FILE.cwd"
recipe="$(python3 -c 'import os,sys; r=os.environ["RECIPE"].split(","); i=int(sys.argv[1])-1; print(r[i] if i < len(r) else "nothing")' "$n")"
T="python3 $TREE_PY"
case "$recipe" in
  work)    python3 -c 'import os,sys; p=os.environ["DFS_ITEMS"]+"/W1.md"; t=open(p).read(); open(p,"w").write(t.replace("Evidence:\n","Evidence:\n- for: look %s\n" % sys.argv[1], 1))' "$n" ;;
  code)    echo "change $n" >> app.txt ;;
  codenew) echo "the branch's" > new.txt ;;
  confirm) python3 -c 'import os; p=os.environ["DFS_ITEMS"]+"/W1.md"; t=open(p).read(); open(p,"w").write(t.replace("Status: open","Status: confirmed\nDetermination: done.",1))'
           git add -A && git -c user.name=t -c user.email=t@t commit -q --allow-empty -m "W1.1: the step is done" ;;
  raise)   echo "which way?" | $T log W1 raise W1.1 > /dev/null ;;
  ok)      echo "W1.1: re-ran its check; it passes" | $T log W1 critic ok > /dev/null ;;
  okbare)  $T log W1 critic ok < /dev/null > /dev/null ;;
  rok)     $T log W1 review ok < /dev/null > /dev/null ;;
  rissue)  echo "the step's code has a bug" | $T log W1 raise W1.1 > /dev/null
           echo "W1.2 one issue" | $T log W1 review issues > /dev/null ;;
  fix)     python3 -c 'import os; p=os.environ["DFS_ITEMS"]+"/W1.md"; t=open(p).read(); open(p,"w").write(t.replace("## Log","### W1.2 · fix the bug\nParent: W1.1\nStatus: confirmed\nDetermination: fixed.\n\n## Log",1))'
           echo fixed >> app.txt; git add -A && git -c user.name=t -c user.email=t@t commit -qm "W1.2: fix the bug" ;;
  rnode)   python3 -c 'import os,re; p=os.environ["DFS_ITEMS"]+"/W1.md"; t=open(p).read(); n=len(re.findall(r"^### W1\.",t,re.M))+1; open(p,"w").write(t.replace("## Log","### W1.%d · review finding %d\nStatus: open\nApproach: fix it.\n\n## Log" % (n,n),1))'
           echo "W1.2 a finding" | $T log W1 review issues > /dev/null ;;
  unblock) rm -f "$BLOCK_FILE" ;&
  fixn)    id="$(python3 -c 'import os,re; p=os.environ["DFS_ITEMS"]+"/W1.md"; t=open(p).read(); m=re.search(r"^### (W1\.\d+) · [^\n]*\nStatus: open",t,re.M); open(p,"w").write(t[:m.start()]+m.group(0).replace("Status: open","Status: confirmed\nDetermination: fixed.")+t[m.end():]); print(m.group(1))')"
           echo "fixed $id" >> app.txt; git add -A && git -c user.name=t -c user.email=t@t commit -qm "$id: fixed" ;;
  resolvemain) git -c user.name=t -c user.email=t@t rebase -q --autostash -X theirs "$MAIN_BRANCH" > /dev/null 2>&1 || exit 3
           id="$(python3 -c 'import os,re; p=os.environ["DFS_ITEMS"]+"/W1.md"; t=open(p).read(); m=re.search(r"^### (W1\.\d+) · [^\n]*\nStatus: open",t,re.M); open(p,"w").write(t[:m.start()]+m.group(0).replace("Status: open","Status: confirmed\nDetermination: rebased.")+t[m.end():]); print(m.group(1))')"
           git add -A && git -c user.name=t -c user.email=t@t commit -qm "$id: the item is up to date" ;;
  raccept) (cd "$MAIN_ROOT" && $T log W1 accept < /dev/null > /dev/null 2>&1)
           python3 -c 'import os,re; p=os.environ["DFS_ITEMS"]+"/W1.md"; t=open(p).read(); n=len(re.findall(r"^### W1\.",t,re.M))+1; open(p,"w").write(t.replace("## Log","### W1.%d · review finding %d\nStatus: open\nApproach: fix it.\n\n## Log" % (n,n),1))'
           echo "W1.2 a finding" | $T log W1 review issues > /dev/null ;;
  racceptfail) (cd "$MAIN_ROOT" && $T log W1 accept < /dev/null > /dev/null 2>&1); exit 1 ;;
  racceptsilent) (cd "$MAIN_ROOT" && $T log W1 accept < /dev/null > /dev/null 2>&1) ;;
  racceptkill) (cd "$MAIN_ROOT" && $T log W1 accept < /dev/null > /dev/null 2>&1); kill -9 $PPID ;;
  rminor)  echo "a comment reads oddly" | $T log W1 review ok > /dev/null ;;
  issue)   echo "the evidence says nothing ran" | $T log W1 raise W1.1 > /dev/null
           echo "W1.2 one issue" | $T log W1 critic issues > /dev/null ;;
  meddle)  echo "critic was here" >> app.txt; $T log W1 critic ok < /dev/null > /dev/null ;;
  rmeddle) echo "reviewer was here" >> app.txt; $T log W1 review ok < /dev/null > /dev/null ;;
  silent)  : ;;
  hang)    echo "change $n" >> app.txt
           python3 -c 'import json,subprocess,sys; subprocess.run(json.loads(sys.argv[1])["hooks"]["Stop"][0]["hooks"][0]["command"], shell=True, stdin=subprocess.DEVNULL)' "$(cat "$KINDS_FILE.settings")"
           sleep 300 & echo $! > "$KINDS_FILE.child"; wait $! || true ;;
  killed)  echo "change $n" >> app.txt; exit 143 ;;
  killed130) echo "change $n" >> app.txt; exit 130 ;;
  termexit) trap 'exit 143' TERM; echo $$ > "$KINDS_FILE.pid"; sleep 60 > /dev/null 2>&1 & echo $! > "$KINDS_FILE.child"; wait $! || true ;;
  sleeper) echo $$ > "$KINDS_FILE.pid"; sleep 60 > /dev/null 2>&1 & echo $! > "$KINDS_FILE.child"; wait $! || true ;;
  noverdict) echo "a note" | $T log W1 raise W1.1 > /dev/null ;;
  lower)   python3 -c 'import os,sys; p=os.environ["DFS_ITEMS"]+"/W1.md"; t=open(p).read(); open(p,"w").write(t.replace("Evidence:\n","Evidence:\n- for: look %s\n" % sys.argv[1], 1))' "$n"
           echo "$n" > "$LOWER_FILE" ;;
  stash)   case "$prompt" in *"NOT this task's"*"app.txt"*) ;; *) echo "not told to clear app.txt" >&2; exit 3 ;; esac
           git stash push -q --include-untracked -m "dfs: set aside" -- app.txt ;;
  limit)   echo '{"type":"result","subtype":"error","is_error":true,"api_error_status":429,"result":"You have hit your session limit · resets 8pm (UTC)"}'; exit 1 ;;
esac
echo '{"type":"result","subtype":"success","is_error":false,"stop_reason":"end_turn","total_cost_usd":0.01,"num_turns":3}'
"""


class Chain(unittest.TestCase):
    def setUp(self):
        from test_github import skip_if_tmp_noexec
        skip_if_tmp_noexec()
        self.root = Path(tempfile.mkdtemp())
        (self.root / ".dfs" / "items").mkdir(parents=True)
        (self.root / ".dfs" / "ROADMAP.md").write_text(ROADMAP)
        (self.root / ".dfs" / "items" / "W1.md").write_text(TASK)
        (self.root / "app.txt").write_text("app\n")
        (self.root / ".gitignore").write_text(".dfs/runs/\n")
        self.aside = Path(tempfile.mkdtemp())
        self.stub = self.aside / "stub-agent"
        self.stub.write_text(STUB)
        self.count = self.aside / "count"
        self.count.write_text("0")
        self.kinds = self.aside / "kinds"
        self.kinds.write_text("")
        subprocess.run("git init -q && git add -A && git -c user.name=t -c user.email=t@t "
                       "commit -qm init", shell=True, cwd=self.root, check=True)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)
        shutil.rmtree(self.aside, ignore_errors=True)

    def run_chain(self, recipe, cap=6, flags=(), **env):
        e = dict(os.environ, CLAUDE_CMD="bash %s" % self.stub, CODEX_CMD="bash %s" % self.stub, RECIPE=recipe,
                 COUNT_FILE=str(self.count), KINDS_FILE=str(self.kinds),
                 TREE_PY=str(HERE / "tree.py"), HOME=str(self.aside), **env)
        # Run from inside a chain, the environment names THAT chain's directory; this
        # chain must make its own (see `export -n RUNDIR` in run.sh).
        e.pop("RUNDIR", None) if "RUNDIR" not in env else None
        p = subprocess.run([str(RUNNER), *flags, "W1", str(cap)], cwd=self.root, env=e,
                           capture_output=True, text=True, timeout=300)
        metas = sorted((self.root / ".dfs" / "runs").glob("*/meta.json"),
                       key=lambda f: f.stat().st_mtime)
        meta = json.loads(metas[-1].read_text()) if metas else {}
        return p.returncode, meta, p.stdout + p.stderr

    @property
    def wt(self):
        """The worktree the chain works W1 in, on the branch `dfs/W1`."""
        return self.root / ".dfs" / "worktrees" / "W1"

    def enter(self):
        """Cut W1's worktree as a chain's first run does."""
        return subprocess.run([sys.executable, str(HERE / "branch.py"), "enter", "W1"],
                              cwd=self.root, capture_output=True, text=True, check=True)

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.root, capture_output=True,
                              text=True, check=True).stdout.strip()

    def tree(self):
        old = dfs_tree.dfs_paths.work_root
        dfs_tree.dfs_paths.work_root = lambda: self.root
        try:
            return dfs_tree.load("W1")
        finally:
            dfs_tree.dfs_paths.work_root = old

    def status(self):
        """(status_of, pr_ready) of W1 as the main checkout sees it, worktree and all."""
        old = dfs_tree.dfs_paths.work_root
        dfs_tree.dfs_paths.work_root = lambda: self.root
        try:
            t = dfs_tree.load("W1")
            return dfs_tree.status_of(t), dfs_tree.pr_ready(t)
        finally:
            dfs_tree.dfs_paths.work_root = old

    def kinds_run(self):
        return self.kinds.read_text().split()

    def log(self, kind):
        return [e for e in self.tree()["log"] if e["kind"] == kind]

    def test_a_node_confirmed_and_committed_finishes_the_task(self):
        rc, meta, out = self.run_chain("work,confirm,rok")
        self.assertEqual((rc, meta.get("stop")), (0, "done"), out)
        self.assertEqual([e["args"][:2] for e in self.log("end")],
                         [["work", "ok"], ["work", "ok"], ["review", "ok"]], out)
        self.assertEqual(self.kinds_run(), ["work", "work", "review"])
        # the review `ok` merged the branch: the node's commit is in main's history
        self.assertIn("W1.1: the step is done", self.git("log", "--format=%s"))

    def test_a_chain_works_the_item_on_its_own_branch_and_main_does_not_move(self):
        main = self.git("rev-parse", "HEAD")
        branch = self.git("symbolic-ref", "--short", "HEAD")
        (self.root / "app.txt").write_text("the author's edit\n")
        rc, meta, out = self.run_chain("work,confirm", cap=2)
        self.assertEqual((rc, meta.get("stop")), (0, "cap"), out)
        self.assertIn("W1 is worked on branch dfs/W1", out)
        self.assertNotIn("git will not add", out)
        self.assertEqual(self.git("rev-parse", "HEAD"), main)
        self.assertEqual(self.git("symbolic-ref", "--short", "HEAD"), branch)
        self.assertEqual(self.git("symbolic-ref", "--short", "HEAD", cwd=self.wt), "dfs/W1")
        self.assertEqual(self.git("log", "--format=%s", "%s..dfs/W1" % main), "W1.1: the step is done")
        self.assertEqual((self.root / "app.txt").read_text(), "the author's edit\n")
        # the chain's own directory stays where the screen reads it
        self.assertTrue(list((self.root / ".dfs" / "runs").glob("*/meta.json")))
        self.assertFalse((self.wt / ".dfs" / "runs").exists())
        # the pid namespace its pid is in, which a screen of another one must not judge it by
        if os.path.exists("/proc/self/ns/pid"):
            self.assertEqual(meta.get("pidns"), os.readlink("/proc/self/ns/pid"))
        # and the lock it held while it ran, which a screen of another namespace asks instead
        import fcntl
        if shutil.which("flock"):
            lock = next((self.root / ".dfs" / "runs").glob("*/lock"))
            with open(lock, "rb") as fh:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)   # raises if the chain still holds it

    def test_a_rule_that_hides_a_roadmap_part_is_named_when_the_chain_starts(self):
        (self.root / ".gitignore").write_text(".dfs/runs/\n*.html\n")
        (self.root / ".dfs" / "artefacts").mkdir()
        (self.root / ".dfs" / "artefacts" / "a.html").write_text("<p>a\n")
        rc, meta, out = self.run_chain("work,confirm", cap=2)
        self.assertEqual((rc, meta.get("stop")), (0, "cap"), out)
        self.assertIn("dfs_run: git will not add 1 roadmap path", out)
        self.assertIn(".gitignore:2  *.html   hides .dfs/artefacts/a.html", out)

    def test_the_merge_commit_carries_the_tasks_details_and_the_node_commits_carry_none(self):
        rc, meta, out = self.run_chain("work,confirm,rok")
        self.assertEqual((rc, meta.get("stop")), (0, "done"), out)
        body = self.git("log", "--merges", "-1", "--format=%b")
        self.assertIn("W1 · the only thing", body)
        self.assertIn("W1.1 · the step: confirmed. done.", body)
        node = self.git("log", "--no-merges", "--grep", "^W1.1:", "-1", "--format=%b")
        self.assertEqual(node, "")

    def test_a_passing_review_merges_the_branch_and_drops_the_worktree(self):
        (self.root / "app.txt").write_text("the author's edit\n")
        rc, meta, out = self.run_chain("work,confirm,rok")
        self.assertEqual((rc, meta.get("stop")), (0, "done"), out)
        self.assertIn("dfs/W1 merged into", out)
        self.assertEqual(self.git("log", "--merges", "--format=%s"), "W1: merge the item's branch dfs/W1")
        self.assertFalse(self.wt.exists())
        self.assertEqual(self.git("branch", "--list", "dfs/*"), "")
        self.assertEqual(self.git("worktree", "list").count("\n"), 0)
        # the log the runner wrote after the last commit came across with it
        self.assertEqual(dfs_tree.status_of(self.tree())[0], "done")
        self.assertEqual([e["args"][:2] for e in self.log("end")][-1], ["review", "ok"])
        self.assertEqual((self.root / "app.txt").read_text(), "the author's edit\n")

    def test_in_github_mode_a_passing_review_holds_the_branch_unmerged(self):
        (self.root / ".dfs" / "github").write_text("origin\n")
        before = self.git("rev-parse", "HEAD")
        rc, meta, out = self.run_chain("work,confirm,rok")
        self.assertEqual((rc, meta.get("stop")), (0, "done"), out)
        self.assertIn("GitHub mode holds dfs/W1", out)
        # nobody accepted: the exit trap neither says so nor merges (pushes) the branch a second time
        self.assertNotIn("was accepted while this chain ran", out)
        self.assertEqual(out.count("GitHub mode holds dfs/W1"), 1)
        self.assertEqual(self.git("rev-parse", "HEAD"), before)
        self.assertTrue(self.wt.exists())
        self.assertEqual(self.git("branch", "--list", "dfs/W1").strip(" *+"), "dfs/W1")
        # the runner's log is committed onto the branch, so the held worktree is clean
        self.assertEqual(self.git("status", "--porcelain", cwd=self.wt), "")
        old = dfs_tree.dfs_paths.work_root
        dfs_tree.dfs_paths.work_root = lambda: self.root
        try:
            status = dfs_tree.status_of(dfs_tree.load("W1"))
        finally:
            dfs_tree.dfs_paths.work_root = old
        self.assertEqual(status[0], "done")
        self.assertIn("held unmerged for its pull request", status[1])

    def test_a_github_mode_item_held_for_its_pull_request_is_not_acceptable_once_accepted(self):
        (self.root / ".dfs" / "github").write_text("origin\n")
        rc, meta, out = self.run_chain("work,confirm,rok")
        self.assertEqual((rc, meta.get("stop")), (0, "done"), out)
        self.assertTrue(self.wt.exists(), out)
        import state as dfs_state
        old = dfs_tree.dfs_paths.work_root
        dfs_tree.dfs_paths.work_root = lambda: self.root
        try:
            self.assertTrue(dfs_tree.acceptable(dfs_tree.load("W1")), "the first accept is offered")
            subprocess.run([sys.executable, str(HERE / "tree.py"), "log", "W1", "accept"],
                           cwd=self.root, check=True, capture_output=True, stdin=subprocess.DEVNULL)
            t = dfs_tree.load("W1")
            self.assertTrue(dfs_tree.accepted(t))
            self.assertTrue(self.wt.exists(), "GitHub mode keeps the worktree until the pull request merges")
            self.assertFalse(dfs_tree.acceptable(t), "a second accept only re-pushes the held branch")
            self.assertEqual(dfs_state.state_for("W1")["standing"], [])
        finally:
            dfs_tree.dfs_paths.work_root = old

    def acceptable_now(self):
        old = dfs_tree.dfs_paths.work_root
        dfs_tree.dfs_paths.work_root = lambda: self.root
        try:
            return dfs_tree.acceptable(dfs_tree.load("W1"))
        finally:
            dfs_tree.dfs_paths.work_root = old

    def test_in_github_mode_an_accept_held_back_for_a_chain_killed_outright_is_acceptable_and_pushes(self):
        (self.root / ".dfs" / "github").write_text("hub\n")
        bare = self.aside / "hub.git"
        self.git("init", "-q", "--bare", str(bare))
        self.git("remote", "add", "hub", str(bare))
        rc, meta, out = self.run_chain("work,confirm,racceptkill", MAIN_ROOT=str(self.root))
        # no trap ran, so the accept never went through the merge: nothing was pushed
        self.assertTrue(self.wt.exists(), out)
        self.assertTrue(self.log("accept"), out)
        self.assertEqual(self.log("held"), [], out)
        self.assertTrue(self.acceptable_now(), "the held-back accept must be offered again")
        tree_py = [sys.executable, str(HERE / "tree.py"), "log", "W1"]
        run = lambda *a: subprocess.run(tree_py + list(a), cwd=self.root, check=True, capture_output=True,
                                        stdin=subprocess.DEVNULL)
        run("pr", "https://github.com/o/r/pull/7")
        run("accept")
        # the second accept ran the merge: the reviewed work is on the pull request's branch
        self.assertEqual(self.git("rev-parse", "dfs/W1", cwd=self.wt), self.git("rev-parse", "dfs/W1", cwd=bare))
        self.assertTrue(self.wt.exists())
        self.assertFalse(self.acceptable_now(), "once held for its pull request it is not offered again")

    def test_in_github_mode_an_accept_the_chain_merges_as_it_stops_is_not_acceptable_again(self):
        (self.root / ".dfs" / "github").write_text("origin\n")
        rc, meta, out = self.run_chain("work,confirm,racceptsilent", MAIN_ROOT=str(self.root))
        self.assertTrue(self.wt.exists(), out)
        self.assertTrue(self.log("accept"), out)
        self.assertEqual(len(self.log("held")), 1, out)
        self.assertFalse(self.acceptable_now())

    def test_in_github_mode_open_pr_pushes_the_held_branch_and_logs_the_pull_request(self):
        (self.root / ".dfs" / "github").write_text("hub\n")
        bare = self.aside / "hub.git"
        self.git("init", "-q", "--bare", str(bare))
        self.git("remote", "add", "hub", str(bare))
        rc, meta, out = self.run_chain("work,confirm,rok")
        self.assertEqual((rc, meta.get("stop")), (0, "done"), out)
        (self.root / "main.txt").write_text("main moved\n")
        self.git("add", "main.txt")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "main moves")
        calls = self.aside / "gh-calls"
        fake = self.aside / "gh"
        fake.write_text('#!/bin/sh\nprintf "%%s\\n" "$@" >> %s\necho https://github.com/o/r/pull/7\n' % calls)
        fake.chmod(0o755)
        pr = lambda: subprocess.run([sys.executable, str(HERE / "github.py"), "pr", "W1"], cwd=self.root,
                                    capture_output=True, text=True, env=dict(os.environ, DFS_GH=str(fake)))
        r = pr()
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "https://github.com/o/r/pull/7"), r.stderr)
        # rebased onto the moved main, then pushed as it is
        self.assertEqual(self.git("rev-parse", "dfs/W1", cwd=self.wt), self.git("rev-parse", "dfs/W1", cwd=bare))
        default = self.git("symbolic-ref", "--short", "HEAD")
        self.assertEqual(self.git("merge-base", "--is-ancestor", default, "dfs/W1", cwd=self.wt), "")
        args = calls.read_text().splitlines()
        self.assertEqual(args[:6], ["pr", "create", "--base", default, "--head", "dfs/W1"])
        self.assertIn("W1: the only thing", args)
        self.assertEqual([e["args"] for e in self.log("pr")], [["https://github.com/o/r/pull/7"]])
        # a second mark is refused: the task has its pull request
        r = pr()
        self.assertEqual(r.returncode, 1)
        self.assertIn("already has its pull request", r.stderr)
        self.assertEqual(len(calls.read_text().splitlines()), len(args))
        # the fix for a comment, finished anew, is pushed to the pull request by the hold
        self.commit_in_worktree()
        r = self.merge_by_hand()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.git("rev-parse", "dfs/W1", cwd=self.wt), self.git("rev-parse", "dfs/W1", cwd=bare))
        # the branch moved on GitHub: the push is rejected and the task reopens with a node
        other = self.aside / "other"
        self.git("clone", "-q", "-b", "dfs/W1", str(bare), str(other))
        (other / "gh.txt").write_text("a suggestion committed on GitHub\n")
        self.git("add", "gh.txt", cwd=other)
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "suggestion", cwd=other)
        self.git("push", "-q", "origin", "dfs/W1", cwd=other)
        (self.wt / "app.txt").write_text("worked again\n")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "W1.2: again", cwd=self.wt)
        r = self.merge_by_hand()
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn("moved on GitHub", r.stderr)
        self.assertEqual(dfs_tree.status_of(self.tree())[0], "open")

    def github_task(self):
        """GitHub mode with a bare remote `hub` and a fake `gh`, W1 finished and held. Returns
        (bare, view, gh): the remote, the file the fake serves `pr view` from, and a function
        running `github.py` with the fake."""
        (self.root / ".dfs" / "github").write_text("hub\n")
        bare = self.aside / "hub.git"
        self.git("init", "-q", "--bare", str(bare))
        self.git("remote", "add", "hub", str(bare))
        self.git("push", "-q", "hub", self.git("symbolic-ref", "--short", "HEAD"))
        view, api = self.aside / "view.json", self.aside / "api.json"
        view.write_text('{"state": "OPEN"}')
        api.write_text("[]")
        fake = self.aside / "gh"
        fake.write_text('#!/bin/sh\ncase "$1" in\n  api) cat %s;;\n  pr) case "$2" in create) echo %s;; view) cat %s;; esac;;\nesac\n'
                        % (api, self.PR, view))
        fake.chmod(0o755)
        gh = lambda *a: subprocess.run([sys.executable, str(HERE / "github.py"), *a], cwd=self.root,
                                       capture_output=True, text=True, env=dict(os.environ, DFS_GH=str(fake)))
        rc, meta, out = self.run_chain("work,confirm,rok")
        self.assertEqual((rc, meta.get("stop")), (0, "done"), out)
        return bare, view, gh

    PR = "https://github.com/o/r/pull/7"

    def merge_on_github(self, bare, delete_branch=False):
        """What GitHub does for a merged pull request: merge `dfs/W1` into the default branch
        in the remote."""
        default = self.git("symbolic-ref", "--short", "HEAD")
        other = self.aside / "merger"
        shutil.rmtree(other, ignore_errors=True)
        self.git("clone", "-q", str(bare), str(other))
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "merge", "-q", "--no-ff", "-m", "Merge pull request #7",
                 "origin/dfs/W1", cwd=other)
        self.git("push", "-q", "origin", default, cwd=other)
        if delete_branch:   # the repository's "Automatically delete head branches"
            self.git("branch", "-D", "dfs/W1", cwd=bare)
        return default

    def test_a_push_to_the_pull_request_that_fails_for_the_network_is_not_blamed_on_a_moved_branch(self):
        bare, view, gh = self.github_task()
        self.assertEqual(gh("pr", "W1").returncode, 0)
        self.commit_in_worktree()
        self.git("remote", "set-url", "hub", str(self.aside / "nowhere.git"))
        r = self.merge_by_hand()
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertNotIn("moved on GitHub", r.stderr)
        self.assertIn("the push to its pull request failed", r.stderr)
        node = self.tree()["nodes"][-1]
        self.assertIn("Push dfs/W1 to its pull request", node["title"])
        self.assertIn("failed", node["fields"]["Approach"])
        self.assertNotIn("moved on GitHub", node["fields"]["Approach"])
        self.assertEqual(dfs_tree.status_of(self.tree())[0], "open")

    def test_with_push_external_the_hold_does_not_push_the_fix_to_the_pull_request(self):
        bare, view, gh = self.github_task()
        self.assertEqual(gh("pr", "W1").returncode, 0)
        pushed = self.git("rev-parse", "dfs/W1", cwd=bare)
        (self.root / ".dfs" / "review").write_text("remote: hub\npush: external\n")
        self.commit_in_worktree()
        r = self.merge_by_hand()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.git("rev-parse", "dfs/W1", cwd=bare), pushed)
        self.assertNotEqual(self.git("rev-parse", "dfs/W1", cwd=self.wt), pushed)
        # not even a remote that cannot be reached reopens the task: nothing is pushed
        self.git("remote", "set-url", "hub", str(self.aside / "nowhere.git"))
        (self.wt / "app.txt").write_text("worked again\n")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "W1.2: again", cwd=self.wt)
        self.assertEqual(self.merge_by_hand().returncode, 0)
        self.assertEqual(dfs_tree.status_of(self.tree())[0], "done")

    def test_github_mode_end_to_end_hold_open_pr_comment_fix_push_and_merge(self):
        bare, view, gh = self.github_task()
        url = self.PR
        # the finished task is held: nothing pushed, no pull request
        self.assertEqual(self.git("branch", "--list", "dfs/*", cwd=bare), "")
        self.assertEqual(self.log("pr"), [])
        # the author's Open PR mark pushes the branch and logs the pull request
        r = gh("pr", "W1")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, url), r.stderr)
        self.assertEqual(self.git("rev-parse", "dfs/W1", cwd=bare), self.git("rev-parse", "dfs/W1"))
        # a comment on it becomes an open node and reopens the task
        view.write_text(json.dumps({"state": "OPEN", "reviews": [], "comments": [
            {"id": "IC_1", "author": {"login": "rev"}, "body": "please rename the step", "url": url + "#c1"}]}))
        r = gh("watch")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("W1.2 from its pull request", r.stdout)
        self.assertIn("(github comment IC_1)", (self.wt / ".dfs" / "items" / "W1.md").read_text())
        self.assertEqual(dfs_tree.status_of(self.tree())[0], "open")
        self.assertEqual(gh("watch").stdout, "")                 # a second look adds nothing
        # a session fixes the node, the review passes and the hold pushes the fix to the pull request
        self.count.write_text("0")
        rc, meta, out = self.run_chain("fixn,rok", cap=2)
        self.assertEqual((rc, meta.get("stop")), (0, "done"), out)
        self.assertEqual(self.git("rev-parse", "dfs/W1", cwd=bare), self.git("rev-parse", "dfs/W1"))
        self.assertIn("W1.2: fixed", self.git("log", "--format=%s", "dfs/W1", cwd=bare))
        self.assertEqual(len(self.log("pr")), 1)
        self.assertEqual(self.git("branch", "--list", "dfs/W1").strip(" *+"), "dfs/W1")   # still held
        # merged on GitHub: the default branch is brought up to it and the worktree and branch go
        default = self.merge_on_github(bare)
        view.write_text('{"state": "MERGED"}')
        r = gh("watch")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("merged on GitHub", r.stdout)
        self.assertEqual(self.git("rev-parse", default, cwd=bare), self.git("rev-parse", default))   # no commit of ours on it
        self.assertIn("W1.2: fixed", self.git("log", "--format=%s", default))
        self.assertFalse(self.wt.exists())
        self.assertEqual(self.git("branch", "--list", "dfs*/*"), "")
        self.assertEqual([e["args"] for e in self.log("pr")], [[url], [url, "merged"]])
        self.assertIn(".dfs/items/W1.log.md", self.git("status", "--porcelain", "--untracked-files=no"))   # the log is not
        status = dfs_tree.status_of(self.tree())
        self.assertEqual(status[0], "done")
        self.assertIn("pull request is merged", status[1])
        self.assertEqual(gh("watch").stdout, "")                 # nothing left to watch

    def test_work_finished_after_the_pull_request_merged_goes_to_a_new_pull_request(self):
        bare, view, gh = self.github_task()
        url = self.PR
        gh("pr", "W1")
        view.write_text(json.dumps({"state": "OPEN", "comments": [
            {"id": "IC_1", "author": {"login": "rev"}, "body": "rename the step", "url": url + "#c1"}]}))
        self.assertIn("W1.2 from its pull request", gh("watch").stdout)
        # the pull request is merged on GitHub while that comment's node is still open
        default = self.merge_on_github(bare, delete_branch=True)
        view.write_text('{"state": "MERGED"}')
        self.assertEqual(gh("watch").returncode, 0)
        status, _ = self.status()
        self.assertEqual(status[0], "open")                    # the node is still to do, not "merged"
        self.assertNotIn("W1.2: fixed", self.git("log", "--format=%s", default))
        # its fix is held for a new pull request, not pushed to the merged one
        self.count.write_text("0")
        rc, meta, out = self.run_chain("fixn,rok", cap=2)
        self.assertEqual((rc, meta.get("stop")), (0, "done"), out)
        self.assertEqual(self.git("branch", "--list", "dfs/W1", cwd=bare), "")   # nothing pushed to the merged one
        status, ready = self.status()
        self.assertEqual(status[0], "done")
        self.assertIn("held unmerged", status[1])
        self.assertTrue(ready)
        self.assertEqual(gh("watch").stdout, "")                # no pull request to look at
        r = gh("pr", "W1")                                      # the author's mark opens the new one
        self.assertEqual((r.returncode, r.stdout.strip()), (0, url), r.stderr)
        self.assertIn("W1.2: fixed", self.git("log", "--format=%s", "dfs/W1", cwd=bare))
        self.merge_on_github(bare)
        r = gh("watch")
        self.assertIn("merged on GitHub", r.stdout)
        self.assertIn("W1.2: fixed", self.git("log", "--format=%s", default))
        self.assertIn("pull request is merged", self.status()[0][1])
        self.assertFalse(self.wt.exists())

    def test_a_landing_adds_no_commit_to_the_default_branch_and_leaves_the_log_uncommitted(self):
        bare, view, gh = self.github_task()
        gh("pr", "W1")
        default = self.merge_on_github(bare)
        view.write_text('{"state": "MERGED"}')
        r = gh("watch")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("merged on GitHub", r.stdout)
        self.assertEqual(self.git("rev-parse", default), self.git("rev-parse", "hub/" + default))
        self.assertEqual(self.git("log", "--format=%s", "hub/" + default + "..", default), "")
        self.assertEqual(self.log("pr")[-1]["args"], [self.PR, "merged"])
        self.assertIn(".dfs/items/W1.log.md", self.git("status", "--porcelain", "--untracked-files=no"))

    def test_two_pull_requests_land_in_turn_the_second_squash_merged_over_the_first_landings_log(self):
        bare, view, gh = self.github_task()
        default = self.first_pull_request_landed(gh, bare, view)
        before = self.git("rev-parse", default)
        self.count.write_text("0")
        rc, meta, out = self.run_chain("fixn,rok", cap=2)
        self.assertEqual((rc, meta.get("stop")), (0, "done"), out)
        self.assertEqual(gh("pr", "W1").returncode, 0)
        other = self.aside / "squasher"
        self.git("clone", "-q", str(bare), str(other))
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "merge", "--squash", "-q", "origin/dfs/W1", cwd=other)
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "W1 (#7)", cwd=other)
        self.git("push", "-q", "origin", default, cwd=other)
        r = gh("watch")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.log("raise"), [])
        self.assertIn("merged on GitHub", r.stdout)
        self.assertEqual(self.log("pr")[-1]["args"], [self.PR, "merged"])
        self.assertEqual(self.git("rev-parse", default), self.git("rev-parse", "hub/" + default))
        self.git("merge-base", "--is-ancestor", before, default)
        self.assertFalse(self.wt.exists())

    def first_pull_request_landed(self, gh, bare, view):
        """Open the first pull request, comment on it, merge it on GitHub and land it, leaving
        the comment's node open. Returns the default branch."""
        default = self.git("symbolic-ref", "--short", "HEAD")
        gh("pr", "W1")
        view.write_text(json.dumps({"state": "OPEN", "comments": [
            {"id": "IC_1", "author": {"login": "rev"}, "body": "rename the step", "url": self.PR + "#c1"}]}))
        self.assertIn("W1.2 from its pull request", gh("watch").stdout)
        self.merge_on_github(bare)
        view.write_text('{"state": "MERGED"}')
        self.assertEqual(gh("watch").returncode, 0)
        return default

    def test_a_default_branch_with_a_commit_only_here_is_not_touched_and_asks_once(self):
        bare, view, gh = self.github_task()
        default = self.git("symbolic-ref", "--short", "HEAD")
        gh("pr", "W1")
        (self.root / "mine.txt").write_text("the author's own commit\n")
        self.git("add", "mine.txt")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "the author's unpushed commit")
        mine = self.git("rev-parse", default)
        self.merge_on_github(bare)      # without the author's commit: main and the remote diverge
        view.write_text('{"state": "MERGED"}')
        for _ in range(2):
            r = gh("watch")
            self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.git("rev-parse", default), mine)
        self.assertEqual(self.git("log", "--format=%s", "-1", default), "the author's unpushed commit")
        raised = self.log("raise")
        self.assertEqual(len(raised), 1)
        self.assertIn("must match hub/%s" % default, raised[0]["body"])
        self.assertIn("git pull --ff-only hub %s" % default, raised[0]["body"])
        self.assertTrue(self.wt.exists())
        self.assertFalse(any(e["args"][1:2] == ["merged"] for e in self.log("pr")))
        self.assertFalse((self.root / ".git" / "rebase-merge").exists())

    def test_a_landing_waits_for_a_chain_holding_the_lock(self):
        # `land` rewrites the main checkout (fetch, fast-forward, worktree removal): it holds
        # the lock a chain's enter and merge hold, or a chain starting during it would be
        # cut a worktree beside the landing.
        import fcntl
        import time
        import branch as dfs_branch
        bare, view, gh = self.github_task()
        gh("pr", "W1")
        self.merge_on_github(bare)
        view.write_text('{"state": "MERGED"}')
        with open(self.root / ".git" / dfs_branch.LOCK_NAME, "a") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            p = subprocess.Popen([sys.executable, str(HERE / "github.py"), "watch"], cwd=self.root,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                                 text=True, env=dict(os.environ, DFS_GH=str(self.aside / "gh")))
            time.sleep(1.5)
            self.assertIsNone(p.poll(), "the landing ran while another held the lock")
            self.assertTrue(self.wt.exists())
            fcntl.flock(held, fcntl.LOCK_UN)
        out, err = p.communicate(timeout=60)
        self.assertEqual(p.returncode, 0, err)
        self.assertFalse(self.wt.exists())
        self.assertEqual(self.log("pr")[-1]["args"], [self.PR, "merged"])

    def test_a_pull_request_closed_unmerged_is_one_raise_and_reopening_it_resumes_the_watch(self):
        bare, view, gh = self.github_task()
        gh("pr", "W1")
        view.write_text('{"state": "CLOSED"}')
        for _ in range(2):
            self.assertEqual(gh("watch").returncode, 0)
        raised = self.log("raise")
        self.assertEqual(len(raised), 1)
        self.assertIn("closed on GitHub without being merged", raised[0]["body"])
        self.assertEqual(self.log("pr")[-1]["args"], [self.PR, "closed"])
        self.assertTrue(self.wt.exists())
        self.assertEqual(self.status()[0][0], "blocked")
        view.write_text(json.dumps({"state": "OPEN", "comments": [
            {"id": "IC_2", "author": {"login": "rev"}, "body": "back again", "url": self.PR + "#c2"}]}))
        r = gh("watch")
        self.assertIn("W1.2 from its pull request", r.stdout)
        self.assertEqual(self.log("pr")[-1]["args"], [self.PR])
        # reopened: the closed raise is settled, not left blocking, so the new comment is worked
        self.assertEqual(self.log("settled")[0]["args"], [raised[0]["ts"]])
        self.assertEqual(self.status()[0][0], "open")
        self.assertIn("W1.2", self.status()[0][1])

    def test_a_merged_pull_request_is_not_landed_over_an_edit_of_the_authors_it_overwrites_and_asks_once(self):
        bare, view, gh = self.github_task()
        gh("pr", "W1")
        other = self.aside / "editor"       # the pull request changes app.txt too
        self.git("clone", "-q", "-b", "dfs/W1", str(bare), str(other))
        (other / "app.txt").write_text("app, as the pull request has it\n")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "W1: edits app.txt", cwd=other)
        self.git("push", "-q", "origin", "dfs/W1", cwd=other)
        default = self.merge_on_github(bare)
        before = self.git("rev-parse", default)
        view.write_text('{"state": "MERGED"}')
        (self.root / "app.txt").write_text("the author's edit\n")
        for _ in range(2):
            self.assertEqual(gh("watch").returncode, 0)
        self.assertEqual(self.git("rev-parse", default), before)
        self.assertTrue(self.wt.exists())
        raised = self.log("raise")
        self.assertEqual(len(raised), 1)
        self.assertIn("would be overwritten", raised[0]["body"])
        self.assertIn("commit or stash your uncommitted edits", raised[0]["body"])   # not "move your commits"
        self.assertIn("git pull --ff-only hub %s" % default, raised[0]["body"])
        self.assertFalse(any(e["args"][1:2] == ["merged"] for e in self.log("pr")))
        # put right, the next watch lands it
        (self.root / "app.txt").write_text("app\n")
        r = gh("watch")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(self.wt.exists())
        self.git("merge-base", "--is-ancestor", self.git("rev-parse", default, cwd=bare), default)
        self.assertEqual(self.status()[0][0], "done")
        self.assertEqual(self.log("settled")[0]["args"], [raised[0]["ts"]])

    def test_a_landing_keeps_the_authors_uncommitted_edit_of_the_tasks_file_and_asks_once(self):
        bare, view, gh = self.github_task()
        gh("pr", "W1")
        default = self.merge_on_github(bare)
        view.write_text('{"state": "MERGED"}')
        note = self.root / ".dfs" / "items" / "W1.md"
        note.write_text(note.read_text() + "\nAUTHOR NOTE\n")
        before = self.git("rev-parse", default)
        for _ in range(2):
            self.assertEqual(gh("watch").returncode, 0)
        self.assertIn("AUTHOR NOTE", note.read_text())
        self.assertEqual(self.git("rev-parse", default), before)
        self.assertTrue(self.wt.exists())
        raised = self.log("raise")
        self.assertEqual(len(raised), 1)
        self.assertIn("uncommitted edits to .dfs/items/W1.md", raised[0]["body"])
        self.assertIn("commit or stash", raised[0]["body"])
        self.assertFalse(any(e["args"][1:2] == ["merged"] for e in self.log("pr")))
        self.git("checkout", "HEAD", "--", ".dfs/items/W1.md")   # put right, the next watch lands it
        r = gh("watch")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(self.wt.exists())
        # the landing settled the raise: done and merged, not blocked; no answer, so no work owed
        self.assertEqual(self.status()[0][0], "done")
        self.assertIn("merged", self.status()[0][1])
        self.assertEqual(self.log("settled")[0]["args"], [raised[0]["ts"]])
        self.assertEqual(self.log("answer"), [])

    def test_work_a_merged_pull_request_lacks_keeps_its_branch_as_dfs_merged(self):
        bare, view, gh = self.github_task()
        gh("pr", "W1")
        (self.wt / "app.txt").write_text("worked, never pushed\n")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "W1.9: never pushed", cwd=self.wt)
        self.merge_on_github(bare)
        view.write_text('{"state": "MERGED"}')
        r = gh("watch")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("kept as dfs-merged/W1", r.stdout)
        self.assertFalse(self.wt.exists())
        self.assertIn("W1.9: never pushed", self.git("log", "--format=%s", "dfs-merged/W1"))

    def test_a_landing_removes_the_branch_of_a_worktree_removed_by_hand(self):
        bare, view, gh = self.github_task()
        gh("pr", "W1")
        default = self.merge_on_github(bare)
        shutil.rmtree(self.wt)      # the worktree is gone; git still lists it and dfs/W1 stays
        self.assertNotEqual(self.git("branch", "--list", "dfs/W1"), "")
        # the watch reads the task from its worktree, so land it as a watch that still can would
        r = subprocess.run([sys.executable, "-c", "import github; github.land('W1', %r)" % self.PR],
                           cwd=self.root, capture_output=True, text=True,
                           env=dict(os.environ, PYTHONPATH=str(HERE)))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.git("branch", "--list", "dfs/W1"), "", r.stdout + r.stderr)
        self.assertEqual(self.git("worktree", "list", "--porcelain").count("worktree "), 1)
        self.assertEqual(self.log("pr")[-1]["args"], [self.PR, "merged"])
        self.assertEqual(self.git("rev-parse", default), self.git("rev-parse", "hub/" + default))

    def test_a_squash_merged_pull_request_whose_head_branch_was_pruned_is_not_kept_as_lacking_work(self):
        bare, view, gh = self.github_task()
        gh("pr", "W1")
        head = self.git("rev-parse", "dfs/W1")
        other = self.aside / "squasher"      # GitHub squashes, deletes the head branch; the author's fetch prunes
        self.git("clone", "-q", str(bare), str(other))
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "merge", "--squash", "-q", "origin/dfs/W1", cwd=other)
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "W1 (#7)", cwd=other)
        self.git("push", "-q", "origin", self.git("symbolic-ref", "--short", "HEAD"), cwd=other)
        self.git("branch", "-D", "dfs/W1", cwd=bare)
        self.git("fetch", "--prune", "hub")
        view.write_text(json.dumps({"state": "MERGED", "headRefOid": head}))
        r = gh("watch")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("kept as", r.stdout)
        self.assertEqual(self.git("branch", "--list", "dfs*/*"), "")

    def test_a_second_branch_kept_as_dfs_merged_takes_a_free_name(self):
        bare, view, gh = self.github_task()
        gh("pr", "W1")
        self.git("branch", "dfs-merged/W1", "HEAD")      # an earlier landing's keep
        (self.wt / "app.txt").write_text("worked, never pushed\n")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "W1.9: never pushed", cwd=self.wt)
        self.merge_on_github(bare)
        view.write_text('{"state": "MERGED"}')
        r = gh("watch")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("kept as dfs-merged/W1-2", r.stdout)
        self.assertNotIn("could not be removed", r.stderr)
        self.assertEqual(self.git("branch", "--list", "dfs/W1"), "")
        self.assertIn("W1.9: never pushed", self.git("log", "--format=%s", "dfs-merged/W1-2"))

    def test_a_merge_that_conflicts_reopens_the_item_and_the_fix_is_reviewed_and_merged(self):
        main = self.git("symbolic-ref", "--short", "HEAD")
        rc, meta, out = self.run_chain("code,confirm", cap=2)
        (self.root / "app.txt").write_text("app\nmain's line\n")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "main moves")
        self.count.write_text("0")
        rc, meta, out = self.run_chain("rok,resolvemain,rok", cap=3, MAIN_BRANCH=main)
        self.assertEqual((rc, meta.get("stop")), (0, "done"), out)
        self.assertIn("conflicts with %s" % main, out)
        self.assertEqual(self.kinds_run()[-3:], ["review", "work", "review"], out)
        self.assertIn("Rebase dfs/W1 onto %s and resolve the conflicts" % main,
                      (self.root / ".dfs" / "items" / "W1.md").read_text())
        self.assertFalse(self.wt.exists())
        self.assertEqual(self.git("log", "--merges", "--format=%s", main).splitlines(),
                         ["W1: merge the item's branch dfs/W1"])
        self.assertEqual(list((self.root / ".git").glob("worktrees/*/rebase-merge")), [])
        self.assertIn("W1.1: the step is done", self.git("log", "--format=%s", main))
        self.assertFalse((self.root / ".git" / "MERGE_HEAD").exists())

    def test_a_branch_is_rebased_onto_a_default_branch_that_moved_before_it_merges(self):
        main = self.git("symbolic-ref", "--short", "HEAD")
        self.run_chain("work,confirm", cap=2)
        (self.root / "other.txt").write_text("main's own file\n")
        self.git("add", "other.txt")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "main moves")
        moved = self.git("rev-parse", main)
        self.count.write_text("0")
        rc, meta, out = self.run_chain("rok", cap=1, MAIN_BRANCH=main)
        self.assertEqual((rc, meta.get("stop")), (0, "done"), out)
        # the node commit now sits on the commit main moved to, and the merge joins them
        merge = self.git("rev-list", "--merges", "-n1", main)
        self.assertEqual(self.git("rev-parse", merge + "^1"), moved)
        subprocess.run(["git", "merge-base", "--is-ancestor", moved, merge + "^2"], cwd=self.root, check=True)
        self.assertFalse(self.wt.exists())

    def commit_app(self, text):
        (self.root / "app.txt").write_text(text)
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "app")

    def stashes(self):
        return self.git("stash", "list", "--format=%gs")

    def test_a_merge_over_the_authors_overlapping_edit_sets_it_aside_and_puts_it_back(self):
        self.commit_app("one\ntwo\nthree\nfour\nfive\n")
        (self.root / "app.txt").write_text("my one\ntwo\nthree\nfour\nfive\n")
        rc, meta, out = self.run_chain("code,confirm,rok")
        self.assertEqual((rc, meta.get("stop")), (0, "done"), out)
        self.assertEqual(self.log("raise"), [], out)
        self.assertEqual(self.git("log", "--merges", "--format=%s"), "W1: merge the item's branch dfs/W1")
        # the author's line is back, on top of the merged one, and still uncommitted
        text = (self.root / "app.txt").read_text()
        self.assertTrue(text.startswith("my one\ntwo\n"), text)
        self.assertIn("change", text)
        self.assertEqual(self.git("status", "--porcelain", "--", "app.txt"), "M app.txt")
        self.assertEqual(self.stashes(), "")

    def test_a_merge_over_an_edit_that_conflicts_with_it_keeps_the_stash_and_raises(self):
        (self.root / "app.txt").write_text("the author's edit\n")
        rc, meta, out = self.run_chain("code,confirm,rok")
        self.assertEqual(meta.get("stop"), "blocked", out)
        raised = self.log("raise")
        self.assertEqual(len(raised), 1, out)
        self.assertIn("app.txt", raised[0]["body"])
        self.assertIn("git stash apply", raised[0]["body"])
        # merged, the paths as the merge left them, the author's edit safe in the stash
        self.assertEqual(self.git("log", "--merges", "--format=%s"), "W1: merge the item's branch dfs/W1")
        self.assertEqual(self.git("status", "--porcelain", "--", "app.txt"), "")
        self.assertIn("dfs-merge-W1", self.stashes())
        self.assertIn("the author's edit", self.git("stash", "show", "-p", "stash@{0}"))
        self.assertFalse((self.root / ".git" / "MERGE_HEAD").exists())
        # a blocked merge is a raise, not a crash: no traceback, and the chain leaves the removed worktree alone
        self.assertNotIn("Traceback", out)
        self.assertNotIn("failed unexpectedly", out)
        self.assertNotIn("No such file", out)
        self.assertIn("merged, but putting your edits back", out)
        # the recovery the raise names brings the author's edit back
        sha = re.search(r"git stash apply ([0-9a-f]{12})", raised[0]["body"]).group(1)
        subprocess.run(["git", "stash", "apply", sha], cwd=self.root, capture_output=True)   # conflicts: markers
        self.assertIn("the author's edit", (self.root / "app.txt").read_text())

    def test_an_untracked_file_the_branch_adds_is_not_set_aside_and_is_raised_for(self):
        (self.root / "new.txt").write_text("mine\n")
        rc, meta, out = self.run_chain("codenew,confirm,rok")
        self.assertEqual(meta.get("stop"), "blocked", out)
        self.assertNotIn("Traceback", out)
        raised = self.log("raise")
        self.assertEqual(len(raised), 1, out)
        self.assertIn("new.txt", raised[0]["body"])
        self.assertIn("move or delete new.txt", raised[0]["body"])
        self.assertNotIn("commit or stash", raised[0]["body"])
        # nothing merged, the author's file untouched and in no stash, the branch and worktree kept
        self.assertEqual(self.git("log", "--merges", "--format=%s"), "")
        self.assertEqual((self.root / "new.txt").read_text(), "mine\n")
        self.assertEqual(self.stashes(), "")
        self.assertTrue(self.wt.exists())

    def test_an_edit_that_stops_the_merge_without_overlapping_is_set_aside_and_stays_staged(self):
        (self.root / "other.txt").write_text("staged\n")
        self.git("add", "other.txt")
        rc, meta, out = self.run_chain("code,confirm,rok")
        self.assertEqual((rc, meta.get("stop")), (0, "done"), out)
        self.assertEqual(self.git("status", "--porcelain", "--", "other.txt"), "A  other.txt")
        self.assertEqual((self.root / "other.txt").read_text(), "staged\n")
        self.assertEqual(self.stashes(), "")

    def test_a_review_ok_over_a_dirty_worktree_reopens_the_item_and_is_never_done_unmerged(self):
        rc, meta, out = self.run_chain("work,confirm,rmeddle", cap=3)
        self.assertNotEqual(meta.get("stop"), "done", out)
        self.assertIn("Commit or drop the uncommitted changes", (self.wt / ".dfs/items/W1.md").read_text())
        self.assertIn("app.txt", (self.wt / ".dfs/items/W1.md").read_text())
        self.assertTrue(self.wt.exists())
        self.count.write_text("0")
        rc, meta, out = self.run_chain("fixn,rok", cap=2)
        self.assertEqual((rc, meta.get("stop")), (0, "done"), out)
        self.assertFalse(self.wt.exists())
        self.assertEqual(self.git("log", "--merges", "--format=%s"), "W1: merge the item's branch dfs/W1")
        self.assertIn("reviewer was here", (self.root / "app.txt").read_text())

    def test_a_merge_a_hook_refuses_reopens_the_item_with_the_hooks_message(self):
        block = self.aside / "block"
        block.write_text("")
        hook = self.root / ".git" / "hooks" / "pre-merge-commit"
        hook.write_text('#!/bin/sh\n[ -e "%s" ] && { echo "guard says: fix the heading" >&2; exit 1; }\nexit 0\n' % block)
        hook.chmod(0o755)
        if not os.access(hook, os.X_OK):
            self.skipTest("the temp directory is mounted noexec, so git cannot run the hook")
        rc, meta, out = self.run_chain("work,confirm,rok", cap=3, BLOCK_FILE=str(block))
        self.assertNotEqual(meta.get("stop"), "done", out)
        text = (self.wt / ".dfs/items/W1.md").read_text()
        self.assertIn("Fix what refused the merge of dfs/W1", text)
        self.assertIn("guard says: fix the heading", text)
        self.assertNotIn("resolve the conflicts", text)
        self.assertFalse((self.root / ".git" / "MERGE_HEAD").exists())
        self.count.write_text("0")
        rc, meta, out = self.run_chain("unblock,rok", cap=2, BLOCK_FILE=str(block))
        self.assertEqual((rc, meta.get("stop")), (0, "done"), out)
        self.assertFalse(self.wt.exists())

    def test_a_commit_of_the_task_s_files_that_is_refused_reopens_the_item(self):
        self.run_chain("work,confirm", cap=2)
        item = self.wt / ".dfs" / "items" / "W1.md"
        item.write_text(item.read_text() + "- 2026-01-01T00:00:00Z · note\n")
        self.git("config", "commit.gpgsign", "true")
        self.git("config", "gpg.program", "false")
        r = subprocess.run([sys.executable, str(HERE / "branch.py"), "merge", "W1"], cwd=self.root,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn("Fix what refuses the commit of W1's files on dfs/W1", item.read_text())
        self.assertTrue(self.wt.exists())

    def test_the_runner_commits_only_the_task_s_files_and_names_what_else_is_staged(self):
        # Another task's file staged in the worktree was committed with the task's log, so
        # the guard judged it and refused a commit no session of this task could put right.
        self.run_chain("work,confirm", cap=2)
        hook = self.root / ".git" / "hooks" / "pre-commit"
        hook.write_text('#!/bin/sh\ngit diff --cached --name-only | grep -q W2 && '
                        '{ echo "guard says: W2 is wrong" >&2; exit 1; }\nexit 0\n')
        hook.chmod(0o755)
        if not os.access(hook, os.X_OK):
            self.skipTest("the temp directory is mounted noexec, so git cannot run the hook")
        item = self.wt / ".dfs" / "items" / "W1.md"
        item.write_text(item.read_text() + "- 2026-01-01T00:00:00Z · note\n")
        (self.wt / ".dfs" / "items" / "W2.md").write_text("# W2 · other\n")
        self.git("add", ".dfs/items/W2.md", cwd=self.wt)
        r = subprocess.run([sys.executable, str(HERE / "branch.py"), "merge", "W1"], cwd=self.root,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertNotEqual(r.returncode, 0, r.stderr)
        self.assertIn("W1: the log and edits left uncommitted",
                      self.git("log", "--format=%s", "HEAD..dfs/W1"))
        self.assertNotIn("W2", self.git("log", "--name-only", "--format=", "HEAD..dfs/W1"))
        self.assertIn(".dfs/items/W2.md", self.git("diff", "--cached", "--name-only", cwd=self.wt))
        text = item.read_text()
        self.assertIn("Commit or drop the uncommitted changes", text)
        self.assertIn(".dfs/items/W2.md", text)
        self.assertNotIn("Fix what refuses the commit", text)
        self.assertNotIn("guard says", text)

    def test_a_file_a_hook_stages_does_not_stay_staged_behind_the_runners_commit(self):
        # `--only` commits through a temporary index, so a hook's `git add version.txt` landed
        # in the commit while the real index kept the old value: a staged rollback in the
        # worktree, which the next merge named as uncommitted changes.
        self.run_chain("work,confirm", cap=2)
        (self.wt / "version.txt").write_text("1\n")
        self.git("add", "version.txt", cwd=self.wt)
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "version", cwd=self.wt)
        hook = self.root / ".git" / "hooks" / "pre-commit"
        hook.write_text('#!/bin/sh\nn=$(cat version.txt); echo $((n+1)) > version.txt\n'
                        'git add version.txt\n')
        hook.chmod(0o755)
        if not os.access(hook, os.X_OK):
            self.skipTest("the temp directory is mounted noexec, so git cannot run the hook")
        item = self.wt / ".dfs" / "items" / "W1.md"
        item.write_text(item.read_text() + "- 2026-01-01T00:00:00Z · note\n")
        r = subprocess.run([sys.executable, str(HERE / "branch.py"), "merge", "W1"], cwd=self.root,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.git("show", "HEAD:version.txt"), "2")
        self.assertEqual(self.git("status", "--porcelain", "--", "version.txt"), "")

    def test_a_hooks_message_is_cut_at_a_word_without_the_guards_warn_aside(self):
        import branch as dfs_branch
        out = "first line\n(--warn covers only the warnings above)\n" + "word " * 200
        gist = dfs_branch._gist(out, 40)
        self.assertTrue(gist.startswith("first line word word"), gist)
        self.assertTrue(gist.endswith("word ..."), gist)
        self.assertNotIn("\u2026", gist)
        self.assertNotIn("--warn", gist)
        self.assertEqual(dfs_branch._gist("a\nb"), "a b")
        self.assertEqual(dfs_branch._gist("W2.md line 3 carries 'scripts/a.py:12'."),
                         "W2.md line 3 carries 'scripts/a.py'.")

    def test_a_refused_commit_s_node_carries_a_short_gist_with_no_coordinate(self):
        # The node once held the guard's whole message: it grew the task file past its
        # budget and carried the coordinates it quoted, so its own commit was refused next.
        self.run_chain("work,confirm", cap=2)
        hook = self.root / ".git" / "hooks" / "pre-commit"
        hook.write_text('#!/bin/sh\necho "guard says: W1.md line 9 carries \'a.py:12\'" >&2\n'
                        'yes "more of it" | head -300 >&2\nexit 1\n')
        hook.chmod(0o755)
        if not os.access(hook, os.X_OK):
            self.skipTest("the temp directory is mounted noexec, so git cannot run the hook")
        item = self.wt / ".dfs" / "items" / "W1.md"
        before = item.read_text() + "- 2026-01-01T00:00:00Z · note\n"
        item.write_text(before)
        r = subprocess.run([sys.executable, str(HERE / "branch.py"), "merge", "W1"], cwd=self.root,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 3, r.stderr)
        text = item.read_text()
        self.assertIn("Fix what refuses the commit of W1's files on dfs/W1", text)
        self.assertIn("guard says: W1.md line 9 carries 'a.py'", text)
        self.assertNotIn("a.py:12", text)
        self.assertLess(len(text) - len(before), 900)

    def test_a_refused_commit_s_node_carries_the_fault_not_the_guards_notes_on_other_tasks(self):
        # The guard prints a note for every over-budget task file in the index before the
        # faults: four of them filled the whole gist and the node named only other tasks.
        self.run_chain("work,confirm", cap=2)
        hook = self.root / ".git" / "hooks" / "pre-commit"
        hook.write_text("#!/bin/sh\nfor t in W22 W48 W58 W70; do echo \"dfs_check: note \u2014 "
                        ".dfs/items/$t.md is ~12,000 tokens, over the 10,000 budget. Not grown "
                        "here.\"; done\necho 'dfs_check: the roadmap broke its own rules.'\n"
                        "echo\necho '  - .dfs/items/W1.md line 9 has a Parent of its own id.'\n"
                        "exit 1\n")
        hook.chmod(0o755)
        if not os.access(hook, os.X_OK):
            self.skipTest("the temp directory is mounted noexec, so git cannot run the hook")
        item = self.wt / ".dfs" / "items" / "W1.md"
        item.write_text(item.read_text() + "- 2026-01-01T00:00:00Z · note\n")
        r = subprocess.run([sys.executable, str(HERE / "branch.py"), "merge", "W1"], cwd=self.root,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 3, r.stderr)
        text = item.read_text()
        self.assertIn("W1.md line 9 has a Parent of its own id", text)
        self.assertIn("the roadmap broke its own rules", text)
        for t in ("W22", "W48", "W58", "W70"):
            self.assertNotIn(t, text)

    def test_the_guards_notes_are_dropped_from_a_gist_with_their_indented_lines(self):
        import branch as dfs_branch
        out = ("cannot commit W1's files: dfs_check: note \u2014 .dfs/items/W2.md is big.\n"
               "dfs_check: note \u2014 no task file is in git yet\n  and so on:\n    - old\n"
               "dfs_check: the roadmap broke its own rules.\n\n  - the fault\n")
        self.assertEqual(dfs_branch._gist(out),
                         "cannot commit W1's files: dfs_check: the roadmap broke its own rules. - the fault")

    def test_a_passing_check_printed_before_the_guard_does_not_push_its_verdict_out_of_the_gist(self):
        # A project's own pre-commit hook may run a check of its own first and print it though
        # it passes: its 400 characters filled the gist and the guard's refusal was cut off.
        import branch as dfs_branch
        out = ("cannot commit W1's files on dfs/W1:\n" + "model check: ok, 12 passed\n" * 40
               + "dfs_check: the roadmap broke its own rules.\n\n  - W1.md line 9 has a Parent of its own id.\n")
        self.assertEqual(dfs_branch._gist(out),
                         "cannot commit W1's files on dfs/W1: dfs_check: the roadmap broke its own rules. "
                         "- W1.md line 9 has a Parent of its own id.")
        self.assertEqual(dfs_branch._gist("model check: ok\ndfs_check: the roadmap broke its own rules.\n- x"),
                         "dfs_check: the roadmap broke its own rules. - x")

    def test_a_refused_commit_s_node_names_the_guards_fault_after_a_long_passing_check(self):
        self.run_chain("work,confirm", cap=2)
        hook = self.root / ".git" / "hooks" / "pre-commit"
        hook.write_text("#!/bin/sh\nyes 'model check: ok' | head -100\n"
                        "echo 'dfs_check: the roadmap broke its own rules.' >&2\necho >&2\n"
                        "echo '  - .dfs/items/W1.md line 9 has a Parent of its own id.' >&2\nexit 1\n")
        hook.chmod(0o755)
        if not os.access(hook, os.X_OK):
            self.skipTest("the temp directory is mounted noexec, so git cannot run the hook")
        item = self.wt / ".dfs" / "items" / "W1.md"
        item.write_text(item.read_text() + "- 2026-01-01T00:00:00Z · note\n")
        r = subprocess.run([sys.executable, str(HERE / "branch.py"), "merge", "W1"], cwd=self.root,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 3, r.stderr)
        text = item.read_text()
        self.assertIn("W1.md line 9 has a Parent of its own id", text)
        self.assertNotIn("model check", text)

    def test_the_runners_commit_carries_the_artefacts_the_task_names(self):
        # A session cut off before it commits leaves a task file naming a page it made. The
        # guard refuses a commit whose text names an artefact the index lacks, so the runner's
        # commit takes the artefact too, and the review passes without another work session.
        self.run_chain("work,confirm", cap=2)
        name = "0f1e2d3c-4b5a-4968-8776-655443322110.html"
        art = self.wt / ".dfs" / "artefacts"
        art.mkdir(parents=True, exist_ok=True)
        (art / name).write_text("<p>a page</p>\n")
        item = self.wt / ".dfs" / "items" / "W1.md"
        item.write_text(item.read_text() + "\nSee .dfs/artefacts/%s for the picture.\n" % name)
        r = subprocess.run([sys.executable, str(HERE / "branch.py"), "merge", "W1"], cwd=self.root,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.git("show", "HEAD:.dfs/artefacts/" + name), "<p>a page</p>")

    def test_an_empty_parts_directory_beside_a_changed_task_file_does_not_refuse_the_commit(self):
        # `git commit --only` fails on a pathspec git knows nothing of: the task's parts
        # directory, left empty after its files were deleted by hand, is not one to name.
        self.run_chain("work,confirm", cap=2)
        item = self.wt / ".dfs" / "items" / "W1.md"
        item.write_text(item.read_text() + "- 2026-01-01T00:00:00Z · note\n")
        (self.wt / ".dfs" / "items" / "W1").mkdir(exist_ok=True)
        r = subprocess.run([sys.executable, str(HERE / "branch.py"), "merge", "W1"], cwd=self.root,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("the log and edits left uncommitted", self.git("log", "--format=%s"))
        self.assertNotIn("Fix what refuses the commit", (self.root / ".dfs/items/W1.md").read_text())

    def test_an_archive_part_staged_in_the_worktree_goes_into_the_runners_commit(self):
        # `--only` commits the task's own paths: the archive's parts directory is one, or an
        # archive part staged beside a changed task file would reopen the merge as dirty.
        self.run_chain("work,confirm", cap=2)
        item = self.wt / ".dfs" / "items" / "W1.md"
        item.write_text(item.read_text() + "- 2026-01-01T00:00:00Z · note\n")
        part = self.wt / ".dfs" / "archive" / "items" / "W1" / "fx.md"
        part.parent.mkdir(parents=True, exist_ok=True)
        part.write_text("**W1.1 Approach**: shelved\n")
        subprocess.run(["git", "add", "-f", str(part)], cwd=self.wt, check=True)
        r = subprocess.run([sys.executable, str(HERE / "branch.py"), "merge", "W1"], cwd=self.root,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("shelved", self.git("show", "HEAD:.dfs/archive/items/W1/fx.md"))

    def test_a_merge_waits_for_another_chains_merge_to_finish(self):
        # Two chains of a parallel work finishing at once: the second merge waits on the
        # lock the first holds, and goes through after it, rather than failing on git's
        # index.lock and being raised as the author's edits in the way.
        import fcntl
        import time
        import branch as dfs_branch
        self.run_chain("work,confirm", cap=2)
        with open(self.root / ".git" / dfs_branch.LOCK_NAME, "a") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            p = subprocess.Popen([sys.executable, str(HERE / "branch.py"), "merge", "W1"],
                                 cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 stdin=subprocess.DEVNULL, text=True)
            time.sleep(1.5)
            self.assertIsNone(p.poll(), "the merge ran while another held the lock")
            self.assertTrue(self.wt.exists())
            fcntl.flock(held, fcntl.LOCK_UN)
        out, err = p.communicate(timeout=60)
        self.assertEqual(p.returncode, 0, err)
        self.assertFalse(self.wt.exists())
        self.assertIn("merge the item's branch dfs/W1", self.git("log", "-1", "--format=%s"))

    def test_a_merge_from_a_checkout_off_the_default_branch_is_a_raise_not_a_pass(self):
        self.run_chain("work,confirm", cap=2)
        self.git("checkout", "-q", "-b", "elsewhere")
        r = subprocess.run([sys.executable, str(HERE / "branch.py"), "merge", "W1"], cwd=self.root,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 4, r.stderr)
        self.assertEqual(len(self.log("raise")), 1)
        self.assertTrue(self.wt.exists())

    def authors_merge_in_progress(self):
        """The author's own `git merge side` on main, conflicted on mine.txt, which they have
        resolved by hand and not yet added."""
        main = self.git("symbolic-ref", "--short", "HEAD")
        self.git("checkout", "-q", "-b", "side")
        (self.root / "mine.txt").write_text("side\n")
        self.git("add", "mine.txt")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "side edits mine")
        self.git("checkout", "-q", main)
        (self.root / "mine.txt").write_text("main\n")
        self.git("add", "mine.txt")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "main edits mine")
        m = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "merge", "side"], cwd=self.root, capture_output=True, text=True)
        self.assertTrue((self.root / ".git" / "MERGE_HEAD").exists(), m.stdout + m.stderr)
        (self.root / "mine.txt").write_text("the author's resolution\n")

    def assert_authors_merge_untouched(self):
        self.assertTrue((self.root / ".git" / "MERGE_HEAD").exists())
        self.assertEqual((self.root / "mine.txt").read_text(), "the author's resolution\n")
        self.assertTrue(self.wt.exists())
        self.assertNotIn("resolve the conflicts", (self.wt / ".dfs/items/W1.md").read_text())

    def test_a_merge_while_the_author_is_mid_merge_is_a_raise_and_leaves_their_merge_alone(self):
        self.run_chain("work,confirm", cap=2)
        self.authors_merge_in_progress()
        r = subprocess.run([sys.executable, str(HERE / "branch.py"), "merge", "W1"], cwd=self.root,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 4, r.stderr)
        self.assertEqual(len(self.log("raise")), 1)
        self.assertIn("its own merge unfinished", self.log("raise")[0]["body"])
        self.assert_authors_merge_untouched()

    def test_the_authors_accept_while_they_are_mid_merge_is_a_raise_and_leaves_their_merge_alone(self):
        self.run_chain("work,confirm", cap=2)
        self.authors_merge_in_progress()
        subprocess.run([sys.executable, str(HERE / "tree.py"), "log", "W1", "accept"],
                       cwd=self.root, check=True, capture_output=True, stdin=subprocess.DEVNULL)
        self.assertEqual(len(self.log("raise")), 1)
        self.assert_authors_merge_untouched()

    def authors_rebase_in_progress(self):
        """The author's own `git rebase side` of main, stopped on a conflict in mine.txt: HEAD
        is detached for as long as it is unfinished."""
        main = self.git("symbolic-ref", "--short", "HEAD")
        self.git("checkout", "-q", "-b", "up")
        (self.root / "mine.txt").write_text("up\n")
        self.git("add", "mine.txt")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "up edits mine")
        self.git("checkout", "-q", main)
        (self.root / "mine.txt").write_text("main\n")
        self.git("add", "mine.txt")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "main edits mine")
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "rebase", "up"],
                       cwd=self.root, capture_output=True, text=True)
        self.assertTrue(list((self.root / ".git").glob("rebase-*")), "the rebase should be stopped")

    def test_a_merge_while_the_author_is_mid_rebase_is_a_logged_raise_and_the_task_reads_blocked(self):
        self.run_chain("work,confirm", cap=2)
        self.authors_rebase_in_progress()
        r = subprocess.run([sys.executable, str(HERE / "branch.py"), "merge", "W1"], cwd=self.root,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 4, r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(len(self.log("raise")), 1)
        self.assertIn("rebase unfinished", self.log("raise")[0]["body"])
        self.assertTrue(list((self.root / ".git").glob("rebase-*")))
        self.assertTrue(self.wt.exists())
        self.assertEqual(dfs_tree.status_of(self.tree())[0], "blocked")

    def test_a_merge_from_a_detached_head_is_a_logged_raise_naming_it(self):
        self.run_chain("work,confirm", cap=2)
        self.git("checkout", "-q", "--detach")
        r = subprocess.run([sys.executable, str(HERE / "branch.py"), "merge", "W1"], cwd=self.root,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 4, r.stderr)
        self.assertEqual(len(self.log("raise")), 1)
        self.assertIn("detached HEAD", self.log("raise")[0]["body"])
        self.assertTrue(self.wt.exists())

    def test_a_merge_with_the_branch_checked_out_in_the_main_checkout_is_a_raise_not_a_pass(self):
        self.run_chain("work,confirm", cap=2)
        shutil.rmtree(self.wt)
        self.git("worktree", "prune")
        main = self.git("symbolic-ref", "--short", "HEAD")
        self.git("checkout", "-q", "dfs/W1")
        r = subprocess.run([sys.executable, str(HERE / "branch.py"), "merge", "W1"], cwd=self.root,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 4, r.stderr)
        self.assertEqual(len(self.log("raise")), 1)
        self.assertIn("checked out", self.log("raise")[0]["body"])
        self.assertEqual(self.git("symbolic-ref", "--short", "HEAD"), "dfs/W1")
        self.assertNotIn("W1.1", self.git("log", "--format=%s", main))

    def test_a_rebase_left_unfinished_in_the_worktree_is_said_so_not_aborted(self):
        main = self.git("symbolic-ref", "--short", "HEAD")
        self.run_chain("work,confirm", cap=2)
        (self.root / "other.txt").write_text("main's own file\n")
        self.git("add", "other.txt")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "main moves")
        # a session's `git rebase -i`, stopped at an `edit` with nothing staged
        started = subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", "rebase", "--autostash", "-i", main],
            cwd=self.wt, capture_output=True, text=True,
            env=dict(os.environ, GIT_SEQUENCE_EDITOR="sed -i 's/^pick/edit/'"))
        self.assertTrue(list((self.root / ".git").glob("worktrees/*/rebase-merge")),
                        started.stdout + started.stderr)
        self.assertTrue(list((self.root / ".git").glob("worktrees/*/rebase-merge")))
        r = subprocess.run([sys.executable, str(HERE / "branch.py"), "merge", "W1"], cwd=self.root,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertTrue(list((self.root / ".git").glob("worktrees/*/rebase-merge")))
        self.assertIn("rebase left unfinished", (self.wt / ".dfs/items/W1.md").read_text())
        self.assertNotIn("W1.1", self.git("log", "--format=%s", main))

    def test_a_session_can_be_briefed_while_a_rebase_is_stopped_in_the_worktree(self):
        """HEAD is detached for as long as the rebase is stopped. The node that asks a session to
        finish or abort it must be one a session can be briefed for (W265)."""
        main = self.git("symbolic-ref", "--short", "HEAD")
        self.run_chain("work,confirm", cap=2)
        (self.root / "other.txt").write_text("main's own file\n")
        self.git("add", "other.txt")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "main moves")
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", "rebase", "--autostash", "-i", main],
            cwd=self.wt, capture_output=True, text=True,
            env=dict(os.environ, GIT_SEQUENCE_EDITOR="sed -i 's/^pick/edit/'"))
        subprocess.run([sys.executable, str(HERE / "branch.py"), "merge", "W1"], cwd=self.root,
                       capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertTrue(self.stopped_rebases())
        r = subprocess.run([sys.executable, str(HERE / "state.py"), "--brief", "W1"], cwd=self.wt,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Finish or abort the rebase left unfinished", r.stdout)
        rc, meta, out = self.run_chain("work", cap=1)
        self.assertNotEqual(meta.get("stop"), "brief", out)
        self.assertNotIn("cannot be briefed", out)
        self.assertIn("Finish or abort the rebase left unfinished", out)
        self.assertNotIn("not a symbolic ref", out)

    def conflicting_main(self):
        """W1 worked and confirmed in its worktree, then main changes app.txt, so the rebase of
        the branch onto main conflicts."""
        self.run_chain("work,confirm", cap=2)
        self.commit_app("app\nmain's line\n")
        (self.wt / "app.txt").write_text("app\nthe branch's line\n")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "W1.9: the branch edits app", cwd=self.wt)

    def merge_with_patched_git(self, patch, before=""):
        """`branch.merge('W1')` in a process where `branch._git` is wrapped by `patch(real)`."""
        code = ("import sys, subprocess; sys.path.insert(0, %r); import branch; real = branch._git\n"
                "%sbranch._git = %s\n"
                "try:\n    print(branch.merge('W1'))\nexcept KeyboardInterrupt:\n    print('interrupted')\n"
                % (str(HERE), before, patch))
        return subprocess.run([sys.executable, "-c", code], cwd=self.root, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL)

    def test_an_interrupt_while_the_rebase_is_stopped_aborts_it_before_it_goes_on(self):
        self.conflicting_main()
        r = self.merge_with_patched_git(
            "lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt) if a[:2] == ('diff', '--name-only') "
            "else real(*a, **k)")
        self.assertEqual(r.stdout.strip(), "interrupted", r.stdout + r.stderr)
        self.assertEqual(list((self.root / ".git").glob("worktrees/*/rebase-*")), [])
        self.assertEqual(self.git("symbolic-ref", "--short", "HEAD", cwd=self.wt), "dfs/W1")

    FAIL_REBASE_ABORT = ("lambda *a, **k: subprocess.CompletedProcess(a, 128, '', 'fatal: cannot abort') "
                         "if a[:2] == ('rebase', '--abort') else real(*a, **k)")
    FAIL_MERGE_ABORT = ("lambda *a, **k: subprocess.CompletedProcess(a, 128, '', 'fatal: cannot abort') "
                        "if a[:2] == ('merge', '--abort') else real(*a, **k)")
    INTERRUPT_AT_CONFLICT = ("(_ for _ in ()).throw(KeyboardInterrupt) "
                             "if a[:2] == ('diff', '--name-only') and '--diff-filter=U' in a else real(*a, **k)")

    def stopped_rebases(self):
        return list((self.root / ".git").glob("worktrees/*/rebase-*"))

    def test_a_conflicting_rebase_whose_abort_fails_reopens_the_item_with_a_node_saying_so(self):
        self.conflicting_main()
        r = self.merge_with_patched_git(self.FAIL_REBASE_ABORT)
        self.assertEqual(r.stdout.strip(), "conflict", r.stdout + r.stderr)
        self.assertTrue(self.stopped_rebases())
        text = (self.wt / ".dfs/items/W1.md").read_text()
        self.assertIn("Abort the rebase of dfs/W1 that git would not abort", text)
        self.assertIn("cannot abort", text)
        self.assert_abort_drops_the_node_and_the_next_merge_reopens()

    def assert_abort_drops_the_node_and_the_next_merge_reopens(self):
        """What the node for a rebase git would not abort promises. It says that the abort asked
        for drops it, and it does (git puts the branch back as it was), so what must hold is that
        the next merge of the item meets the same conflict and reopens it with the normal node."""
        node = "Abort the rebase of dfs/W1 that git would not abort"
        self.assertIn("also drops this node", (self.wt / ".dfs/items/W1.md").read_text())
        self.git("rebase", "--abort", cwd=self.wt)
        self.assertNotIn(node, (self.wt / ".dfs/items/W1.md").read_text())
        r = self.merge_with_patched_git("real")
        self.assertEqual(r.stdout.strip(), "conflict", r.stdout + r.stderr)
        self.assertEqual(self.stopped_rebases(), [])
        text = (self.wt / ".dfs/items/W1.md").read_text()
        self.assertIn("Rebase dfs/W1 onto", text)
        self.assertNotIn(node, text)

    def test_a_conflicting_merge_whose_abort_fails_reopens_the_item_with_a_node_saying_so(self):
        self.conflicting_main()
        r = self.merge_with_patched_git(self.FAIL_MERGE_ABORT, before="branch._rebase = lambda *a: True\n")
        self.assertEqual(r.stdout.strip(), "conflict", r.stdout + r.stderr)
        text = (self.wt / ".dfs/items/W1.md").read_text()
        self.assertIn("Abort the merge of dfs/W1 into", text)
        self.assertIn("cannot abort", text)
        self.git("merge", "--abort")
        self.assertIn("Abort the merge of dfs/W1 into", (self.wt / ".dfs/items/W1.md").read_text())

    def test_an_interrupt_during_the_rebase_itself_aborts_it_before_it_goes_on(self):
        self.conflicting_main()
        r = self.merge_with_patched_git(
            "lambda *a, **k: self_interrupt(real(*a, **k)) if 'rebase' in a and '--abort' not in a "
            "else real(*a, **k)",
            before="def self_interrupt(r):\n    raise KeyboardInterrupt\n")
        self.assertEqual(r.stdout.strip(), "interrupted", r.stdout + r.stderr)
        self.assertEqual(self.stopped_rebases(), [])
        self.assertEqual(self.git("symbolic-ref", "--short", "HEAD", cwd=self.wt), "dfs/W1")

    def test_an_interrupt_while_the_rebase_is_stopped_whose_abort_fails_reopens_the_item(self):
        self.conflicting_main()
        r = self.merge_with_patched_git(
            "lambda *a, **k: subprocess.CompletedProcess(a, 128, '', 'fatal: cannot abort') "
            "if a[:2] == ('rebase', '--abort') else "
            "(_ for _ in ()).throw(KeyboardInterrupt) if a[:2] == ('diff', '--name-only') else real(*a, **k)")
        self.assertEqual(r.stdout.strip(), "interrupted", r.stdout + r.stderr)
        self.assertTrue(self.stopped_rebases())
        self.assert_abort_drops_the_node_and_the_next_merge_reopens()

    def test_an_interrupted_merge_whose_abort_fails_reopens_the_item_with_a_node(self):
        self.conflicting_main()
        r = self.merge_with_patched_git(
            "lambda *a, **k: subprocess.CompletedProcess(a, 128, '', 'fatal: cannot abort') "
            "if a[:2] == ('merge', '--abort') else " + self.INTERRUPT_AT_CONFLICT,
            before="branch._rebase = lambda *a: True\n")
        self.assertEqual(r.stdout.strip(), "interrupted", r.stdout + r.stderr)
        self.assertIn("Abort the merge of dfs/W1 into", (self.wt / ".dfs/items/W1.md").read_text())
        self.git("merge", "--abort")
        self.assertIn("Abort the merge of dfs/W1 into", (self.wt / ".dfs/items/W1.md").read_text())

    def test_an_interrupted_merge_whose_node_cannot_be_written_still_ends_in_the_interrupt(self):
        self.conflicting_main()
        r = self.merge_with_patched_git(
            "lambda *a, **k: subprocess.CompletedProcess(a, 128, '', 'fatal: cannot abort') "
            "if a[:2] == ('merge', '--abort') else " + self.INTERRUPT_AT_CONFLICT,
            before="branch._rebase = lambda *a: True\n"
                   "branch._reopen_with = lambda *a: (_ for _ in ()).throw(OSError('read-only'))\n")
        self.assertEqual(r.stdout.strip(), "interrupted", r.stdout + r.stderr)
        self.git("merge", "--abort")

    def test_a_conflicting_rebase_is_aborted_and_the_node_names_the_conflict(self):
        self.conflicting_main()
        r = self.merge_with_patched_git("real")
        self.assertEqual(r.stdout.strip(), "conflict", r.stdout + r.stderr)
        self.assertEqual(list((self.root / ".git").glob("worktrees/*/rebase-*")), [])
        self.assertIn("Rebase dfs/W1 onto", (self.wt / ".dfs/items/W1.md").read_text())

    def test_an_item_is_worked_in_place_when_the_checkout_is_off_main_and_master(self):
        self.git("checkout", "-q", "-b", "elsewhere")
        rc, meta, out = self.run_chain("work,confirm", cap=2)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.kinds_run(), ["work", "work"], out)
        self.assertFalse(self.wt.exists())
        self.assertEqual(self.git("branch", "--list", "dfs/W1"), "")
        self.assertEqual(self.git("symbolic-ref", "--short", "HEAD"), "elsewhere")
        self.assertIn("W1.1: the step is done", self.git("log", "--format=%s"))

    def test_a_task_with_a_worktree_is_not_done_unmerged_when_the_checkout_is_off_main_and_master(self):
        self.run_chain("work", cap=1)
        main = self.git("symbolic-ref", "--short", "HEAD")
        self.git("checkout", "-q", "-b", "elsewhere")
        elsewhere = self.git("rev-parse", "HEAD")
        rc, meta, out = self.run_chain("work,confirm,rok", cap=3)
        self.assertNotEqual(meta.get("stop"), "done", out)
        self.assertEqual(self.git("rev-parse", "HEAD"), elsewhere, out)
        self.assertIn("W1.1: the step is done", self.git("log", "--format=%s", "dfs/W1"))
        self.assertTrue(self.wt.exists())
        self.assertEqual(len(self.log("raise")), 1, out)
        self.assertEqual(dfs_tree.status_of(self.tree())[0], "blocked")
        self.git("checkout", "-q", main)
        r = subprocess.run([sys.executable, str(HERE / "branch.py"), "merge", "W1"], cwd=self.root,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("W1.1: the step is done", self.git("log", "--format=%s"))

    def test_a_chain_in_a_repo_with_no_commit_yet_works_in_place(self):
        shutil.rmtree(self.root / ".git")
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        rc, meta, out = self.run_chain("work,confirm", cap=2)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.kinds_run(), ["work", "work"], out)
        self.assertFalse(self.wt.exists())
        self.assertEqual(self.git("log", "--format=%s"), "W1.1: the step is done")

    def test_a_branch_whose_worktree_was_removed_by_hand_is_checked_out_again_and_merged(self):
        self.run_chain("work,confirm", cap=2)
        shutil.rmtree(self.wt)
        r = subprocess.run([sys.executable, str(HERE / "branch.py"), "merge", "W1"], cwd=self.root,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("worktree was missing", r.stderr)
        self.assertIn("W1.1: the step is done", self.git("log", "--format=%s"))
        self.assertEqual(self.git("branch", "--list", "dfs/W1"), "")
        self.assertFalse(self.wt.exists())

    def test_a_worktree_removed_by_hand_is_cut_again_by_enter(self):
        self.run_chain("work,confirm", cap=2)
        shutil.rmtree(self.wt)
        self.enter()
        self.assertTrue((self.wt / ".git").exists())
        self.assertIn("W1.1: the step is done", self.git("log", "--format=%s", cwd=self.wt))

    def test_a_branch_whose_worktree_was_removed_by_hand_off_main_is_a_raise_not_a_pass(self):
        self.run_chain("work,confirm", cap=2)
        shutil.rmtree(self.wt)
        self.git("checkout", "-q", "-b", "elsewhere")
        rc, meta, out = self.run_chain("work,confirm,rok", cap=2)
        self.assertEqual(meta.get("stop"), "blocked", out)
        self.assertEqual(len(self.log("raise")), 1, out)
        self.assertIn("dfs/W1", self.git("branch", "--list", "dfs/W1"))
        self.assertTrue(self.wt.exists())

    def test_a_staged_rename_is_one_dirty_path_not_two(self):
        self.git("mv", "app.txt", "moved.txt")
        code = ("import sys; sys.path.insert(0, %r); import branch; "
                "print(branch._dirty(['app.txt', 'moved.txt']))" % str(HERE))
        out = subprocess.run([sys.executable, "-c", code], cwd=self.root, capture_output=True,
                             text=True, check=True).stdout
        self.assertEqual(out.strip(), "[('R ', 'moved.txt')]")

    def branch_call(self, code):
        return subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r); import branch; %s"
                               % (str(HERE), code)], cwd=self.root, capture_output=True, text=True, check=True).stdout.strip()

    def test_a_set_aside_that_saves_nothing_does_not_take_an_older_kept_stash_for_its_own(self):
        (self.root / "app.txt").write_text("kept\n")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "stash", "push", "-q", "-m", "dfs-merge-W1")
        self.assertEqual(self.branch_call("print(branch._set_aside('W1', ['app.txt']))"), "None")
        self.assertEqual(len(self.stashes().splitlines()), 1)

    def test_putting_a_stash_back_never_drops_another_sessions_entry_when_its_own_is_gone(self):
        (self.root / "app.txt").write_text("ours\n")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "stash", "push", "-q", "-m", "dfs-merge-W1")
        ours = self.git("rev-parse", "stash@{0}")
        self.git("stash", "drop", "-q")
        (self.root / "app.txt").write_text("theirs\n")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "stash", "push", "-q", "-m", "another session")
        self.assertEqual(self.branch_call("print(branch._put_back(%r, ['app.txt']))" % ours), "True")
        self.assertEqual((self.root / "app.txt").read_text(), "ours\n")
        self.assertEqual(self.stashes(), "On %s: another session" % self.git("symbolic-ref", "--short", "HEAD"))

    def test_a_stash_whose_staged_half_alone_will_not_apply_is_put_back_without_the_index(self):
        # staged edit to line 1, then undone in the working tree, and line 3 edited; the merge
        # changed line 1, so `--index` cannot apply but the working-tree edit merges cleanly
        self.commit_app("1\n2\n3\n")
        (self.root / "app.txt").write_text("A\n2\n3\n")
        self.git("add", "app.txt")
        (self.root / "app.txt").write_text("1\n2\nC\n")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "stash", "push", "-q", "-m", "dfs-merge-W1")
        ours = self.git("rev-parse", "stash@{0}")
        self.commit_app("Z\n2\n3\n")
        self.assertEqual(self.branch_call("print(branch._put_back(%r, ['app.txt']))" % ours), "True")
        self.assertEqual((self.root / "app.txt").read_text(), "Z\n2\nC\n")
        self.assertEqual(self.stashes(), "")

    def test_a_set_aside_finds_its_own_entry_when_another_session_pushes_right_after(self):
        (self.root / "other.txt").write_text("theirs\n")
        self.git("add", "other.txt")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "other")
        (self.root / "app.txt").write_text("the author's edit\n")
        (self.root / "other.txt").write_text("another session's edit\n")
        sha = self.branch_call(
            "orig = branch._git\n"
            "def racing(*a, **k):\n"
            "    r = orig(*a, **k)\n"
            "    if 'push' in a and 'dfs-merge-W1' in a:\n"
            "        orig(*branch._identity(), 'stash', 'push', '-q', '-m', 'another session', '--', 'other.txt')\n"
            "    return r\n"
            "branch._git = racing\n"
            "print(branch._set_aside('W1', ['app.txt']))")
        entries = self.git("stash", "list", "--format=%H %gs").splitlines()
        self.assertEqual(len(entries), 2)
        self.assertEqual([l.split(" ", 1)[0] for l in entries if l.endswith("dfs-merge-W1")], [sha])

    def interrupted_merge(self, after):
        """Run `branch.merge('W1')` with the `after`-th `merge --no-ff` of git (1 = the refused
        one, 2 = the retry over the stash) made to raise KeyboardInterrupt before it runs."""
        return self.branch_call(
            "orig = branch._git\n"
            "seen = []\n"
            "def stopping(*a, **k):\n"
            "    if 'merge' in a and '--no-ff' in a:\n"
            "        seen.append(1)\n"
            "        if len(seen) == %d:\n"
            "            raise KeyboardInterrupt\n"
            "    return orig(*a, **k)\n"
            "branch._git = stopping\n"
            "try:\n"
            "    print(branch.merge('W1'))\n"
            "except KeyboardInterrupt:\n"
            "    print('interrupted')" % after)

    def test_an_interrupt_in_the_merge_after_the_edit_was_set_aside_puts_it_back(self):
        (self.root / "app.txt").write_text("the author's edit\n")
        self.run_chain("code,confirm", cap=2)
        self.assertEqual(self.interrupted_merge(2), "interrupted")
        # the edit is in the working tree again, the stash is empty, the merge never happened
        self.assertEqual((self.root / "app.txt").read_text(), "the author's edit\n")
        self.assertEqual(self.stashes(), "")
        self.assertEqual(self.git("log", "--merges", "--format=%s"), "")
        self.assertFalse((self.root / ".git" / "MERGE_HEAD").exists())
        self.assertTrue(self.wt.exists())

    def test_an_interrupt_after_the_merge_that_the_edit_cannot_follow_raises_for_the_stash(self):
        (self.root / "app.txt").write_text("the author's edit\n")
        self.run_chain("code,confirm", cap=2)
        out = self.branch_call(
            "orig = branch._git\n"
            "def stopping(*a, **k):\n"
            "    if 'worktree' in a and 'remove' in a:\n"
            "        raise KeyboardInterrupt\n"
            "    return orig(*a, **k)\n"
            "branch._git = stopping\n"
            "try:\n"
            "    print(branch.merge('W1'))\n"
            "except KeyboardInterrupt:\n"
            "    print('interrupted')")
        self.assertEqual(out, "interrupted")
        raised = self.log("raise")
        self.assertEqual(len(raised), 1)
        self.assertIn("was interrupted", raised[0]["body"])
        self.assertIn("git stash apply", raised[0]["body"])
        self.assertIn("dfs-merge-W1", self.stashes())

    def test_a_stash_that_cannot_be_put_back_when_the_merge_is_refused_is_raised_for_by_name(self):
        (self.root / "app.txt").write_text("the author's edit\n")
        self.run_chain("code,confirm", cap=2)
        self.branch_call(
            "import subprocess\n"
            "orig = branch._git\n"
            "seen = []\n"
            "def refusing(*a, **k):\n"
            "    if 'merge' in a and '--no-ff' in a:\n"
            "        seen.append(1)\n"
            "        if len(seen) == 2:\n"
            "            return subprocess.CompletedProcess(a, 1, '', 'error: Your local changes to the "
            "following files would be overwritten by merge:\\n\\tapp.txt\\n')\n"
            "    return orig(*a, **k)\n"
            "branch._git = refusing\n"
            "branch._put_back = lambda sha, paths: False\n"
            "print(branch.merge('W1'))")
        bodies = [r["body"] for r in self.log("raise")]
        self.assertTrue(any("is not merged, and" in b and "git stash apply" in b for b in bodies), bodies)
        self.assertIn("dfs-merge-W1", self.stashes())

    def test_a_stash_put_back_without_its_index_says_the_staged_edits_came_back_unstaged(self):
        self.commit_app("1\n2\n3\n")
        (self.root / "app.txt").write_text("A\n2\n3\n")
        self.git("add", "app.txt")
        (self.root / "app.txt").write_text("1\n2\nC\n")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "stash", "push", "-q", "-m", "dfs-merge-W1")
        ours = self.git("rev-parse", "stash@{0}")
        self.commit_app("Z\n2\n3\n")
        r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r); import branch; "
                            "print(branch._put_back(%r, ['app.txt']))" % (str(HERE), ours)],
                           cwd=self.root, capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "True")
        self.assertIn("staged edits to app.txt came back unstaged", r.stderr)

    def git_that_loses_the_lock_race(self, times):
        """A `git` ahead of the real one on PATH whose first `times` `worktree add -b` cut the
        branch as git does, then fail on the new worktree's index lock; returns the PATH."""
        bindir = self.aside / "bin"
        bindir.mkdir()
        real = shutil.which("git")
        (bindir / "git").write_text(
            "#!/bin/bash\nn=$(cat %(c)s 2>/dev/null || echo 0)\n"
            'if [ "$1 $2" = "worktree add" ] && [ "$4" = "-b" ] && [ "$n" -lt %(t)d ]; then\n'
            "  echo $((n+1)) > %(c)s\n  %(g)s branch \"$5\" HEAD\n"
            "  echo \"Preparing worktree (new branch '$5')\" >&2\n"
            "  echo \"fatal: Unable to create '$PWD/.git/worktrees/W1/index.lock': File exists.\" >&2\n"
            "  exit 128\nfi\nexec %(g)s \"$@\"\n" % {"c": self.aside / "races", "t": times, "g": real})
        (bindir / "git").chmod(0o755)
        return "%s:%s" % (bindir, os.environ["PATH"])

    def enter_on(self, path):
        return subprocess.run([sys.executable, str(HERE / "branch.py"), "enter", "W1"], cwd=self.root,
                              env=dict(os.environ, PATH=path), capture_output=True, text=True)

    def test_a_worktree_that_loses_the_lock_race_is_cut_again_and_the_race_is_logged(self):
        r = self.enter_on(self.git_that_loses_the_lock_race(2))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.wt / ".git").exists())
        self.assertEqual(self.git("rev-parse", "dfs/W1"), self.git("rev-parse", "HEAD"))
        self.assertEqual(r.stderr.count("lost a lock race"), 2, r.stderr)
        self.assertIn("running git or inside the repository now:", r.stderr)
        self.assertNotIn("existed; reused", r.stderr)

    def test_a_worktree_that_keeps_losing_the_lock_race_stops_with_git_s_words_and_no_leftover_branch(self):
        r = self.enter_on(self.git_that_loses_the_lock_race(99))
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual(r.stderr.count("lost a lock race"), 5, r.stderr)
        self.assertIn("index.lock': File exists", r.stderr.strip().splitlines()[-1] + r.stderr)
        self.assertEqual(self.git("branch", "--list", "dfs/W1"), "")
        self.assertFalse(self.wt.exists())

    def test_a_worktree_git_will_not_remove_is_said_so_not_claimed_removed(self):
        self.run_chain("work,confirm", cap=2)
        self.git("worktree", "lock", str(self.wt))
        r = subprocess.run([sys.executable, str(HERE / "branch.py"), "merge", "W1"], cwd=self.root,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("merged, but its worktree could not be removed", r.stderr)
        self.assertIn("W1.1: the step is done", self.git("log", "--format=%s"))
        self.assertTrue(self.wt.exists())

    def read_only_box(self):
        """A directory under the worktree like a replay box's copy of the nix store: 0555, so the
        file in it cannot be unlinked (W130's merge, 2026-11-05)."""
        box = self.wt / ".dfs" / "runs" / "replays" / "box" / "store"
        box.mkdir(parents=True)
        (box / "lib.so").write_text("x")
        box.chmod(0o555)
        self.addCleanup(lambda: [os.chmod(d, 0o755) for d, _, _ in os.walk(self.root) if os.path.isdir(d)])
        return box

    def merge_w1(self):
        return subprocess.run([sys.executable, str(HERE / "branch.py"), "merge", "W1"], cwd=self.root,
                              capture_output=True, text=True, stdin=subprocess.DEVNULL)

    def test_a_worktree_with_a_read_only_directory_is_removed_all_the_same(self):
        self.run_chain("work,confirm", cap=2)
        self.read_only_box()
        r = self.merge_w1()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("could not be removed", r.stderr)
        self.assertFalse(self.wt.exists(), "the directory git stopped at is removed too")
        self.assertIn("W1.1: the step is done", self.git("log", "--format=%s"))

    def test_a_worktree_directory_that_cannot_be_removed_is_reported_with_what_is_left_and_why(self):
        self.run_chain("work,confirm", cap=2)
        box = self.read_only_box()
        self.root.joinpath(".dfs", "worktrees").chmod(0o555)   # nothing below it can be unlinked
        self.addCleanup(self.root.joinpath(".dfs", "worktrees").chmod, 0o755)
        r = self.merge_w1()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("merged, but its worktree could not be removed", r.stderr)
        self.assertIn("%s is left on disk" % self.wt, r.stderr)
        self.assertTrue(self.wt.exists())
        self.assertFalse(dfs_tree.dfs_paths.is_worktree_dir(self.wt), "what is left is not taken for a worktree")
        self.assertIn("Permission denied", r.stderr)
        self.assertNotIn("its worktree removed", r.stderr)   # it is still there

    def test_the_authors_accept_merges_the_branch_too(self):
        rc, meta, out = self.run_chain("work,confirm", cap=2)
        self.assertIn("dfs/W1", self.git("branch", "--list", "dfs/W1"))
        subprocess.run([sys.executable, str(HERE / "tree.py"), "log", "W1", "accept"],
                       cwd=self.root, check=True, capture_output=True, stdin=subprocess.DEVNULL)
        self.assertFalse(self.wt.exists())
        self.assertIn("W1.1: the step is done", self.git("log", "--format=%s"))
        self.assertTrue(self.log("accept"))

    def test_a_chain_started_on_a_merged_item_says_it_is_done_even_over_a_leftover_directory(self):
        # W130, 2026-11-05: the work started the item 3 seconds after it merged; a leftover
        # directory with a dangling `.git` was taken for its worktree and the chain died
        # saying the task file was missing.
        self.run_chain("work,confirm", cap=2)
        subprocess.run([sys.executable, str(HERE / "tree.py"), "log", "W1", "accept"],
                       cwd=self.root, check=True, capture_output=True, stdin=subprocess.DEVNULL)
        self.assertEqual(self.git("branch", "--list", "dfs/W1"), "")
        self.wt.mkdir(parents=True)
        (self.wt / ".git").write_text("gitdir: %s\n" % (self.root / ".git" / "worktrees" / "W1"))
        rc, meta, out = self.run_chain("work,confirm", cap=2)
        self.assertEqual((rc, meta.get("stop")), (0, "done"), out)
        self.assertIn("W1 is done and its branch dfs/W1 is merged", out)
        self.assertNotIn("cannot be briefed", out)
        self.assertNotIn("not a git repository", out)

    def test_the_authors_accept_while_a_chain_reviews_leaves_the_merge_to_the_chain(self):
        rc, meta, out = self.run_chain("work,confirm,raccept,fixn,rok", MAIN_ROOT=str(self.root))
        self.assertEqual((rc, meta.get("stop")), (0, "done"), out)
        # the review kept its worktree: its finding and its verdict were written
        self.assertEqual([e["args"][:2] for e in self.log("end")][-3:],
                         [["review", "ok"], ["work", "ok"], ["review", "ok"]], out)
        self.assertEqual([e["args"][:1] for e in self.log("review")], [["issues"], ["ok"]], out)
        self.assertEqual([(n["id"], n["status"]) for n in self.tree()["nodes"]],
                         [("W1.1", "confirmed"), ("W1.2", "confirmed")], out)
        # and the branch was merged once, by the chain's own done stop
        self.assertEqual(self.git("log", "--merges", "--format=%s"), "W1: merge the item's branch dfs/W1")
        self.assertIn("W1.2: fixed", self.git("log", "--format=%s"))
        self.assertFalse(self.wt.exists())

    def test_an_accept_held_back_for_a_chain_is_merged_however_that_chain_stops(self):
        for recipe in ("racceptfail", "racceptsilent"):
            with self.subTest(recipe=recipe):
                self.tearDown()
                self.setUp()
                rc, meta, out = self.run_chain("work,confirm," + recipe, MAIN_ROOT=str(self.root))
                self.assertNotEqual(meta.get("stop"), "done", out)
                self.assertTrue(self.log("accept"), out)
                # the accept read done, so the chain's exit merged it: never done and unmerged
                self.assertEqual(self.git("log", "--merges", "--format=%s"),
                                 "W1: merge the item's branch dfs/W1", out)
                self.assertFalse(self.wt.exists(), out)
                self.assertEqual(self.git("branch", "--list", "dfs/W1"), "", out)

    def with_resources(self):
        f = self.root / ".dfs" / "items" / "W1.md"
        f.write_text(f.read_text().replace(
            "## Tree", "## Resources\n\n- a fake service on port 9; remove: `kill-it`\n"
            "  and its log under /tmp/x\n- removed: a scratch directory\n\n## Tree"))
        subprocess.run("git add -A && git -c user.name=t -c user.email=t@t commit -qm resources",
                       shell=True, cwd=self.root, check=True)

    def test_a_task_merged_on_an_accept_raises_the_resources_not_marked_removed(self):
        self.with_resources()
        rc, meta, out = self.run_chain("work,confirm,racceptfail", MAIN_ROOT=str(self.root))
        self.assertEqual(self.git("branch", "--list", "dfs/W1"), "", out)
        raised = [e for e in self.log("raise") if "without a passing review" in e["body"]]
        self.assertEqual(len(raised), 1, out)
        self.assertIn("a fake service on port 9", raised[0]["body"])
        self.assertIn("and its log under /tmp/x", raised[0]["body"])
        self.assertNotIn("scratch directory", raised[0]["body"])

    def test_a_task_merged_but_blocked_on_the_authors_stash_raises_the_resources_too(self):
        self.with_resources()
        (self.root / "app.txt").write_text("the author's edit\n")
        rc, meta, out = self.run_chain("code,confirm,racceptfail", MAIN_ROOT=str(self.root))
        self.assertEqual(self.git("log", "--merges", "--format=%s"), "W1: merge the item's branch dfs/W1", out)
        self.assertIn("dfs-merge-W1", self.stashes())
        raised = [e for e in self.log("raise") if "without a passing review" in e["body"]]
        self.assertEqual(len(raised), 1, out)
        self.assertIn("a fake service on port 9", raised[0]["body"])

    def test_a_task_landed_through_github_without_a_passing_review_raises_the_resources(self):
        self.with_resources()
        bare, view, gh = self.github_task()
        gh("pr", "W1")
        subprocess.run([sys.executable, str(HERE / "tree.py"), "log", "W1", "accept"], cwd=self.wt,
                       stdin=subprocess.DEVNULL, capture_output=True, check=True)   # an accept after the ok review
        self.merge_on_github(bare)
        view.write_text('{"state": "MERGED"}')
        r = gh("watch")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(self.wt.exists())
        raised = [e for e in self.log("raise") if "without a passing review" in e["body"]]
        self.assertEqual(len(raised), 1, r.stdout + r.stderr)
        self.assertIn("a fake service on port 9", raised[0]["body"])
        self.assertNotIn("scratch directory", raised[0]["body"])

    def test_a_task_landed_through_github_after_a_passing_review_raises_no_resources(self):
        self.with_resources()
        bare, view, gh = self.github_task()
        gh("pr", "W1")
        self.merge_on_github(bare)
        view.write_text('{"state": "MERGED"}')
        r = gh("watch")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.log("raise"), [], r.stdout + r.stderr)

    def test_a_task_a_review_passed_raises_no_resources_and_all_removed_raises_none(self):
        self.with_resources()
        rc, meta, out = self.run_chain("work,confirm,rok")
        self.assertEqual((rc, meta.get("stop")), (0, "done"), out)
        self.assertEqual(self.log("raise"), [], out)

    def test_resource_lines_are_read_by_their_mark(self):
        import branch as dfs_branch
        t = {"sections": {"Resources": "- `removed`: a\n- **Removed** b\n- [removed] c\n"
                                       "* live d\n  more of d\n- removed-not e\n"}}
        self.assertEqual(dfs_branch.unremoved_resources(t), ["* live d more of d", "- removed-not e"])
        self.assertEqual(dfs_branch.unremoved_resources({"sections": {}}), [])
        review = lambda *k: {"log": [{"kind": a, "args": b} for a, b in k]}
        self.assertTrue(dfs_branch.passed_review(review(("accept", []), ("review", ["ok"]))))
        self.assertFalse(dfs_branch.passed_review(review(("review", ["ok"]), ("accept", []))))
        self.assertFalse(dfs_branch.passed_review(review(("review", ["issues"]))))
        self.assertFalse(dfs_branch.passed_review(review()))

    def test_an_accept_held_back_for_a_chain_killed_outright_is_acceptable_again_and_merges(self):
        rc, meta, out = self.run_chain("work,confirm,racceptkill", MAIN_ROOT=str(self.root))
        # no trap ran: the task reads done and accepted, unmerged, its worktree kept
        self.assertTrue(self.wt.exists(), out)
        self.assertEqual(self.git("log", "--merges", "--format=%s"), "", out)
        old = dfs_tree.dfs_paths.work_root
        dfs_tree.dfs_paths.work_root = lambda: self.root
        try:
            t = dfs_tree.load("W1")
            self.assertEqual(dfs_tree.status_of(t)[0], "done", out)
            self.assertTrue(dfs_tree.accepted(t))
            self.assertTrue(dfs_tree.acceptable(t), "a second accept must be offered")
            import state as dfs_state
            self.assertEqual(dfs_state.state_for("W1")["standing"], ["tree"],
                             "the list must point at the second accept")
        finally:
            dfs_tree.dfs_paths.work_root = old
        subprocess.run([sys.executable, str(HERE / "tree.py"), "log", "W1", "accept"],
                       cwd=self.root, check=True, capture_output=True, stdin=subprocess.DEVNULL)
        self.assertEqual(self.git("log", "--merges", "--format=%s"), "W1: merge the item's branch dfs/W1")
        self.assertFalse(self.wt.exists())
        self.assertEqual(self.git("branch", "--list", "dfs/W1"), "")

    def test_the_exit_merge_waits_for_a_backgrounded_agent_to_end(self):
        # wait_agent as run.sh defines it, timed on a child that outlives the call
        src = RUNNER.read_text()
        fn = src[src.index("wait_agent() {"):]
        fn = fn[:fn.index("\n}\n") + 3]
        def waited(script):
            t0 = time.monotonic()
            subprocess.run(["bash", "-c", fn + "\n" + script], check=True, capture_output=True)
            return time.monotonic() - t0
        self.assertGreaterEqual(waited("sleep 1.5 & AGENT_PID=$!; wait_agent"), 1.4)
        self.assertLess(waited("AGENT_PID=; wait_agent"), 1.0)

    def test_a_session_in_the_worktree_is_briefed_with_the_law_as_the_author_has_it_now(self):
        self.enter()
        law = self.root / ".dfs" / "ROADMAP.md"
        law.write_text(ROADMAP + "\nL2 · committed after the branch was cut.\n")
        self.git("add", ".dfs/ROADMAP.md")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "L2")
        law.write_text(law.read_text() + "\nL3 · still uncommitted in the author's checkout.\n")
        for flag in ("--brief", "--critic-brief", "--review-brief"):
            out = subprocess.run([sys.executable, str(HERE / "state.py"), flag, "W1"], cwd=self.wt,
                                 capture_output=True, text=True).stdout
            self.assertIn("L2 · committed after the branch was cut.", out, flag)
            self.assertIn("L3 · still uncommitted in the author's checkout.", out, flag)
        # the branch's own copy is untouched: the law is read from main, not merged in
        self.assertNotIn("L2", (self.wt / ".dfs" / "ROADMAP.md").read_text())

    def test_the_authors_accept_from_a_checkout_off_the_default_branch_is_a_raise_not_a_pass(self):
        self.run_chain("work,confirm", cap=2)
        self.git("checkout", "-q", "-b", "elsewhere")
        r = subprocess.run([sys.executable, str(HERE / "tree.py"), "log", "W1", "accept"],
                           cwd=self.root, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.log("raise")), 1)
        self.assertIn("was not merged", self.log("raise")[0]["body"])
        self.assertTrue(self.wt.exists())
        self.assertIn("dfs/W1", self.git("branch", "--list", "dfs/W1"))
        self.assertEqual(dfs_tree.status_of(self.tree())[0], "blocked")

    def test_the_sessions_are_told_their_paths_from_the_worktree(self):
        self.run_chain("work", cap=1)
        self.assertEqual(Path((self.aside / "kinds.cwd").read_text().strip()), self.wt.resolve())

    def test_a_second_chain_reuses_the_branch_and_its_worktree(self):
        self.run_chain("work", cap=1)
        sha = self.git("rev-parse", "dfs/W1")
        rc, meta, out = self.run_chain("code,confirm", cap=2)
        self.assertEqual((rc, meta.get("stop")), (0, "cap"), out)
        self.assertNotIn("existed", out)
        self.assertEqual(self.git("merge-base", sha, "dfs/W1"), sha)
        self.assertEqual(self.git("worktree", "list").count("\n"), 1)

    def test_a_worktree_without_the_task_file_stops_the_chain_with_the_cause(self):
        self.run_chain("work", cap=1)
        (self.wt / ".dfs" / "items" / "W1.md").unlink()
        before = self.count.read_text()
        rc, meta, out = self.run_chain("work", cap=1)
        self.assertEqual((rc, meta.get("stop")), (2, "brief"), out)
        self.assertIn("has no .dfs/items/W1.md, which the main checkout has", meta.get("cause", ""))
        self.assertIn("W1 cannot be briefed: the worktree", out)
        self.assertEqual(self.count.read_text(), before)   # no session started

    def test_an_emptied_task_file_the_branch_has_stops_the_chain_with_the_way_back(self):
        self.run_chain("work", cap=1)
        f = self.wt / ".dfs" / "items" / "W1.md"
        lines = self.git("show", "dfs/W1:.dfs/items/W1.md").count("\n") + 1
        f.write_text("")   # what a kill between write_text's truncate and its write left of W118's
        before = self.count.read_text()
        rc, meta, out = self.run_chain("work", cap=1)
        self.assertEqual((rc, meta.get("stop")), (2, "brief"), out)
        self.assertEqual(meta.get("cause"), ".dfs/items/W1.md is empty, and the branch HEAD has %d "
                         "lines of it: restore it with git checkout -- .dfs/items/W1.md" % lines)
        self.assertIn("W1 cannot be briefed: .dfs/items/W1.md is empty", out)
        self.assertEqual(self.count.read_text(), before)   # no session started
        self.assertEqual(f.read_text(), "")                # left for the author to look at

    def untrack_task(self):
        """Take W1.md out of the default branch's HEAD and leave it untracked here, as a task
        written in the main checkout and never committed is."""
        self.git("rm", "-q", "--cached", ".dfs/items/W1.md")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "untrack W1")

    def test_an_untracked_task_file_reaches_a_fresh_cut(self):
        self.untrack_task()   # a task written from the screen or a chat, never committed (W127)
        rc, meta, out = self.run_chain("work", cap=1)
        self.assertEqual((rc, meta.get("stop")), (0, "cap"), out)
        self.assertIn("1 uncommitted path(s) of W1 moved into .dfs/worktrees/W1", out)
        self.assertIn("- for: look 1", (self.wt / ".dfs" / "items" / "W1.md").read_text())
        self.assertFalse((self.root / ".dfs" / "items" / "W1.md").exists())

    def test_an_untracked_task_file_reaches_a_reused_branchs_worktree(self):
        self.untrack_task()
        self.git("branch", "dfs/W1")   # cut by an earlier attempt, before the file was written
        rc, meta, out = self.run_chain("work", cap=1)
        self.assertEqual((rc, meta.get("stop")), (0, "cap"), out)
        self.assertIn("1 new path(s) of W1 moved into .dfs/worktrees/W1", out)
        self.assertIn("- for: look 1", (self.wt / ".dfs" / "items" / "W1.md").read_text())
        self.assertFalse((self.root / ".dfs" / "items" / "W1.md").exists())

    def test_an_untracked_task_file_reaches_a_worktree_that_exists(self):
        self.untrack_task()
        self.git("worktree", "add", "-q", "-b", "dfs/W1", str(self.wt))
        rc, meta, out = self.run_chain("work", cap=1)
        self.assertEqual((rc, meta.get("stop")), (0, "cap"), out)
        self.assertIn("1 new path(s) of W1 moved into .dfs/worktrees/W1", out)
        self.assertIn("- for: look 1", (self.wt / ".dfs" / "items" / "W1.md").read_text())
        self.assertFalse((self.root / ".dfs" / "items" / "W1.md").exists())

    def test_a_moved_task_file_s_attachment_reaches_a_worktree_that_exists(self):
        name = "0f1e2d3c-4b5a-4968-8776-655443322111.png"
        self.untrack_task()
        self.git("worktree", "add", "-q", "-b", "dfs/W1", str(self.wt))
        (self.root / ".dfs" / "artefacts").mkdir(exist_ok=True)
        (self.root / ".dfs" / "artefacts" / name).write_bytes(b"png")
        (self.root / ".dfs" / "items" / "W1.md").write_text(
            TASK.replace("## Goal\n", "## Goal\n\nSee ![x](.dfs/artefacts/%s)\n" % name, 1))
        rc, meta, out = self.run_chain("work,confirm,rok")
        self.assertEqual((rc, meta.get("stop")), (0, "done"), out)
        self.assertIn("1 attachment(s) of W1 moved into .dfs/worktrees/W1: " + name, out)
        self.assertEqual(self.git("ls-files", ".dfs/artefacts/" + name), ".dfs/artefacts/" + name)
        self.assertEqual(self.git("status", "--porcelain", ".dfs/artefacts/" + name), "")
        self.assertFalse(self.wt.exists())

    def test_an_attachment_the_main_checkout_tracks_is_not_moved_into_a_worktree_that_exists(self):
        name = "0f1e2d3c-4b5a-4968-8776-655443322222.html"
        self.git("worktree", "add", "-q", "-b", "dfs/W1", str(self.wt))
        (self.wt / "own.txt").write_text("own\n")
        self.git("add", "own.txt", cwd=self.wt)
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "own work", cwd=self.wt)
        (self.root / ".dfs" / "artefacts").mkdir(exist_ok=True)   # another task's page, merged since the cut
        (self.root / ".dfs" / "artefacts" / name).write_text("<p>page</p>")
        self.git("add", ".dfs/artefacts/" + name)
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "page", ".dfs/artefacts/" + name)
        task = self.wt / ".dfs" / "items" / "W1.md"
        task.write_text(task.read_text().replace("## Goal\n", "## Goal\n\nSee .dfs/artefacts/%s\n" % name, 1))
        self.enter()
        self.assertTrue((self.root / ".dfs" / "artefacts" / name).is_file())
        self.assertEqual(self.git("status", "--porcelain", ".dfs/artefacts/" + name), "")
        self.assertFalse((self.wt / ".dfs" / "artefacts" / name).exists())

    def test_an_untracked_task_file_the_worktree_has_is_left_in_both(self):
        self.untrack_task()
        self.enter()   # the fresh cut moves W1.md into the worktree, untracked there
        mine = self.root / ".dfs" / "items" / "W1.md"
        mine.write_text(TASK.replace("The only thing.", "Written again here."))
        r = self.enter()
        self.assertNotIn("new path(s)", r.stderr)
        self.assertIn("Written again here.", mine.read_text())
        self.assertIn("The only thing.", (self.wt / ".dfs" / "items" / "W1.md").read_text())

    def test_an_untracked_task_file_the_worktree_s_branch_tracks_is_not_moved_back_in(self):
        self.untrack_task()
        self.enter()   # the fresh cut moves W1.md into the worktree, untracked there
        self.git("add", ".dfs/items/W1.md", cwd=self.wt)
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "W1 on its branch", cwd=self.wt)
        (self.wt / ".dfs" / "items" / "W1.md").unlink()   # gone from the directory, tracked on the branch
        mine = self.root / ".dfs" / "items" / "W1.md"
        mine.write_text(TASK)
        r = self.enter()
        self.assertNotIn("new path(s)", r.stderr)
        self.assertTrue(mine.exists())
        self.assertFalse((self.wt / ".dfs" / "items" / "W1.md").exists())

    def chain_from_copy(self, script, code):
        """Run the chain from a copy of the scripts whose `script` starts with `code`.
        Returns (rc, meta, output)."""
        copy = self.aside / "scripts-copy"
        # TMPDIR may sit inside the checkout (a sandbox with no other executable directory), and
        # the copy is made inside TMPDIR: leave TMPDIR out, or it copies itself without end
        tmp = Path(tempfile.gettempdir()).resolve()
        names = shutil.ignore_patterns("__pycache__", ".git", ".dfs")
        skip = lambda d, ns: list(names(d, ns)) + [n for n in ns if (Path(d) / n).resolve() == tmp]
        shutil.copytree(HERE.parent, copy, ignore=skip)
        path = copy / "scripts" / script
        lines = path.read_text().split("\n")
        lines.insert(1, code)
        path.write_text("\n".join(lines))
        e = dict(os.environ, CLAUDE_CMD="bash %s" % self.stub, RECIPE="work", COUNT_FILE=str(self.count),
                 KINDS_FILE=str(self.kinds), TREE_PY=str(HERE / "tree.py"), HOME=str(self.aside))
        e.pop("RUNDIR", None)
        p = subprocess.run(["bash", str(copy / "scripts" / "run.sh"), "W1", "1"], cwd=self.root, env=e,
                           capture_output=True, text=True, timeout=300)
        metas = sorted((self.root / ".dfs" / "runs").glob("*/meta.json"), key=lambda f: f.stat().st_mtime)
        return p.returncode, json.loads(metas[-1].read_text()) if metas else {}, p.stdout + p.stderr

    def chain_with_briefing(self, mode):
        """Run the chain from a copy of the scripts whose `state.py --brief` first prints a
        notice, then (mode "fail") fails."""
        return self.chain_from_copy("state.py", "import sys as _s\nif '--brief' in _s.argv:\n"
                                    "    print('dfs_tree: a notice', file=_s.stderr)\n"
                                    "    if %r == 'fail':\n        print('dfs_state: boom', file=_s.stderr); _s.exit(1)" % mode)

    def test_an_enter_that_fails_is_recorded_as_the_stop_with_its_cause(self):
        rc, meta, out = self.chain_from_copy("branch.py", "import sys as _s\nif _s.argv[1:2] == ['enter']:\n"
                                             "    print('dfs_branch: no room for a worktree', file=_s.stderr); _s.exit(1)")
        self.assertEqual((rc, meta.get("stop")), (2, "brief"), out)
        self.assertEqual(meta.get("cause"), "branch.py enter failed: dfs_branch: no room for a worktree")
        self.assertIn("no room for a worktree", out)
        self.assertEqual(meta.get("rc"), "2")

    def test_a_briefing_that_fails_is_recorded_with_its_cause_and_its_notice_is_shown(self):
        rc, meta, out = self.chain_with_briefing("fail")
        self.assertEqual((rc, meta.get("stop")), (2, "brief"), out)
        self.assertEqual(meta.get("cause"), "state.py --brief failed: dfs_state: boom")
        self.assertIn("dfs_tree: a notice", out)

    def test_a_briefing_longer_than_one_argument_may_be_still_reaches_the_session_on_stdin(self):
        """Linux refuses a single argument over 131072 bytes, so a long task's briefing is stdin (W255)."""
        rc, meta, out = self.chain_from_copy("state.py", "import sys as _s\nif '--brief' in _s.argv:\n"
                                             "    print('x' * 300000)")
        self.assertEqual(rc, 0, out)
        self.assertGreater(int((self.aside / "kinds.promptsize").read_text()), 300000)
        self.assertNotIn("x" * 1000, (self.aside / "kinds.argv").read_text())
        self.assertIn("-p", (self.aside / "kinds.argv").read_text().split())

    def test_a_notice_the_briefing_prints_on_success_is_shown(self):
        rc, meta, out = self.chain_with_briefing("ok")
        self.assertEqual(rc, 0, out)
        self.assertIn("dfs_tree: a notice", out)

    def test_a_worktree_without_the_task_file_names_the_ignore_rule_that_hides_it(self):
        self.ignore_roadmap(".dfs/items/\n")
        self.enter()
        empty = self.aside / "empty-items"
        empty.mkdir()
        link = self.wt / ".dfs" / "items"
        link.unlink()
        link.symlink_to(empty)   # a link `enter` leaves alone, to a directory without the task file
        rc, meta, out = self.run_chain("work", cap=1)
        self.assertEqual((rc, meta.get("stop")), (2, "brief"), out)
        self.assertIn("and the ignore rule .gitignore:1:.dfs/items/ hides it", meta.get("cause", ""))

    def test_a_task_file_missing_in_its_worktree_is_not_shown_as_an_empty_tree(self):
        self.enter()
        old = dfs_tree.dfs_paths.work_root
        dfs_tree.dfs_paths.work_root = lambda: self.root
        try:
            self.assertEqual(dfs_tree.status_of(dfs_tree.load("W1"))[1], "current node W1.1 · the step")
            (self.wt / ".dfs" / "items" / "W1.md").unlink()
            why = dfs_tree.status_of(dfs_tree.load("W1"))[1]
        finally:
            dfs_tree.dfs_paths.work_root = old
        self.assertIn("its task file is missing in its worktree .dfs/worktrees/W1", why)

    def test_the_task_s_uncommitted_edits_move_to_the_branch_and_main_gets_them_back(self):
        item = self.root / ".dfs" / "items" / "W1.md"
        item.write_text(TASK + "- 2026-01-01T00:00:00Z · note\n")
        (self.root / ".dfs" / "items" / "W1").mkdir()
        (self.root / ".dfs" / "items" / "W1" / "fix.md").write_text("a part\n")
        r = self.enter()
        self.assertEqual(Path(r.stdout.strip()).resolve(), self.wt.resolve())
        self.assertIn("2 uncommitted path(s) of W1 moved", r.stderr)
        self.assertEqual(item.read_text(), TASK)
        self.assertFalse((self.root / ".dfs" / "items" / "W1" / "fix.md").exists())
        self.assertIn("2026-01-01T00:00:00Z · note", (self.wt / ".dfs" / "items" / "W1.md").read_text())
        self.assertEqual((self.wt / ".dfs" / "items" / "W1" / "fix.md").read_text(), "a part\n")
        self.assertEqual(self.git("status", "--porcelain", "--", ".dfs/items"), "")

    def test_an_attachment_named_in_a_task_before_its_first_run_goes_to_the_worktree_and_merges(self):
        name = "0f1e2d3c-4b5a-4968-8776-655443322111.png"
        other = "0f1e2d3c-4b5a-4968-8776-655443322112.png"
        (self.root / ".dfs" / "artefacts").mkdir()
        (self.root / ".dfs" / "artefacts" / name).write_bytes(b"png")
        (self.root / ".dfs" / "artefacts" / other).write_bytes(b"png")
        (self.root / ".dfs" / "items" / "W1.md").write_text(
            TASK.replace("## Goal\n", "## Goal\n\nSee ![x](.dfs/artefacts/%s)\n" % name, 1))
        self.assertIn(name, (self.root / ".dfs" / "items" / "W1.md").read_text())
        self.enter()
        self.assertFalse((self.root / ".dfs" / "artefacts" / name).exists())
        self.assertEqual((self.wt / ".dfs" / "artefacts" / name).read_bytes(), b"png")
        self.assertTrue((self.root / ".dfs" / "artefacts" / other).exists())   # not named: stays
        old = dfs_tree.dfs_paths.work_root
        dfs_tree.dfs_paths.work_root = lambda: self.wt
        try:
            text = "\n".join(f.read_text() for f in dfs_tree.part_files("W1"))
            self.assertEqual(dfs_tree.untracked_artefacts(text), [name])
        finally:
            dfs_tree.dfs_paths.work_root = old

    def test_a_chain_merges_a_task_whose_goal_names_an_attachment_added_before_it_ran(self):
        name = "0f1e2d3c-4b5a-4968-8776-655443322111.png"
        (self.root / ".dfs" / "artefacts").mkdir()
        (self.root / ".dfs" / "artefacts" / name).write_bytes(b"png")
        (self.root / ".dfs" / "items" / "W1.md").write_text(
            TASK.replace("## Goal\n", "## Goal\n\nSee ![x](.dfs/artefacts/%s)\n" % name, 1))
        rc, meta, out = self.run_chain("work,confirm,rok")
        self.assertEqual((rc, meta.get("stop")), (0, "done"), out)
        self.assertEqual(self.git("ls-files", ".dfs/artefacts/" + name), ".dfs/artefacts/" + name)
        self.assertFalse(self.wt.exists())

    def test_a_branch_the_chain_did_not_cut_is_reused_and_main_s_edits_left_alone(self):
        self.git("branch", "dfs/W1")
        item = self.root / ".dfs" / "items" / "W1.md"
        item.write_text(TASK + "- 2026-01-01T00:00:00Z · note\n")
        r = self.enter()
        self.assertIn("existed", r.stderr)
        self.assertIn("· note", item.read_text())

    def test_a_branch_cut_before_the_task_file_was_committed_is_moved_up_to_main(self):
        self.git("branch", "dfs/W1")
        (self.root / ".dfs" / "items" / "W9.md").write_text(TASK.replace("W1", "W9"))
        self.git("add", ".dfs")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "later task")
        r = self.enter()
        self.assertIn("moved up", r.stderr)
        self.assertTrue((self.wt / ".dfs" / "items" / "W9.md").is_file())
        r = self.enter()   # reused worktree, nothing to move
        self.assertNotIn("moved up", r.stderr)

    def test_a_branch_with_commits_of_its_own_is_not_moved(self):
        self.enter()
        (self.wt / "mine.txt").write_text("x\n")
        self.git("add", "mine.txt", cwd=self.wt)
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "mine", cwd=self.wt)
        sha = self.git("rev-parse", "dfs/W1")
        (self.root / "other.txt").write_text("y\n")
        self.git("add", "other.txt")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "main moves")
        self.enter()
        self.assertEqual(self.git("rev-parse", "dfs/W1"), sha)

    def test_an_older_roadmap_that_does_not_ignore_worktrees_does_not_show_them_as_new(self):
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.enter()
        self.assertEqual(self.git("status", "--porcelain"), "")

    def ignore_roadmap(self, rules=".dfs/\n"):
        """Make the repo's roadmap gitignored whole, as a project that keeps its planning out
        of git does: no task file is in any commit."""
        (self.root / ".gitignore").write_text(rules)
        self.git("rm", "-r", "-q", "--cached", "--ignore-unmatch", ".dfs")
        self.git("add", ".gitignore")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "ignore .dfs")

    def test_a_gitignored_roadmap_is_worked_in_a_worktree_that_shares_its_planning_files(self):
        for rules in (".dfs/\n", ".dfs/items/\n.dfs/runs/\n"):
            with self.subTest(rules=rules):
                self.ignore_roadmap(rules)
                r = self.enter()
                self.assertEqual((r.stdout.strip(), self.wt.is_dir()), (str(self.wt), True), r.stderr)
                link = self.wt / ".dfs" / "items"
                self.assertTrue(link.is_symlink())
                self.assertEqual(link.resolve(), (self.root / ".dfs" / "items").resolve())
                self.assertEqual(self.git("status", "--porcelain", cwd=self.wt), "")
                old = dfs_tree.dfs_paths.work_root
                dfs_tree.dfs_paths.work_root = lambda: self.wt
                try:
                    self.assertTrue(dfs_tree.dfs_paths.ignored())
                finally:
                    dfs_tree.dfs_paths.work_root = old
                subprocess.run(["git", "worktree", "remove", "--force", str(self.wt)], cwd=self.root,
                               check=True, capture_output=True)
                self.git("branch", "-D", "dfs/W1")
                self.assertTrue((self.root / ".dfs" / "items" / "W1.md").is_file())   # the links, not the files, went

    def test_a_roadmap_hidden_by_a_blanket_rule_with_some_files_force_added_shares_them_all(self):
        # `.*` hides `.dfs`, and W1.md and order.md were force-added once: the branch carries
        # only those, so the worktree must take the rest, and the current order, from here
        (self.root / ".dfs" / "order.md").write_text("- W1\n")
        (self.root / ".gitignore").write_text(".*\n!.gitignore\n")
        self.git("add", "-f", ".gitignore", ".dfs/order.md")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "ignore dot files")
        (self.root / ".dfs" / "items" / "W2.md").write_text(TASK.replace("W1", "W2"))
        (self.root / ".dfs" / "order.md").write_text("- W1\n- W2\n")
        r = subprocess.run([sys.executable, str(HERE / "branch.py"), "enter", "W2"],
                           cwd=self.root, capture_output=True, text=True)
        wt = self.root / ".dfs" / "worktrees" / "W2"
        self.assertEqual(r.stdout.strip(), str(wt), r.stderr)
        self.assertEqual((wt / ".dfs" / "items" / "W2.md").read_text(), TASK.replace("W1", "W2"))
        self.assertEqual((wt / ".dfs" / "order.md").read_text(), "- W1\n- W2\n")
        self.assertEqual(self.git("status", "--porcelain", cwd=wt), "")
        # the author commits a force-tracked planning file while the item is worked: the
        # rebase at the merge must not stop on the paths the worktree shares
        (self.root / ".dfs" / "items" / "W1.md").write_text(TASK + "\nedited\n")
        self.git("add", "-f", ".dfs/items/W1.md")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "the author's edit")
        (wt / "app.txt").write_text("worked\n")
        self.git("add", "app.txt", cwd=wt)
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "W2.1: the step", cwd=wt)
        r = subprocess.run([sys.executable, str(HERE / "branch.py"), "merge", "W2"], cwd=self.root,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(wt.exists())
        self.assertEqual((self.root / "app.txt").read_text(), "worked\n")
        self.assertTrue((self.root / ".dfs" / "items" / "W2.md").is_file())
        self.assertEqual((self.root / ".dfs" / "order.md").read_text(), "- W1\n- W2\n")
        self.assertIn("edited", (self.root / ".dfs" / "items" / "W1.md").read_text())
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=no"), "M .dfs/order.md")

    def test_entering_a_task_whose_force_tracked_file_has_uncommitted_edits_keeps_the_edits(self):
        # the blanket rule links `items` into the worktree, so the task's own edited file is
        # reached through the link: carrying it over would copy a file onto itself
        (self.root / ".gitignore").write_text(".*\n!.gitignore\n")
        self.git("add", "-f", ".gitignore", ".dfs/items/W1.md")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "ignore dot files")
        task = self.root / ".dfs" / "items" / "W1.md"
        task.write_text(TASK + "\nanswered\n")
        r = subprocess.run([sys.executable, str(HERE / "branch.py"), "enter", "W1"],
                           cwd=self.root, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), str(self.wt))
        self.assertEqual((self.wt / ".dfs" / "items" / "W1.md").read_text(), TASK + "\nanswered\n")
        self.assertEqual(task.read_text(), TASK + "\nanswered\n")

    def _blanket_rule_with_w1_tracked(self):
        (self.root / ".gitignore").write_text(".*\n!.gitignore\n")
        self.git("add", "-f", ".gitignore", ".dfs/items/W1.md")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "ignore dot files")

    def test_the_catch_up_to_main_keeps_the_items_link_when_main_force_commits_a_new_task_file(self):
        # the fast-forward would swap the link for a real `items` holding only the committed file
        self._blanket_rule_with_w1_tracked()
        task = self.root / ".dfs" / "items" / "W2.md"
        task.write_text(TASK.replace("W1", "W2"))
        def enter():
            return subprocess.run([sys.executable, str(HERE / "branch.py"), "enter", "W2"],
                                  cwd=self.root, capture_output=True, text=True, check=True)
        enter()
        wt = self.root / ".dfs" / "worktrees" / "W2"
        with task.open("a") as f:
            f.write("seen by the branch\n")
        self.git("add", "-f", ".dfs/items/W2.md")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "W2 committed")
        with task.open("a") as f:
            f.write("edited since\n")
        r = enter()
        self.assertTrue((wt / ".dfs" / "items").is_symlink(), r.stderr)
        self.assertEqual((wt / ".dfs" / "items" / "W2.md").read_text(), task.read_text())
        self.assertIn("edited since", (wt / ".dfs" / "items" / "W2.md").read_text())
        self.assertTrue((wt / ".dfs" / "items" / "W1.md").is_file())
        self.assertEqual(self.git("rev-parse", "dfs/W2"), self.git("rev-parse", "HEAD"))
        self.assertEqual(self.git("status", "--porcelain", cwd=wt), "")

    def test_the_catch_up_to_main_moves_a_branch_when_main_changed_an_already_hidden_file(self):
        self._blanket_rule_with_w1_tracked()
        self.enter()
        self.assertTrue((self.wt / ".dfs" / "items").is_symlink())
        w1 = self.root / ".dfs" / "items" / "W1.md"
        w1.write_text(TASK + "\nmain's change\n")
        self.git("add", "-f", ".dfs/items/W1.md")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "main changes W1")
        w1.write_text(TASK + "\nmain's change\nand a live edit\n")
        r = self.enter()
        self.assertEqual(self.git("rev-parse", "dfs/W1"), self.git("rev-parse", "HEAD"), r.stderr)
        self.assertTrue((self.wt / ".dfs" / "items").is_symlink())
        self.assertIn("a live edit", (self.wt / ".dfs" / "items" / "W1.md").read_text())

    def test_a_reused_worktree_that_worked_a_force_tracked_task_file_for_real_keeps_the_branchs_version(self):
        # begun before the entry was shared: the worktree holds a real tracked W1.md and the
        # branch committed a step in it, so the main checkout's copy is the stale one
        (self.root / ".gitignore").write_text(".*\n!.gitignore\n")
        self.git("add", "-f", ".gitignore", ".dfs/items/W1.md")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "ignore dot files")
        self.git("worktree", "add", "-q", "-b", "dfs/W1", str(self.wt), "HEAD")
        mine = self.wt / ".dfs" / "items" / "W1.md"
        mine.write_text(TASK + "\nconfirmed in the branch\n")
        self.git("add", "-f", ".dfs/items/W1.md", cwd=self.wt)
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "W1.1: the step", cwd=self.wt)
        mine.write_text(TASK + "\nconfirmed in the branch\nand edited since\n")
        r = self.enter()
        self.assertEqual(mine.read_text(), TASK + "\nconfirmed in the branch\nand edited since\n")
        self.assertEqual((self.root / ".dfs" / "items" / "W1.md").read_text(), mine.read_text())
        self.assertTrue((self.wt / ".dfs" / "items").is_symlink())
        self.assertNotIn("from-worktree", "".join(p.name for p in (self.root / ".dfs" / "items").iterdir()))
        # the merge meets the branch's commit of the file the shared copy now holds
        r = self.merge_by_hand()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(self.wt.exists())
        self.assertIn("and edited since", (self.root / ".dfs" / "items" / "W1.md").read_text())

    def test_a_reused_worktree_and_the_main_checkout_that_both_changed_a_force_tracked_file_are_left_unshared(self):
        (self.root / ".gitignore").write_text(".*\n!.gitignore\n")
        self.git("add", "-f", ".gitignore", ".dfs/items/W1.md")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "ignore dot files")
        self.git("worktree", "add", "-q", "-b", "dfs/W1", str(self.wt), "HEAD")
        mine = self.wt / ".dfs" / "items" / "W1.md"
        mine.write_text(TASK + "\nin the branch\n")
        self.git("add", "-f", ".dfs/items/W1.md", cwd=self.wt)
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "W1.1: the step", cwd=self.wt)
        (self.root / ".dfs" / "items" / "W1.md").write_text(TASK + "\nhere\n")
        r = self.enter()
        self.assertIn("changed both", r.stderr)
        self.assertEqual(mine.read_text(), TASK + "\nin the branch\n")
        self.assertEqual((self.root / ".dfs" / "items" / "W1.md").read_text(), TASK + "\nhere\n")
        self.assertFalse((self.wt / ".dfs" / "items").is_symlink())

    def force_tracked_worktree_with_a_branch_commit(self, base):
        """The pre-sharing state: a blanket rule, W1.md force-tracked with the text `base`, and a
        worktree that committed `base + "in the branch"` to it for real."""
        (self.root / ".dfs" / "items" / "W1.md").write_bytes(base)
        (self.root / ".gitignore").write_text(".*\n!.gitignore\n")
        self.git("add", "-f", ".gitignore", ".dfs/items/W1.md")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "ignore dot files")
        self.git("worktree", "add", "-q", "-b", "dfs/W1", str(self.wt), "HEAD")
        (self.wt / ".dfs" / "items" / "W1.md").write_bytes(base + b"in the branch\n")
        self.git("add", "-f", ".dfs/items/W1.md", cwd=self.wt)
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "W1.1: the step", cwd=self.wt)

    def test_the_rebase_at_the_merge_does_not_call_the_shared_copy_a_clash_when_main_has_moved(self):
        self.force_tracked_worktree_with_a_branch_commit(TASK.encode())
        self.enter()
        with (self.root / ".dfs" / "items" / "W1.md").open("a") as f:
            f.write("and edited since\n")   # through the link
        (self.root / "other.txt").write_text("main's own file\n")
        self.git("add", "other.txt")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "main moves")
        r = self.merge_by_hand()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("changed both", r.stderr)
        self.assertFalse(self.wt.exists())
        self.assertIn("and edited since", (self.root / ".dfs" / "items" / "W1.md").read_text())

    def test_a_refused_merge_keeps_the_raise_it_writes_into_the_set_aside_task_file(self):
        # the shared task file is set aside around the merge and written back after it: the
        # raise for the refused merge is written into it, so it must be put back first
        self.force_tracked_worktree_with_a_branch_commit(TASK.encode())
        (self.wt / "app.txt").write_text("worked\n")
        self.git("add", "app.txt", cwd=self.wt)
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "W1.2: app", cwd=self.wt)
        self.enter()
        task = self.root / ".dfs" / "items" / "W1.md"
        with task.open("a") as f:
            f.write("- 2026-10-19T09:00:00Z · session · work · edited since\n")   # through the link
        (self.root / "app.txt").write_text("the author's edit\n")
        r = self.merge_by_hand()
        self.assertEqual(r.returncode, 4, r.stderr)
        self.assertIn("a raise names the stash", r.stderr + r.stdout)
        text = task.read_text()
        log = (task.parent / "W1.log.md").read_text()
        self.assertIn("edited since", text)
        self.assertIn("raise", log)
        self.assertIn("app.txt", log)

    def test_an_interrupted_merge_puts_back_the_shared_task_file_edit_it_set_aside(self):
        # Stop chain's SIGINT reaches `branch.py merge` while git merges: the edit made through
        # the link has no other copy, so it must be back in the checkout when the interrupt leaves
        import branch as dfs_branch
        self.force_tracked_worktree_with_a_branch_commit(TASK.encode())
        self.enter()
        task = self.root / ".dfs" / "items" / "W1.md"
        with task.open("a") as f:
            f.write("- 2026-10-19T09:00:00Z · session · work · edited since\n")   # through the link
        real = dfs_branch._git

        def interrupted(*args, **kw):
            if "--no-ff" in args:
                raise KeyboardInterrupt
            return real(*args, **kw)

        here = os.getcwd()
        os.chdir(self.root)
        try:
            with mock.patch.object(dfs_branch, "_git", interrupted):
                with self.assertRaises(KeyboardInterrupt):
                    dfs_branch.merge("W1")
        finally:
            os.chdir(here)
        self.assertIn("edited since", task.read_text())

    def test_an_interrupt_during_the_reset_of_a_set_aside_edit_puts_it_back(self):
        # the interrupt lands after `git checkout HEAD -- <path>` reset the file the dict
        # (not yet returned to `merge`) holds the only copy of
        import branch as dfs_branch
        self.force_tracked_worktree_with_a_branch_commit(TASK.encode())
        self.enter()
        task = self.root / ".dfs" / "items" / "W1.md"
        with task.open("a") as f:
            f.write("- 2026-10-19T09:00:00Z · session · work · edited since\n")   # through the link
        real = dfs_branch._git

        def interrupted(*args, **kw):
            r = real(*args, **kw)
            if args[:2] == ("checkout", "HEAD"):
                raise KeyboardInterrupt
            return r

        here = os.getcwd()
        os.chdir(self.root)
        try:
            with mock.patch.object(dfs_branch, "_git", interrupted):
                with self.assertRaises(KeyboardInterrupt):
                    dfs_branch.merge("W1")
        finally:
            os.chdir(here)
        self.assertIn("edited since", task.read_text())

    def test_a_merge_a_hook_refuses_keeps_the_open_node_it_writes_into_the_set_aside_task_file(self):
        # a hook needs an exec-capable directory, so the refusal is driven in-process: git
        # merges without committing, as when `pre-merge-commit` runs, and reports failure
        import branch as dfs_branch
        self.force_tracked_worktree_with_a_branch_commit(TASK.encode())
        self.enter()
        task = self.root / ".dfs" / "items" / "W1.md"
        with task.open("a") as f:
            f.write("- 2026-10-19T09:00:00Z · session · work · edited since\n")   # through the link
        real = dfs_branch._git

        def refused(*args, **kw):
            if "--no-ff" in args:
                r = real(*args[:-1], "--no-commit", args[-1], **kw)
                self.assertEqual(r.returncode, 0, r.stderr)
                return subprocess.CompletedProcess(args, 1, "", "the guard refused the merge\n")
            return real(*args, **kw)

        here = os.getcwd()
        os.chdir(self.root)
        try:
            with mock.patch.object(dfs_branch, "_git", refused):
                self.assertEqual(dfs_branch.merge("W1"), "guard")
        finally:
            os.chdir(here)
        text = task.read_text()
        self.assertIn("edited since", text)
        self.assertIn("Fix what refused the merge of dfs/W1", text)
        self.assertFalse((self.root / ".git" / "MERGE_HEAD").exists())

    def test_a_crlf_task_file_the_main_checkout_never_changed_is_not_taken_for_a_clash(self):
        self.force_tracked_worktree_with_a_branch_commit(TASK.replace("\n", "\r\n").encode())
        r = self.enter()
        self.assertNotIn("changed both", r.stderr)
        self.assertTrue((self.wt / ".dfs" / "items").is_symlink())
        self.assertIn(b"in the branch", (self.root / ".dfs" / "items" / "W1.md").read_bytes())

    def test_a_merge_does_not_write_the_authors_edit_over_the_branchs_change_to_a_tracked_roadmap_file(self):
        # `.dfs` is tracked whole: the worktree's `order.md` is its own, so an edit of the
        # author's here was not made on the branch's version, and the merge is theirs to settle
        (self.root / ".dfs" / "order.md").write_text("- W1\n")
        self.git("add", ".dfs/order.md")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "order")
        self.enter()
        (self.wt / ".dfs" / "order.md").write_text("- W1\n- branch\n")
        self.git("add", ".dfs/order.md", cwd=self.wt)
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "W1.1: order", cwd=self.wt)
        (self.root / ".dfs" / "order.md").write_text("- W1\n- author\n")
        head = self.git("rev-parse", "HEAD")
        r = self.merge_by_hand()
        self.assertEqual(self.git("rev-parse", "HEAD"), head, r.stderr)
        self.assertEqual((self.root / ".dfs" / "order.md").read_text(), "- W1\n- author\n")
        self.assertTrue(self.wt.exists())
        self.assertFalse((self.root / ".git" / "MERGE_HEAD").exists())

    def test_the_edit_set_aside_is_put_back_before_the_raise_for_one_that_stays(self):
        # app.txt is stashed so the merge can go on; `.dfs/order.md` is a roadmap file and is not,
        # so the second merge is refused over it too, and the raise leaves app.txt as it was
        (self.root / ".dfs" / "order.md").write_text("- W1\n")
        self.git("add", ".dfs/order.md")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "order")
        self.enter()
        (self.wt / ".dfs" / "order.md").write_text("- W1\n- branch\n")
        (self.wt / "app.txt").write_text("worked\n")
        self.git("add", ".dfs/order.md", "app.txt", cwd=self.wt)
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "W1.1: both", cwd=self.wt)
        (self.root / ".dfs" / "order.md").write_text("- W1\n- author\n")
        (self.root / "app.txt").write_text("the author's edit\n")
        head = self.git("rev-parse", "HEAD")
        r = self.merge_by_hand()
        self.assertEqual(r.returncode, 4, r.stderr)
        self.assertIn("raised for the author", r.stderr)
        self.assertEqual(self.git("rev-parse", "HEAD"), head, r.stderr)
        self.assertEqual((self.root / "app.txt").read_text(), "the author's edit\n")
        self.assertEqual((self.root / ".dfs" / "order.md").read_text(), "- W1\n- author\n")
        self.assertEqual(self.git("stash", "list"), "")
        self.assertTrue(self.wt.exists())

    def test_a_merge_does_not_write_a_clashing_edit_over_the_branchs_committed_force_tracked_file(self):
        (self.root / ".gitignore").write_text(".*\n!.gitignore\n")
        self.git("add", "-f", ".gitignore", ".dfs/items/W1.md")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "ignore dot files")
        self.git("worktree", "add", "-q", "-b", "dfs/W1", str(self.wt), "HEAD")
        mine = self.wt / ".dfs" / "items" / "W1.md"
        mine.write_text(TASK + "\nin the branch\n")
        self.git("add", "-f", ".dfs/items/W1.md", cwd=self.wt)
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "W1.1: the step", cwd=self.wt)
        (self.root / ".dfs" / "items" / "W1.md").write_text(TASK + "\nhere\n")
        self.enter()   # both changed it: left unshared
        r = self.merge_by_hand()
        self.assertEqual((self.root / ".dfs" / "items" / "W1.md").read_text(), TASK + "\nhere\n", r.stderr)
        self.assertEqual(self.git("show", "dfs/W1:.dfs/items/W1.md"), (TASK + "\nin the branch\n").strip())
        self.assertTrue(self.wt.exists())

    def merge_by_hand(self):
        return subprocess.run([sys.executable, str(HERE / "branch.py"), "merge", "W1"], cwd=self.root,
                              capture_output=True, text=True)

    def commit_in_worktree(self):
        (self.wt / "app.txt").write_text("worked\n")
        self.git("add", "app.txt", cwd=self.wt)
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "W1.1: the step", cwd=self.wt)

    def test_the_first_archive_and_page_written_in_a_gitignored_worktree_survive_the_merge(self):
        # no `.dfs/archive` or `.dfs/artefacts` exists yet when the worktree is cut
        self.ignore_roadmap()
        self.assertFalse((self.root / ".dfs" / "archive").exists())
        self.enter()
        for name in ("items", "archive", "artefacts"):
            self.assertTrue((self.wt / ".dfs" / name).is_symlink(), name)
        (self.wt / ".dfs" / "archive" / "items").mkdir()
        (self.wt / ".dfs" / "archive" / "items" / "W1.md").write_text("**W1.1 Approach**: shelved\n")
        (self.wt / ".dfs" / "artefacts" / "page.html").write_text("<p>page</p>")
        self.commit_in_worktree()
        r = self.merge_by_hand()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("merged into", r.stderr)
        self.assertFalse(self.wt.exists())
        self.assertIn("shelved", (self.root / ".dfs" / "archive" / "items" / "W1.md").read_text())
        self.assertEqual((self.root / ".dfs" / "artefacts" / "page.html").read_text(), "<p>page</p>")

    def test_a_shelved_archive_is_committed_when_only_the_items_directory_is_ignored(self):
        # `.dfs/items/` ignored, `.dfs/archive` tracked: the task file is shared, the archive is the branch's
        self.ignore_roadmap(".dfs/items/\n.dfs/runs/\n")
        self.enter()
        self.assertTrue((self.wt / ".dfs" / "items").is_symlink())
        self.assertFalse((self.wt / ".dfs" / "archive").is_symlink())
        (self.wt / ".dfs" / "archive" / "items").mkdir(parents=True)
        (self.wt / ".dfs" / "archive" / "items" / "W1.md").write_text("**W1.1 Approach**: shelved\n")
        self.commit_in_worktree()
        r = self.merge_by_hand()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("merged into", r.stderr)
        self.assertFalse(self.wt.exists())
        self.assertEqual(self.git("ls-files", ".dfs/archive/items/W1.md"), ".dfs/archive/items/W1.md")
        self.assertIn("shelved", (self.root / ".dfs" / "archive" / "items" / "W1.md").read_text())
        self.assertNotIn("archive", self.git("status", "--porcelain"))

    def test_ignored_planning_files_a_gitignored_worktree_holds_for_real_come_back_before_it_goes(self):
        self.ignore_roadmap()
        self.enter()
        # an entry nothing linked, made in the worktree after it was cut, and a real
        # directory left by a worktree cut before `share_ignored_state` made the shared ones
        (self.wt / ".dfs" / "notes").mkdir()
        (self.wt / ".dfs" / "notes" / "n.md").write_text("a note\n")
        (self.wt / ".dfs" / "archive").unlink(missing_ok=True)
        (self.wt / ".dfs" / "archive" / "items").mkdir(parents=True)
        (self.wt / ".dfs" / "archive" / "items" / "W1.md").write_text("shelved\n")
        self.enter()
        self.assertTrue((self.wt / ".dfs" / "archive").is_symlink())
        self.assertEqual((self.root / ".dfs" / "archive" / "items" / "W1.md").read_text(), "shelved\n")
        self.commit_in_worktree()
        r = self.merge_by_hand()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("merged into", r.stderr)
        self.assertEqual((self.root / ".dfs" / "notes" / "n.md").read_text(), "a note\n")

    def test_an_ignored_file_at_the_top_of_a_gitignored_worktree_comes_back_and_a_clash_is_named(self):
        self.ignore_roadmap()
        (self.root / ".dfs" / "archive" / "items").mkdir(parents=True)
        (self.root / ".dfs" / "archive" / "items" / "W1.md").write_text("main's\n")
        self.enter()
        (self.wt / ".dfs" / "memo.txt").write_text("a memo\n")
        (self.wt / ".dfs" / "archive").unlink()
        (self.wt / ".dfs" / "archive" / "items").mkdir(parents=True)
        (self.wt / ".dfs" / "archive" / "items" / "W1.md").write_text("worktree's\n")
        self.commit_in_worktree()
        r = self.merge_by_hand()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.root / ".dfs" / "memo.txt").read_text(), "a memo\n")
        self.assertEqual((self.root / ".dfs" / "archive" / "items" / "W1.md").read_text(), "main's\n")
        self.assertEqual((self.root / ".dfs" / "archive" / "items" / "W1.md.from-worktree").read_text(),
                         "worktree's\n")
        self.assertIn("W1.md.from-worktree", r.stderr)

    def test_a_chain_on_a_gitignored_roadmap_works_in_the_worktree_and_merges_the_code(self):
        self.ignore_roadmap()
        rc, meta, out = self.run_chain("work,fix,confirm,rok")
        self.assertEqual((rc, meta.get("stop")), (0, "done"), out)
        self.assertEqual(Path((self.kinds.parent / "kinds.cwd").read_text().strip()), self.wt.resolve())
        self.assertFalse(self.wt.exists())
        self.assertEqual(self.git("branch", "--list", "dfs/*"), "")
        self.assertIn("W1: merge the item's branch dfs/W1", self.git("log", "--format=%s", "-3"))
        self.assertIn("fixed", (self.root / "app.txt").read_text())
        text = (self.root / ".dfs" / "items" / "W1.md").read_text()
        self.assertIn("Status: confirmed", text)
        self.assertIn("· review · ok", (self.root / ".dfs" / "items" / "W1.log.md").read_text())
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_a_chain_on_another_branch_stays_where_it_is(self):
        self.git("switch", "-q", "-c", "alt")
        rc, meta, out = self.run_chain("work", cap=1)
        self.assertNotIn("is worked on branch", out)
        self.assertFalse(self.wt.exists())
        self.assertIn("look 1", (self.root / ".dfs" / "items" / "W1.md").read_text())

    def test_a_draft_run_by_hand_is_worked_to_done_like_any_open_task(self):
        # `run.sh W1` is the author taking the draft: the runner has no draft stop.
        subprocess.run([sys.executable, str(HERE / "tree.py"), "log", "W1", "draft"],
                       cwd=self.root, check=True, capture_output=True, stdin=subprocess.DEVNULL)
        self.assertTrue(dfs_tree.is_draft(self.tree()))
        rc, meta, out = self.run_chain("work,confirm,rok")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.kinds_run(), ["work", "work", "review"])
        self.assertEqual(dfs_tree.status_of(self.tree())[0], "done")

    def models_run(self):
        f = Path(str(self.kinds) + ".models")
        return [l.strip() for l in f.read_text().splitlines()]

    def test_opus_plans_and_sonnet_implements(self):
        # W1 has a node, so its work sessions implement; the critic judges the tree.
        self.run_chain("work,ok,work", cap=3, DFS_CRITIC_EVERY="1")
        self.assertEqual(self.models_run(), ["work sonnet", "critic opus", "work sonnet"])

    def test_the_work_session_that_opens_an_empty_tree_plans_on_opus(self):
        item = self.root / ".dfs" / "items" / "W1.md"
        item.write_text(TASK.split("### W1.1")[0] + "## Log\n")
        subprocess.run("git add -A && git -c user.name=t -c user.email=t@t commit -qm empty",
                       shell=True, cwd=self.root, check=True)
        self.run_chain("nothing", cap=1)
        self.assertEqual(self.models_run(), ["work opus"])

    def test_the_chain_records_the_model_of_the_session_it_is_in(self):
        # The web page's work box reads kind and model from meta.json.
        rc, meta, out = self.run_chain("work", cap=1)
        self.assertEqual((meta.get("kind"), meta.get("model")), ("work", "sonnet"), out)
        rc, meta, out = self.run_chain("work", cap=1, IMPLEMENT_MODEL="")
        self.assertEqual((meta.get("kind"), meta.get("model")), ("work", "claude default"), out)

    def test_the_review_plans_on_opus_and_the_models_can_be_set_or_dropped(self):
        self.run_chain("work,confirm,rok", PLAN_MODEL="fable", IMPLEMENT_MODEL="")
        self.assertEqual(self.models_run(), ["work", "work", "review fable"])

    def test_a_session_that_moved_nothing_stops_the_chain(self):
        rc, meta, out = self.run_chain("work,nothing,work")
        self.assertEqual((rc, meta.get("stop")), (1, "idle"), out)
        self.assertEqual(self.log("end")[-1]["args"][:2], ["work", "idle"])

    def test_uncommitted_code_counts_as_moving_and_is_the_next_sessions(self):
        # A session that stops mid-node leaves its work in the tree; the next one on
        # the same task is allowed to start over it.
        rc, meta, out = self.run_chain("code", cap=1)
        self.assertEqual((rc, meta.get("stop")), (0, "cap"), out)
        rc, meta, out = self.run_chain("code,confirm,rok", cap=3)
        self.assertEqual((rc, meta.get("stop")), (0, "done"), out)

    def test_a_dirty_tree_that_is_not_this_tasks_is_the_first_sessions_to_clear(self):
        # It used to refuse to start, which stopped the work until the author came.
        self.enter()
        (self.wt / "app.txt").write_text("the author's edit\n")
        rc, meta, out = self.run_chain("stash,confirm,rok")
        self.assertEqual((rc, meta.get("stop")), (0, "done"), out)
        stashes = subprocess.run(["git", "stash", "list"], cwd=self.root,
                                 capture_output=True, text=True).stdout
        self.assertIn("dfs: set aside", stashes)

    def test_foreign_dirt_goes_to_a_work_session_before_a_due_critic(self):
        # A critic may not change code, and after it the dirt would read as W1's. In place,
        # where tasks take turns in the one checkout: off main, no worktree is cut.
        self.git("checkout", "-q", "-b", "elsewhere")
        rc, meta, out = self.run_chain("work", cap=1, DFS_CRITIC_EVERY="1")
        self.assertEqual(meta.get("stop"), "cap", out)
        # The last session anywhere was another task's, so the edit is not W1's. Its
        # ts is written out: W1's are bumped past the clock to stay unique.
        (self.root / ".dfs" / "items" / "W2.md").write_text(
            TASK.replace("W1", "W2") + "\n- 2099-01-01T00:00:00Z · session · work\n")
        (self.root / "app.txt").write_text("W2's half-done edit\n")
        rc, meta, out = self.run_chain("work,stash,ok", cap=2, DFS_CRITIC_EVERY="1")
        self.assertEqual(self.kinds_run(), ["work", "work", "critic"], out)

    def test_another_tasks_later_session_does_not_make_a_worktrees_dirt_foreign(self):
        # Parallel chains each work in a worktree of their own, and with the roadmap
        # gitignored they share `items`, so W2's session is seen from W1's worktree. W1's
        # own capped session left the edit, and it is still W1's.
        self.run_chain("work", cap=1)
        (self.wt / ".dfs" / "items" / "W2.md").write_text(
            TASK.replace("W1", "W2") + "\n- 2099-01-01T00:00:00Z · session · work\n")
        (self.wt / "app.txt").write_text("W1's half-done edit\n")
        rc, meta, out = self.run_chain("work", cap=1)
        self.assertNotIn("are not W1's", out)
        r = subprocess.run([sys.executable, str(HERE / "state.py"), "--foreign-dirt", "W1"],
                           cwd=self.wt, capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "", r.stderr)

    def test_a_worktree_tasks_later_session_does_not_make_an_in_place_tasks_dirt_foreign(self):
        # Off main, a work works W1 in place beside W2, which already has a worktree. W2's
        # sessions are in its worktree, never in this tree, so W1's own capped session
        # left the edit and it is still W1's.
        w2 = self.root / ".dfs" / "items" / "W2.md"
        w2.write_text(TASK.replace("W1", "W2"))
        self.git("add", "-f", ".dfs/items/W2.md")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "W2")
        subprocess.run([sys.executable, str(HERE / "branch.py"), "enter", "W2"],
                       cwd=self.root, capture_output=True, text=True, check=True)
        self.git("checkout", "-q", "-b", "elsewhere")
        w1 = self.root / ".dfs" / "items" / "W1.md"
        w1.write_text(w1.read_text() + "\n- 2000-01-01T00:00:00Z · session · work\n")
        wt2 = self.root / ".dfs" / "worktrees" / "W2" / ".dfs" / "items" / "W2.md"
        wt2.write_text(wt2.read_text() + "\n- 2099-01-01T00:00:00Z · session · work\n")
        (self.root / "app.txt").write_text("W1's half-done edit\n")
        r = subprocess.run([sys.executable, str(HERE / "state.py"), "--foreign-dirt", "W1"],
                           cwd=self.root, capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "", r.stderr)

    def test_dirt_left_by_another_task_is_foreign_even_with_the_item_branch_checked_out_in_place(self):
        # The author has dfs/W1 checked out in the main checkout: that is not W1's own
        # worktree, so an off-main work's other tasks leave dirt there that is not W1's.
        self.git("checkout", "-q", "-b", "dfs/W1")
        w1 = self.root / ".dfs" / "items" / "W1.md"
        w1.write_text(w1.read_text() + "\n- 2000-01-01T00:00:00Z · session · work\n")
        (self.root / ".dfs" / "items" / "W2.md").write_text(
            TASK.replace("W1", "W2") + "\n- 2099-01-01T00:00:00Z · session · work\n")
        (self.root / "app.txt").write_text("W2's half-done edit\n")
        r = subprocess.run([sys.executable, str(HERE / "state.py"), "--foreign-dirt", "W1"],
                           cwd=self.root, capture_output=True, text=True)
        self.assertIn("app.txt", r.stdout, r.stderr)

    def test_the_chain_s_directory_is_not_handed_to_its_agent(self):
        # ⚠️ 2026-09-27: a session working on this tooling ran a test that started its
        # own chain, which inherited RUNDIR and wrote its meta INTO the live chain's
        # directory. The work then read the live chain as ended and started another.
        named = self.aside / "named"
        rc, _, out = self.run_chain("work", cap=1, RUNDIR=str(named))
        self.assertTrue((named / "meta.json").exists(), "the runner ignored RUNDIR:\n" + out)
        self.assertEqual((self.aside / "kinds.rundir").read_text().strip(), "<unset>",
                         "the agent inherited the chain's directory")

    def test_a_claude_work_session_is_started_with_the_inbox_hooks_and_its_run_s_inbox(self):
        named = self.aside / "named"
        rc, _, out = self.run_chain("work", cap=1, RUNDIR=str(named))
        self.assertEqual((self.aside / "kinds.inbox").read_text().strip(), "<unset>", "the agent inherited the inbox, and so would what it runs")
        hooks = json.loads((self.aside / "kinds.settings").read_text())["hooks"]
        box = shlex.quote(str(named.resolve() / "inbox"))
        self.assertEqual(sorted(hooks), ["PostToolUse", "Stop", "UserPromptSubmit"])
        mark = shlex.quote(str(named.resolve() / "stopped"))
        for ev, event in (("PostToolUse", "post"), ("Stop", "stop"), ("UserPromptSubmit", "prompt")):
            self.assertTrue(hooks[ev][0]["hooks"][0]["command"].endswith("inbox.py %s %s %s" % (event, box, mark)), hooks)

    def test_a_claude_session_kept_alive_by_a_child_it_left_running_is_ended_after_its_stop_hook(self):
        """W188: claude does not exit while a background Bash call runs. The Stop hook marks the end of the
        session, and the chain ends what is left once DFS_STOP_GRACE has passed, instead of waiting on it."""
        t0 = time.time()
        rc, meta, out = self.run_chain("hang", cap=1, DFS_STOP_GRACE="2")
        self.assertLess(time.time() - t0, 120, out)     # the child sleeps 300 s
        self.assertIn("ending what the session left running", out)
        self.assertEqual(rc, 0, out)
        child = (self.aside / "kinds.child").read_text().strip()
        self.assertFalse(Path("/proc/%s" % child).exists() and "sleep" in Path("/proc/%s/cmdline" % child).read_text(), "the child is still running")

    def test_the_end_entry_is_dated_by_the_stop_hook_and_says_how_long_the_process_ran_on(self):
        """W188: the log's `end` records when the session finished, not when its process exited."""
        rc, meta, out = self.run_chain("hang", cap=1, DFS_STOP_GRACE="6")
        mark = float(next((self.root / ".dfs" / "runs").glob("*/stopped")).read_text())
        text = "\n".join(p.read_text() for p in self.root.glob(".dfs/**/W1.log.md") if "end" in p.read_text())
        end = re.search(r"^- (\S+) · end · work · ok · peak \S+; the process ran (\d+) s after the session finished$", text, re.M)
        self.assertTrue(end, text)
        # at the mark's time, or a second on when the stub's session entry was made in that same second
        at = calendar.timegm(time.strptime(end.group(1), "%Y-%m-%dT%H:%M:%SZ"))
        self.assertIn(at - int(mark), (0, 1), "the end entry is %s, the Stop hook ran at %s" % (end.group(1), mark))
        self.assertGreaterEqual(int(end.group(2)), 5)

    def test_a_term_to_the_chain_ends_the_session_it_is_waiting_on(self):
        """W188.2: `on_interrupt` kills the backgrounded agent (AGENT_PID) for every agent, and the chain stops with 130."""
        e = dict(os.environ, CLAUDE_CMD="bash %s" % self.stub, RECIPE="sleeper", COUNT_FILE=str(self.count),
                 KINDS_FILE=str(self.kinds), TREE_PY=str(HERE / "tree.py"), HOME=str(self.aside))
        e.pop("RUNDIR", None)
        p = subprocess.Popen([str(RUNNER), "W1", "1"], cwd=self.root, env=e, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(p.kill)
        pidfile, child = Path(str(self.kinds) + ".pid"), Path(str(self.kinds) + ".child")
        end = time.time() + 60
        while not (pidfile.exists() and child.exists()) and time.time() < end:
            time.sleep(0.1)
        agent, leftover = pidfile.read_text().strip(), child.read_text().strip()
        self.addCleanup(lambda: subprocess.run(["kill", leftover], capture_output=True))
        p.terminate()
        out, _ = p.communicate(timeout=60)
        self.assertEqual(p.returncode, 130, out)
        time.sleep(0.5)
        self.assertFalse(Path("/proc/%s" % agent).exists(), "the session outlived the interrupted chain")

    def _group_signal_ends_the_chain_as_the_authors_interrupt(self, recipe, sig):
        """W246.7: Stop chain signals the chain's process GROUP (SIGINT, `work.py interrupt_chain`), and a replay or
        supervisor ends it with TERM. The agent may die with its 130 or 143 before or after the chain's trap runs; either
        way the chain stops `interrupt` (130), never `failed`, which the work would retry."""
        e = dict(os.environ, CLAUDE_CMD="bash %s" % self.stub, RECIPE=recipe, COUNT_FILE=str(self.count),
                 KINDS_FILE=str(self.kinds), TREE_PY=str(HERE / "tree.py"), HOME=str(self.aside))
        e.pop("RUNDIR", None)
        p = subprocess.Popen([str(RUNNER), "W1", "3"], cwd=self.root, env=e, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, start_new_session=True)
        self.addCleanup(lambda: p.poll() is None and os.killpg(p.pid, signal.SIGKILL))
        pidfile, child = Path(str(self.kinds) + ".pid"), Path(str(self.kinds) + ".child")
        end = time.time() + 60
        while not (pidfile.exists() and child.exists()) and time.time() < end:
            time.sleep(0.1)
        self.assertTrue(child.exists(), "the agent never started")
        leftover = child.read_text().strip()
        self.addCleanup(lambda: subprocess.run(["kill", leftover], capture_output=True))
        os.killpg(p.pid, sig)
        out, _ = p.communicate(timeout=60)
        self.assertEqual(p.returncode, 130, out)
        self.assertIn("interrupted", out)
        self.assertNotIn("the run failed", out)

    def test_a_sigint_to_the_whole_group_is_the_authors_interrupt(self):
        self._group_signal_ends_the_chain_as_the_authors_interrupt("sleeper", signal.SIGINT)

    def test_a_term_to_the_whole_group_with_the_agent_exiting_143_is_the_authors_interrupt_not_a_failure(self):
        self._group_signal_ends_the_chain_as_the_authors_interrupt("termexit", signal.SIGTERM)

    def test_an_agent_killed_alone_is_a_failed_session_not_the_authors_interrupt(self):
        """W246.2: an agent that exits 143 (or 130) while nothing signalled the chain was killed by something
        else, and ending the chain as `interrupt` made the work stop everything; the chain stops `failed`."""
        rc, meta, out = self.run_chain("killed", cap=3)
        self.assertEqual((rc, meta.get("stop")), (1, "failed"), out)
        self.assertNotIn("interrupted", out)

    def test_an_agent_that_exits_130_alone_is_a_failed_session_too(self):
        rc, meta, out = self.run_chain("killed130", cap=3)
        self.assertEqual((rc, meta.get("stop")), (1, "failed"), out)
        self.assertNotIn("interrupted", out)

    def test_a_claude_session_that_ends_by_itself_is_not_touched_by_the_stop_watch(self):
        rc, meta, out = self.run_chain("work", cap=1, DFS_STOP_GRACE="2")
        self.assertNotIn("ending what the session left running", out)
        self.assertNotIn("after the session finished", "\n".join(p.read_text() for p in self.root.glob(".dfs/**/W1.log.md")))

    def test_a_codex_work_session_is_started_with_the_inbox_hooks_before_exec_and_its_run_s_inbox(self):
        named = self.aside / "named"
        rc, _, out = self.run_chain("work", cap=1, flags=("--codex",), RUNDIR=str(named), AGENT_NIXPKGS_REV="none")
        self.assertEqual((self.aside / "kinds.inbox").read_text().strip(), "<unset>", "the agent inherited the inbox, and so would what it runs")
        argv = (self.aside / "kinds.argv").read_text().splitlines()
        before = argv[:argv.index("exec")]
        # The briefing is stdin (`-`), not an argument: one over 131072 bytes cannot be started (W255).
        self.assertEqual(argv[-1], "-", argv)
        self.assertTrue(all(len(x) < 5000 for x in argv), "an argument holds the briefing")
        self.assertGreater(int((self.aside / "kinds.promptsize").read_text()), 100)
        box = str(named.resolve() / "inbox")
        self.assertIn("features.hooks=true", before)
        self.assertIn("--dangerously-bypass-hook-trust", before)
        self.assertTrue(any(a.startswith("hooks.PostToolUse=") and "inbox.py post " in a and box in a for a in before), argv)
        self.assertTrue(any(a.startswith("hooks.Stop=") and "inbox.py stop " in a and box in a for a in before), argv)

    def test_a_raise_blocks(self):
        rc, meta, out = self.run_chain("raise")
        self.assertEqual((rc, meta.get("stop")), (0, "blocked"), out)

    def test_the_critic_runs_after_every_fifth_work_session(self):
        rc, meta, out = self.run_chain("work,work,work,work,work,ok,work", cap=7)
        self.assertEqual(self.kinds_run(),
                         ["work"] * 5 + ["critic"] + ["work"], out)
        self.assertEqual(meta.get("stop"), "cap", out)
        self.assertEqual(self.log("critic")[0]["args"], ["ok"])

    def test_a_critic_issue_is_a_raise_and_blocks(self):
        rc, meta, out = self.run_chain("work,issue,work", cap=3, DFS_CRITIC_EVERY="1")
        self.assertEqual((rc, meta.get("stop")), (0, "blocked"), out)
        self.assertEqual(self.kinds_run()[-1], "critic")

    def test_a_critic_that_changes_code_is_noted_and_the_chain_carries_on(self):
        # The tree cannot say whether the critic or the author (a chat session) made
        # the change, so it is left for the next session to commit, not a stop.
        rc, meta, out = self.run_chain("work,meddle,work", cap=3, DFS_CRITIC_EVERY="1")
        self.assertEqual((rc, meta.get("stop")), (0, "cap"), out)
        self.assertEqual(self.kinds_run()[-2:], ["critic", "work"], out)
        self.assertIn("changed outside .dfs/", out)

    def test_a_critic_that_changed_nothing_does_not_stop_the_chain(self):
        rc, meta, out = self.run_chain("work,silent,work", cap=3, DFS_CRITIC_EVERY="1")
        self.assertEqual(self.kinds_run(), ["work", "critic", "work"], out)
        self.assertEqual(meta.get("stop"), "cap", out)
        self.assertIn("Carrying on", out)

    def test_a_review_that_is_silent_twice_is_idle_not_failed(self):
        rc, meta, out = self.run_chain("confirm,silent,silent", cap=6)
        self.assertEqual((rc, meta.get("stop")), (1, "idle"), out)
        self.assertEqual(self.kinds_run(), ["work", "review", "review"], out)

    def test_an_ok_that_names_no_node_is_not_accepted_and_carries_on(self):
        rc, meta, out = self.run_chain("work,okbare,work", cap=3, DFS_CRITIC_EVERY="1")
        self.assertEqual(self.kinds_run(), ["work", "critic", "work"], out)
        self.assertEqual(meta.get("stop"), "cap", out)
        self.assertIn("ok was not accepted", out)
        self.assertIn("names no node", out)

    def test_an_ok_refused_twice_with_none_accepted_between_is_idle(self):
        rc, meta, out = self.run_chain("work,okbare,work,okbare", cap=4, DFS_CRITIC_EVERY="1")
        self.assertEqual((rc, meta.get("stop")), (1, "idle"), out)
        self.assertIn("refused twice with none accepted between", out)

    def test_a_critic_that_wrote_to_the_task_without_a_verdict_still_fails(self):
        rc, meta, out = self.run_chain("work,noverdict", cap=2, DFS_CRITIC_EVERY="1")
        self.assertEqual((rc, meta.get("stop")), (1, "failed"), out)
        self.assertIn("no verdict", out)

    def test_work_sessions_without_the_author_never_raise_by_their_count(self):
        # Eleven work sessions in a row: the chain's cap stops it, not a raise.
        recipe = ",".join(["work"] * 5 + ["ok"] + ["work"] * 5 + ["ok"] + ["work"])
        rc, meta, out = self.run_chain(recipe, cap=13)
        self.assertEqual((rc, meta.get("stop")), (0, "cap"), out)
        self.assertEqual(self.kinds_run().count("work"), 11, out)
        self.assertEqual(dfs_tree.open_raises(self.tree()), [], out)
        self.assertEqual(dfs_tree.sessions_since_author(self.tree()), 11)

    def test_an_answer_resets_the_session_count(self):
        self.run_chain("work,work,raise", cap=4)
        t = self.tree()
        self.assertEqual(dfs_tree.sessions_since_author(t), 3)
        ts = dfs_tree.open_raises(t)[0]["ts"]
        old = dfs_tree.dfs_paths.work_root
        dfs_tree.dfs_paths.work_root = lambda: self.root
        try:
            dfs_tree.append_log("W1", "answer", [ts], "carry on")
        finally:
            dfs_tree.dfs_paths.work_root = old
        self.assertEqual(dfs_tree.sessions_since_author(self.tree()), 0)
        self.count.write_text("0")
        self.kinds.write_text("")
        rc, meta, out = self.run_chain("work,confirm,ok,rok", cap=4)
        self.assertEqual(meta.get("stop"), "done", out)

    def test_a_complete_tree_is_not_done_until_its_implementation_is_reviewed(self):
        rc, meta, out = self.run_chain("confirm", cap=1)
        self.assertEqual((rc, meta.get("stop")), (0, "cap"), out)
        self.assertIn("implementation review is due", out)

    def test_a_review_that_changes_code_is_noted_and_its_verdict_stands(self):
        # As for the critic: the change may be the author's, so it is noted, not a stop.
        # The verdict stands, but a branch with the review's change uncommitted does not
        # merge: the item reopens with a node, and the next session commits it.
        rc, meta, out = self.run_chain("confirm,rmeddle,fixn,rok", cap=4)
        self.assertEqual((rc, meta.get("stop")), (0, "done"), out)
        self.assertIn("changed outside .dfs/", out)
        self.assertIn("left for the next session to commit", (self.root / ".dfs" / "items" / "W1.log.md").read_text())
        self.assertIn("reviewer was here", (self.root / "app.txt").read_text())
        self.assertEqual(self.git("log", "--merges", "--format=%s"), "W1: merge the item's branch dfs/W1")

    def test_a_review_that_changes_code_and_gives_no_verdict_still_fails_the_chain(self):
        rc, meta, out = self.run_chain("confirm,code", cap=3)
        self.assertEqual((rc, meta.get("stop")), (1, "failed"), out)
        self.assertIn("gave no verdict", out)

    def test_review_issues_reopen_the_task_once_answered_and_the_fix_is_reviewed(self):
        rc, meta, out = self.run_chain("confirm,rissue", cap=3)
        self.assertEqual((rc, meta.get("stop")), (0, "blocked"), out)
        ts = dfs_tree.open_raises(self.tree())[0]["ts"]
        old = dfs_tree.dfs_paths.work_root
        dfs_tree.dfs_paths.work_root = lambda: self.root
        try:
            dfs_tree.append_log("W1", "answer", [ts], "fix it")
        finally:
            dfs_tree.dfs_paths.work_root = old
        self.count.write_text("0")
        self.kinds.write_text("")
        rc, meta, out = self.run_chain("fix,rok", cap=3)
        self.assertEqual(self.kinds_run(), ["work", "review"], out)
        self.assertEqual((rc, meta.get("stop")), (0, "done"), out)

    def test_review_rounds_that_did_not_settle_never_raise_by_their_count(self):
        # Four rounds in a row found issues; a fifth review runs all the same (the fifth work
        # session makes the critic due, and it runs first), and its ok finishes the task.
        rc, meta, out = self.run_chain("confirm" + ",rnode,fixn" * 4 + ",ok,rok", cap=12)
        self.assertEqual(self.kinds_run(),
                         ["work"] + ["review", "work"] * 4 + ["critic", "review"], out)
        self.assertEqual((rc, meta.get("stop")), (0, "done"), out)
        self.assertEqual(dfs_tree.open_raises(self.tree()), [], out)

    def test_a_review_loop_is_stopped_by_the_chains_cap(self):
        rc, meta, out = self.run_chain("confirm" + ",rnode,fixn" * 6, cap=13,
                                       DFS_CRITIC_EVERY="50")
        self.assertEqual(self.kinds_run(), ["work"] + ["review", "work"] * 6, out)
        self.assertEqual((rc, meta.get("stop")), (0, "cap"), out)
        self.assertEqual(dfs_tree.open_raises(self.tree()), [], out)

    def test_a_second_review_that_comes_back_ok_finishes_the_task(self):
        rc, meta, out = self.run_chain("confirm,rnode,fixn,rminor", cap=8)
        self.assertEqual(self.kinds_run(), ["work", "review", "work", "review"], out)
        self.assertEqual((rc, meta.get("stop")), (0, "done"), out)
        self.assertEqual(self.log("review")[-1]["args"], ["ok"])

    def test_the_authors_word_starts_the_review_rounds_over(self):
        old = dfs_tree.dfs_paths.work_root
        dfs_tree.dfs_paths.work_root = lambda: self.root
        try:
            # An `issues` needs a finding behind it, here an open raise.
            dfs_tree.append_log("W1", "raise", ["W1.1"], "which way?")
            for _ in range(4):
                dfs_tree.append_log("W1", "review", ["issues"], "W1.2: a finding")
            self.assertEqual(dfs_tree.review_rounds_unsettled(dfs_tree.load("W1")), 4)
            dfs_tree.append_log("W1", "accept")
            self.assertEqual(dfs_tree.review_rounds_unsettled(dfs_tree.load("W1")), 0)
            dfs_tree.append_log("W1", "review", ["issues"], "W1.2: a finding")
            dfs_tree.append_log("W1", "review", ["ok"], "")
            self.assertEqual(dfs_tree.review_rounds_unsettled(dfs_tree.load("W1")), 0, "a review that came back ok settles them")
        finally:
            dfs_tree.dfs_paths.work_root = old

    def test_the_review_brief_holds_the_bar_and_names_its_round(self):
        import state as dfs_state

        def brief():
            old = dfs_tree.dfs_paths.work_root
            dfs_tree.dfs_paths.work_root = lambda: self.root
            try:
                return dfs_state.review_brief("W1")
            finally:
                dfs_tree.dfs_paths.work_root = old

        self.run_chain("confirm,rnode,fixn", cap=3)
        b = brief()
        self.assertIn("only if it shows the Goal is not met", b)
        self.assertIn("never a node of its own", b)
        # An unmarked assumption is one open node, stated once, not a note in every verdict.
        self.assertIn("state it once as an open node under that node", b)
        self.assertNotIn("what to ask the author", b)
        self.assertIn("An assumption a node made without marking it", b)
        self.assertIn("This is review round 2", b)
        self.assertNotIn("raised to the author", b)
        # The explanation page the last node names is read, marked, and counted in the verdict.
        self.assertIn("Is the explanation true?", b)
        self.assertIn("Explanation: N claims, T true, L loose, F false", b)
        self.assertIn("--drift", b)
        # The ok review removes the task's resources and marks each line `removed`.
        self.assertIn("Are the task's resources removed?", b)
        self.assertIn("mark the line `removed`", b)
        # Later rounds are named too, and none warns of a raise.
        self.count.write_text("0")
        self.kinds.write_text("")
        self.run_chain("rnode,fixn,rnode,fixn", cap=4)
        b = brief()
        self.assertIn("This is review round 4", b)
        self.assertNotIn("raised to the author", b)

    def test_a_usage_limit_is_recorded_and_stops(self):
        rc, meta, out = self.run_chain("work,limit")
        self.assertEqual((rc, meta.get("stop")), (1, "limit"), out)
        self.assertEqual(meta.get("resets"), "resets 8pm (UTC)")
        self.assertEqual(self.log("end")[-1]["args"][:2], ["work", "limit"])

    def lowered(self, recipe, cap, before=None):
        rundir = self.root / ".dfs" / "runs" / "dfs_run_lowered"
        rundir.mkdir(parents=True)
        if before is not None:
            (rundir / "cap").write_text("%d\n" % before)
        return self.run_chain(recipe, cap=cap, RUNDIR=str(rundir),
                              LOWER_FILE=str(rundir / "cap"))

    def test_a_cap_lowered_mid_chain_ends_it_after_the_run_in_flight(self):
        # The work turned off by hand: the session in flight finishes, none follows.
        rc, meta, out = self.lowered("work,lower,work,work", cap=6)
        self.assertEqual((rc, meta.get("stop"), meta.get("cap")), (0, "cap", "2"), out)
        self.assertEqual(self.kinds_run(), ["work", "work"], out)

    def test_a_cap_lowered_before_the_first_run_starts_nothing(self):
        rc, meta, out = self.lowered("work", cap=6, before=0)
        self.assertEqual((rc, meta.get("stop")), (0, "cap"), out)
        self.assertEqual(self.kinds_run(), [], out)

    def test_the_file_can_only_lower_the_cap(self):
        rc, meta, out = self.lowered("work,work,work", cap=2, before=9)
        self.assertEqual((rc, meta.get("stop"), meta.get("cap")), (0, "cap", "2"), out)
        self.assertEqual(self.kinds_run(), ["work", "work"], out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
