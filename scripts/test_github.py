#!/usr/bin/env python3
"""GitHub mode: a finished task held for its PR, opened and watched (README, "GitHub mode").

Run:  python3 <scripts>/test_github.py
"""
import base64
import http.server
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import paths as dfs_paths  # noqa: E402
import tree as dfs_tree    # noqa: E402
import github as dfs_github  # noqa: E402


def skip_if_tmp_noexec():
    """Skip, saying why, when TMPDIR is mounted noexec: the fake `gh` and agents these suites write
    there would fail with "Permission denied", which reads as a fault in the code. Set TMPDIR to a
    directory that allows executables (outside the worktree)."""
    d = tempfile.mkdtemp()
    try:
        probe = Path(d) / "probe"
        probe.write_text("#!/bin/sh\n")
        probe.chmod(0o755)
        subprocess.run([str(probe)], check=True)
    except PermissionError:
        raise unittest.SkipTest("TMPDIR (%s) is mounted noexec; set TMPDIR to a directory that "
                                "allows executables" % tempfile.gettempdir())
    finally:
        shutil.rmtree(d, ignore_errors=True)


class Switch(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self._wr = dfs_paths.work_root
        dfs_paths.work_root = lambda: self.root

    def tearDown(self):
        dfs_paths.work_root = self._wr
        shutil.rmtree(self.root, ignore_errors=True)

    def test_off_until_written_and_off_again_when_removed(self):
        self.assertEqual(dfs_paths.read_github(), "")
        self.assertEqual(dfs_paths.write_github("upstream"), "upstream")
        self.assertEqual(dfs_paths.read_github(), "upstream")
        self.assertEqual(dfs_paths.write_github(None), "")
        self.assertFalse(dfs_paths.github_file().exists())
        self.assertEqual(dfs_paths.read_github(), "")

    def test_an_empty_remote_is_origin(self):
        self.assertEqual(dfs_paths.write_github(""), "origin")
        dfs_paths.github_file().write_text("\n")
        self.assertEqual(dfs_paths.read_github(), "origin")

    def test_a_remote_that_is_not_a_name_is_refused(self):
        for bad in ("-x", "a b", "../x", "--upload-pack=sh"):
            with self.assertRaises(ValueError):
                dfs_paths.write_github(bad)
        self.assertFalse(dfs_paths.github_file().exists())

    def test_the_review_setting_names_the_backend_the_remote_and_the_token(self):
        self.assertEqual(dfs_paths.read_review(), {})
        got = dfs_paths.write_review({"backend": "gardenos-review --hub x", "name": "gardenos",
                                      "remote": "hub", "token": "$GARDENOS_TOKEN"})
        self.assertEqual(got, {"backend": "gardenos-review --hub x", "name": "gardenos",
                               "remote": "hub", "token": "$GARDENOS_TOKEN", "push": ""})
        self.assertEqual(dfs_paths.read_github(), "hub")   # the same switch for everything that asks
        self.assertEqual(dfs_paths.write_review(None), {})
        self.assertFalse(dfs_paths.review_file().exists())
        self.assertEqual(dfs_paths.read_github(), "")

    def test_a_review_setting_with_only_a_remote_is_github_and_a_blank_remote_is_origin(self):
        dfs_paths.review_file().parent.mkdir(parents=True, exist_ok=True)
        dfs_paths.review_file().write_text("# comment\n\nremote: up\nunknown: x\n")
        self.assertEqual(dfs_paths.read_review(), {"backend": "github", "name": "", "remote": "up", "token": "", "push": ""})
        dfs_paths.review_file().write_text("backend: github\n")
        self.assertEqual(dfs_paths.read_review()["remote"], "origin")

    def test_the_push_key_reads_external_and_nothing_else_and_a_bad_one_is_refused(self):
        dfs_paths.write_review({"remote": "hub", "push": "external"})
        self.assertIn("push: external", dfs_paths.review_file().read_text())
        self.assertEqual(dfs_paths.read_review()["push"], "external")
        dfs_paths.review_file().write_text("push: maybe\n")
        self.assertEqual(dfs_paths.read_review()["push"], "")
        with self.assertRaises(ValueError):
            dfs_paths.write_review({"push": "maybe"})

    def test_the_review_setting_wins_over_github_and_github_alone_still_works(self):
        dfs_paths.write_github("old")
        self.assertEqual(dfs_paths.read_github(), "old")
        dfs_paths.write_review({"remote": "hub"})
        self.assertEqual(dfs_paths.read_github(), "hub")
        dfs_paths.write_review(None)
        self.assertEqual(dfs_paths.read_github(), "old")

    def test_a_bad_review_setting_is_refused(self):
        with self.assertRaises(ValueError):
            dfs_paths.write_review({"remote": "not a remote"})
        with self.assertRaises(ValueError):
            dfs_paths.write_review({"colour": "red"})
        self.assertFalse(dfs_paths.review_file().exists())

    def test_the_review_setting_names_the_backend_in_force(self):
        import review
        self.enterContext(mock.patch.dict(os.environ))
        os.environ.pop("DFS_REVIEW", None)
        self.assertEqual(review.backend().name, "github")
        dfs_paths.write_review({"remote": "hub"})
        self.assertEqual(review.backend().name, "github")
        dfs_paths.write_review({"backend": "/bin/gardenos-review --x", "name": "gardenos"})
        self.assertEqual((type(review.backend()).__name__, review.backend().name), ("CommandBackend", "gardenos"))
        dfs_paths.write_review({"backend": "/bin/gardenos-review --x"})
        self.assertEqual(review.backend().name, "gardenos-review")

    def test_the_switch_is_part_of_the_roadmap(self):
        self.assertIn(dfs_paths.github_file(), dfs_paths.roadmap_parts())
        self.assertIn(dfs_paths.review_file(), dfs_paths.roadmap_parts())


TASK = """# W1 · the only thing

## Goal

The only thing.

## Tree

### W1.1 · the step
Status: confirmed
Approach: do it.
Determination: done.

## Log

- 2026-10-27T01:00:00Z · pr · https://github.com/o/r/pull/7
"""

VIEW = {"comments": [{"id": "IC_1", "author": {"login": "ana"}, "body": "Please rename  x.",
                      "url": "https://github.com/o/r/pull/7#issuecomment-1"}],
        "reviews": [{"id": "PRR_2", "author": {"login": "bo"}, "body": "", "state": "APPROVED"},
                    {"id": "PRR_3", "author": {"login": "bo"}, "body": "Needs a test.",
                     "state": "CHANGES_REQUESTED"}]}
LINES = [{"id": 44, "user": {"login": "cy"}, "body": "Off by one here.", "path": "app.py",
          "line": 12, "html_url": "https://github.com/o/r/pull/7#discussion_r44"}]


class Watch(unittest.TestCase):
    def setUp(self):
        skip_if_tmp_noexec()
        self.root = Path(tempfile.mkdtemp())
        (self.root / ".dfs" / "items").mkdir(parents=True)
        (self.root / ".dfs" / "items" / "W1.md").write_text(TASK)
        self._wr = dfs_paths.work_root
        dfs_paths.work_root = lambda: self.root
        dfs_paths.write_github("")
        self.calls = self.root / "calls"
        (self.root / "view.json").write_text(json.dumps(VIEW))
        (self.root / "lines.json").write_text(json.dumps(LINES))
        fake = self.root / "gh"
        fake.write_text("#!/bin/sh\necho \"$*\" >> %s\ncase \"$1\" in pr) cat %s;; api) cat %s;; esac\n"
                        % (self.calls, self.root / "view.json", self.root / "lines.json"))
        fake.chmod(0o755)
        self._gh = os.environ.get("DFS_GH")
        os.environ["DFS_GH"] = str(fake)

    def tearDown(self):
        dfs_paths.work_root = self._wr
        if self._gh is None:
            os.environ.pop("DFS_GH", None)
        else:
            os.environ["DFS_GH"] = self._gh
        shutil.rmtree(self.root, ignore_errors=True)

    def test_each_comment_with_a_body_becomes_one_open_node_once(self):
        self.assertEqual(dfs_github.watched(), ["W1"])
        self.assertEqual(dfs_github.watch("W1"), ["W1.2", "W1.3", "W1.4"])
        t = dfs_tree.load("W1")
        nodes = {nd["id"]: nd for nd in t["nodes"]}
        self.assertEqual([nodes[i]["status"] for i in ("W1.2", "W1.3", "W1.4")], ["open"] * 3)
        self.assertIn("@ana", nodes["W1.2"]["title"])
        self.assertIn("Please rename x.", nodes["W1.2"]["fields"]["Approach"])
        self.assertIn("PR review from @bo", nodes["W1.3"]["title"])
        self.assertIn("at app.py:12", nodes["W1.4"]["fields"]["Approach"])
        self.assertIn("(github line 44)", nodes["W1.4"]["fields"]["Approach"])
        self.assertEqual(dfs_tree.status_of(t)[0], "open")
        self.assertIn("pr view https://github.com/o/r/pull/7", self.calls.read_text())
        self.assertIn("api repos/o/r/pulls/7/comments", self.calls.read_text())
        # the same comments again, and one new: only the new one is added
        LINES.append({"id": 45, "user": {"login": "cy"}, "body": "And here.", "path": "app.py",
                      "line": 20})
        (self.root / "lines.json").write_text(json.dumps(LINES))
        try:
            self.assertEqual(dfs_github.watch("W1"), ["W1.5"])
        finally:
            LINES.pop()
        self.assertEqual(dfs_github.watch("W1"), [])

    def test_a_hand_run_watch_passes_over_a_task_a_chain_is_on(self):
        import runs as dfs_runs
        with mock.patch.object(dfs_runs, "live_for", return_value={"item": "W1"}), \
                mock.patch("sys.stderr") as err:
            self.assertEqual(dfs_github.main(["github.py", "watch"]), 0)    # all tasks: skipped
            self.assertEqual(dfs_github.main(["github.py", "watch", "W1"]), 1)   # named: refused
        self.assertEqual(dfs_tree.load("W1")["nodes"][-1]["id"], "W1.1")
        self.assertFalse(self.calls.exists())     # gh was never called
        self.assertTrue(err.write.called)
        with mock.patch.object(dfs_runs, "live_for", return_value=None), mock.patch("sys.stdout"):
            self.assertEqual(dfs_github.main(["github.py", "watch", "W1"]), 0)
        self.assertEqual(dfs_tree.load("W1")["nodes"][-1]["id"], "W1.4")

    def test_a_comment_whose_node_the_author_deleted_is_not_added_again(self):
        self.assertEqual(dfs_github.watch("W1"), ["W1.2", "W1.3", "W1.4"])
        self.assertEqual(dfs_tree.delete_node("W1", "W1.2"), ["W1.2"])
        self.assertEqual(dfs_github.watch("W1"), [])
        self.assertNotIn("W1.2", {nd["id"] for nd in dfs_tree.load("W1")["nodes"]})
        # a comment that is new still becomes a node
        LINES.append({"id": 45, "user": {"login": "cy"}, "body": "And here.", "path": "app.py",
                      "line": 20})
        (self.root / "lines.json").write_text(json.dumps(LINES))
        try:
            self.assertEqual(len(dfs_github.watch("W1")), 1)
        finally:
            LINES.pop()
        self.assertEqual(dfs_github.watch("W1"), [])

    def test_a_shelved_comment_node_the_author_deleted_is_not_added_again(self):
        self.assertEqual(dfs_github.watch("W1"), ["W1.2", "W1.3", "W1.4"])
        path = dfs_tree.path_for("W1")
        path.write_text(path.read_text().replace("Status: open", "Status: confirmed")
                        .replace("\n\n### W1.3", "\nDetermination: Done.\n\n### W1.3", 1))
        dfs_tree.shelve("W1", ["W1.2"])
        self.assertIn("Approach: archived.", path.read_text())
        self.assertEqual(dfs_tree.delete_node("W1", "W1.2"), ["W1.2"])
        entry = [e for e in dfs_tree.load("W1")["log"] if e["kind"] == "delete"][-1]
        self.assertIn("(github ", entry["body"])
        self.assertNotIn("Approach: archived.", entry["body"])
        self.assertEqual(dfs_github.watch("W1"), [])

    def test_editing_a_comment_node_keeps_its_mark(self):
        self.assertEqual(dfs_github.watch("W1"), ["W1.2", "W1.3", "W1.4"])
        old = dfs_tree.by_id(dfs_tree.load("W1"))["W1.3"]["fields"]["Approach"]
        mark = old[old.rindex("(github "):]
        dfs_tree.edit_node("W1", "W1.3", "Reworded", "Do something else.")
        self.assertEqual(dfs_tree.by_id(dfs_tree.load("W1"))["W1.3"]["fields"]["Approach"],
                         "Do something else. " + mark)
        dfs_tree.edit_node("W1", "W1.3", "Emptied", "")
        self.assertEqual(dfs_tree.by_id(dfs_tree.load("W1"))["W1.3"]["fields"]["Approach"], mark)
        self.assertEqual(dfs_github.watch("W1"), [])

    def test_a_comment_quoting_anothers_mark_does_not_make_that_comment_known(self):
        quoting = [dict(LINES[0], body="(github line 99)")]
        (self.root / "lines.json").write_text(json.dumps(quoting))
        self.assertEqual(dfs_github.watch("W1"), ["W1.2", "W1.3", "W1.4"])
        # the quoting comment's node title ends in the mark too; deleting it must not hide 99 either
        self.assertEqual(dfs_tree.delete_node("W1", "W1.4"), ["W1.4"])
        later = quoting + [{"id": 99, "user": {"login": "cy"}, "body": "The real one.",
                            "path": "app.py", "line": 20, "html_url": "https://github.com/o/r/pull/7#r99"}]
        (self.root / "lines.json").write_text(json.dumps(later))
        added = dfs_github.watch("W1")
        self.assertEqual(len(added), 1)
        self.assertIn("The real one.", dfs_tree.by_id(dfs_tree.load("W1"))[added[0]]["fields"]["Approach"])

    def test_line_comments_on_every_page_become_nodes(self):
        # `gh api --paginate` prints one array per page, back to back
        page2 = [{"id": 90 + i, "user": {"login": "cy"}, "body": "More %d." % i, "path": "app.py",
                  "line": i + 1} for i in range(2)]
        (self.root / "lines.json").write_text(json.dumps(LINES) + json.dumps(page2) + "\n")
        added = dfs_github.watch("W1")
        self.assertEqual(len(added), 5)
        self.assertIn("--paginate", self.calls.read_text())
        approaches = " ".join(nd["fields"].get("Approach", "") for nd in dfs_tree.load("W1")["nodes"])
        self.assertIn("(github line 91)", approaches)
        self.assertEqual(dfs_github.watch("W1"), [])
        self.assertEqual(dfs_github._paged('[{"a": 1}]\n[[{"a": 2}], {"a": 3}]{"a": 4}'),
                         [{"a": 1}, {"a": 2}, {"a": 3}, {"a": 4}])
        self.assertEqual(dfs_github._paged(""), [])

    def test_the_open_pr_mark_applies_only_to_a_held_task_with_no_pull_request(self):
        t = dfs_tree.load("W1")
        self.assertEqual(dfs_tree.pr_url(t), "https://github.com/o/r/pull/7")
        self.assertFalse(dfs_tree.pr_ready(t))
        (self.root / ".dfs" / "items" / "W1.md").write_text(TASK.split("- 2026")[0])
        t = dfs_tree.load("W1")
        real = dfs_paths.worktree
        dfs_paths.worktree = lambda task: self.root
        try:
            self.assertTrue(dfs_tree.pr_ready(t))
            dfs_paths.write_github(None)
            self.assertFalse(dfs_tree.pr_ready(t))
        finally:
            dfs_paths.worktree = real
        self.assertFalse(dfs_tree.pr_ready(t))      # no worktree held: nothing to push
        merged = TASK + "- 2026-10-27T02:00:00Z · pr · https://github.com/o/r/pull/7 · merged\n"
        (self.root / ".dfs" / "items" / "W1.md").write_text(merged)
        self.assertTrue(dfs_tree.pr_merged(dfs_tree.load("W1")))

    def test_a_pull_request_closed_unmerged_is_not_called_open(self):
        closed = TASK.split("- 2026")[0] + "- 2026-10-27T02:00:00Z · pr · https://github.com/o/r/pull/7 · closed\n"
        (self.root / ".dfs" / "items" / "W1.md").write_text(closed)
        real = dfs_paths.worktree
        dfs_paths.worktree = lambda task: self.root
        try:
            why = dfs_tree.status_of(dfs_tree.load("W1"))[1]
        finally:
            dfs_paths.worktree = real
        self.assertIn("closed unmerged", why)
        self.assertNotIn("is open", why)

    def test_nothing_is_watched_with_github_mode_off_or_no_pull_request(self):
        dfs_paths.write_github(None)
        self.assertEqual(dfs_github.watched(), [])
        dfs_paths.write_github("")
        (self.root / ".dfs" / "items" / "W1.md").write_text(TASK.split("- 2026")[0])
        self.assertEqual(dfs_github.watched(), [])
        self.assertEqual(dfs_github.watch("W1"), [])
        self.assertFalse(self.calls.exists())


class Raises(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / ".dfs" / "items").mkdir(parents=True)
        (self.root / ".dfs" / "items" / "W1.md").write_text(TASK)
        self._wr = dfs_paths.work_root
        dfs_paths.work_root = lambda: self.root

    def tearDown(self):
        dfs_paths.work_root = self._wr
        shutil.rmtree(self.root, ignore_errors=True)

    def test_a_raise_is_matched_by_its_whole_tag(self):
        one, twelve = "merged PR https://github.com/o/r/pull/1", "merged PR https://github.com/o/r/pull/12"
        dfs_github._raise_once("W1", twelve, "Cannot land twelve.")
        dfs_github._raise_once("W1", one, "Cannot land one.")      # not mistaken for twelve's
        self.assertEqual(len(dfs_tree.open_raises(dfs_tree.load("W1"))), 2)
        dfs_github._raise_once("W1", one, "Cannot land one.")      # but once only
        self.assertEqual(len(dfs_tree.open_raises(dfs_tree.load("W1"))), 2)
        dfs_github._settle("W1", one)
        left = dfs_tree.open_raises(dfs_tree.load("W1"))
        self.assertEqual([e["body"].splitlines()[-1] for e in left], ["(%s)" % twelve])


class GhTimeout(unittest.TestCase):
    def setUp(self):
        skip_if_tmp_noexec()

    def test_a_gh_that_does_not_answer_is_a_github_error(self):
        import time
        fake = Path(tempfile.mkdtemp()) / "gh"
        fake.write_text("#!/bin/sh\nsleep 5\n")
        fake.chmod(0o755)
        keep, limit = os.environ.get("DFS_GH"), dfs_github.GH_TIMEOUT
        os.environ["DFS_GH"], dfs_github.GH_TIMEOUT = str(fake), 0.5
        started = time.time()
        try:
            with self.assertRaises(dfs_github.GithubError) as got:
                dfs_github.gh("pr", "view")
        finally:
            dfs_github.GH_TIMEOUT = limit
            if keep is None:
                os.environ.pop("DFS_GH", None)
            else:
                os.environ["DFS_GH"] = keep
            shutil.rmtree(fake.parent, ignore_errors=True)
        self.assertLess(time.time() - started, 4)
        self.assertIn("did not answer", str(got.exception))


class NetworkCalls(unittest.TestCase):
    def setUp(self):
        skip_if_tmp_noexec()

    def env_of(self, **env):
        """The environment `_git_net` hands git, read back through a git alias running `env`."""
        import branch as dfs_branch
        keep = {k: os.environ.pop(k, None) for k in ("GIT_SSH_COMMAND", "GIT_SSH", "GIT_TERMINAL_PROMPT")}
        os.environ.update(env)
        try:
            r = dfs_branch._git_net("-c", "alias.show-env=!env",
                                    "show-env", cwd=tempfile.gettempdir())
        finally:
            for k in keep:
                os.environ.pop(k, None)
            os.environ.update({k: v for k, v in keep.items() if v is not None})
        return dict(l.split("=", 1) for l in r.stdout.splitlines() if "=" in l)

    def test_a_call_to_the_remote_never_waits_on_a_prompt(self):
        got = self.env_of()
        self.assertEqual(got["GIT_TERMINAL_PROMPT"], "0")
        self.assertIn("-o BatchMode=yes", got["GIT_SSH_COMMAND"])

    def test_the_authors_ssh_program_is_left_in_charge(self):
        got = self.env_of(GIT_SSH="/usr/local/bin/my-ssh")
        self.assertNotIn("GIT_SSH_COMMAND", got)
        self.assertEqual(got["GIT_SSH"], "/usr/local/bin/my-ssh")
        self.assertEqual(got["GIT_TERMINAL_PROMPT"], "0")
        # a command of theirs, which git prefers to the program anyway, still gets BatchMode
        got = self.env_of(GIT_SSH="/usr/local/bin/my-ssh", GIT_SSH_COMMAND="ssh -F mine")
        self.assertEqual(got["GIT_SSH_COMMAND"], "ssh -F mine -o BatchMode=yes")

    def test_the_authors_ssh_command_is_kept(self):
        got = self.env_of(GIT_SSH_COMMAND="ssh -F mine")
        self.assertEqual(got["GIT_SSH_COMMAND"], "ssh -F mine -o BatchMode=yes")

    def test_a_call_that_does_not_answer_fails_and_frees_the_lock(self):
        import fcntl
        import time
        import branch as dfs_branch
        limit, started = dfs_branch.GIT_NET_TIMEOUT, time.time()
        dfs_branch.GIT_NET_TIMEOUT = 1
        repo = tempfile.mkdtemp()
        subprocess.run(["git", "init", "-q", repo], check=True)

        @dfs_branch.one_at_a_time
        def stalled():
            # the shell stays the parent of a sleep that holds git's pipes open past a plain kill
            return dfs_branch._git_net("-c", "alias.hang=!sleep 20; true", "hang", cwd=repo)
        try:
            with mock.patch.object(dfs_paths, "work_root", return_value=Path(repo)):
                r = stalled()
                with open(Path(repo) / ".git" / dfs_branch.LOCK_NAME, "a") as fh:
                    fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)   # raises if still held
        finally:
            dfs_branch.GIT_NET_TIMEOUT = limit
            shutil.rmtree(repo, ignore_errors=True)
        self.assertLess(time.time() - started, 10)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("did not answer within 1 seconds", r.stderr)

    def test_a_descendant_outside_the_group_holding_the_pipes_does_not_hold_the_lock(self):
        import time
        import branch as dfs_branch
        if shutil.which("setsid") is None:
            self.skipTest("no setsid")
        limit, grace, started = dfs_branch.GIT_NET_TIMEOUT, dfs_branch.GIT_PIPE_GRACE, time.time()
        dfs_branch.GIT_NET_TIMEOUT = 1; dfs_branch.GIT_PIPE_GRACE = 1
        repo = tempfile.mkdtemp()
        pidfile = Path(repo) / "child.pid"
        subprocess.run(["git", "init", "-q", repo], check=True)
        # `setsid` starts a sleep in a session of its own, which killing git's group misses;
        # it writes its pid so the test can kill that one process and no other
        alias = "!setsid sh -c 'echo $$ > %s; exec sleep 20' & sleep 20; true" % pidfile
        try:
            r = dfs_branch._git_net("-c", "alias.hang=" + alias, "hang", cwd=repo)
        finally:
            dfs_branch.GIT_NET_TIMEOUT, dfs_branch.GIT_PIPE_GRACE = limit, grace
            try:
                os.kill(int(pidfile.read_text().strip()), signal.SIGKILL)
            except (OSError, ValueError):
                pass
            shutil.rmtree(repo, ignore_errors=True)
        self.assertLess(time.time() - started, 10)
        self.assertEqual(r.returncode, 124)
        self.assertIn("did not answer within 1 seconds", r.stderr)


