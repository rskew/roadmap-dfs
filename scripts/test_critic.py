#!/usr/bin/env python3
"""The critic's `ok` has to be one the record supports: it names live nodes, and the
session that gave it read or ran something besides logging it.

Run:  python3 roadmap-dfs/scripts/test_critic.py
"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import context as dfs_context   # noqa: E402
import paths as dfs_paths       # noqa: E402
import state as dfs_state       # noqa: E402
import tree as dfs_tree         # noqa: E402

TASK = """# W1 · sample

## Goal

Make it work.

## Tree

### W1.1 · the step
Status: confirmed
Determination: done.

### W1.2 · refuted idea
Status: refuted
Determination: no.

### W1.3 · under the refuted one
Parent: W1.2
Status: open

## Log

- 2026-09-25T09:00:00Z · session · critic · run-1
%s"""


def line(blocks):
    return json.dumps({"type": "assistant", "message": {"content": blocks}}) + "\n"


def use(i, name, **inp):
    return {"type": "tool_use", "id": "t%d" % i, "name": name, "input": inp}


class Marks(unittest.TestCase):
    """W259.5: the work, critic and review briefs label each author text with its mark."""

    GOAL = "Agent extrapolation: log it.\n\n> make the log readable\n-- chat turn 1"
    TASK = ("# W1 · sample\n\n## Goal\n\n%s\n\n## Background\n\nWhy.\n\n## Tree\n\n"
            "### W1.1 · the step\nStatus: open\nApproach: do it.\n\n## Log\n\n"
            "- 2026-09-25T09:00:00Z · session · work · run-1\n")

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / ".dfs" / "items").mkdir(parents=True)
        (self.root / ".dfs" / "ROADMAP.md").write_text("# Roadmap\n")
        (self.root / ".dfs" / "items" / "W1.md").write_text(self.TASK % self.GOAL)
        self._wr = dfs_paths.work_root
        dfs_paths.work_root = lambda: self.root
        self.addCleanup(lambda: (setattr(dfs_paths, "work_root", self._wr),
                                 shutil.rmtree(self.root, ignore_errors=True)))
        subprocess.run("git init -q -b master", shell=True, cwd=self.root, check=True)

    def wrote(self, name, text, by):
        dfs_tree.append_log("W1", "wrote", [name, dfs_tree.section_hash(text)], by=by)

    def raise_and(self, kind, by, body, quotes=None, args=()):
        r = dfs_tree.append_log("W1", "raise", ["W1.1"], "what now?")
        return dfs_tree.append_log("W1", kind, [r] if kind == "answer" else list(args), body, by=by, quotes=quotes)

    def block(self, b):
        return b.split("### The author's words, and whose they are")[1].split("\n### ")[0]

    def test_each_label_appears_for_its_case(self):
        self.wrote("Goal", self.GOAL, "agent:talk-2")                      # an agent's Goal
        self.raise_and("answer", "author", "Yes, do it.")                  # the author's answer
        self.raise_and("answer", "agent:chat-7", "They want it done.")      # an agent's answer
        ap = self.raise_and("answer", "agent:chat-8", "Probably so.")       # an approved agent answer
        dfs_tree.append_log("W1", "approve", [ap], by="author")
        self.raise_and("answer", None, "Old words.")                        # an unmarked answer
        for brief in (dfs_state.brief, dfs_state.critic_brief, dfs_state.review_brief):
            b = self.block(brief("W1"))
            self.assertIn("**Goal**: agent text, written for the author by session talk-2", b)
            self.assertIn("**Background**: unknown origin", b)               # no wrote entry for it
            self.assertIn("· answer: author's words", b)
            self.assertIn("· answer: agent text, written for the author by session chat-7", b)
            self.assertIn("· answer: approved agent text, written for the author by session chat-8", b)
            self.assertIn("· answer: unknown origin (written before marks", b)
            self.assertIn("Only a raise can override the author's words", b)
            self.assertIn("a choice that rests on such a text is a Hypothesis", b.replace("A choice", "a choice"))

    def test_an_owned_text_reads_as_the_authors_and_says_it_was_confirmed(self):
        a = self.raise_and("answer", None, "Old words.")
        dfs_tree.append_log("W1", "own", [a], by="author")
        self.assertIn("· answer: author's words (confirmed by the author as their own)",
                      self.block(dfs_state.brief("W1")))

    def test_the_authors_quotes_are_set_apart_with_their_source(self):
        self.wrote("Goal", self.GOAL, "agent:talk-2")
        self.raise_and("correct", "agent:chat-7", "Use the form.", args=["W1.1", "refuted"],
                       quotes=[dict(text="use the web form", source="chat turn 4")])
        b = self.block(dfs_state.brief("W1"))
        self.assertIn("  The author's words, from chat turn 1:\n  > make the log readable", b)
        self.assertIn("  The author's words, from chat turn 4:\n  > use the web form", b)
        self.assertIn("· correct on W1.1: agent text", b)
        self.assertNotIn("-- chat turn 4", b)    # the quote is not shown twice, once as the agent's own text

    def test_a_pass_an_agent_wrote_still_counts_as_the_authors_pass(self):
        self.raise_and("answer", "agent:chat-7", "They want it done.")
        self.assertEqual(len(dfs_tree.author_marks(dfs_tree.load("W1"))), 1)
        self.assertIn("**Answer** to the raise of", dfs_state.brief("W1"))
        self.assertIn("agent text, written for the author by session chat-7)", dfs_state.brief("W1"))

    def test_the_critic_and_review_briefs_add_the_citation_check_the_work_brief_does_not(self):
        crit, rev, work = (f("W1") for f in (dfs_state.critic_brief, dfs_state.review_brief, dfs_state.brief))
        for b in (crit, rev):
            self.assertIn("### Whose words", b)
            self.assertIn("must cite an author quote", b)
            self.assertIn("presented as the author's will", b)
            self.assertIn("is a fault", b)
        self.assertIn("BACKTRACK to the first node that does it", crit)
        self.assertIn("add a `Fix:` node", rev)
        self.assertNotIn("### Whose words", work)


class CriticOk(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / ".dfs" / "items").mkdir(parents=True)
        (self.root / ".dfs" / "ROADMAP.md").write_text("# Roadmap\n")
        self._wr = dfs_paths.work_root
        dfs_paths.work_root = lambda: self.root
        self.addCleanup(lambda: (setattr(dfs_paths, "work_root", self._wr),
                                 shutil.rmtree(self.root, ignore_errors=True)))

    def log(self, verdict, body=""):
        entry = "- 2026-09-25T09:05:00Z · critic · %s\n%s" % (
            verdict, "".join("  %s\n" % l for l in body.splitlines()))
        (self.root / ".dfs" / "items" / "W1.md").write_text(TASK % entry)

    def test_an_ok_that_names_no_node_is_not_believed(self):
        self.log("ok")
        self.assertIn("names no node", dfs_state.critic_problem("W1"))
        self.log("ok", "looks fine to me")
        self.assertIn("names no node", dfs_state.critic_problem("W1"))

    def test_naming_a_pruned_or_unknown_node_does_not_count(self):
        self.log("ok", "W1.3: sits under a refuted node\nW1.9: not in the tree")
        self.assertIn("names no node", dfs_state.critic_problem("W1"))

    def test_an_ok_naming_a_live_node_is_believed_and_issues_is_not_judged(self):
        self.log("ok", "W1.1: re-ran its check; it passes")
        self.assertEqual(dfs_state.critic_problem("W1"), "")
        self.log("issues", "")
        self.assertEqual(dfs_state.critic_problem("W1"), "")

    def test_an_ok_from_a_session_that_looked_at_nothing_is_not_believed(self):
        self.log("ok", "W1.1: re-ran its check; it passes")
        t = self.root / "t.jsonl"
        verdict = use(1, "Bash", command="python3 scripts/tree.py log W1 critic ok <<EOF\nW1.1: ok\nEOF")
        t.write_text(line([verdict]))
        self.assertEqual(dfs_context.tool_uses(str(t), "claude"), 0)
        self.assertIn("read nothing", dfs_state.critic_problem("W1", str(t), "claude"))
        t.write_text(line([use(2, "Read", file_path="src/a.py")]) + line([verdict]))
        self.assertEqual(dfs_context.tool_uses(str(t), "claude"), 1)
        self.assertEqual(dfs_state.critic_problem("W1", str(t), "claude"), "")

    def test_the_harness_calls_and_bookkeeping_tools_are_not_a_look(self):
        # Found by running a real critic as a subagent: its transcript ends with a
        # `SubagentHandback` call the harness adds, which counted as a check, so a critic
        # that did nothing but log an ok (naming nodes it never opened) passed.
        self.log("ok", "W1.1: re-ran its check; it passes")
        t = self.root / "t.jsonl"
        verdict = use(1, "Bash", command="python3 scripts/tree.py log W1 critic ok <<EOF\nW1.1: ok\nEOF")
        t.write_text(line([verdict]) + line([use(2, "SubagentHandback", summary="done")])
                     + line([use(3, "TodoWrite", todos=[])]) + line([use(4, "Edit", file_path="a")]))
        self.assertEqual(dfs_context.tool_uses(str(t), "claude"), 0)
        self.assertIn("read nothing", dfs_state.critic_problem("W1", str(t), "claude"))
        t.write_text(line([use(5, "mcp__github__get_file_contents", path="a")]) + line([verdict]))
        self.assertEqual(dfs_context.tool_uses(str(t), "claude"), 1)

    def test_a_provider_whose_transcript_has_not_been_checked_is_judged_on_its_body_alone(self):
        self.log("ok", "W1.1: re-ran its check; it passes")
        t = self.root / "t.jsonl"
        t.write_text("{}\n")
        for provider in ("codex", "kiro", "opencode"):
            self.assertEqual(dfs_state.critic_problem("W1", str(t), provider), "", provider)
        self.assertIn("read nothing", dfs_state.critic_problem("W1", str(t), "claude"))

    def test_a_transcript_that_cannot_be_read_is_unknown_not_zero(self):
        self.log("ok", "W1.1: re-ran its check; it passes")
        gone = str(self.root / "missing.jsonl")
        self.assertEqual(dfs_context.tool_uses(gone, "claude"), -1)
        self.assertEqual(dfs_state.critic_problem("W1", gone, "claude"), "")

    def test_one_call_is_counted_once_however_many_lines_carry_it(self):
        t = self.root / "t.jsonl"
        call = use(1, "Grep", pattern="x")
        t.write_text(line([call]) + line([call]) + line([{"type": "text", "text": "hi"}]))
        self.assertEqual(dfs_context.tool_uses(str(t), "claude"), 1)


    # A reviewer or critic logs ONE verdict. W116, 2026-10-28: the brief showed `ok` and
    # `issues` under "exactly once, the verdict", and each review logged both.

    def test_the_review_brief_asks_for_one_verdict_not_two_steps(self):
        self.log("ok")
        b = dfs_state.review_brief("W1")
        self.assertNotIn("exactly once", b)
        self.assertIn("ONE verdict", b)
        self.assertIn("never both", b)
        self.assertIn("If you added nothing, the verdict is `ok`", b)
        self.assertIn("If you added something, the verdict is `issues`", b)
        self.assertIn("refused", b)
        self.assertEqual(b.count("review ok <<"), 1)
        self.assertEqual(b.count("review issues <<"), 1)

    def test_the_review_brief_always_has_the_ux_step_and_a_ux_entry_makes_it_in_full(self):
        self.log("ok")
        b = dfs_state.review_brief("W1")
        self.assertIn("7. **Is the UI/UX right?**", b)
        for ui in ("the web pages", "the terminal screen", "the MCP tools and their output"):
            self.assertIn(ui, b)
        self.assertIn("say so in a line", b)
        self.assertLess(b.index("6. **Are the task's resources removed?**"), b.index("7. **Is the UI/UX"))
        self.assertLess(b.index("7. **Is the UI/UX"), b.index("### The task's commits"))
        self.assertNotIn("The author asked for this review", b)
        self.assertEqual(dfs_state.state_for("W1")["ux"], 0)
        dfs_tree.append_log("W1", "ux")
        b = dfs_state.review_brief("W1")
        self.assertEqual(b.count("7. **Is the UI/UX right?**"), 1)
        self.assertIn("The author asked for this review of this task", b)
        self.assertEqual(dfs_state.state_for("W1")["ux"], 1)
        dfs_tree.append_log("W1", "noux")
        self.assertIn("7. **Is the UI/UX right?**", dfs_state.review_brief("W1"))
        self.assertNotIn("The author asked for this review", dfs_state.review_brief("W1"))
        self.assertEqual(dfs_state.state_for("W1")["ux"], 0)

    def test_the_critic_brief_asks_for_one_verdict_too(self):
        self.log("ok")
        b = dfs_state.critic_brief("W1")
        self.assertIn("ONE verdict", b)
        self.assertIn("backtracked or raised above", b)


if __name__ == "__main__":
    unittest.main(verbosity=2)
