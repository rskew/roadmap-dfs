#!/usr/bin/env python3
"""The decision tree's derivations, the checker over it, and its branch parts.

The derivations are where a wrong answer is silent: a node pruned that should be
workable, a correction that cuts the node carrying it out, a raise an answer does
not close. So each is pinned on the smallest tree that shows it.

Run:  python3 roadmap-dfs/scripts/test_tree.py
"""
import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check as dfs_check   # noqa: E402
import paths as dfs_paths   # noqa: E402
import state as dfs_state   # noqa: E402
import tree as dfs_tree    # noqa: E402


def task(nodes="", log=""):
    return ("# W1 · sample\n\n## Goal\n\nMake it work.\n\n## Tree\n\n%s\n## Log\n\n%s"
            % (nodes, log))


def node(n, status="open", parent=None, extra=""):
    out = "### W1.%d · step %d\n" % (n, n)
    if parent:
        out += "Parent: W1.%d\n" % parent
    out += "Status: %s\n%s\n" % (status, extra)
    return out


class Derivation(unittest.TestCase):
    def t(self, *nodes, log=""):
        return dfs_tree.parse(task("".join(nodes), log), "W1")

    def test_a_chain_works_its_first_open_node(self):
        t = self.t(node(1, "confirmed"), node(2, parent=1), node(3, parent=2))
        self.assertEqual([n["id"] for n in dfs_tree.frontier(t)], ["W1.2"])
        self.assertEqual(dfs_tree.status_of(t)[0], "open")

    def test_a_started_node_is_open_to_every_derivation(self):
        t = self.t(node(1, "confirmed"), node(2, "started", 1), node(3, parent=2))
        self.assertEqual(dfs_tree.by_id(t)["W1.2"]["status"], "started")
        status, pruned = dfs_tree.effective(t)
        self.assertEqual(status["W1.2"], "open")
        self.assertEqual([n["id"] for n in dfs_tree.frontier(t)], ["W1.2"])
        self.assertEqual(dfs_tree.status_of(t)[0], "open")
        self.assertIn("W1.2 [open]", "\n".join(dfs_tree.outline(t)))

    def test_a_started_node_alone_keeps_the_tree_from_completing(self):
        t = self.t(node(1, "confirmed"), node(2, "started", 1))
        self.assertIn("workable", dfs_tree.incomplete(t))
        t = self.t(node(1, "confirmed"), node(2, "parked", 1), node(3, "started", 2))
        self.assertIsNone(dfs_tree.incomplete(t))

    def test_a_started_node_below_a_parked_one_is_dormant(self):
        t = self.t(node(1, "confirmed"), node(2, "parked", 1), node(3, "started", 2))
        self.assertEqual(dfs_tree.dormant(t), {"W1.2", "W1.3"})

    def test_backing_up_prunes_what_was_planned_under_the_refuted_node(self):
        t = self.t(node(1, "confirmed"), node(2, "refuted", 1), node(3, parent=2),
                   node(4, parent=1))
        status, pruned = dfs_tree.effective(t)
        self.assertEqual(pruned, {"W1.3"})
        self.assertEqual([n["id"] for n in dfs_tree.frontier(t)], ["W1.4"])

    def test_every_live_node_confirmed_is_done(self):
        t = self.t(node(1, "confirmed"), node(2, "refuted", 1), node(3, parent=2),
                   node(4, "confirmed", 1))
        self.assertEqual(dfs_tree.status_of(t)[0], "done")

    def test_no_nodes_is_open_and_says_plan_it(self):
        self.assertIn("plan", dfs_tree.status_of(self.t())[1])

    def test_every_path_refuted_is_open_not_done(self):
        t = self.t(node(1, "refuted"))
        self.assertEqual(dfs_tree.status_of(t)[0], "open")

    def test_a_raise_blocks_until_an_answer_names_it(self):
        log = "- 2026-09-25T09:00:00Z · raise · W1.1\n  which?\n"
        t = self.t(node(1), log=log)
        self.assertEqual(dfs_tree.status_of(t)[0], "blocked")
        t = self.t(node(1), log=log + "- 2026-09-25T09:10:00Z · answer · 2026-09-25T09:00:00Z\n  this\n")
        self.assertEqual(dfs_tree.status_of(t)[0], "open")

    def test_a_correction_to_refuted_keeps_what_is_below_and_the_alternatives(self):
        # Siblings are the alternatives: refuting W1.1 is what makes W1.4 the way on. What is
        # below W1.1 stays live: the session that carries the correction out decides.
        t = self.t(node(1, "confirmed"), node(2, "confirmed", 1), node(3, parent=2),
                   node(4, "parked"),
                   log="- 2026-09-25T09:00:00Z · correct · W1.1 · refuted\n  wrong\n")
        status, pruned = dfs_tree.effective(t)
        self.assertEqual(status["W1.1"], "refuted")
        self.assertEqual((status["W1.2"], status["W1.3"]), ("confirmed", "open"))
        self.assertEqual(pruned, set())
        self.assertIn("corrected W1.1", dfs_tree.status_of(t)[1])

    def test_a_refuted_node_under_a_correction_still_cuts_what_is_below_it(self):
        t = self.t(node(1, "confirmed"), node(2, "confirmed", 1), node(3, "refuted", 2),
                   node(4, parent=3),
                   log="- 2026-09-25T09:00:00Z · correct · W1.1 · refuted\n  wrong\n")
        self.assertEqual(dfs_tree.effective(t)[1], {"W1.4"})

    def test_a_correction_to_confirmed_keeps_what_is_below(self):
        t = self.t(node(1, "refuted"), node(2, "confirmed", 1), node(3, parent=2),
                   log="- 2026-09-25T09:00:00Z · correct · W1.1 · confirmed\n  right\n")
        self.assertEqual(dfs_tree.effective(t)[1], set())

    def test_prunes_on_the_carrying_node_cuts_the_named_nodes_and_what_is_below_them(self):
        log = "- 2026-09-25T09:00:00Z · correct · W1.1 · refuted\n  wrong\n"
        t = self.t(node(1, "confirmed"), node(2, "confirmed", 1), node(3, parent=2),
                   node(4, parent=1), node(5, parent=1),
                   node(6, extra="Corrects: 2026-09-25T09:00:00Z\nPrunes: W1.2, W1.4\n"),
                   node(7, parent=None, extra="Corrects: 2026-09-25T09:00:00Z\nPrunes: W1.5\n"), log=log)
        status, pruned = dfs_tree.effective(t)
        # Every node that carries this correction out names its own cuts, and they add up.
        self.assertEqual(pruned, {"W1.2", "W1.3", "W1.4", "W1.5"})
        self.assertEqual(status["W1.1"], "refuted")
        self.assertEqual({n["id"] for n in dfs_tree.frontier(t)}, {"W1.6", "W1.7"})
        # W1.5 is live and open under a refuted node, so it holds the task open until a Prunes cuts it.
        without = self.t(*[n for n in (node(1, "confirmed"), node(5, parent=1))], log=log)
        self.assertEqual(dfs_tree.effective(without)[1], set())
        self.assertIn("not confirmed", dfs_tree.incomplete(without))

    def test_the_carrying_node_cannot_prune_itself_or_an_ancestor_of_itself(self):
        # W1.1 is refuted, the author corrects it to confirmed, and W1.2 (under it) carries that out.
        # Were W1.2 or its parent W1.3 cut by its own Prunes, the work would be pruned and the task would read as done.
        log = "- 2026-09-25T09:00:00Z · correct · W1.1 · confirmed\n  right\n"
        for prunes in ("W1.2", "W1.3", "W1.2, W1.3"):
            t = self.t(node(1, "refuted"), node(3, "confirmed", 1),
                       node(2, parent=3, extra="Corrects: 2026-09-25T09:00:00Z\nPrunes: %s\n" % prunes),
                       log=log)
            self.assertEqual(dfs_tree.effective(t)[1], set(), prunes)
            self.assertEqual({n["id"] for n in dfs_tree.frontier(t)}, {"W1.2"}, prunes)
            self.assertNotEqual(dfs_tree.status_of(t)[0], "done", prunes)
        # a node under it that is not on its own path is still cut
        t = self.t(node(1, "refuted"), node(3, "confirmed", 1), node(4, parent=3),
                   node(2, parent=3, extra="Corrects: 2026-09-25T09:00:00Z\nPrunes: W1.4, W1.2\n"),
                   log=log)
        self.assertEqual(dfs_tree.effective(t)[1], {"W1.4"})

    def test_a_prunes_line_counts_only_for_the_correction_its_node_carries_out(self):
        # Two corrections of W1.1: each carrier cuts only what it names, and only for its own timestamp.
        log = ("- 2026-09-25T09:00:00Z · correct · W1.1 · refuted\n  no\n"
               "- 2026-09-25T10:00:00Z · correct · W1.1 · confirmed\n  yes\n")
        t = self.t(node(1, "confirmed"), node(2, parent=1), node(3, parent=1),
                   node(4, parent=1, extra="Corrects: 2026-09-25T09:00:00Z\nPrunes: W1.2\n"),
                   node(5, parent=1, extra="Corrects: 2026-09-25T10:00:00Z\nPrunes: W1.3\n"), log=log)
        self.assertEqual(dfs_tree.effective(t)[1], {"W1.2", "W1.3"})
        t = self.t(node(1, "confirmed"), node(2, parent=1), node(3, parent=1),
                   node(4, parent=1, extra="Corrects: 2026-09-25T09:00:00Z\nPrunes: W1.2, W1.3\n"), log=log)
        self.assertEqual(dfs_tree.effective(t)[1], {"W1.2", "W1.3"})
        t = self.t(node(1, "confirmed"), node(2, parent=1), node(3, parent=1),
                   node(4, parent=1, extra="Corrects: 2026-09-25T10:00:00Z\nPrunes: W1.2\n"), log=log)
        self.assertEqual(dfs_tree.effective(t)[1], {"W1.2"})

    def test_an_open_node_left_under_a_corrected_refuted_node_holds_the_task_open(self):
        t = self.t(node(1, "confirmed"), node(2, parent=1),
                   log="- 2026-09-25T09:00:00Z · correct · W1.1 · refuted\n  wrong\n")
        self.assertEqual(dfs_tree.effective(t)[1], set())
        self.assertIn("not confirmed", dfs_tree.incomplete(t))

    def test_prunes_names_only_nodes_below_the_corrected_node(self):
        log = "- 2026-09-25T09:00:00Z · correct · W1.2 · refuted\n  wrong\n"
        t = self.t(node(1, "confirmed"), node(2, "confirmed", 1), node(3, parent=2),
                   node(4, parent=1),
                   node(5, parent=2, extra="Corrects: 2026-09-25T09:00:00Z\nPrunes: W1.4, W1.3\n"),
                   log=log)
        self.assertEqual(dfs_tree.effective(t)[1], {"W1.3"})

    def test_a_correction_to_confirmed_prunes_the_alternatives_taken_instead(self):
        t = self.t(node(1, "refuted"), node(2, "confirmed"), node(3, parent=2),
                   log="- 2026-09-25T09:00:00Z · correct · W1.1 · confirmed\n  it was right\n")
        status, pruned = dfs_tree.effective(t)
        self.assertEqual(status["W1.1"], "confirmed")
        self.assertEqual(pruned, {"W1.2", "W1.3"})

    def test_an_older_confirmed_line_on_a_node_already_confirmed_prunes_nothing(self):
        # Read as it always was: confirming what already stood confirmed only added words, so the
        # later siblings (one parked, one confirmed) stay as they were.
        t = self.t(node(1, "confirmed"), node(2, "parked"), node(3, "confirmed"),
                   node(4, parent=3),
                   log="- 2026-09-25T09:00:00Z · correct · W1.1 · confirmed\n  right\n")
        status, pruned = dfs_tree.effective(t)
        self.assertEqual((status["W1.1"], status["W1.2"], status["W1.3"]),
                         ("confirmed", "parked", "confirmed"))
        self.assertEqual(pruned, set())

    def test_a_correction_with_no_verdict_overrules_the_node_and_cuts_nothing_by_itself(self):
        # The one kind of correction: `correct <node>` and a directive. It reads refuted, even at a
        # node that stands confirmed, and nothing below it or beside it is cut until a node names it.
        t = self.t(node(1, "confirmed"), node(2, "confirmed", 1), node(3, "parked"),
                   log="- 2026-09-25T09:00:00Z · correct · W1.1\n  go another way\n")
        status, pruned = dfs_tree.effective(t)
        c = dfs_tree.corrections(t)[0]
        self.assertEqual((status["W1.1"], status["W1.3"], pruned), ("refuted", "parked", set()))
        self.assertEqual((c["disp"], c["done"]), ("refuted", False))
        self.assertNotIn("keeps", c)

    def test_a_correction_the_older_confirmed_way_still_needs_a_node_to_carry_it_out(self):
        # The older `confirmed` line at a node that already stood confirmed was once counted as done
        # at once. Nothing says that now: it is an ordinary correction until a node carries it out.
        t = self.t(node(1, "confirmed"), node(2, "confirmed", 1),
                   log="- 2026-09-25T09:00:00Z · correct · W1.1 · confirmed\n  yes\n")
        self.assertFalse(dfs_tree.corrections(t)[0]["done"])
        self.assertIn("corrected W1.1", dfs_tree.status_of(t)[1])

    def test_prunes_may_name_the_corrected_node_itself_but_not_the_carrier_or_its_ancestors(self):
        log = "- 2026-09-25T09:00:00Z · correct · W1.2\n  drop this and what is under it\n"
        t = self.t(node(1, "confirmed"), node(2, "confirmed", 1), node(3, "confirmed", 2),
                   node(4, parent=1, extra="Corrects: 2026-09-25T09:00:00Z\nPrunes: W1.2\n"), log=log)
        status, pruned = dfs_tree.effective(t)
        self.assertEqual(pruned, {"W1.2", "W1.3"})
        self.assertEqual({n["id"] for n in dfs_tree.frontier(t)}, {"W1.4"})
        # a carrier under the corrected node is on its lineage, so it cannot cut it
        t = self.t(node(1, "confirmed"), node(2, "confirmed", 1),
                   node(3, parent=2, extra="Corrects: 2026-09-25T09:00:00Z\nPrunes: W1.2\n"), log=log)
        self.assertEqual(dfs_tree.effective(t)[1], set())

    def test_confirming_after_an_earlier_refute_correction_still_prunes(self):
        t = self.t(node(1, "confirmed"), node(2, "confirmed"),
                   log="- 2026-09-25T09:00:00Z · correct · W1.1 · refuted\n  no\n"
                       "- 2026-09-25T10:00:00Z · correct · W1.1 · confirmed\n  yes after all\n")
        self.assertEqual(dfs_tree.effective(t)[1], {"W1.2"})

    def test_parked_alternatives_and_their_plans_do_not_hold_the_task_open(self):
        t = self.t(node(1, "confirmed"), node(2, "parked"), node(3, parent=2))
        self.assertEqual(dfs_tree.dormant(t), {"W1.2", "W1.3"})
        self.assertEqual(dfs_tree.frontier(t), [])
        self.assertEqual(dfs_tree.status_of(t)[0], "done")
        self.assertIn("W1.3 [dormant]", " ".join(dfs_tree.outline(t)))

    def test_only_parked_is_not_done(self):
        t = self.t(node(1, "refuted"), node(2, "parked"))
        self.assertIn("unpark", dfs_tree.status_of(t)[1])

    def test_a_tree_a_session_completed_waits_for_its_review(self):
        log = ("- 2026-09-25T09:00:00Z · session · work\n"
               "- 2026-09-25T09:10:00Z · end · work · ok\n")
        t = self.t(node(1, "confirmed"), log=log)
        self.assertEqual(dfs_tree.status_of(t), ("open",
                         "the tree is complete; the implementation review is due"))
        t = self.t(node(1, "confirmed"), log=log + "- 2026-09-25T09:20:00Z · review · ok\n")
        self.assertEqual(dfs_tree.status_of(t)[0], "done")

    def test_a_review_issues_with_nothing_behind_it_does_not_hold_the_task_open(self):
        # W116, 2026-10-28: each review logged `ok` and then `issues` ("none: no node added,
        # no raise"), and the task stayed open on the second with nothing to fix.
        work = ("- 2026-09-25T09:00:00Z · session · work\n"
                "- 2026-09-25T09:10:00Z · end · work · ok\n")
        ok = "- 2026-09-25T09:20:00Z · review · ok\n  a comment reads oddly\n"
        issues = "- 2026-09-25T09:20:01Z · review · issues\n  none: no node added, no raise\n"
        done = self.t(node(1, "confirmed"), log=work + ok + issues)
        self.assertEqual(dfs_tree.status_of(done)[0], "done")
        self.assertFalse(dfs_tree.review_due(done))
        # An `issues` alone, with no node and no raise, is no more than that.
        self.assertEqual(dfs_tree.status_of(self.t(node(1, "confirmed"), log=work + issues))[0], "done")
        # The author's accept after it is still done.
        accepted = work + ok + issues + "- 2026-09-25T09:40:00Z · accept\n"
        self.assertEqual(dfs_tree.status_of(self.t(node(1, "confirmed"), log=accepted))[0], "done")

    def test_a_review_issues_that_added_a_node_or_raise_still_opens_the_task(self):
        work = ("- 2026-09-25T09:00:00Z · session · work\n"
                "- 2026-09-25T09:10:00Z · end · work · ok\n")
        ok = "- 2026-09-25T09:20:00Z · review · ok\n"
        issues = "- 2026-09-25T09:20:01Z · review · issues\n  W1.2: a bug\n"
        t = self.t(node(1, "confirmed"), node(2, parent=1), log=work + ok + issues)
        self.assertEqual(dfs_tree.status_of(t), ("open", "current node W1.2 · step 2"))
        raised = work + ok + issues + "- 2026-09-25T09:20:02Z · raise · W1.1\n  which?\n"
        t = self.t(node(1, "confirmed"), log=raised)
        self.assertEqual(dfs_tree.status_of(t)[0], "blocked")
        # Its fix completes the tree again: a review is due, as after any work.
        fixed = (work + ok + issues + "- 2026-09-25T09:30:00Z · session · work\n"
                 "- 2026-09-25T09:35:00Z · end · work · ok\n")
        t = self.t(node(1, "confirmed"), node(2, "confirmed", 1), log=fixed)
        self.assertEqual(dfs_tree.status_of(t)[1], "the tree is complete; the implementation review is due")

    def test_an_accept_no_longer_holds_once_a_node_is_open_again(self):
        # The merge of an accepted item reopens it with a node, which writes no log entry.
        log = "- 2026-09-25T09:20:00Z · accept\n"
        self.assertTrue(dfs_tree.accepted(self.t(node(1, "confirmed"), log=log)))
        t = self.t(node(1, "confirmed"), node(2, parent=1), log=log)
        self.assertFalse(dfs_tree.accepted(t))

    def test_a_finished_task_whose_branch_is_held_is_unmerged_and_still_done(self):
        # W241: the app said "done" while the code was only on its branch. The status stays
        # `done` (the runner reads it); `unmerged` is what the app says instead.
        done = self.t(node(1, "confirmed"))
        unfinished = self.t(node(1, "confirmed"), node(2, parent=1))
        with mock.patch.object(dfs_paths, "worktree", lambda task: None):
            self.assertFalse(dfs_tree.unmerged(done))
            self.assertEqual(dfs_tree.status_of(done), ("done", "every live node confirmed"))
        with mock.patch.object(dfs_paths, "worktree", lambda task: Path("/tmp/wt")):
            self.assertTrue(dfs_tree.unmerged(done))
            self.assertEqual(dfs_tree.status_of(done)[0], "done")
            self.assertIn("its branch is not merged yet", dfs_tree.status_of(done)[1])
            self.assertFalse(dfs_tree.unmerged(unfinished))      # not finished: open, not unmerged

    def test_an_accept_takes_a_complete_tree_without_its_review(self):
        # W13, 2026-09-28: the author accepted a complete tree whose review was due,
        # and the task still read review-due, so the runner would have reviewed the
        # code the accept had just taken as it is.
        log = ("- 2026-09-25T09:00:00Z · session · work\n"
               "- 2026-09-25T09:10:00Z · end · work · ok\n"
               "- 2026-09-25T09:20:00Z · accept\n")
        t = self.t(node(1, "confirmed"), log=log)
        self.assertFalse(dfs_tree.review_due(t))
        self.assertEqual(dfs_tree.status_of(t),
                         ("done", "every live node confirmed, and accepted by the author"))
        # Work after the accept is code nobody has seen: the review is due again.
        later = log + ("- 2026-09-25T09:30:00Z · session · work\n"
                       "- 2026-09-25T09:40:00Z · end · work · ok\n")
        t = self.t(node(1, "confirmed"), log=later)
        self.assertTrue(dfs_tree.review_due(t))

    def test_a_review_reopens_the_task_by_adding_an_open_node(self):
        log = ("- 2026-09-25T09:00:00Z · session · work\n"
               "- 2026-09-25T09:10:00Z · end · work · ok\n"
               "- 2026-09-25T09:20:00Z · review · issues\n  W1.2: a bug\n")
        t = self.t(node(1, "confirmed"), node(2, parent=1, extra="Approach: fix the bug\n"), log=log)
        self.assertEqual(dfs_tree.status_of(t), ("open", "current node W1.2 · step 2"))
        self.assertFalse(dfs_tree.open_raises(t))

    def test_an_answer_reopens_the_task_until_a_work_session_acts_on_it(self):
        log = ("- 2026-09-25T09:00:00Z · session · work\n"
               "- 2026-09-25T09:10:00Z · end · work · ok\n"
               "- 2026-09-25T09:11:00Z · raise · W1.1\n  which way?\n"
               "- 2026-09-25T09:12:00Z · answer · 2026-09-25T09:11:00Z\n  a\n")
        t = self.t(node(1, "confirmed"), log=log)
        self.assertEqual(dfs_tree.status_of(t)[1],
                         "the author answered the raise of 2026-09-25T09:11:00Z — act on it first")
        self.assertFalse(dfs_tree.review_due(t))
        # A session that hit the limit has not acted on it: still work, still no review.
        limited = log + ("- 2026-09-25T09:20:00Z · session · work\n"
                         "- 2026-09-25T09:20:05Z · end · work · limit\n")
        t = self.t(node(1, "confirmed"), log=limited)
        self.assertIn("act on it first", dfs_tree.status_of(t)[1])
        self.assertFalse(dfs_tree.review_due(t))
        acted = limited + ("- 2026-09-25T09:30:00Z · session · work\n"
                           "- 2026-09-25T09:40:00Z · end · work · ok\n")
        t = self.t(node(1, "confirmed"), node(2, "confirmed", 1), log=acted)
        self.assertEqual(dfs_tree.status_of(t)[1],
                         "the tree is complete; the implementation review is due")
        accepted = log + "- 2026-09-25T09:13:00Z · accept\n"
        self.assertFalse(dfs_tree.unacted_answers(self.t(node(1, "confirmed"), log=accepted)))

    def test_a_backtrack_withdraws_the_node_and_below_and_is_redone_beside_it(self):
        log = ("- 2026-09-25T09:00:00Z · session · work\n"
               "- 2026-09-25T09:10:00Z · end · work · ok\n"
               "- 2026-09-25T09:20:00Z · backtrack · W1.2\n  evidence is one run\n")
        chain = (node(1, "confirmed"), node(2, "confirmed", 1), node(3, "confirmed", 2))
        t = self.t(*chain, log=log)
        status, pruned = dfs_tree.effective(t)
        self.assertEqual(pruned, {"W1.2", "W1.3"})
        self.assertEqual(status["W1.1"], "confirmed")
        self.assertEqual(dfs_tree.status_of(t),
                         ("open", "the critic backtracked to W1.2 — redo it first"))
        self.assertFalse(dfs_tree.review_due(t))
        self.assertEqual(dfs_tree.sessions_since_author(t), 1)  # a critic is not the author
        redo = node(4, parent=1, extra="Corrects: 2026-09-25T09:20:00Z\n")
        t = self.t(*chain, redo, log=log)
        self.assertEqual([n["id"] for n in dfs_tree.frontier(t)], ["W1.4"])
        self.assertTrue(dfs_tree.corrections(t)[0]["done"])

    def test_the_node_carrying_a_correction_out_is_not_cut_by_it(self):
        log = "- 2026-09-25T09:00:00Z · correct · W1.1 · confirmed\n  go deeper\n"
        t = self.t(node(1, "refuted"), node(2, "confirmed", 1),
                   node(3, parent=1, extra="Corrects: 2026-09-25T09:00:00Z\n"), log=log)
        status, pruned = dfs_tree.effective(t)
        self.assertEqual(pruned, set())
        self.assertEqual([n["id"] for n in dfs_tree.frontier(t)], ["W1.3"])
        self.assertTrue(dfs_tree.corrections(t)[0]["done"])

    def test_sessions_count_from_the_author_and_the_critic(self):
        log = "".join("- 2026-09-25T09:%02d:00Z · session · work\n" % i for i in range(3))
        log += "- 2026-09-25T09:10:00Z · session · critic\n"
        log += "- 2026-09-25T09:11:00Z · session · work\n"
        t = self.t(node(1), log=log)
        self.assertEqual(dfs_tree.sessions_since_author(t), 4)
        self.assertEqual(dfs_tree.sessions_since_critic(t), 1)

    def test_render_round_trips_and_keeps_what_it_does_not_understand(self):
        text = task(node(1, extra="Evidence:\n- for: x\nsomething freeform\n"),
                    "- 2026-09-25T09:00:00Z · raise · W1.1\n  first\nunindented\n")
        t = dfs_tree.parse(text, "W1")
        again = dfs_tree.render(t)
        self.assertIn("something freeform", again)
        self.assertIn("unindented", again)
        self.assertEqual(dfs_tree.render(dfs_tree.parse(again, "W1")), again)


