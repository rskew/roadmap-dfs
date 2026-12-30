#!/usr/bin/env python3
"""The depth-first work: ONE engine, for the terminal screen and for the web page alone.

A chain ends and something has to decide what happens next; `work_decide` is that decision
as a function, and `WorkMixin` is the bookkeeping around it: the budget, the usage-limit
hold, the pin, which chain is the work's own, raising on a suspect item. The screen
(`tui.UI`) mixes it in and steps it from its own poll; `HeadlessWork`, below, is the same
engine behind a lock and a thread, for `web.py` run without a screen. Neither repeats a
decision: they differ only in the world they hand it (the `world` methods below), which is
what lets one set of tests stand over both.

The world an engine needs, as methods of `self`:
    refresh_chains()   re-read `self.chains` (the run directories on the box)
    live(mode="work")  the live chains of that mode
    reload()           re-read `self.data` (the trees) and so `self.items`
    start_chain(item, cap) -> run directory | None
    event(kind, text) -> text      record what the work did
    notify(text)                   say so to somebody not looking
    msg                            a line for a person, where there is one
"""
import calendar
import collections
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import github as dfs_github  # noqa: E402
import limit as dfs_limit    # noqa: E402
import paths as dfs_paths    # noqa: E402
import runs as dfs_runs      # noqa: E402
import state as dfs_state    # noqa: E402
import tree as dfs_tree      # noqa: E402

RUNNER = dfs_paths.rel(dfs_paths.SCRIPTS / "run.sh")
AGENTS = ("claude", "codex", "kiro", "opencode")
TICK = 2.0           # seconds between a headless work's steps
MAX_PARALLEL = 16    # chains at once, as far as a page may ask
EVENTS_KEEP = 400    # activity lines held (the screen reads them back from the file)


def agent_file():
    """Where the last `x` choice is kept, so the next screen launches the same agent:
    beside `activity.log`, gitignored, and outside what the file watch reads."""
    return os.path.join(dfs_runs.run_root(), "agent")


def read_agent(path):
    """The agent `path` names, or claude when it names none (or nothing we know)."""
    try:
        with open(path, errors="replace") as fh:
            name = fh.read().strip()
    except OSError:
        return "claude"
    return name if name in AGENTS else "claude"


MODEL_ROLES = ("plan", "implement")      # the two things run.sh gives a claude session a model for
# The instance's defaults also hold the model chats run on unless a chat chose its own. It belongs to the
# instance alone: a task has no chat model, and run.sh's work sessions are told nothing of it.
CHAT_ROLE = "chat"
INSTANCE_ROLES = MODEL_ROLES + (CHAT_ROLE,)
# The instance sets the defaults (the top level of the models file); a task may choose its own (its "tasks" record).
MODEL_ENV = {"plan": "PLAN_MODEL", "implement": "IMPLEMENT_MODEL"}
MODEL_DEFAULTS = {"plan": "opus", "implement": "sonnet"}   # what run.sh runs a claude session on when none is chosen
# The agents run.sh can tell a model, and the models the work offers for each. A model is chosen for an
# agent, because their names differ: claude takes aliases, kiro its own ids (`kiro-cli chat --list-models`).
# "" is run.sh's own choice (opus / sonnet for claude, the agent's config for kiro); "default" is claude's
# own default. A name already kept that is not listed stays in the list, so no choice is lost.
MODEL_AGENTS = ("claude", "kiro")
MODEL_CHOICES = {
    "claude": ["opus", "sonnet", "haiku", "fable", "opusplan", "opus[1m]", "sonnet[1m]", "default"],
    "kiro": ["auto", "claude-opus-5.5", "claude-sonnet-5.5", "claude-haiku-5.5"],
}
# kiro's own list is read from `kiro-cli chat --list-models`; MODEL_CHOICES["kiro"] is what shows until it answers
# and when it cannot (no kiro-cli here, a failure, a slow start). Claude has no such command.
KIRO_MODELS_TTL = 600           # seconds a list read from kiro-cli is kept
KIRO_MODELS_TIMEOUT = 30        # seconds the read may take
_kiro_models = {"ids": [], "at": 0.0, "busy": False}
_kiro_models_lock = threading.Lock()
TASK_NAME = re.compile(r"[A-Za-z]+\d+\Z")          # a task id, as a key of the models file
MODEL_NAME = re.compile(r"[A-Za-z0-9._:\[\]][A-Za-z0-9._:\[\]-]*\Z")   # never a flag: no leading "-"


def fetch_kiro_models():
    """The model ids `kiro-cli chat --list-models` prints, in its order; [] when it cannot say.
    Launched as run.sh launches it (`KIRO_CMD`, else `kiro-cli` on PATH)."""
    cmd = shlex.split(os.environ.get("KIRO_CMD") or "kiro-cli")
    try:
        out = subprocess.run(cmd + ["chat", "--list-models", "--format", "json"], capture_output=True,
                             text=True, timeout=KIRO_MODELS_TIMEOUT, stdin=subprocess.DEVNULL).stdout
        rows = json.loads(out).get("models", [])
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        return []
    ids = [m.get("model_id") for m in rows if isinstance(m, dict)]
    return [i for i in ids if isinstance(i, str) and MODEL_NAME.match(i)]


def _refresh_kiro_models():
    ids = fetch_kiro_models()
    with _kiro_models_lock:
        if ids:
            _kiro_models["ids"] = ids
        _kiro_models["at"] = time.time()     # a failure is tried again after the same wait
        _kiro_models["busy"] = False


def kiro_models():
    """Kiro's models for the page: the last list read from kiro-cli, else `MODEL_CHOICES["kiro"]`.
    Never waits: a list that is missing or older than `KIRO_MODELS_TTL` is read in a thread,
    and the next snapshot has it."""
    with _kiro_models_lock:
        if not _kiro_models["busy"] and time.time() - _kiro_models["at"] > KIRO_MODELS_TTL:
            _kiro_models["busy"] = True
            threading.Thread(target=_refresh_kiro_models, daemon=True).start()
        return list(_kiro_models["ids"] or MODEL_CHOICES["kiro"])


def models_file():
    """Where the models chosen for the work are kept, beside `agent_file`."""
    return os.path.join(dfs_runs.run_root(), "models")


def _models_of(data, agent, roles=INSTANCE_ROLES):
    """The names `data` (a models record) holds for `agent`, one per role in `roles`: claude's at its top
    level, kiro's under "kiro". A role not chosen, or a name it should not hold, is ""."""
    out = {r: "" for r in roles}
    if agent not in MODEL_AGENTS:
        return out
    if agent != "claude" and isinstance(data, dict):
        data = data.get(agent)
    if isinstance(data, dict):
        for r in roles:
            v = data.get(r)
            if isinstance(v, str) and (v == "default" or MODEL_NAME.match(v)):
                out[r] = v
    return out


def _models_data(path=None):
    """The whole models file as a dict; {} when it is missing, unreadable or not an object."""
    try:
        with open(path or models_file(), errors="replace") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def task_models(item, path=None, agent="claude"):
    """The models chosen for `item` alone, per role, for `agent`: "" for a role the task has not
    chosen. They are kept in the file's "tasks" key, in the same shape as its top level."""
    tasks = _models_data(path).get("tasks")
    return _models_of(tasks.get(item) if isinstance(tasks, dict) else None, agent, MODEL_ROLES)


def read_models(path=None, agent="claude", item=None):
    """The chosen model per role for `agent`: {"plan": name, "implement": name}, "" for a role
    not chosen (run.sh then uses its own default). The file holds claude's choice at its top
    level and kiro's under "kiro"; an agent run.sh tells no model reads as nothing chosen.
    The top level is the instance's default. With `item`, a role the task has chosen for
    itself (the file's "tasks" key) takes that choice instead.
    A missing or unreadable file, or a name it should not hold, reads as nothing chosen."""
    out = _models_of(_models_data(path), agent)
    if item:
        for r, v in task_models(item, path, agent).items():
            if v:
                out[r] = v
    return out