class Requester(unittest.TestCase):
    """`requested_by` goes to a backend's `open` when someone is named, and GitHub ignores it."""

    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ))
        os.environ.pop("DFS_REQUESTED_BY", None)

    def test_a_name_given_wins_over_the_environment_and_none_is_empty(self):
        self.assertEqual(dfs_github.requester(), "")
        os.environ["DFS_REQUESTED_BY"] = "session-9"
        self.assertEqual(dfs_github.requester(), "session-9")
        self.assertEqual(dfs_github.requester("  ana  "), "ana")
        self.assertEqual(len(dfs_github.requester("x" * 500)), 200)

    def test_the_github_backend_makes_the_same_gh_call_with_or_without_it(self):
        calls = []
        with mock.patch.object(dfs_github, "gh", side_effect=lambda *a, cwd=None: calls.append(a) or "https://github.com/o/r/pull/1"):
            b = dfs_github.GithubBackend()
            self.assertEqual(b.open("dfs/W1", "main", "t", "body"), "https://github.com/o/r/pull/1")
            b.open("dfs/W1", "main", "t", "body", requested_by="ana")
        self.assertEqual(calls[0], calls[1])

    def test_a_command_backend_gets_requested_by_only_when_it_is_named(self):
        import review
        b, seen = review.CommandBackend("fake", "fake"), []
        with mock.patch.object(review.CommandBackend, "call", autospec=True,
                               side_effect=lambda self, op, args, cwd=None: seen.append(args) or {"url": "u"}):
            b.open("b", "main", "t", "x")
            b.open("b", "main", "t", "x", requested_by=dfs_github.requester("ana"))
        self.assertNotIn("requested_by", seen[0])
        self.assertEqual(seen[1]["requested_by"], "ana")


