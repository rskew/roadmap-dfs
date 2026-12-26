#!/usr/bin/env python3
"""ptyrelay: agents that run in the background, are typed into by the page, can be looked at
from the terminal (attach) and left running (detach), and a host that keeps many of them.

Run:  python3 roadmap-dfs/scripts/test_ptyrelay.py
"""
import os
import select
import shutil
import struct
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ptyrelay  # noqa: E402


_RUNS = []


def setUpModule():
    """The chat logs go to a run root of their own, not the project's `.dfs/runs/chat/`."""
    _RUNS.append(tempfile.mkdtemp(prefix="dfs-test-runs-"))
    _RUNS.append(os.environ.get("DFS_RUN_DIR"))
    os.environ["DFS_RUN_DIR"] = _RUNS[0]


def tearDownModule():
    if _RUNS[1] is None:
        os.environ.pop("DFS_RUN_DIR", None)
    else:
        os.environ["DFS_RUN_DIR"] = _RUNS[1]
    shutil.rmtree(_RUNS[0], ignore_errors=True)

# an "agent": says it is ready, then logs each line typed at it (paste markers stripped) and echoes it
AGENT = r'''echo ready; while IFS= read -r l; do l=$(printf '%s' "$l" | sed -e 's/\x1b\[20[01]~//g'); echo "$l" >> "$LOG"; echo "heard: $l"; [ "$l" = quit ] && exit 3; done'''


def until(fn, timeout=8):
    end = time.time() + timeout
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.05)
    return False


class Background(unittest.TestCase):
    def setUp(self):
        self.log = Path(tempfile.mkdtemp()) / "log"
        self.log.write_text("")
        self.env = dict(os.environ, LOG=str(self.log))
        self.relay = ptyrelay.Relay().start(["bash", "-c", AGENT], env=self.env)
        self.addCleanup(self.relay.close)

    def lines(self):
        return self.log.read_text().splitlines()

    def test_the_page_types_into_it_with_nobody_looking(self):
        self.assertTrue(self.relay.live)
        self.assertTrue(self.relay.send("first"))
        self.assertTrue(self.relay.send("second\nline"))        # a paste: one message
        self.assertTrue(until(lambda: self.lines()[:1] == ["first"]))
        self.assertTrue(until(lambda: len(self.lines()) >= 2))
        self.assertIn("second", self.lines()[1])

    def test_it_waits_for_a_fresh_agent_to_have_drawn_itself(self):
        slow = ptyrelay.Relay().start(["bash", "-c", "sleep 1.5; " + AGENT], env=self.env)
        self.addCleanup(slow.close)
        t0 = time.time()
        slow.send("early")
        self.assertTrue(until(lambda: "early" in self.lines(), 15))
        self.assertGreater(time.time() - t0, 1.5)               # not typed into the void before it was up

    def test_activity_is_output_in_the_last_moments(self):
        self.relay.send("hi")
        self.assertTrue(until(lambda: self.relay.active))
        self.assertTrue(until(lambda: not self.relay.active, 6))

    def test_an_agent_that_ends_says_it_is_not_running(self):
        self.relay.send("quit")
        self.assertTrue(until(lambda: not self.relay.live))
        self.assertTrue(until(lambda: self.relay.rc is not None), "the exit code is read once the child is reaped, after the relay stops being live")
        self.assertEqual(self.relay.rc, 3)
        self.assertFalse(self.relay.send("late"))

    def test_interrupt_presses_escape_and_the_agent_goes_on(self):
        agent = r'''echo ready; while IFS= read -rsn1 c; do if [ "$c" = $'\e' ]; then echo esc >> "$LOG"; else echo "c:$c" >> "$LOG"; fi; done'''
        r = ptyrelay.Relay().start(["bash", "-c", agent], env=self.env)
        self.addCleanup(r.close)
        self.assertTrue(until(lambda: r.first_out))
        self.assertEqual(r.interrupt(), 0, "nothing was waiting to be typed")
        self.assertTrue(until(lambda: self.lines() == ["esc"]))
        self.assertTrue(r.live, "an interrupt stops the turn, not the agent")
        r.send("x")
        self.assertTrue(until(lambda: "c:x" in self.lines()), "and it still hears what is sent next")

    def test_opencode_is_interrupted_by_two_escapes_and_the_others_by_one(self):
        agent = r'''echo ready; while IFS= read -rsn1 c; do if [ "$c" = $'\e' ]; then echo esc >> "$LOG"; fi; done'''
        for name, presses in (("claude", 1), ("codex", 1), ("kiro", 1), ("opencode", 2)):
            self.log.write_text("")
            r = ptyrelay.Relay(agent=name).start(["bash", "-c", agent], env=self.env)
            self.addCleanup(r.close)
            self.assertTrue(until(lambda: r.first_out))
            r.interrupt()
            self.assertTrue(until(lambda: self.lines() == ["esc"] * presses), name)
            time.sleep(0.6)
            self.assertEqual(self.lines(), ["esc"] * presses, "%s: no more than it takes" % name)

    def test_interrupt_drops_a_message_that_has_not_been_typed(self):
        agent = r'''sleep 1.5; echo ready; while IFS= read -rsn1 c; do echo "c:$c" >> "$LOG"; done'''
        r = ptyrelay.Relay().start(["bash", "-c", agent], env=self.env)
        self.addCleanup(r.close)
        r.send("late")                  # waiting for the agent to draw itself
        time.sleep(0.3)
        self.assertEqual(r.interrupt(), 1, "it says the message was dropped untyped")
        time.sleep(3)
        self.assertNotIn("c:l", self.lines(), "stopped before it was typed, so never typed")

    def test_interrupt_of_an_ended_agent_says_so(self):
        self.relay.send("quit")
        self.assertTrue(until(lambda: not self.relay.live))
        self.assertIsNone(self.relay.interrupt())

    def test_close_ends_it(self):
        self.relay.close()
        self.assertFalse(self.relay.live)
        self.assertTrue(until(lambda: self.relay.rc is not None))


# an "agent" that, like a claude started a moment ago, takes pasted text into its input and ignores
# Enter until it has loaded; once it has, Enter submits what is in the input and an empty one does nothing
LOADING = r'''
import os, sys, time, tty
tty.setraw(0)
t0 = time.time()
sys.stdout.write("ready\r\n"); sys.stdout.flush()
buf = ""
while True:
    d = os.read(0, 4096).decode()
    for ch in d.replace("\x1b[200~", "").replace("\x1b[201~", ""):
        if ch == "\r":
            if time.time() - t0 > 3.0 and buf:
                open(os.environ["LOG"], "a").write(buf + "\n")
                sys.stdout.write("working on " + buf + "\r\n"); sys.stdout.flush()
                buf = ""
        else:
            buf += ch
'''