class Digest(unittest.TestCase):
    """`digest` is what a session carries on from: live open nodes whole, the rest one line."""

    def t(self, *nodes, log="", archive=""):
        t = dfs_tree.parse(task("".join(nodes), log), "W1")
        return dfs_tree.with_archive(t, archive) if archive else t

    def test_an_open_node_is_whole_and_a_settled_one_is_its_determination_alone(self):
        done = node(1, "confirmed", extra="Approach: read the long way round\nDetermination: it worked")
        t = self.t(done, node(2, parent=1, extra="Approach: do the next thing"))
        d = dfs_tree.digest(t)
        self.assertIn("Make it work.", d)
        self.assertIn("- W1.1 [confirmed] step 1 — it worked", d)
        self.assertNotIn("read the long way round", d)
        self.assertIn("### W1.2 · step 2", d)
        self.assertIn("Approach: do the next thing", d)

    def test_a_parked_a_dormant_and_a_pruned_node_are_one_line_each(self):
        t = self.t(node(1, "confirmed"), node(2, "parked", 1, "Approach: the other way"),
                   node(3, parent=2, extra="Approach: under the parked one"),
                   node(4, "refuted", 1), node(5, parent=4, extra="Approach: under the refuted one"),
                   node(6, parent=1, extra="Approach: the live one"))
        d = dfs_tree.digest(t)
        for line in ("- W1.2 [parked] step 2 · Parent: W1.1", "- W1.3 [dormant] step 3 · Parent: W1.2",
                     "- W1.4 [refuted] step 4 · Parent: W1.1", "- W1.5 [pruned] step 5 · Parent: W1.4"):
            self.assertIn(line, d)
        for gone in ("the other way", "under the parked one", "under the refuted one"):
            self.assertNotIn(gone, d)
        self.assertIn("Approach: the live one", d)

    def test_the_log_section_is_left_out_and_the_other_sections_are_kept(self):
        text = task(node(1, "confirmed"), "- 2026-01-01T00:00:00Z · session · work\n")
        text = text.replace("## Tree", "## Background\n\nWhy it is so.\n\n## Tree")
        d = dfs_tree.digest(dfs_tree.parse(text, "W1"))
        self.assertIn("## Background\n\nWhy it is so.", d)
        self.assertNotIn("session · work", d)

    def test_a_shelved_field_comes_back_whole_from_node_text_but_not_in_the_digest(self):
        stubbed = node(1, "confirmed", extra="Approach: archived.\nDetermination: It held (archived.)")
        archive = ("**W1.1 Approach**: the full approach\n"
                   "**W1.1 Determination**: It held, on every case\n")
        t = self.t(stubbed, archive=archive)
        self.assertIn("Approach: the full approach", dfs_tree.node_text(dfs_tree.by_id(t)["W1.1"]))
        self.assertIn("Determination: It held, on every case", dfs_tree.node_text(dfs_tree.by_id(t)["W1.1"]))
        self.assertNotIn("the full approach", dfs_tree.digest(t))

    def test_a_long_determination_is_cut_in_the_digest_and_whole_in_show(self):
        det = "Confirmed: " + "word " * 100 + "end."
        t = self.t(node(1, "confirmed", extra="Determination: %s\n" % det))
        line = [l for l in dfs_tree.digest(t).splitlines() if l.startswith("- W1.1")][0]
        self.assertTrue(line.endswith(" …"))
        self.assertLess(len(line), 300)
        self.assertIn("end.", dfs_tree.node_text(dfs_tree.by_id(t)["W1.1"]))

    def test_the_digest_of_a_long_settled_task_is_a_fraction_of_the_file(self):
        body = "x " * 400
        nodes = [node(1, "confirmed", extra="Approach: %s\nDetermination: ok" % body)]
        nodes += [node(n, "confirmed", n - 1, "Approach: %s\nDetermination: ok" % body) for n in range(2, 9)]
        nodes.append(node(9, parent=8, extra="Approach: next"))
        text = task("".join(nodes))
        self.assertLess(len(dfs_tree.digest(dfs_tree.parse(text, "W1"))), len(text) // 4)


class InARepo(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / ".dfs" / "items").mkdir(parents=True)
        (self.root / ".dfs" / "ROADMAP.md").write_text("# Roadmap\n")
        self._wr = dfs_paths.work_root
        dfs_paths.work_root = lambda: self.root
        subprocess.run("git init -q -b master", shell=True, cwd=self.root, check=True)

    def tearDown(self):
        dfs_paths.work_root = self._wr
        shutil.rmtree(self.root, ignore_errors=True)

    def write(self, text):
        (self.root / ".dfs" / "items" / "W1.md").write_text(text)

    def commit(self):
        subprocess.run("git add -A && git -c user.name=t -c user.email=t@t commit -qm x",
                       shell=True, cwd=self.root, check=True)


class ReadScope(InARepo):
    def test_inside_the_scope_a_task_is_parsed_once_and_outside_it_every_time(self):
        self.write(task())
        self.assertIsNot(dfs_tree.load("W1"), dfs_tree.load("W1"))
        with dfs_tree.read_scope():
            first = dfs_tree.load("W1")
            self.assertIs(first, dfs_tree.load("W1"))
            with dfs_tree.read_scope():       # a nested scope shares the outer one
                self.assertIs(first, dfs_tree.load("W1"))
            self.assertIs(first, dfs_tree.load("W1"))
        self.assertIsNot(first, dfs_tree.load("W1"))

    def test_a_scope_ends_with_its_block_so_the_next_read_sees_the_file_again(self):
        self.write(task())
        with dfs_tree.read_scope():
            self.assertEqual(len(dfs_tree.load("W1")["nodes"]), 0)
        self.write(task(node(1)))
        self.assertEqual(len(dfs_tree.load("W1")["nodes"]), 1)

    def test_another_thread_does_not_see_the_scope(self):
        import threading
        self.write(task())
        seen = []
        with dfs_tree.read_scope():
            mine = dfs_tree.load("W1")
            t = threading.Thread(target=lambda: seen.append(dfs_tree.load("W1")))
            t.start(); t.join()
        self.assertIsNot(seen[0], mine)

    def test_inside_the_scope_effective_and_status_are_worked_out_once_per_tree(self):
        self.write(task(node(1)))
        with dfs_tree.read_scope():
            t = dfs_tree.load("W1")
            self.assertIs(dfs_tree.effective(t), dfs_tree.effective(t))
            self.assertIs(dfs_tree.status_of(t), dfs_tree.status_of(t))
            self.assertEqual(dfs_tree.effective(t), dfs_tree._effective(t))
            self.assertEqual(dfs_tree.status_of(t), dfs_tree._status_of(t))
        t = dfs_tree.load("W1")
        self.assertIsNot(dfs_tree.effective(t), dfs_tree.effective(t))      # outside it, afresh every time

    def test_a_tree_the_scope_did_not_load_is_never_kept(self):
        self.write(task(node(1)))
        with dfs_tree.read_scope():
            dfs_tree.load("W1")
            other = dfs_tree.parse((self.root / ".dfs" / "items" / "W1.md").read_text(), "W1")
            self.assertIsNot(dfs_tree.effective(other), dfs_tree.effective(other))

    def test_inside_the_scope_a_worktree_is_looked_for_once(self):
        with dfs_tree.read_scope():
            self.assertIsNone(dfs_paths.worktree("W1"))
            (self.root / ".dfs" / "worktrees" / "W1" / ".git").mkdir(parents=True)
            self.assertIsNone(dfs_paths.worktree("W1"))                  # the scope's answer stands
        self.assertIsNotNone(dfs_paths.worktree("W1"))                   # a later read looks again


class NewTask(InARepo):
    def test_the_next_id_is_one_past_the_highest_and_the_words_go_in_unchanged(self):
        self.write(task())
        self.assertEqual(dfs_tree.next_task_id(), "W2")
        got = dfs_tree.create_task("  Cache   the lookups ", "Done is: hits above 90%.\nBecause the p99 hurts.")
        self.assertEqual(got, "W2")
        t = dfs_tree.load("W2")
        self.assertIn("Done is: hits above 90%.\nBecause the p99 hurts.", (self.root / ".dfs" / "items" / "W2.md").read_text())
        self.assertEqual(dfs_tree.by_id(t), {})       # no first steps: nodes are added after
        self.assertEqual(dfs_tree.next_task_id(), "W3")

    def test_an_id_committed_only_on_another_branch_is_not_handed_out_again(self):
        self.write(task())
        self.commit()
        # a task captured on another task's branch: not on disk here, not on this branch
        git = lambda c: subprocess.run(c, shell=True, cwd=self.root, check=True, capture_output=True)
        git("git checkout -q -b dfs/W1")
        (self.root / ".dfs" / "items" / "W5.md").write_text(task().replace("W1", "W5"))
        self.commit()
        git("git checkout -q master")
        self.assertFalse((self.root / ".dfs" / "items" / "W5.md").exists())
        self.assertEqual(dfs_tree.next_task_id(), "W6")

    def test_a_task_with_no_goal_is_still_a_task(self):
        got = dfs_tree.create_task("Just a name")
        self.assertIn("Just a name", (self.root / ".dfs" / "items" / (got + ".md")).read_text())
        self.assertEqual(dfs_tree.by_id(dfs_tree.load(got)), {})

    def test_a_task_made_as_a_draft_is_logged_one(self):
        got = dfs_tree.create_task("Later, maybe", draft=True)
        t = dfs_tree.load(got)
        self.assertEqual([e["kind"] for e in t["log"]], ["draft"])
        self.assertTrue(dfs_tree.is_draft(t))
        self.assertFalse(dfs_tree.is_draft(dfs_tree.load(dfs_tree.create_task("Now"))))

    def test_the_ux_option_is_the_later_of_ux_and_noux(self):
        got = dfs_tree.create_task("Screens")
        self.assertFalse(dfs_tree.is_ux(dfs_tree.load(got)))
        dfs_tree.append_log(got, "ux")
        self.assertTrue(dfs_tree.is_ux(dfs_tree.load(got)))
        dfs_tree.append_log(got, "noux")
        self.assertFalse(dfs_tree.is_ux(dfs_tree.load(got)))

    def test_what_is_not_a_task_is_refused(self):
        self.write(task())
        for bad in (dict(name=""), dict(name="x", task="W1"), dict(name="x", task="nope")):
            with self.assertRaises(ValueError):
                dfs_tree.create_task(bad["name"], task=bad.get("task"))


class AppendLog(InARepo):
    def test_timestamps_are_unique_and_later_than_everything(self):
        self.write(task(node(1), "- 2099-01-01T00:00:00Z · session · work\n"))
        a = dfs_tree.append_log("W1", "raise", ["W1.1"], "q")
        b = dfs_tree.append_log("W1", "critic", ["ok"])
        self.assertEqual(a, "2099-01-01T00:00:01Z")
        self.assertEqual(b, "2099-01-01T00:00:02Z")

    def test_a_review_issues_with_no_node_and_no_raise_behind_it_is_refused(self):
        # W116, 2026-10-28: the reviewer logged `ok` and then `issues` ("none: no node added").
        self.write(task(node(1, "confirmed")))
        dfs_tree.append_log("W1", "review", ["ok"], "a comment reads oddly")
        with self.assertRaises(ValueError) as cm:
            dfs_tree.append_log("W1", "review", ["issues"], "none: no node added, no raise")
        self.assertIn("the verdict is `ok`", str(cm.exception))
        self.assertEqual([e["args"] for e in dfs_tree.load("W1")["log"] if e["kind"] == "review"], [["ok"]])

    def test_a_review_issues_with_an_open_node_or_a_raise_behind_it_is_logged(self):
        self.write(task(node(1, "confirmed") + node(2, parent=1)))
        dfs_tree.append_log("W1", "review", ["issues"], "W1.2: a bug")
        self.write(task(node(1, "confirmed")))
        dfs_tree.append_log("W1", "raise", ["W1.1"], "which way?")
        dfs_tree.append_log("W1", "review", ["issues"], "W1.1: a finding")
        # Both are logged: the log file is separate from the task file, so rewriting the
        # task file does not drop the first entry.
        self.assertEqual([e["args"] for e in dfs_tree.load("W1")["log"] if e["kind"] == "review"],
                         [["issues"], ["issues"]])

    def test_an_unknown_kind_is_refused(self):
        self.write(task())
        with self.assertRaises(ValueError):
            dfs_tree.append_log("W1", "assume")

    def test_a_new_entry_goes_to_the_log_file_and_load_still_counts_it_with_the_old_ones(self):
        old = ("- 2026-09-25T09:00:00Z · session · work\n"
               "- 2026-09-25T09:03:00Z · raise · W1.1\n  which?\n")
        self.write(task(node(1), old))
        part = self.root / ".dfs/items/W1.md"
        before = part.read_text()
        ts = dfs_tree.append_log("W1", "answer", ["2026-09-25T09:03:00Z"], "this")
        self.assertEqual(part.read_text(), before)   # a plain read of the task shows no new entry
        log = (self.root / ".dfs/items/W1.log.md").read_text()
        self.assertIn("%s · answer" % ts, log)
        self.assertNotIn("09:00:00Z", log)            # the old entries stay where they were
        t = dfs_tree.load("W1")
        self.assertEqual([e["kind"] for e in t["log"]], ["session", "raise", "answer"])
        self.assertEqual(dfs_tree.open_raises(t), [])
        self.assertEqual(dfs_tree.part_of("W1.log.md"), None)   # not a task part
        self.assertEqual(dfs_tree.part_tags("W1"), [""])

    def test_log_given_a_node_id_writes_to_its_task_and_one_the_task_lacks_is_refused(self):
        self.write(task(node(1), "- 2026-09-25T09:03:00Z · raise · W1.1\n  which?\n"))
        err = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO("this")), contextlib.redirect_stderr(err), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(dfs_tree.main(["tree.py", "log", "W1.1", "answer", "2026-09-25T09:03:00Z"]), 0)
        self.assertIn("W1.1 is a node id; logging to its task W1", err.getvalue())
        t = dfs_tree.load("W1")
        self.assertEqual([e["kind"] for e in t["log"]], ["raise", "answer"])
        self.assertEqual(dfs_tree.open_raises(t), [])
        for target, msg in (("W1.9", "W1 has no node W1.9"), ("W7.1", "W7")):
            err = io.StringIO()
            with mock.patch.object(sys, "stdin", io.StringIO("x")), contextlib.redirect_stderr(err):
                self.assertEqual(dfs_tree.main(["tree.py", "log", target, "answer", "2026-09-25T09:03:00Z"]), 2)
            self.assertIn(msg, err.getvalue())
        self.assertEqual(len(dfs_tree.load("W1")["log"]), 2)

    def test_a_task_with_no_log_file_reads_as_before_and_a_new_part_has_no_log_section(self):
        self.write(task(node(1), "- 2026-09-25T09:00:00Z · session · work\n"))
        self.assertEqual(len(dfs_tree.load("W1")["log"]), 1)
        self.assertNotIn("## Log", dfs_tree.new_part("W1", "fx"))
        got = dfs_tree.create_task("fresh")
        self.assertNotIn("## Log", (self.root / ".dfs/items" / (got + ".md")).read_text())


class IssuesNameAFinding(InARepo):
    """25 of 97 `review · issues` and 4 of 14 `critic · issues` entries in the real logs
    named no node, so the verdict read as a finding that was not."""

    def test_an_issues_verdict_with_no_node_is_refused(self):
        self.write(task(node(1)))
        for kind in ("review", "critic"):
            for body in ("", "none", "No nodes added, no backtrack, nothing raised.",
                         "a finding", "kiro2.24 probed", "v2.5 is out", "W2.1 is another task's"):
                with self.assertRaises(ValueError, msg="%s %r" % (kind, body)):
                    dfs_tree.append_log("W1", kind, ["issues"], body)
        self.assertNotIn("issues", (dfs_paths.items() / "W1.md").read_text().split("## Log")[-1])

    def test_an_issues_verdict_naming_a_node_or_ok_with_none_is_written(self):
        self.write(task(node(1)))
        dfs_tree.append_log("W1", "review", ["issues"], "W1.2 · Fix: the guard is missing.")
        dfs_tree.append_log("W1", "critic", ["issues"], "backtrack W1.1: its evidence is false.")
        dfs_tree.append_log("W1", "critic", ["ok"], "none")
        dfs_tree.append_log("W1", "review", ["ok"])
        dfs_tree.append_log("W1", "review", ["issues"], "W1@fx.3 · Fix: on a branch.")


class CompactNote(InARepo):
    """The briefing says how much Log could move to the archive, once it is worth a line."""

    def test_old_log_is_offered_for_compaction_and_a_short_one_is_not(self):
        old = "".join("- 2026-09-25T09:%02d:00Z · raise · W1.1\n  %s\n" % (i, "q" * 600)
                      for i in range(20))
        late = "- 2026-09-26T09:00:00Z · answer · 2026-09-25T09:00:00Z\n  go\n"
        self.write(task(node(1), old + late))
        note = dfs_state._size_note("W1", dfs_paths.items() / "W1.md")
        self.assertIn("`tree.py compact W1`", note)
        self.write(task(node(1), "- 2026-09-25T09:00:00Z · raise · W1.1\n  q\n" + late))
        self.assertNotIn("compact", dfs_state._size_note("W1", dfs_paths.items() / "W1.md"))


class AtomicWrites(InARepo):
    """A rewrite of a task file is a temp file renamed over it, so a process killed in the
    middle leaves the old text: on 2026-10-23 a kill between `write_text`'s truncate and
    its write left W118's task file empty, and the briefing read it as a task to plan."""
    LOG = ("- 2026-09-25T09:00:00Z · session · work\n"
           "- 2026-09-25T09:03:00Z · raise · W1.1\n  which?\n"
           "- 2026-09-25T09:04:00Z · answer · 2026-09-25T09:03:00Z\n  this\n"
           "- 2026-09-25T09:05:00Z · session · work\n")

    def files(self):
        return {p: p.read_bytes() for p in (self.root / ".dfs").rglob("*") if p.is_file()}

    def test_a_temp_file_a_killed_write_left_is_swept_by_the_next_write_once_it_is_stale(self):
        self.write(task(node(1, "open", extra="Approach: go on\n"), self.LOG))
        items = self.root / ".dfs" / "items"
        old, fresh = items / ".W1.log.md.abcd1234", items / ".W1.log.md.wxyz5678"
        other = items / ".W2.log.md.abcd1234"
        for f in (old, fresh, other):
            f.write_text("half")
        long_ago = time.time() - 2 * dfs_paths.STALE_TEMP
        os.utime(old, (long_ago, long_ago))
        os.utime(other, (long_ago, long_ago))
        dfs_tree.append_log("W1", "critic", ["ok"])
        self.assertFalse(old.exists())      # stale, and of this file
        self.assertTrue(fresh.exists())     # may be another writer's, still at work
        self.assertTrue(other.exists())     # another file's

    def test_a_rewrite_cut_off_before_its_rename_leaves_every_file_as_it_was(self):
        ops = {
            "compact": lambda: dfs_tree.compact("W1"),
            "shelve": lambda: dfs_tree.shelve("W1"),
            "append_log": lambda: dfs_tree.append_log("W1", "critic", ["ok"]),
            "edit_task": lambda: dfs_tree.edit_task("W1", "renamed", "A new goal."),
            "delete_node": lambda: dfs_tree.delete_node("W1", "W1.2"),
            "edit_node": lambda: dfs_tree.edit_node("W1", "W1.2", "retitled", "another way"),
            "start_node": lambda: dfs_tree.start_node("W1", "W1.2"),
            "add_node": lambda: dfs_tree.add_node("W1", "one more"),
        }
        for name, op in ops.items():
            with self.subTest(name):
                self.write(task(node(1, "confirmed", extra="Approach: cut it\nDetermination: yes\n")
                                + node(2, "open", extra="Approach: go on\n"), self.LOG))
                before = self.files()
                with mock.patch("os.replace", side_effect=OSError("killed")):
                    with self.assertRaises(OSError):
                        op()
                self.assertEqual(self.files(), before)

    def test_the_rewritten_file_keeps_its_mode(self):
        p = self.root / ".dfs" / "items" / "W1.md"
        self.write(task(node(1)))
        p.chmod(0o640)
        dfs_tree.add_node("W1", "one more")
        self.assertEqual(p.stat().st_mode & 0o777, 0o640)
        self.assertIn("one more", p.read_text())
        made = dfs_tree.create_task("fresh")
        umask = os.umask(0)
        os.umask(umask)
        self.assertEqual((p.parent / (made + ".md")).stat().st_mode & 0o777, 0o666 & ~umask)