class BackendMarks(unittest.TestCase):
    """A node made from a comment ends with `(<backend> <kind> <id>)`; GitHub's marks stay known."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / ".dfs" / "items").mkdir(parents=True)
        (self.root / ".dfs" / "items" / "W1.md").write_text(TASK)
        self._wr = dfs_paths.work_root
        dfs_paths.work_root = lambda: self.root
        dfs_paths.write_github("")
        self.enterContext(mock.patch.dict(os.environ))
        self.answer = self.root / "answer.json"
        (self.root / "b.py").write_text("import sys\nsys.stdin.read()\nprint(open(%r).read())\n" % str(self.answer))
        os.environ["DFS_REVIEW"] = "%s %s" % (sys.executable, self.root / "b.py")
        self.say([{"kind": "line", "id": "1", "who": "@ana", "text": "Rename x.", "where": "a.py:2",
                   "link": "https://hub/c/1"}])

    def tearDown(self):
        dfs_paths.work_root = self._wr
        shutil.rmtree(self.root, ignore_errors=True)

    def say(self, comments, state="OPEN"):
        self.answer.write_text(json.dumps({"state": state, "head": "", "comments": comments}))

    def approaches(self):
        return [n["fields"]["Approach"] for n in dfs_tree.load("W1")["nodes"]]

    def test_a_comment_becomes_one_node_marked_with_the_backend_and_is_known_after(self):
        self.assertEqual(dfs_github.watch("W1"), ["W1.2"])
        self.assertTrue(self.approaches()[-1].endswith("(%s line 1)" % dfs_review_name()))
        self.assertEqual(dfs_github.watch("W1"), [])

    def test_an_edit_keeps_the_mark(self):
        dfs_github.watch("W1")
        mark = "(%s line 1)" % dfs_review_name()
        dfs_tree.edit_node("W1", "W1.2", "A new title", "My own words.")
        self.assertTrue(self.approaches()[-1].endswith(mark), self.approaches()[-1])
        self.assertEqual(dfs_github.watch("W1"), [])

    def test_a_deleted_node_stays_dismissed(self):
        dfs_github.watch("W1")
        dfs_tree.delete_node("W1", "W1.2")
        self.assertEqual(dfs_github.watch("W1"), [])

    def test_githubs_old_marks_do_not_make_another_backends_comment_known_and_the_reverse(self):
        (self.root / ".dfs" / "items" / "W1.md").write_text(TASK.replace(
            "## Log", "### W1.2 · old\nStatus: open\nApproach: Asked. (github line 1)\n\n## Log"))
        self.assertEqual(dfs_github.watch("W1"), ["W1.3"])   # ids are per backend: github's `line 1` is not ours

    def test_the_closed_reopened_and_merged_flow_runs_through_the_command_backend(self):
        """One fake backend command drives what GitHub's does: a comment, a close, a reopen, a merge."""
        self.assertEqual(dfs_github.watch("W1"), ["W1.2"])                  # a comment becomes a node
        self.say([], "CLOSED")
        dfs_github.watch("W1")
        dfs_github.watch("W1")                                              # closed twice, raised once
        t = dfs_tree.load("W1")
        self.assertEqual(len(dfs_tree.open_raises(t)), 1)
        self.assertEqual(dfs_github._pr_marks(t)[-1], ["https://github.com/o/r/pull/7", "closed"])
        self.say([], "OPEN")                                                # reopened: the raise is settled
        dfs_github.watch("W1")
        t = dfs_tree.load("W1")
        self.assertEqual((dfs_tree.open_raises(t), dfs_github._pr_marks(t)[-1]),
                         ([], ["https://github.com/o/r/pull/7"]))
        self.answer.write_text(json.dumps({"state": "MERGED", "head": "abc123", "comments": []}))
        with mock.patch.object(dfs_github, "land") as land:                  # merged: landed with its head
            self.assertEqual(dfs_github.watch("W1"), [])
        land.assert_called_once_with("W1", "https://github.com/o/r/pull/7", "abc123")

    def test_a_backend_that_fails_is_an_error_the_callers_catch(self):
        self.answer.write_text("not json")
        with self.assertRaises(dfs_github.GithubError):
            dfs_github.watch("W1")

    def test_a_comment_whose_kind_or_id_does_not_fit_the_mark_is_refused_not_added_every_poll(self):
        for kind, cid in (("line-comment", "5"), ("line", "a b"), ("line", "a)b"), ("line", ""), ("", "5")):
            self.say([{"kind": kind, "id": cid, "who": "@a", "text": "Fix.", "where": "", "link": "u"}])
            with self.assertRaises(dfs_github.GithubError, msg=(kind, cid)):
                dfs_github.watch("W1")
        self.assertEqual(len(self.approaches()), 1)

    def test_a_numeric_id_is_known_after_and_a_comment_with_no_text_is_dropped(self):
        self.say([{"kind": "line", "id": 9, "who": "@a", "text": "Fix.", "where": "", "link": "u"},
                  {"kind": "line", "id": "10", "who": "@a", "text": "  ", "where": "", "link": "u"}])
        self.assertEqual(dfs_github.watch("W1"), ["W1.2"])
        self.assertEqual(dfs_github.watch("W1"), [])
        self.assertEqual(len(self.approaches()), 2)

    def test_three_words_in_brackets_are_not_a_mark(self):
        dfs_github.watch("W1")
        dfs_tree.add_node("W1", "plain", approach="Do it (see foo bar)")
        dfs_tree.edit_node("W1", "W1.3", "plain", "Do it again")
        self.assertEqual(self.approaches()[-1], "Do it again")