# run.sh's line before `nix run` starts claude, then 3s of nix's progress-line clears in which the terminal is not yet read;
# what was typed meanwhile is lost, and once drawn the agent takes a message and submits it on Enter
STARTING = r'''
import os, sys, time, tty
sys.stdout.write("dfs_run: opening an interactive claude session for the project\r\n"); sys.stdout.flush()
for gap in (0.2, 1.2, 1.6):         # nix run clearing its progress line while it loads claude
    time.sleep(gap)
    sys.stdout.write("\r\x1b[K"); sys.stdout.flush()
tty.setraw(0)
sys.stdout.write("\x1b[?2004hready\r\n"); sys.stdout.flush()
buf = ""
while True:
    d = os.read(0, 4096).decode()
    for ch in d.replace("\x1b[200~", "").replace("\x1b[201~", ""):
        if ch == "\r":
            if buf:
                open(os.environ["LOG"], "a").write(buf + "\n")
                buf = ""
        else:
            buf += ch
'''


class Resubmitting(unittest.TestCase):
    def setUp(self):
        self.log = Path(tempfile.mkdtemp()) / "log"
        self.log.write_text("")
        self.env = dict(os.environ, LOG=str(self.log))

    def lines(self):
        return self.log.read_text().splitlines()

    def test_a_first_message_whose_enter_a_loading_claude_ignored_is_submitted(self):
        relay = ptyrelay.Relay(agent="claude").start([sys.executable, "-c", LOADING], env=self.env)
        self.addCleanup(relay.close)
        relay.send("Continue")
        self.assertTrue(until(lambda: self.lines() == ["Continue"], 15), self.lines())
        relay.send("again")
        self.assertTrue(until(lambda: self.lines() == ["Continue", "again"], 8), self.lines())

    def test_a_first_message_waits_for_the_agent_run_sh_says_it_is_starting_to_draw_itself(self):
        relay = ptyrelay.Relay(agent="claude").start([sys.executable, "-c", STARTING], env=self.env)
        self.addCleanup(relay.close)
        relay.send("Continue")
        self.assertTrue(until(lambda: self.lines() == ["Continue"], 15), self.lines())

    def test_a_message_that_was_submitted_gets_no_second_enter(self):
        relay = ptyrelay.Relay(agent="claude").start(["bash", "-c", AGENT], env=self.env)
        self.addCleanup(relay.close)
        relay.send("one")
        self.assertTrue(until(lambda: self.lines() == ["one"]))
        time.sleep(ptyrelay.SUBMIT_WAIT + 0.5)
        self.assertEqual(self.lines(), ["one"])             # an Enter again would have been heard as an empty line


# claude at its usage limit: the answer, then the menu it waits at. A key other than Esc is not a message (the menu takes it
# and does nothing); Esc leaves the menu for the prompt, where a line typed and entered is submitted.
LIMIT_MENU = r"""
import os, sys, time, tty
tty.setraw(0)
GAPS = os.environ.get("GAPS")       # claude draws a blank cell as a cursor move forward, not as a space
def put(text):
    sys.stdout.write(text.replace(" ", "\x1b[1C") if GAPS else text)
put("\x1b[?2004hready\r\n  \u23bf  You've hit your session limit \u00b7 " + os.environ.get("RESETS", "resets 5:20pm (UTC)") + "\r\n")
put("What do you want to do?\r\n\u276f 1. Stop and wait for limit to reset\r\n2. Wait here\r\n3. Upgrade your plan\r\nEnter to confirm \u00b7 Esc to cancel\r\n")
sys.stdout.flush()
menu, buf = True, ""
while True:
    d = os.read(0, 4096).decode()
    for ch in d.replace("\x1b[200~", "").replace("\x1b[201~", ""):
        if ch == "\x1b" and menu:
            menu = False
            sys.stdout.write("\r\n\u276f \r\n"); sys.stdout.flush()
        elif menu:
            pass
        elif ch == "\r":
            if buf:
                open(os.environ["LOG"], "a").write(buf + "\n")
                if os.environ.get("ECHO"):                  # the transcript draws the message back once it is entered
                    put("\r\n\u276f " + buf + "\r\n")
                buf = ""
                if os.environ.get("ANSWER") == "limit":     # still at the limit: it says so and draws the menu again
                    put("  \u23bf  You've hit your session limit\r\nWhat do you want to do?\r\n\u276f 1. Stop and wait for limit to reset\r\n")
                elif os.environ.get("ANSWER") == "slow":    # a spinner for 3 s, then the footer saying it is still at the limit
                    for i in range(10):
                        put("\r\u273b Thinking " + "." * i); sys.stdout.flush(); time.sleep(0.3)
                    put("\r\n\u26a0 Usage limit reached \u00b7 limit resets 12:50pm\r\n")
                elif os.environ.get("ANSWER") == "banner":  # still at the limit: only its footer says so (seen in a real chat's log)
                    put("\r\n\u26a0 Usage limit reached \u00b7 limit resets 12:50pm\r\n")
                else:                                       # the limit has lifted: an ordinary answer
                    put("\r\nHere is the answer\r\n")
                sys.stdout.flush()
        else:
            buf += ch
"""


