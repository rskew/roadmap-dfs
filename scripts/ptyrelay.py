#!/usr/bin/env python3
"""Interactive agents that keep running with nobody looking, and can be looked at.

A chat is an interactive agent on a pty this process holds the other end of. It runs in the
BACKGROUND: the web page types into it (`Relay.send`) and reads what it says from the agent's
own transcript. The terminal screen can ATTACH to it (`Relay.attach`), see and type into it as
if it had started it, and DETACH (ctrl-]) leaving it running. One `Relay` per chat; `ChatHost`
keeps them, so any number of chats can be going at once.
"""
import fcntl
import os
import pty
import queue
import re
import select
import signal
import struct
import sys
import termios
import threading
import time
import tty

import chatlog
import limit as dfs_limit

DETACH = b"\x1d"            # ctrl-]
QUIET = 1.0                 # seconds without output before a fresh agent is taken to be ready
READY_TIMEOUT = 25.0
READY_MARKED_TIMEOUT = 90.0 # the same for an agent whose prompt screen is known (READY): a loaded machine left kiro on "Launching..." for over 25s, and a message typed then was lost
FIRST_LAUNCH_WATCH = 120.0  # seconds after the start in which a first-launch question is still answered once a message has been typed
SUBMIT_WAIT = 2.0           # seconds a first message may draw nothing after its Enter before Enter is pressed again
RESUBMIT = ("claude",)      # the agents that get it; a real claude 2.1.301 did nothing on an Enter at an empty prompt, idle or mid-turn (test_claude_chat)
HANDOVER_TIMEOUT = 90.0     # after run.sh's opening line, for the agent's own first output: a real kiro-cli drew nothing for 12s to 25s (test_kiro_chat)
# A fresh agent is quiet for more than QUIET while it starts and while it asks its first-launch
# questions, so quiet alone types a message into the wrong place (found against the real TUIs):
# opencode is quiet for seconds before its prompt is drawn, and kiro draws its warning and question
# in stages, so the text of their prompt screens is waited for; kiro-cli with --trust-all-tools asks "Yes, I accept" with "No, exit" highlighted, where Enter
# exits it; codex asks to trust a folder it has not met, which swallows the message. Each is
# answered once, before the first message: the agent's own default or "accept", never "don't ask
# again", which writes the person's settings.
READY = {"opencode": "ctrl+p commands", "kiro": "ask a question or describe a task"}
FIRST_LAUNCH = {"codex": ("Trust and continue", (b"\r",)), "kiro": ("Yes, I accept", (b"\x1b[B", b"\r"))}   # the keys go one at a time
# A new codex, opencode or kiro chat runs its opening turn headless (run.sh) before it execs the
# interactive agent, saying so on either side. Nothing reads the terminal during that turn, which
# takes as long as the summary does, so a message waits for the line that opens the interactive
# session and for the agent to draw itself after it, however long that is. The line is printed
# before every chat's agent starts, opening turn or not, and `nix run` is silent for a second or
# more after it, clearing its progress line as it goes: a claude resumed through run.sh was typed to
# 1.2s after the start, before it had drawn anything, and kept the message unsubmitted in its input
# (scripts/probe_claude_start.py --runsh). So claude's first output is taken to be the bracketed
# paste mode it turns on when it starts, and a stand-in claude that never does is typed to after HANDOVER_TIMEOUT.
OPENING = b"running its opening turn first"
OPENED = b"opening an interactive"
# private modes the terminal is brought in step with. 2027 is grapheme-cluster width: opencode sets it at start-up, so
# the terminal has to measure an emoji or CJK cluster as the chat does, or its columns and wraps are off.
MODES = (1049, 1000, 1002, 1003, 1006, 1004, 2004, 2027)
_MODE = re.compile(rb"\x1b\[\?([0-9;]+)([hl])")
# claude at its usage limit answers "You've hit your session limit · resets 5:20pm (UTC)" and opens `/rate-limit-options`:
# "What do you want to do? 1. Stop and wait for limit to reset ...  Enter to confirm · Esc to cancel", and waits at that
# menu (seen in a real chat's log, W68). It is not a prompt: a message pasted into it is never submitted, so claude
# records nothing and the page's message hangs. Esc cancels the menu and leaves the prompt.
LIMIT_MENU = b"Stop and wait for limit to reset"
LIMIT_MENU_WAIT = 5.0       # seconds for the agent to draw its prompt after Esc
LIMIT_PROBE = 120.0         # seconds a message typed at a limit is watched, at most, for the agent answering it and going quiet
# claude draws the blank cells of a line as cursor moves, not as space bytes: the real chat logs, escapes removed, show its
# menu's lines as "2.Waithere,thencontinueautomaticallyat5:20pm" and its footer as "Usagelimitreached ·limitresets12:50pm".
# So its words are read as text with each cursor-forward move taken as a space (`_screen_text`) and, where a match must not
# depend on the gaps at all, with every space taken out (`_squash`).
_CURSOR_FORWARD = re.compile(r"\x1b\[\d*C")
_ESCAPE_CUT = 64            # an escape sequence longer than this is not held back for the next read