def dfs_review_name():
    """The name a command backend running `python3 b.py` gives its marks."""
    import review
    return review.backend().name


class Token(unittest.TestCase):
    """One token reaches the backend and `git push`, and dfs never reads it."""
    SECRET = "s3cret-token-value"

    def setUp(self):
        import review
        self.review = review
        self.root = Path(tempfile.mkdtemp())
        self._wr = dfs_paths.work_root
        dfs_paths.work_root = lambda: self.root
        self.enterContext(mock.patch.dict(os.environ))
        os.environ.pop("DFS_REVIEW", None)
        (self.root / "tok").write_text(self.SECRET + "\n")

    def tearDown(self):
        dfs_paths.work_root = self._wr
        shutil.rmtree(self.root, ignore_errors=True)

    def asked_git(self):
        """What git's credential machinery answers for a host, through `_git_net` as a push would
        reach it: an alias runs `git credential fill`, which asks the configured helpers."""
        import branch as dfs_branch
        alias = "!printf 'protocol=https\\nhost=hub.example\\n\\n' | git credential fill"
        return dfs_branch._git_net("-c", "alias.ask=" + alias, "ask", cwd=self.root)

    def test_no_token_means_no_credential_helper_and_no_location_passed(self):
        dfs_paths.write_review({"backend": "x"})
        self.assertEqual((self.review.token_env(), self.review.git_credential_args()), ({}, []))

    def test_a_token_file_is_passed_as_a_path_and_a_variable_as_its_name(self):
        dfs_paths.write_review({"token": "tok"})
        self.assertEqual(self.review.token_env(), {"DFS_REVIEW_TOKEN_FILE": str(self.root / "tok")})
        dfs_paths.write_review({"token": "$HUB_TOKEN"})
        self.assertEqual(self.review.token_env(), {"DFS_REVIEW_TOKEN_ENV": "HUB_TOKEN"})
        for setting in ("tok", "$HUB_TOKEN"):
            dfs_paths.write_review({"token": setting})
            self.assertNotIn(self.SECRET, repr(self.review.token_env()) + repr(self.review.git_credential_args()))

    def test_git_gets_the_token_from_the_file_through_the_helper(self):
        dfs_paths.write_review({"token": "tok"})
        r = self.asked_git()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("password=" + self.SECRET, r.stdout)
        self.assertIn("username=token", r.stdout)

    def test_git_gets_the_token_from_the_environment_through_the_helper(self):
        dfs_paths.write_review({"token": "$HUB_TOKEN"})
        os.environ["HUB_TOKEN"], os.environ["DFS_REVIEW_USER"] = self.SECRET, "ana"
        r = self.asked_git()
        self.assertIn("password=" + self.SECRET, r.stdout)
        self.assertIn("username=ana", r.stdout)

    def test_git_asks_no_helper_when_no_token_is_set(self):
        r = self.asked_git()
        self.assertNotIn(self.SECRET, r.stdout)
        self.assertNotEqual(r.returncode, 0)   # nothing answers, and with no prompt git fails

    def test_the_backend_is_told_where_the_token_is_and_never_given_it(self):
        dfs_paths.write_review({"token": "tok", "backend": "%s %s" % (sys.executable, self.root / "b.py")})
        (self.root / "b.py").write_text(
            "import json, os, sys\nsys.stdin.read()\n"
            "print(json.dumps({'state': 'OPEN', 'head': os.environ.get('DFS_REVIEW_TOKEN_FILE', ''), 'comments': []}))\n")
        got = self.review.backend().read("u")
        self.assertEqual(got["head"], str(self.root / "tok"))
        self.assertNotIn(self.SECRET, repr(got))


