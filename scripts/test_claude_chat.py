#!/usr/bin/env python3
"""What the relay assumes of a claude chat's first message, checked with a REAL claude (the build in
/nix/store, or TEST_CLAUDE) on a scratch HOME. Only the model is faked: a local server answers claude's
`/v1/messages`, so no login is needed and nothing is spent. Skipped where no claude is installed.

The tests here start a fresh claude only. That one resumed from a saved session takes the message as well, and
so does a message with its Enter in one write: both were checked by hand, at start delays of 0.5s to 8s, and are
not in this file.

Run (with TMPDIR inside the repo when /tmp is noexec):  python3 roadmap-dfs/scripts/test_claude_chat.py
"""
import glob
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import unittest
import http.server
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ptyrelay  # noqa: E402
from test_agent_interrupt import until  # noqa: E402


def newest_claude():
    found = glob.glob("/nix/store/*-claude-code-2.*/bin/claude")
    found.sort(key=lambda p: [int(n) for n in re.findall(r"claude-code-([\d.]+)/", p)[0].split(".")])
    return os.environ.get("TEST_CLAUDE") or shutil.which("claude") or (found[-1] if found else None)


CLAUDE = newest_claude()
KEY = "sk-ant-fake-0123456789abcdefghijklmnop"


class FakeClaudeModel:
    """Answers each `/v1/messages` call with "fake reply", after `delay` seconds."""

    def __init__(self, delay=0.0, ask=None):
        self.delay = delay
        self.ask = ask              # the input of an AskUserQuestion that the FIRST answer calls, instead of replying
        self.requests = []
        model = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("content-length") or 0))
                self.send_response(200)
                if "/messages" not in self.path or b'"stream"' not in body:
                    self.send_header("content-type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"input_tokens":1}')
                    return
                model.requests.append(body)
                time.sleep(model.delay)
                self.send_header("content-type", "text/event-stream")
                self.end_headers()
                if model.ask and len(model.requests) == 1:
                    start, delta, stop = (
                        {"index": 0, "content_block": {"type": "tool_use", "id": "toolu_q1", "name": "AskUserQuestion", "input": {}}},
                        {"index": 0, "delta": {"type": "input_json_delta", "partial_json": json.dumps(model.ask)}},
                        "tool_use")
                else:
                    start, delta, stop = (
                        {"index": 0, "content_block": {"type": "text", "text": ""}},
                        {"index": 0, "delta": {"type": "text_delta", "text": "fake reply"}}, "end_turn")
                for kind, data in (
                        ("message_start", {"message": {"id": "m%d" % len(model.requests), "type": "message", "role": "assistant", "model": "claude-sonnet-4-5",
                                                       "content": [], "stop_reason": None, "usage": {"input_tokens": 1, "output_tokens": 1}}}),
                        ("content_block_start", start),
                        ("content_block_delta", delta),
                        ("content_block_stop", {"index": 0}),
                        ("message_delta", {"delta": {"stop_reason": stop}, "usage": {"output_tokens": 2}}),
                        ("message_stop", {})):
                    self.wfile.write(("event: %s\ndata: %s\n\n" % (kind, json.dumps(dict(data, type=kind)))).encode())

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def url(self):
        return "http://127.0.0.1:%d" % self.server.server_address[1]

    def close(self):
        self.server.shutdown()


@unittest.skipUnless(CLAUDE, "no claude here")
class FirstMessage(unittest.TestCase):
    def start(self, delay=0.0, ask=None):
        self.model = FakeClaudeModel(delay, ask)
        self.addCleanup(self.model.close)
        home = Path(tempfile.mkdtemp(dir=os.environ.get("TMPDIR") or None))
        self.addCleanup(shutil.rmtree, home, ignore_errors=True)
        (home / ".claude").mkdir()
        (home / ".claude.json").write_text(json.dumps({
            "hasCompletedOnboarding": True, "theme": "dark", "customApiKeyResponses": {"approved": [KEY[-20:]], "rejected": []},
            "projects": {str(home): {"hasTrustDialogAccepted": True}}}))
        (home / ".claude" / "settings.json").write_text(json.dumps({"skipDangerousModePermissionPrompt": True}))
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "AI_AGENT", "ANTHROPIC"))}
        env.update(HOME=str(home), ANTHROPIC_API_KEY=KEY, ANTHROPIC_BASE_URL=self.model.url(), TERM="xterm-256color",
                   DISABLE_AUTOUPDATER="1")
        self.logged = []
        self.relay = ptyrelay.Relay(agent="claude", log=lambda text, detail="": self.logged.append(text))
        self.relay.start([CLAUDE, "--dangerously-skip-permissions"], env=env, cwd=str(home))
        self.addCleanup(self.relay.close)
        self.home = home

    def asked(self, ask, answer, wait=30):
        """Start a chat whose model asks `ask` through AskUserQuestion, then type `answer` into it as the page does.
        The tool result claude sends the model next (None if it sends none within `wait`s)."""
        self.start(ask=ask)
        self.relay.send("ask me")
        self.assertTrue(until(lambda: len(self.model.requests) == 1, 30), "claude was not asked: %s" % self.logged)
        time.sleep(4)                               # the dialog is drawn
        self.relay.send(answer)
        if not until(lambda: len(self.model.requests) >= 2, wait):
            return None
        return json.dumps(json.loads(self.model.requests[1])["messages"][-1])

    def test_a_first_message_sent_at_once_is_submitted_and_gets_no_second_enter(self):
        self.start()
        self.relay.send("hello")
        self.assertTrue(until(lambda: len(self.model.requests) == 1, 30), "claude was not asked: %s" % self.logged)
        self.assertIn(b"hello", self.model.requests[0])
        time.sleep(ptyrelay.SUBMIT_WAIT + 1)
        self.assertEqual(len(self.model.requests), 1)
        self.assertFalse([t for t in self.logged if "pressed Enter again" in t], self.logged)

    def test_an_enter_at_an_empty_prompt_asks_nothing_idle_or_while_claude_answers(self):
        """What `Relay._resubmit` assumes when its Enter turns out not to be needed."""
        self.start(delay=4.0)
        self.relay.send("hello")
        self.assertTrue(until(lambda: len(self.model.requests) == 1, 30), self.logged)
        for _ in range(2):                          # while the model is still answering
            time.sleep(1)
            os.write(self.relay.fd, b"\r")
        time.sleep(5)                               # the answer is in
        for _ in range(2):                          # at the empty prompt
            os.write(self.relay.fd, b"\r")
            time.sleep(1)
        self.assertEqual(len(self.model.requests), 1)