class LimitMenu(unittest.TestCase):
    def setUp(self):
        self.log = Path(tempfile.mkdtemp()) / "log"
        self.log.write_text("")
        self.env = dict(os.environ, LOG=str(self.log))
        self.relay = ptyrelay.Relay(agent="claude").start([sys.executable, "-c", LIMIT_MENU], env=self.env)
        self.addCleanup(self.relay.close)

    def lines(self):
        return self.log.read_text().splitlines()

    def test_the_menu_is_noticed_with_the_time_the_limit_lifts(self):
        self.assertTrue(until(lambda: self.relay.limit, 8))
        got = self.relay.limit
        self.assertEqual(got["resets"], "resets 5:20pm (UTC)")
        self.assertGreater(got["reset_at"], time.time() - 1)
        self.assertTrue(self.relay.limit_menu)

    def test_a_message_is_typed_after_escape_has_left_the_menu_and_not_into_it(self):
        self.assertTrue(until(lambda: b"Stop and wait for limit" in bytes(self.relay.tail), 8))
        self.relay.send("hello")
        self.assertTrue(until(lambda: self.lines() == ["hello"], 15), self.lines())

    def send_and_wait(self, relay, text):
        relay.send(text)
        self.assertTrue(until(lambda: text in self.lines(), 15), self.lines())

    def relay_with(self, **env):
        self.relay.close()
        patch = mock.patch.object(ptyrelay, "LIMIT_PROBE", 2.0)
        patch.start()
        self.addCleanup(patch.stop)
        relay = ptyrelay.Relay(agent="claude").start(
            [sys.executable, "-c", LIMIT_MENU], env=dict(self.env, **env))
        self.addCleanup(relay.close)
        self.assertTrue(until(lambda: relay.limit, 8))
        return relay

    def test_a_limit_with_no_reset_time_it_can_read_is_dropped_once_the_agent_answers_a_message(self):
        relay = self.relay_with(RESETS="resets 5:20pm (Europe/Berlin)")
        self.assertIsNone(relay.limit["reset_at"])
        self.send_and_wait(relay, "hello")
        self.assertTrue(until(lambda: relay.limit is None, 8), relay.limit)

    def test_a_limit_the_agent_says_again_after_a_message_is_kept(self):
        relay = self.relay_with(ANSWER="limit")
        self.send_and_wait(relay, "hello")
        time.sleep(ptyrelay.LIMIT_PROBE + 1)
        self.assertTrue(relay.limit)

    def test_a_menu_drawn_with_cursor_moves_for_its_spaces_is_noticed_with_its_reset_time(self):
        relay = self.relay_with(GAPS="1")
        self.assertNotIn(ptyrelay.LIMIT_MENU, bytes(relay.tail))       # the stub's bytes hold no such run
        self.assertEqual(relay.limit["resets"], "resets 5:20pm (UTC)")
        self.assertTrue(relay.limit_menu)
        self.send_and_wait(relay, "hello")                              # Esc first, then the message

    def test_a_limit_said_in_words_with_cursor_moves_for_spaces_is_kept_after_a_message(self):
        for answer in ("limit", "banner"):
            with self.subTest(answer=answer):
                relay = self.relay_with(GAPS="1", ANSWER=answer)
                self.send_and_wait(relay, "hello")
                time.sleep(ptyrelay.LIMIT_PROBE + 1)
                self.assertTrue(relay.limit)

    def test_a_limit_is_not_dropped_while_the_agent_is_still_answering_and_is_kept_when_the_answer_says_it_is_at_it(self):
        relay = self.relay_with(ANSWER="slow")             # LIMIT_PROBE is 2 s here, the answer takes 3 s
        self.send_and_wait(relay, "hello")
        time.sleep(ptyrelay.LIMIT_PROBE + 1.5)
        self.assertTrue(relay.limit)
        time.sleep(3)
        self.assertTrue(relay.limit)

    def test_a_limit_is_dropped_when_the_agent_answers_with_cursor_moves_for_spaces_and_no_limit_words(self):
        relay = self.relay_with(GAPS="1", RESETS="resets 5:20pm (Europe/Berlin)")
        self.send_and_wait(relay, "hello")
        self.assertTrue(until(lambda: relay.limit is None, 8), relay.limit)

    def test_a_relay_that_ends_while_escape_is_awaited_drops_the_message_and_does_not_hang(self):
        self.assertTrue(until(lambda: self.relay.limit_menu, 8))
        start = time.time()
        self.relay.send("hello")
        time.sleep(0.5)
        self.relay.close()
        self.assertTrue(until(lambda: not self.relay.live, 8))
        time.sleep(1)
        self.assertLess(time.time() - start, ptyrelay.LIMIT_MENU_WAIT + 4)
        self.assertEqual(self.lines(), [])

    def test_a_read_that_ends_exactly_at_the_menu_phrase_does_not_find_it_again_in_the_next(self):
        relay = ptyrelay.Relay(agent="claude")
        relay._follow_limit(b"... 1. " + ptyrelay.LIMIT_MENU)
        self.assertTrue(relay.limit_menu)
        at = relay.limit_at
        relay.limit_menu = False        # Esc was pressed
        relay._follow_limit(b"\r\n2. Wait here\r\n")
        self.assertFalse(relay.limit_menu)
        self.assertEqual(relay.limit_at, at)
        relay._follow_limit(ptyrelay.LIMIT_MENU[:5]); relay._follow_limit(ptyrelay.LIMIT_MENU[5:])     # a phrase split over two reads is found
        self.assertTrue(relay.limit_menu)

    def test_the_menu_phrase_is_found_when_a_read_cuts_an_escape_sequence_between_its_words(self):
        relay = ptyrelay.Relay(agent="claude")
        phrase = ptyrelay.LIMIT_MENU.replace(b" ", b"\x1b[1C")
        cut = phrase.index(b"\x1b[1C") + 3                  # inside the first cursor move
        relay._follow_limit(b"1.\x1b[1C" + phrase[:cut])
        self.assertFalse(relay.limit_menu)
        relay._follow_limit(phrase[cut:])
        self.assertTrue(relay.limit_menu)

    def test_the_words_of_a_real_chats_stripped_screens_are_read_as_the_limit_and_ordinary_ones_are_not(self):
        # the lines of .dfs/runs/chat/project.log and W68.log as `chatlog.screen_text` left them
        said = ["\u26a0Usagelimitreached \u00b7limitresets12:50pm\u00b7clau.de/wrap-up",
                "Youvehityoursessionlimit\u00b7resets5:20pm(UTC)",
                "You've hit your weekly limit", "Usage limit reached", "Session limit reached", "\u276f /rate-limit-options"]
        not_said = ["Here is the answer", "You've used 99% of your session limit \u00b7 resets 2am (UTC)",
                    "-Limit:Theprocessthattookthelockmayalreadybegonebythetimethelististaken"]
        for text in said:
            self.assertTrue(ptyrelay.Relay._says_limit(text.encode()), text)
        for text in not_said:
            self.assertFalse(ptyrelay.Relay._says_limit(text.encode()), text)

    def test_a_message_that_holds_limit_words_is_not_taken_as_the_agent_saying_it_is_still_at_the_limit(self):
        relay = self.relay_with(ECHO="1")
        self.send_and_wait(relay, "did you hit your usage limit")
        self.assertTrue(until(lambda: relay.limit is None, 8), relay.limit)

    def test_a_message_that_holds_limit_words_is_not_the_agents_answer_where_its_echo_wraps(self):
        message = "did you hit your usage limit or is the rate limit what it is"
        drawn = ("\r\n\u276f " + message[:20] + "\r\n  " + message[20:] + "\r\n").encode()     # a wrapped line, indented
        self.assertTrue(ptyrelay.Relay._says_limit(drawn))
        self.assertFalse(ptyrelay.Relay._says_limit(drawn, ptyrelay._squash(message)))

    def test_another_agent_is_not_read_for_the_menu(self):
        relay = ptyrelay.Relay(agent="codex").start([sys.executable, "-c", LIMIT_MENU], env=self.env)
        self.addCleanup(relay.close)
        self.assertTrue(until(lambda: relay.first_out, 8))
        time.sleep(0.5)
        self.assertIsNone(relay.limit)