class _Hub(http.server.BaseHTTPRequestHandler):
    """A git server over http that answers only a request carrying the right Basic credential: git's
    own `git http-backend` behind a check of the `Authorization` header."""
    repos, secret, user = None, "", "token"

    def log_message(self, *a):
        pass

    def _serve(self):
        want = "Basic " + base64.b64encode(("%s:%s" % (self.user, self.secret)).encode()).decode()
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        if self.headers.get("Authorization") != want:
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="hub"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        path, _, query = self.path.partition("?")
        env = {"PATH": os.environ["PATH"], "GIT_PROJECT_ROOT": str(self.repos), "GIT_HTTP_EXPORT_ALL": "1",
               "REQUEST_METHOD": self.command, "PATH_INFO": path, "QUERY_STRING": query,
               "CONTENT_TYPE": self.headers.get("Content-Type") or "", "CONTENT_LENGTH": str(len(body)),
               "REMOTE_USER": self.user, "REMOTE_ADDR": "127.0.0.1"}
        if self.headers.get("Content-Encoding"):
            env["HTTP_CONTENT_ENCODING"] = self.headers["Content-Encoding"]
        exe = subprocess.run(["git", "--exec-path"], capture_output=True, text=True).stdout.strip()
        out = subprocess.run([str(Path(exe) / "git-http-backend")], input=body, env=env, capture_output=True).stdout
        head, _, payload = out.partition(b"\r\n\r\n")
        status, lines = 200, []
        for line in head.decode().split("\r\n"):
            if line.lower().startswith("status:"):
                status = int(line.split()[1])
            elif line:
                lines.append(line.split(": ", 1))
        self.send_response(status)
        for k, v in lines:
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_GET = do_POST = _serve