# ── the work ──────────────────────────────────────────────────────────────────
#
# A chain ends; something has to decide what happens next. That decision is a
# FUNCTION OF THREE FACTS and nothing else, so it lives out here where it can be
# read and tested without a terminal: what the chain recorded about why it stopped
# (`run.sh` writes it, `runs.py` gives it meaning), whether §3 actually
# grew while it ran, and what a depth-first work would take now (`dfs_state`).
#
# ⚠️ ONLY `limit` MEANS "WAIT AND TRY THE SAME THING AGAIN". Every other unhappy
# ending — a crash, a session that appended nothing — means something about the
# machinery is wrong (a blown context ceiling is `WORK_OVERRUN`: it is tried again), and
# an autonomous spender that treats those as "probably temporary" is one that burns a
# subscription overnight on a loop. A usage limit and a crash are both `rc 1`, which is
# exactly why the reason is recorded rather than inferred.
#
# ⚠️ A SUSPECT ITEM IS A RAISE, NOT A STOP. A chain that moved nothing in its tree,
# or a session the runner found `idle`, says something about THAT item, and the
# author's instrument for "look at this item" is a raise: it blocks the item, and
# `next_item` then takes the next branch. Stopping the whole work instead held every
# other branch hostage to one item, overnight, for a check that can be wrong (see
# `dfs_state.content`). It is still bounded: each raise blocks one item for good, so
# a broken machine raises once per item and ends at "every branch is blocked".
WORK_CONTINUE = {"blocked", "done", "cap"}
# Endings that say something about THE ITEM, so the author hears about it on the item
# and the work takes the next branch.
WORK_RAISE = {
    "idle": "a session on it changed nothing in the repo",
    "brief": "a session could not be briefed",
}
# Endings that STOP the work, because the next item would fare no better or because
# they are significant enough that a person should look before more is spent.
# ⚠ `brief` is NOT here: a session that cannot be briefed says something about ITS item (a
# task file missing from the worktree, a rebase stopped in it), and the same cause meets
# every retry, so it is a raise on that item (`WORK_RAISE`) and the work takes the next
# one. It stopped the whole work until W265, for a rebase that the item's own fix-up node
# could never run (no session could be briefed to run it).
# ⚠️ `overturns` stays here. `overbudget` does NOT: a session past the context ceiling
# (CHAIN_CEILING, 400,000) has ended by the time it is read, with its commits made, so the
# next chain picks up what it left, and stopping the whole work cost more than the context
# did (W264). It is `WORK_OVERRUN`: the item goes first again, and a second overrun in a
# row on the same item raises on it, so a broken reading costs two sessions per item and
# never the work. `failed` is NOT
# here: it is two things in one word, a session that exited non-zero (on 2026-09-25
# that was nix failing to fetch the agent, which every item would hit next) and a
# critic or reviewer that changed code or gave no verdict. One failed chain says too
# little to stop the whole work for (two works ended with most of their budget unspent
# on one), so it is `WORK_RETRY`: the chain is tried again, and `work_judge` stops only
# on a streak (`WORK_FAIL_STREAK`) and raises on an item that fails twice running
# (`WORK_FAIL_ITEM`), which is the cheap way to tell "this item" from "this machine".
WORK_RETRY = "a session failed; its console says whether the agent exited non-zero " \
             "or a critic or reviewer changed code or gave no verdict"
WORK_OVERRUN = "a session went past the context ceiling"
WORK_OVERRUN_ITEM = 2           # overbudget chains running on one item that raise on it
WORK_FAIL_ITEM = 2              # failed chains running on one item that raise on it
WORK_FAIL_STREAK = 3            # failed chains running, whatever the items, that stop the work
WORK_STOP = {
    "interrupt": "interrupted",
    "overturns": "a session went past the turn ceiling with no context reading",
    # reached only when another screen closes one of THIS work's own chains: a work judges
    # the chains it started, and `runs.close_lost` runs as a screen starts, before it has any
    "lost": "the chain died with its supervisor and never finished",
}
WORK_HOLD = 3600                # the fallback when the reset time is unparseable

# ⚠️ A CHAIN IS NOT ON THE BOX UNTIL IT HAS SAID SO, AND IT SAYS SO SECOND.
# `start_chain` MAKES the run directory and `run.sh` IDENTIFIES it, by writing
# `meta.json` — and `dfs_runs.run_dirs` skips a directory that has none, because a
# directory without one cannot be asked which item it is or whether it is alive. The
# gap between those two moments is real and was measured on 2026-09-16: the chain
# writes its meta about 110 ms after exec (three python starts before it), while
# `start_chain`'s own `reload()` reaches `run_dirs()` at about 55 ms. So the work's
# own chain was absent from the list the work then judged it by. This is how long it
# may stay absent before that is read as a chain that DIED rather than one that has
# not spoken yet.
PR_POLL = 300                   # seconds between looks at the open pull requests (GitHub mode)
WORK_START_GRACE = 15           # seconds — see `work_tick`