class Looking(unittest.TestCase):
    """The terminal: a pipe for the keys and one for the display."""

    def setUp(self):
        self.keys_r, self.keys_w = os.pipe()
        self.out_r, self.out_w = os.pipe()
        self._io = sys.stdin, sys.stdout
        sys.stdin, sys.stdout = os.fdopen(self.keys_r, "r"), os.fdopen(self.out_w, "w")
        self.log = Path(tempfile.mkdtemp()) / "log"
        self.log.write_text("")
        self.relay = ptyrelay.Relay().start(["bash", "-c", AGENT], env=dict(os.environ, LOG=str(self.log)))
        self.addCleanup(self.relay.close)
        self.result = []
        self.t = threading.Thread(target=lambda: self.result.append(self.relay.attach()), daemon=True)

    def tearDown(self):
        # `attach` reads these descriptors until the chat ends: end it and wait for the thread before they
        # are closed, or a thread still in `attach` reads whatever next gets the same descriptor numbers
        self.relay.close()
        if self.t.is_alive():
            self.t.join(10)
        sys.stdin, sys.stdout = self._io
        for fd in (self.keys_w, self.out_r):
            try:
                os.close(fd)
            except OSError:
                pass

    def seen(self, needle, timeout=30):
        got, end = b"", time.time() + timeout
        while time.time() < end:
            if select.select([self.out_r], [], [], 0.1)[0]:
                got += os.read(self.out_r, 4096)
                if needle in got:
                    return True
        return False

    def looking(self):
        """Start `attach` and wait until the display shows the agent's output. What the agent printed before
        it was attached is not replayed, so a "ready" it printed at start may never be shown: a line typed
        once `attach` has the display is the first thing it is sure to show."""
        self.t.start()
        self.assertTrue(until(lambda: self.relay.attached, 30), "attach did not start")
        self.assertTrue(self.relay.send("probe"))
        self.assertTrue(self.seen(b"heard: probe"))

    def test_attached_it_shows_and_takes_the_keyboard_and_the_page_still_types(self):
        self.looking()
        self.assertTrue(self.relay.send("from the page"))
        self.assertTrue(self.seen(b"heard: from the page"))
        os.write(self.keys_w, b"from the keys\r")
        self.assertTrue(self.seen(b"heard: from the keys"))

    def test_ctrl_bracket_detaches_and_it_keeps_running(self):
        self.looking()
        os.write(self.keys_w, b"abc\x1d")
        self.t.join(5)
        self.assertEqual(self.result, [True])
        self.assertTrue(self.relay.live)
        self.assertFalse(self.relay.attached)
        self.relay.send("after")                                # still reachable from the page
        self.assertTrue(until(lambda: "after" in self.log.read_text()))

    def test_attached_the_screen_goes_on_polling_while_keys_keep_coming(self):
        """The screen's thread is in `attach` for as long as the chat is looked at, so its poll
        (the page's work Start, the work's tick) runs from here, and a steady stream of keys
        must not starve it."""
        polls = []
        self.t = threading.Thread(target=lambda: self.result.append(
            self.relay.attach(idle=lambda: polls.append(time.time()), every=0.1)), daemon=True)
        self.looking()
        end = time.time() + 5.0
        while time.time() < end and len(polls) < 5:            # a key every 20 ms, faster than `every`
            os.write(self.keys_w, b"x")
            time.sleep(0.02)
        os.write(self.keys_w, b"\x1d")
        self.t.join(5)
        self.assertEqual(self.result, [True])
        self.assertGreaterEqual(len(polls), 5, "starved: the poll ran %d times in 5s of keys" % len(polls))

    def test_when_it_ends_attached_that_is_said(self):
        self.t.start()
        os.write(self.keys_w, b"quit\r")
        self.t.join(8)
        self.assertEqual(self.result, [False])

    def test_modes_are_followed_across_two_reads(self):
        r = ptyrelay.Relay()
        r._follow_modes(b"x\x1b[?1049h\x1b[?20")
        r._follow_modes(b"04h\x1b[?25l\x1b[?1000h\x1b[?1000l")
        self.assertEqual(r.modes, {1049, 2004})

    def test_attach_switches_the_terminal_to_them_and_back_on_detach(self):
        self.relay.close()
        self.relay = ptyrelay.Relay().start(["bash", "-c", r"printf '\033[?1049h\033[?2004h\033[?25l'; " + AGENT],
                                            env=dict(os.environ, LOG=str(self.log)))
        self.addCleanup(self.relay.close)
        self.assertTrue(until(lambda: self.relay.modes == {1049, 2004}))
        self.t = threading.Thread(target=lambda: self.result.append(self.relay.attach()), daemon=True)
        self.t.start()
        self.assertTrue(self.seen(b"\x1b[?1049h\x1b[?2004h"))
        os.write(self.keys_w, b"\x1d")
        self.t.join(5)
        self.assertTrue(self.seen(b"\x1b[?1049l\x1b[?2004l"))

    def test_grapheme_cluster_width_set_in_the_background_reaches_the_terminal_and_is_reset(self):
        """opencode writes ESC[?2027h at start-up, while nobody is attached; a terminal that never gets it
        measures a ZWJ emoji or a flag by its parts, so the chat's columns would be off."""
        self.relay.close()
        self.relay = ptyrelay.Relay().start(["bash", "-c", r"printf '\033[?2027h'; " + AGENT],
                                            env=dict(os.environ, LOG=str(self.log)))
        self.addCleanup(self.relay.close)
        self.assertTrue(until(lambda: self.relay.modes == {2027}))
        self.t = threading.Thread(target=lambda: self.result.append(self.relay.attach()), daemon=True)
        self.t.start()
        self.assertTrue(self.seen(b"\x1b[?2027h"))
        os.write(self.keys_w, b"\x1d")
        self.t.join(5)
        self.assertTrue(self.seen(b"\x1b[?2027l"))

    def test_a_terminal_resized_as_it_attaches_leaves_the_agent_the_new_size(self):
        """herdr narrows its pane by a column as the screen leaves curses, just as `attach` reads the
        size: the SIGWINCH handler sets the new one while the redraw step sleeps, and the stale one
        read before it must not be written over it."""
        real, out = ptyrelay._winsize, sys.stdout.fileno()
        sizes = {"now": struct.pack("HHHH", 33, 74, 0, 0)}

        def winsize(fd):
            return sizes["now"] if fd == out else real(fd)
        ptyrelay._winsize = winsize
        self.addCleanup(setattr, ptyrelay, "_winsize", real)
        real_sleep = time.sleep

        def sleep(s):                           # the terminal resizes during the redraw step's sleep
            sizes["now"] = struct.pack("HHHH", 33, 73, 0, 0)
            real_sleep(s)
        ptyrelay.time = types.SimpleNamespace(sleep=sleep, time=time.time)
        self.addCleanup(setattr, ptyrelay, "time", time)
        self.relay.resize((33, 74))
        polled = threading.Event()
        self.t = threading.Thread(target=lambda: self.result.append(
            self.relay.attach(idle=polled.set, every=0.1)), daemon=True)
        self.t.start()
        # the first poll comes after the redraw step, which passes through 73 on its way
        self.assertTrue(polled.wait(30), "attach had not finished fitting the agent in 30s")
        self.assertEqual(struct.unpack("HHHH", real(self.relay.fd))[:2], (33, 73))

    def test_the_scrollback_erase_is_not_shown_but_the_text_around_it_is(self):
        """kiro sends ESC[3J with every redraw, which would erase the shell history above the roadmap."""
        self.looking()
        self.assertTrue(self.relay.send("a\x1b[3Jb"))
        self.assertTrue(self.seen(b"heard: ab"))

    def test_a_scrollback_erase_cut_between_two_reads_is_held_back_and_nothing_else_is(self):
        r = ptyrelay.Relay()
        for cut in range(1, 4):
            whole = b"one\x1b[3Jtwo"
            first = r._without_scrollback_erase(whole[:3 + cut])
            self.assertEqual(first + r._without_scrollback_erase(whole[3 + cut:]), b"onetwo", cut)
        self.assertEqual(r._without_scrollback_erase(b"\x1b[2J\x1b[H\x1b[3"), b"\x1b[2J\x1b[H")
        self.assertEqual(r._without_scrollback_erase(b"4m"), b"\x1b[34m")      # not an erase: given back whole

    def written_sizes(self, chat_size):
        """The sizes `attach` writes to the chat's pty when the terminal is 33x74 and the chat starts at
        `chat_size`: fcntl.ioctl is recorded and still done."""
        real_winsize, out = ptyrelay._winsize, sys.stdout.fileno()
        real_ioctl = ptyrelay.fcntl.ioctl
        wrote = []

        def winsize(fd):
            return struct.pack("HHHH", 33, 74, 0, 0) if fd == out else real_winsize(fd)

        def ioctl(fd, request, *args):
            if fd == self.relay.fd and request == ptyrelay.termios.TIOCSWINSZ:
                wrote.append(struct.unpack("HHHH", args[0])[:2])
            return real_ioctl(fd, request, *args)
        ptyrelay._winsize = winsize
        ptyrelay.fcntl.ioctl = ioctl
        self.addCleanup(setattr, ptyrelay, "_winsize", real_winsize)
        self.addCleanup(setattr, ptyrelay.fcntl, "ioctl", real_ioctl)
        self.relay.resize(chat_size)
        wrote.clear()                           # the chat's own resize above is not attach's
        polled = threading.Event()
        self.t = threading.Thread(target=lambda: self.result.append(
            self.relay.attach(idle=polled.set, every=0.1)), daemon=True)
        self.t.start()
        self.assertTrue(polled.wait(30), "attach had not finished fitting the agent in 30s")
        return list(wrote)

    def test_attach_resizes_once_when_the_chat_is_not_the_terminals_size(self):
        """A size change is what makes the agent draw itself again, so a chat of another size needs no
        cols-1 step, which would paint a whole frame one column narrower than the terminal."""
        self.assertEqual(self.written_sizes((40, 120)), [(33, 74)])

    def test_attach_takes_the_narrower_step_only_when_the_chat_is_already_the_terminals_size(self):
        self.assertEqual(self.written_sizes((33, 74)), [(33, 73), (33, 74)])

    def test_attaching_to_a_chat_that_has_already_ended_returns_false(self):
        gone = ptyrelay.Relay().start(["bash", "-c", "exit 127"])
        self.addCleanup(gone.close)
        self.assertTrue(until(lambda: gone.fd is None))
        self.assertIs(gone.attach(), False)