def _screen_text(raw, keep=1500):
    """`chatlog.screen_text` with a cursor-forward move read as the space it leaves."""
    text = raw.decode(errors="replace") if isinstance(raw, (bytes, bytearray)) else raw
    return chatlog.screen_text(_CURSOR_FORWARD.sub(" ", text), keep=keep)


def _squash(text):
    """`text` without any whitespace, lower case: words match whatever lies between them."""
    return re.sub(r"\s+", "", text).lower()


_LIMIT_MENU_SQUASHED = _squash(LIMIT_MENU.decode())
TAIL = 16384                # bytes of the agent's last output kept, for the log
STALL = float(os.environ.get("DFS_CHAT_STALL", 90))     # seconds quiet after a message before the log says so


def _winsize(fd):
    try:
        return fcntl.ioctl(fd, termios.TIOCGWINSZ, b"\0" * 8)
    except (OSError, ValueError):
        return struct.pack("HHHH", 40, 120, 0, 0)


def _terminal_size():
    """(rows, cols) of this process's own terminal, 40x120 when it has none or it reports 0."""
    try:
        rows, cols = struct.unpack("HHHH", _winsize(sys.__stdout__.fileno()))[:2]
    except (AttributeError, ValueError, OSError):
        rows = cols = 0
    return (rows, cols) if rows and cols else (40, 120)


def _try(fn, *a):
    try:
        return fn(*a)
    except (OSError, ValueError, termios.error):
        return None


# The keys that stop an answer in each agent's terminal, checked against the real TUIs (claude,
# codex and kiro stop on one Esc: a second would open codex's "edit previous message"; opencode
# arms on the first, shows "esc again to interrupt", and stops on the second).
INTERRUPT = {"opencode": (b"\x1b", b"\x1b")}
INTERRUPT_GAP = 0.3


# claude's own question dialog (the AskUserQuestion tool), as a real claude 2.1.357 drew and took it (a pty driven key by key, the
# screen read after each; scripts/test_claude_chat.py `QuestionDialogKeys` repeats it against a fake model):
#   - a tab per question, the cursor on its first row; the last tab is "Submit answers" / "Cancel", the cursor on "Submit answers".
#   - a pick-one question: Down moves one row, Enter picks the row and goes to the next tab. Its last row, "Type something else",
#     opens a text line on Enter: the words are typed there and Enter takes them and goes on.
#   - a multiple-choice question: Down moves, Space toggles a row, and Enter on a row toggles it too (it does not go on). After
#     the "Type something else" row comes one more row, "Next" ("Submit" when it is the only question), where Enter goes on. Enter on
#     "Type something else" opens its text line here too: the words are typed, Enter takes them, the row is ticked with them and the
#     cursor stays on it (a real 2.1.358, W250.15), so one Down reaches "Next". The words add to the ticked options.
# What claude draws with a question dialog, whichever tab it is on: the footer "↑/↓ to navigate · ... · esc to cancel" (a permission prompt's
# footer has no "navigate"; the typing line's has "ctrl+g to edit in vim", which only comes after keys that were pressed). Read from the
# squashed text of the output (`_squash`), as the usage-limit menu is. A chat resumed at a question that was never answered draws no dialog
# (a real 2.1.358 shows "Interrupted . no answer saved" and an empty prompt, W250.15), and the transcript still ends at the question.
DIALOG_DRAWN = re.compile(r"tonavigate.{0,80}?esctocancel")
_DIALOG_SEAM = 120


DOWN, ENTER, SPACE = b"\x1b[B", b"\r", b" "
KEY_GAP = 0.2               # seconds between the dialog's keys: kiro took a Down and an Enter in one write as an Enter


def claude_answer_keys(questions, answers):
    """The key presses (a list of bytes, one write each) that answer claude's question dialog `questions` (chat.py's
    [{text, multi, options: [{label}]}]) with `answers`, one per question: {"pick": [option numbers from 0]} (one number for a
    pick-one question), or {"other": "words"} (its "Type something else" row), which a multiple-choice question takes beside its
    picks ({"pick": [...], "other": "words"}; the picks may then be none). Ends with Enter on "Submit answers". ValueError for
    an answer that does not fit its question, so no key is sent for a half-checked form."""
    if not isinstance(questions, list) or not questions or not isinstance(answers, list) or len(answers) != len(questions):
        raise ValueError("one answer is needed for each question")
    keys = []
    for q, a in zip(questions, answers):
        n = len(q.get("options") or [])
        if not isinstance(a, dict) or n < 1:
            raise ValueError("an answer is a pick or an other")
        multi = bool(q.get("multi"))
        words = a.get("other")
        if "other" in a:
            if (not isinstance(words, str) or not " ".join(words.split()) or (not multi and "pick" in a)
                    or any(ord(c) < 32 or ord(c) == 127 for c in words.replace("\n", " ").replace("\t", " "))):
                raise ValueError("words are not empty and have no control characters, and answer a pick-one question alone")
            words = " ".join(words.split()).encode()
        if not multi and words is not None:
            keys += [DOWN] * n + [ENTER, words, ENTER]
            continue
        pick = a.get("pick", [] if words is not None else None)
        if (not isinstance(pick, list) or (not pick and words is None) or len(set(pick)) != len(pick)
                or (len(pick) > 1 and not multi) or any(type(i) is not int or not 0 <= i < n for i in pick)):
            raise ValueError("a pick is the number of each option chosen, one for a pick-one question and at least one for a multiple-choice one")
        if not multi:
            keys += [DOWN] * pick[0] + [ENTER]
            continue
        at = 0
        for i in sorted(pick):
            keys += [DOWN] * (i - at) + [SPACE]
            at = i
        if words is not None:
            keys += [DOWN] * (n - at) + [ENTER, words, ENTER]      # to "Type something else": its line takes the words and the cursor stays there
            at = n
        keys += [DOWN] * (n + 1 - at) + [ENTER]         # down to "Next" (one past "Type something else"), then Enter
    return keys + [ENTER]