def chain_cause(rundir):
    """`: <why>` from the last `dfs_agent:` line in a run's console, else nothing.

    A chain that dies before its `meta.json` (`run.sh` exits 2 when `agent.py --rev`
    cannot resolve nixpkgs) leaves its cause only in `console.log`, which neither the
    screen's message line nor the page reads; the work's stop reason is where it shows."""
    try:
        with open(os.path.join(rundir, "console.log"), "rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - 8192))
            tail = fh.read().decode("utf-8", "replace")
    except OSError:
        return ""
    lines = [l[len("dfs_agent:"):].strip() for l in tail.splitlines()
             if l.startswith("dfs_agent:")]
    # `agent.py` follows the failure with a hint line; the failure is the first of them.
    failed = [l for l in lines if " failed: " in l]
    return ": " + (failed or lines)[-1] if lines else ""


def work_decide(stop, moved, next_item, cause="", stop_on_limit=False):
    """What the work does after a chain ends, as `(action, why)`.

    `run` carries the item, `hold`, `pend` and `stop` carry a reason to show a person.
    `pend` is nothing workable now: the work stays on and waits for a task to appear.
    `cause` is what the chain recorded beside its stop (`brief` has one), added to a stop's reason.
    `stop_on_limit` is the work's option to end at a usage limit instead of holding for it.

    `raise` carries the question to put to the author on the item; the work then
    goes on to the next item, which the raise has just made the item stop being.
    `retry` is a chain that ended `failed`: `work_judge` takes the item again, unless
    the failures have run long enough to say it is the item or the machine.
    `overrun` is a chain that ended `overbudget`, whether or not the tree moved: `work_judge`
    takes the item again, and raises on it at the second overrun in a row.

    ⚠️ The `moved` cross-check is deliberately redundant with the runner's own
    `idle` stop. The runner refuses to repeat a session that appended nothing
    WITHIN a chain; this refuses to start another chain on an item that produced
    nothing, which is the same guarantee one level up and the only thing standing
    between a broken item and an unattended loop. Both end in a raise, which blocks
    the item, rather than in a stop, which would block every other item too.

    ⚠️ A chain that stopped `done` is exempt. `done` means the item is finished (every
    live node confirmed and the last review found nothing, or the author accepted
    it), and the review that says so is a verdict, not tree content, so a chain whose
    last session was that review always moves nothing. No next chain goes to a done
    item, so there is no loop to guard against. W20 raised on exactly this on
    2026-09-30: its tree was complete, the review came back ok, and the author was
    asked to look at an item that had only finished.
    """
    if stop == "limit":
        return ("stop" if stop_on_limit else "hold", "a usage limit")
    if stop in WORK_RAISE:
        # `brief` records why (`cause`), and the author reads it on the item
        return ("raise", "%s: %s" % (WORK_RAISE[stop], cause) if cause and stop == "brief"
                else WORK_RAISE[stop])
    if stop == "failed":
        return ("retry", "%s%s" % (WORK_RETRY, cause))
    if stop == "overbudget":
        return ("overrun", WORK_OVERRUN)
    if stop not in WORK_CONTINUE:
        why = WORK_STOP.get(stop) or stop or "the chain ended without recording why"
        return ("stop", "%s: %s" % (why, cause) if cause else why)
    if not moved and stop != "done":
        return ("raise", "the chain moved nothing in the task tree")
    if next_item is None:
        return ("pend", "every branch is blocked or finished")
    return ("run", next_item)


def work_held_for(seconds):
    """A hold, in the units a person reads: whole minutes, floor 1."""
    return "%dm" % max(1, int(seconds // 60))


class WorkMixin:
    """The work's state and steps. See the module docstring for the world it asks of
    `self`. Everything the work does it also says through `event`."""

    # Defaults for a screen built without `work_init` (the tests do): never changed in
    # place, only rebound, so one value serves every instance.
    work_parallel = 1
    work_stop_on_limit = False
    work_chains = ()
    work_carry = ()
    work_carry_pinned = ()
    work_stops = frozenset()
    work_fails = ()             # failed chains running, as items (rebound, never changed in place)
    work_overruns = ()          # items whose last chain ended overbudget (rebound, never changed in place)
    work_on = False
    work_pr_next = 0.0          # epoch before which the pull requests are not polled again
    work_pr_thread = None       # the poll in flight: `gh` is slow and must not stall the tick
    work_pr_sync = False        # the tests poll in the tick's own thread

    def close_lost_runs(self):
        """Close, and say, each run record a dead supervisor left open: called once as a
        screen starts, the terminal one and the standalone page alike."""
        for r in dfs_runs.close_lost():
            self.event("died", "%s's chain died with its supervisor (%s, run %s): its pid %d "
                       "was gone and it never finished" % (
                           r["item"], os.path.basename(r["dir"]), r["run"] or "?", r["pid"]))

    def work_init(self):
        self.work_on = False
        self.work_budget = 20       # SESSIONS, over the whole work — see work_toggle
        self.work_spent = 0         # sessions run by chains this work has finished
        self.work_until = 0.0       # epoch; a usage-limit hold
        self.work_stop_on_limit = False     # end the work at a usage limit rather than hold for it
        self.work_parallel = 1      # chains at once, each on a task of its own
        # One record per chain THIS work started and has not yet judged: `dir` (its run
        # directory), `item`, `started` (epoch — see work_tick), `content` (what that
        # task's tree said when it started), `pin` (the author pinned it) and `cap`
        # (the sessions it may run: its share of the budget, lowered when it is told to end).
        self.work_chains = []
        self.work_carry = []        # tasks whose chain ended on its cap or a limit, still open: they go first
        self.work_carry_pinned = set()  # of those, the ones the author pinned: a draft among them stays workable
        self.work_note = ""         # why the last work stopped, until the next one
        self.work_next = None       # an item the author pinned for the next chain — work_pin
        self.work_pending = False   # on, but nothing is workable: waiting for a task to appear
        self.work_stops = frozenset()   # tasks behind a stop break that held them this work
        self.work_fails = ()        # the items of the chains that ended `failed` one after another
        self.work_overruns = ()     # the items whose last chain ended `overbudget`

    def work_begin(self, budget, parallel=1, stop_on_limit=False):
        """Turn the work on with `budget` sessions, run `parallel` chains at a time: what `w`
        does once the numbers are in, and what the web page's Start does. With
        `stop_on_limit` the work ends at the first usage limit any of its chains hits,
        instead of holding until the reset (the default). The option lasts for this work
        only. A ValueError says why not."""
        if budget < 1:
            raise ValueError("a budget of %d sessions is not a work" % budget)
        if parallel < 1:
            raise ValueError("a work runs at least one chain at a time, not %d" % parallel)
        if parallel > MAX_PARALLEL:
            raise ValueError("%d chains at once is more than a machine runs: at most %d"
                             % (parallel, MAX_PARALLEL))
        self.work_budget = budget
        self.work_parallel = parallel
        self.work_stop_on_limit = bool(stop_on_limit)
        self.work_spent = 0
        self.work_on = True
        self.work_until = 0.0
        self.work_chains = []
        self.work_carry = []
        self.work_carry_pinned = set()
        self.work_note = ""
        self.work_pending = False
        self.work_stops = frozenset()
        self.work_fails = ()
        self.work_overruns = ()
        both = ("%d sessions" % budget + (", %d at a time" % parallel if parallel > 1 else "")
                + (", stopping at a usage limit" if stop_on_limit else ""))
        self.msg = "work: on, %s — w to stop" % both
        if parallel > 1 and not self.work_cuts_new():
            # No worktree is cut here (the checkout is off main/master, has no commit, or is
            # no repo), so a task without one would be worked in the one checkout; see
            # `work_tick`.
            self.msg += ("; no worktree is cut here, so tasks without one run in this "
                         "checkout one at a time")
        self.event("work", "work on, %s" % both)
        self.work_tick()

    def work_off(self, why):
        """Turn the work off, and end every chain of it still running after the run it is
        in. Returns `(lowered, failed)`: the `(item, run)` pairs told to end and the
        `(item, error)` pairs that could not be.

        ⚠️ A work's chain carries a share of the work's budget as its cap, so a work turned
        off with chains left alone let them run every session they had, unwatched — W19
        went from run 3 to run 5 of 33 after the work was off. Each cap is lowered to the
        run its chain is on (`dfs_runs.lower_cap`), which is a chain of one from here: the
        session in flight finishes its node's work, and no further one starts. `K` is
        still the key for stopping the run in flight as well."""
        chains = self.work_chains
        self.work_on = False
        self.work_chains = []
        self.work_carry = []
        self.work_carry_pinned = set()
        self.work_until = 0.0
        self.work_pending = False
        self.work_note = why
        self.msg = "work: stopped — %s" % why
        self.event("stop", "work off — %s" % why)
        if why != "stopped by hand":
            self.notify("work stopped: %s" % why)
        return self.work_lower(chains)

    def work_lower(self, chains):
        """End the live ones of `chains` (records) after the run each is in; see `work_off`."""
        lowered, failed = [], []
        for rec in chains:
            run = self.work_run_of(rec)
            if not (run and run["live"]):
                continue
            n = int(run["run"] or 0)
            try:
                self.lower_cap(run["dir"], n)
            except OSError as e:
                failed.append((rec["item"], e))
                continue
            rec["cap"] = n
            lowered.append((rec["item"], n))
            self.event("stop", "%s's chain told to end after run %d" % (rec["item"], n))
        return lowered, failed

    def work_end_chain(self):
        """Turn the work off by hand, and end its chains after the run each is in."""
        lowered, failed = self.work_off("stopped by hand")
        if failed:
            self.msg = ("work: stopped, but %s's chain could not be told to end (%s) — "
                        "K stops it" % failed[0])
        elif len(lowered) > 1:
            self.msg = ("work: stopped — %d chains end after their current runs; K stops "
                        "those runs too" % len(lowered))
        elif lowered:
            item, n = lowered[0]
            self.msg = ("work: stopped — %s's chain ends after run %d; K stops that run too"
                        % (item, n) if n else
                        "work: stopped — %s's chain ends before its first run" % item)

    def work_run_of(self, rec):
        """The run directory behind a chain record, as `dfs_runs` currently sees it."""
        return next((r for r in self.chains if r["dir"] == rec["dir"]), None)

    def work_runs(self):
        """The runs of the chains this work started that `dfs_runs` can see, oldest first."""
        return [r for r in (self.work_run_of(c) for c in self.work_chains) if r]

    def work_run(self):
        """The first run this work started, as `dfs_runs` currently sees it (None with none)."""
        return next(iter(self.work_runs()), None)

    def work_dirs(self):
        """The run directories of the chains this work started: how a chain is told to be its."""
        return {c["dir"] for c in self.work_chains}

    def work_foreign(self):
        """The live work chains this work did not start: each fills a slot and its task is busy."""
        own = self.work_dirs()
        return [r for r in self.live() if r["dir"] not in own]

    def work_used(self):
        """Sessions spent so far: the finished chains, plus each live chain's own count.

        ⚠️ Read off the chain rather than counted here. `run.sh` records the run
        it is ON before starting it, so this is the number of sessions that have
        BEGUN — which is the one that should be charged against a budget, since a
        session that started has already cost its context.
        """
        return self.work_spent + sum(int(r["run"] or 0) for r in self.work_runs())

    def work_tick(self):
        """One step of the work, on the poll this screen already runs.

        ⚠️ It counts ANY live work chain against its slots, not only its own: a chain
        started by hand fills one and its task is busy. The work is a second pair of
        hands, not a second author, and two chains on one task would append to its tree
        at the same time, which is how this roadmap's ids collided in the first place.
        Chains on different tasks share nothing (each has its own worktree).
        """
        if not self.work_on:
            return
        # ⚠️ THE WORK DECIDES ON A LIST IT MADE ITSELF. `poll` runs this tick BEFORE
        # it re-derives `self.chains`, so what it hands over is the list
        # `start_chain`'s own reload made — and that reload happens BEFORE the chain
        # has written its `meta.json` (see `WORK_START_GRACE`). Every question below
        # is about chains, so every one of them was being asked of a list that could
        # not contain the chain this work had just started: the work turned itself
        # off one second after starting its first chain, every time, and the chain
        # ran on unwatched. Nobody saw why either — `work_off` writes `self.msg` and
        # the same `poll` overwrote it with "refreshed" before the screen was drawn,
        # which is why a stop is now in the HEADER too (`work_badge`).
        self.refresh_chains()
        ended = []
        for rec in self.work_chains:
            run = self.work_run_of(rec)
            if run is None:
                # Made, but not yet named by the chain itself. That is a start in
                # progress, not a death — and the difference is how long it has had.
                if time.time() - rec["started"] < WORK_START_GRACE:
                    continue
                self.work_off("the chain it started is no longer on the box"
                              + chain_cause(rec["dir"]))
                return
            if not run["live"]:
                ended.append((rec, run))
        if ended:
            # ⚠️ And the ROADMAP is read after the chains ended, for the same reason
            # the chain list is. `poll` reloads only once this tick has returned, so
            # a chain whose last append and whose exit landed inside the same second
            # would be judged against a §3 that predates its own entry — and an
            # entry the work cannot see is `moved` false, which STOPS the work and
            # blames the item for appending nothing.
            self.reload()
            for rec, run in ended:
                if not self.work_judge(rec, run):
                    return
        # Recorded on every tick the work is on, before the returns for a hold and for
        # no free slot: a work whose slots a hand-started chain filled still waits at
        # the break, and must end there rather than go past it once that chain is done.
        stop = self.work_stop_at()
        self.work_poll_prs()
        if time.time() < self.work_until:
            return

        foreign = self.work_foreign()
        free = self.work_parallel - len(self.work_chains) - len(foreign)
        left = self.work_budget - self.work_spent
        if left < 1 and not self.work_chains:
            self.work_off("%d sessions spent" % self.work_spent)
            return
        if free < 1:
            return
        busy = {c["item"] for c in self.work_chains} | {r["item"] for r in foreign}
        items = [i for i in self.items if stop is None or i.get("segment", 0) < stop]
        before = {i["id"] for i in items}
        # ⚠️ A CHAIN WITH NO WORKTREE WORKS IN THE ONE CHECKOUT. Two of them there find each
        # other's half-done work as foreign dirt and interleave commits on one branch, so at
        # most one chain without a worktree runs at a time; those with one run beside it.
        in_place = any(not self.work_cuts(i) for i in busy)
        behind = {i["id"] for i in self.items} - {i["id"] for i in items}
        lead = [x for x in self.work_lead(busy)
                if x not in behind or x == self.work_next or x in self.work_carry_pinned]
        picks, skipped = [], set()
        while True:
            # A task that would share the checkout with a chain already there is passed
            # over, and the slot goes to the next task, which may have a worktree of its own.
            asked = dfs_state.next_items(items, free - len(picks), busy | skipped | set(picks),
                                         first=[x for x in lead if x not in picks])
            if not asked:
                break
            for item in asked:
                if not self.work_cuts(item):
                    if in_place:
                        skipped.add(item)
                        continue
                    in_place = True
                picks.append(item)
            if len(picks) >= free or not skipped & set(asked):
                break
        if not picks and stop is not None and not self.work_chains and not any(
                r["item"] in before for r in foreign) and not any(
                i.get("waiting_on") for i in self.items if i.get("segment", 0) == stop):
            # Everything before the stop break is done and no chain is still working on
            # it, the work's own or one started by hand (it may still be merging the last
            # task): the end the author asked for, so they review before going on.
            first = next(i["id"] for i in self.items if i.get("segment", 0) == stop)
            self.work_off("stopped at the stop break above %s: everything before it is "
                          "done — review it, then start a work to go on" % first)
            return
        if not picks:
            # ⚠️ NOTHING TO TAKE IS A WAIT, NOT AN END. The work stays on and asks
            # again on every tick (`reload` re-reads the trees), so a task created
            # later, or one a raise's answer unblocks, is taken without the work
            # being started again. Nothing is spent while it waits. Free slots beside
            # a running chain are not a wait: that chain is the work's work.
            if not (self.work_chains or foreign or self.work_pending):
                self.work_pending = True
                self.msg = self.event("work", "work: nothing workable — waiting for a task")
            return
        for item in picks:
            # ⚠️ A chain's cap is its share of the budget the live chains have not
            # already reserved, which is what makes the budget a real bound rather
            # than a thing checked between chains: the caps of the chains running at
            # once never add up to more than the work has left to spend.
            avail = left - sum(c["cap"] for c in self.work_chains)
            if avail < 1:
                return
            if self.work_pending:
                self.work_pending = False
                self.event("work", "work: %s is workable — resuming" % item)
            # ⚠ SHARED AMONG THE FREE SLOTS, not among the chains this tick starts. A lone
            # chain given the whole budget reserved all of it, so a task that became workable
            # beside it found `avail < 1` and waited: fewer chains ran than the workers set.
            # The slots with no task keep their share unreserved for a task that appears; a
            # chain that uses its cap with the task open is carried and restarted first. With
            # one worker the cap is the whole of what is left, as before.
            cap = max(1, avail // (free - picks.index(item)))
            pin = self.work_next == item
            self.work_next = None if pin else self.work_next
            self.work_carry = [c for c in self.work_carry if c != item]
            content = set(self.data.get("contents", {}).get(item, ()))
            started = time.time()
            rundir = self.start_chain(item, str(cap))
            if rundir is None:
                self.work_off("could not start a chain on %s" % item)
                return
            self.work_chains = self.work_chains + [dict(
                dir=rundir, item=item, started=started, content=content, pin=pin, cap=cap)]

    def work_poll_prs(self):
        """GitHub mode: every PR_POLL seconds, look at each open pull request for comments and
        reviews (`github.watch`), each new one an open node the work then takes like any other.
        The look runs in a thread, since `gh` takes seconds and the tick runs on the screen's
        poll; a task with a chain on it is passed over until the next look, as its tree is
        being written."""
        now = time.time()
        if now < self.work_pr_next or not dfs_paths.read_github():
            return
        if self.work_pr_thread is not None and self.work_pr_thread.is_alive():
            return
        self.work_pr_next = now + PR_POLL
        busy = {c["item"] for c in self.work_chains} | {r["item"] for r in self.work_foreign()}
        if self.work_pr_sync:
            self.work_look_at_prs(busy)
            return
        self.work_pr_thread = threading.Thread(target=self.work_look_at_prs, args=(busy,),
                                               daemon=True)
        self.work_pr_thread.start()

    def work_look_at_prs(self, busy):
        for task in dfs_github.watched():
            # `busy` is as of the tick; a chain the same tick (or a later one) started since
            # is on the list now, and its tree is not ours to write beside it
            if task in busy or task in {c["item"] for c in self.work_chains}:
                continue
            try:
                added = dfs_github.watch(task)
            except (dfs_github.GithubError, dfs_github.dfs_branch.BranchError, ValueError, OSError) as e:
                self.event("github", "%s: its pull request could not be read: %s" % (task, e))
                continue
            if added:
                self.event("github", "%s: %d new comment%s on its pull request, now open: %s" % (
                    task, len(added), "" if len(added) == 1 else "s", ", ".join(added)))

    def work_stop_at(self, keep=True):
        """The segment this work takes nothing from, or None: the first one a STOP BREAK
        (`--- stop`, `order.py`) opens that has held a task while the work was on.

        ⚠️ HELD WHILE THE WORK WAS ON, not merely there. A stop break is for the author
        to review what was worked before it, so the work that worked up to it ends there
        (`work_tick`), and the work they start afterwards, which finds it open, passes it.
        The tasks it held are kept by id, so a fence it held stays this work's end once it
        opens, and a renumbering of segments by a break added mid-work does not move it.
        Only the work reads it: what the order says (`next_item`) is the fence as ever.
        The pin is the author overriding the order, and goes past it. `keep` False reads
        without recording what is held now (`work_target`)."""
        if not self.work_on:
            return None
        stops = self.work_stops | {i["id"] for i in self.items
                                   if i.get("stop") and i.get("waiting_on")}
        if keep:
            self.work_stops = frozenset(stops)
        return min((i.get("segment", 0) for i in self.items
                    if i.get("stop") and i["id"] in stops), default=None)

    def work_cuts_new(self):
        """Whether a task with no worktree yet gets one cut (`paths.cuts_worktrees`)."""
        return dfs_paths.cuts_worktrees()

    def work_cuts(self, item):
        """Whether `item`'s chain is worked in a worktree of its own (`paths.gets_worktree`)."""
        return dfs_paths.gets_worktree(item)

    def work_judge(self, rec, run):
        """Judge one chain that ended: charge its sessions, then what `work_decide` says.
        False when the work is off now (and the tick ends)."""
        item = run["item"]
        moved = bool(set(self.data.get("contents", {}).get(item, ())) - rec["content"])
        action, why = work_decide(run["stop"], moved, self.work_target(),
                                  run.get("cause", ""), self.work_stop_on_limit)
        self.work_spent += int(run["run"] or 0)
        self.work_chains = [c for c in self.work_chains if c is not rec]
        if action == "retry":
            action, why = self.work_failed(item, why)
        elif int(run["run"] or 0) > 0:
            # a chain that ran a session and ended another way: the failures are not running
            self.work_fails = ()
        if action == "overrun":
            action, why = self.work_overran(item, why)
        elif run["stop"] != "overbudget" and int(run["run"] or 0) > 0:
            # the item's chain ended another way: its overruns are not running
            self.work_overruns = tuple(i for i in self.work_overruns if i != item)
        if action == "hold":
            # Until the stated reset when there is one; the flat hour only when
            # the provider said nothing we can parse (dfs_limit.reset_at).
            now = time.time()
            at = dfs_limit.reset_at(run["resets"], now)
            self.work_until = max(self.work_until, at if at is not None else now + WORK_HOLD)
            tail = (" (%s)" % run["resets"]) if run["resets"] else ""
            self.msg = self.event("hold", "work: %s hit %s — holding %s%s" % (
                item, why, work_held_for(self.work_until - now), tail))
            # ⚠️ A limit means "try the same thing again": the task goes first when the
            # hold is over, a draft the author pinned included (`next_item` never offers
            # one). A newer pin is the author's later word and still goes before it.
            self.work_carry_add(item, rec)
            return True
        if action == "stop":
            if run["stop"] == "limit" and run["resets"]:
                why += " (%s)" % run["resets"]
            self.work_off("%s: %s" % (item, why))
            return False
        if action == "raise":
            return self.work_raise(item, why)
        # "run" and "pend" carry on to fill the slots; a chain that used its share of the
        # budget with the task still open has more to do there, and goes first.
        if action == "retry":
            self.msg = self.event("work", "work: %s's chain failed (%d in a row) — trying it again"
                                  % (item, len(self.work_fails)))
        if action == "overrun":
            self.msg = self.event("work", "work: %s's chain went past the context ceiling — "
                                  "trying it again" % item)
        if run["stop"] == "cap" or action in ("retry", "overrun"):
            self.work_carry_add(item, rec)
        return True

    def work_overran(self, item, why):
        """Count a chain that ended `overbudget` and say what the work does, as `(action, why)`:
        `overrun` (the item goes first again), or `raise` on an item whose last chain overran
        too, `WORK_OVERRUN_ITEM` in a row. The work never stops for it."""
        if self.work_overruns.count(item) + 1 >= WORK_OVERRUN_ITEM:
            # the raise blocks the item: when the author lets the work take it again it starts from one
            self.work_overruns = tuple(i for i in self.work_overruns if i != item)
            return ("raise", "%d chains in a row went past the context ceiling" % WORK_OVERRUN_ITEM)
        self.work_overruns = self.work_overruns + (item,)
        return ("overrun", why)

    def work_failed(self, item, why):
        """Count a chain that ended `failed` and say what the work does, as `(action, why)`:
        `retry` (the item goes first again), `raise` on an item that failed `WORK_FAIL_ITEM`
        times running, or `stop` after `WORK_FAIL_STREAK` failed chains running."""
        self.work_fails = self.work_fails + (item,)
        n = len(self.work_fails)
        if n >= WORK_FAIL_STREAK:
            return ("stop", "%d chains failed one after another (%s)" % (n, why))
        same = 0
        for f in reversed(self.work_fails):
            if f != item:
                break
            same += 1
        if same >= WORK_FAIL_ITEM:
            # the raise blocks the item: its failures are spent, so when the author lets
            # the work take it again it starts from one (they still count in the streak)
            self.work_fails = self.work_fails[:-same] + ("",) * same
            return ("raise", "%d chains in a row ended failed (%s)" % (same, why))
        return ("retry", why)

    def work_carry_add(self, item, rec):
        """Carry `item` to go first next time. Whether the author pinned it is remembered,
        since a pinned draft is workable here and no other draft is."""
        self.work_carry = self.work_carry + [item]
        if rec["pin"] or item in self.work_carry_pinned:
            self.work_carry_pinned = set(self.work_carry_pinned) | {item}

    def work_lead(self, busy=()):
        """The tasks the work takes before the order: the pin, the tasks its chains left
        on a cap or a limit while still workable, then the work's continuation.

        ⚠️ A carried task is asked again what the order would ask: it may have been made a
        draft (`work_draft_marked` ends its chain on the cap, which is how it got here),
        or an ancestor's raise or a fence may hold it now. Only a draft the author pinned
        is carried on. The continuation is asked the same of a parent in `busy`: it falls
        back to `next_item`, which names the child of a parent whose review has just
        landed and whose chain is still merging it."""
        by = {i["id"]: i for i in self.items}
        pin = self.work_pinned()    # drops a pin that cannot be worked, and says so
        lead = [pin] if pin else []
        for c in self.work_carry:
            it = by.get(c)
            if (it and it["status"] == "open" and it.get("reachable", True)
                    and (not it.get("draft") or c in self.work_carry_pinned)
                    and not dfs_state.held_by_parent(by, it, busy)):
                lead.append(c)
        nxt = self.data.get("next_item")
        it = by.get(nxt)
        if it is None or not dfs_state.held_by_parent(by, it, busy):
            lead.append(nxt)
        return lead

    def work_target(self):
        """The one answer to "which task does the work take next": the pin while that
        task is open, else the order's answer (`next_item`), unless that is behind the
        stop break this work ends at (`work_stop_at`). The screen's header and work
        preview, the page's `next`, and the chain the work starts all read this, so
        what is shown is what is taken. Reads only; `work_pinned` is what drops a dead pin."""
        pin = self.work_next
        if pin is not None and any(i["id"] == pin and i["status"] == "open"
                                   for i in self.items):
            return pin
        nxt = self.data.get("next_item")
        stop = self.work_stop_at(keep=False)
        if stop is not None and any(i["id"] == nxt and i.get("segment", 0) >= stop
                                    for i in self.items):
            return None
        return nxt

    def work_pinned(self):
        """The pinned item, while it can still be worked; a pin that cannot is dropped.

        ⚠️ Checked when the chain STARTS, not when the key was pressed: a chain on an
        item that finished or raised in between would end "done before run 1" having
        moved nothing, and `work_decide` would raise on it for that. Only the item's
        OWN status is asked — a fence or an ancestor's raise is exactly the order the
        author is overriding by pinning it."""
        if self.work_next is None:
            return None
        row = next((i for i in self.items if i["id"] == self.work_next), None)
        if row is None or row["status"] != "open":
            self.msg = "work: dropped the pin on %s — it is %s" % (
                self.work_next, row["status"] if row else "gone")
            self.work_next = None
            return None
        return self.work_next

    def work_pin(self, it):
        """`n`: the work's next chain goes to the selected item, not `next_item`.

        A chain's cap is a share of the work's budget, so "next" would otherwise mean
        "whenever a slot is free". With every slot taken, the work's most recently
        started chain on another item is ended after the run in flight
        (`dfs_runs.lower_cap`, as `w` does), so the switch happens at the next
        session. After that one chain, the order decides as usual — and since a work
        finishes what it started (`dfs_state.continue_last`), that keeps it on the
        pinned item while it is open and nothing holds it. `n` on the pinned item takes
        the pin away."""
        if it is None:
            return
        if self.work_next == it["id"]:
            self.work_next = None
            self.msg = self.event("work", "work: pin on %s removed" % it["id"])
            return
        if it["status"] != "open":
            self.msg = "work: %s is %s — nothing for a chain to do there" % (
                it["id"], it["status"])
            return
        self.work_next = it["id"]
        live = [c for c in self.work_chains if (self.work_run_of(c) or {}).get("live")]
        full = len(self.work_chains) + len(self.work_foreign()) >= self.work_parallel
        if not (self.work_on and live and full) or any(c["item"] == it["id"] for c in live):
            self.msg = self.event("work", "work: its next chain goes to %s" % it["id"]
                                  if self.work_on else
                                  "work: %s goes first when w starts it" % it["id"])
            return
        rec = max(live, key=lambda c: c["started"])
        run = self.work_run_of(rec)
        n = int(run["run"] or 0)
        try:
            self.lower_cap(run["dir"], n)
        except OSError as e:
            self.msg = ("work: %s pinned, but %s's chain could not be told to end (%s)"
                        % (it["id"], run["item"], e))
            return
        rec["cap"] = n
        self.msg = self.event("work", "work: pinned %s — %s's chain ends after run %d" % (
            it["id"], run["item"], n))

    def work_draft_marked(self, item):
        """`item` was just marked a draft: end the work's own chain on it after the run in
        flight, as `work_pin` does for a chain on another item. A chain carries a share
        of the work's budget and `run.sh` has no draft stop, so it would otherwise work
        the draft to the end. A chain the author pinned stays: pinning was asking for it."""
        rec = next((c for c in self.work_chains if c["item"] == item), None)
        run = self.work_on and rec and self.work_run_of(rec)
        if not (run and run["live"]) or rec["pin"]:
            return
        n = int(run["run"] or 0)
        try:
            self.lower_cap(run["dir"], n)
        except OSError as e:
            self.msg = "work: %s is a draft, but its chain could not be told to end (%s)" % (item, e)
            return
        rec["cap"] = n
        self.msg = self.event("work", "work: %s is a draft — its chain ends after run %d" % (item, n))

    def work_raise(self, item, why):
        """Put a suspect item to the author and re-read the trees; True to carry on.

        ⚠️ The raise is what moves the work on, so it is checked rather than trusted:
        if `next_item` still names the item afterwards, the raise did not block it,
        and starting another chain there is the loop this exists to prevent."""
        body = ("The work suspects a problem with %s: %s. Look at the last chain's "
                "run and the tree (%s --review %s): answer this to let the work take "
                "it again, or correct the node where it went wrong."
                % (item, why, RUNNER, item))
        try:
            self.raise_on(item, body)
        except (OSError, ValueError) as e:
            self.work_off("%s: %s, and the raise failed (%s)" % (item, why, e))
            return False
        self.reload()
        if self.data.get("next_item") == item:
            self.work_off("%s: %s, and the raise did not block it" % (item, why))
            return False
        self.msg = self.event("raise", "work: raised on %s — %s; moving on" % (item, why))
        return True

    # ---- what both the screen and the page ask of the work ------------------------

    WATCH_HINT = ""

    def lower_cap(self, rundir, n):
        """End a chain after its run `n`: the cap is lowered to the run it is on."""
        dfs_runs.lower_cap(rundir, n)

    def raise_on(self, item, body):
        """Put `body` to the author on `item`, as a raise in its log."""
        dfs_tree.append_log(item, "raise", (), body)

    def runner(self, *args, agent=None):
        """The runner argv for a pass, under `agent` (the screen's, by default).

        `can_fold` and the `--fold` it put on the line are gone with the fold session:
        the fold is the first act of the session that picks the item up (§0.1 step 3),
        so there is no flag and nothing to ask about.
        """
        argv = [RUNNER]
        agent = agent or self.agent
        if agent != "claude":
            argv.append("--" + agent)
        return argv + [a for a in args if a]

    def start_chain(self, item, cap):
        """Start a work chain in the background and come straight back.

        ⚠️ The run directory is made HERE and handed down. The runner would mktemp
        its own, and a parent that never reads the child's stdout could not learn
        the name — so the console this pane tails would be a file nobody could find.

        Detached (`start_new_session`) so it is not in this screen's process group:
        a Ctrl-C aimed at the TUI, or quitting it, must not take a chain that has
        been running for an hour with it. The flip side is that nothing else will
        stop it either, which is what `K` is for.
        """
        live = dfs_runs.live_for(item)
        if live:
            self.msg = "%s already has a chain running (pid %s, %s)%s" % (
                item, live["pid"], dfs_runs.progress(live), self.WATCH_HINT)
            return
        root = dfs_runs.ensure_run_root()
        rundir = tempfile.mkdtemp(prefix="dfs_run_", dir=root)
        console = os.path.join(rundir, "console.log")
        argv = self.runner(item, cap)
        env = dict(os.environ, RUNDIR=rundir)
        for role, name in read_models(agent=self.agent, item=item).items():
            if name and role in MODEL_ENV:      # "default" is the empty variable: claude's own default; the chat role is no session's
                env[MODEL_ENV[role]] = "" if name == "default" else name
        try:
            with open(console, "ab") as fh:
                fh.write(("$ %s\n\n" % " ".join(argv)).encode())
                proc = subprocess.Popen(argv, cwd=dfs_paths.work_root(), env=env,
                                        stdin=subprocess.DEVNULL, stdout=fh,
                                        stderr=subprocess.STDOUT,
                                        start_new_session=True)
        except OSError as e:
            self.msg = "could not start %s: %s" % (argv[0], e)
            return None
        self.reload()
        # The COMMAND, not a paraphrase of it: what this key did is the runner line
        # the console opens with, and saying it here is how the screen teaches the
        # CLI underneath it — the thing that runs without the screen, from a script.
        self.event("run", "$ %s  (pid %d)" % (shlex.join(argv), proc.pid))
        self.msg = "$ %s  — in the background, pid %d%s" % (
            shlex.join(argv), proc.pid, self.WATCH_HINT)
        # ⚠️ The DIRECTORY, not the pid: the work has to judge the chain it started
        # and no other, and a pid is reused while a run directory is not (see
        # `dfs_runs.pid_is_chain`, which needs both to answer even "is it alive").
        return rundir

    def interrupt_chain(self, item):
        """The signal itself, without the question: what `K` does after its `y`, and what
        the web page's Stop chain does after its own confirmation. ValueError says why not."""
        r = dfs_runs.live_for(item)
        if r is None:
            raise ValueError("no chain is running on %s" % item)
        try:
            os.killpg(r["pid"], signal.SIGINT)
        except OSError as e:
            raise ValueError("could not signal pid %s: %s" % (r["pid"], e))
        self.event("stop", "interrupted %s's chain (pid %s)" % (item, r["pid"]))
        self.msg = ("interrupted %s's chain — it stops after the run it is in; the "
                    "next session picks up the node's uncommitted work" % item)
        self.reload()

    def set_agent(self, name):
        """Which agent run.sh launches next. The screen also keeps it in `agent_file`."""
        if name not in AGENTS:
            raise ValueError("agent must be one of " + ", ".join(AGENTS))
        self.agent = name
        self.msg = "agent: " + name
        self.event("work", "agent: " + name)

    def models(self):
        """The models chosen for the chains the work starts next, per role, for the agent they use:
        the instance's defaults, which a task's own choice (`task_models`) overrides."""
        return read_models(agent=self.agent)

    def task_models(self, item):
        """The models `item` has chosen for itself, per role, for the agent the next chain uses;
        "" for a role it leaves to the instance's default."""
        return task_models(item, agent=self.agent)

    def all_task_models(self):
        """Every task's own choices for the agent the next chain uses: {task: {role: name}},
        the tasks and roles that have chosen only."""
        tasks = _models_data().get("tasks")
        out = {}
        for item in (tasks if isinstance(tasks, dict) else {}):
            mine = {r: v for r, v in task_models(item, agent=self.agent).items() if v}
            if mine:
                out[item] = mine
        return out

    def model_choices(self):
        """The models the next chain's agent can be given, for the page's drop-down: empty for
        an agent that reads its model from its own config. A model kept, the instance's or a task's own,
        that is not listed is added."""
        listed = kiro_models() if self.agent == "kiro" else list(MODEL_CHOICES.get(self.agent, []))
        if listed:
            kept = list(self.models().values())
            for mine in self.all_task_models().values():
                kept.extend(mine.values())
            for name in kept:
                if name and name not in listed:
                    listed.append(name)
        return listed

    def model_defaults(self):
        """What a role runs on when none is chosen, for the agent the next chain uses:
        run.sh's opus and sonnet for claude, "" for the others, which get no model flag
        and read their model from their own config."""
        d = {r: "" for r in INSTANCE_ROLES}
        if self.agent == "claude":
            d.update(MODEL_DEFAULTS)
        return d

    def set_model(self, role, name, item=None):
        """Choose the model the next chain's agent (claude or kiro) runs on for `role` (plan: the first session
        on a task, the critic and the review; implement: every other work session), kept
        in `models_file` for the next chain. "" takes the choice away (run.sh's default
        again); "default" gives claude's own default. ValueError says why not.
        The `chat` role is the model every chat runs on that has not chosen its own (`Chats.default_model`); it is
        kept for the agent the next chain uses, as the others are, and a task has none.
        With `item` the choice is that task's own, kept under the file's "tasks" key: it
        overrides the instance's default for that task's chains, and "" takes it away so
        the instance's default applies again."""
        if role not in INSTANCE_ROLES:
            raise ValueError("a model is chosen for " + " or ".join(INSTANCE_ROLES))
        if item is not None and role == CHAT_ROLE:
            raise ValueError("the chat model is the instance's: a task has none of its own")
        if self.agent not in MODEL_AGENTS:
            raise ValueError("%s reads its model from its own config, not from here" % self.agent)
        if not isinstance(name, str):
            raise ValueError("a model is a name")
        name = name.strip()
        if role == CHAT_ROLE and self.agent == "kiro" and name == "default":
            raise ValueError("kiro has no model 'default' (that is claude's own default); pick one of its models or none")
        if name and name != "default" and not MODEL_NAME.match(name):
            raise ValueError("%r is not a model name: letters, digits and . _ : [ ] -, "
                             "not starting with -" % name)
        if self.agent == "kiro" and name in MODEL_CHOICES["claude"] and name != "default":
            have = kiro_models()             # a name claude has and kiro does not list fails when the chain starts
            if name not in have:
                with _kiro_models_lock:
                    read = bool(_kiro_models["ids"])
                raise ValueError("kiro has no model %r (that is a claude name); its models %sare: %s"
                                 % (name, "" if read else "(a fixed list, kiro-cli has not answered yet) ",
                                    ", ".join(have)))
        path = os.path.join(dfs_runs.ensure_run_root(), "models")
        try:
            with open(path, errors="replace") as fh:
                chosen = json.load(fh)       # the other agent's choice stays as it is
        except (OSError, ValueError):
            chosen = {}
        if not isinstance(chosen, dict):
            chosen = {}
        if item is not None:
            if not isinstance(item, str) or not TASK_NAME.match(item):
                raise ValueError("%r is not a task" % (item,))
            tasks = chosen.get("tasks")
            tasks = tasks if isinstance(tasks, dict) else {}
            rec = tasks.get(item)
            rec = dict(rec) if isinstance(rec, dict) else {}
            mine = task_models(item, agent=self.agent)
            mine[role] = name
            mine = {r: v for r, v in mine.items() if v}      # a role not chosen is not written
            if self.agent == "claude":
                for r in MODEL_ROLES:
                    rec.pop(r, None)
                rec.update(mine)
            elif mine:
                rec[self.agent] = mine
            else:
                rec.pop(self.agent, None)
            if rec:
                tasks[item] = rec
            else:
                tasks.pop(item, None)
            if tasks:
                chosen["tasks"] = tasks
            else:
                chosen.pop("tasks", None)
        else:
            mine = read_models(agent=self.agent)
            mine[role] = name
            if self.agent == "claude":
                chosen.update(mine)
            else:
                chosen[self.agent] = mine
        tmp = "%s.%d.tmp" % (path, os.getpid())   # written whole, then swapped in: a reader never sees half
        try:
            with open(tmp, "w") as fh:
                json.dump(chosen, fh)
                fh.write("\n")
            os.replace(tmp, path)
        except OSError as e:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise ValueError("could not keep the choice: %s" % e)
        what = "%s%s model: %s" % (item + " " if item else "", role,
                                  name or ("the instance's default" if item else "run.sh's default"))
        self.msg = what
        self.event("work", what)

    def work_start(self, budget, parallel=1, stop_on_limit=False):
        """Start a work from outside the prompt: the page's Start, validated as `w`'s
        numbers are (and bounded, since a web page is further from the person than a key)."""
        if not isinstance(budget, int) or isinstance(budget, bool) or budget < 1:
            raise ValueError("a work needs a budget of at least one session")
        if budget > 500:
            raise ValueError("a budget of %d sessions is not a work, it is a month" % budget)
        if not isinstance(parallel, int) or isinstance(parallel, bool) or parallel < 1:
            raise ValueError("a work runs at least one chain at a time")
        if parallel > MAX_PARALLEL:
            raise ValueError("%d chains at once is more than a machine runs: at most %d"
                             % (parallel, MAX_PARALLEL))
        if not isinstance(stop_on_limit, bool):
            raise ValueError("stop_on_limit is true or false, not %r" % (stop_on_limit,))
        if self.work_on:
            raise ValueError("the work is already on")
        self.work_begin(budget, parallel, stop_on_limit)

    def work_pin_id(self, item):
        """The page's `n`: pin an item by id, or with None (or the pinned one again) take
        the pin away. ValueError says why not."""
        if item is None or item == self.work_next:
            if self.work_next is not None:
                self.work_next = None
                self.event("work", "work: pin removed")
            return
        row = next((i for i in self.items if i["id"] == item), None)
        if row is None:
            raise ValueError("no task %s" % item)
        if row["status"] != "open":
            raise ValueError("%s is %s: nothing for a chain to do there" % (item, row["status"]))
        self.work_pin(row)

    def work_snapshot(self):
        """Where the work stands, for the page: read, never written."""
        now = time.time()
        items = list(self.items)
        auto = self.data.get("next_item")
        goal = next((i["goal"] for i in items if i["id"] == auto), "")
        return dict(
            next=self.work_target(),
            on=self.work_on, pending=self.work_pending,
            budget=self.work_budget, used=self.work_used(), parallel=self.work_parallel,
            stop_on_limit=self.work_stop_on_limit,
            hold=max(0, int(self.work_until - now)) if self.work_until > now else 0,
            note=self.work_note, agent=self.agent, agents=list(AGENTS), models=self.models(), task_models=self.all_task_models(),
            model_defaults=self.model_defaults(), model_choices=self.model_choices(),
            pinned=self.work_next, auto=auto, auto_goal=goal,
            chains=[dict(item=r["item"], run=r["run"], cap=r["cap"],
                         agent=r["agent"], kind=r["kind"], model=r["model"],
                         progress=dfs_runs.progress(r), live=r["live"])
                    for r in self.work_runs()],
            live=[dict(item=r["item"], pid=r["pid"], progress=dfs_runs.progress(r))
                  for r in self.live()],
            candidates=[dict(id=i["id"], goal=i["goal"]) for i in items if i["status"] == "open"],
            events=[dict(age=ago(now - t), kind=k, text=x)
                    for t, k, x in list(self.events)[-12:]][::-1])


def ago(secs):
    """`2m ago`: how long since, in the largest whole unit."""
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if secs >= size:
            return "%d%s ago" % (secs // size, unit)
    return "just now"


class HeadlessWork(WorkMixin):
    """The same engine with no screen: `web.py` run on its own. The world is read from
    disk; a lock serialises the page's controls with the thread that steps the work."""

    # no screen, so no chat of the screen's to join: the page runs its own turns
    has_screen = False

    def chat_live(self, scope):
        return False

    def chat_active(self, scope):
        return False

    def chat_limit(self, scope):
        return None

    def chat_open(self, scope):
        return False

    def chat_send(self, scope, text):
        return False

    def chat_answer(self, scope, keys):
        return False

    def chat_failure(self, scope):
        return None

    def chat_close(self, scope, why="new chat"):
        pass

    def chat_interrupt(self, scope):
        return None

    def __init__(self, on_change=None):
        self.lock = threading.RLock()
        self.on_change = on_change or (lambda: None)
        self.msg = ""
        self.chains = []
        self.data = {}
        self.events = collections.deque(maxlen=EVENTS_KEEP)
        self._agent = None
        self.work_init()

    # the world
    @property
    def agent(self):
        return self._agent or read_agent(agent_file())

    @agent.setter
    def agent(self, name):
        self._agent = name
        try:
            with open(os.path.join(dfs_runs.ensure_run_root(), "agent"), "w") as fh:
                fh.write(name + "\n")
        except OSError:
            pass

    @property
    def items(self):
        return self.data.get("items", [])

    def reload(self, data=None):
        """`data` is a `state.full()` the caller already holds, used instead of a second
        build (each takes a third of a second on a hundred tasks). The page passes
        `web.full_cached()`, which is served as held while a rebuild runs, so it can be `web.FULL_TTL`
        seconds old, or older by `web.FULL_LOOK` past its last check."""
        self.data = dfs_state.full() if data is None else data

    def refresh_chains(self):
        self.chains = dfs_runs.run_dirs()

    def live(self, mode="work"):
        return [r for r in self.chains if r["live"] and r["mode"] == mode]

    def event(self, kind, text):
        now = time.time()
        self.events.append((now, kind, text))
        try:         # the same file the terminal screen's `h` pane reads
            path = os.path.join(dfs_runs.ensure_run_root(), "activity.log")
            with open(path, "a") as fh:
                fh.write("%.0f\t%s\t%s\n" % (now, kind, text.replace("\n", " ")))
        except OSError:
            pass
        self.on_change()
        return text

    def notify(self, text):
        pass                # nobody at a terminal to ring

    # the interface the page calls, each under the lock
    def start(self, budget, parallel=1, stop_on_limit=False):
        with self.lock:
            self.reload()
            self.work_start(budget, parallel, stop_on_limit)

    def stop(self):
        with self.lock:
            self.refresh_chains()
            if self.work_on:
                self.work_end_chain()

    def pin(self, item):
        with self.lock:
            self.refresh_chains()
            self.reload()
            self.work_pin_id(item)

    def draft_marked(self, item):
        with self.lock:
            self.refresh_chains()
            self.work_draft_marked(item)

    def stop_chain(self, item):
        with self.lock:
            self.interrupt_chain(item)

    def set_agent(self, name):
        with self.lock:
            WorkMixin.set_agent(self, name)

    def set_model(self, role, name, item=None):
        with self.lock:
            WorkMixin.set_model(self, role, name, item)

    def snapshot(self, data=None):
        """The work as the page shows it. `data` is a state the caller already holds (the page's
        shared build: served as held while a rebuild runs, so up to `web.FULL_TTL` old, or older by
        `web.FULL_LOOK` past its last check), kept as `self.data`; the worker's own actions
        reload before they act, so none of them acts on it."""
        with self.lock:
            self.refresh_chains()
            self.reload(data)
            return self.work_snapshot()

    def loop(self, stop, interval=TICK):
        while True:
            with self.lock:
                try:
                    self.refresh_chains()
                    # Off, the tick does nothing, and a state build every TICK is a
                    # core's worth of work nobody reads: the page builds its own.
                    if self.work_on:
                        self.reload()
                        self.work_tick()
                except Exception as e:          # a thread that dies stops a work silently
                    if self.work_on:
                        self.work_off("the work failed: %s" % e)
            if stop.wait(interval):
                return