COLOUR = {"question": "Which colour?", "header": "Colour", "multiSelect": False,
          "options": [{"label": "Red", "description": "warm"}, {"label": "Green", "description": "plain"}, {"label": "Blue", "description": "cool"}]}


@unittest.skipUnless(CLAUDE, "no claude here")
class QuestionDialog(FirstMessage):
    """What the page's tap on an option assumes of a screen chat's claude: the option's label, pasted and entered, answers its
    question dialog. Checked on the newest claude in /nix/store (2.1.347 when this was written) against the fake model."""

    def test_the_label_of_an_option_typed_into_the_dialog_is_the_answer_whichever_option_it_is(self):
        for label in ("Blue", "Green", "Red"):         # not only the first, which Enter alone would take
            with self.subTest(label=label):
                self.asked({"questions": [COLOUR]}, label)
                sent = self.model.requests[1] if len(self.model.requests) > 1 else b""
                self.assertIn(('=\\"%s\\"' % label).encode(), sent, "claude answered with something else: %s" % self.logged)

    def test_the_answer_is_recorded_as_a_message_of_the_author(self):
        import chat as dfs_chat
        self.asked({"questions": [COLOUR]}, "Green")
        self.assertTrue(until(lambda: glob.glob(str(self.home / ".claude/projects/*/*.jsonl")), 10))
        os.environ["HOME"], was = str(self.home), os.environ.get("HOME")
        try:
            sid = Path(glob.glob(str(self.home / ".claude/projects/*/*.jsonl"))[0]).stem
            time.sleep(1)
            got = [(m["role"], m["text"]) for m in dfs_chat.transcript_messages(sid, "claude") if m["role"] == "you"]
        finally:
            os.environ["HOME"] = was
        self.assertEqual(got[-1], ("you", "Green"), got)

    def test_a_multiple_choice_question_is_not_answered_by_typed_words(self):
        multi = dict(COLOUR, multiSelect=True)
        self.assertIsNone(self.asked({"questions": [multi]}, "Red, Blue", wait=8))

    def test_typed_words_answer_the_first_of_two_questions_only(self):
        size = {"question": "Which size?", "header": "Size", "multiSelect": False,
                "options": [{"label": "Small", "description": "s"}, {"label": "Large", "description": "l"}]}
        self.assertIsNone(self.asked({"questions": [COLOUR, size]}, "Blue", wait=8))