class Check(InARepo):
    def problems(self, text):
        return dfs_check.check_shape("W1", text)

    def test_a_parent_naming_the_task_is_a_child_of_the_task(self):
        text = task("### W1.1 · step 1\nParent: W1\nStatus: open\n\n" + node(2, parent=1))
        self.assertEqual(self.problems(text), [])
        t = dfs_tree.parse(text, "W1")
        self.assertEqual([nd["id"] for nd in dfs_tree.children(t, None)], ["W1.1"])
        self.assertEqual([nd["id"] for nd in dfs_tree.descendants(t, None)], ["W1.1", "W1.2"])
        self.assertIn("Parent: W1\n", dfs_tree.render(t))   # read as the task, kept as written
        for other in ("W2", "W1.9", "W11"):   # another task, or a node that is not there
            bad = task("### W1.1 · step 1\nParent: %s\nStatus: open\n" % other)
            self.assertEqual(self.problems(bad),
                             ["W1.1 names Parent %s, which does not exist" % other])

    def test_a_backtrack_names_a_node_and_a_node_may_carry_it_out(self):
        good = task(node(1, "confirmed") + node(2, parent=None, extra="Corrects: 2026-09-25T09:00:00Z\n"),
                    "- 2026-09-25T09:00:00Z · backtrack · W1.1\n  thin\n")
        self.assertEqual(self.problems(good), [])
        bad = task(node(1, "confirmed"), "- 2026-09-25T09:00:00Z · backtrack · W1.9\n  x\n")
        self.assertIn("the backtrack at 2026-09-25T09:00:00Z names no node",
                      " | ".join(self.problems(bad)))

    def test_prunes_goes_with_a_correction_and_names_nodes_below_the_corrected_one(self):
        log = "- 2026-09-25T09:00:00Z · correct · W1.1 · refuted\n  no\n"
        base = node(1, "confirmed") + node(2, "confirmed", 1) + node(3, "confirmed")
        def carrier(prunes, corrects="Corrects: 2026-09-25T09:00:00Z\n"):
            return task(base + node(4, extra=corrects + "Prunes: %s\n" % prunes), log)
        self.assertEqual(self.problems(carrier("W1.2")), [])
        self.assertEqual(self.problems(carrier("W1.2, W1.2")), [])
        found = lambda text: " | ".join(self.problems(text))
        self.assertIn("W1.9, which does not exist", found(carrier("W1.9")))
        self.assertIn("W1.3, which is neither W1.1", found(carrier("W1.3")))
        self.assertIn("has no Corrects", found(carrier("W1.2", corrects="")))
        self.assertIn("not an author's correction", found(task(
            base + node(4, extra="Corrects: 2026-09-25T09:00:00Z\nPrunes: W1.2\n"),
            "- 2026-09-25T09:00:00Z · backtrack · W1.1\n  thin\n")))

    def test_prunes_may_name_the_corrected_node_itself(self):
        # The briefing tells a session it may cut the overruled node with everything under it.
        log = "- 2026-09-25T09:00:00Z · correct · W1.1 · refuted\n  no\n"
        base = node(1, "confirmed") + node(2, "confirmed", 1)
        found = lambda text: " | ".join(self.problems(text))
        for prunes in ("W1.1", "W1.1, W1.2"):
            good = task(base + node(3, extra="Corrects: 2026-09-25T09:00:00Z\nPrunes: %s\n" % prunes), log)
            self.assertEqual(self.problems(good), [], prunes)
        # a node under the corrected one that carries the correction out is below it: N is its ancestor
        under = task(base + node(3, parent=2, extra="Corrects: 2026-09-25T09:00:00Z\nPrunes: W1.1\n"), log)
        self.assertIn("W1.3 says Prunes W1.1, which is an ancestor of it", found(under))
        # a node that is neither the corrected one nor below it is still refused
        other = task(base + node(3) + node(4, extra="Corrects: 2026-09-25T09:00:00Z\nPrunes: W1.3\n"), log)
        self.assertIn("W1.3, which is neither W1.1", found(other))

    def test_prunes_refuses_the_carrying_node_itself_and_its_ancestors(self):
        log = "- 2026-09-25T09:00:00Z · correct · W1.1 · confirmed\n  right\n"
        base = node(1, "refuted") + node(2, parent=1)
        def carrier(prunes):
            return task(base + node(3, parent=2, extra="Corrects: 2026-09-25T09:00:00Z\nPrunes: %s\n" % prunes), log)
        found = lambda text: " | ".join(self.problems(text))
        self.assertIn("W1.3 says Prunes W1.3, which is itself", found(carrier("W1.3")))
        self.assertIn("W1.3 says Prunes W1.2, which is an ancestor of it", found(carrier("W1.2")))
        self.assertIn("cannot cut itself or an ancestor", found(carrier("W1.2, W1.3")))
        other = task(base + node(3, parent=2, extra="Corrects: 2026-09-25T09:00:00Z\n") + node(4, parent=2)
                     + node(5, parent=4, extra="Corrects: 2026-09-25T09:00:00Z\nPrunes: W1.3\n"), log)
        self.assertEqual(self.problems(other), [], "a node off its own path may be cut")

    def test_a_clean_tree_has_no_problems(self):
        self.assertEqual(self.problems(task(node(1, "confirmed"), )), [])

    def test_shape_problems_are_named(self):
        bad = task(node(1) + node(1) + node(3, "maybe", parent=9),
                   "- 2026-09-25T09:00:00Z · answer · 2026-01-01T00:00:00Z\n  x\n"
                   "- nonsense line\n")
        found = " | ".join(self.problems(bad))
        for want in ("defined twice", "Status 'maybe'", "Parent W1.9", "names no raise",
                     "not `- <ts>"):
            self.assertIn(want, found)

    def assumed(self, text, head=None, pages=None, archive="", head_archive=""):
        pages = pages or {}
        read = lambda path: pages.get(path.name)   # noqa: E731
        return " | ".join(dfs_check.check_assumptions("W1", text, head, read, archive,
                                                      head_archive))

    def test_a_page_with_no_falsifier_gets_a_note_not_a_refusal(self):
        art = ".dfs/artefacts/a1.html"
        text = task(node(1, extra="Hypothesis: It holds. Wrong if it breaks. %s\n" % art))
        bare = {"a1.html": self.PAGE}
        said = {"a1.html": "<p>Wrong if a second writer exists.</p>" + self.PAGE}
        read = lambda pages: (lambda path: pages.get(path.name))   # noqa: E731
        self.assertEqual(self.assumed(text, pages=bare), "", "the guard still passes it")
        notes = dfs_check.falsifier_notes("W1", text, None, read(bare))
        self.assertEqual(len(notes), 1)
        self.assertIn("W1.1", notes[0])
        self.assertEqual(dfs_check.falsifier_notes("W1", text, None, read(said)), [])
        ruled = {"a1.html": "<p>Refute this if you meant the terminal screen.</p>" + self.PAGE}
        self.assertEqual(dfs_check.falsifier_notes("W1", text, None, read(ruled)), [],
                         "the test said as a ruling counts")
        hidden = {"a1.html": "<script>// Wrong if it breaks</script><style>/* wrong if */</style>"
                              "<!-- Refute this if --><p>Refuted, then built.</p>" + self.PAGE}
        self.assertEqual(len(dfs_check.falsifier_notes("W1", text, None, read(hidden))), 1,
                         "a phrase only in a script, style or comment is not on the page")
        prose = {"a1.html": "<p>The option was refuted and built later if at all.</p>" + self.PAGE}
        self.assertEqual(len(dfs_check.falsifier_notes("W1", text, None, read(prose))), 1,
                         "'refuted ... if' in running prose is not a test")
        self.assertEqual(dfs_check.falsifier_notes("W1", text, text, read(bare)), [],
                         "a node already at HEAD with its Hypothesis unchanged is history")
        self.assertEqual(dfs_check.falsifier_notes("W1", text, None, read({})), [],
                         "a missing page is check_assumptions's to refuse")

    RULES = "<script>fetch('/artefact-state/a1.html', {body: JSON.stringify({directive: 'x'})})</script>"
    # The template's Correct button, used by the script: the button that sends a correction.
    SEND = ('<button id="dfs-correct">Correct</button>'
            "<script>$('dfs-correct').addEventListener('click', f)</script>")
    PAGE = SEND + RULES

    def test_a_hypothesis_must_name_an_interactive_artefact(self):
        def hyp(ref):
            return task(node(1, extra="Hypothesis: It holds. Wrong if it breaks. %s\n" % ref))
        art = ".dfs/artefacts/a1.html"
        self.assertIn("names no artefact", self.assumed(hyp("")))
        self.assertIn("a1.html does not exist", self.assumed(hyp(art)))
        self.assertIn("not interactive", self.assumed(hyp(art), pages={"a1.html": "<p>hi</p>"}))
        for page in ("<script>x()</script><p>no control</p>",
                     "<button>a button nothing listens to</button><script>x()</script>",
                     "<script>b.addEventListener('click', f)</script><p>no control</p>"):
            self.assertIn("not interactive", self.assumed(hyp(art), pages={"a1.html": page}),
                          page)
        self.assertEqual(self.assumed(hyp(art), pages={"a1.html": self.PAGE}), "")
        for page in ("<details>x</details><button>Send</button><script>d.addEventListener('toggle', f)</script>",
                     "<button onclick=\"go()\">x</button>",
                     "<script>var b = document.createElement('button');"
                     "b.addEventListener('click', f)</script>"):
            self.assertEqual(self.assumed(hyp(art), pages={"a1.html": page + self.SEND + self.RULES}), "", page)
        # a page that can be operated and can rule, but has nothing to press to send the ruling, cannot stand alone
        for page in ("<textarea id=a></textarea><script>a.addEventListener('input', f)</script>",
                     "<details>x</details><script>d.addEventListener('toggle', f)</script>",
                     "<!-- <button>Send</button> --><textarea id=a></textarea><script>a.addEventListener('input', f)</script>"):
            self.assertIn("no submit button", self.assumed(hyp(art), pages={"a1.html": page + self.RULES}), page)
        self.assertEqual(self.assumed(hyp(art), pages={"a1.html": "<input type=submit value=Send>"
                                                        "<script>a.addEventListener('click', f)</script>" + self.SEND + self.RULES}), "")
        # buttons that only pick an option are not buttons that send: nothing on the page sends the ruling
        pick = ('<button id="a">Option A</button><button id="b">Option B</button>'
                "<script>a.addEventListener('click', f);b.addEventListener('click', f)</script>")
        for page in (pick,
                     # a send button in a comment, or never used by the script, is not one
                     pick + "<!-- " + self.SEND + " -->",
                     pick + '<button id="dfs-correct">Correct</button>',
                     # an older page's Confirm and Refute buttons are not the Correct button
                     pick + '<button id="dfs-confirm">Confirm</button><button id="dfs-refute">Refute</button>'
                            "<script>$('dfs-confirm').onclick=f;$('dfs-refute').onclick=f</script>"):
            self.assertIn("none that sends a correction", self.assumed(hyp(art), pages={"a1.html": page + self.RULES}), page)
        # a page the reader can operate that cannot rule on its node is a picture of a decision
        for page in ("<button onclick=\"go()\">x</button>",
                     "<button onclick=\"go()\">x</button><script>fetch('/artefact-state/a1.html', "
                     "{body: JSON.stringify({answer: 'x'})})</script>",
                     "<button onclick=\"go()\">x</button><script>({verdict: 'refuted'})</script>"):
            self.assertIn("cannot correct its node", self.assumed(hyp(art), pages={"a1.html": page}), page)
        self.assertIn("placeholder options", self.assumed(
            hyp(art), pages={"a1.html": self.PAGE + '<input type="radio" value="Take the first option: what it commits the work to.">'}))
        self.assertIn("names no artefact", self.assumed(hyp(".dfs/artefacts/../x.html")))
        # a sentence's full stop after the name is not part of it; a longer name is another file
        self.assertEqual(self.assumed(hyp(art + "."), pages={"a1.html": self.PAGE}), "")
        self.assertIn("names no artefact", self.assumed(hyp(art + ".bak"),
                                                         pages={"a1.html": self.PAGE}))

    def test_one_usable_artefact_among_several_is_enough(self):
        def hyp(*refs):
            return task(node(1, extra="Hypothesis: It holds. Wrong if it breaks. %s\n" % " ".join(refs)))
        a, b = ".dfs/artefacts/a1.html", ".dfs/artefacts/b2.html"
        pages = {"a1.html": "<p>static</p>", "b2.html": self.PAGE}
        self.assertEqual(self.assumed(hyp(a, b), pages=pages), "")
        self.assertEqual(self.assumed(hyp(b, a), pages=pages), "")
        found = self.assumed(hyp(a, ".dfs/artefacts/c3.html"), pages=pages)
        self.assertIn("a1.html is not interactive", found)
        self.assertIn("c3.html does not exist", found)

    def test_a_node_with_no_hypothesis_needs_no_artefact(self):
        self.assertEqual(self.assumed(task(node(1, extra="Ask: which one?\n"))), "")

    def asks(self, text, head=None):
        return " | ".join(dfs_check.check_no_new_ask("W1", text, head))

    def test_a_new_or_changed_ask_is_refused_and_points_to_hypothesis(self):
        asked = task(node(1, extra="Ask: which one?\n"))
        found = self.asks(asked)
        self.assertIn("W1.1 adds an Ask", found)
        self.assertIn("Hypothesis", found)
        self.assertIn("W1.1 adds an Ask", self.asks(task(node(1, extra="Ask: other?\n")), asked))
        self.assertIn("W1.2 adds an Ask", self.asks(task(node(1) + node(2, extra="Ask: x?\n")),
                                                     task(node(1))))

    def test_an_ask_already_committed_stays_and_may_be_deleted(self):
        asked = task(node(1, "confirmed", extra="Ask: which one?\n"))
        self.assertEqual(self.asks(asked, asked), "")
        self.assertEqual(self.asks(task(node(1, "confirmed")), asked), "")

    def test_a_hypothesis_is_not_an_ask(self):
        self.assertEqual(self.asks(task(node(1, extra="Hypothesis: It holds. Wrong if not.\n"))), "")

    def test_the_skill_no_longer_offers_ask(self):
        skill = (Path(__file__).resolve().parent.parent / "SKILL.md").read_text()
        self.assertNotIn("\nAsk:", skill, "the node template must not list an Ask field")
        self.assertIn("never an `Ask:`", skill)

    def test_only_a_new_or_changed_hypothesis_is_judged(self):
        old = task(node(1, "confirmed", extra="Hypothesis: It holds. Wrong if not.\n"))
        self.assertEqual(self.assumed(old, head=old), "")
        again = old.replace("Wrong if not.", "Wrong if it breaks.")
        self.assertIn("W1.1 states a Hypothesis", self.assumed(again, head=old))
        self.assertIn("W1.1 states a Hypothesis", self.assumed(old))   # new in this commit

    def test_a_hypothesis_shelved_since_head_is_not_judged_again(self):
        arc = "**W1.1 Hypothesis**: It holds. Wrong if not.\n"
        full = task(node(1, "confirmed", extra="Hypothesis: It holds. Wrong if not.\n"))
        stub = task(node(1, "confirmed", extra="Hypothesis: archived.\n"))
        self.assertEqual(self.assumed(stub, head=stub, archive=arc, head_archive=arc), "")
        self.assertEqual(self.assumed(stub, head=full, archive=arc), "")
        self.assertEqual(self.assumed(full, head=stub, archive=arc, head_archive=arc), "")
        self.assertIn("W1.1 states a Hypothesis", self.assumed(stub, head=stub, archive=arc))

    def test_a_parked_or_refuted_hypothesis_is_moot_until_it_is_open_again(self):
        parked = task(node(1, "parked", extra="Hypothesis: It holds. Wrong if not.\n"))
        self.assertEqual(self.assumed(parked), "")
        self.assertEqual(self.assumed(task(node(1, "refuted", extra=(
            "Hypothesis: It holds. Wrong if not.\n")))), "")
        reopened = parked.replace("Status: parked", "Status: open")
        self.assertIn("W1.1 states a Hypothesis", self.assumed(reopened, head=parked))

    def test_a_determined_node_is_history(self):
        head = task(node(1, "confirmed", extra="Evidence:\n- for: it ran\nDetermination: yes\n"))
        edited = head.replace("Determination: yes", "Determination: no")
        self.assertIn("changed its Determination",
                      " ".join(dfs_check.check_history("W1", edited, head)))
        dropped = head.replace("- for: it ran\n", "")
        self.assertIn("evidence", " ".join(dfs_check.check_history("W1", dropped, head)))
        grown = head.replace("- for: it ran\n", "- for: it ran\n- for: again\n")
        self.assertEqual(dfs_check.check_history("W1", grown, head), [])

    def test_a_determined_nodes_evidence_may_move_to_the_archive_verbatim(self):
        head = task(node(1, "confirmed", extra="Evidence:\n- for: it ran\n  twice\n"
                                                "Determination: yes\n"))
        moved = head.replace("- for: it ran\n  twice\n", "")
        self.assertEqual(dfs_check.check_history(
            "W1", moved, head, "## W1.1\n\n- for: it ran\ntwice\n"), [])
        for arc in ("", "- for: it ran thrice\n",
                    # a substring of another item, or of prose, is not the line
                    "## W1.1\n\n- for: it ran on nothing, in fact\n",
                    "## W1.1\n\nnobody said for: it ran twice at all\n",
                    # the whole line, but under another node
                    "## W1.2\n\n- for: it ran\ntwice\n"):
            self.assertIn("does not hold it verbatim",
                          " ".join(dfs_check.check_history("W1", moved, head, arc)))
        edited = moved.replace("Determination: yes", "Determination: no")
        self.assertIn("changed its Determination", " ".join(dfs_check.check_history(
            "W1", edited, head, "- for: it ran twice\n")))

    def test_a_determined_nodes_plan_may_move_to_the_archive_verbatim(self):
        head = task(node(1, "confirmed", extra="Approach: cut it\n  thin\nHypothesis: it holds\n"
                                                "Determination: yes\n"))
        moved = head.replace("Approach: cut it\n  thin\n", "Approach: archived.\n")
        self.assertEqual(dfs_check.check_history(
            "W1", moved, head, "**W1.1 Approach**: cut it thin\n"), [])
        # Once HEAD holds the stub too, an unchanged file is no edit: the log cutoff's
        # merge of the archive must not write the words back into the file's nodes.
        self.assertEqual(dfs_check.check_history(
            "W1", moved, moved, "**W1.1 Approach**: cut it thin\n"), [])
        for arc in ("", "**W1.2 Approach**: cut it thin\n", "**W1.1 Hypothesis**: cut it thin\n",
                    # the latest line is the one `load` puts back
                    "**W1.1 Approach**: cut it thin\n\n**W1.1 Approach**: cut it thick\n"):
            self.assertIn("changed its Approach",
                          " ".join(dfs_check.check_history("W1", moved, head, arc)))
        # Any wording other than the stub is an edit, archived or not.
        summed = head.replace("Approach: cut it\n  thin\n", "Approach: cut.\n")
        self.assertIn("changed its Approach", " ".join(dfs_check.check_history(
            "W1", summed, head, "**W1.1 Approach**: cut it thin\n")))
        rewritten = head.replace("Hypothesis: it holds", "Hypothesis: it held")
        self.assertIn("changed its Hypothesis",
                      " ".join(dfs_check.check_history("W1", rewritten, head)))
        # An open node's plan is still the session's to change.
        live = task(node(1, extra="Approach: a\n"))
        self.assertEqual(dfs_check.check_history("W1", live.replace("Approach: a", "Approach: b"),
                                                 live), [])

    def test_plan_is_read_as_the_approach_it_was_renamed_to(self):
        # Trees written before the rename keep `Plan:` in their determined nodes.
        head = task(node(1, "confirmed", extra="Plan: cut it\n  thin\nDetermination: yes\n"))
        t = dfs_tree.parse(head, "W1")
        self.assertEqual(dfs_tree.by_id(t)["W1.1"]["fields"]["Approach"], "cut it thin")
        self.assertNotIn("Plan", dfs_tree.by_id(t)["W1.1"]["fields"])
        moved = head.replace("Plan: cut it\n  thin\n", "Approach: archived.\n")
        for arc in ("**W1.1 Approach**: cut it thin\n", "**W1.1 Plan**: cut it thin\n"):
            self.assertEqual(dfs_check.check_history("W1", moved, head, arc), [])
            self.assertEqual(dfs_tree.by_id(dfs_tree.with_archive(
                dfs_tree.parse(moved, "W1"), arc))["W1.1"]["fields"]["Approach"],
                "cut it thin")

    def test_the_archive_only_grows(self):
        head = "## W1.1\n\n- for: it ran\n- for: it ran\n"
        self.assertEqual(dfs_check.check_archive("W1", head + "- for: more\n", head), [])
        for now in (head.replace("it ran\n", "it ran twice\n", 1),
                    "## W1.1\n\n- for: it ran\n"):
            self.assertIn("only grows", " ".join(dfs_check.check_archive("W1", now, head)))

    def test_the_archive_keeps_its_order(self):
        head = "**W1.1 Evidence**:\n- for: a\n\n**W1.2 Evidence**:\n- for: b\n"
        swapped = "**W1.2 Evidence**:\n- for: a\n\n**W1.1 Evidence**:\n- for: b\n"
        self.assertIn("only grows", " ".join(dfs_check.check_archive("W1", swapped, head)))
        wedged = head.replace("- for: a\n", "**W1.3 Evidence**:\n- for: a\n")
        self.assertIn("only grows", " ".join(dfs_check.check_archive("W1", wedged, head)))
        self.assertEqual(dfs_check.check_archive("W1", head + "\n**W1.3 Approach**: c\n", head), [])

    def run_check(self, *args):
        argv, out = sys.argv, io.StringIO()
        sys.argv = ["check.py", *args]
        try:
            with contextlib.redirect_stdout(out):
                return dfs_check.main(), out.getvalue()
        finally:
            sys.argv = argv

    def refuted_node_commit(self):
        """(sha) of `W1.1: try`, which refutes W1.1 and changes code.txt a -> b."""
        git = lambda c: subprocess.run("git -c user.name=t -c user.email=t@t " + c,
                                       shell=True, cwd=self.root, check=True,
                                       capture_output=True, text=True).stdout
        (self.root / "code.txt").write_text("a\n")
        self.write(task(node(1)))
        git("add -A && git -c user.name=t -c user.email=t@t commit -qm base")
        (self.root / "code.txt").write_text("b\n")
        self.write(task(node(1, "refuted", extra="Evidence:\n- against: b\n"
                                                   "Determination: no\n")))
        git("add -A && git -c user.name=t -c user.email=t@t commit -qm 'W1.1: try'")
        return git("rev-parse HEAD").strip(), git

    def test_the_printed_revert_takes_the_code_out_and_leaves_the_node(self):
        sha, git = self.refuted_node_commit()
        self.write(task(node(1, "refuted", extra="Evidence:\n- against: b\n"
                                                   "Determination: no\n") + node(2)))
        r = subprocess.run(dfs_tree.revert_recipe(sha), shell=True, cwd=self.root,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.root / "code.txt").read_text(), "a\n")
        self.assertIn("### W1.2", (self.root / ".dfs/items/W1.md").read_text())
        git("add .dfs/items/W1.md")
        code, out = self.run_check("--staged")
        self.assertEqual(code, 0, out)
        t = dfs_tree.parse((self.root / ".dfs/items/W1.md").read_text(), "W1")
        self.assertEqual([s for _, _, s in dfs_tree.unreverted_pruned(t)], ["W1.1: try"])
        git("commit -qm 'W1.2: back' -m 'This reverts commit %s.'" % sha)
        self.assertEqual(dfs_tree.unreverted_pruned(t), [])

    def attached_picture(self):
        """A task naming a picture the author attached, which is on disk and nowhere else."""
        name = "0f1e2d3c-4b5a-4968-8776-655443322110.png"
        self.write(task(node(1), self.LOG))
        self.commit()
        (self.root / ".dfs" / "artefacts").mkdir(parents=True, exist_ok=True)
        (self.root / ".dfs" / "artefacts" / name).write_bytes(b"\x89PNG\r\n\x1a\n")
        dfs_tree.append_log("W1", "correct", ["W1.1", "refuted"],
                            "The bar is cut off: ![bar](.dfs/artefacts/%s)" % name)
        return name

    def test_the_guard_refuses_a_task_naming_an_attachment_that_is_not_staged(self):
        name = self.attached_picture()
        subprocess.run(["git", "add", ".dfs/items/W1.md", ".dfs/items/W1.log.md"], cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 1, out)
        self.assertIn(".dfs/artefacts/%s, which is on disk but not staged" % name, out)
        self.assertEqual(dfs_tree.untracked_artefacts(
            (self.root / ".dfs/items/W1.log.md").read_text()), [name])

    def test_the_guard_passes_once_the_attachment_is_staged_with_the_task_file(self):
        name = self.attached_picture()
        subprocess.run(["git", "add", ".dfs/items/W1.md", ".dfs/items/W1.log.md", ".dfs/artefacts/" + name],
                       cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 0, out)
        self.assertEqual(dfs_tree.untracked_artefacts(
            (self.root / ".dfs/items/W1.log.md").read_text()), [])

    def git_commit(self, *paths):
        subprocess.run(["git", "add", *paths], cwd=self.root, check=True)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"],
                       cwd=self.root, check=True)

    def test_an_unstaged_attachment_head_already_named_does_not_refuse_a_later_commit(self):
        name = self.attached_picture()
        self.git_commit(".dfs/items/W1.md", ".dfs/items/W1.log.md")   # past the guard, as an adopted roadmap was
        dfs_tree.append_log("W1", "session", ["work"])
        subprocess.run(["git", "add", ".dfs/items/W1.md", ".dfs/items/W1.log.md"], cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 0, out)
        # naming it again in this commit is this commit's to carry
        dfs_tree.append_log("W1", "correct", ["W1.1", "refuted"],
                            "still cut off: ![bar](.dfs/artefacts/%s)" % name)
        subprocess.run(["git", "add", ".dfs/items/W1.md", ".dfs/items/W1.log.md"], cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 0, out)   # the name is the same file HEAD's text named
        other = "1f1e2d3c-4b5a-4968-8776-655443322110.png"
        (self.root / ".dfs/artefacts" / other).write_bytes(b"\x89PNG\r\n\x1a\n")
        dfs_tree.append_log("W1", "correct", ["W1.1", "refuted"], "![b](.dfs/artefacts/%s)" % other)
        subprocess.run(["git", "add", ".dfs/items/W1.md", ".dfs/items/W1.log.md"], cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 1, out)
        self.assertIn(other, out)
        self.assertNotIn(name, out)

    def test_a_shape_fault_head_already_had_refuses_only_the_commit_that_adds_one(self):
        old = "### W1.1 · step 1\nParent: W1.8\nStatus: open\n\n"
        self.write(task(old))
        self.git_commit(".dfs/items/W1.md")   # written before the rule, or past the guard
        self.write(task(old + node(2, parent=1)))
        subprocess.run(["git", "add", ".dfs/items/W1.md"], cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 0, out)
        self.write(task(old + node(2, parent=1) + node(3, parent=9)))
        subprocess.run(["git", "add", ".dfs/items/W1.md"], cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 1, out)
        self.assertIn("W1.3 names Parent W1.9", out)
        self.assertNotIn("W1.1 names Parent", out)

    def old_roadmap_file(self):
        """A task written before the guard saw it: a Parent naming no node, a Hypothesis
        naming no page, an artefact on disk it never committed, and over the budget."""
        (self.root / ".dfs/artefacts").mkdir(parents=True, exist_ok=True)
        (self.root / ".dfs/artefacts/0f1e2d3c-4b5a-4968-8776-655443322110.png").write_bytes(b"x")
        bulk = "Evidence:\n" + "- for: it ran\n" * (dfs_state.HANDOFF_BUDGET // 2)
        return task("### W1.1 · step 1\nParent: W1.8\nStatus: open\n"
                    "Hypothesis: It holds. Wrong if not.\n" + bulk + "\n",
                    "- 2026-09-25T09:00:00Z · session · work\n"
                    "  ![x](.dfs/artefacts/0f1e2d3c-4b5a-4968-8776-655443322110.png)\n")

    def test_the_commit_that_adopts_a_roadmap_grandfathers_what_its_files_hold(self):
        (self.root / "code.txt").write_text("a\n")
        self.git_commit("code.txt")   # the project is in git; its roadmap is not
        self.write(self.old_roadmap_file())
        subprocess.run(["git", "add", ".dfs/items/W1.md"], cwd=self.root, check=True)
        code, out = self.run_check("--staged")   # said to be no adoption: judged in full
        self.assertEqual(code, 1, out)
        self.assertNotIn("grandfathered", out)
        self.assertIn("DFS_ADOPT=1", out)
        with mock.patch.dict(os.environ, {"DFS_ADOPT": "1"}):
            code, out = self.run_check("--staged")
        self.assertEqual(code, 0, out)
        self.assertIn("grandfathered", out)
        for seen in ("names Parent W1.8,", "names no artefact", "on disk but not staged"):
            self.assertIn(seen, out)
        self.assertNotIn("GREW", out)
        self.assertNotIn("broke its own rules", out)

    def first_node_is_refused(self):
        self.write(task("### W1.1 · step 1\nParent: W1.8\nStatus: open\n"
                        "Hypothesis: It holds. Wrong if not.\n"))
        subprocess.run(["git", "add", ".dfs/items/W1.md"], cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 1, out)
        self.assertNotIn("grandfathered", out)
        for seen in ("names Parent W1.8,", "names no artefact"):
            self.assertIn(seen, out)

    def test_a_first_node_worked_in_place_off_main_is_judged_in_full(self):
        (self.root / "code.txt").write_text("a\n")
        self.git_commit("code.txt")
        subprocess.run(["git", "checkout", "-qb", "feature"], cwd=self.root, check=True)
        self.first_node_is_refused()

    def test_dfs_adopt_does_nothing_on_a_branch_worked_in_place(self):
        (self.root / "code.txt").write_text("a\n")
        self.git_commit("code.txt")
        subprocess.run(["git", "checkout", "-qb", "feature"], cwd=self.root, check=True)
        self.write(self.old_roadmap_file())
        subprocess.run(["git", "add", ".dfs/items/W1.md"], cwd=self.root, check=True)
        for env in ({"DFS_ADOPT": ""}, {"DFS_ADOPT": "1"}):
            with mock.patch.dict(os.environ, env):
                code, out = self.run_check("--staged")
            self.assertEqual(code, 1, out)
            self.assertIn("names Parent W1.8,", out)
            self.assertNotIn("grandfathered", out)
            self.assertNotIn("DFS_ADOPT", out)

    def test_a_first_node_in_a_repo_with_no_commit_is_judged_in_full(self):
        self.first_node_is_refused()

    def test_the_first_node_of_a_new_roadmaps_first_task_on_its_branch_is_judged_in_full(self):
        (self.root / "code.txt").write_text("a\n")
        self.git_commit("code.txt")   # a fresh roadmap: main holds no task file
        subprocess.run(["git", "checkout", "-qb", "dfs/W1"], cwd=self.root, check=True)
        self.write(task("### W1.1 · step 1\nParent: W1.8\nStatus: open\n"
                        "Hypothesis: It holds. Wrong if not.\n"))
        subprocess.run(["git", "add", ".dfs/items/W1.md"], cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 1, out)
        self.assertNotIn("grandfathered", out)
        for seen in ("names Parent W1.8,", "names no artefact"):
            self.assertIn(seen, out)

    def test_the_working_tree_check_of_a_fresh_task_is_no_adoption(self):
        (self.root / "code.txt").write_text("a\n")
        self.git_commit("code.txt")
        self.write(self.old_roadmap_file())
        code, out = self.run_check("--warn")
        self.assertNotIn("adopts the roadmap", out)
        self.assertNotIn("grandfathered", out)

    def test_a_copy_of_an_old_coordinate_is_warned_at_the_line_that_adds_it(self):
        old = "### W1.1 · step 1\nParent: W1\nStatus: open\nApproach: see check.py:12 for it\n\n"
        self.write(task(old))
        self.git_commit(".dfs/items/W1.md")
        self.write(task("Also check.py:12 above.\n\n" + old))
        subprocess.run(["git", "add", ".dfs/items/W1.md"], cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertIn("line 9 carries a coordinate, 'check.py:12'", out)
        self.assertNotIn("line 14 ", out)

    def test_a_coordinate_head_already_held_is_not_warned_of_again(self):
        old = "### W1.1 · step 1\nParent: W1\nStatus: open\nApproach: see check.py:12 for it\n\n"
        self.write(task(old))
        self.git_commit(".dfs/items/W1.md")
        self.write(task("A new line above.\n\n" + old))
        subprocess.run(["git", "add", ".dfs/items/W1.md"], cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertNotIn("coordinate", out)
        self.write(task(old + node(2, parent=1, extra="Approach: and also web.py:7 here\n")))
        subprocess.run(["git", "add", ".dfs/items/W1.md"], cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertIn("'web.py:7'", out)
        self.assertNotIn("check.py:12", out)

    def test_a_new_malformed_log_line_is_not_hidden_by_an_old_one_with_the_same_start(self):
        line = "- not a log line " + "x" * 60
        self.write(task(node(1), line + "\n"))
        self.git_commit(".dfs/items/W1.md")
        self.write(task(node(1), line + "\n" + line + "y\n"))
        subprocess.run(["git", "add", ".dfs/items/W1.md"], cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 1, out)
        self.assertIn("is not `- <ts> · <kind> · <args>`", out)

    def logged_task(self):
        """W1 committed with a log file of two entries."""
        self.write(task(node(1)))
        (self.root / ".dfs/items/W1.log.md").write_text(
            "# W1 · log\n\n- 2026-09-25T09:00:00Z · critic · ok\n  fine\n"
            "- 2026-09-25T09:01:00Z · critic · ok\n")
        self.git_commit(".dfs/items/W1.md", ".dfs/items/W1.log.md")
        return self.root / ".dfs/items/W1.log.md"

    def test_an_entry_added_to_the_log_file_passes_and_one_cut_or_edited_is_refused(self):
        log = self.logged_task()
        log.write_text(log.read_text() + "- 2026-09-25T09:02:00Z · critic · ok\n")
        subprocess.run(["git", "add", ".dfs/items/W1.log.md"], cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 0, out)
        self.git_commit(".dfs/items/W1.log.md")
        for edit in (lambda t: t.replace("  fine\n", ""), lambda t: t.replace("fine", "good"),
                     lambda t: t.replace("- 2026-09-25T09:01:00Z · critic · ok\n", "")):
            log.write_text(edit(log.read_text()))
            subprocess.run(["git", "add", ".dfs/items/W1.log.md"], cwd=self.root, check=True)
            code, out = self.run_check("--staged")
            self.assertEqual(code, 1, out)
            self.assertIn("was removed or edited", out)
            subprocess.run(["git", "checkout", "HEAD", "--", ".dfs/items/W1.log.md"],
                           cwd=self.root, check=True)

    def test_a_log_file_with_a_malformed_line_a_heading_or_a_dangling_answer_is_refused(self):
        log = self.logged_task()
        for bad, said in (("- not a log line " + "x" * 60 + "\n", "is not `- <ts> · <kind> · <args>`"),
                          ("## Tree\n", "holds the heading"),
                          ("# W1 · log\n", "holds the heading"),   # only the first line is the title
                          ("- 2026-09-25T09:05:00Z · answer · 2026-09-25T09:04:00Z\n", "names no raise")):
            log.write_text(log.read_text() + bad)
            subprocess.run(["git", "add", ".dfs/items/W1.log.md"], cwd=self.root, check=True)
            code, out = self.run_check("--staged")
            self.assertEqual(code, 1, out)
            self.assertIn(said, out)
            subprocess.run(["git", "checkout", "HEAD", "--", ".dfs/items/W1.log.md"],
                           cwd=self.root, check=True)

    def test_a_log_file_change_is_unfinished_work_only_when_it_is_not_the_runners(self):
        log = self.logged_task()
        dfs_tree._uncommitted_seen.clear()
        self.assertEqual(dfs_tree.uncommitted(ttl=0), {})
        log.write_text(log.read_text() + "- 2026-09-25T09:02:00Z · session · work\n"
                       "- 2026-09-25T09:03:00Z · end · work · ok\n")
        dfs_tree._uncommitted_seen.clear()
        self.assertEqual(dfs_tree.uncommitted(ttl=0), {})
        log.write_text(log.read_text() + "- 2026-09-25T09:04:00Z · critic · ok\n")
        dfs_tree._uncommitted_seen.clear()
        self.assertEqual(dfs_tree.uncommitted(ttl=0), {"W1": "log"})
        self.git_commit(".dfs/items/W1.log.md")
        (self.root / ".dfs/items/W1.md").write_text(task(node(1)).replace("step 1", "step one"))
        dfs_tree._uncommitted_seen.clear()
        self.assertEqual(dfs_tree.uncommitted(ttl=0), {"W1": "edits"})

    def test_deleting_a_task_takes_its_log_file_and_a_carried_task_brings_it(self):
        self.logged_task()
        import branch as dfs_branch
        self.assertIn(".dfs/items/W1.log.md", dfs_branch.task_paths("W1"))
        self.assertEqual(sorted(dfs_tree.delete_task("W1")), ["items/W1.log.md", "items/W1.md"])
        self.assertFalse((self.root / ".dfs/items/W1.log.md").exists())

    def test_the_briefing_lists_only_the_attachments_the_guard_would_refuse(self):
        name = self.attached_picture()
        self.git_commit(".dfs/items/W1.md", ".dfs/items/W1.log.md")   # HEAD's text now names it
        self.assertNotIn("Attachments to commit", dfs_state.brief("W1"))
        other = "1f1e2d3c-4b5a-4968-8776-655443322110.png"
        (self.root / ".dfs/artefacts" / other).write_bytes(b"\x89PNG\r\n\x1a\n")
        dfs_tree.append_log("W1", "correct", ["W1.1", "refuted"], "![b](.dfs/artefacts/%s)" % other)
        brief = dfs_state.brief("W1")
        self.assertIn("    .dfs/artefacts/" + other, brief)
        self.assertNotIn("    .dfs/artefacts/" + name, brief)

    def test_the_briefing_gives_a_correction_as_the_authors_directive_and_the_sessions_freedom(self):
        self.logged_task()
        dfs_tree.append_log("W1", "correct", ["W1.1"], "Take the other way: drop the cache.")
        brief = dfs_state.brief("W1")
        self.assertIn("the author overrules the model's decision there", brief)
        self.assertIn("W1.1 now reads refuted", brief)
        self.assertIn("keep, rework or cut W1.1 and everything under it", brief)
        self.assertIn("Say in your node's Determination what you did with W1.1", brief)
        self.assertIn("  Take the other way: drop the cache.", brief)
        for old in ("the author confirms it", "already stood confirmed", "nothing is pruned"):
            self.assertNotIn(old, brief)

    def test_the_briefing_compares_each_part_with_its_own_copy_at_head(self):
        name = self.attached_picture()
        self.git_commit(".dfs/items/W1.md", ".dfs/items/W1.log.md")   # the default part's copy at HEAD names it
        part = self.root / ".dfs/items/W1/fx.md"
        part.parent.mkdir()
        part.write_text("- 2026-09-25T09:00:00Z · correct · W1.1 · refuted\n"
                        "  again: ![b](.dfs/artefacts/%s)\n" % name)
        self.assertIn("    .dfs/artefacts/" + name, dfs_state.brief("W1"))

    def test_a_task_file_new_to_a_tracked_roadmap_is_judged_in_full(self):
        (self.root / ".dfs/items/W2.md").write_text(task().replace("W1", "W2"))
        self.git_commit(".dfs/items/W2.md")
        self.write(self.old_roadmap_file())
        subprocess.run(["git", "add", ".dfs/items/W1.md"], cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 1, out)
        self.assertNotIn("grandfathered", out)
        for seen in ("names Parent W1.8,", "names no artefact", "on disk but not staged",
                     "this commit\n    ADDS it."):
            self.assertIn(seen, out)
        self.assertNotIn("GREW", out)
        self.assertIn("DFS_ADOPT=1", out)   # the way through is named when the file is new
        with mock.patch.dict(os.environ, {"DFS_ADOPT": "1"}):
            code, out = self.run_check("--staged")
        self.assertEqual(code, 0, out)
        self.assertIn("grandfathered", out)
        for seen in ("names Parent W1.8,", "names no artefact", "on disk but not staged"):
            self.assertIn(seen, out)
        self.assertNotIn("broke its own rules", out)

    def test_adopting_a_new_task_file_never_excuses_one_git_holds(self):
        self.write(self.old_roadmap_file())
        self.git_commit(".dfs/items/W1.md")   # held, with its old findings
        (self.root / ".dfs/items/W2.md").write_text(self.old_roadmap_file().replace("W1", "W2"))
        self.write(task(node(1) + node(2, parent=7)))   # a new fault in the held file
        subprocess.run(["git", "add", ".dfs/items/W1.md", ".dfs/items/W2.md"],
                       cwd=self.root, check=True)
        with mock.patch.dict(os.environ, {"DFS_ADOPT": "1"}):
            code, out = self.run_check("--staged")
        self.assertEqual(code, 1, out)
        self.assertIn("W1.2 names Parent W1.7", out)
        self.assertIn(".dfs/items/W2.md", out.split("grandfathered")[-1])

    def test_an_item_branch_is_never_an_adoption(self):
        self.write(self.old_roadmap_file())
        self.git_commit(".dfs/items/W1.md")
        subprocess.run(["git", "checkout", "-qb", "dfs/W2"], cwd=self.root, check=True)
        (self.root / ".dfs/items/W2.md").write_text(self.old_roadmap_file().replace("W1", "W2"))
        subprocess.run(["git", "add", ".dfs/items/W2.md"], cwd=self.root, check=True)
        for value in (None, "1"):
            with mock.patch.dict(os.environ):
                os.environ.pop("DFS_ADOPT", None)
                if value:
                    os.environ["DFS_ADOPT"] = value
                code, out = self.run_check("--staged")
            self.assertEqual(code, 1, out)
            self.assertIn("names Parent W2.8,", out)
            self.assertNotIn("grandfathered", out)
            self.assertNotIn("DFS_ADOPT", out)

    def test_only_dfs_adopt_1_adopts(self):
        self.write(self.old_roadmap_file())
        subprocess.run(["git", "add", ".dfs/items/W1.md"], cwd=self.root, check=True)
        for value, code_was in (("0", 1), ("", 1), ("1", 0)):
            with mock.patch.dict(os.environ, {"DFS_ADOPT": value}):
                code, out = self.run_check("--staged")
            self.assertEqual(code, code_was, (value, out))
            if code_was:
                self.assertIn("DFS_ADOPT=1", out)   # the way through is still named

    def test_an_upload_no_text_names_is_left_alone_and_a_missing_file_is_not_refused(self):
        name = self.attached_picture()
        subprocess.run(["git", "add", ".dfs/items/W1.md", ".dfs/artefacts/" + name],
                       cwd=self.root, check=True)
        (self.root / ".dfs/artefacts/aaaaaaaa-4b5a-4968-8776-655443322110.png").write_bytes(b"x")
        dfs_tree.append_log("W1", "correct", ["W1.1", "refuted"],
                            "gone: ![x](.dfs/artefacts/bbbbbbbb-4b5a-4968-8776-655443322110.png)")
        subprocess.run(["git", "add", ".dfs/items/W1.md"], cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 0, out)

    def test_the_work_briefing_lists_the_attachments_to_commit(self):
        name = self.attached_picture()
        self.assertIn("### Attachments to commit", dfs_state.brief("W1"))
        self.assertIn("    .dfs/artefacts/" + name, dfs_state.brief("W1"))
        subprocess.run(["git", "add", ".dfs/artefacts/" + name], cwd=self.root, check=True)
        self.assertNotIn("Attachments to commit", dfs_state.brief("W1"))

    def test_git_revert_of_a_node_commit_is_what_the_guard_refuses(self):
        # the control: the instruction the briefing gave before, same commit
        sha, git = self.refuted_node_commit()
        git("revert --no-commit %s" % sha)
        self.assertEqual((self.root / "code.txt").read_text(), "a\n")
        code, out = self.run_check("--staged")
        self.assertEqual(code, 1, out)
        self.assertIn("W1.1", out)
        git("revert --abort")
        # and with the new node written first, git will not start at all
        self.write(task(node(1, "refuted", extra="Evidence:\n- against: b\n"
                                                   "Determination: no\n") + node(2)))
        r = subprocess.run("git revert --no-commit %s" % sha,
                           shell=True, cwd=self.root, capture_output=True, text=True)
        self.assertIn("would be overwritten", r.stderr)

    def test_a_commit_a_determination_says_stays_is_not_listed(self):
        sha, git = self.refuted_node_commit()
        t = dfs_tree.parse(task(node(1, "refuted", extra="Determination: no\n")
                                + node(2, "confirmed", extra="Determination: %s stays.\n"
                                       % sha[:7])), "W1")
        self.assertEqual(dfs_tree.unreverted_pruned(t), [])
        t["nodes"][1]["fields"]["Determination"] = "yes"
        self.assertEqual(len(dfs_tree.unreverted_pruned(t)), 1)

    def rebased_history(self):
        """W1.1 and W1.3 are refuted, and each has a commit. W1.2 reverts W1.1's commit,
        W1.4 says W1.3's stays. Then the branch is rebased, so every hash is new.
        Returns (the old hashes of W1.1 and W1.3, the task read from the file)."""
        who = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        git = lambda c: subprocess.run("git " + c, shell=True, cwd=self.root, check=True,
                                       env=who, capture_output=True, text=True).stdout
        root = self.root
        (root / "a.txt").write_text("a\n")
        (root / "c.txt").write_text("c\n")
        git("add -A && git commit -qm base")
        git("checkout -qb work")
        (root / "a.txt").write_text("b\n")
        git("add -A && git commit -qm 'W1.1: try'")
        first = git("rev-parse HEAD").strip()
        (root / "c.txt").write_text("d\n")
        git("add -A && git commit -qm 'W1.3: try'")
        third = git("rev-parse HEAD").strip()
        (root / "a.txt").write_text("a\n")
        git("add -A && git commit -qm 'W1.2: back' -m 'This reverts commit %s.'" % first)
        git("checkout -q master")
        (root / "other.txt").write_text("o\n")
        git("add -A && git commit -qm other")
        git("checkout -q work && git rebase -q master")
        refuted = "Evidence:\n- against: b\nDetermination: no\n"
        t = dfs_tree.parse(task(node(1, "refuted", extra=refuted)
                                + node(2, "confirmed", extra="Determination: undone.\n")
                                + node(3, "refuted", extra=refuted)
                                + node(4, "confirmed",
                                       extra="Determination: %s stays.\n" % third[:7])), "W1")
        return (first, third), t, git

    def test_a_rebase_does_not_list_settled_commits_again(self):
        (first, third), t, _ = self.rebased_history()
        self.assertEqual(dfs_tree.unreverted_pruned(t), [])
        # control: take the kept note away and only W1.3's commit is unreverted
        t["nodes"][3]["fields"]["Determination"] = "yes"
        self.assertEqual([s for _, _, s in dfs_tree.unreverted_pruned(t)], ["W1.3: try"])

    def test_a_revert_is_known_by_its_patch_when_the_old_hash_is_gone(self):
        (first, third), t, git = self.rebased_history()
        git("reflog expire --expire=now --all && git gc -q --prune=now")
        self.assertNotEqual(subprocess.run(["git", "cat-file", "-e", first], cwd=self.root).returncode, 0)
        t["nodes"][3]["fields"]["Determination"] = "yes"
        self.assertEqual([s for _, _, s in dfs_tree.unreverted_pruned(t)], ["W1.3: try"])

    def test_a_move_is_judged_on_what_is_staged(self):
        arc = self.root / ".dfs" / "archive" / "items" / "W1.md"
        arc.parent.mkdir(parents=True)
        arc.write_text("# W1\n")
        self.write(task(node(1, "confirmed", extra="Evidence:\n- for: it ran\n"
                                                     "Determination: yes\n")))
        self.commit()
        self.write(task(node(1, "confirmed", extra="Evidence: archived.\n"
                                                     "Determination: yes\n")))
        arc.write_text("# W1\n\n**W1.1 Evidence**:\n- for: it ran\n")
        git = lambda c: subprocess.run(c, shell=True, cwd=self.root, check=True)
        git("git add .dfs/items/W1.md")
        self.assertEqual(self.run_check()[0], 0)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 1, out)
        self.assertIn("does not hold it verbatim", out)
        git("git add .dfs/archive/items/W1.md")
        self.assertEqual(self.run_check("--staged")[0], 0)
        self.commit()
        arc.write_text("# W1\n\n**W1.1 Evidence**:\n- for: it ran twice\n")
        self.write(task(node(1, "confirmed", extra="Evidence: archived.\n"
                                                     "Determination: yes\n")))
        code, out = self.run_check()
        self.assertEqual(code, 1, out)
        self.assertIn("only grows", out)

    def test_a_task_file_and_its_archive_are_never_deleted(self):
        arc = self.root / ".dfs" / "archive" / "items" / "W1.md"
        arc.parent.mkdir(parents=True)
        arc.write_text("# W1\n\n**W1.1 Evidence**:\n- for: it ran\n")
        self.write(task(node(1, "confirmed", extra="Evidence: archived.\n"
                                                     "Determination: yes\n")))
        self.commit()
        git = lambda c: subprocess.run(c, shell=True, cwd=self.root, check=True,
                                       capture_output=True)
        git("git rm -q .dfs/items/W1.md .dfs/archive/items/W1.md")
        for flag in ((), ("--staged",)):
            code, out = self.run_check(*flag)
            self.assertEqual(code, 1, (flag, out))
            self.assertIn("archive/items/W1.md: the archive's line 1 at HEAD", out)
            self.assertIn("items/W1.md was deleted", out)
        git("git reset -q HEAD -- .dfs && git checkout -q -- .dfs")
        git("git mv .dfs/items/W1.md .dfs/items/W2.md")
        code, out = self.run_check("--staged")
        self.assertNotIn("was deleted", out)

    def test_a_deleted_task_is_moved_under_archive_deleted_and_the_guard_follows_the_move(self):
        git = lambda c: subprocess.run(c, shell=True, cwd=self.root, check=True,
                                       capture_output=True)
        arc = self.root / ".dfs" / "archive" / "items" / "W1.md"
        arc.parent.mkdir(parents=True)
        arc.write_text("# W1\n\n**W1.1 Evidence**:\n- for: it ran\n")
        (self.root / ".dfs" / "items" / "W1").mkdir()
        (self.root / ".dfs" / "items" / "W1" / "fx.md").write_text(task(node(2)).replace("W1.2", "W1.2@fx"))
        self.write(task(node(1, "confirmed", extra="Evidence: archived.\nDetermination: yes\n")))
        order = self.root / ".dfs" / "order.md"
        order.write_text("Prose.\n\n- W1\n  - W2\n- W3\n")
        self.commit()
        moved = dfs_tree.delete_task("W1")
        self.assertEqual(sorted(moved), ["archive/items/W1.md", "items/W1", "items/W1.md"])
        gone = self.root / ".dfs" / "archive" / "deleted"
        for rel in ("items/W1.md", "items/W1/fx.md", "archive/W1.md"):
            self.assertTrue((gone / rel).is_file(), rel)
        self.assertFalse(dfs_tree.exists("W1"))
        self.assertEqual(order.read_text(), "Prose.\n\n- W2\n- W3\n")
        self.assertEqual(dfs_tree.retired_ids(), {"W1"})
        self.assertEqual(dfs_tree.next_task_id(), "W2")   # W1 is not handed out again
        with self.assertRaises(ValueError):
            dfs_tree.create_task("again", task="W1")
        git("git add -A .dfs")
        code, out = self.run_check("--staged")
        self.assertEqual(code, 0, out)
        self.commit()
        with self.assertRaises(ValueError):
            dfs_tree.delete_task("W1")

    def test_a_task_is_archived_only_when_done_reviewed_and_pushed_and_its_number_stays_taken(self):
        sh = lambda c, cwd=self.root: subprocess.run(c, shell=True, cwd=cwd, check=True, capture_output=True)
        work = ("- 2026-09-25T09:00:00Z · session · work\n- 2026-09-25T09:10:00Z · end · work · ok\n")
        self.write(task(node(1, "confirmed", extra="Determination: yes\n"), log=work))
        (self.root / ".dfs" / "order.md").write_text("Prose.\n\n- W1\n- W2\n")
        self.commit()
        dfs_tree._unpushed_seen.clear(); dfs_tree._uncommitted_seen.clear()
        self.assertEqual(dfs_tree.archive_blocker("W1"), "it is not done")
        self.write(task(node(1, "confirmed", extra="Determination: yes\n"), log=work + "- 2026-09-25T09:20:00Z · review · ok\n"))
        self.commit()
        dfs_tree._unpushed_seen.clear(); dfs_tree._uncommitted_seen.clear()
        self.assertIn("no origin branch", dfs_tree.archive_blocker("W1"))
        remote = Path(tempfile.mkdtemp())
        try:
            sh("git init -q --bare -b master", remote)
            sh("git remote add origin %s && git fetch -q origin" % remote)
            dfs_tree._unpushed_seen.clear()
            self.assertIn("no origin branch", dfs_tree.archive_blocker("W1"))   # origin has no master yet
            sh("git push -q origin master")
            dfs_tree._unpushed_seen.clear()
            self.assertEqual(dfs_tree.archive_blocker("W1"), "")
            # A later commit of the task that origin lacks holds it back.
            self.write(task(node(1, "confirmed", extra="Determination: yes!\n"), log=work + "- 2026-09-25T09:20:00Z · review · ok\n"))
            sh("git add -A && git -c user.name=t -c user.email=t@t commit -qm 'W1.1: more'")
            dfs_tree._unpushed_seen.clear(); dfs_tree._uncommitted_seen.clear()
            self.assertIn("1 of its commits are not on origin/master", dfs_tree.archive_blocker("W1"))
            sh("git push -q origin master")
            self.write(task(node(1, "confirmed", extra="Determination: yes!!\n"), log=work + "- 2026-09-25T09:20:00Z · review · ok\n"))
            dfs_tree._unpushed_seen.clear(); dfs_tree._uncommitted_seen.clear()
            self.assertIn("uncommitted", dfs_tree.archive_blocker("W1"))
            sh("git checkout -q -- .dfs")
            dfs_tree._unpushed_seen.clear(); dfs_tree._uncommitted_seen.clear()
            with self.assertRaises(ValueError):
                dfs_tree.archive_task("W9")
            moved = dfs_tree.archive_task("W1")
        finally:
            shutil.rmtree(remote, ignore_errors=True)
        self.assertEqual(moved, ["items/W1.md"])
        self.assertTrue((self.root / ".dfs" / "archive" / "archived" / "items" / "W1.md").is_file())
        self.assertFalse((self.root / ".dfs" / "archive" / "deleted").exists())
        self.assertFalse(dfs_tree.exists("W1"))
        self.assertEqual((self.root / ".dfs" / "order.md").read_text(), "Prose.\n\n- W2\n")
        self.assertEqual(dfs_tree.retired_ids(), {"W1"})
        self.assertEqual(dfs_tree.next_task_id(), "W2")
        with self.assertRaises(ValueError):
            dfs_tree.create_task("again", task="W1")

    def test_an_archived_task_keeps_the_log_it_held_in_its_log_file(self):
        self.write(task(node(1, "confirmed", extra="Determination: yes\n")))
        dfs_tree.append_log("W1", "session", ["work"])
        dfs_tree.append_log("W1", "end", ["work", "ok"])
        dfs_tree.append_log("W1", "review", ["ok"])
        dfs_tree.append_log("W1", "raise", ["W1.1"], "q")
        before = dfs_tree.load("W1")
        self.assertEqual(len(before["log"]), 4)
        dfs_tree._retire("W1", dfs_tree.archived_dir(), "archived")
        self.assertTrue((dfs_tree.archived_dir() / "items" / "W1.log.md").is_file())
        self.assertEqual(dfs_tree.archived_task_ids(), ["W1"])   # the log file is not a task
        self.assertEqual(dfs_tree.retired_ids(), {"W1"})
        after = dfs_tree.load_archived("W1")
        self.assertEqual([(e["ts"], e["kind"]) for e in after["log"]],
                         [(e["ts"], e["kind"]) for e in before["log"]])
        self.assertEqual(dfs_tree.status_of(after), dfs_tree.status_of(before))
        self.assertEqual(len(dfs_tree.open_raises(after)), len(dfs_tree.open_raises(before)))

    def test_a_deleted_node_takes_its_subtree_and_leaves_a_delete_entry_the_guard_accepts(self):
        log = ("- 2026-09-25T09:00:00Z · session · work\n"
               "- 2026-09-25T09:01:00Z · correct · W1.2 · refuted\n  wrong\n")
        self.write(task(node(1, "confirmed") + node(2, "confirmed", parent=1, extra="Evidence:\n- for: ran\n")
                        + node(3, parent=2) + node(4, "parked", parent=1), log))
        self.commit()
        self.assertEqual(dfs_tree.delete_node("W1", "W1.2"), ["W1.2", "W1.3"])
        t = dfs_tree.load("W1")
        self.assertEqual(list(dfs_tree.by_id(t)), ["W1.1", "W1.4"])
        entry = [e for e in t["log"] if e["kind"] == "delete"][0]
        self.assertEqual(entry["args"], ["W1.2", "W1.3"])
        self.assertIn("### W1.2 · step 2", entry["body"])
        self.assertIn("- for: ran", entry["body"])
        self.assertEqual(dfs_tree.next_node_id(t, ""), "W1.5")
        self.assertEqual(dfs_tree.corrections(t), [])   # the correction has nothing left to settle
        subprocess.run("git add -A .dfs", shell=True, cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 0, out)
        with self.assertRaises(ValueError):
            dfs_tree.delete_node("W1", "W1.2")
        dfs_tree.delete_node("W1", "W1.4")
        self.assertEqual(dfs_tree.next_node_id(dfs_tree.load("W1"), ""), "W1.5")

    def test_a_node_an_open_raise_names_is_not_deleted(self):
        self.write(task(node(1) + node(2, parent=1), "- 2026-09-25T09:03:00Z · raise · W1.2\n  which?\n"))
        with self.assertRaises(ValueError) as c:
            dfs_tree.delete_node("W1", "W1.1")
        self.assertIn("answer it first", str(c.exception))
        self.assertEqual(list(dfs_tree.by_id(dfs_tree.load("W1"))), ["W1.1", "W1.2"])

    def test_a_node_removed_with_no_delete_entry_is_still_refused(self):
        self.write(task(node(1) + node(2)))
        self.commit()
        self.write(task(node(1)))
        code, out = self.run_check()
        self.assertEqual(code, 1, out)
        self.assertIn("node W1.2 was removed", out)

    def test_a_task_that_is_not_there_is_refused_and_a_plain_delete_still_is(self):
        with self.assertRaises(ValueError):
            dfs_tree.delete_task("W9")
        self.write(task(node(1)))
        self.commit()
        subprocess.run("git rm -q .dfs/items/W1.md", shell=True, cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 1, out)
        self.assertIn("was deleted", out)

    LOG = ("- 2026-09-25T09:00:00Z · session · work\n"
           "- 2026-09-25T09:01:00Z · session · critic\n"
           "- 2026-09-25T09:02:00Z · session · work\n"
           "- 2026-09-25T09:03:00Z · raise · W1.1\n  which?\n\n  **this** or that\n"
           "- 2026-09-25T09:04:00Z · answer · 2026-09-25T09:03:00Z\n  this\n"
           "- 2026-09-25T09:05:00Z · session · work\n")

    def counts(self):
        t = dfs_tree.load("W1")
        return (dfs_tree.sessions_since_author(t), dfs_tree.sessions_since_critic(t),
                [e["ts"] for e in dfs_tree.open_raises(t)],
                [e["ts"] for e in dfs_tree.unacted_answers(t)],
                dfs_state.progress(t), [e["text"] for e in t["log"]])

    def test_compact_moves_the_logs_past_and_leaves_every_count_as_it_was(self):
        self.write(task(node(1), self.LOG))
        self.commit()
        before = self.counts()
        self.assertEqual(dfs_tree.compact("W1"), 4)
        self.assertEqual(self.counts(), before)
        kept = dfs_tree.parse((self.root / ".dfs/items/W1.md").read_text(), "W1")["log"]
        self.assertEqual([e["kind"] for e in kept], ["answer", "session"])
        subprocess.run("git add .dfs", shell=True, cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 0, out)
        self.commit()
        self.assertEqual(dfs_tree.compact("W1"), 0)

    def test_splitlog_moves_the_whole_log_to_the_log_file_and_load_is_unchanged(self):
        self.write(task(node(1), self.LOG))
        self.commit()
        before = self.counts()
        self.assertEqual(dfs_tree.split_log("W1"), 6)
        self.assertEqual(self.counts(), before)
        text = (self.root / ".dfs/items/W1.md").read_text()
        self.assertNotIn("## Log", text)
        self.assertNotIn("session", text)
        moved = dfs_tree.log_part("W1").read_text()
        self.assertIn("  **this** or that", moved, "an entry moves verbatim, body and all")
        self.assertEqual(len(dfs_tree.parse_log(moved)), 6)
        subprocess.run("git add .dfs", shell=True, cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 0, out)
        self.commit()
        self.assertEqual(dfs_tree.split_log("W1"), 0)
        dfs_tree.append_log("W1", "session", ["work"])
        self.assertEqual(len(dfs_tree.parse_log(dfs_tree.log_part("W1").read_text())), 7)

    def test_a_half_done_splitlog_is_finished_by_the_next_without_a_duplicate(self):
        self.write(task(node(1), self.LOG))
        dfs_tree.log_part("W1").write_text("# W1 · log\n\n" + self.LOG)   # killed after the file
        before = self.counts()
        dfs_tree.split_log("W1")
        self.assertEqual(self.counts(), before)
        self.assertEqual(len(dfs_tree.parse_log(dfs_tree.log_part("W1").read_text())), 6)

    def test_compact_moves_the_log_files_past_to_the_archive(self):
        self.write(task(node(1)))
        dfs_tree.log_part("W1").write_text("# W1 · log\n\n" + self.LOG)
        self.commit()
        before = self.counts()
        self.assertEqual(dfs_tree.compact("W1"), 4)
        self.assertEqual(self.counts(), before)
        kept = dfs_tree.parse_log(dfs_tree.log_part("W1").read_text())
        self.assertEqual([e["kind"] for e in kept], ["answer", "session"])
        subprocess.run("git add .dfs", shell=True, cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 0, out)

    def test_the_briefing_names_the_log_file_and_its_size_and_says_to_open_it_only_for_an_entry(self):
        self.write(task(node(1), self.LOG))
        old = dfs_state.brief("W1")
        self.assertIn("its Log what everyone has said about it", old)
        dfs_tree.split_log("W1")
        new = dfs_state.brief("W1")
        self.assertIn("`.dfs/items/W1.log.md` (~", new)
        self.assertIn("for an entry's full text", new)
        self.assertNotIn("its Log what everyone has said", new)
        self.assertNotIn("session · work", new, "the log's text is not loaded into the briefing")

    def test_the_briefing_hands_the_digest_and_not_a_settled_nodes_approach(self):
        self.write(task(node(1, "confirmed", extra="Approach: the long way round\nDetermination: it worked\n")
                        + node(2, parent=1, extra="Approach: do the next thing\n"), self.LOG))
        b = dfs_state.brief("W1")
        digest = b[b.index("### The task, as a digest"):]
        self.assertIn("- W1.1 [confirmed] step 1 — it worked", digest)
        self.assertIn("Approach: do the next thing", digest)
        self.assertNotIn("the long way round", b)
        self.assertIn("tree.py show W1 <id>", b)
        self.assertIn("need not read the file whole", b)

    def test_the_briefing_does_not_say_the_log_is_all_in_the_file_while_the_task_still_has_a_log(self):
        self.write(task(node(1), self.LOG))
        dfs_tree.append_log("W1", "answer", "x")        # a new entry goes to the log file
        note = dfs_state.brief("W1")
        self.assertIn("`.dfs/items/W1.log.md` (~", note)
        self.assertIn("older ones are in its `## Log`", note)
        self.assertNotIn("its log is not in it", note)

    def test_shelve_moves_determined_plans_and_every_reader_sees_them_as_before(self):
        self.write(task(node(1, "confirmed", extra="Approach: cut it\n  thin\nHypothesis: it holds\n"
                                                   "Evidence:\n- for: it ran\nDetermination: yes\n")
                        + node(2, "open", parent=1, extra="Approach: go on\nHypothesis: more\n"),
                        self.LOG))
        self.commit()
        before = (self.counts(), dfs_state.content(dfs_tree.load("W1")))
        self.assertEqual(dfs_tree.shelve("W1"), 2)
        text = (self.root / ".dfs/items/W1.md").read_text()
        self.assertIn("Approach: archived.\nHypothesis: archived.\n", text)
        self.assertNotIn("thin", text)
        self.assertIn("Approach: go on", text, "an open node is not history")
        t = dfs_tree.load("W1")
        self.assertEqual(dfs_tree.by_id(t)["W1.1"]["fields"]["Approach"], "cut it thin")
        self.assertEqual(dfs_tree.by_id(t)["W1.1"]["from_archive"], {"Approach", "Hypothesis"})
        self.assertEqual((self.counts(), dfs_state.content(t)), before)
        subprocess.run("git add .dfs", shell=True, cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 0, out)
        self.commit()
        self.assertEqual(dfs_tree.shelve("W1"), 0, "a second shelve moves nothing")
        with self.assertRaises(ValueError):
            dfs_tree.shelve("W1", ("W1.2",))

    def over_budget_after_shelve(self, over_by=75):
        """A committed task file `over_by` tokens over the budget AFTER a shelve: W1.1 is
        confirmed with a long Approach, W1.2 is open and carries bulk Evidence. Returns the
        text of W1.1's Approach, so a test can size what shelving it saves."""
        saved = "Approach: " + "move me to the archive. " * 40 + "\n"
        small = len(task(node(1, "confirmed", extra="Approach: archived.\n")
                         + node(2, "confirmed", extra="Evidence:\n"), self.LOG))
        pad = dfs_state.FILE_CEILING * 4 + over_by * 4 - small
        self.write(task(node(1, "confirmed", extra=saved)
                        + node(2, "confirmed", extra="Evidence:\n- for: " + "x" * pad + "\n"), self.LOG))
        self.commit()
        return saved

    def test_a_node_added_to_a_file_still_over_budget_after_shelve_is_refused(self):
        self.over_budget_after_shelve()
        self.assertEqual(dfs_tree.shelve("W1"), 1)
        self.commit()   # shrank, still over: the check only notes it
        text = (self.root / ".dfs/items/W1.md").read_text()
        self.assertGreater(len(text) // 4, dfs_state.FILE_CEILING)
        self.write(text.replace("## Log", node(3, parent=2, extra="Approach: " + "one more step. " * 30
                                                + "\n") + "## Log"))
        subprocess.run("git add .dfs", shell=True, cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 1, out)
        self.assertIn("GREW it", out)

    def test_shelve_says_how_far_over_the_budget_the_file_still_is_and_what_to_shelve_next(self):
        long = "Approach: " + "move me to the archive. " * 40 + "\n"
        shelved = lambda pad: task(node(1, "confirmed", extra="Approach: archived.\n")
                                   + node(2, "confirmed", extra="Evidence:\n- for: " + "x" * pad + "\n")
                                   + node(3, "confirmed", extra="Approach: archived.\n"), self.LOG)
        pad = dfs_state.FILE_CEILING * 4 - 400 - len(shelved(0))   # both shelved: 100 tokens under
        self.write(task(node(1, "confirmed", extra=long)
                        + node(2, "confirmed", extra="Evidence:\n- for: " + "x" * pad + "\n")
                        + node(3, "confirmed", extra=long), self.LOG))
        self.commit()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(dfs_tree.main(["tree.py", "shelve", "W1", "W1.1"]), 0)
        self.assertIn("still ~", out.getvalue())
        self.assertIn("over the 40,000 budget", out.getvalue())
        self.assertIn("tree.py shelve W1 W1.3", out.getvalue())
        self.assertNotIn("W1.1 ", out.getvalue().split("Shelve next")[1])
        self.commit()
        grown = (self.root / ".dfs/items/W1.md").read_text().replace(
            "## Log", node(4, parent=2, extra="Approach: " + "one more step. " * 20 + "\n") + "## Log")
        self.write(grown)
        subprocess.run("git add .dfs", shell=True, cwd=self.root, check=True)
        self.assertEqual(self.run_check("--staged")[0], 1)
        subprocess.run("git reset -q --hard", shell=True, cwd=self.root, check=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(dfs_tree.main(["tree.py", "shelve", "W1", "W1.3"]), 0)
        self.assertNotIn("still ~", out.getvalue(), "under the budget: nothing more to say")
        self.write((self.root / ".dfs/items/W1.md").read_text().replace(
            "## Log", node(4, parent=2, extra="Approach: " + "one more step. " * 20 + "\n") + "## Log"))
        subprocess.run("git add .dfs", shell=True, cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 0, out)

    def test_a_file_over_the_budget_takes_a_node_while_its_digest_is_under_it(self):
        pad = dfs_state.HANDOFF_BUDGET * 4 + 800
        self.write(task(node(1, "confirmed", extra="Evidence:\n- for: " + "x" * pad + "\nDetermination: ok\n"),
                        self.LOG))
        self.commit()
        text = (self.root / ".dfs/items/W1.md").read_text()
        self.assertGreater(len(text) // 4, dfs_state.HANDOFF_BUDGET)
        self.write(text.replace("## Log", node(2, parent=1, extra="Approach: next\n") + "## Log"))
        subprocess.run("git add .dfs", shell=True, cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 0, out)

    def test_a_node_that_takes_the_digest_past_the_budget_is_refused(self):
        self.write(task(node(1, "confirmed", extra="Determination: ok\n"), self.LOG))
        self.commit()
        text = (self.root / ".dfs/items/W1.md").read_text()
        big = "Approach: " + "y" * (dfs_state.HANDOFF_BUDGET * 4) + "\n"
        self.write(text.replace("## Log", node(2, parent=1, extra=big) + "## Log"))
        subprocess.run("git add .dfs", shell=True, cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 1, out)
        self.assertIn("the digest a session reads of it", out)

    def test_shelve_moves_a_determination_leaving_its_first_clause_and_the_check_holds_it_to_that(self):
        det = ("Confirmed: the washes are now clearly tinted in dark, every rule applies in all four "
               "theme combinations and the text colours keep their contrast on them.")
        self.write(task(node(1, "confirmed", extra="Approach: cut it\nDetermination: %s\n" % det)
                        + node(2, "confirmed", extra="Determination: Confirmed: ok.\n"), self.LOG))
        self.commit()
        before = (self.counts(), dfs_state.content(dfs_tree.load("W1")))
        self.assertEqual(dfs_tree.shelve("W1"), 2, "the Approach and the long Determination; the short one saves nothing")
        text = (self.root / ".dfs/items/W1.md").read_text()
        stub = "Determination: Confirmed: the washes are now clearly tinted in dark (archived.)\n"
        self.assertIn(stub, text)
        self.assertNotIn("contrast", text)
        self.assertIn("Determination: Confirmed: ok.\n", text)
        t = dfs_tree.load("W1")
        self.assertEqual(dfs_tree.by_id(t)["W1.1"]["fields"]["Determination"], det)
        self.assertEqual((self.counts(), dfs_state.content(t)), before)
        subprocess.run("git add .dfs", shell=True, cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 0, out)
        self.commit()
        self.assertEqual(dfs_tree.shelve("W1"), 0, "a second shelve moves nothing")
        # a stub the archive does not back, or one with a clause of its own, is an edit of history
        path = self.root / ".dfs/items/W1.md"
        for edit in (lambda x: x.replace("tinted in dark (archived.)", "tinted (archived.)"),
                     lambda x: x.replace("Confirmed: ok.", "Confirmed: nothing.")):
            path.write_text(edit(text))
            subprocess.run("git add .dfs", shell=True, cwd=self.root, check=True)
            code, out = self.run_check("--staged")
            self.assertNotEqual(code, 0, out)
            self.assertIn("Determination", out)
            subprocess.run("git checkout -q -- .dfs && git reset -q", shell=True, cwd=self.root, check=True)

    def test_an_added_node_is_open_numbered_next_and_passes_the_check(self):
        self.write(task(node(1), self.LOG))
        self.commit()
        nid = dfs_tree.add_node("W1", "  try   the other way ", "W1.1", "swap the\nparser")
        self.assertEqual(nid, "W1.2")
        top = dfs_tree.add_node("W1", "something apart")
        self.assertEqual(top, "W1.3")
        nodes = dfs_tree.by_id(dfs_tree.load("W1"))
        self.assertEqual(nodes["W1.2"]["title"], "try the other way")
        self.assertEqual((nodes["W1.2"]["status"], nodes["W1.2"]["parent"]), ("open", "W1.1"))
        self.assertEqual(nodes["W1.2"]["fields"]["Approach"], "swap the parser")
        self.assertIsNone(nodes["W1.3"]["parent"])
        subprocess.run("git add .dfs", shell=True, cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 0, out)
        with self.assertRaises(ValueError):
            dfs_tree.add_node("W1", "orphan", "W1.9")
        with self.assertRaises(ValueError):
            dfs_tree.add_node("W1", "   ")

    def test_an_edited_task_changes_its_name_and_goal_and_nothing_else(self):
        self.write(task(node(1, "confirmed"), self.LOG))
        self.commit()
        before = dfs_tree.load("W1")
        dfs_tree.edit_task("W1", "  A  new   name ", "Line one.\n\nLine two.\n")
        t = dfs_tree.load("W1")
        self.assertEqual((t["name"], t["goal"]), ("A new name", "Line one.\n\nLine two."))
        self.assertEqual(t["title"], "# W1 \u00b7 A new name")
        self.assertEqual([n["raw"] for n in t["nodes"]], [n["raw"] for n in before["nodes"]])
        self.assertEqual([e["text"] for e in t["log"]], [e["text"] for e in before["log"]])
        subprocess.run("git add .dfs", shell=True, cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 0, out)
        with self.assertRaises(ValueError):
            dfs_tree.edit_task("W1", "  ", "goal")
        with self.assertRaises(ValueError):
            dfs_tree.edit_task("W1", "name", " \n")
        with self.assertRaises(FileNotFoundError):
            dfs_tree.edit_task("W9", "name", "goal")

    def test_a_goal_with_a_section_heading_line_is_refused_and_the_file_is_untouched(self):
        self.write(task(node(1, "confirmed"), self.LOG))
        path = dfs_tree.part_path("W1")
        before = path.read_bytes()
        for goal in ("Why\n\n## Why not\nbecause", "x\n## Log\ny", "## Tree"):
            with self.assertRaises(ValueError):
                dfs_tree.edit_task("W1", "name", goal)
            self.assertEqual(path.read_bytes(), before)
        dfs_tree.edit_task("W1", "name", "A ## in the middle\n### Sub\n## Why?")
        t = dfs_tree.load("W1")
        self.assertEqual(t["goal"], "A ## in the middle\n### Sub\n## Why?")
        self.assertEqual(t["order"], ["Goal", "Tree", "Log"])

    def test_a_task_with_no_goal_section_gets_one_first_when_edited(self):
        self.write(task(node(1), self.LOG).replace("## Goal\n\nMake it work.\n\n", ""))
        self.assertNotIn("Goal", dfs_tree.load("W1")["order"])
        dfs_tree.edit_task("W1", "name", "Now there is one.")
        t = dfs_tree.load("W1")
        self.assertEqual((t["goal"], t["order"]), ("Now there is one.", ["Goal", "Tree", "Log"]))

    def test_an_approach_with_heading_like_lines_stays_one_line_in_its_node(self):
        self.write(task(node(1), self.LOG))
        dfs_tree.edit_node("W1", "W1.1", "t", "first\n## Log\n### W1.9 \u00b7 not a node\nlast")
        t = dfs_tree.load("W1")
        self.assertEqual(t["order"], ["Goal", "Tree", "Log"])
        self.assertEqual([n["id"] for n in t["nodes"]], ["W1.1"])
        self.assertEqual(t["nodes"][0]["fields"]["Approach"], "first ## Log ### W1.9 \u00b7 not a node last")

    def test_an_edited_node_changes_its_title_and_approach_only_while_undetermined(self):
        self.write(task(node(1, "confirmed", extra="Approach: done.\nDetermination: Confirmed: ok.\n")
                        + node(2, parent=1, extra="Approach: old way,\n  wrapped on.\nHypothesis: it holds. Wrong if not.\n")
                        + node(3, "parked", parent=1) + node(4, parent=3, extra="Approach: archived.\n"), self.LOG))
        self.commit()
        dfs_tree.edit_node("W1", "W1.2", "  new   title ", "the\nnew way")
        dfs_tree.edit_node("W1", "W1.3", "now with one", "added approach")
        t = dfs_tree.by_id(dfs_tree.load("W1"))
        self.assertEqual((t["W1.2"]["title"], t["W1.2"]["fields"]["Approach"]), ("new title", "the new way"))
        self.assertEqual(t["W1.2"]["fields"]["Hypothesis"], "it holds. Wrong if not.")
        self.assertEqual((t["W1.2"]["status"], t["W1.2"]["parent"]), ("open", "W1.1"))
        self.assertEqual(t["W1.3"]["fields"]["Approach"], "added approach")
        self.assertEqual(t["W1.3"]["raw"][1:4], ["Parent: W1.1", "Status: parked", "Approach: added approach"])
        dfs_tree.edit_node("W1", "W1.3", "now with one", "")
        self.assertNotIn("Approach", dfs_tree.by_id(dfs_tree.load("W1"))["W1.3"]["fields"])
        self.assertEqual(dfs_tree.by_id(dfs_tree.load("W1"))["W1.1"]["raw"], t["W1.1"]["raw"])
        subprocess.run("git add .dfs", shell=True, cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 0, out)
        for nid, title in (("W1.1", "x"), ("W1.4", "x"), ("W1.9", "x"), ("W1.2", " ")):
            with self.assertRaises(ValueError, msg=nid):
                dfs_tree.edit_node("W1", nid, title, "")

    def test_a_started_node_is_edited_and_checked_and_then_ruled(self):
        self.write(task(node(1, "started", extra="Approach: old way.\n"), self.LOG))
        self.commit()
        dfs_tree.edit_node("W1", "W1.1", "new", "new way")
        self.assertEqual(dfs_tree.by_id(dfs_tree.load("W1"))["W1.1"]["status"], "started")
        subprocess.run("git add .dfs", shell=True, cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 0, out)
        self.commit()
        self.write(task(node(1, "confirmed", extra="Approach: new way.\nDetermination: Confirmed: ok.\n"), self.LOG))
        subprocess.run("git add .dfs", shell=True, cwd=self.root, check=True)
        code, out = self.run_check("--staged")
        self.assertEqual(code, 0, out)

    def test_start_marks_an_open_node_in_the_working_copy_only(self):
        self.write(task(node(1, "confirmed", extra="Approach: done.\nDetermination: Confirmed: ok.\n")
                        + node(2, parent=1, extra="Approach: next.\n") + node(3, "parked", parent=1)
                        + "### W1.4 · bare\nParent: W1.2\n\n", self.LOG))
        self.commit()
        self.assertEqual(dfs_tree.start_node("W1", "W1.2"), "W1.2")
        dfs_tree.start_node("W1", "W1.2")
        dfs_tree.start_node("W1", "W1.4")
        t = dfs_tree.by_id(dfs_tree.load("W1"))
        self.assertEqual((t["W1.2"]["status"], t["W1.4"]["status"]), ("started", "started"))
        self.assertEqual(t["W1.2"]["raw"][1:4], ["Parent: W1.1", "Status: started", "Approach: next."])
        self.assertEqual(t["W1.4"]["raw"][1:3], ["Parent: W1.2", "Status: started"])
        self.assertEqual(t["W1.1"]["raw"], dfs_tree.by_id(dfs_tree.parse(
            subprocess.run(["git", "show", "HEAD:.dfs/items/W1.md"], cwd=self.root,
                           capture_output=True, text=True, check=True).stdout, "W1"))["W1.1"]["raw"])
        for nid in ("W1.1", "W1.3", "W1.9"):
            with self.assertRaises(ValueError, msg=nid):
                dfs_tree.start_node("W1", nid)
        self.assertEqual(dfs_tree.main(["tree.py", "start", "W1", "W1.2"]), 0)

    def test_the_work_briefing_tells_a_session_to_mark_its_node_started(self):
        self.write(task(node(1, extra="Approach: go.\n"), self.LOG))
        self.commit()
        brief = dfs_state.brief("W1")
        self.assertIn("tree.py start W1 <node>", brief)
        self.assertIn("commits nothing", brief)

    def test_the_work_briefing_carries_the_picture_the_author_attached_to_a_correction(self):
        self.write(task(node(1, "confirmed", extra="Approach: done.\nDetermination: Confirmed: ok.\n"), self.LOG))
        self.commit()
        ref = "![the bar.png](.dfs/artefacts/0f1e2d3c-4b5a-4968-8776-655443322110.png)"
        dfs_tree.append_log("W1", "correct", ["W1.1", "refuted"], "The bar is cut off:\n" + ref)
        self.assertIn("  " + ref, dfs_state.brief("W1"))

    def test_the_work_briefing_says_a_correction_cuts_nothing_and_names_prunes(self):
        self.write(task(node(1, "confirmed", extra="Approach: done.\nDetermination: Confirmed: ok.\n")
                        + node(2, "confirmed", 1, extra="Approach: built on it.\nDetermination: ok.\n"),
                        self.LOG))
        self.commit()
        dfs_tree.append_log("W1", "correct", ["W1.1"], "Wrong premise.")
        brief = dfs_state.brief("W1")
        self.assertIn("Nothing is cut for you", brief)
        self.assertIn("`Prunes:`", brief)
        self.assertNotIn("Everything below W1.1", brief)
        # the older shape is still told, once, as what it was
        dfs_tree.append_log("W1", "correct", ["W1.1", "confirmed"], "Right after all.")
        self.assertIn("an older kind of correction", dfs_state.brief("W1"))

    def test_the_work_briefing_shows_what_the_author_deleted(self):
        self.write(task(node(1, "confirmed", extra="Approach: done.\nDetermination: Confirmed: ok.\n")
                        + node(2, parent=1, extra="Approach: a doomed idea.\n"), self.LOG))
        self.commit()
        dfs_tree.delete_node("W1", "W1.2")
        brief = dfs_state.brief("W1")
        self.assertIn("**Deleted** by the author", brief)
        self.assertIn("W1.2", brief)
        self.assertIn("> Approach: a doomed idea.", brief)

    def test_the_authors_words_stay_with_the_node(self):
        log = (self.LOG + "- 2026-09-25T09:10:00Z · raise · W1.1\n  Which way?\n"
               "- 2026-09-25T09:11:00Z · answer · 2026-09-25T09:10:00Z\n  The second.\n"
               "- 2026-09-25T09:12:00Z · correct · W1.1 · refuted\n  It leaks.\n")
        self.write(task(node(1, "confirmed", extra="Hypothesis: it holds. Wrong if it leaks.\n"
                                                   "Determination: Confirmed: fine.\n"), log))
        t = dfs_tree.load("W1")
        st = dfs_tree.story(t, "W1.1")
        self.assertEqual([(r["body"].strip(), a["body"].strip()) for r, a in st["answered"]],
                         [("which?\n\n**this** or that", "this"), ("Which way?", "The second.")])
        self.assertEqual(st["overruled"]["body"].strip(), "It leaks.")
        self.assertEqual(dfs_tree.assumed(t), [], "refuted by the author, so moot")
        self.assertEqual(dfs_tree.split_falsifier("It holds. Wrong if it leaks."),
                         ("It holds.", "it leaks."))
        self.assertEqual(dfs_tree.split_falsifier(dfs_tree.without_page(
            "It holds. Wrong if it leaks. .dfs/artefacts/e1ab3804-4db6-4358-a8dc-45beed23a27c.html")),
            ("It holds.", "it leaks."))
        self.assertEqual(dfs_tree.without_page(None), "")

    def test_notes_are_the_remarks_that_came_with_a_verdict(self):
        log = self.LOG + "- 2026-09-25T09:13:00Z · review · ok\n  `_locks` grows.\n- 2026-09-25T09:14:00Z · critic · ok\n"
        self.write(task(node(1), log))
        self.assertEqual(dfs_tree.notes(dfs_tree.load("W1")),
                         [("review", "2026-09-25T09:13:00Z", "ok", "`_locks` grows.")])

    def test_notes_are_grouped_by_the_session_that_wrote_them_newest_first(self):
        log = ("- 2026-09-25T10:00:00Z · session · review · run-1\n"
               "- 2026-09-25T10:05:00Z · review · issues\n  W1.2 is wrong.\n"
               "- 2026-09-25T10:06:00Z · end · review · ok · peak 1\n"
               "- 2026-09-25T10:07:00Z · review · ok\n  By hand.\n"
               "- 2026-09-25T11:00:00Z · session · critic · run-2\n"
               "- 2026-09-25T11:04:00Z · critic · ok\n  W1.1 holds.\n"
               "- 2026-09-25T11:05:00Z · end · critic · ok · peak 1\n"
               "- 2026-09-25T12:00:00Z · session · review · run-3\n"
               "- 2026-09-25T12:01:00Z · review · ok\n")
        self.write(task(node(1), self.LOG + log))
        self.assertEqual(dfs_tree.note_sessions(dfs_tree.load("W1")), [
            dict(kind="critic", ts="2026-09-25T11:00:00Z", run="run-2",
                 notes=[("2026-09-25T11:04:00Z", "ok", "W1.1 holds.")]),
            dict(kind="review", ts="2026-09-25T10:07:00Z", run="",
                 notes=[("2026-09-25T10:07:00Z", "ok", "By hand.")]),
            dict(kind="review", ts="2026-09-25T10:00:00Z", run="run-1",
                 notes=[("2026-09-25T10:05:00Z", "issues", "W1.2 is wrong.")])])

    def test_a_node_that_asks_is_assumed_too(self):
        self.write(task(node(1, extra="Ask: Should it warn or fail?\n"), self.LOG))
        self.assertEqual(dfs_tree.assumed(dfs_tree.load("W1")), ["W1.1"])

    def test_a_node_the_author_has_ruled_on_is_no_longer_flagged(self):
        """Corrected by the author, the assumption is answered. The older `confirmed` line counts too."""
        hyp = "Hypothesis: it holds. Wrong if it leaks.\n"
        for verdict in ("", " · refuted", " · confirmed"):
            self.write(task(node(1, "confirmed", extra=hyp) + node(2, "confirmed", 1, extra=hyp),
                            self.LOG + "- 2026-09-25T09:12:00Z · correct · W1.1%s\n  Seen.\n" % verdict))
            self.assertEqual(dfs_tree.assumed(dfs_tree.load("W1")), ["W1.2"], verdict)

    def test_a_node_that_points_instead_of_saying_gets_a_note_not_a_refusal(self):
        text = task(node(1, "open", extra="Approach: Fix what W1.0 found\n")
                    + node(2, "open", extra="Approach: In src/cache.py get_or_set, take a "
                                            "per-key lock, re-check the cache inside it.\n")
                    + node(3, "open"), self.LOG)
        notes = dfs_check.standalone_notes("W1", text)
        self.assertEqual(len(notes), 1)
        self.assertIn("W1.1 Approach", notes[0])
        self.assertEqual(dfs_check.standalone_notes("W1", text, head=text), [],
                         "only nodes that are new in this change")
        self.write(text)
        self.commit()
        code, out = self.run_check()
        self.assertEqual(code, 0, out)

    def test_a_verdict_given_across_a_compact_is_still_counted(self):
        old = "- 2026-09-25T09:01:30Z · critic · ok\n"
        log = self.LOG.replace("- 2026-09-25T09:02:00Z", old + "- 2026-09-25T09:02:00Z")
        self.write(task(node(1), log))
        self.commit()
        before = dfs_state.verdicts("W1", "critic")
        self.write(task(node(1), log + "- 2026-09-25T09:06:00Z · critic · issues\n  W1.2\n"))
        self.assertEqual(dfs_tree.compact("W1"), 5)
        items = (self.root / ".dfs/items/W1.md").read_text()
        self.assertNotIn(old, items)
        self.assertEqual((before, dfs_state.verdicts("W1", "critic")), (1, 2))
        self.assertEqual(dfs_state.verdicts("W1", "review"), 0)

    def test_only_the_past_moves_and_only_whole_under_log(self):
        head = task(node(1), self.LOG)
        entry = "- 2026-09-25T09:02:00Z · session · work\n"
        gone = head.replace(entry, "")
        self.assertEqual(dfs_check.check_history("W1", gone, head, "**Log**:\n" + entry), [])
        for arc in ("", entry, "**W1.1 Evidence**:\n" + entry,
                    "**Log**:\n- 2026-09-25T09:02:00Z · session · work · x\n"):
            self.assertIn("log only grows",
                          " ".join(dfs_check.check_history("W1", gone, head, arc)), arc)
        late = "- 2026-09-25T09:05:00Z · session · work\n"
        self.assertIn("log only grows", " ".join(dfs_check.check_history(
            "W1", head.replace(late, ""), head, "**Log**:\n" + late)))

    def test_an_answer_may_name_a_raise_the_archive_holds(self):
        raise_ = "- 2026-09-25T09:03:00Z · raise · W1.1\n  which?\n\n  **this** or that\n"
        now = task(node(1), self.LOG.replace(raise_, ""))
        self.assertIn("names no raise", " ".join(dfs_check.check_shape("W1", now)))
        self.assertEqual(dfs_check.check_shape("W1", now, "# W1\n\n**Log**:\n" + raise_), [])
        t = dfs_tree.with_archive(dfs_tree.parse(now, "W1"), "**Log**:\n" + raise_)
        self.assertEqual(dfs_tree.open_raises(t), [])

    def test_an_open_node_may_change_and_the_log_only_grows(self):
        head = task(node(1), "- 2026-09-25T09:00:00Z · session · work\n")
        now = head.replace("Status: open", "Status: confirmed")
        self.assertEqual(dfs_check.check_history("W1", now, head), [])
        gone = head.replace("- 2026-09-25T09:00:00Z · session · work\n", "")
        self.assertIn("log only grows", " ".join(dfs_check.check_history("W1", gone, head)))


class Voice(unittest.TestCase):
    """Who composed a text: the `by=` mark on a log entry and the `wrote` entry for a section."""

    def load(self, log, goal="Make it work.", extra=""):
        text = ("# W1 · sample\n\n## Goal\n\n%s\n\n%s## Tree\n\n%s\n## Log\n\n%s"
                % (goal, extra, node(1), log))
        return dfs_tree.parse(text, "W1")

    def entry(self, t, kind):
        return next(e for e in t["log"] if e["kind"] == kind)

    def test_a_marked_author_entry_reads_author_and_its_args_are_unchanged(self):
        t = self.load("- 2026-09-25T09:00:00Z · raise · W1.1\n  q?\n\n"
                      "- 2026-09-25T09:01:00Z · answer · 2026-09-25T09:00:00Z · by=author\n  yes\n")
        e = self.entry(t, "answer")
        self.assertEqual(e["args"], ["2026-09-25T09:00:00Z"])
        self.assertEqual(dfs_tree.voice(t, e), dict(who="author", session="", quotes=[], approved=False, owned=False))

    def test_a_marked_agent_entry_reads_agent_with_its_session_and_the_sourced_quotes_only(self):
        body = ("  Use the web form.\n  > keep the log readable\n  > by old tools\n  -- chat turn 4\n"
                "  > no source here\n  and a plain line\n")
        t = self.load("- 2026-09-25T09:00:00Z · correct · W1.1 · refuted · by=agent:chat-7\n" + body)
        e = self.entry(t, "correct")
        self.assertEqual(e["args"], ["W1.1", "refuted"])
        v = dfs_tree.voice(t, e)
        self.assertEqual((v["who"], v["session"]), ("agent", "chat-7"))
        self.assertEqual(v["quotes"], [dict(text="keep the log readable\nby old tools", source="chat turn 4")])

    def test_an_entry_with_no_mark_or_a_malformed_one_reads_unknown_and_still_counts_as_the_authors_pass(self):
        t = self.load("- 2026-09-25T09:00:00Z · accept\n\n"
                      "- 2026-09-25T09:01:00Z · accept · by=agent:\n\n"
                      "- 2026-09-25T09:02:00Z · accept · by=robot\n")
        self.assertEqual([dfs_tree.voice(t, e)["who"] for e in t["log"]], ["unknown"] * 3)
        self.assertEqual(len(dfs_tree.author_marks(t)), 3)

    def test_the_old_head_forms_parse_as_before(self):
        t = self.load("- 2026-09-25T09:00:00Z · correct · W1.1 · confirmed\n\n"
                      "- 2026-09-25T09:01:00Z · end · work · ok · by=x\n")
        self.assertEqual(t["log"][0]["args"], ["W1.1", "confirmed"])
        self.assertEqual(t["log"][1]["args"], ["work", "ok", "by=x"])   # only the author-side kinds carry it

    def test_a_section_reads_by_its_last_wrote_entry_while_its_text_is_unchanged(self):
        h = dfs_tree.section_hash("Make it work.")
        t = self.load("- 2026-09-25T09:00:00Z · wrote · Goal · by=agent:talk-2 · %s\n" % h)
        v = dfs_tree.voice_of_section(t, "Goal")
        self.assertEqual((v["who"], v["session"]), ("agent", "talk-2"))
        t = self.load("- 2026-09-25T09:00:00Z · wrote · Goal · by=agent:talk-2 · %s\n\n"
                      "- 2026-09-25T09:01:00Z · wrote · Goal · by=author · %s\n" % (h, h))
        self.assertEqual(dfs_tree.voice_of_section(t, "Goal")["who"], "author")

    def test_a_goal_agent_text_carries_the_authors_quotes_from_its_own_text(self):
        goal = "Agent extrapolation: log it.\n\n> make the log readable\n-- chat turn 1"
        h = dfs_tree.section_hash(goal)
        t = self.load("- 2026-09-25T09:00:00Z · wrote · Goal · by=agent:s · %s\n" % h, goal=goal)
        self.assertEqual(dfs_tree.voice_of_section(t, "Goal")["quotes"],
                         [dict(text="make the log readable", source="chat turn 1")])

    def test_a_section_edited_after_its_wrote_entry_reads_unknown(self):
        h = dfs_tree.section_hash("Make it work.")
        t = self.load("- 2026-09-25T09:00:00Z · wrote · Goal · by=author · %s\n" % h, goal="Make it work well.")
        self.assertEqual(dfs_tree.voice_of_section(t, "Goal")["who"], "unknown")

    def test_a_section_with_no_entry_or_no_text_reads_unknown(self):
        t = self.load("- 2026-09-25T09:00:00Z · session · work\n")
        self.assertEqual(dfs_tree.voice_of_section(t, "Goal")["who"], "unknown")
        self.assertEqual(dfs_tree.voice_of_section(t, "Background")["who"], "unknown")

    def test_background_is_read_on_its_own_wrote_entry(self):
        h = dfs_tree.section_hash("Why.")
        t = self.load("- 2026-09-25T09:00:00Z · wrote · Background · by=author · %s\n" % h,
                      extra="## Background\n\nWhy.\n\n")
        self.assertEqual(dfs_tree.voice_of_section(t, "Background")["who"], "author")
        self.assertEqual(dfs_tree.voice_of_section(t, "Goal")["who"], "unknown")


class WritingTheMark(InARepo):
    """The write path: `append_log`, `create_task`, `edit_task` and the `log` command take who composed the text."""

    def read(self):
        return dfs_tree.load("W1")

    def test_an_answer_correction_and_accept_logged_by_author_read_back_as_the_authors(self):
        self.write(task(node(1)))
        r = dfs_tree.append_log("W1", "raise", ["W1.1"], "q")
        dfs_tree.append_log("W1", "answer", [r], "yes", by="author")
        dfs_tree.append_log("W1", "correct", ["W1.1", "refuted"], "no", by="author")
        t = self.read()
        a, c = [e for e in t["log"] if e["kind"] in ("answer", "correct")]
        self.assertEqual((a["args"], c["args"]), ([r], ["W1.1", "refuted"]))
        self.assertEqual([dfs_tree.voice(t, e)["who"] for e in (a, c)], ["author", "author"])
        self.assertIn("· by=author", a["head"])

    def test_an_agent_entry_keeps_its_session_and_the_quotes_given_it_with_their_sources(self):
        self.write(task(node(1)))
        r = dfs_tree.append_log("W1", "raise", ["W1.1"], "q")
        dfs_tree.append_log("W1", "answer", [r], "Use the form.", by="agent:chat-3",
                            quotes=[dict(text="the form is fine", source="chat turn 2")])
        t = self.read()
        v = dfs_tree.voice(t, [e for e in t["log"] if e["kind"] == "answer"][0])
        self.assertEqual((v["who"], v["session"]), ("agent", "chat-3"))
        self.assertEqual(v["quotes"], [dict(text="the form is fine", source="chat turn 2")])
        self.assertEqual(dfs_tree.open_raises(t), [])        # an agent-written answer still answers

    def test_an_agent_mark_with_no_session_a_quote_with_no_source_or_a_bad_mark_is_refused_and_writes_nothing(self):
        self.write(task(node(1)))
        r = dfs_tree.append_log("W1", "raise", ["W1.1"], "q")
        before = (self.root / ".dfs" / "items" / "W1.log.md").read_text()
        for kw in (dict(by="agent:"), dict(by="agent"), dict(by="robot"),
                   dict(by="agent:s", quotes=[dict(text="x", source="")]),
                   dict(by="agent:s", body="> loose words\nno source"),
                   dict(by="author", quotes=[dict(text="x", source="s")]),
                   dict(quotes=[dict(text="x", source="s")])):
            body = kw.pop("body", "a")
            with self.assertRaises(ValueError, msg=str(kw)):
                dfs_tree.append_log("W1", "answer", [r], body, **kw)
        with self.assertRaises(ValueError):
            dfs_tree.append_log("W1", "session", ["work"], by="author")      # not a kind that is marked
        with self.assertRaises(ValueError):
            dfs_tree.append_log("W1", "wrote", ["Goal", "abc"])               # a wrote entry needs `by`
        self.assertEqual((self.root / ".dfs" / "items" / "W1.log.md").read_text(), before)

    def test_create_task_and_edit_task_log_who_composed_the_goal_and_an_unmarked_call_logs_none(self):
        (self.root / ".dfs" / "items" / "W1.md").unlink(missing_ok=True)
        tid = dfs_tree.create_task("sample", "Do it.", task="W1", by="agent:talk-1",
                                   quotes=[dict(text="do it", source="chat turn 1")])
        t = self.read()
        v = dfs_tree.voice_of_section(t, "Goal")
        self.assertEqual((tid, v["who"], v["session"]), ("W1", "agent", "talk-1"))
        self.assertEqual(v["quotes"], [dict(text="do it", source="chat turn 1")])
        dfs_tree.edit_task("W1", "sample", "Do it well.", by="author")
        self.assertEqual(dfs_tree.voice_of_section(self.read(), "Goal")["who"], "author")
        dfs_tree.edit_task("W1", "sample", "Do it best.")
        self.assertEqual(dfs_tree.voice_of_section(self.read(), "Goal")["who"], "unknown")

    def test_a_refused_mark_leaves_the_task_file_as_it_was(self):
        self.write(task(node(1)))
        before = (self.root / ".dfs" / "items" / "W1.md").read_text()
        with self.assertRaises(ValueError):
            dfs_tree.edit_task("W1", "sample", "New goal.", by="agent:")
        with self.assertRaises(ValueError):
            dfs_tree.create_task("other", "Goal", task="W2", by="agent:s", quotes=[dict(text="x", source="")])
        self.assertEqual((self.root / ".dfs" / "items" / "W1.md").read_text(), before)
        self.assertFalse((self.root / ".dfs" / "items" / "W2.md").exists())

    def test_the_log_command_takes_by_and_reads_the_quotes_from_the_body(self):
        self.write(task(node(1)))
        r = dfs_tree.append_log("W1", "raise", ["W1.1"], "q")
        body = "Go.\n> take the first\n-- chat turn 5\n"
        with mock.patch.object(dfs_tree, "read_body", return_value=body):
            self.assertEqual(dfs_tree.main(["tree.py", "log", "W1", "answer", r, "--by", "agent:chat-9"]), 0)
        t = self.read()
        v = dfs_tree.voice(t, [e for e in t["log"] if e["kind"] == "answer"][0])
        self.assertEqual((v["who"], v["session"], v["quotes"]),
                         ("agent", "chat-9", [dict(text="take the first", source="chat turn 5")]))
        with mock.patch.object(dfs_tree, "read_body", return_value="> loose\n"), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(dfs_tree.main(["tree.py", "log", "W1", "answer", r, "--by=agent:x"]), 2)

    def test_wrote_with_no_hash_marks_the_background_in_the_file_and_a_later_edit_voids_it(self):
        self.write(task(node(1)).replace("## Tree", "## Background\n\nWhy it is so.\n\n## Tree"))
        self.assertEqual(dfs_tree.voice_of_section(self.read(), "Background")["who"], "unknown")
        with mock.patch.object(dfs_tree, "read_body", return_value=""):
            self.assertEqual(dfs_tree.main(["tree.py", "log", "W1", "wrote", "Background", "--by", "agent:s"]), 0)
        v = dfs_tree.voice_of_section(self.read(), "Background")
        self.assertEqual((v["who"], v["session"]), ("agent", "s"))
        self.assertEqual(dfs_tree.voice_of_section(self.read(), "Goal")["who"], "unknown")
        p = self.root / ".dfs" / "items" / "W1.md"
        p.write_text(p.read_text().replace("Why it is so.", "Why it is not so."))
        self.assertEqual(dfs_tree.voice_of_section(self.read(), "Background")["who"], "unknown")

    def test_wrote_with_a_hash_still_works_and_without_by_or_with_no_text_is_refused(self):
        self.write(task(node(1)).replace("## Tree", "## Background\n\nWhy it is so.\n\n## Tree"))
        before = (self.root / ".dfs" / "items" / "W1.log.md")
        with self.assertRaises(ValueError):
            dfs_tree.append_log("W1", "wrote", ["Background"])                  # no `by`
        with self.assertRaises(ValueError):
            dfs_tree.append_log("W1", "wrote", ["Goal", "Background", "x"])    # too many args
        self.assertFalse(before.exists())
        with self.assertRaises(ValueError) as cm:
            dfs_tree.append_log("W1", "wrote", ["Notes"], by="agent:s")
        self.assertIn("Goal, Background", str(cm.exception))
        dfs_tree.append_log("W1", "wrote", ["Background", dfs_tree.section_hash("Why it is so.")], by="agent:s")
        self.assertEqual(dfs_tree.voice_of_section(self.read(), "Background")["who"], "agent")
        self.write(task(node(1)))                                                # no Background section now
        n = before.read_text()
        with self.assertRaises(ValueError) as cm:
            dfs_tree.append_log("W1", "wrote", ["Background"], by="agent:s")
        self.assertIn("no Background", str(cm.exception))
        self.assertEqual(before.read_text(), n)


class ApprovalAndOwn(InARepo):
    """Approval is recorded and stays agent text; unknown weighs as agent; `own` makes a text the author's."""

    def setUp(self):
        super().setUp()
        self.write(task(node(1)))
        self.raise_ts = dfs_tree.append_log("W1", "raise", ["W1.1"], "q")

    def t(self):
        return dfs_tree.load("W1")

    def entry(self, ts):
        return next(e for e in self.t()["log"] if e["ts"] == ts)

    def test_an_approved_agent_text_is_still_the_agents_and_says_it_was_approved(self):
        a = dfs_tree.append_log("W1", "answer", [self.raise_ts], "Use A.", by="agent:chat-1")
        dfs_tree.append_log("W1", "approve", [a], by="author")
        v = dfs_tree.voice(self.t(), self.entry(a))
        self.assertEqual((v["who"], v["session"], v["approved"], v["owned"]), ("agent", "chat-1", True, False))

    def test_an_unapproved_text_says_so_and_approving_a_section_follows_its_text(self):
        a = dfs_tree.append_log("W1", "answer", [self.raise_ts], "Use A.", by="agent:chat-1")
        self.assertFalse(dfs_tree.voice(self.t(), self.entry(a))["approved"])
        dfs_tree.edit_task("W1", "sample", "Goal one.", by="agent:talk-1")
        dfs_tree.append_log("W1", "approve", ["Goal"], by="author")
        v = dfs_tree.voice_of_section(self.t(), "Goal")
        self.assertEqual((v["who"], v["approved"]), ("agent", True))
        dfs_tree.edit_task("W1", "sample", "Goal two.", by="agent:talk-1")
        self.assertFalse(dfs_tree.voice_of_section(self.t(), "Goal")["approved"])

    def test_an_own_entry_makes_an_unmarked_text_the_authors_and_an_edit_after_it_makes_it_unknown_again(self):
        a = dfs_tree.append_log("W1", "answer", [self.raise_ts], "old words")      # no mark: unknown
        self.assertEqual(dfs_tree.voice(self.t(), self.entry(a))["who"], "unknown")
        dfs_tree.append_log("W1", "own", [a], by="author")
        self.assertEqual(dfs_tree.voice(self.t(), self.entry(a)), dict(
            who="author", session="", quotes=[], approved=False, owned=True))
        dfs_tree.edit_task("W1", "sample", "Older goal.")                           # section, no mark
        self.assertEqual(dfs_tree.voice_of_section(self.t(), "Goal")["who"], "unknown")
        dfs_tree.append_log("W1", "own", ["Goal"], by="author")
        self.assertEqual(dfs_tree.voice_of_section(self.t(), "Goal")["who"], "author")
        dfs_tree.edit_task("W1", "sample", "Older goal, changed.")
        self.assertEqual(dfs_tree.voice_of_section(self.t(), "Goal")["who"], "unknown")

    def test_an_own_or_approve_marked_by_an_agent_or_unmarked_is_refused_and_one_in_a_log_is_ignored(self):
        a = dfs_tree.append_log("W1", "answer", [self.raise_ts], "Use A.", by="agent:chat-1")
        log = self.root / ".dfs" / "items" / "W1.log.md"
        before = log.read_text()
        for kind in ("own", "approve"):
            for by in ("agent:chat-2", "agent:chat-1", None, ""):
                with self.assertRaises(ValueError, msg=(kind, by)):
                    dfs_tree.append_log("W1", kind, [a], by=by)
            with self.assertRaises(ValueError):
                dfs_tree.append_log("W1", kind, ["Goal"], by="agent:chat-2")
        self.assertEqual(log.read_text(), before)
        # a hand-written or older entry in the log that has no `by=author` counts for nothing
        for kind, mark in (("own", ""), ("own", " · by=agent:chat-2"), ("approve", ""), ("approve", " · by=agent:chat-2")):
            with log.open("a") as f:
                f.write("\n- 2099-01-0%dT00:00:00Z · %s · %s%s\n" % (1 + len(mark) % 7, kind, a, mark))
        v = dfs_tree.voice(self.t(), self.entry(a))
        self.assertEqual((v["who"], v["session"], v["owned"], v["approved"]), ("agent", "chat-1", False, False))
        u = dfs_tree.append_log("W1", "answer", [self.raise_ts], "old words")         # unknown
        with log.open("a") as f:
            f.write("\n- 2099-02-01T00:00:00Z · own · %s\n" % u)
        self.assertEqual(dfs_tree.voice(self.t(), self.entry(u))["who"], "unknown")
        dfs_tree.append_log("W1", "own", [u], by="author")                           # the author's own does
        self.assertEqual(dfs_tree.voice(self.t(), self.entry(u))["who"], "author")

    def test_an_agent_answer_correct_and_accept_count_as_the_authors_pass_as_before(self):
        a = dfs_tree.append_log("W1", "answer", [self.raise_ts], "go", by="agent:chat-1")
        t = self.t()
        self.assertEqual(dfs_tree.open_raises(t), [])
        self.assertEqual(dfs_tree.sessions_since_author(t), 0)
        dfs_tree.append_log("W1", "session", ["work", "r/1"])
        self.assertEqual(dfs_tree.sessions_since_author(self.t()), 1)
        dfs_tree.append_log("W1", "approve", [a], by="author")
        dfs_tree.append_log("W1", "own", [a], by="author")
        self.assertEqual(dfs_tree.sessions_since_author(self.t()), 1)       # approve and own are not a new pass
        self.assertEqual(len(dfs_tree.author_marks(self.t())), 1)
        dfs_tree.append_log("W1", "accept", by="agent:hub-2")
        self.assertEqual(dfs_tree.sessions_since_author(self.t()), 0)

    def test_the_accept_that_merges_a_tree_approves_none_of_its_texts(self):
        a = dfs_tree.append_log("W1", "answer", [self.raise_ts], "go", by="agent:chat-1")
        with mock.patch("branch.merge", return_value="none"):
            dfs_tree.append_log("W1", "accept", by="author")
        self.assertFalse(dfs_tree.voice(self.t(), self.entry(a))["approved"])

    def test_a_target_that_is_not_there_is_refused_and_writes_nothing(self):
        before = (self.root / ".dfs" / "items" / "W1.log.md").read_text()
        for kind, args in (("approve", ["2020-01-01T00:00:00Z"]), ("own", [self.raise_ts]),
                           ("own", ["Background"]), ("approve", []), ("own", ["Goal", "x"])):
            with self.assertRaises(ValueError, msg=str((kind, args))):
                dfs_tree.append_log("W1", kind, args, by="author")
        self.assertEqual((self.root / ".dfs" / "items" / "W1.log.md").read_text(), before)


class ReviewPromptWording(unittest.TestCase):
    def test_the_run_sh_review_line_says_a_correction_prunes_nothing_below_the_node(self):
        """Read from run.sh's source: the line `--review` prints after a correction must not say everything below the
        node is pruned, since a correction keeps its descendants and the next session decides."""
        src = (HERE / "run.sh").read_text()
        i = src.index('say("  -> corrected;')
        line = src[i:src.index("task))", i)]
        self.assertNotIn("everything below", line)
        self.assertIn("nothing below %s is pruned, the next session decides", line)
        self.assertIn("the siblings made after it are pruned", line)


class Tags(unittest.TestCase):
    def test_a_branch_name_sanitises_to_a_tag(self):
        for name, tag in (("fix-sync", "fix-sync"), ("rowan/Fix Sync!", "rowan-fix-sync"),
                          ("feature//x__y", "feature-x-y"), ("2026-plan", "b-2026-plan"),
                          ("---", "b"), ("a" * 50, "a" * 32)):
            self.assertEqual(dfs_paths.sanitise(name), tag, name)
            self.assertRegex(dfs_paths.sanitise(name), r"^%s$" % dfs_paths.TAG_RE)

    def test_a_tagged_id_splits_one_way(self):
        self.assertEqual(dfs_tree.split_id("W13.4"), ("W13", 4, ""))
        self.assertEqual(dfs_tree.split_id("W13.4@fix-sync"), ("W13", 4, "fix-sync"))
        self.assertEqual(dfs_tree.split_id("W30@fx.2@fx"), ("W30@fx", 2, "fx"))
        self.assertEqual(dfs_tree.split_id("W30@fx.2"), ("W30@fx", 2, ""))
        self.assertIsNone(dfs_tree.split_id("W13.4@Fix"))

    def test_a_part_is_named_by_its_path(self):
        self.assertEqual(dfs_tree.part_of("W13.md"), ("W13", ""))
        self.assertEqual(dfs_tree.part_of("W13/fx.md"), ("W13", "fx"))
        self.assertEqual(dfs_tree.part_of("W30@fx/fx.md"), ("W30@fx", "fx"))
        self.assertIsNone(dfs_tree.part_of("_TEMPLATE.md"))
        self.assertIsNone(dfs_tree.part_of("W13/Fx.md"))

    def test_a_tagged_node_parses_with_its_tag(self):
        t = dfs_tree.parse("# W1\n\n## Tree\n\n### W1.2@fx · step\nParent: W1.1\n"
                           "Status: open\n\n## Log\n", "W1")
        self.assertEqual([(nd["id"], nd["n"], nd["tag"]) for nd in t["nodes"]],
                         [("W1.2@fx", 2, "fx")])


class Branches(InARepo):
    """Two branches on one task: each writes its own part, and git merges them."""

    def git(self, cmd):
        return subprocess.run("git -c user.name=t -c user.email=t@t " + cmd, shell=True,
                              cwd=self.root, capture_output=True, text=True)

    def setUp(self):
        super().setUp()
        dfs_paths._TAG_CACHE.clear()
        self.addCleanup(dfs_paths._TAG_CACHE.clear)
        self.write(task(node(1, "confirmed") + node(2, parent=1),
                        "- 2026-09-25T09:00:00Z · session · work\n"))
        self.commit()

    def switch(self, cmd):
        r = self.git(cmd)
        self.assertEqual(r.returncode, 0, r.stderr)
        dfs_paths._TAG_CACHE.clear()

    def fx_part(self):
        return self.root / ".dfs" / "items" / "W1" / "fx.md"

    def add_fx_node(self):
        p = dfs_tree.ensure_part("W1")
        t = dfs_tree.parse(p.read_text(), "W1")
        t["nodes"].append(dfs_tree.parse(
            "## Tree\n\n### W1.1@fx · the other way\nParent: W1.1\nStatus: open\n", "W1")
            ["nodes"][0])
        p.write_text(dfs_tree.render(t))

    def check(self, *args):
        argv, out = sys.argv, io.StringIO()
        sys.argv = ["check.py", *args]
        try:
            with contextlib.redirect_stdout(out):
                return dfs_check.main(), out.getvalue()
        finally:
            sys.argv = argv

    def test_the_default_branch_has_no_tag_and_a_branch_has_its_own(self):
        self.assertEqual(dfs_paths.branch_tag(), "")
        self.switch("checkout -qb Fx")
        self.assertEqual(dfs_paths.branch_tag(), "fx")
        self.assertEqual(dfs_tree.path_for("W1"), self.fx_part())

    def test_a_detached_head_and_two_branches_with_one_tag_have_no_tag(self):
        self.switch("checkout -q --detach")
        with self.assertRaises(dfs_paths.NoBranch):
            dfs_paths.branch_tag()
        self.switch("checkout -q master")
        self.git("branch fix/sync")
        self.switch("checkout -qb fix-sync")
        with self.assertRaises(dfs_paths.NoBranch):
            dfs_paths.branch_tag()

    def test_a_branch_writes_its_own_part_and_works_its_own_node_first(self):
        self.switch("checkout -qb fx")
        self.assertEqual(dfs_tree.next_node_id(dfs_tree.load("W1")), "W1.1@fx")
        self.add_fx_node()
        dfs_tree.append_log("W1", "session", ["work"])
        self.assertIn("· session · work", dfs_tree.log_part("W1", "fx").read_text())
        self.assertNotIn("· session · work", self.fx_part().read_text())
        self.assertNotIn("W1.1@fx", (self.root / ".dfs/items/W1.md").read_text())
        t = dfs_tree.load("W1")
        self.assertEqual(dfs_tree.frontier(t)[0]["id"], "W1.1@fx")
        self.assertEqual(dfs_tree.frontier(dfs_tree.load("W1", here=""))[0]["id"], "W1.2")
        self.assertEqual(len(t["log"]), 2)
        self.assertEqual(dfs_tree.next_node_id(t), "W1.2@fx")
        self.assertEqual(dfs_state.task_ids(), ["W1"])

    def test_two_branches_on_one_task_merge_with_plain_git(self):
        self.switch("checkout -qb fx")
        self.add_fx_node()
        dfs_tree.append_log("W1", "session", ["work"])
        self.commit()
        self.switch("checkout -q master")
        t = dfs_tree.parse((self.root / ".dfs/items/W1.md").read_text(), "W1")
        t["nodes"].append(dfs_tree.parse("## Tree\n\n### W1.3 · a third way\nParent: W1.1\n"
                                         "Status: open\n", "W1")["nodes"][0])
        (self.root / ".dfs/items/W1.md").write_text(dfs_tree.render(t))
        dfs_tree.append_log("W1", "session", ["work"])
        self.commit()
        r = self.git("merge -q --no-edit fx")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        t = dfs_tree.load("W1")
        self.assertEqual(sorted(nd["id"] for nd in t["nodes"]),
                         ["W1.1", "W1.1@fx", "W1.2", "W1.3"])
        self.assertEqual(len([e for e in t["log"] if e["kind"] == "session"]), 3)
        rc, out = self.check()
        self.assertEqual(rc, 0, out)

    def worktree(self, task="W1"):
        wt = self.root / ".dfs" / "worktrees" / task
        r = self.git("worktree add -q %s -b dfs/%s" % (wt, task))
        self.assertEqual(r.returncode, 0, r.stderr)
        return wt

    def test_a_directory_left_after_the_merge_with_a_dangling_git_pointer_is_not_a_worktree(self):
        # W130 on 2026-11-05: the merge could not remove its worktree, `git worktree remove` had
        # already dropped the gitdir, and the leftover directory (no task file) read as a live
        # worktree: the finished task loaded as an empty tree.
        wt = self.worktree()
        self.assertEqual(dfs_paths.worktree("W1"), wt)
        self.assertEqual(dfs_paths.worktree_states(), [wt / ".dfs"])
        shutil.rmtree(self.root / ".git" / "worktrees")
        self.assertIsNone(dfs_paths.worktree("W1"))
        self.assertEqual(dfs_paths.worktree_states(), [])
        (wt / ".dfs/items/W1.md").write_text("# W1 · a task\n\n## Tree\n")   # the leftover's copy is empty
        self.assertGreater(len(dfs_tree.load("W1")["nodes"]), 0)   # the main checkout's tree is read
        self.assertEqual(dfs_paths.task_items("W1"), self.root / ".dfs" / "items")

    def test_a_finished_task_with_a_leftover_directory_is_still_done_and_is_not_next(self):
        # W130, 2026-11-05: the leftover read as an empty tree, so the work took the finished task.
        (self.root / ".dfs/order.md").write_text("W1\n")
        self.write(task(node(1, "confirmed"), "- 2026-11-05T00:00:00Z · ready\n- 2026-11-05T00:00:01Z · accept\n"))
        self.commit()
        wt = self.worktree()
        shutil.rmtree(wt / ".dfs")
        (wt / ".dfs").mkdir()
        shutil.rmtree(self.root / ".git" / "worktrees")
        full = dfs_state.full()
        self.assertEqual([(i["id"], i["status"]) for i in full["items"]], [("W1", "done")])
        self.assertIsNone(full["next_item"])

    def test_a_task_never_committed_stays_listed_once_its_branch_is_worked(self):
        (self.root / ".dfs/items/W2.md").write_text(task(node(1), "").replace("W1", "W2"))
        self.assertEqual(dfs_tree.task_ids(), ["W1", "W2"])
        wt = self.worktree("W2")
        (wt / ".dfs/items").mkdir(parents=True, exist_ok=True)
        (self.root / ".dfs/items/W2.md").rename(wt / ".dfs/items/W2.md")
        self.assertEqual(dfs_tree.task_ids(), ["W1", "W2"])
        self.assertTrue(dfs_tree.exists("W2"))

    def test_a_task_created_in_one_worktree_is_counted_by_the_next_id_from_another_checkout(self):
        wt = self.worktree()
        self.assertEqual(dfs_tree.next_task_id(), "W2")
        (wt / ".dfs/items/W7.md").write_text(task(node(1), "").replace("W1", "W7"))
        self.assertEqual(dfs_tree.next_task_id(), "W8")
        with self.assertRaises(ValueError):
            dfs_tree.create_task("again", task="W7")
        self.assertEqual(dfs_tree.task_ids(), ["W1"])   # a worktree's other files are not listed

    def test_a_task_created_inside_a_worktree_gets_an_id_past_the_main_checkouts_and_the_other_worktrees(self):
        wt = self.worktree()
        other = self.worktree("W5")
        (other / ".dfs/items/W7.md").write_text(task(node(1), "").replace("W1", "W7"))   # a task made in a sibling
        (self.root / ".dfs/items/W9.md").write_text(task(node(1), "").replace("W1", "W9"))   # the author's, untracked
        retired = self.root / ".dfs/archive/deleted/items"
        retired.mkdir(parents=True)
        (retired / "W11.md").write_text(task(node(1), "").replace("W1", "W11"))
        self.addCleanup(setattr, dfs_paths, "work_root", dfs_paths.work_root)
        dfs_paths.work_root = lambda: wt
        self.assertEqual(dfs_paths.main_root(), self.root)
        self.assertEqual(dfs_tree.next_task_id(), "W12")
        for taken in ("W7", "W9", "W11"):
            with self.assertRaises(ValueError):
                dfs_tree.create_task("again", task=taken)
        self.assertEqual(dfs_tree.create_task("fresh"), "W12")
        self.assertEqual(dfs_tree.task_ids(), ["W1", "W12"])   # the others are not listed from here

    def test_the_marks_count_a_worked_tasks_edits_and_commits_in_its_worktree(self):
        wt = self.worktree()
        self.git("update-ref refs/remotes/origin/master HEAD")
        dfs_tree._uncommitted_seen.clear()
        dfs_tree._unpushed_seen.clear()
        self.assertEqual(dfs_tree.unpushed(ttl=0), (set(), {}))
        self.assertEqual(dfs_tree.uncommitted(ttl=0), {})
        sub = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a],
                                        cwd=wt, capture_output=True, text=True, check=True)
        sub("commit", "-q", "--allow-empty", "-m", "W1.3: done on the branch")
        (wt / ".dfs/items/W1.md").write_text((wt / ".dfs/items/W1.md").read_text().replace("Make it work.", "Make it fly."))
        shas, tasks = dfs_tree.unpushed(ttl=0)
        self.assertEqual((len(shas), tasks), (1, {"W1": 1}))
        self.assertEqual(dfs_tree.uncommitted(ttl=0), {"W1": "edits"})

    def test_deleting_a_worked_task_takes_its_worktree_files_and_frees_its_branch(self):
        wt = self.worktree()
        (wt / ".dfs/items/W1.md").write_text(task(node(1, "confirmed") + node(2, parent=1), "") + "branch copy\n")
        (self.root / ".dfs/items/W2.md").write_text(task(node(1), "").replace("W1", "W2"))
        wt2 = self.worktree("W2")
        (wt2 / ".dfs/items").mkdir(parents=True, exist_ok=True)
        (self.root / ".dfs/items/W2.md").rename(wt2 / ".dfs/items/W2.md")
        gone = self.root / ".dfs/archive/deleted/items"
        for tid, tree_wt in (("W1", wt), ("W2", wt2)):
            self.assertIn(tid, dfs_tree.task_ids())
            self.assertEqual(dfs_tree.delete_task(tid), ["items/%s.md" % tid])
            self.assertNotIn(tid, dfs_tree.task_ids())
            self.assertFalse(dfs_tree.exists(tid))
            self.assertFalse(tree_wt.exists())
            self.assertNotEqual(self.git("rev-parse --verify -q dfs/%s" % tid).returncode, 0)
            self.assertEqual(self.git("rev-parse --verify -q dfs-deleted/%s" % tid).returncode, 0)
            self.assertTrue((gone / ("%s.md" % tid)).is_file())
        self.assertIn("branch copy", (gone / "W1.md").read_text())   # the worktree's copy, not main's stale one
        self.assertFalse((self.root / ".dfs/items/W1.md").exists())

    def test_deleting_a_worked_task_of_a_gitignored_roadmap_moves_the_one_shared_file(self):
        (self.root / ".gitignore").write_text(".dfs/\n")
        self.git("rm -r -q --cached .dfs")
        self.git("add .gitignore")
        self.git("commit -qm ignore")
        r = subprocess.run([sys.executable, str(HERE / "branch.py"), "enter", "W1"], cwd=self.root,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        wt = dfs_paths.worktree("W1")
        self.assertTrue((wt / ".dfs/items").is_symlink())
        self.assertEqual(dfs_tree.delete_task("W1"), ["items/W1.md"])
        self.assertFalse(wt.exists())
        self.assertFalse(dfs_tree.exists("W1"))
        self.assertTrue((self.root / ".dfs/archive/deleted/items/W1.md").is_file())
        self.assertEqual(self.git("rev-parse --verify -q dfs-deleted/W1").returncode, 0)

    def test_deleting_a_worked_task_keeps_what_its_worktree_held_uncommitted(self):
        wt = self.worktree()
        name = "0a1b2c3d-0000-4000-8000-000000000004.png"
        (self.root / ".dfs/artefacts").mkdir(parents=True, exist_ok=True)
        (self.root / ".dfs/artefacts" / name).write_bytes(b"png")
        dfs_tree.add_node("W1", "look", None, "See ![x](.dfs/artefacts/%s)" % name)
        self.assertTrue((wt / ".dfs/artefacts" / name).is_file())
        (wt / "app.txt").write_text("a session's edit\n")
        (wt / "new.txt").write_text("a session's new file\n")
        dfs_tree.delete_task("W1")
        self.assertFalse(wt.exists())
        # the attachment the archived task file names is back where an unworked task keeps it
        self.assertEqual((self.root / ".dfs/artefacts" / name).read_bytes(), b"png")
        self.assertIn(name, (self.root / ".dfs/archive/deleted/items/W1.md").read_text())
        # the edits are a commit on the set-aside branch
        self.assertEqual(self.git("show -s --format=%s dfs-deleted/W1").stdout.strip(),
                         "W1: work left in its worktree when the task was deleted")
        self.assertEqual(self.git("show dfs-deleted/W1:app.txt").stdout, "a session's edit\n")
        self.assertEqual(self.git("show dfs-deleted/W1:new.txt").stdout, "a session's new file\n")

    def test_archiving_a_worked_task_sets_its_branch_aside_as_archived(self):
        wt = self.worktree()
        (wt / "new.txt").write_text("a session's new file\n")
        dfs_tree._retire("W1", dfs_tree.archived_dir(), "archived")
        self.assertFalse(wt.exists())
        self.assertEqual(self.git("rev-parse --verify -q dfs-archived/W1").returncode, 0)
        self.assertNotEqual(self.git("rev-parse --verify -q dfs-deleted/W1").returncode, 0)
        self.assertEqual(self.git("show -s --format=%s dfs-archived/W1").stdout.strip(),
                         "W1: work left in its worktree when the task was archived")

    def test_a_worked_task_whose_leftover_work_cannot_be_kept_is_not_deleted(self):
        wt = self.worktree()
        (wt / "app.txt").write_text("a session's edit\n")
        hook = self.root / ".git/hooks/pre-commit"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\necho refused >&2\nexit 1\n")
        hook.chmod(0o755)
        if not os.access(hook, os.X_OK):
            self.skipTest("the temp directory is mounted noexec, so git cannot run the hook")
        with self.assertRaises(ValueError) as cm:
            dfs_tree.delete_task("W1")
        self.assertIn("could not be kept", str(cm.exception))
        self.assertTrue(wt.exists())
        self.assertTrue(dfs_tree.exists("W1"))
        self.assertEqual((wt / "app.txt").read_text(), "a session's edit\n")

    def test_an_item_branch_writes_plain_ids_into_the_top_level_file(self):
        self.switch("checkout -qb dfs/W1")
        self.assertEqual(dfs_paths.branch_tag(), "")
        self.assertEqual(dfs_tree.path_for("W1"), self.root / ".dfs/items/W1.md")
        self.assertEqual(dfs_tree.next_node_id(dfs_tree.load("W1")), "W1.3")
        self.git("branch dfs/W1-b")
        self.assertEqual(dfs_paths.branch_tag(), "")
        self.switch("checkout -q master")
        self.switch("checkout -qb dfs/not-a-task")
        self.assertEqual(dfs_paths.branch_tag(), "dfs-not-a-task")

    def test_the_main_checkout_reads_and_writes_a_worked_task_in_its_worktree(self):
        wt = self.worktree()
        self.assertEqual(dfs_paths.worktree("W1"), wt)
        self.assertEqual(dfs_tree.path_for("W1"), wt / ".dfs/items/W1.md")
        self.assertEqual(dfs_tree.archive_path("W1"), wt / ".dfs/archive/items/W1.md")
        (wt / ".dfs/items/W1.md").write_text(task(node(1, "confirmed") + node(2, parent=1)
                                                  + node(3, parent=2), ""))
        self.assertEqual([n["id"] for n in dfs_tree.load("W1")["nodes"]], ["W1.1", "W1.2", "W1.3"])
        before = (self.root / ".dfs/items/W1.md").read_text()
        dfs_tree.append_log("W1", "session", ["work"])
        self.assertEqual((wt / ".dfs/items/W1.log.md").read_text().count("· session · work"), 1)
        self.assertNotIn("· session · work", (wt / ".dfs/items/W1.md").read_text())
        self.assertFalse((self.root / ".dfs/items/W1.log.md").exists())
        self.assertEqual((self.root / ".dfs/items/W1.md").read_text(), before)
        self.assertEqual(dfs_tree.node_commits("W1"), {})

    def test_inside_the_worktree_the_task_is_its_own_checkouts(self):
        wt = self.worktree()
        self._wr_inner, dfs_paths.work_root = dfs_paths.work_root, lambda: wt
        self.addCleanup(setattr, dfs_paths, "work_root", self._wr_inner)
        dfs_paths._TAG_CACHE.clear()
        self.assertIsNone(dfs_paths.worktree("W1"))
        self.assertEqual(dfs_paths.branch_tag(), "")
        self.assertEqual(dfs_tree.path_for("W1"), wt / ".dfs/items/W1.md")

    def test_a_page_made_in_the_worktree_is_found_from_the_main_checkout(self):
        wt = self.worktree()
        (wt / ".dfs/artefacts").mkdir(parents=True, exist_ok=True)
        (wt / ".dfs/artefacts/a.html").write_text("<p>x</p>")
        self.assertEqual(dfs_paths.artefact_file("a.html"), wt / ".dfs/artefacts/a.html")
        self.assertEqual(dfs_paths.artefact_file("b.html"), self.root / ".dfs/artefacts/b.html")

    def test_a_file_attached_to_a_worked_task_goes_to_its_worktree_with_the_words_naming_it(self):
        wt = self.worktree()
        name = "0a1b2c3d-0000-4000-8000-000000000001.png"
        (self.root / ".dfs/artefacts").mkdir(parents=True, exist_ok=True)
        (self.root / ".dfs/artefacts" / name).write_bytes(b"png")
        other = "0a1b2c3d-0000-4000-8000-000000000002.png"
        (self.root / ".dfs/artefacts" / other).write_bytes(b"png")
        dfs_tree.append_log("W1", "correct", ["W1.1"], "Look at ![x](.dfs/artefacts/%s)" % name)
        self.assertFalse((self.root / ".dfs/artefacts" / name).exists())
        self.assertEqual((wt / ".dfs/artefacts" / name).read_bytes(), b"png")
        self.assertTrue((self.root / ".dfs/artefacts" / other).exists())   # not named: stays
        self._wr_inner, dfs_paths.work_root = dfs_paths.work_root, lambda: wt
        self.addCleanup(setattr, dfs_paths, "work_root", self._wr_inner)
        text = "\n".join(p.read_text() for p in dfs_tree.part_files("W1")
                         + [dfs_tree.log_part("W1")])
        self.assertEqual(dfs_tree.untracked_artefacts(text), [name])

    def test_a_file_attached_to_a_goal_or_a_node_of_a_worked_task_goes_to_its_worktree_too(self):
        wt = self.worktree()
        (wt / ".dfs/items/W1.md").write_text(task(node(1, "confirmed") + node(2, parent=1), ""))
        names = ["0a1b2c3d-0000-4000-8000-00000000001%d.png" % i for i in range(3)]
        (self.root / ".dfs/artefacts").mkdir(parents=True, exist_ok=True)
        for n in names:
            (self.root / ".dfs/artefacts" / n).write_bytes(b"png")
        ref = lambda n: "See ![x](.dfs/artefacts/%s)" % n
        dfs_tree.add_node("W1", "look", "W1.1", ref(names[0]))
        dfs_tree.edit_node("W1", "W1.2", "look again", ref(names[1]))
        dfs_tree.edit_task("W1", "the task", ref(names[2]))
        for n in names:
            self.assertFalse((self.root / ".dfs/artefacts" / n).exists(), n)
            self.assertEqual((wt / ".dfs/artefacts" / n).read_bytes(), b"png")
        self._wr_inner, dfs_paths.work_root = dfs_paths.work_root, lambda: wt
        self.addCleanup(setattr, dfs_paths, "work_root", self._wr_inner)
        text = "\n".join(p.read_text() for p in dfs_tree.part_files("W1"))
        self.assertEqual(sorted(dfs_tree.untracked_artefacts(text)), names)

    def test_a_file_attached_to_a_task_with_no_worktree_stays_where_it_is(self):
        name = "0a1b2c3d-0000-4000-8000-000000000003.png"
        (self.root / ".dfs/artefacts").mkdir(parents=True, exist_ok=True)
        (self.root / ".dfs/artefacts" / name).write_bytes(b"png")
        dfs_tree.append_log("W1", "correct", ["W1.1"], "Look at ![x](.dfs/artefacts/%s)" % name)
        self.assertTrue((self.root / ".dfs/artefacts" / name).exists())

    def test_a_branch_may_not_add_to_another_part(self):
        self.switch("checkout -qb fx")
        self.write(task(node(1, "confirmed") + node(2, parent=1) + node(3, parent=1),
                        "- 2026-09-25T09:00:00Z · session · work\n"))
        rc, out = self.check()
        self.assertEqual(rc, 1, out)
        self.assertIn("this branch writes only its own", out)
        self.assertIn("W1.3", out)

    def test_a_branch_may_determine_a_node_in_another_part(self):
        self.switch("checkout -qb fx")
        self.write(task(node(1, "confirmed") + node(2, "refuted", parent=1),
                        "- 2026-09-25T09:00:00Z · session · work\n"))
        rc, out = self.check()
        self.assertEqual(rc, 0, out)

    def test_a_node_in_the_wrong_part_is_refused(self):
        self.switch("checkout -qb fx")
        self.fx_part().parent.mkdir()
        self.fx_part().write_text("# W1\n\n## Tree\n\n### W1.3 · untagged\nParent: W1.1\n"
                                  "Status: open\n\n## Log\n")
        bad = " ".join(dfs_check.check_shape(
            "W1", self.fx_part().read_text(), "", "fx",
            dfs_tree.load("W1")))
        self.assertIn("W1.3 is in the part of tag fx", bad)

    def test_a_task_opened_on_a_branch_lives_in_that_branchs_part(self):
        self.switch("checkout -qb fx")
        p = dfs_tree.part_path("W2@fx", "fx")
        p.parent.mkdir(parents=True)
        p.write_text("# W2@fx · on a branch\n\n## Goal\n\nit\n\n## Tree\n\n"
                     "### W2@fx.1@fx · first\nStatus: open\n\n## Log\n")
        self.assertEqual(dfs_state.task_ids(), ["W1", "W2@fx"])
        t = dfs_tree.load("W2@fx")
        self.assertEqual((t["goal"], t["nodes"][0]["id"]), ("it", "W2@fx.1@fx"))
        rc, out = self.check()
        self.assertEqual(rc, 0, out)
        self.commit()
        self.switch("checkout -q master")
        self.assertFalse(dfs_tree.exists("W2@fx"))

    def hooked(self):
        """This repo with the tool's guard as its pre-merge-commit hook, linked rather
        than copied: /tmp may be noexec, and git skips a hook it cannot run."""
        hooks = self.root.parent / (self.root.name + "-hooks")
        hooks.mkdir()
        self.addCleanup(shutil.rmtree, hooks, True)
        (hooks / "pre-merge-commit").symlink_to(HERE / "hook.sh")
        self.git("config core.hooksPath %s" % hooks)

    def test_the_pre_merge_commit_hook_judges_a_merge_without_the_writer_rule(self):
        self.hooked()
        self.switch("checkout -qb fx")
        self.add_fx_node()
        self.commit()
        self.switch("checkout -q master")
        dfs_tree.append_log("W1", "session", ["work"])
        self.commit()
        r = self.git("merge --no-edit fx")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.git("rev-parse -q --verify HEAD^2").returncode, 0)

    def hook_as(self, name):
        hooks = self.root.parent / (self.root.name + "-hooks")
        hooks.mkdir(exist_ok=True)
        self.addCleanup(shutil.rmtree, hooks, True)
        (hooks / name).symlink_to(HERE / "hook.sh")
        self.git("config core.hooksPath %s" % hooks)

    def conflicted_rebase(self, log_file=False):
        """dfs/w1 adds a node and edits `f`; master edits `f` the other way: rebasing the
        branch stops on a conflict, and `git rebase --continue` makes the commit. With
        `log_file` the branch also logs an entry in the log file."""
        self.switch("checkout -qb dfs/w1")
        entry = "- 2026-09-25T09:00:00Z · session · work\n"
        self.write(task(node(1, "confirmed") + node(2, parent=1) + node(3, parent=2), entry))
        if log_file:   # one more entry, in the log file, which the base commit lacks
            (self.root / ".dfs/items/W1.log.md").write_text(
                entry.replace("09:00:00", "09:10:00"))
        (self.root / "f").write_text("branch\n")
        self.commit()   # no hook yet: the commit was judged where it was made
        self.switch("checkout -q master")
        (self.root / "f").write_text("master\n")
        self.commit()
        self.switch("checkout -q dfs/w1")
        self.hook_as("pre-commit")
        r = self.git("rebase master")
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        (self.root / "f").write_text("both\n")
        self.git("add f")

    def test_a_commit_made_by_hand_in_a_rebase_is_not_judged_by_the_writer_rule(self):
        """`git rebase --continue` commits with -n and so skips the hook; the author's or a
        session's own `git commit` during the stop (the conflict, `edit`, a missing
        identity) runs it, on a detached HEAD."""
        self.conflicted_rebase()
        self.assertIsNone(dfs_paths.branch())   # detached, as a rebase is
        r = self.git("commit -qm 'resolved'")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = subprocess.run("git -c user.name=t -c user.email=t@t -c core.editor=true "
                           "rebase --continue", shell=True, cwd=self.root,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("W1.3", (self.root / ".dfs/items/W1.md").read_text())

    def test_a_rebase_stop_does_not_refuse_the_log_entries_the_replayed_commit_made(self):
        """The replayed commit's entries are in the log file, which HEAD lacks: they were
        judged where they were made, as the entries in the task file are."""
        self.conflicted_rebase(log_file=True)
        r = self.git("commit -qm 'resolved'")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_log_entry_added_by_hand_at_a_rebase_stop_is_still_judged(self):
        self.conflicted_rebase(log_file=True)
        with open(self.root / ".dfs/items/W1.log.md", "a") as f:
            f.write("- 2026-09-25T09:30:00Z · session · work\n")
        self.git("add -A")
        r = self.git("commit -qm 'resolved'")
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("2026-09-25T09:30:00Z", r.stdout + r.stderr)

    def test_a_commit_in_an_apply_rebase_is_not_judged_by_the_writer_rule(self):
        """The same stop under `git rebase --apply`, which marks it with rebase-apply."""
        self.switch("checkout -qb dfs/w1")
        self.write(task(node(1, "confirmed") + node(2, parent=1) + node(3, parent=2),
                        "- 2026-09-25T09:00:00Z · session · work\n"))
        (self.root / "f").write_text("branch\n")
        self.commit()
        self.switch("checkout -q master")
        (self.root / "f").write_text("master\n")
        self.commit()
        self.switch("checkout -q dfs/w1")
        self.hook_as("pre-commit")
        r = self.git("rebase --apply master")
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue((self.root / ".git/rebase-apply").exists())
        (self.root / "f").write_text("both\n")
        self.git("add f")
        r = self.git("commit -qm 'resolved'")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_node_a_hand_made_commit_adds_at_a_rebase_stop_is_still_judged(self):
        self.conflicted_rebase()
        self.write(task(node(1, "confirmed") + node(2, parent=1) + node(3, parent=2)
                        + node(4, parent=3), "- 2026-09-25T09:00:00Z · session · work\n"))
        self.git("add -A")
        r = self.git("commit -qm 'resolved'")
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("W1.4", r.stdout + r.stderr)

    def test_the_same_commit_outside_a_rebase_is_still_refused_on_a_detached_head(self):
        self.hook_as("pre-commit")
        self.switch("checkout -q --detach")
        self.write(task(node(1, "confirmed") + node(2, parent=1) + node(3, parent=2),
                        "- 2026-09-25T09:00:00Z · session · work\n"))
        r = self.git("add -A")
        r = self.git("commit -qm x")
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("detached HEAD", r.stdout + r.stderr)

    OLD_HYPOTHESIS = ("## Tree\n\n### W1.1@fx · the other way\nParent: W1.1\nStatus: open\n"
                      "Hypothesis: It holds. Wrong if not.\n")

    def add_fx_hypothesis(self):
        p = dfs_tree.ensure_part("W1")
        t = dfs_tree.parse(p.read_text(), "W1")
        t["nodes"].append(dfs_tree.parse(self.OLD_HYPOTHESIS, "W1")["nodes"][0])
        p.write_text(dfs_tree.render(t))

    def test_a_merge_does_not_judge_the_hypotheses_a_branch_brings_in(self):
        self.hooked()
        self.switch("checkout -qb fx")
        self.add_fx_hypothesis()
        self.commit()   # no pre-commit hook here: the branch was cut before the rule
        self.switch("checkout -q master")
        dfs_tree.append_log("W1", "session", ["work"])
        self.commit()
        r = self.git("merge --no-edit fx")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("names no artefact", r.stdout + r.stderr)

    def test_a_plain_commit_adding_the_same_hypothesis_is_still_refused(self):
        self.switch("checkout -qb fx")
        self.add_fx_hypothesis()
        rc, out = self.check()
        self.assertNotEqual(rc, 0, out)
        self.assertIn("W1.1@fx states a Hypothesis and names no artefact", out)

    def test_the_pre_merge_commit_hook_refuses_a_merge_that_removes_a_node(self):
        self.hooked()
        self.switch("checkout -qb fx")
        self.write(task(node(1, "confirmed"), "- 2026-09-25T09:00:00Z · session · work\n"))
        self.commit()   # no pre-commit hook here, so only the merge can catch it
        self.switch("checkout -q master")
        (self.root / "f").write_text("x\n")
        self.commit()
        r = self.git("merge --no-edit fx")
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("node W1.2 was removed", r.stdout + r.stderr)
        self.assertNotEqual(self.git("rev-parse -q --verify HEAD^2").returncode, 0)


class ReadsItsBody(InARepo):
    """`tree.py log` and `add` run from an agent's shell, whose stdin is an open pipe nobody writes."""

    def setUp(self):
        super().setUp()
        self.write(task())
        self.commit()

    def start(self, *args, env=None):
        p = subprocess.Popen([sys.executable, str(HERE / "tree.py"), *args], cwd=self.root,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True,
                             env=None if env is None else {**os.environ, **env})
        self.addCleanup(lambda: [f.close() for f in (p.stdin, p.stdout, p.stderr) if f])
        return p

    def test_an_open_silent_stdin_is_no_body_and_the_command_returns(self):
        p = self.start("log", "W1", "session", "work")
        try:
            p.wait(timeout=15)
        except subprocess.TimeoutExpired:
            p.kill()
            self.fail("tree.py log waited for ever on an open stdin that sends nothing")
        self.assertEqual(p.returncode, 0, p.stderr.read())
        self.assertIn("session · work", (self.root / ".dfs/items/W1.log.md").read_text())

    def test_add_returns_on_an_open_silent_stdin_too(self):
        p = self.start("add", "W1", "-", "a step")
        try:
            p.wait(timeout=15)
        except subprocess.TimeoutExpired:
            p.kill()
            self.fail("tree.py add waited for ever on an open stdin that sends nothing")
        self.assertEqual(p.returncode, 0, p.stderr.read())

    def test_a_heredoc_style_body_arrives_whole(self):
        p = self.start("log", "W1", "raise", "W1.1")
        out, err = p.communicate("What I need from you: a or b\nmore, \u00e9 and \u4e2d\n", timeout=15)
        self.assertEqual(p.returncode, 0, err)
        log = (self.root / ".dfs/items/W1.log.md").read_text()
        self.assertIn("What I need from you: a or b", log)
        self.assertIn("more, \u00e9 and \u4e2d", log)

    def test_a_writer_that_starts_late_but_inside_the_wait_is_read(self):
        p = self.start("log", "W1", "raise", "W1.1")
        time.sleep(0.4)
        out, err = p.communicate("late body\n", timeout=15)
        self.assertEqual(p.returncode, 0, err)
        self.assertIn("late body", (self.root / ".dfs/items/W1.log.md").read_text())

    def test_a_body_that_starts_after_the_wait_is_lost_and_the_command_says_so(self):
        p = self.start("log", "W1", "raise", "W1.1")
        time.sleep(2.5)
        out, err = p.communicate("too late\n", timeout=15)
        self.assertEqual(p.returncode, 0, err)
        self.assertNotIn("too late", (self.root / ".dfs/items/W1.log.md").read_text())
        self.assertIn("DFS_BODY_WAIT", err)

    def test_an_open_silent_stdin_also_says_so(self):
        p = self.start("log", "W1", "session", "work")
        p.wait(timeout=15)              # stdin stays open: communicate() would close it
        self.assertIn("DFS_BODY_WAIT", p.stderr.read())

    def test_dfs_body_wait_lets_a_slow_writer_arrive_whole_without_a_note(self):
        p = self.start("log", "W1", "raise", "W1.1", env={"DFS_BODY_WAIT": "5"})
        time.sleep(2.5)
        out, err = p.communicate("slow body\n", timeout=15)
        self.assertEqual(p.returncode, 0, err)
        self.assertIn("slow body", (self.root / ".dfs/items/W1.log.md").read_text())
        self.assertNotIn("DFS_BODY_WAIT", err)

    def test_a_body_sent_whole_prints_no_note(self):
        p = self.start("log", "W1", "raise", "W1.1")
        out, err = p.communicate("whole\n", timeout=15)
        self.assertEqual(err, "")

    def test_a_bad_dfs_body_wait_is_ignored(self):
        self.assertEqual(dfs_tree.body_wait({"DFS_BODY_WAIT": "soon"}), dfs_tree.BODY_WAIT)
        self.assertEqual(dfs_tree.body_wait({"DFS_BODY_WAIT": "-3"}), dfs_tree.BODY_WAIT)
        self.assertEqual(dfs_tree.body_wait({"DFS_BODY_WAIT": "2.5"}), 2.5)
        self.assertEqual(dfs_tree.body_wait({}), dfs_tree.BODY_WAIT)

    def test_read_body_of_a_terminal_is_empty(self):
        class Tty:
            def isatty(self):
                return True
        self.assertEqual(dfs_tree.read_body(Tty()), "")

    def test_read_body_of_a_file_is_all_of_it(self):
        f = self.root / "body.txt"
        f.write_text("one\ntwo\n")
        with f.open() as fh:
            self.assertEqual(dfs_tree.read_body(fh), "one\ntwo\n")


class MovedTaskFiles(InARepo):
    """W203.26: a task in the history format has a fourth file, `<task>.history.md`, and every list of
    a task's files names it, so it is committed, carried, retired, archived and seen as edited."""
    FX = HERE / "fixtures" / "history"

    def setUp(self):
        super().setUp()
        for n in ("W9.md", "W9.history.md", "W9.log.md"):
            (self.root / ".dfs/items" / n).write_text((self.FX / n).read_text())
        subprocess.run("git add -A && git -c user.name=t -c user.email=t@t commit -qm base",
                       shell=True, cwd=self.root, check=True, capture_output=True)
        self.hist = self.root / ".dfs/items/W9.history.md"
        dfs_tree._uncommitted_seen.clear()

    def edit_history(self):
        self.hist.write_text(self.hist.read_text().rstrip("\n") + "\n\n### W9.9 · late node\nStatus: open\nApproach: x\n")
        dfs_tree._uncommitted_seen.clear()

    def test_an_uncommitted_history_edit_is_seen(self):
        import branch as dfs_branch
        self.assertIn(".dfs/items/W9.history.md", dfs_branch.task_paths("W9"))
        self.edit_history()
        self.assertEqual([p for _, p in dfs_branch._dirty(dfs_branch.task_paths("W9"))],
                         [".dfs/items/W9.history.md"])
        self.assertEqual(dfs_tree.uncommitted(ttl=0), {"W9": "edits"})

    def test_a_history_edit_is_committed_with_the_rest_of_the_task(self):
        import branch as dfs_branch
        self.edit_history()
        dfs_branch._commit_task_files("W9", self.root, "the log and edits left uncommitted")
        self.assertEqual(dfs_branch._dirty(dfs_branch.task_paths("W9")), [])
        self.assertIn("W9.9 · late node", subprocess.run(
            "git show HEAD:.dfs/items/W9.history.md", shell=True, cwd=self.root,
            capture_output=True, text=True).stdout)

    def test_deleting_and_archiving_take_the_history_file_too(self):
        moved = dfs_tree.delete_task("W9")
        self.assertIn("items/W9.history.md", moved)
        self.assertFalse(self.hist.exists())
        self.assertTrue((dfs_tree.deleted_dir() / "items/W9.history.md").is_file())

    def test_editing_or_deleting_a_node_of_a_moved_task_says_how_to_change_it(self):
        for call in (lambda: dfs_tree.edit_node("W9", "W9.4", "new title"), lambda: dfs_tree.delete_node("W9", "W9.4")):
            with self.assertRaises(ValueError) as cm:
                call()
            self.assertIn("append", str(cm.exception))
            self.assertIn(".dfs/items/W9.history.md", str(cm.exception))

    def test_an_archived_moved_task_loads_its_nodes(self):
        before = dfs_tree.load("W9")
        dfs_tree._retire("W9", dfs_tree.archived_dir(), "archived")
        self.assertFalse(self.hist.exists())
        after = dfs_tree.load_archived("W9")
        self.assertTrue(after["new_format"])
        self.assertEqual([n["id"] for n in after["nodes"]], [n["id"] for n in before["nodes"]])
        self.assertEqual(len(after["log"]), len(before["log"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