class Relay:
    def __init__(self, log=None, agent="claude"):
        self.agent = agent
        self.log = log or (lambda text, detail="": None)    # the chat's record: chatlog.log, bound to a scope
        self.tail = bytearray()     # the last TAIL bytes the agent wrote
        self.typed_at = 0.0         # when the last message went in, until the quiet after it is logged
        self.typed_out = 0          # bytes of output at that moment
        self.total_out = 0
        self.why = ""               # who closed it
        self.fd = None
        self.pid = None
        self.rc = None
        self.lock = threading.Lock()
        self.attached = False
        self.closing = False
        self.started = self.first_out = self.last_out = 0.0
        self.handed = 0.0           # when run.sh said it was starting the interactive agent (after its opening turn, if it ran one)
        self.awaiting = False       # claude is being started by run.sh and has not yet turned on bracketed paste, which is its first output
        self.opening = False        # run.sh is running the chat's headless opening turn: no agent to type into yet
        self._seam = b""            # the end of the last read, for a marker that straddles two
        self.outbox = queue.Queue()
        self.dialog = False         # claude has drawn its question dialog since the process began or the last answer was pressed (`DIALOG_DRAWN`)
        self._dialog_seam = ""      # the end of the last read's squashed text, for a footer that straddles two reads
        self._dialog_carry = b""    # the start of an escape sequence cut by a read, held back
        self.pressing = False       # an answer's keys (`answer`) are being pressed: another answer is refused, a message waits
        self.typed = False          # a message has gone in: the agent's start-up is behind it
        self.answered = False       # its first-launch question has been answered
        self.unsent = 0             # messages queued or taken by the typist and not yet typed
        self.stops = 0              # interrupts so far: a message taken before one is not typed after it
        self.out_fd = None          # where the terminal is, while attached
        self.modes = set()          # the private modes (?1049 alt screen, mouse, paste ...) the agent has switched on
        self._mode_carry = b""
        self._erase_carry = b""                 # the start of an ESC[3J cut by a read, held back
        self.limit_menu = False     # claude is at its usage-limit menu, where a typed message is lost (LIMIT_MENU)
        self.limit_resets = ""      # what that menu's screen says about when the limit lifts ("resets 5:20pm (UTC)")
        self.limit_at = 0.0         # when the menu was last drawn: the chat is at its limit from then
        self.limit_reset_at = None  # the same as an instant, when its shape is known
        self._limit_seam = ""       # the end of the last read's squashed text, for the menu phrase that straddles two
        self._limit_carry = b""     # the start of an escape sequence cut by a read, held back

    # ── life ───────────────────────────────────────────────────────────────────────────
    @property
    def live(self):
        return self.fd is not None and not self.closing

    @property
    def active(self):
        """Output within the last couple of seconds: it is saying something (thinking, answering)."""
        return self.live and time.time() - self.last_out < 2.0

    def start(self, argv, env=None, cwd=None, size=None):
        """Run argv on a pty, in the background."""
        pid, master = pty.fork()
        if pid == 0:
            try:
                if cwd:
                    os.chdir(cwd)
                os.execvpe(argv[0], argv, env if env is not None else os.environ)
            except OSError as e:
                os.write(2, ("cannot run %s: %s\n" % (argv[0], e.strerror or e)).encode())
            os._exit(127)
        self.pid, self.fd, self.started = pid, master, time.time()
        self.log("start pid=%d cwd=%s argv=%s" % (pid, cwd or os.getcwd(), " ".join(
            a if len(a) <= 60 else a[:57] + "..." for a in argv)))
        rows, cols = size or _terminal_size()       # set after the fork: the child can read 0x0 until
        _try(fcntl.ioctl, master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))  # now, then gets a SIGWINCH
        threading.Thread(target=self._pump, daemon=True).start()
        threading.Thread(target=self._typist, daemon=True).start()
        threading.Thread(target=self._watch, daemon=True).start()
        return self

    def _follow_modes(self, data):
        """Keep `modes` as the agent last left them; a sequence can straddle two reads, so the
        end of the last one is scanned again (setting a mode twice is the same as once)."""
        buf = self._mode_carry + data
        for m in _MODE.finditer(buf):
            for n in m.group(1).split(b";"):
                if n.isdigit() and int(n) in MODES:
                    (self.modes.add if m.group(2) == b"h" else self.modes.discard)(int(n))
        self._mode_carry = buf[-32:]

    def _without_scrollback_erase(self, data):
        """What goes to the terminal: `data` without ESC[3J, which erases the terminal's scrollback. kiro
        sends it with every redraw and `attach` forces one, so the shell history above the roadmap would
        be gone after `c`. ESC[2J (clear the screen) stays. A sequence cut between two reads is held back
        until the next, so a prefix of it at the end of `data` is not written yet."""
        buf = self._erase_carry + data
        buf = buf.replace(b"\x1b[3J", b"")
        self._erase_carry = b""
        for n in (3, 2, 1):                     # ESC [ 3 J cut after 3, 2 or 1 bytes
            if buf.endswith(b"\x1b[3J"[:n]):
                self._erase_carry, buf = buf[-n:], buf[:-n]
                break
        return buf

    def _mode_bytes(self, on):
        """Switch the terminal to the modes the agent has on (`on`), or back off."""
        return b"".join(b"\x1b[?%d%s" % (n, b"h" if on else b"l") for n in MODES if n in self.modes)

    def _pump(self):
        master = self.fd
        while True:
            try:
                data = os.read(master, 65536)
            except OSError:
                break
            if not data:
                break
            now = time.time()
            self.first_out = self.first_out or now
            self.last_out = now
            self.total_out += len(data)
            self.tail += data
            del self.tail[:-TAIL]
            self._follow_modes(data)
            self._follow_opening(data)
            self._follow_limit(data)
            self._follow_dialog(data)
            if self.attached and self.out_fd is not None:
                _try(os.write, self.out_fd, self._without_scrollback_erase(data))
        with self.lock:
            self.fd = None
        _try(os.close, master)
        try:
            _, status = os.waitpid(self.pid, 0)
            self.rc = os.waitstatus_to_exitcode(status)
        except ChildProcessError:
            self.rc = 0
        how = "signal %d" % -self.rc if self.rc < 0 else "rc=%d" % self.rc
        self.log("exit %s after %ds, %s%s" % (
            how, time.time() - self.started,
            "%ds since its last output" % (time.time() - self.last_out) if self.last_out else "no output",
            " (closed)" if self.why == "closed" else " (closed: %s)" % self.why if self.why else " (nobody closed it)"),
            chatlog.screen_text(self.tail))

    def failure(self):
        """Why the chat ended on its own with its job undone: the reason run.sh printed (`dfs_run:
        the opening turn failed: ...`) when it exited with an error, or that a message was never
        typed. None while it runs, when somebody closed it, or when it simply ended."""
        if self.live or self.closing or self.why or self.rc is None:
            return None
        if self.rc != 0:
            said = [m for m in re.findall(r"^dfs_run: (.+)$", chatlog.screen_text(self.tail, keep=TAIL), re.M)
                    if OPENING.decode() not in m and OPENED.decode() not in m]
            if said:
                return said[-1].strip()
        if self.unsent:
            return "the chat ended (%s) before its message was typed" % (
                "signal %d" % -self.rc if self.rc < 0 else "rc=%d" % self.rc)
        return None

    def _follow_opening(self, data):
        """Note when run.sh starts its headless opening turn and when it says it is starting the
        interactive agent (it does, for every chat). That agent has not drawn anything yet, so what run.sh printed does not
        count as it being up: `first_out` waits for the agent's own first output."""
        seen = self._seam + data
        self._seam = seen[-len(OPENING):]
        if OPENING in seen:
            self.opening = True
        at = seen.rfind(OPENED)
        if at >= 0 and (self.opening or not self.handed):
            self.opening = False
            self.handed = time.time()
            self.awaiting = self.agent == "claude"
            if b"\x1b" not in seen[at:]:
                self.first_out = 0.0
        if self.awaiting:               # `nix run` clears its progress line (escape codes) while claude loads
            if 2004 in self.modes:
                self.awaiting = False
            else:
                self.first_out = 0.0

    @property
    def limit(self):
        """The usage limit this chat's agent is at, as `Chats.backend` keeps it ({limit, resets, reset_at, at}), or None:
        not at one, or past the time it lifts (when that was known)."""
        if not self.live or not self.limit_at:
            return None
        if self.limit_reset_at is not None and self.limit_reset_at <= time.time():
            return None
        return dict(limit=True, resets=self.limit_resets, reset_at=self.limit_reset_at, at=self.limit_at)

    def _follow_limit(self, data):
        """Note that claude has drawn its usage-limit menu, and what the screen says about when the limit lifts.
        The phrase is looked for with the whitespace taken out (see `_squash`), in the text of what was drawn: its
        words may have cursor moves between them. An escape sequence a read cuts is held back for the next."""
        if self.agent != "claude":
            return
        raw = self._limit_carry + data
        self._limit_carry = b""
        cut = raw.rfind(b"\x1b")
        if cut >= 0 and len(raw) - cut < _ESCAPE_CUT and not chatlog.ANSI.match(raw[cut:].decode(errors="replace")):
            raw, self._limit_carry = raw[:cut], raw[cut:]
        seen = self._limit_seam + _squash(_screen_text(raw, keep=len(raw)))
        self._limit_seam = seen[-(len(_LIMIT_MENU_SQUASHED) - 1):]   # one short of the phrase: a read ending exactly at it is not found again in the next
        if _LIMIT_MENU_SQUASHED in seen:
            resets = self._last_resets()
            now = time.time()
            with self.lock:         # as _leave_limit_menu reads and clears limit_menu: a redraw is not lost between its Esc and its clear
                self.limit_menu = True
                self.limit_at = now
                self.limit_resets = resets
                self.limit_reset_at = dfs_limit.reset_at(resets, now)

    def _follow_dialog(self, data):
        """Note that claude has drawn a question dialog (`DIALOG_DRAWN`); `answer` presses keys only after that. As `_follow_limit` does."""
        if self.agent != "claude":
            return
        raw = self._dialog_carry + data
        self._dialog_carry = b""
        cut = raw.rfind(b"\x1b")
        if cut >= 0 and len(raw) - cut < _ESCAPE_CUT and not chatlog.ANSI.match(raw[cut:].decode(errors="replace")):
            raw, self._dialog_carry = raw[:cut], raw[cut:]
        seen = self._dialog_seam + _squash(_screen_text(raw, keep=len(raw)))
        self._dialog_seam = seen[-_DIALOG_SEAM:]
        if DIALOG_DRAWN.search(seen):
            with self.lock:
                self.dialog = True

    def _last_resets(self):
        """The last "resets ..." on the screen: the one nearest the menu is the one that is current."""
        found = list(dfs_limit.RESETS_RE.finditer(_screen_text(self.tail, keep=TAIL)))
        return found[-1].group(0) if found else ""

    def _probe_limit(self, at, entered, text=""):
        """A message was entered while the chat was at a usage limit (`at`, when it was noted). If claude then says
        it is still at it (the menu drawn again, or "hit your ... limit" and its like) the limit stands. If it answers
        and goes quiet (QUIET seconds) without saying so, the limit has lifted, or its reset time was one `reset_at`
        cannot read: drop it, so the page stops saying so. Still answering after LIMIT_PROBE seconds is not
        taken as lifted. `entered` is `total_out` when the message was entered; `text` is the message, which claude
        draws back (its echo is not claude's answer, whatever words the message holds, nor where it wraps)."""
        echo = _squash(text)
        end = time.time() + LIMIT_PROBE
        while self.live and time.time() < end:
            if self.limit_at != at:
                return                      # the menu was drawn again
            new = self.total_out - entered
            if new > 0 and self._says_limit(bytes(self.tail)[-new:], echo):
                return
            if new > 0 and time.time() - self.last_out >= QUIET:
                with self.lock:
                    if self.live and self.limit_at == at:
                        self.limit_at, self.limit_resets, self.limit_reset_at = 0.0, "", None
                        self.log("the agent answered a message with no sign of its usage limit: the limit is taken as lifted")
                return
            time.sleep(0.2)

    @staticmethod
    def _says_limit(raw, echo=""):
        """Whether what was drawn (`raw`) says the agent is at a usage limit, in the words `limit.LIMIT_RE` knows,
        whatever lies between them. `echo` (squashed) is the message typed, which is not the agent's words."""
        drawn = _squash(_screen_text(raw, keep=TAIL))
        if echo:
            drawn = drawn.replace(echo, "")
        return bool(dfs_limit.LIMIT_SQUASHED_RE.search(drawn))

    def _leave_limit_menu(self):
        """Press Esc at the usage-limit menu and wait for the prompt to be drawn, so the message about to be typed is
        submitted (claude then answers that the limit is hit, and records both) and not lost in the menu."""
        with self.lock:
            if self.fd is None or not self.limit_menu:
                return
            self.limit_menu = False
            _try(os.write, self.fd, b"\x1b")
        self.log("the agent is at its usage limit menu: Esc pressed before the message is typed")
        end = time.time() + LIMIT_MENU_WAIT
        time.sleep(0.3)
        while self.live and time.time() < end and time.time() - self.last_out < QUIET:
            time.sleep(0.1)

    def _watch(self):
        """Say so in the log when a message has gone in and the agent then says nothing for STALL
        seconds: finished, or stuck at a dialog, or hung, which the last screen tells apart."""
        while self.live:
            time.sleep(0.5)
            if self.typed_at and STALL > 0 and time.time() - max(self.typed_at, self.last_out) > STALL:
                self.log("quiet for %ds after a message; %d bytes of output since it was typed" % (
                    time.time() - max(self.typed_at, self.last_out), self.total_out - self.typed_out),
                    chatlog.screen_text(self.tail))
                self.typed_at = 0.0

    def close(self, wait=False, why=""):
        """End it as ctrl-c ends a claude in a terminal: ask it to stop with SIGTERM, which has it
        stop what it started, and make sure with SIGKILL after a grace. `wait` blocks until it is
        gone, for a process that is about to exit (a daemon thread would not outlive it)."""
        pid = self.pid
        if not self.live:
            return
        self.closing = True
        self.why = why or "closed"
        self.log("close (%s): SIGTERM" % self.why)
        _try(os.kill, pid, signal.SIGTERM)

        def reap():
            end = time.time() + 2
            while self.fd is not None and time.time() < end:
                time.sleep(0.05)
            if self.fd is not None:
                self.log("close (%s): still running after 2s, SIGKILL" % self.why)
                _try(os.kill, pid, signal.SIGKILL)
        if wait:
            reap()
            end = time.time() + 2       # SIGKILL is delivered, not instant
            while self.fd is not None and time.time() < end:
                time.sleep(0.05)
        else:
            threading.Thread(target=reap, daemon=True).start()

    def resize(self, size=None):
        """Tell the agent its terminal is now `size` (rows, cols), by default this process's own,
        so that what it wraps in the background is wrapped for the width it will be looked at."""
        rows, cols = size or _terminal_size()
        with self.lock:             # the SIGWINCH redraw below refreshes `last_out`, so a screen resize counts as activity
            if self.fd is None or self.attached:        # attached, `attach` follows the terminal itself
                return
            _try(fcntl.ioctl, self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        _try(os.kill, self.pid, signal.SIGWINCH)

    # ── typing into it ─────────────────────────────────────────────────────────────────
    def send(self, text):
        """Queue `text` to be typed into the agent, as a paste and then enter. It waits for a
        fresh agent to be ready, and does not block the caller. False if it is not running."""
        with self.lock:             # agrees with `ChatHost.reap_idle`'s close, which holds it
            if not self.live:
                self.log("message of %d characters refused: the agent is not running" % len(text))
                return False
            self.outbox.put(text)
            self.unsent += 1
            self.log("message of %d characters queued (%d waiting)" % (len(text), self.outbox.qsize()))
            return True

    def answer(self, keys):
        """Write `keys` (`claude_answer_keys`) to the agent one at a time, `KEY_GAP` apart, on a thread of their own, so the
        caller does not wait. One answer is pressed at a time: while one is running another is refused (two would be
        interleaved into the dialog), and a message from `send` is typed after its last key. False if it is not running, an
        answer is still being pressed, or (claude) no question dialog has been drawn since it began or the last answer: the
        keys would go into its prompt, where words are sent as a message."""
        with self.lock:
            if not self.live:
                self.log("answer of %d keys refused: the agent is not running" % len(keys))
                return False
            if self.pressing:
                self.log("answer of %d keys refused: the keys of an earlier answer are still being pressed" % len(keys))
                return False
            if self.agent == "claude" and not self.dialog:
                self.log("answer of %d keys refused: claude has drawn no question dialog (a chat resumed at a question shows none), and its keys would go into its prompt" % len(keys))
                return False
            self.dialog = False
            self.pressing = True
        self.log("answer of %d keys sent to the question dialog" % len(keys))

        def press():
            try:
                for i, key in enumerate(keys):
                    if i:
                        time.sleep(KEY_GAP)
                    with self.lock:
                        if self.fd is None:
                            return
                        _try(os.write, self.fd, key)
            finally:
                with self.lock:
                    self.pressing = False
        threading.Thread(target=press, daemon=True).start()
        return True

    def interrupt(self):
        """Stop what the agent is answering, as pressing Esc in its terminal does: messages still
        waiting to be typed are dropped, then the agent's interrupt keys (ESC; twice for opencode) are written to it. Returns how many messages were
        dropped untyped, or None if it is not running."""
        with self.lock:
            if not self.live:
                return None
            dropped = self.unsent
            self.unsent = 0
            while True:
                try:
                    self.outbox.get_nowait()
                except queue.Empty:
                    break
            self.typed_at = 0.0
            self.stops += 1
            keys = INTERRUPT.get(self.agent, (b"\x1b",))
            for i, key in enumerate(keys):
                if i:
                    time.sleep(INTERRUPT_GAP)
                _try(os.write, self.fd, key)
        self.log("interrupt: %s sent%s" % ("ESC" if len(keys) == 1 else "ESC x%d" % len(keys), ", %d unsent message(s) dropped" % dropped if dropped else ""))
        return dropped

    def _ready(self):
        """Whether the agent is at its prompt: it has settled, and shows what its prompt screen does
        (READY), after any first-launch question has been answered (FIRST_LAUNCH). Only until the
        first message is typed: after that quiet is all there is to go on."""
        if self.opening or not self.first_out or time.time() - self.last_out < QUIET:
            return False
        if self.typed:
            return True
        if self._answer_first_launch():
            return False
        return self.agent not in READY or READY[self.agent] in chatlog.screen_text(self.tail, keep=TAIL)

    def _answer_first_launch(self):
        """Answer the agent's first-launch question if it is on the screen. True if it was."""
        screen = chatlog.screen_text(self.tail, keep=TAIL)
        asked = FIRST_LAUNCH.get(self.agent)
        if not asked or asked[0] not in screen or self.answered:
            return False
        self.answered = True
        self.log("first-launch question answered", screen[-400:])
        for i, key in enumerate(asked[1]):
            if i:
                time.sleep(INTERRUPT_GAP)       # kiro takes Down and Enter in one write as Enter
            _try(os.write, self.fd, key)
        self.last_out = time.time()         # wait for what the answer makes it draw
        return True

    def _typist(self):
        while self.live:
            try:
                text = self.outbox.get(timeout=0.5)
            except queue.Empty:
                # a message typed once the agent had been quiet for QUIET, before its question was drawn (a starved
                # codex draws it seconds after its splash), waits behind that question
                if (self.typed and not self.answered and self.agent in FIRST_LAUNCH and self.fd is not None
                        and time.time() - self.started < FIRST_LAUNCH_WATCH and time.time() - self.last_out >= QUIET):
                    self._answer_first_launch()
                continue
            waited, stops = time.time(), self.stops
            first = not self.typed
            limit = READY_MARKED_TIMEOUT if self.agent in READY else READY_TIMEOUT
            end = waited + limit      # not before the agent has drawn itself and settled
            while self.live and time.time() < end and not self._ready():
                if self.opening:
                    end = time.time() + limit       # the opening turn is not the agent being slow
                elif self.handed and not self.first_out:
                    end = max(end, self.handed + HANDOVER_TIMEOUT)      # nor is the agent's own slow start
                time.sleep(0.1)
            with self.lock:
                at_menu, at_limit = self.limit_menu, self.limit_at   # at_limit is 0.0 when the chat is not known to be at a limit
            if at_menu:
                self._leave_limit_menu()
            dropped = False
            while True:         # an answer's keys (`answer`) are not broken by a message: it waits until the last key is pressed
                with self.lock:
                    fd = self.fd
                    if fd is None:
                        self.log("message of %d characters dropped: the agent ended before it was typed" % len(text))
                        return
                    if self.stops != stops:
                        self.log("message of %d characters dropped: interrupted before it was typed" % len(text))
                        dropped = True
                        break
                    if not self.pressing:
                        _try(os.write, fd, b"\x1b[200~" + text.encode() + b"\x1b[201~")
                        self.typed_at, self.typed_out = time.time(), self.total_out
                        self.typed = True
                        self.unsent = max(0, self.unsent - 1)
                        break
                time.sleep(0.05)
            if dropped:
                continue
            self.log("typed %d characters after %.1fs wait (%s)" % (
                len(text), time.time() - waited, "settled" if time.time() - waited < limit
                else "the agent had not settled in %ds, typed anyway" % limit))
            time.sleep(0.15)
            with self.lock:
                if self.fd is None:
                    continue
                _try(os.write, self.fd, b"\r")
                entered = self.total_out
            if at_limit:
                threading.Thread(target=self._probe_limit, args=(at_limit, entered, text), daemon=True).start()
            if first and self.agent in RESUBMIT:
                self._resubmit(entered, stops)

    def _resubmit(self, entered, stops):
        """A claude chat's first message was once typed 1.3s after the start (the log at 2026-10-19T00:17:26) and
        stayed in claude's input, its Enter not acted on; the others, typed later, were submitted. That could not
        be repeated against a real claude 2.1.301: it took the paste and Enter at every delay from 0.5s to 8s,
        resumed or not, and when both came in one write, so the cause is not known. A submitted message makes
        claude draw at once, so if it writes nothing for SUBMIT_WAIT after the Enter, Enter is pressed again; an
        Enter at an empty prompt did nothing, idle or while claude was answering (test_claude_chat)."""
        end = time.time() + SUBMIT_WAIT
        while self.live and time.time() < end:
            if self.total_out != entered or self.stops != stops:
                return
            time.sleep(0.1)
        with self.lock:
            if self.fd is not None and self.total_out == entered and self.stops == stops:
                _try(os.write, self.fd, b"\r")
                self.log("no response %ds after the Enter: pressed Enter again" % SUBMIT_WAIT)

    # ── looking at it ──────────────────────────────────────────────────────────────────
    def attach(self, idle=None, every=0.3):
        """Wire the real terminal to it until it ends or ctrl-] is pressed. Returns True if it
        was detached (still running), False if it ended. `idle()` runs about every `every` seconds
        meanwhile, typing or not, on this thread: the screen's poll, which a chat would block.
        The terminal is put in the modes the chat has set (alt screen, mouse, bracketed paste, focus, grapheme-cluster width)
        and back to the roadmap's own when this returns, so after a detach the screen is as it was."""
        if not self.live:                       # it ended before anyone looked: `fit` has no pty to size
            return False
        stdin, stdout = sys.stdin.fileno(), sys.stdout.fileno()
        saved = _try(termios.tcgetattr, stdin)
        if saved is not None:
            _try(tty.setraw, stdin)

        def fit(redraw=False):
            fd = self.fd                        # `_pump` sets it to None when the agent ends, even mid-attach
            # `_pump` may also close it between this read and the ioctls below: `_try` hides the error, and
            # only a descriptor number reused in that instant could be hit, which nothing here opens
            if fd is None:
                return
            rows, cols, x, y = struct.unpack("HHHH", _winsize(stdout))
            # a size change is what makes it draw itself again; at an unchanged size it draws nothing,
            # so only then the narrower size first, which paints a whole frame one column short
            if redraw and cols > 1 and struct.unpack("HHHH", _winsize(fd))[:2] == (rows, cols):
                _try(fcntl.ioctl, fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols - 1, x, y))
                time.sleep(0.05)
            # the terminal may have been resized meanwhile (herdr narrows its pane by the scrollbar as the
            # screen leaves curses), and the SIGWINCH handler's fit ran inside the sleep: set what the
            # terminal is now, until it stays, so that a stale size read before does not overwrite it
            while True:
                want = _winsize(stdout)
                _try(fcntl.ioctl, fd, termios.TIOCSWINSZ, want)
                if _winsize(stdout) == want:
                    break
            _try(os.kill, self.pid, signal.SIGWINCH)

        try:
            old = signal.signal(signal.SIGWINCH, lambda *a: fit())
        except ValueError:                      # not the main thread: only a test is
            old = None
        _try(os.write, stdout, self._mode_bytes(True))      # what it switched on while nobody looked
        self.out_fd = stdout
        self._erase_carry = b""
        self.attached = True
        fit(redraw=True)
        detached = False
        polled = time.time()
        try:
            while self.live:
                if idle is not None and time.time() - polled >= every:
                    polled = time.time()
                    idle()
                try:
                    ready, _, _ = select.select([stdin], [], [], every)
                except InterruptedError:
                    continue
                except OSError:
                    break
                if not ready:
                    continue
                data = os.read(stdin, 65536)
                if not data:
                    break
                if DETACH in data:
                    data = data.split(DETACH)[0]
                    detached = True
                if data:
                    with self.lock:
                        if self.fd is not None:
                            _try(os.write, self.fd, data)
                if detached:
                    break
        finally:
            self.attached = False
            self.out_fd = None
            _try(os.write, stdout, self._mode_bytes(False))     # and give the terminal back as the roadmap had it
            if old is not None:
                signal.signal(signal.SIGWINCH, old)
            if saved is not None:
                termios.tcsetattr(stdin, termios.TCSADRAIN, saved)
        return detached or self.live