class TokenPush(unittest.TestCase):
    """`git push` through `_git_net` reaches a server that demands the review token, with the token
    from `.dfs/review` and no other credential (the server is a real one, over http)."""
    SECRET = "s3cret-token-value"

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self._wr = dfs_paths.work_root
        dfs_paths.work_root = lambda: self.root
        self.enterContext(mock.patch.dict(os.environ, {"HOME": str(self.root), "GIT_CONFIG_NOSYSTEM": "1",
                                                       "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x",
                                                       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x"}))
        os.environ.pop("DFS_REVIEW", None)
        (self.root / "hub").mkdir()
        subprocess.run(["git", "init", "-q", "--bare", str(self.root / "hub" / "r.git")], check=True)
        subprocess.run(["git", "-C", str(self.root / "hub" / "r.git"), "config", "http.receivepack", "true"], check=True)
        _Hub.repos, _Hub.secret = self.root / "hub", self.SECRET
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Hub)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d/r.git" % self.server.server_port
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.root)], check=True)
        subprocess.run(["git", "-C", str(self.root), "commit", "-q", "--allow-empty", "-m", "x"], check=True)
        (self.root / "tok").write_text(self.SECRET + "\n")

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        dfs_paths.work_root = self._wr
        shutil.rmtree(self.root, ignore_errors=True)

    def hub_has(self):
        return subprocess.run(["git", "-C", str(self.root / "hub" / "r.git"), "rev-parse", "--verify", "-q",
                               "refs/heads/dfs/W1"], capture_output=True).returncode == 0

    def push(self):
        import branch as dfs_branch
        return dfs_branch._git_net("push", self.url, "HEAD:refs/heads/dfs/W1", cwd=self.root)

    def test_a_push_without_the_token_is_refused_and_with_it_reaches_the_hub(self):
        r = self.push()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("could not read Username", r.stderr)   # refused for want of the credential
        self.assertFalse(self.hub_has())
        dfs_paths.write_review({"token": "tok"})
        r = self.push()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.hub_has())

    def test_a_wrong_token_is_refused(self):
        (self.root / "tok").write_text("another\n")
        dfs_paths.write_review({"token": "tok"})
        self.assertNotEqual(self.push().returncode, 0)
        self.assertFalse(self.hub_has())