class Sizing(unittest.TestCase):
    """A chat wraps for the terminal it will be looked at in, not for a fixed 120 columns."""

    def agent(self, size=None):
        out = Path(tempfile.mkdtemp()) / "size"
        script = "stty size > %s; trap 'stty size >> %s' WINCH; echo > %s.armed; while :; do sleep 0.1; done" % (out, out, out)
        relay = ptyrelay.Relay().start(["bash", "-c", script], size=size)
        self.addCleanup(relay.close)
        return relay, out

    def armed(self, out):
        """The agent has its WINCH trap in place: a resize before that is lost, not answered."""
        return until(lambda: Path(str(out) + ".armed").exists(), 30)

    def sizes(self, out):
        return out.read_text().splitlines() if out.exists() else []

    def test_it_starts_at_the_size_of_the_screens_terminal(self):
        real = ptyrelay._terminal_size
        ptyrelay._terminal_size = lambda: (30, 77)
        self.addCleanup(setattr, ptyrelay, "_terminal_size", real)
        _, out = self.agent()
        self.assertTrue(until(lambda: self.sizes(out) == ["30 77"]), self.sizes(out))

    def test_without_a_terminal_it_is_40_by_120(self):
        real = ptyrelay._winsize
        ptyrelay._winsize = lambda fd: b"\0" * 8
        self.addCleanup(setattr, ptyrelay, "_winsize", real)
        self.assertEqual(ptyrelay._terminal_size(), (40, 120))

    def test_a_resize_of_the_screen_reaches_the_chats_in_the_background(self):
        relay, out = self.agent(size=(40, 120))
        self.assertTrue(self.armed(out), "the agent did not get as far as its trap in 30s")
        self.assertEqual(self.sizes(out), ["40 120"])
        host = ptyrelay.ChatHost()
        host.relays["W1"] = relay
        host.resize((24, 60))
        self.assertTrue(until(lambda: self.sizes(out) == ["40 120", "24 60"], 30), self.sizes(out))

    def test_a_chat_with_a_terminal_attached_is_left_to_it(self):
        relay, out = self.agent(size=(40, 120))
        self.assertTrue(self.armed(out), "the agent did not get as far as its trap in 30s")
        self.assertEqual(self.sizes(out), ["40 120"])
        relay.attached = True
        relay.resize((24, 60))
        time.sleep(0.3)
        self.assertEqual(self.sizes(out), ["40 120"])

    def test_the_screen_tells_the_chats_each_new_size_once_wherever_it_was_resized(self):
        import tui
        sizes, host = [], ptyrelay.ChatHost()
        host.resize = sizes.append
        ui = object.__new__(tui.UI)
        ui.chat_host = host
        real = ptyrelay._terminal_size
        ptyrelay._terminal_size = lambda: self.now
        self.addCleanup(setattr, ptyrelay, "_terminal_size", real)
        for self.now in [(30, 100), (30, 100), (24, 60), (24, 60)]:
            ui.follow_terminal_size()       # the poll tick, which a prompt or dialog does not stop
        self.assertEqual(sizes, [(30, 100), (24, 60)])

    def test_the_poll_tick_follows_the_terminal_size_before_anything_else(self):
        import tui
        calls = []

        class Stop(Exception):
            pass

        def stop():
            raise Stop

        ui = object.__new__(tui.UI)
        ui.follow_terminal_size = lambda: calls.append("follow")
        ui.agent_update_tick = stop         # the next thing `poll` does, so it ends here
        with self.assertRaises(Stop):
            ui.poll()
        self.assertEqual(calls, ["follow"])

    # (a test of a call, kept though its node is parked: deleting the call in `UI.loop` turns it red)
    def test_a_resize_key_in_the_main_loop_follows_the_terminal_size(self):
        import curses
        import tui
        calls, keys = [], iter([curses.KEY_RESIZE])

        def getch():
            try:
                return next(keys)
            except StopIteration:
                raise KeyboardInterrupt     # ends `loop` after the one key

        ui = object.__new__(tui.UI)
        ui.scr = types.SimpleNamespace(timeout=lambda ms: None, getch=getch)
        ui.draw = lambda: None
        ui.follow_terminal_size = lambda: calls.append("follow")
        ui.loop()
        self.assertEqual(calls, ["follow"])