class ChatHost:
    """The chats that are running, by scope: a task's id, or `project`."""

    def __init__(self, log=chatlog.log):
        self.lock = threading.Lock()
        self.relays = {}
        self.log = log              # log(scope, text, detail): where each chat's record goes

    def get(self, scope):
        with self.lock:
            r = self.relays.get(scope)
        return r if r is not None and r.live else None

    def ensure(self, scope, make, agent="claude"):
        """The running chat for `scope`, started by `make()` -> (argv, env, cwd) if there is none.
        `agent` is the one it runs, which says how it is interrupted."""
        with self.lock:
            r = self.relays.get(scope)
            if r is None or not r.live:
                argv, env, cwd = make()
                r = self.relays[scope] = Relay(lambda t, d="": self.log(scope, t, d), agent).start(argv, env=env, cwd=cwd)
            return r

    def failure(self, scope):
        """Why the chat for `scope` ended by itself (`Relay.failure`), once: asking forgets it."""
        with self.lock:
            r = self.relays.get(scope)
            why = r.failure() if r is not None else None
            if why:
                del self.relays[scope]
            return why

    def close(self, scope, wait=False, why="closed"):
        with self.lock:
            r = self.relays.pop(scope, None)
        if r is not None:
            r.close(wait, why)

    def close_all(self):
        """End every chat and wait: this is the screen's exit, which would take the SIGKILL
        backstop with it."""
        with self.lock:
            relays, self.relays = list(self.relays.values()), {}
        threads = [threading.Thread(target=r.close, args=(True, "the screen ended")) for r in relays]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    def reap_idle(self, limit, now=None):
        """Close the chats nobody has used for `limit` seconds and forget the ones that ended:
        no output from the agent, nothing waiting to be typed, and no terminal attached. Their
        conversation is in the agent's own transcript, so the next message starts the chat again
        where it was. Returns the scopes closed."""
        now = now or time.time()
        closed = []
        with self.lock:
            for s, r in list(self.relays.items()):
                if not r.live:
                    del self.relays[s]
                    continue
                with r.lock:        # a message queued or a terminal attached meanwhile keeps it
                    if not r.attached and r.outbox.empty() and now - max(r.started, r.last_out) > limit:
                        del self.relays[s]
                        r.close(why="idle %ds, limit %ds" % (now - max(r.started, r.last_out), limit))
                        closed.append(s)
        return closed

    def resize(self, size=None):
        """Resize every running chat that nobody is attached to (see `Relay.resize`)."""
        with self.lock:
            relays = list(self.relays.values())
        for r in relays:
            r.resize(size)

    def live_scopes(self):
        with self.lock:
            return [s for s, r in self.relays.items() if r.live]