SIZE = {"question": "Which size?", "header": "Size", "multiSelect": False,
        "options": [{"label": "Small", "description": "s"}, {"label": "Large", "description": "l"}]}
FRUIT = {"question": "Which fruits?", "header": "Fruit", "multiSelect": True,
         "options": [{"label": "Apple", "description": "a"}, {"label": "Pear", "description": "p"}, {"label": "Plum", "description": "u"}]}


@unittest.skipUnless(CLAUDE, "no claude here")
class QuestionDialogKeys(FirstMessage):
    """What the page's form assumes of a screen chat's claude: the keys of `ptyrelay.claude_answer_keys` answer any question
    dialog (several questions, multiple choice, "something else"), checked on the newest claude in /nix/store against the fake model
    (by hand on the real model with 2.1.357: see the comment above `ptyrelay.DOWN`). The answers are read from the tool result
    claude sends the model next."""

    def keyed(self, ask, answers, wait=40):
        self.start(ask=ask)
        self.relay.send("ask me")
        self.assertTrue(until(lambda: len(self.model.requests) == 1, 30), "claude was not asked: %s" % self.logged)
        time.sleep(4)                               # the dialog is drawn
        qs = [{"multi": q["multiSelect"], "options": q["options"]} for q in ask["questions"]]
        self.assertTrue(self.relay.answer(ptyrelay.claude_answer_keys(qs, answers)))
        if not until(lambda: len(self.model.requests) >= 2, wait):
            self.fail("claude sent no answer: %s" % self.logged)
        return json.dumps(json.loads(self.model.requests[1])["messages"][-1])

    def test_a_pick_one_question_alone_is_answered_by_its_keys(self):
        got = self.keyed({"questions": [COLOUR]}, [{"pick": [2]}])
        self.assertIn('=\\"Blue\\"', got)

    def test_a_multiple_choice_question_alone_is_answered_by_its_keys(self):
        got = self.keyed({"questions": [FRUIT]}, [{"pick": [0, 2]}])
        self.assertIn('Apple, Plum', got)
        self.assertNotIn('Pear', got)

    def test_two_questions_are_answered_one_each_pick_one_then_multiple_choice(self):
        got = self.keyed({"questions": [COLOUR, FRUIT]}, [{"pick": [1]}, {"pick": [1, 2]}])
        self.assertIn('=\\"Green\\"', got)
        self.assertIn('Pear, Plum', got)

    def test_two_questions_are_answered_multiple_choice_then_pick_one(self):
        got = self.keyed({"questions": [FRUIT, SIZE]}, [{"pick": [2]}, {"pick": [1]}])
        self.assertIn('=\\"Plum\\"', got)
        self.assertIn('=\\"Large\\"', got)

    def test_words_of_the_authors_own_answer_a_pick_one_question(self):
        got = self.keyed({"questions": [COLOUR, SIZE]}, [{"other": "Teal, a bit dark"}, {"pick": [0]}])
        self.assertIn("Teal, a bit dark", got)
        self.assertIn('=\\"Small\\"', got)

    def test_words_beside_the_picks_of_a_multiple_choice_question_are_its_type_something_else_row(self):
        """W250.15: a real claude's multiple-choice dialog has a "Type something else" row that takes words and adds them to the ticked options."""
        got = self.keyed({"questions": [FRUIT]}, [{"pick": [0, 2], "other": "Kiwi, a ripe one"}])
        self.assertIn('Apple, Plum, \\"Kiwi, a ripe one\\"', got)
        self.assertNotIn("Pear", got)

    def test_the_longest_words_the_page_sends_reach_claude_whole_in_both_dialogs(self):
        """W250.13: 500 characters (the form's limit) with accents, written in one go after the key gap, are not cut."""
        words = " ".join("wörd%03d" % i for i in range(72))[:500].rstrip()
        got = self.keyed({"questions": [COLOUR, FRUIT]}, [{"other": words}, {"pick": [1], "other": words}])
        said = json.loads(got)["content"][0]["content"]           # the JSON text escapes the accents
        self.assertGreater(len(words), 490)
        self.assertEqual(said.count(words), 2, said)

    def test_words_alone_answer_a_multiple_choice_question_among_two_questions(self):
        got = self.keyed({"questions": [FRUIT, SIZE]}, [{"other": "Kiwi, a ripe one"}, {"pick": [1]}])
        self.assertIn('=\\"\\"Kiwi, a ripe one\\"', got)
        self.assertNotIn("Apple", got)
        self.assertIn('=\\"Large\\"', got)

    def test_a_claude_resumed_at_a_question_nobody_answered_draws_no_dialog_and_is_pressed_nothing(self):
        """W250.15: the transcript of such a chat still ends at the question (so `Chats.answer` would take it as open), but the
        resumed claude shows "Interrupted" and an empty prompt: words pressed there would be sent to the model as a message."""
        self.start(ask={"questions": [COLOUR]})
        self.relay.send("ask me")
        self.assertTrue(until(lambda: len(self.model.requests) == 1 and self.relay.dialog, 30), "claude was not asked: %s" % self.logged)
        self.assertTrue(until(lambda: glob.glob(str(self.home / ".claude/projects/*/*.jsonl")), 10))
        sid = Path(glob.glob(str(self.home / ".claude/projects/*/*.jsonl"))[0]).stem
        self.relay.close()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "AI_AGENT", "ANTHROPIC"))}
        env.update(HOME=str(self.home), ANTHROPIC_API_KEY=KEY, ANTHROPIC_BASE_URL=self.model.url(), TERM="xterm-256color", DISABLE_AUTOUPDATER="1")
        resumed = ptyrelay.Relay(agent="claude", log=lambda text, detail="": self.logged.append(text))
        resumed.start([CLAUDE, "--dangerously-skip-permissions", "--resume", sid], env=env, cwd=str(self.home))
        self.addCleanup(resumed.close)
        time.sleep(8)
        self.assertIn("no answer saved", ptyrelay._squash(ptyrelay._screen_text(resumed.tail, keep=ptyrelay.TAIL)).replace("noanswersaved", "no answer saved"))
        asked = len(self.model.requests)
        keys = ptyrelay.claude_answer_keys([{"multi": False, "options": COLOUR["options"]}], [{"other": "Stray words"}])
        self.assertFalse(resumed.answer(keys))
        time.sleep(4)
        self.assertEqual(len(self.model.requests), asked, "claude was sent a message the page meant as an answer")

    def test_the_pages_answers_go_through_chats_answer_to_a_real_claude_and_show_as_the_authors_message(self):
        """The whole route but the browser: `Chats.answer` reads the question from claude's own transcript, checks the answers
        against it, and the screen's worker presses the keys into this claude, whose tool result then shows as the author's message."""
        import chat as dfs_chat
        import paths as dfs_paths
        ask = {"questions": [COLOUR, FRUIT]}
        self.start(ask=ask)
        root = Path(tempfile.mkdtemp(dir=os.environ.get("TMPDIR") or None))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        (root / ".dfs" / "items").mkdir(parents=True)
        (root / ".dfs" / "ROADMAP.md").write_text("# Roadmap\n")
        (root / ".dfs" / "items" / "W1.md").write_text("# W1 · sample\n\n## Goal\n\nDo it.\n")
        saved = dfs_paths.work_root, os.environ.get("HOME"), os.environ.get("DFS_RUN_DIR")
        dfs_paths.work_root = lambda: root
        dfs_paths._TAG_CACHE.clear()
        os.environ.update(HOME=str(self.home), DFS_RUN_DIR=str(root / ".dfs" / "runs"))

        def restore():
            dfs_paths.work_root = saved[0]
            dfs_paths._TAG_CACHE.clear()
            for k, v in zip(("HOME", "DFS_RUN_DIR"), saved[1:]):
                os.environ.pop(k, None) if v is None else os.environ.update({k: v})
        self.addCleanup(restore)
        relay = self.relay

        class Screen:
            has_screen = True
            def chat_live(s, scope): return True
            def chat_active(s, scope): return False
            def chat_answer(s, scope, keys): return relay.answer(keys)
        chats = dfs_chat.Chats(worker=lambda: Screen())
        relay.send("ask me")
        self.assertTrue(until(lambda: len(self.model.requests) == 1, 30), self.logged)
        self.assertTrue(until(lambda: glob.glob(str(self.home / ".claude/projects/*/*.jsonl")), 10))
        sid = Path(glob.glob(str(self.home / ".claude/projects/*/*.jsonl"))[0]).stem
        chats.save_sid("W1", sid, "claude")
        self.assertTrue(until(lambda: (chats.state("W1")["messages"] or [{}])[-1].get("question"), 15), "the question is the last message")
        time.sleep(4)                                   # the dialog is drawn
        with self.assertRaises(ValueError):
            chats.answer("W1", [{"pick": [0]}])         # one answer for two questions: nothing is pressed
        chats.answer("W1", [{"other": "Teal"}, {"pick": [0, 2]}])
        self.assertTrue(until(lambda: len(self.model.requests) >= 2, 40), "claude sent no answer: %s" % self.logged)
        got = json.dumps(json.loads(self.model.requests[1])["messages"][-1])
        self.assertIn("Teal", got)
        self.assertIn("Apple, Plum", got)
        self.assertTrue(until(lambda: any(m["role"] == "you" and "Teal" in m["text"] for m in chats.state("W1")["messages"]), 10),
                        chats.state("W1")["messages"])