class Leaving(unittest.TestCase):
    """Ending a chat is a SIGTERM, as ctrl-c is to a claude in a terminal, with a SIGKILL behind
    it; the screen's exit waits, so the backstop is not left to a thread that dies with it."""

    def setUp(self):
        self.pids = Path(tempfile.mkdtemp()) / "pids"
        self.addCleanup(self.sweep)

    def started(self):
        return [int(x) for x in self.pids.read_text().split()] if self.pids.exists() else []

    def sweep(self):
        for p in self.started():
            try:
                os.kill(p, 9)
            except OSError:
                pass

    def gone(self, pid):
        try:
            return Path("/proc/%d/stat" % pid).read_text().rsplit(")", 1)[1].split()[0] == "Z"
        except OSError:
            return True

    def test_sigterm_is_enough_for_an_agent_that_stops_what_it_started(self):
        # what claude does on SIGTERM: stop its tool process, then exit
        script = "sleep 600 & echo $$ $! >> %s; trap 'kill $!; exit' TERM; wait" % self.pids
        relay = ptyrelay.Relay().start(["bash", "-c", script])
        self.assertTrue(until(lambda: len(self.started()) == 2))
        t = time.time()
        relay.close(wait=True)
        self.assertLess(time.time() - t, 1.5)       # before the SIGKILL backstop's two seconds
        self.assertTrue(all(self.gone(p) for p in self.started()), self.started())

    def test_close_all_returns_only_when_an_agent_that_ignores_sigterm_is_gone(self):
        host = ptyrelay.ChatHost()
        script = "trap '' HUP TERM; echo $$ >> %s; while :; do sleep 1; done" % self.pids
        host.ensure("W1", lambda: (["bash", "-c", script], None, None))
        host.ensure("project", lambda: (["bash", "-c", script], None, None))
        self.assertTrue(until(lambda: len(self.started()) == 2))
        host.close_all()
        self.assertTrue(all(self.gone(p) for p in self.started()), self.started())
        self.assertEqual(host.live_scopes(), [])


class Idling(unittest.TestCase):
    def test_only_a_chat_nobody_is_using_is_closed_and_a_dead_one_is_forgotten(self):
        host = ptyrelay.ChatHost()
        self.addCleanup(host.close_all)
        mk = lambda: (["bash", "-c", "echo ready; sleep 30"], None, None)
        quiet, busy, looked, dead = (host.ensure(n, mk) for n in ("quiet", "busy", "looked", "dead"))
        self.assertTrue(until(lambda: all(r.first_out for r in (quiet, busy, looked, dead))))
        looked.attached = True
        dead.close(wait=True)
        later = time.time() + 100
        busy.last_out = later - 1
        self.assertEqual(host.reap_idle(60, now=later), ["quiet"])
        self.assertFalse(quiet.live)
        self.assertTrue(busy.live and looked.live)
        self.assertEqual(sorted(host.relays), ["busy", "looked"])
        busy.outbox.put("typed, not yet sent")
        self.assertEqual(host.reap_idle(60, now=later + 1000), [], "a chat with something waiting is not idle")
        looked.attached = False
        self.assertEqual(host.reap_idle(60, now=later + 1000), ["looked"])
        self.assertFalse(looked.send("too late"), "a closed chat takes no message")