class CommandBackendCalls(unittest.TestCase):
    """A backend that is a command speaking JSON (`review.CommandBackend`, named by `DFS_REVIEW`)."""

    def setUp(self):
        import review
        self.review = review
        self.dir = Path(tempfile.mkdtemp())
        self.seen = self.dir / "seen"
        self._env = os.environ.get("DFS_REVIEW")

    def tearDown(self):
        if self._env is None:
            os.environ.pop("DFS_REVIEW", None)
        else:
            os.environ["DFS_REVIEW"] = self._env
        shutil.rmtree(self.dir, ignore_errors=True)

    def backend(self, script):
        """A backend running `script` (python, so no exec bit is needed); it may use `op` (its
        argument) and `args` (its stdin read as JSON), and records both in `seen`."""
        (self.dir / "b.py").write_text(
            "import json, sys\nop = sys.argv[1]\nargs = json.load(sys.stdin)\n"
            "open(%r, 'a').write(json.dumps([op, args]) + '\\n')\n%s\n" % (str(self.seen), script))
        return self.review.CommandBackend("%s %s" % (sys.executable, self.dir / "b.py"), "fake")

    def test_open_sends_its_arguments_as_json_and_returns_the_url(self):
        b = self.backend("print(json.dumps({'url': 'https://hub/p/1'}))")
        url = b.open("dfs/W1", "main", "W1: a thing", "the body")
        self.assertEqual(url, "https://hub/p/1")
        self.assertEqual(json.loads(self.seen.read_text()),
                         ["open", {"branch": "dfs/W1", "base": "main", "title": "W1: a thing", "body": "the body"}])

    def test_requested_by_is_sent_only_when_given(self):
        b = self.backend("print(json.dumps({'url': 'u'}))")
        b.open("b", "main", "t", "x", requested_by="ana")
        self.assertEqual(json.loads(self.seen.read_text())[1]["requested_by"], "ana")

    def test_read_returns_state_head_and_comments(self):
        c = {"kind": "line", "id": "7", "who": "@bo", "text": "hi", "where": "a.py:3", "link": "https://hub/c/7"}
        b = self.backend("print(json.dumps({'state': 'MERGED', 'head': 'abc', 'comments': [%r]}))" % c)
        self.assertEqual(b.read("https://hub/p/1"), {"state": "MERGED", "head": "abc", "comments": [c]})
        self.assertEqual(json.loads(self.seen.read_text()), ["read", {"url": "https://hub/p/1"}])

    def test_a_read_without_head_or_comments_still_answers(self):
        b = self.backend("print(json.dumps({'state': 'OPEN'}))")
        self.assertEqual(b.read("u"), {"state": "OPEN", "head": "", "comments": []})

    def test_a_bad_answer_is_a_review_error_that_says_what_is_wrong(self):
        E = self.review.ReviewError
        cases = [("print('not json')", "printed no JSON"),
                 ("print(json.dumps({'state': 'WAITING'}))", "state is not one of"),
                 ("print(json.dumps({'state': 'OPEN', 'comments': [{'kind': 'line'}]}))", "lacks id, who"),
                 ("print(json.dumps({'state': 'OPEN', 'comments': 3}))", "not a list"),
                 ("sys.stderr.write('no token'); sys.exit(3)", "failed: no token")]
        for script, said in cases:
            with self.assertRaises(E, msg=script) as got:
                self.backend(script).read("u")
            self.assertIn(said, str(got.exception))
        with self.assertRaises(E) as got:
            self.backend("print(json.dumps({}))").open("b", "main", "t", "x")
        self.assertIn("printed no url", str(got.exception))

    def test_a_command_that_cannot_be_read_or_is_named_github_is_a_review_error(self):
        E = self.review.ReviewError
        with self.assertRaises(E) as got:
            self.review.CommandBackend("hub-review 'unbalanced")
        self.assertIn("cannot be read", str(got.exception))
        os.environ["DFS_REVIEW"] = "hub-review 'unbalanced"
        self.assertEqual(self.review.mark_names(), {"github"})   # mark_names does not raise on it
        for command, name in (("github", None), ("hub", "github")):
            with self.assertRaises(E, msg=command):
                self.review.CommandBackend(command, name)

    def test_a_comment_field_that_is_not_a_string_is_a_review_error(self):
        c = {"kind": "line", "id": "1", "who": "@a", "text": ["x"], "where": None, "link": "u"}
        with self.assertRaises(self.review.ReviewError) as got:
            self.backend("print(json.dumps({'state': 'OPEN', 'comments': [%r]}))" % c).read("u")
        self.assertIn("text, where", str(got.exception))

    def test_a_command_that_cannot_run_or_does_not_answer_is_a_review_error(self):
        import time
        with self.assertRaises(self.review.ReviewError) as got:
            self.review.CommandBackend(str(self.dir / "missing"), "fake").read("u")
        self.assertIn("could not run", str(got.exception))
        b, limit = self.backend("import time; time.sleep(5)"), self.review.REVIEW_TIMEOUT
        self.review.REVIEW_TIMEOUT = 0.5
        started = time.time()
        try:
            with self.assertRaises(self.review.ReviewError) as got:
                b.read("u")
        finally:
            self.review.REVIEW_TIMEOUT = limit
        self.assertLess(time.time() - started, 4)
        self.assertIn("did not answer", str(got.exception))

    def test_dfs_review_picks_the_command_backend_and_names_it_after_the_command(self):
        os.environ["DFS_REVIEW"] = "%s %s" % (sys.executable, self.dir / "gardenos-review")
        b = self.review.backend()
        self.assertIsInstance(b, self.review.CommandBackend)
        self.assertEqual(b.name, Path(sys.executable).name)   # the command's first word, until a setting names it
        os.environ.pop("DFS_REVIEW")
        self.assertEqual(self.review.backend().name, "github")


if __name__ == "__main__":
    unittest.main()