@unittest.skipUnless(CLAUDE, "no claude here")
class HeadlessTurn(unittest.TestCase):
    """The page's own chats are `claude -p` turns (run.sh `--chat-turn`: `-p`, `--output-format json`, `--session-id`, then
    `--resume`). What a question means there, checked on the newest claude in /nix/store against the fake model."""

    def setUp(self):
        self.model = FakeClaudeModel(ask={"questions": [COLOUR]})
        self.addCleanup(self.model.close)
        self.home = Path(tempfile.mkdtemp(dir=os.environ.get("TMPDIR") or None))
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        (self.home / ".claude").mkdir()
        (self.home / ".claude.json").write_text(json.dumps({
            "hasCompletedOnboarding": True, "theme": "dark", "customApiKeyResponses": {"approved": [KEY[-20:]], "rejected": []},
            "projects": {str(self.home): {"hasTrustDialogAccepted": True}}}))
        (self.home / ".claude" / "settings.json").write_text(json.dumps({"skipDangerousModePermissionPrompt": True}))

    def turn(self, flags, prompt):
        import subprocess
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "AI_AGENT", "ANTHROPIC"))}
        env.update(HOME=str(self.home), ANTHROPIC_API_KEY=KEY, ANTHROPIC_BASE_URL=self.model.url(), DISABLE_AUTOUPDATER="1")
        done = subprocess.run([CLAUDE, "-p", prompt, "--output-format", "json", *flags, "--dangerously-skip-permissions"],
                              env=env, cwd=str(self.home), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_headless_turn_is_not_offered_the_question_tool_and_the_label_resumes_it_as_the_next_message(self):
        import uuid
        import chat as dfs_chat
        sid = str(uuid.uuid4())
        self.turn(["--session-id", sid], "ask me a colour")
        tools = [t["name"] for t in json.loads(self.model.requests[0])["tools"]]
        self.assertNotIn("AskUserQuestion", tools)      # so a real model asks in plain text, which the page shows as it is
        result = json.loads(self.model.requests[1])["messages"][-1]["content"][0]["content"]
        self.assertIn("disabled", result)               # a model that calls it anyway gets an error and goes on
        n = len(self.model.requests)
        self.turn(["--resume", sid], "Blue")
        self.assertEqual(json.loads(self.model.requests[n])["messages"][-1]["content"][0]["text"], "Blue")
        os.environ["HOME"], was = str(self.home), os.environ.get("HOME")
        try:
            got = [(m["role"], m["text"]) for m in dfs_chat.transcript_messages(sid, "claude") if m["role"] == "you"]
        finally:
            os.environ["HOME"] = was
        self.assertEqual(got[-1], ("you", "Blue"), got)


if __name__ == "__main__":
    unittest.main()