class Recording(unittest.TestCase):
    """A chat nobody is attached to leaves a record: what happened to it, and its last words."""

    def setUp(self):
        self.log = Path(tempfile.mkdtemp()) / "log"
        self.log.write_text("")
        self.env = dict(os.environ, LOG=str(self.log))
        self.said = []

    def start(self, script=AGENT):
        r = ptyrelay.Relay(lambda t, d="": self.said.append((t, d))).start(["bash", "-c", script], env=self.env)
        self.addCleanup(r.close)
        return r

    def has(self, needle):
        return any(needle in t or needle in d for t, d in self.said)

    def test_start_a_message_its_typing_and_the_exit_are_recorded_with_its_last_output(self):
        r = self.start()
        self.assertTrue(until(lambda: self.has("start pid=")))
        r.send("hello")
        self.assertTrue(until(lambda: self.has("queued")))
        self.assertTrue(until(lambda: self.has("typed 5 characters")))
        r.send("quit")
        self.assertTrue(until(lambda: self.has("exit rc=3")))
        self.assertTrue(self.has("nobody closed it"))
        self.assertTrue(self.has("heard: hello"))       # the agent's last words, beneath the exit
        self.assertFalse(r.send("late"))
        self.assertTrue(self.has("refused: the agent is not running"))

    def test_an_agent_that_never_wrote_says_no_output_and_a_bare_close_says_closed(self):
        r = self.start("sleep 30")
        self.assertTrue(until(lambda: self.has("start pid=")))
        r.close(wait=True)
        self.assertTrue(until(lambda: self.has("exit signal")))
        line = [t for t, _ in self.said if t.startswith("exit ")][0]
        self.assertIn("no output (closed)", line)
        self.assertNotIn("-1s", line)

    def test_a_message_the_agent_died_before_taking_is_logged_as_dropped(self):
        r = self.start("sleep 0.3; exit 4")
        r.send("too late")
        self.assertTrue(until(lambda: self.has("exit rc=4")))
        self.assertTrue(until(lambda: self.has("dropped")))

    def test_a_close_says_who_closed_it(self):
        r = self.start()
        self.assertTrue(until(lambda: r.first_out))
        r.close(why="idle 1800s")
        self.assertTrue(until(lambda: self.has("exit signal 15")))
        self.assertTrue(self.has("closed: idle 1800s"))

    def test_silence_after_a_message_is_logged_once_with_the_last_screen(self):
        old = ptyrelay.STALL
        ptyrelay.STALL = 1.0
        self.addCleanup(setattr, ptyrelay, "STALL", old)
        r = self.start("echo ready; cat >/dev/null")          # takes the message and says nothing
        r.send("anyone there")
        self.assertTrue(until(lambda: self.has("quiet for"), 20))
        self.assertTrue(self.has("bytes of output since it was typed"))
        self.assertTrue(self.has("ready"))
        time.sleep(1.5)
        self.assertEqual(sum("quiet for" in t for t, _ in self.said), 1)

    def test_the_host_binds_each_chat_to_its_scope_and_writes_the_files(self):
        root = tempfile.mkdtemp()
        old = os.environ.get("DFS_RUN_DIR")
        os.environ["DFS_RUN_DIR"] = root
        self.addCleanup(lambda: os.environ.pop("DFS_RUN_DIR") if old is None else os.environ.update(DFS_RUN_DIR=old))
        host = ptyrelay.ChatHost()
        host.ensure("project", lambda: (["bash", "-c", AGENT], self.env, None))
        host.close("project", wait=True, why="new chat")
        f = Path(root) / "chat" / "project.log"
        self.assertTrue(until(lambda: f.exists() and "closed: new chat" in f.read_text()))
        self.assertIn("start pid=", f.read_text())


class Hosting(unittest.TestCase):
    def test_many_run_at_once_one_per_scope_and_a_dead_one_is_started_again(self):
        host = ptyrelay.ChatHost()
        self.addCleanup(host.close_all)
        made = []
        mk = lambda tag: (lambda: (made.append(tag), (["bash", "-c", "echo ready; sleep 30"], None, None))[1])
        a = host.ensure("W1", mk("a"))
        b = host.ensure("W2", mk("b"))
        self.assertIs(host.ensure("W1", mk("again")), a)
        self.assertEqual(made, ["a", "b"])
        self.assertEqual(sorted(host.live_scopes()), ["W1", "W2"])
        host.close("W1")
        self.assertIsNone(host.get("W1"))
        self.assertIs(host.get("W2"), b)
        self.assertIsNot(host.ensure("W1", mk("c")), a)
        self.assertEqual(made, ["a", "b", "c"])


class AnswerKeys(unittest.TestCase):
    """`claude_answer_keys`: the key presses for claude's question dialog, as a real claude 2.1.357 took them (test_claude_chat
    `QuestionDialogKeys` sends them to one). A pure function, so every shape and every refusal is checked here."""
    D, E, S = ptyrelay.DOWN, ptyrelay.ENTER, ptyrelay.SPACE
    ONE = {"options": [{"label": "Red"}, {"label": "Green"}, {"label": "Blue"}]}
    MANY = {"multi": True, "options": [{"label": "Apple"}, {"label": "Pear"}, {"label": "Plum"}]}

    def test_a_pick_one_answer_goes_down_to_its_row_and_enters_then_submits(self):
        keys = ptyrelay.claude_answer_keys([self.ONE], [{"pick": [2]}])
        self.assertEqual(keys, [self.D, self.D, self.E, self.E])
        self.assertEqual(ptyrelay.claude_answer_keys([self.ONE], [{"pick": [0]}]), [self.E, self.E])

    def test_a_multiple_choice_answer_toggles_each_row_then_goes_to_next_below_something_else(self):
        keys = ptyrelay.claude_answer_keys([self.MANY], [{"pick": [2, 0]}])     # in any order: the cursor only goes down
        self.assertEqual(keys, [self.S, self.D, self.D, self.S, self.D, self.D, self.E, self.E])
        self.assertEqual(ptyrelay.claude_answer_keys([self.MANY], [{"pick": [1]}]),
                         [self.D, self.S] + [self.D] * 3 + [self.E, self.E])

    def test_words_go_in_the_something_else_row_after_every_option(self):
        keys = ptyrelay.claude_answer_keys([self.ONE], [{"other": "  Teal,\n a bit dark "}])
        self.assertEqual(keys, [self.D] * 3 + [self.E, b"Teal, a bit dark", self.E, self.E])

    def test_a_multiple_choice_question_takes_words_beside_its_picks_or_alone_in_its_something_else_row(self):
        """A real claude 2.1.358: Enter on the row opens its line, Enter ends it with the cursor still on the row, and one Down reaches Next."""
        keys = ptyrelay.claude_answer_keys([self.MANY], [{"pick": [0, 2], "other": " Kiwi,\n ripe "}])
        self.assertEqual(keys, [self.S, self.D, self.D, self.S, self.D, self.E, b"Kiwi, ripe", self.E, self.D, self.E, self.E])
        keys = ptyrelay.claude_answer_keys([self.MANY], [{"other": "Kiwi"}])
        self.assertEqual(keys, [self.D] * 3 + [self.E, b"Kiwi", self.E, self.D, self.E, self.E])

    def test_each_question_is_answered_in_turn_and_only_the_last_is_followed_by_the_submit_enter(self):
        keys = ptyrelay.claude_answer_keys([self.ONE, self.MANY], [{"pick": [1]}, {"pick": [0]}])
        self.assertEqual(keys, [self.D, self.E] + [self.S] + [self.D] * 4 + [self.E, self.E])

    def test_an_answer_that_does_not_fit_its_question_sends_no_key(self):
        bad = ([{"pick": [3]}], [{"pick": [-1]}], [{"pick": []}], [{"pick": [0, 1]}], [{"pick": [True]}], [{"pick": "0"}],
               [{"other": ""}], [{"other": "a\x1bb"}], [{"other": 5}], [{}], ["Red"], [{"pick": [0]}, {"pick": [0]}], [])
        for answers in bad:
            with self.subTest(answers=answers), self.assertRaises(ValueError):
                ptyrelay.claude_answer_keys([self.ONE], answers)
        for answers in ([{"pick": []}], [{"pick": [0, 0]}], [{"other": ""}], [{"pick": [3], "other": "x"}], [{"pick": [0], "other": "a\x1bb"}]):
            with self.subTest(answers=answers), self.assertRaises(ValueError):
                ptyrelay.claude_answer_keys([self.MANY], answers)
        with self.assertRaises(ValueError):
            ptyrelay.claude_answer_keys([self.ONE], [{"pick": [0], "other": "x"}])     # a pick-one question is a pick or words, not both
        with self.assertRaises(ValueError):
            ptyrelay.claude_answer_keys([], [])


class Answering(unittest.TestCase):
    def test_answer_writes_the_keys_in_order_and_is_refused_when_the_agent_is_gone(self):
        r = ptyrelay.Relay(agent="plain")       # not claude: the keys go in with no dialog drawn (`test_claude_keys_wait_for_the_dialog`)
        self.assertFalse(r.answer([b"x"]))
        out = Path(tempfile.mkdtemp(dir=os.environ.get("TMPDIR") or None)) / "heard"
        self.addCleanup(shutil.rmtree, out.parent, ignore_errors=True)
        r.start(["bash", "-c", "stty raw -echo; head -c 6 > '%s'; sleep 1" % out])
        self.addCleanup(r.close)
        with mock.patch.object(ptyrelay, "KEY_GAP", 0.01):
            self.assertTrue(r.answer([b"ab", b"\r", b"c", b" ", b"d"]))
        self.assertTrue(until(lambda: out.exists() and out.read_bytes() == b"ab\rc d", 5), out.exists() and out.read_bytes())
        r.close(wait=True)
        self.assertFalse(r.answer([b"x"]))

    def raw_child(self, n):
        """A relay whose child is in raw mode (a marker file says so) and writes the first `n` bytes it is typed to a file."""
        d = Path(tempfile.mkdtemp(dir=os.environ.get("TMPDIR") or None))
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        r = ptyrelay.Relay(agent="plain")
        r.start(["bash", "-c", "stty raw -echo; : > '%s/raw'; echo go; head -c %d > '%s/heard'; sleep 1" % (d, n, d)])
        self.addCleanup(r.close)
        self.assertTrue(until(lambda: (d / "raw").exists()))
        return r, d / "heard"

    FOOTER = "\x1b[1C↑/↓\x1b[1Cto\x1b[1Cnavigate\x1b[1C·\x1b[1C←/→\x1b[1Cto\x1b[1Cswitch\x1b[1C·\x1b[1Center\x1b[1Cto\x1b[1Cselect\x1b[1C·\x1b[1Cesc\x1b[1Cto\x1b[1Ccancel"

    def claude_child(self, shell):
        """A relay for "claude" whose child is in raw mode and then runs `shell`; the heard file has what it is typed."""
        d = Path(tempfile.mkdtemp(dir=os.environ.get("TMPDIR") or None))
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        r = ptyrelay.Relay(agent="claude")
        r.start(["bash", "-c", "stty raw -echo; : > '%s/raw'; %s; head -c 1 > '%s/heard'; sleep 1" % (d, shell, d)])
        self.addCleanup(r.close)
        self.assertTrue(until(lambda: (d / "raw").exists()))
        return r, d / "heard"

    def test_claude_keys_wait_for_the_dialog(self):
        """W250.15: a claude that has drawn no question dialog (resumed at a question: its prompt is empty) is pressed nothing."""
        r, heard = self.claude_child("echo '❯ ask me'; echo 'Interrupted · no answer saved for Claude'\"'\"'s questions'")
        time.sleep(0.5)
        self.assertFalse(r.dialog)
        self.assertFalse(r.answer([b"x"]))
        time.sleep(0.5)
        self.assertFalse(heard.exists() and heard.read_bytes(), "a key was pressed with no dialog on the screen")

    def test_claude_keys_go_in_once_its_dialog_footer_is_drawn_even_in_two_reads_with_cursor_moves_and_only_once(self):
        a, b = self.FOOTER[:60], self.FOOTER[60:]
        r, heard = self.claude_child("printf '%%s' '%s'; sleep 0.4; printf '%%s' '%s'" % (a, b))
        self.assertTrue(until(lambda: r.dialog, 5), r.tail)
        self.assertTrue(r.answer([b"x"]))
        self.assertTrue(until(lambda: heard.exists() and heard.read_bytes() == b"x", 5))
        self.assertFalse(r.dialog)                                    # the dialog is spent: a second answer waits for the next one
        self.assertTrue(until(lambda: not r.pressing, 5))
        self.assertFalse(r.answer([b"y"]))

    def test_a_permission_prompt_is_not_a_question_dialog(self):
        r, heard = self.claude_child("echo 'Do you want to proceed? 1. Yes 2. No   Esc to cancel · Tab to amend'")
        time.sleep(0.5)
        self.assertFalse(r.dialog)

    def test_a_second_answer_while_the_first_is_pressed_is_refused_and_writes_nothing(self):
        r, heard = self.raw_child(3)
        with mock.patch.object(ptyrelay, "KEY_GAP", 0.3):
            self.assertTrue(r.answer([b"a", b"b", b"c"]))
            self.assertFalse(r.answer([b"X", b"Y"]))                  # at once: the first has 0.6s to go
            self.assertTrue(until(lambda: not r.pressing, 5))
        self.assertTrue(until(lambda: heard.exists() and heard.read_bytes() == b"abc", 5), heard.exists() and heard.read_bytes())
        self.assertTrue(r.answer([b"z"]))                             # once the first is done, the next is taken

    def test_a_message_sent_while_an_answer_is_pressed_is_typed_after_its_last_key(self):
        r, heard = self.raw_child(20)
        self.assertTrue(until(r._ready, 5))                           # a message could be typed now: only the answer holds it back
        with mock.patch.object(ptyrelay, "KEY_GAP", 0.4):
            self.assertTrue(r.answer([b"a", b"b", b"c", b"d", b"e", b"f"]))
            self.assertTrue(r.send("M"))
        self.assertTrue(until(lambda: heard.exists() and len(heard.read_bytes()) >= 20, 15), heard.exists() and heard.read_bytes())
        self.assertEqual(heard.read_bytes(), b"abcdef\x1b[200~M\x1b[201~\r")


if __name__ == "__main__":
    unittest.main(verbosity=2)
