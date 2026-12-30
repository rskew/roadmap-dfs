#!/usr/bin/env python3
"""The screen's own conventions: where a cursor lands, which keys exist, and search.

⚠️ The one worth having is `ACursorIsAnIdentity`. The file watch reloads the roadmap
a second after another session writes it, and a cursor kept as a row number stayed on
row 3 while a different item slid under it — so the next `w`, `n` or `r` acted on
something nobody had selected.

Run:  python3 roadmap-dfs/scripts/test_screen.py
"""
import curses
import importlib.util
import inspect
import re
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

TUI_SPEC = importlib.util.spec_from_file_location("dfs_tui", HERE / "tui.py")
TUI = importlib.util.module_from_spec(TUI_SPEC)
TUI_SPEC.loader.exec_module(TUI)


def item(iid, goal="", status="open"):
    return dict(id=iid, goal=goal or "goal of " + iid, status=status, why="",
                depth=0)


def a_screen(items, **kw):
    """A UI with only the state these tests read; everything that writes is stubbed."""
    ui = object.__new__(TUI.UI)
    ui.data = {"items": list(items)}
    ui.sel = ui.run_sel = ui.art_sel = ui.key_sel = ui.tree_sel = 0
    ui.scroll, ui.body_h, ui.follow, ui.msg = 0, 20, False, ""
    ui.pane, ui.focus = "item", "list"
    ui.keys_from, ui.last_search = ("item", "list"), ""
    ui.runs, ui.chains, ui.open_run = [], [], None
    ui.tree_item, ui.tree_folded, ui.tree_open = None, set(), set()
    ui.tree_flagged = False
    ui._sel_row = ui._list_y = None
    ui.agent = "claude"       # what the work reads its models for
    ui.draw = lambda: None
    ui.__dict__.update(kw)
    return ui


class ProjectColour(unittest.TestCase):
    """The header leads with the project's name in the project's colour."""
    def setUp(self):
        self.look = dict(TUI.LOOK)
        self.pairs = []
        self._init_pair, self._color_pair = curses.init_pair, curses.color_pair
        curses.init_pair = lambda n, fg, bg: self.pairs.append((n, fg, bg))
        curses.color_pair = lambda n: n << 8

    def tearDown(self):
        curses.init_pair, curses.color_pair = self._init_pair, self._color_pair
        TUI.LOOK.clear()
        TUI.LOOK.update(self.look)

    def test_the_cube_colour_nearest_to_an_rgb(self):
        self.assertEqual(TUI.xterm256((0, 0, 0)), 16)
        self.assertEqual(TUI.xterm256((255, 255, 255)), 231)
        self.assertEqual(TUI.xterm256((255, 0, 0)), 196)
        self.assertEqual(TUI.xterm256((100, 100, 100)), 16 + 36 + 6 + 1)   # 95 is the step

    def test_a_terminal_below_256_colours_gets_bold_alone(self):
        TUI.LOOK.clear()
        self.assertEqual(TUI.project_attr("#aa3355", False), curses.A_BOLD)
        self.assertEqual(self.pairs, [])

    def test_the_pair_is_set_only_when_the_colour_changes(self):
        TUI.LOOK.clear()
        TUI.LOOK["band"] = True
        light = TUI.project_attr("#ff0000", True)
        dark = TUI.project_attr("#ff0000", False)
        TUI.project_attr("#ff0000", False)
        TUI.project_attr("#ee1111", False)       # the same hue at another lightness
        self.assertEqual(len(self.pairs), 2)
        self.assertTrue(light & (TUI.PAIRS["project"] << 8) and dark & curses.A_BOLD)

    def test_a_chosen_red_stays_red_on_either_terminal(self):
        TUI.LOOK.clear()
        TUI.LOOK["band"] = True
        for light in (True, False):
            self.pairs.clear()
            TUI.LOOK.pop("project_rgb", None)
            TUI.project_attr("#ff0000", light)
            n = self.pairs[0][1] - 16
            r, g, b = n // 36, n // 6 % 6, n % 6
            self.assertTrue(r > g and r > b, (light, n))

    def test_the_hues_of_the_auto_colours_stay_apart_on_the_terminal(self):
        from paths import colour_from_name
        TUI.LOOK.clear()
        TUI.LOOK["band"] = True
        for light, at_least in ((True, 12), (False, 12)):
            seen = set()
            for h in range(2000):                # names hash to hues, so many names
                TUI.LOOK.pop("project_rgb", None)
                self.pairs.clear()
                TUI.project_attr(colour_from_name("project %d" % h), light)
                seen.add(self.pairs[0][1])
            self.assertGreaterEqual(len(seen), at_least, light)


class Reselecting(unittest.TestCase):
    def test_the_cursor_follows_its_key(self):
        self.assertEqual(TUI.reselect(["W9", "W1", "W2"], "W1", 0), 1)

    def test_a_key_that_is_gone_falls_back_to_the_row_clamped(self):
        self.assertEqual(TUI.reselect(["W1", "W2"], "W7", 1), 1)
        self.assertEqual(TUI.reselect(["W1"], "W7", 4), 0)
        self.assertEqual(TUI.reselect([], "W7", 4), 0)


class ACursorIsAnIdentity(unittest.TestCase):
    """The real `reload`, over lists that change under it."""

    def setUp(self):
        self.real = {n: getattr(TUI, n) for n in
                     ("load", "roadmap_dirty", "discover_runs", "watch_signature")}
        self.run_dirs = TUI.dfs_runs.run_dirs
        self.disk = {"items": [], "runs": []}
        TUI.load = lambda: {"items": list(self.disk["items"])}
        TUI.roadmap_dirty = lambda: (0, 0)
        TUI.discover_runs = lambda: list(self.disk["runs"])
        TUI.watch_signature = lambda: ()
        TUI.dfs_runs.run_dirs = lambda: []

    def tearDown(self):
        for n, f in self.real.items():
            setattr(TUI, n, f)
        TUI.dfs_runs.run_dirs = self.run_dirs

    def test_an_item_added_above_does_not_move_the_selection(self):
        ui = a_screen([item("W1"), item("W2"), item("W3")], sel=1)
        # Another session scopes W9 and the author's order puts it first.
        self.disk["items"] = [item("W9"), item("W1"), item("W2"), item("W3")]
        ui.reload()
        self.assertEqual(ui.current()["id"], "W2")

    def test_an_item_moved_in_order_md_is_followed(self):
        ui = a_screen([item("W1"), item("W2"), item("W3")], sel=0)
        self.disk["items"] = [item("W2"), item("W3"), item("W1")]
        ui.reload()
        self.assertEqual(ui.current()["id"], "W1")

    def test_an_item_that_is_gone_leaves_the_cursor_where_it_was(self):
        ui = a_screen([item("W1"), item("W2"), item("W3")], sel=2)
        self.disk["items"] = [item("W1"), item("W2")]
        ui.reload()
        self.assertEqual(ui.current()["id"], "W2")

    def test_a_new_live_chain_does_not_move_the_run_cursor(self):
        # A live chain sorts FIRST in the run list (`discover_runs`), so every
        # chain that starts pushes the rest down one row.
        old = [dict(path="/r/a/run-1.json"), dict(path="/r/b/run-1.json")]
        ui = a_screen([], pane="runs", runs=list(old), run_sel=1)
        self.disk["runs"] = [dict(path="/r/c/console.log")] + old
        ui.reload()
        self.assertEqual(ui.runs[ui.run_sel]["path"], "/r/b/run-1.json")


class Searching(unittest.TestCase):
    def test_it_starts_after_the_cursor_and_wraps(self):
        texts = ["W1 a", "W2 b", "W3 a"]
        self.assertEqual(TUI.find_next(texts, "a", 0), (2, False))
        self.assertEqual(TUI.find_next(texts, "a", 2), (0, True))

    def test_lower_case_matches_either_and_a_capital_means_it(self):
        texts = ["W13 thing", "w13 note"]
        self.assertEqual(TUI.find_next(texts, "w13", 1), (0, True))
        self.assertEqual(TUI.find_next(texts, "W13", 0), (0, True))

    def test_nothing_found_is_none(self):
        self.assertEqual(TUI.find_next(["a"], "zz", 0), (None, False))
        self.assertEqual(TUI.find_next([], "a", 0), (None, False))

    def test_slash_moves_as_you_type_and_an_empty_one_finds_the_next(self):
        ui = a_screen([item("W1", "parse it"), item("W2", "draw it"),
                       item("W3", "draw again")])
        ui.scr = Keys("dr", "\n", "\n")
        ui.act(ord("/"))
        self.assertEqual(ui.current()["id"], "W2", "landed while typing, kept on ⏎")
        self.assertEqual(ui.last_search, "dr")
        ui.act(ord("/"))
        self.assertEqual(ui.current()["id"], "W3", "an empty / is the next match")

    def test_esc_puts_the_cursor_back(self):
        ui = a_screen([item("W1", "parse it"), item("W2", "draw it")])
        ui.scr = Keys("draw", "\x1b")
        ui.act(ord("/"))
        self.assertEqual(ui.current()["id"], "W1")
        self.assertEqual(ui.last_search, "")


class Keys:
    """A screen that types: `get_wch` hands out the keys given, one at a time, each
    string split into its characters and anything else passed as a key code."""

    def __init__(self, *keys):
        self.keys = []
        for k in keys:
            self.keys += list(k) if isinstance(k, str) and len(k) > 1 else [k]

    def timeout(self, n):
        pass

    def get_wch(self):
        if not self.keys:
            raise AssertionError("read past the keys given")
        return self.keys.pop(0)

    def getmaxyx(self):
        return (24, 100)


class TheLineEditor(unittest.TestCase):
    def read(self, *keys, **kw):
        ui = a_screen([])
        ui.scr = Keys(*keys)
        return ui.read_line("x", **kw)

    def test_typing_and_enter(self):
        self.assertEqual(self.read("abc", "\n"), "abc")

    def test_esc_is_none_at_once(self):
        # ⚠️ The regression it exists for: getstr took Esc as a character.
        self.assertIsNone(self.read("ab", "\x1b"))

    def test_editing(self):
        self.assertEqual(self.read("abc", "\x7f", "d", "\n"), "abd")
        self.assertEqual(self.read("abc", curses.KEY_LEFT, curses.KEY_LEFT, "X", "\n"),
                         "aXbc")
        self.assertEqual(self.read("one two", "\x17", "\n"), "one")
        self.assertEqual(self.read("gone", "\x15", "ok", "\n"), "ok")

    def test_tab_takes_the_picked_row(self):
        got = self.read("rv", "\t", "\n",
                        menu=lambda t: ([("review  r", 0), ("revert  z", 0)], "c"),
                        complete=lambda t, row: row[0].split()[0] + " ")
        self.assertEqual(got, "review")

    def test_the_prompt_maps_esc_to_empty_past_its_default(self):
        ui = a_screen([])
        ui.scr = Keys("\x1b")
        self.assertEqual(ui.prompt("cap [5]:", "5"), "")
        ui.scr = Keys("\n")
        self.assertEqual(ui.prompt("cap [5]:", "5"), "5")


class QuietKeys(Keys):
    """A screen whose keys come after quiet seconds: `None` is a second with no key, which
    curses reports as an error from `get_wch` and as -1 from `getch`."""

    def __init__(self, *keys):
        self.keys = list(keys)
        self.waits = []

    def timeout(self, n):
        self.waits.append(n)

    def get_wch(self):
        k = self.keys.pop(0)
        if k is None:
            raise curses.error("no input")
        return k

    def getch(self):
        k = self.keys.pop(0)
        return -1 if k is None else ord(k)


class AnOpenPromptDoesNotStopTheWork(unittest.TestCase):
    """A prompt waits for a key, and the screen steps the work only on a quiet second of the
    main loop, so a prompt left open used to stop the work: no chain ended, none started."""

    def a_ui(self, *keys):
        ui = a_screen([])
        ui.scr = QuietKeys(*keys)
        ui.ticks = 0
        ui.work_tick = lambda: setattr(ui, "ticks", ui.ticks + 1)
        return ui

    def test_a_line_being_read_steps_the_work_each_quiet_second_and_keeps_what_was_typed(self):
        ui = self.a_ui("a", None, "b", None, None, "\n")
        self.assertEqual(ui.read_line("x"), "ab")
        self.assertEqual(ui.ticks, 3)
        self.assertNotIn(-1, ui.scr.waits[:1], "the wait has a limit, or no second is ever quiet")

    def test_a_key_question_steps_the_work_each_quiet_second_and_still_answers(self):
        ui = self.a_ui(None, None, "y")
        self.assertEqual(ui.choose("sure?", "yn"), "y")
        self.assertEqual(ui.ticks, 2)
        self.assertEqual(ui.scr.waits[-1], TUI.POLL_MS, "the loop's own wait is put back")


class Commanding(unittest.TestCase):
    def test_fuzzy_prefers_a_prefix_and_finds_a_scatter(self):
        self.assertLess(TUI.fuzzy("rev", "review"), TUI.fuzzy("rev", "chat-review"))
        self.assertIsNotNone(TUI.fuzzy("rv", "review"))
        self.assertIsNone(TUI.fuzzy("zz", "review"))

    def test_every_name_is_one_command(self):
        names = [k[3] for k in TUI.KEYS]
        self.assertEqual(len(names), len(set(names)), "a name means one thing")

    def test_an_item_is_selected_and_the_rest_answers_the_prompt(self):
        ui = a_screen([item("W1"), item("W2"), item("W3")])
        ui.next_action = lambda it: "work"
        started = []
        ui.start_chain = lambda it, cap: started.append((it, cap))
        ui.command_run("work w2 7")
        self.assertEqual(started, [("W2", "7")])
        self.assertEqual(ui.answers, [], "nothing left over for a later prompt")

    def test_an_unambiguous_prefix_runs_and_a_typo_says_what_it_meant(self):
        ui = a_screen([item("W1")])
        ui.command_run("activ")
        self.assertEqual(ui.pane, "activity")
        ui.command_run("reviwe")
        self.assertIn("did you mean", ui.msg)

    def test_go(self):
        ui = a_screen([item("W1"), item("W2")], pane="runs")
        ui.command_run("go W2")
        self.assertEqual((ui.pane, ui.current()["id"]), ("item", "W2"))

    def test_model_chooses_the_models_the_work_gives_its_chains(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"DFS_RUN_DIR": tmp}):
            ui = a_screen([item("W1")], agent="claude")
            ui.command_run("model")
            self.assertEqual(ui.msg, "models: plan (opus), implement (sonnet), chat (claude's own)")
            ui.command_run("model plan opus")
            ui.command_run("model implement default")
            self.assertEqual(ui.models(), dict(plan="opus", implement="default", chat=""))
            ui.command_run("model plan")
            self.assertEqual(ui.msg, "plan model: opus")
            ui.command_run("model plan none")
            self.assertEqual(ui.models()["plan"], "")
            ui.command_run("model plan --help")
            self.assertIn("not a model name", ui.msg)
            ui.command_run("model review opus")
            self.assertIn("plan or implement", ui.msg)
            self.assertEqual(ui.models(), dict(plan="", implement="default", chat=""))

    def test_model_chat_chooses_the_model_every_chat_runs_on_and_a_task_has_none(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"DFS_RUN_DIR": tmp}):
            ui = a_screen([item("W1")], agent="claude")
            ui.command_run("model chat")
            self.assertEqual(ui.msg, "chat model: (claude's own)")
            ui.command_run("model chat haiku")
            self.assertEqual(ui.models(), dict(plan="", implement="", chat="haiku"))
            ui.command_run("model chat")
            self.assertEqual(ui.msg, "chat model: haiku")
            ui.command_run("model")
            self.assertIn("chat haiku", ui.msg)
            ui.command_run("model chat --help")
            self.assertIn("not a model name", ui.msg)
            for line in ("model W1 chat", "model W1 chat opus"):
                ui.command_run(line)
                self.assertIn("W1 has no chat model of its own", ui.msg)
            self.assertEqual(ui.models()["chat"], "haiku", "a task's try left the instance's choice")
            self.assertEqual(ui.task_models("W1"), dict(plan="", implement=""))
            ui.command_run("model chat none")
            self.assertEqual(ui.models()["chat"], "")

    def tree_text(self, ui):
        """The item pane as drawn, for the task under the cursor."""
        t = TUI.dfs_tree.parse(TREE.split("## Log")[0] + "## Log\n", ui.current()["id"])
        ui.tree_of, ui.status_attr, ui._tree_cache, ui.focus = (lambda task: (t, "", {})), (lambda status: 0), {}, "list"
        look, pair = TUI.look, curses.color_pair
        TUI.look, curses.color_pair = (lambda name: 0), (lambda n: 0)
        try:
            return "\n".join(l[0] for l in ui.lines_tree(100))
        finally:
            TUI.look, curses.color_pair = look, pair

    def test_model_with_a_task_chooses_that_tasks_models_and_the_default_stays(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"DFS_RUN_DIR": tmp}):
            ui = a_screen([item("W1"), item("W2")], agent="claude")
            ui.command_run("model plan opus")
            ui.command_run("model W1")
            self.assertEqual(ui.msg, "W1 models: plan (instance default: opus), implement (instance default: sonnet)")
            ui.command_run("model W1 plan haiku")
            self.assertEqual(ui.task_models("W1"), dict(plan="haiku", implement=""))
            self.assertEqual(ui.task_models("W2"), dict(plan="", implement=""))
            self.assertEqual(ui.models(), dict(plan="opus", implement="", chat=""))      # the instance's default is as it was
            ui.command_run("model w1 plan")
            self.assertEqual(ui.msg, "W1 plan model: haiku")
            ui.command_run("model W1")
            self.assertEqual(ui.msg, "W1 models: plan haiku, implement (instance default: sonnet)")
            self.assertIn("models for this task: plan haiku", self.tree_text(ui))
            ui.command_run("model W2")
            self.assertIn("plan (instance default: opus)", ui.msg)
            ui.sel = 1
            self.assertNotIn("models for this task", self.tree_text(ui))
            ui.command_run("model W1 plan none")
            self.assertEqual(ui.task_models("W1"), dict(plan="", implement=""))
            ui.command_run("model W1 plan --help")
            self.assertIn("not a model name", ui.msg)
            ui.command_run("model W1 review opus")
            self.assertIn("plan or implement", ui.msg)

    def test_model_says_another_agent_reads_its_own_config_and_not_opus_and_sonnet(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"DFS_RUN_DIR": tmp}):
            ui = a_screen([item("W1")], agent="codex")
            ui.command_run("model")
            self.assertEqual(ui.msg, "models: plan (codex's own, not set here), implement (codex's own, not set here), chat (codex's own, not set here)")
            ui.command_run("model plan")
            self.assertEqual(ui.msg, "plan model: (codex's own, not set here)")
            self.assertEqual(ui.model_defaults(), dict(plan="", implement="", chat=""))
            ui.agent = "claude"
            self.assertEqual(ui.model_defaults(), dict(plan="opus", implement="sonnet", chat=""))

    def test_a_confirmation_is_never_answered_for_you(self):
        # `:stop W1 y`-less: K asks, and with only ⏎ typed it must not stop.
        ui = a_screen([item("W1")])
        saved = TUI.dfs_runs.live_for
        TUI.dfs_runs.live_for = lambda it: dict(pid=4242)
        killed = []
        real_kill = TUI.os.killpg
        TUI.os.killpg = lambda pid, sig: killed.append(pid)
        try:
            ui.scr = Keys("\n")
            ui.command_run("stop W1")
        finally:
            TUI.dfs_runs.live_for, TUI.os.killpg = saved, real_kill
        self.assertEqual((killed, ui.msg), ([], "left it running"))


class Undoing(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / "order.md"
        self.real = (TUI.dfs_paths.order, TUI.dfs_order.write_order)
        TUI.dfs_paths.order = lambda: self.path
        TUI.dfs_order.write_order = lambda after: self.path.write_text(
            "\n".join("- " + n for n, _ in after) + "\n")

    def tearDown(self):
        TUI.dfs_paths.order, TUI.dfs_order.write_order = self.real

    def screen(self):
        ui = a_screen([item("W1"), item("W2")])
        ui.reload = lambda note="": None
        return ui

    def test_z_puts_back_what_was_there(self):
        self.path.write_text("- W1\n- W2\n")
        ui = self.screen()
        ui.retree([("W2", 0), ("W1", 0)], ui.current(), "")
        self.assertEqual(self.path.read_text(), "- W2\n- W1\n")
        ui.act(ord("z"))
        self.assertEqual(self.path.read_text(), "- W1\n- W2\n")

    def test_a_file_that_did_not_exist_is_removed_again(self):
        ui = self.screen()
        ui.retree([("W2", 0), ("W1", 0)], ui.current(), "")
        ui.act(ord("z"))
        self.assertFalse(self.path.exists())

    def test_it_refuses_over_somebody_elses_edit(self):
        self.path.write_text("- W1\n- W2\n")
        ui = self.screen()
        ui.retree([("W2", 0), ("W1", 0)], ui.current(), "")
        self.path.write_text("- W2\n- W1\n- W3\n")          # another session
        ui.act(ord("z"))
        self.assertEqual(self.path.read_text(), "- W2\n- W1\n- W3\n")
        self.assertIn("not undone", ui.msg)


class HiddenFromGit(unittest.TestCase):
    """Roadmap parts git will not add show in the header, and their rules under `h`."""
    FOUND = [dict(path=".dfs/", source=".gitignore", line="1", pattern=".*")]

    def test_the_header_says_git_hides_the_roadmap(self):
        self.assertEqual(TUI.header_warn((2, 0), self.FOUND), "git hides .dfs 2 uncommitted ")
        self.assertEqual(TUI.header_warn((2, 1), []), "1 staged ")

    def test_the_activity_pane_names_the_rule(self):
        look = TUI.look
        TUI.look = lambda name: 0
        try:
            ui = a_screen([], hidden=self.FOUND, events=[])
            text = "\n".join(t for t, _ in ui.lines_activity(80))
        finally:
            TUI.look = look
        self.assertIn("hidden from git", text)
        self.assertIn(".gitignore:1  .*   hides .dfs/", text)


class TheTreeCacheSeesANewLogEntry(unittest.TestCase):
    """A log entry goes to `<task>.log.md` and leaves the task file alone, so the cached tree
    must be keyed on the log file too, or the item pane keeps its old raises."""

    def test_an_entry_appended_to_the_log_file_shows_at_the_next_read(self):
        root = Path(tempfile.mkdtemp())
        (root / ".dfs" / "items").mkdir(parents=True)
        (root / ".dfs" / "ROADMAP.md").write_text("# Roadmap\n")
        (root / ".dfs" / "items" / "W1.md").write_text(
            "# W1 · sample\n\n## Goal\n\nMake it work.\n\n## Tree\n\n"
            "### W1.1 · step 1\nStatus: open\nApproach: a\n")
        work_root = TUI.dfs_paths.work_root
        TUI.dfs_paths.work_root = lambda: root
        try:
            ui = a_screen([item("W1")], _tree_cache={})
            first = ui.tree_of("W1")[0]
            self.assertEqual(first["log"], [])
            TUI.dfs_tree.append_log("W1", "raise", ["W1.1"], "which one?")
            self.assertNotIn("which one?", (root / ".dfs" / "items" / "W1.md").read_text())
            again = ui.tree_of("W1")[0]
            self.assertEqual([e["kind"] for e in again["log"]], ["raise"])
            self.assertEqual(len(TUI.dfs_tree.open_raises(again)), 1)
        finally:
            TUI.dfs_paths.work_root = work_root
            shutil.rmtree(root, ignore_errors=True)


class TheTaskLogPane(unittest.TestCase):
    def pane(self, *entries):
        look, pair = TUI.look, curses.color_pair
        TUI.look, curses.color_pair = (lambda name: 0), (lambda n: 0)
        try:
            ui = a_screen([item("W1")], data={"items": [item("W1")], "entries": [
                dict(id=i, type=t, target="W1", disp=d, body="") for i, t, d in entries]})
            return "\n".join(t for t, _ in ui.lines_reglog(80, item("W1")))
        finally:
            TUI.look, curses.color_pair = look, pair

    def test_a_raise_the_tool_settled_is_not_shown_open(self):
        raised = ("2026-01-01T00:00:00Z", "RAISE", "")
        self.assertIn("open, needs you", self.pane(raised))
        self.assertNotIn("open, needs you", self.pane(
            raised, ("2026-01-01T00:01:00Z", "SETTLED", "2026-01-01T00:00:00Z")))
        self.assertNotIn("open, needs you", self.pane(
            raised, ("2026-01-01T00:01:00Z", "ANSWER", "2026-01-01T00:00:00Z")))


class TheActivityLog(unittest.TestCase):
    def test_a_started_chain_and_a_stopped_work_are_recorded(self):
        ui = a_screen([item("W1")], work_on=True, work_until=0.0,
                      work_note="")
        ui.work_off("W1: failed")
        kinds = [(k, t) for _, k, t in ui.events]
        self.assertIn(("stop", "work off — W1: failed"), kinds)

    def test_a_test_screen_writes_no_file_and_rings_no_bell(self):
        ui = a_screen([])
        self.assertFalse(ui.real)
        ui.event("run", "$ x")
        ui.notify("x")                       # would raise without initscr if it rang

    def test_lines_carry_the_day_and_the_time(self):
        ui = a_screen([])
        ui.events = [(0.0, "run", "$ run.sh W1 5")]
        lines = [t for t, _ in ui.activity_lines(60)]
        self.assertTrue(lines[0][:3].isalpha(), lines)
        self.assertRegex(lines[1], r"^\d\d:\d\d ")
        self.assertTrue(lines[1].endswith(" $ run.sh W1 5"), lines[1])

    def test_the_file_is_read_back(self):
        import tempfile
        f = Path(tempfile.mkdtemp()) / "activity.log"
        f.write_text("100\trun\t$ a\nnot a line\n200\tstop\twork off — x\n")
        self.assertEqual(TUI.read_activity(str(f)),
                         [(100.0, "run", "$ a"), (200.0, "stop", "work off — x")])


class TheAgentIsRemembered(unittest.TestCase):
    """`x`'s choice outlives the screen: the next one launches the same agent."""

    def test_the_file_is_read_back(self):
        import tempfile
        f = Path(tempfile.mkdtemp()) / "agent"
        self.assertEqual(TUI.read_agent(str(f)), "claude")      # no file yet
        f.write_text("kiro\n")
        self.assertEqual(TUI.read_agent(str(f)), "kiro")
        f.write_text("gemini\n")                               # one we do not run
        self.assertEqual(TUI.read_agent(str(f)), "claude")

    def test_x_writes_what_the_next_screen_reads(self):
        import os
        import tempfile
        root = tempfile.mkdtemp()
        old = (TUI.dfs_runs.run_root, TUI.dfs_runs.ensure_run_root)
        TUI.dfs_runs.run_root = TUI.dfs_runs.ensure_run_root = lambda: root
        try:
            ui = a_screen([])
            ui.real, ui.agent, ui.pane = True, "claude", "item"
            ui.act(ord("x"))
            self.assertEqual(ui.agent, "codex")
            self.assertEqual(TUI.read_agent(TUI.agent_file()), "codex")
            self.assertTrue(os.path.exists(os.path.join(root, "agent")))
        finally:
            TUI.dfs_runs.run_root, TUI.dfs_runs.ensure_run_root = old


class Ringing(unittest.TestCase):
    """The bell is for the ends the work exists to bring back, and nothing else."""

    def setUp(self):
        import os
        import tempfile
        self.rang = []
        self.saved = (TUI.curses.beep, TUI.dfs_runs.ensure_run_root,
                      os.environ.get("DFS_NOTIFY"))
        TUI.curses.beep = lambda: self.rang.append(1)
        tmp = tempfile.mkdtemp()
        self.log = Path(tmp) / "activity.log"
        TUI.dfs_runs.ensure_run_root = lambda: tmp
        os.environ.pop("DFS_NOTIFY", None)

    def tearDown(self):
        import os
        TUI.curses.beep, TUI.dfs_runs.ensure_run_root, notify = self.saved
        if notify is None:
            os.environ.pop("DFS_NOTIFY", None)
        else:
            os.environ["DFS_NOTIFY"] = notify

    def screen(self):
        return a_screen([item("W1")], real=True, work_on=True,
                        work_until=0.0, work_note="")

    def test_a_work_that_stopped_itself_rings_and_is_written_down(self):
        self.screen().work_off("W1: failed")
        self.assertEqual(self.rang, [1])
        self.assertIn("work off — W1: failed", self.log.read_text())

    def test_a_work_stopped_by_hand_does_not(self):
        self.screen().work_off("stopped by hand")
        self.assertEqual(self.rang, [])

    def test_a_chain_ending_rings(self):
        ui = self.screen()
        ui.chain_ended(dict(item="W1", rc="0"))
        self.assertEqual(self.rang, [1])
        self.assertEqual(ui.events[-1][1], "done")

    def test_off_is_off(self):
        import os
        os.environ["DFS_NOTIFY"] = "off"
        self.screen().work_off("W1: failed")
        self.assertEqual(self.rang, [])


class ThePlan(unittest.TestCase):
    def test_the_first_is_the_pin_else_next_and_held_items_say_by_what(self):
        items = [item("W1"), dict(item("W2"), blocked_by="W1"), item("W3"),
                 dict(item("W4", status="blocked"))]
        ui = a_screen(items, work_next="W3")
        ui.data["next_item"] = "W1"
        text = "\n".join(t for t, _ in ui.lines_plan(100))
        self.assertLess(text.index("W3"), text.index("W1"))
        self.assertIn("a raise above it, on W1", text)
        self.assertIn("waiting on your answer: W4", text)

    def test_a_pinned_draft_is_the_first_and_another_draft_says_it_is_one(self):
        items = [item("W7"), dict(item("W9"), draft=1), dict(item("W8"), draft=1)]
        ui = a_screen(items, work_next="W9")
        ui.data["next_item"] = "W7"
        text = "\n".join(t for t, _ in ui.lines_plan(100))
        self.assertLess(text.index("W9"), text.index("W7"))
        self.assertIn("pinned", text.split("held back")[0])
        held = text.split("held back")[1]
        self.assertIn("W8", held)
        self.assertIn("a draft: the work passes it over", held)
        self.assertNotIn("fence", text)
        self.assertNotIn("W9", held)

    def test_one_answer_to_which_task_the_work_takes_next(self):
        # The header's `next`, the plan's first line and the chain the work starts all
        # read `work_target`: the pin while it is open, else the order's answer.
        items = [item("W1"), item("W3"), item("W5", status="done")]
        ui = a_screen(items, work_next="W3")
        ui.data["next_item"] = "W1"
        self.assertEqual(ui.work_target(), "W3")
        ui.work_next = "W5"             # a pin on a finished task is no pin
        self.assertEqual(ui.work_target(), "W1")
        self.assertEqual(ui.work_next, "W5", "reading the target does not drop the pin")
        ui.work_next = None
        self.assertEqual(ui.work_target(), "W1")


class TheKeysPane(unittest.TestCase):
    def test_every_key_act_answers_to_is_listed(self):
        # ⚠️ The drift guard: `act` is where a key exists, `KEYS` is where it is
        # seen, and a key in one and not the other is a key nobody finds.
        src = inspect.getsource(TUI.UI.act)
        handled = set(re.findall(r'ord\("(.)"\)', src))
        listed = set()
        for _, label, _, _, _ in TUI.KEYS:
            listed.update(" " if t == "space" else t for t in label.split())
        listed |= {chr(c) for c in TUI.KEY_ALIASES}
        missing = {k for k in handled if k not in listed}
        self.assertEqual(missing, set(), "keys `act` takes that `?` does not list")

    def test_an_alias_is_the_key_it_stands_for(self):
        ui = a_screen([item("W1")])
        moved = []
        ui.reorder = moved.append
        ui.reparent = lambda step: moved.append(("branch", step))
        for ch in "-=+<>":
            ui.act(ord(ch))
        self.assertEqual(moved, [-1, 1, 1, ("branch", -1), ("branch", 1)])

    def test_where_you_were_comes_first(self):
        ui = a_screen([item("W1")], keys_from=("runs", "list"))
        self.assertEqual(ui.key_rows()[0][0], "runs")
        ui.keys_from = ("item", "tree")
        self.assertEqual(ui.key_rows()[0][0], "tree")

    def test_question_mark_opens_and_esc_goes_back_where_it_was(self):
        ui = a_screen([item("W1")], pane="todo")
        ui.act(ord("?"))
        self.assertEqual(ui.pane, "keys")
        ui.act(27)
        self.assertEqual(ui.pane, "todo")

    def test_enter_presses_the_key_in_its_own_pane(self):
        ui = a_screen([item("W1")], pane="todo")
        ui.act(ord("?"))
        ui.key_sel = next(i for i, k in enumerate(ui.key_rows())
                          if k[0] == "panes" and k[1] == "3")
        ui.act(10)
        self.assertEqual(ui.pane, "reglog", "3 opens the task log")

    def test_a_list_key_pressed_from_another_pane_is_pressed_on_the_list(self):
        ui = a_screen([item("W1")], pane="runs")
        pinned = []
        ui.work_pin = pinned.append
        ui.act(ord("?"))
        ui.key_sel = next(i for i, k in enumerate(ui.key_rows()) if k[1] == "n")
        ui.act(10)
        self.assertEqual((ui.pane, [p["id"] for p in pinned]), ("item", ["W1"]))

    def test_the_footer_keeps_question_mark_when_it_narrows(self):
        # and gives up `: command` before it
        ui = a_screen([item("W1")])
        ui.next_action = lambda it: "work"
        ui.live = lambda mode="work": []
        ui.work_on = False
        for w in (200, 60, 30, 10):
            self.assertIn("? keys", ui.footer(w), w)
            self.assertTrue(ui.footer(w).endswith("q quit"), w)

    def test_the_stop_work_label_is_drawn_red_and_the_others_in_the_chrome_colour(self):
        pair, look, bold = curses.color_pair, TUI.look, curses.A_BOLD
        curses.color_pair = lambda n: n << 8
        self.addCleanup(setattr, curses, "color_pair", pair)
        for working in (True, False):
            ui = a_screen([item("W1")], work_on=working)
            ui.footer = lambda w: "⏎ run · w stop after run · q quit"
            drawn = []
            ui.puts = lambda y, x, parts: drawn.extend(parts) or x
            ui.draw_footer(0, 80)
            attrs = dict(drawn)
            self.assertEqual(attrs["stop after run"] == (1 << 8) | bold, working)
            self.assertEqual(attrs["quit"], look("chrome"))


class TheCursorIsParked(unittest.TestCase):
    def test_on_a_panes_cursor_row_when_it_is_on_screen(self):
        ui = a_screen([item("W1")], pane="runs", _sel_row=5, scroll=2, _list_y=4)
        self.assertEqual(ui.cursor_y(body_top=10, body_h=8), 13)

    def test_on_the_selected_item_otherwise(self):
        ui = a_screen([item("W1")], _list_y=4)
        self.assertEqual(ui.cursor_y(body_top=10, body_h=8), 4)

    def test_nowhere_in_particular_on_a_pane_with_no_cursor(self):
        ui = a_screen([item("W1")], pane="reglog", _list_y=4)
        self.assertIsNone(ui.cursor_y(body_top=10, body_h=8))


class ARuleKeepsItsNameAndItsTag(unittest.TestCase):
    """The pinned rule's name (task, status, sessions) must not run into the "n-m of N" tag."""

    def drawn(self, width, title, tag):
        ui = a_screen([item("W1")])
        cells = {}
        ui.put = lambda y, x, text, attr=0: cells.update({x: text})
        real = TUI.look
        TUI.look = lambda name: 0
        try:
            ui.rule(3, 0, width, title, tag)
        finally:
            TUI.look = real
        return cells

    def test_a_name_that_fits_is_drawn_whole(self):
        cells = self.drawn(60, "tree · W1 · open · 0 since you spoke", "1–18 of 50")
        self.assertEqual(cells[2], " tree · W1 · open · 0 since you spoke ")

    def test_a_name_that_would_meet_the_tag_is_clipped_before_it(self):
        title, tag = "tree · W1310 · blocked · 12 since you spoke", "415–432 of 432"
        cells = self.drawn(58, title, tag)
        tag_at = 58 - len(tag) - 2
        self.assertLessEqual(2 + len(cells[2]), tag_at, "the name ends before the tag starts")
        self.assertTrue(cells[2].endswith("… "), "and says it was cut")
        self.assertEqual(cells[tag_at], tag)

    def test_a_rule_with_no_tag_keeps_its_title_inside_its_width(self):
        # The input prompt's, `live ·` and `activity` rules pass no tag.
        for width in (20, 30):
            title = "live · W1310 · work session 12 of 15"
            cells = self.drawn(width, title, "")
            self.assertLessEqual(2 + len(cells[2]), width, "the title stays inside the rule")
            self.assertTrue(cells[2].endswith("… "), "and says it was cut")
        self.assertEqual(self.drawn(30, "activity", "")[2], " activity ")


class TheCapIsANumber(unittest.TestCase):
    def test_enter_starts_a_chain_only_on_a_whole_number_of_sessions(self):
        # "" is what an Esc'd prompt returns; "\x1b" is what it used to hand over.
        for typed, started in (("5", ["5"]), ("12", ["12"]), ("", []),
                               ("\x1b", []), ("abc", []), ("0", [])):
            ui = a_screen([item("W1")])
            ui.next_action = lambda it: "work"
            ui.prompt = lambda label, default="": typed
            got = []
            ui.start_chain = lambda it, cap: got.append(cap)
            ui.act(10)
            self.assertEqual(got, started, repr(typed))


class StartingAChainSaysTheCommand(unittest.TestCase):
    def test_the_message_is_the_runner_line(self):
        import tempfile
        tmp = tempfile.mkdtemp()
        saved = (TUI.dfs_runs.live_for, TUI.dfs_runs.ensure_run_root,
                 TUI.subprocess.Popen)

        class Proc:
            pid = 4242

        TUI.dfs_runs.live_for = lambda item: None
        TUI.dfs_runs.ensure_run_root = lambda: tmp
        TUI.subprocess.Popen = lambda *a, **k: Proc()
        try:
            ui = a_screen([item("W1")], agent="claude")
            ui.reload = lambda note="": None
            ui.start_chain("W1", "5")
        finally:
            (TUI.dfs_runs.live_for, TUI.dfs_runs.ensure_run_root,
             TUI.subprocess.Popen) = saved
        self.assertTrue(ui.msg.startswith("$ %s W1 5" % TUI.RUNNER), ui.msg)
        self.assertIn("pid 4242", ui.msg)


class KeepInView(unittest.TestCase):
    """The scroll that follows the cursor's row, and what is under it."""

    def test_a_row_above_the_fold_is_scrolled_to(self):
        self.assertEqual(TUI.keep_in_view(10, 4, 4, 20), 4)

    def test_a_single_line_row_below_the_fold_lands_on_the_last_line(self):
        self.assertEqual(TUI.keep_in_view(0, 25, 25, 20), 6)

    def test_an_expanded_row_brings_its_whole_block_up(self):
        # Header at 15 of a 20-line pane, block to 29: the header alone was in view,
        # so opening the bottom node showed none of what it said.
        self.assertEqual(TUI.keep_in_view(0, 15, 29, 20), 10)

    def test_a_block_taller_than_the_pane_opens_at_its_header(self):
        self.assertEqual(TUI.keep_in_view(0, 15, 80, 20), 15)

    def test_a_block_already_in_view_does_not_move(self):
        self.assertEqual(TUI.keep_in_view(5, 8, 20, 20), 5)


TREE = """# W1 · the thing

## Goal

The thing.

## Tree

""" + "".join("""### W1.%d · step %d
Status: confirmed
Determination: step %d is done.

""" % (n, n, n) for n in range(1, 13)) + """## Log
"""


class TheTreeKeepsItsExpandedNodeInView(unittest.TestCase):
    def screen(self, open_key):
        ui = a_screen([item("W1")], pane="item", focus="tree", tree_open=set())
        ui.tree_of = lambda task: (TUI.dfs_tree.parse(TREE, "W1"), "", {})
        ui.status_attr = lambda status: 0
        ui._tree_cache = {}
        rows = TUI.tree_entries(TUI.dfs_tree.parse(TREE, "W1"), ui.tree_folded)
        ui.tree_item = "W1"
        bottom = max(n for n, r in enumerate(rows) if r["kind"] not in ("section", "raise"))
        ui.tree_sel = bottom
        if open_key:
            ui.tree_open = {rows[bottom]["key"]}
        return ui

    def test_the_cursor_row_ends_where_its_detail_ends(self):
        closed, opened = self.screen(False), self.screen(True)
        lines_closed = closed.lines_tree(80)
        lines_open = opened.lines_tree(80)
        # A closed node is its row and the one line of what it concluded.
        self.assertEqual(closed._sel_end, closed._sel_row + 1)
        self.assertGreater(opened._sel_end, opened._sel_row + 2)
        # The bottom node's block is the last thing in the pane, bar any section after.
        self.assertGreaterEqual(len(lines_open) - 1, opened._sel_end)
        text = [l[0] for l in lines_open[opened._sel_row:opened._sel_end + 1]]
        self.assertTrue(any("step 12 is done" in t for t in text), text)

    def test_opening_the_bottom_node_scrolls_its_detail_into_view(self):
        ui = self.screen(True)
        lines = ui.lines_tree(80)
        body_h = 12
        scroll = TUI.keep_in_view(0, ui._sel_row, ui._sel_end, body_h)
        shown = [l[0] for l in lines[scroll:scroll + body_h]]
        self.assertTrue(any("step 12 is done" in t for t in shown), shown)
        self.assertTrue(any(t.startswith(">") for t in shown), shown)


class TheNodePanel(unittest.TestCase):
    def test_it_replaces_the_activity_column_only_while_the_tree_has_the_keys(self):
        tree_ui = a_screen([item("W1")], pane="item", focus="tree")
        list_ui = a_screen([item("W1")], pane="item", focus="list")
        self.assertGreater(tree_ui.side_w(120), 0)
        self.assertEqual(tree_ui.side_w(NARROW := TUI.NODE_AT - 1), 0)
        self.assertEqual(list_ui.side_w(120), 0, "the activity column waits for SIDE_AT")
        self.assertGreater(list_ui.side_w(TUI.SIDE_AT), 0)

    def test_a_node_scrolls_to_the_top_when_the_cursor_moves_to_another(self):
        ui = a_screen([item("W1")], pane="item", focus="tree")
        ui.card_panel = True
        ui.act(4)
        self.assertEqual(ui.card_scroll, 6)
        ui.act(21)
        self.assertEqual(ui.card_scroll, 0)


class ARaiseWithAnAnswerPage(unittest.TestCase):
    """The tree marks a raise that names `Answer with:` a page, and `a` opens the page, not $EDITOR."""
    LOG = "- 2026-01-01T00:00:00Z · raise · W1.1\n  Which?\n%s\n"

    def screen(self, tail, web=True, exists=True):
        text = TREE.split("## Log")[0] + "## Log\n\n" + self.LOG % tail
        t = TUI.dfs_tree.parse(text, "W1")
        ui = a_screen([item("W1")], pane="item", focus="tree")
        ui.tree_of = lambda task: (t, "", {})
        ui.status_attr = lambda status: 0
        ui._tree_cache = {}
        ui.tree_item = "W1"
        ui.tree_flagged = False
        ui.tree_sel = next(n for n, r in enumerate(ui.tree_rows()) if r.get("raises"))
        ui.web = object() if web else None
        page = type("Page", (), {"exists": lambda self: exists})()
        real = TUI.dfs_paths.artefact_file
        TUI.dfs_paths.artefact_file = lambda name: page
        self.addCleanup(setattr, TUI.dfs_paths, "artefact_file", real)
        ui.opened, ui.edited = [], []
        ui.open_artefact = ui.opened.append
        ui.compose = lambda frame: ui.edited.append(frame) or ""
        return ui

    def drawn(self, ui):
        look, pair = TUI.look, curses.color_pair
        TUI.look, curses.color_pair = (lambda name: 0), (lambda n: 0)
        try:
            return "\n".join(l[0] for l in ui.lines_tree(100))
        finally:
            TUI.look, curses.color_pair = look, pair

    def test_the_row_is_marked_and_a_plain_raise_is_not(self):
        self.assertIn("answer page", self.drawn(self.screen("Answer with: .dfs/artefacts/c0ffee.html")))
        self.assertNotIn("answer page", self.drawn(self.screen("Answer in words.")))

    def test_a_opens_the_page_and_leaves_the_editor_alone(self):
        ui = self.screen("Answer with: .dfs/artefacts/c0ffee.html")
        ui.tree_answer("W1")
        self.assertEqual([a["name"] for a in ui.opened], ["c0ffee.html"])
        self.assertEqual(ui.edited, [])

    def test_a_with_the_web_page_off_answers_in_the_editor(self):
        ui = self.screen("Answer with: .dfs/artefacts/c0ffee.html", web=False)
        ui.tree_answer("W1")
        self.assertEqual((ui.opened, len(ui.edited)), ([], 1))
        self.assertIn("web page is off", "\n".join(ui.edited[0]))

    def test_a_with_the_page_file_missing_answers_in_the_editor(self):
        ui = self.screen("Answer with: .dfs/artefacts/c0ffee.html", exists=False)
        ui.tree_answer("W1")
        self.assertEqual((ui.opened, len(ui.edited)), ([], 1))
        self.assertIn("c0ffee.html is not in", "\n".join(ui.edited[0]))

    def test_a_raise_without_a_page_still_opens_the_editor(self):
        ui = self.screen("Answer in words.")
        ui.tree_answer("W1")
        self.assertEqual((ui.opened, len(ui.edited)), ([], 1))


class TheTerminalAnswersAsTheAuthor(unittest.TestCase):
    """What the author types in the terminal is logged `by=author`."""

    def test_answer_correct_and_accept_calls_pass_by_author(self):
        src = (HERE / "tui.py").read_text()
        for call in ('"answer", [r["ts"]], body', '"correct", [nid], body', '"accept"'):
            i = src.index("dfs_tree.append_log(item, %s" % call)
            self.assertIn('by="author")', src[i:src.index("\n", i)], call)

    def test_an_answer_typed_in_the_editor_writes_the_authors_mark(self):
        ui = ARaiseWithAnAnswerPage().screen("Answer in words.")
        ui.compose = lambda frame: "go ahead"
        ui.reload = lambda: None
        ui.event = lambda *a: ""
        with mock.patch.object(TUI.dfs_tree, "append_log") as log:
            ui.tree_answer("W1")
        log.assert_called_once_with("W1", "answer", ["2026-01-01T00:00:00Z"], "go ahead", by="author")


class AddingABreakAsks(unittest.TestCase):
    def screen(self, had, answers):
        ui = a_screen([dict(item("W2"), depth=0)], answers=list(answers))
        ui.nodes = lambda: []
        wrote = []
        ui.retree = lambda after, it, refusal: wrote.append(after) or after is not None
        ui.said = lambda it, did: None
        self.saved = (TUI.dfs_order.has_break_after, TUI.dfs_order.break_toggled)
        TUI.dfs_order.has_break_after = lambda nodes, i: had
        TUI.dfs_order.break_toggled = lambda nodes, i: "tree"
        self.addCleanup(lambda: (setattr(TUI.dfs_order, "has_break_after", self.saved[0]),
                                 setattr(TUI.dfs_order, "break_toggled", self.saved[1])))
        return ui, wrote

    def test_adding_one_needs_a_yes(self):
        ui, wrote = self.screen(False, ["y"])
        ui.toggle_break()
        self.assertEqual(wrote, ["tree"])

    def test_anything_else_adds_nothing(self):
        for answer in ("", "n", "x"):
            ui, wrote = self.screen(False, [answer])
            ui.toggle_break()
            self.assertEqual((wrote, ui.msg), ([], "no break added"))

    def test_taking_one_away_does_not_ask(self):
        ui, wrote = self.screen(True, [])
        ui.toggle_break()
        self.assertEqual(wrote, ["tree"])


class LOpensTheLastRunAtItsEnd(unittest.TestCase):
    def test_l_reads_the_selected_items_newest_run_from_the_bottom(self):
        runs = [dict(path="/r/b/console.log", item="W2", run={"live": False}),
                dict(path="/r/a/console.log", item="W1", run={"live": False}),
                dict(path="/r/c/console.log", item="W1", run={"live": False})]
        saved = TUI.discover_runs
        TUI.discover_runs = lambda: list(runs)
        try:
            ui = a_screen([item("W1"), item("W2")])
            ui.act(ord("l"))
        finally:
            TUI.discover_runs = saved
        self.assertEqual((ui.pane, ui.open_run["path"]), ("agentlog", "/r/a/console.log"))
        self.assertEqual(ui.scroll, 10 ** 6, "the clamp in draw lands it on the last line")
        ui.act(27)
        self.assertEqual(ui.pane, "item", "esc goes back to the item, not a list it skipped")

    def test_a_run_picked_from_the_list_opens_at_the_bottom_too(self):
        ui = a_screen([item("W1")], pane="runs", run_sel=0,
                      runs=[dict(path="/r/a/console.log", item="W1", run={"live": False})])
        ui.act(10)
        self.assertEqual((ui.pane, ui.scroll), ("agentlog", 10 ** 6))
        ui.act(27)
        self.assertEqual(ui.pane, "runs")


def a_chat(scope, ended=False, **kw):
    return dict(dict(scope=scope, role="agent", last="hello", updated=1, live=False,
                     busy=False, agent="claude", ended=ended), **kw)


class TheChatsMenu(unittest.TestCase):
    def screen(self, chats, **kw):
        import chat as dfs_chat
        patch = mock.patch.object(dfs_chat.Chats, "list", lambda self: list(chats))
        patch.start()
        self.addCleanup(patch.stop)
        ui = a_screen([item("W1"), item("W2")], **kw)
        ui.chat_cache = (0, [])
        return ui

    def test_t_opens_the_pane_and_esc_closes_it(self):
        ui = self.screen([a_chat("W1")])
        ui.act(ord("T"))
        self.assertEqual(ui.pane, "chats")
        ui.act(27)
        self.assertEqual(ui.pane, "item")

    def test_the_chats_in_progress_come_before_the_archived_ones(self):
        ui = self.screen([a_chat("W1", ended=True), a_chat("project"), a_chat("W2")])
        self.assertEqual([c["scope"] for c in ui.chat_rows()], ["project", "W2", "W1"])
        text = [t for t, _ in ui.lines_chats(80)]
        self.assertIn("chats — 2 in progress, 1 archived", text[0])
        self.assertLess(text.index("archived"), next(i for i, t in enumerate(text) if " W1 " in t))

    def test_a_row_says_the_chats_state_and_its_last_message(self):
        ui = self.screen([a_chat("W2", live=True, last="the plan"), a_chat("W1", busy=True, role="you", last="go")])
        rows = [t for t, _ in ui.lines_chats(80)]
        self.assertTrue(any("W2" in t and "● open" in t and "the plan" in t for t in rows))
        self.assertTrue(any("W1" in t and "answering" in t and "you: go" in t for t in rows))

    def test_a_row_shows_how_full_the_chat_is_and_marks_the_checkpoint(self):
        ui = self.screen([a_chat("W2", context=dict(percent=42.0, tokens=84_000, window=200_000, text="context 84k of 200k (42%)", warn=False)),
                          a_chat("W1", context=dict(percent=75.0, tokens=150_000, window=200_000, text="context 150k of 200k (75%)", warn=True)),
                          a_chat("W3", context=None)])
        rows = [t for t, _ in ui.lines_chats(100)]
        self.assertTrue(any("W2" in t and "  context 84k of 200k (42%)  hello" in t and "!" not in t for t in rows))
        self.assertTrue(any("W1" in t and "! context 150k of 200k (75%)" in t for t in rows))
        self.assertTrue(any("W3" in t and "context" not in t for t in rows))

    def test_an_empty_list_says_how_to_start_a_chat(self):
        ui = self.screen([])
        self.assertTrue(any("no conversation yet" in t for t, _ in ui.lines_chats(80)))
        ui.pane = "chats"
        ui.act(10)
        self.assertIn("no conversation", ui.msg)

    def test_enter_opens_the_chat_under_the_cursor(self):
        ui = self.screen([a_chat("W1"), a_chat("W2")])
        opened = []
        ui.open_chat = lambda scope, **kw: opened.append(scope)
        ui.act(ord("T"))
        ui.act(ord("j"))
        ui.act(10)
        self.assertEqual(opened, ["W2"])
        self.assertEqual(ui.pane, "chats", "back from the chat, the menu is still where it was")

    def test_enter_on_an_archived_project_chat_does_not_clear_it(self):
        import chat as dfs_chat
        ui = self.screen([a_chat("project", ended=True)])
        cleared = []
        ui.start_chat = lambda scope: mock.Mock(attach=lambda idle=None: True)
        ui.reload = lambda: None
        ui.scr = mock.Mock()
        with mock.patch.object(dfs_chat.Chats, "state", lambda self, scope: {"ended": True}), \
                mock.patch.object(dfs_chat.Chats, "check", lambda self, scope: None), \
                mock.patch.object(dfs_chat.Chats, "clear", lambda self, scope: cleared.append(scope)), \
                mock.patch.object(TUI.curses, "def_prog_mode", create=True), \
                mock.patch.object(TUI.curses, "endwin", create=True), \
                mock.patch.object(TUI.curses, "reset_prog_mode", create=True):
            ui.act(ord("T"))
            ui.act(10)
        self.assertEqual(cleared, [], "Enter opens the archived project chat; only C starts a new one")

    def test_e_on_an_archived_chat_says_so_and_does_not_ask(self):
        ui = self.screen([a_chat("W1", ended=True)])
        asked = []
        ui.prompt = lambda *a: asked.append(a) or "y"
        ui.act(ord("T"))
        ui.act(ord("E"))
        self.assertEqual(asked, [])
        self.assertIn("already archived", ui.msg)

    def test_e_archives_the_chat_under_the_cursor_not_the_item(self):
        ui = self.screen([a_chat("W2"), a_chat("W1")], sel=0)
        ended = []
        ui.end_chat = ended.append
        ui.act(ord("T"))
        ui.act(ord("j"))
        ui.act(ord("E"))
        self.assertEqual(ended, ["W1"])

    def test_u_unarchives_the_archived_chat_under_the_cursor_after_asking(self):
        ui = self.screen([a_chat("W2"), a_chat("W1", ended=True)], sel=0)
        back = []
        ui.unarchive_chat = back.append
        ui.act(ord("T"))
        ui.act(ord("j"))
        ui.act(ord("U"))
        self.assertEqual(back, ["W1"])

    def test_u_on_a_chat_in_progress_says_so_and_does_not_ask(self):
        ui = self.screen([a_chat("W1")])
        asked = []
        ui.prompt = lambda *a: asked.append(a) or "y"
        ui.act(ord("T"))
        ui.act(ord("U"))
        self.assertEqual(asked, [])
        self.assertIn("not archived", ui.msg)

    def test_unarchive_chat_asks_then_calls_the_chat_and_a_no_leaves_it_archived(self):
        import chat as dfs_chat
        ui = self.screen([a_chat("W1", ended=True)])
        with mock.patch.object(dfs_chat.Chats, "sid", lambda self, scope: "s1"), \
                mock.patch.object(dfs_chat.Chats, "unarchive") as un:
            ui.prompt = lambda *a: "n"
            ui.unarchive_chat("W1")
            self.assertEqual(un.call_count, 0)
            self.assertIn("left archived", ui.msg)
            ui.prompt = lambda *a: "y"
            ui.unarchive_chat("W1")
            un.assert_called_once_with("W1")

    def test_m_compacts_the_chat_under_the_cursor_after_asking(self):
        import chat as dfs_chat
        ui = self.screen([a_chat("W2"), a_chat("W1")], sel=0)
        with mock.patch.object(dfs_chat.Chats, "sid", lambda self, scope: "s1"), \
                mock.patch.object(dfs_chat.Chats, "compact") as co:
            ui.prompt = lambda *a: "n"
            ui.act(ord("T"))
            ui.act(ord("j"))
            ui.act(ord("m"))
            self.assertEqual(co.call_count, 0)
            self.assertIn("left as it is", ui.msg)
            ui.prompt = lambda *a: "y"
            ui.act(ord("m"))
            co.assert_called_once_with("W1")

    def test_a_chat_that_cannot_compact_says_why(self):
        import chat as dfs_chat
        ui = self.screen([a_chat("W1")])
        with mock.patch.object(dfs_chat.Chats, "sid", lambda self, scope: "s1"), \
                mock.patch.object(dfs_chat.Chats, "compact", side_effect=ValueError("kiro cannot compact a chat from here")):
            ui.prompt = lambda *a: "y"
            ui.compact_chat("W1")
            self.assertIn("not compacted: kiro cannot", ui.msg)

    def test_the_cursor_stays_on_its_chat_when_the_list_moves(self):
        chats = [a_chat("W1"), a_chat("W2")]
        ui = self.screen(chats)
        ui.chat_rows(fresh=True)
        ui.chat_sel = 1
        chats.insert(0, a_chat("project"))
        ui.chat_rows(fresh=True)
        self.assertEqual(ui.chat_rows()[ui.chat_sel]["scope"], "W2")

    def test_slash_searches_the_chats(self):
        ui = self.screen([a_chat("W1", last="apple"), a_chat("W2", last="pear")], pane="chats")
        rows, at, land = ui.search_space()
        self.assertEqual(at, 0)
        self.assertIn("pear", rows[1])
        land(1)
        self.assertEqual(ui.chat_sel, 1)

    def test_the_footer_names_the_menus_keys(self):
        ui = self.screen([a_chat("W1")], pane="chats")
        ui.next_action = lambda it: "work"
        ui.live = lambda mode="work": []
        ui.work_on = False
        self.assertIn("E archive", ui.footer(200))
        self.assertIn("N name", ui.footer(200))

    def test_a_titled_chat_shows_its_title_before_its_last_message_and_slash_finds_it_by_it(self):
        ui = self.screen([a_chat("W1", title="Find the flaky test", last="apple"), a_chat("W2", last="pear")], pane="chats")
        rows = [t for t, _ in ui.lines_chats(100)]
        self.assertTrue(any(" W1 " in t and "[Find the flaky test] apple" in t for t in rows))
        self.assertFalse(any(" W2 " in t and "[" in t for t in rows), "a chat with no title has no brackets")
        found, _, _ = ui.search_space()
        self.assertIn("flaky", found[0])

    def test_o_starts_another_chat_on_the_task_of_the_chat_under_the_cursor(self):
        import chat as dfs_chat
        ui = self.screen([a_chat("W1"), a_chat("W2_2")], pane="chats")
        added, opened = [], []
        ui.open_chat = lambda scope, renew=True: opened.append(scope)
        with mock.patch.object(dfs_chat.Chats, "add", lambda self, task: (added.append(task), dict(scope=task + "_3"))[1]):
            ui.chat_sel = 1
            ui.act(ord("O"))
        self.assertEqual((added, opened), (["W2"], ["W2_3"]), "the task part of the chat's key, not the key")

    def test_o_in_an_empty_chats_pane_starts_nothing(self):
        import chat as dfs_chat
        ui = self.screen([], pane="chats")
        added = []
        ui.open_chat = lambda scope, renew=True: added.append(scope)
        with mock.patch.object(dfs_chat.Chats, "add", lambda self, task: added.append(task)):
            ui.act(ord("O"))
        self.assertEqual(added, [])
        self.assertIn("no chat to start another beside", ui.msg)

    def test_n_names_the_chat_under_the_cursor_and_an_empty_line_takes_the_name_off(self):
        import chat as dfs_chat
        ui = self.screen([a_chat("W1"), a_chat("W2")], pane="chats")
        set_to = []
        with mock.patch.object(dfs_chat.Chats, "set_title", lambda self, scope, text: (set_to.append((scope, text)), dict(title=text))[1]):
            ui.chat_sel = 1
            ui.answers = ["Plan the rollout"]
            ui.act(ord("N"))
            self.assertEqual(set_to, [("W2", "Plan the rollout")])
            self.assertIn("W2 chat titled: Plan the rollout", ui.msg)
            ui.answers = [""]
            ui.act(ord("N"))
            self.assertEqual(set_to[-1], ("W2", ""))
            self.assertIn("title taken off", ui.msg)

    def test_n_says_why_a_title_is_refused_and_does_nothing_with_no_chats(self):
        import chat as dfs_chat
        ui = self.screen([a_chat("W1")], pane="chats")

        def refuse(self, scope, text):
            raise ValueError("a title is 80 characters or fewer")
        with mock.patch.object(dfs_chat.Chats, "set_title", refuse):
            ui.answers = ["x" * 90]
            ui.act(ord("N"))
        self.assertEqual(ui.msg, "a title is 80 characters or fewer")
        empty = self.screen([], pane="chats")
        empty.act(ord("N"))
        self.assertEqual(empty.msg, "no chat to name")

    def test_the_chats_key_is_listed_under_where_it_applies(self):
        names = {k[3]: k[0] for k in TUI.KEYS}
        self.assertEqual(names["chats"], "panes")
        self.assertEqual(names["chat-open"], "chats")
        self.assertEqual(names["chat-title"], "chats")
        ui = self.screen([a_chat("W1")], keys_from=("chats", "list"))
        self.assertEqual(ui.key_rows()[0][0], "chats")


class AnAssumptionStandsOut(unittest.TestCase):
    """Most nodes say something was done; one that states a Hypothesis is marked, in
    its own colour, with the assumption under it where it is read without opening."""

    HYP = "the author means v2 only, and nothing reads the old cursor file"

    def lines(self, open_it=False):
        text = TREE.replace("### W1.2 · step 2\nStatus: confirmed\n",
                            "### W1.2 · step 2\nStatus: confirmed\nHypothesis: %s.\n" % self.HYP)
        ui = a_screen([item("W1")], pane="item", focus="tree", tree_open=set())
        ui.tree_of = lambda task: (TUI.dfs_tree.parse(text, "W1"), "", {})
        ui.status_attr = lambda status: 0
        ui._tree_cache = {}
        ui.tree_item = "W1"
        TUI.LOOK["amber"] = 7000
        if open_it:
            ui.tree_open = {"W1.2"}
        return ui.lines_tree(100)

    def test_it_is_marked_coloured_and_says_what_it_assumes(self):
        lines = self.lines()
        head = next(l for l in lines if "W1.2" in l[0])
        self.assertIn("⚑ assumption", head[0])
        self.assertTrue(head[1] & 7000 and head[1] & curses.A_BOLD, head)
        self.assertTrue(any(self.HYP in l[0] and l[1] == 7000 for l in lines))

    def test_a_plain_node_is_not(self):
        plain = next(l for l in self.lines() if "W1.3" in l[0])
        self.assertNotIn("⚑", plain[0])
        self.assertFalse(plain[1] & 7000, plain)

    def test_the_author_confirming_it_clears_the_flag(self):
        text = TREE.replace("### W1.2 · step 2\nStatus: confirmed\n",
                            "### W1.2 · step 2\nStatus: confirmed\nHypothesis: %s.\n" % self.HYP)
        text += "\n- 2026-09-25T09:12:00Z · correct · W1.2 · confirmed\n  Yes.\n"
        t = TUI.dfs_tree.parse(text, "W1")
        row = next(r for r in TUI.tree_entries(t) if r.get("key") == "W1.2")
        self.assertFalse(row["assumes"] or row["asks"], row)

    def test_opened_it_is_not_said_twice_in_a_row(self):
        said = [l[0] for l in self.lines(open_it=True) if self.HYP in l[0]]
        self.assertEqual(len(said), 1, said)


class AFoldedRowSaysWhatItHides(unittest.TestCase):
    """A fold hides its descendants, so its row counts the open raises, unfinished nodes and
    assumptions below it; unfolded, the children say it themselves."""

    TEXT = TREE.split("### W1.1")[0] + (
        "### W1.1 · top\nStatus: confirmed\nDetermination: ok.\n\n"
        "### W1.2 · unfinished\nParent: W1.1\nStatus: open\n\n"
        "### W1.3 · assumed\nParent: W1.2\nStatus: confirmed\n"
        "Hypothesis: it holds. Wrong if it does not.\nDetermination: ok.\n\n"
        "## Log\n\n- 2026-09-27T01:05:00Z · raise · W1.3\n  Which way?\n")

    def rows(self, folded, text=None):
        ui = a_screen([item("W1")], pane="item", focus="tree", tree_open=set())
        ui.tree_of = lambda task: (TUI.dfs_tree.parse(text or self.TEXT, "W1"), "", {})
        ui.status_attr = lambda status: 0
        ui._tree_cache = {}
        ui.tree_folded = folded
        return [l for l in ui.lines_tree(200) if "W1.1" in l[0]]

    def lines(self, folded):
        return " ".join(l[0] for l in self.rows(folded))

    def test_a_folded_row_counts_what_it_hides(self):
        text = self.lines({"W1.1"})
        for said in ("1 raise below", "1 unfinished below", "1 assumption below"):
            self.assertIn(said, text)

    def test_an_unfolded_row_does_not(self):
        self.assertNotIn(" below", self.lines(set()))

    def test_a_folded_row_with_an_assumption_below_and_no_raise_is_amber_and_bold(self):
        TUI.LOOK["amber"] = 7000
        quiet = self.TEXT.split("## Log")[0]          # the same tree with its raise taken out
        head = self.rows({"W1.1"}, quiet)[0]
        self.assertIn("1 assumption below", head[0])
        self.assertNotIn("raise below", head[0])
        self.assertTrue(head[1] & 7000 and head[1] & curses.A_BOLD, head)
        self.assertFalse(self.rows(set(), quiet)[0][1] & 7000, "unfolded, the children say it")


class ANodeSaysHowFarItIs(unittest.TestCase):
    """The tree told complete from open by a glyph; a started node reads as open to the
    work but is drawn filled in, and a refuted one keeps its own glyph."""

    TEXT = TREE.split("### W1.1")[0] + (
        "### W1.1 · a\nStatus: confirmed\nDetermination: ok.\n\n"
        "### W1.2 · b\nParent: W1.1\nStatus: started\n\n"
        "### W1.3 · c\nParent: W1.1\nStatus: open\n\n"
        "### W1.4 · d\nParent: W1.1\nStatus: refuted\nDetermination: no.\n\n## Log\n")

    def test_rows_carry_progress_and_the_screen_draws_it(self):
        t = TUI.dfs_tree.parse(self.TEXT, "W1")
        rows = {r["key"]: r for r in TUI.tree_entries(t) if r["kind"] == "node"}
        self.assertEqual({k: r["progress"] for k, r in rows.items()},
                         {"W1.1": "done", "W1.2": "started", "W1.3": "open", "W1.4": ""})
        ui = a_screen([item("W1")], pane="item", focus="tree", tree_open=set())
        ui.tree_of = lambda task: (t, "", {})
        ui.status_attr = lambda status: 0
        ui._tree_cache = {}
        ui.tree_item = "W1"
        heads = {k: next(l[0] for l in ui.lines_tree(100) if k in l[0])
                 for k in rows}
        for k, mark in (("W1.1", "✓"), ("W1.2", "●"), ("W1.3", "○"), ("W1.4", "✗")):
            self.assertRegex(heads[k], r"%s %s " % (k.replace(".", r"\."), mark), heads[k])
        card = dict(TUI.node_card(t, rows["W1.2"])[1:2])
        self.assertEqual(card["meta"], "● started · under W1.1")

    def test_a_node_the_author_confirmed_is_not_ticked(self):
        """Confirmed by a correction, a node may have nothing built: it keeps its status
        but not the tick, which is for what a session confirmed."""
        text = self.TEXT.replace("## Log\n", "## Log\n\n"
            "- 2026-10-01T00:00:01Z · correct · W1.4 · confirmed\n  keep it\n"
            "- 2026-10-01T00:00:02Z · correct · W1.1 · confirmed\n")
        t = TUI.dfs_tree.parse(text, "W1")
        rows = {r["key"]: r for r in TUI.tree_entries(t) if r["kind"] == "node"}
        self.assertEqual({k: (r["status"], r["progress"]) for k, r in rows.items()},
                         {"W1.1": ("confirmed", "done"), "W1.2": ("open", "started"),
                          "W1.3": ("open", "open"), "W1.4": ("confirmed", "ruled")})
        ui = a_screen([item("W1")], pane="item", focus="tree", tree_open=set())
        ui.tree_of = lambda task: (t, "", {})
        ui.status_attr = lambda status: 0
        ui._tree_cache = {}
        ui.tree_item = "W1"
        heads = {k: next(l[0] for l in ui.lines_tree(100) if k in l[0]) for k in rows}
        for k, mark in (("W1.1", "✓"), ("W1.4", "◇")):
            self.assertRegex(heads[k], r"%s %s " % (k.replace(".", r"\."), mark), heads[k])
        self.assertEqual(dict(TUI.node_card(t, rows["W1.4"])[1:2])["meta"],
                         "◇ confirmed by you, not built · under W1.1")


class TheScreenShowsWhoseWordsATextIs(unittest.TestCase):
    """The author's words, an agent's text and one of unknown origin are drawn differently: in words and a
    glyph (so a terminal with no colour tells them apart) and in a colour of their own. A quote of the
    author's inside an agent's text is drawn as theirs with its source."""

    TEXT = ("# W1 · the thing\n\n## Goal\n\nMake it fast.\n\n> keep it small\n-- chat turn 4\n\n## Tree\n\n"
            "### W1.1 · step\nStatus: confirmed\nDetermination: ok.\n\n## Log\n\n"
            "- 2026-10-01T00:00:01Z · wrote · Goal · %(h)s · by=agent:talk-3\n\n"
            "- 2026-10-01T00:00:02Z · correct · W1.1 · by=agent:app-1\n  Do it the other way.\n\n"
            "- 2026-10-01T00:00:03Z · correct · W1.1 · by=author\n  Mine.\n\n"
            "- 2026-10-01T00:00:04Z · correct · W1.1\n  Old.\n")

    def setUp(self):
        self.saved = curses.color_pair, TUI.look
        curses.color_pair, TUI.look = (lambda n: n << 8), (lambda name: 99 << 8)
        h = TUI.dfs_tree.section_hash("Make it fast.\n\n> keep it small\n-- chat turn 4")
        self.t = TUI.dfs_tree.parse(self.TEXT % dict(h=h), "W1")

    def tearDown(self):
        curses.color_pair, TUI.look = self.saved

    def screen(self):
        ui = a_screen([item("W1")], pane="item", focus="tree", tree_open=set())
        ui.tree_of = lambda task: (self.t, "", {})
        ui.status_attr = lambda status: 0
        ui._tree_cache = {}
        ui.tree_item = "W1"
        return ui

    def test_the_goal_is_marked_and_its_quote_is_drawn_as_the_authors_with_its_source(self):
        goal = next(r for r in TUI.tree_entries(self.t) if r["kind"] == "section" and r["name"] == "Goal")
        self.assertEqual(goal["voice"]["who"], "agent")
        self.assertIn("agent text", goal["mark"])
        self.assertEqual([p[0] for p in goal["parts"]], ["agent", "quote", "source"])
        lines = {l[0].strip(): l[1] for l in self.screen().lines_tree(100)}
        mark = next(k for k in lines if k.startswith("◇ agent text"))
        self.assertIn("talk-3", mark)
        self.assertEqual(lines["keep it small"], curses.color_pair(3) | curses.A_BOLD)
        self.assertEqual(lines["Make it fast."], 0)
        self.assertEqual(lines["the author's words, from chat turn 4"], 99 << 8)

    def test_a_node_card_marks_each_correction_by_who_composed_it(self):
        row = next(r for r in TUI.tree_entries(self.t) if r["kind"] == "node")
        card = TUI.node_card(self.t, row)
        marks = [(b[0], b[1]) for b in card if b[0].startswith("mark_")]
        self.assertEqual([m[0] for m in marks], ["mark_agent", "mark_author", "mark_unknown"])
        self.assertTrue(marks[0][1].startswith("◇ agent text"))
        self.assertTrue(marks[1][1].startswith("◆ author's words"))
        self.assertTrue(marks[2][1].startswith("? unknown origin"))
        self.assertEqual([b[0] for b in card if b[0] in ("agent", "author", "unknown")], ["agent", "author", "unknown"])
        labels = [b[1] for b in card if b[0] == "label" and "orrected" in b[1]]
        self.assertEqual(len(labels), 3, labels)       # only the author's own correction says "You"
        self.assertEqual([l.startswith("You corrected") for l in labels], [False, True, False], labels)
        ui = self.screen()
        attrs = {l[0].strip(): l[1] for l in ui.card_lines(60, card)}
        self.assertEqual(attrs["Mine."], curses.color_pair(3))
        self.assertEqual(attrs["Old."], 99 << 8)
        self.assertEqual(attrs["Do it the other way."], 0)

    def test_an_accept_an_agent_wrote_still_counts_and_the_screen_says_who_wrote_it(self):
        text = self.TEXT % dict(h="x") + "\n- 2026-10-01T00:00:05Z · accept · by=agent:app-1\n"
        self.t = TUI.dfs_tree.parse(text, "W1")
        self.assertIn("2026-10-01T00:00:05Z", [e["ts"] for e in TUI.dfs_tree.author_marks(self.t)])
        self.assertTrue(TUI.dfs_tree.accepted(self.t))
        shown = [l[0] for l in self.screen().lines_tree(100)]
        self.assertTrue(any(l.startswith("accepted · ◇ agent text") for l in shown), shown)

    def test_y_approves_and_capital_y_confirms_as_the_authors_own(self):
        ui = self.screen()
        ui.reload = lambda: None
        ui.event = lambda kind, text: text
        asked, wrote = [], []
        ui.prompt = lambda label, **kw: asked.append(label) or "y"
        real = TUI.dfs_tree.append_log
        TUI.dfs_tree.append_log = lambda task, kind, args=(), body="", **kw: wrote.append((kind, list(args), kw))
        try:
            ui.tree_sel = next(i for i, r in enumerate(ui.tree_rows()) if r["kind"] == "node")
            ui.tree_vouch("W1", "approve")
            ui.tree_vouch("W1", "own")
        finally:
            TUI.dfs_tree.append_log = real
        # the newest text an agent or an unknown writer left: the unknown one at :04
        self.assertEqual(wrote, [("approve", ["2026-10-01T00:00:04Z"], dict(by="author")),
                                 ("own", ["2026-10-01T00:00:04Z"], dict(by="author"))])
        self.assertIn("still the agent's text", asked[0].replace("It stays the", "still the"))
        self.assertIn("your own words", asked[1])

    def test_y_with_nothing_an_agent_wrote_or_unknown_says_there_is_nothing_to_do(self):
        text = self.TEXT % dict(h="x") + "\n- 2026-10-01T00:00:09Z · own · 2026-10-01T00:00:04Z · by=author\n" \
            "- 2026-10-01T00:00:10Z · own · 2026-10-01T00:00:02Z · by=author\n"
        self.t = TUI.dfs_tree.parse(text, "W1")
        ui = self.screen()
        ui.prompt = lambda *a, **k: self.fail("nothing to ask about")
        ui.tree_sel = next(i for i, r in enumerate(ui.tree_rows()) if r["kind"] == "node")
        ui.tree_vouch("W1", "approve")
        self.assertIn("nothing here to approve", ui.msg)


class AFreshScreenOpensAtTheTopOfTheList(unittest.TestCase):
    """The list is drawn upside down, so a cursor on item 0 put a long list's window at its bottom."""

    def test_a_long_list_starts_with_its_window_and_cursor_on_the_top_row(self):
        items = [item("W%d" % n) for n in range(1, 41)]
        names = ("load", "roadmap_dirty", "discover_runs", "watch_signature",
                 "read_activity", "activity_file", "read_agent", "agent_file")
        saved = {n: getattr(TUI, n) for n in names}
        saved_hidden = TUI.dfs_paths.hidden
        saved_run_dirs = TUI.dfs_runs.run_dirs
        saved_lost = TUI.UI.close_lost_runs
        TUI.load = lambda: {"items": list(items)}
        TUI.roadmap_dirty = lambda: (0, 0)
        TUI.discover_runs = lambda: []
        TUI.watch_signature = lambda: ()
        TUI.read_activity = lambda path: []
        TUI.activity_file = lambda: None
        TUI.read_agent = lambda path: TUI.AGENTS[0]
        TUI.agent_file = lambda: None
        TUI.dfs_paths.hidden = lambda: set()
        TUI.dfs_runs.run_dirs = lambda: []
        TUI.UI.close_lost_runs = lambda self: None
        try:
            ui = TUI.UI(None)
        finally:
            for n, f in saved.items():
                setattr(TUI, n, f)
            TUI.dfs_paths.hidden = saved_hidden
            TUI.dfs_runs.run_dirs = saved_run_dirs
            TUI.UI.close_lost_runs = saved_lost
        rows = ui.list_rows()
        self.assertEqual(rows[0], ("item", ui.sel), "the cursor is on the top row")
        self.assertEqual(ui.current()["id"], "W40")
        ui.scr = ADoneTaskRecedesInTheList.Rec()
        ui.run_tag = lambda iid: ("", 0)
        ui.status_attr = lambda status: 0
        self.assertEqual(ui.list_scroll, 0, "a fresh screen opens with its window at the top")
        saved_look = dict(TUI.LOOK)
        TUI.LOOK.update(chrome=curses.A_DIM)
        try:
            ui.draw_list(0, 10)
        finally:
            TUI.LOOK.clear()
            TUI.LOOK.update(saved_look)
        self.assertEqual(ui.list_scroll, 0, "the window stays at the top")


class ADoneTaskRecedesInTheList(unittest.TestCase):
    """The list told a finished task from an open one by the colour of one word."""

    class Rec:
        def __init__(self):
            self.puts = []

        def getmaxyx(self):
            return (24, 100)

        def addstr(self, y, x, text, attr=0):
            self.puts.append((y, x, text, attr))

    def draw(self):
        items = [item("W1", status="done"), item("W2", status="open"),
                 item("W3", status="done")]
        ui = a_screen(items, sel=2, list_scroll=0)
        ui.scr = self.Rec()
        ui.run_tag = lambda iid: ("", 0)
        ui.list_rows = lambda: [("item", n) for n in range(3)]
        ui.status_attr = lambda status: 7
        saved = dict(TUI.LOOK)
        TUI.LOOK.clear()
        TUI.LOOK.update(chrome=curses.A_DIM)
        try:
            ui.draw_list(0, 10)
        finally:
            TUI.LOOK.clear()
            TUI.LOOK.update(saved)
        return ui.scr.puts

    def test_a_stop_break_is_named_on_its_rule(self):
        rows = [("item", 0), ("break", None, True), ("item", 1), ("break", "W2", False),
                ("item", 2)]
        def draw(me):
            ui_rows = rows
            items = [item("W1", status="done"), item("W2", status="open"),
                     item("W3", status="open")]
            ui = a_screen(items, sel=2, list_scroll=0)
            ui.scr = me.Rec()
            ui.run_tag = lambda iid: ("", 0)
            ui.list_rows = lambda: ui_rows
            ui.status_attr = lambda status: 7
            ui.draw_list(0, 10)
            return ui.scr.puts
        lines = [p[2] for p in draw(self) if p[2].startswith("──")]
        self.assertTrue(lines[0].startswith("── stop break · below is done "), lines)
        self.assertTrue(lines[1].startswith("── break · waiting on W2 "), lines)

    def test_the_list_is_drawn_last_item_first_with_the_fence_between_the_same_two(self):
        items = [item("W1"), item("W2"), dict(item("W3"), segment=1, waiting_on="W2")]
        ui = a_screen(items, sel=0, list_scroll=0)
        ui.scr = self.Rec()
        ui.run_tag = lambda iid: ("", 0)
        ui.status_attr = lambda status: 0
        saved = dict(TUI.LOOK)
        TUI.LOOK.clear()
        TUI.LOOK.update(chrome=curses.A_DIM)
        try:
            ui.draw_list(0, 10)
        finally:
            TUI.LOOK.clear()
            TUI.LOOK.update(saved)
        at = lambda w: min(p[0] for p in ui.scr.puts if "goal of " + w in p[2])
        self.assertEqual([at("W3"), at("W2"), at("W1")], [0, 2, 3],
                         "W3 on top, the work starts at the bottom")
        rule = [p[2] for p in ui.scr.puts if p[0] == 1][0]
        self.assertTrue(rule.startswith("── break · waiting on W2 "), rule)

    def test_a_draft_status_is_bold_amber_and_an_open_one_is_plain(self):
        items = [dict(item("W1"), draft=1), item("W2"), item("W3")]
        ui = a_screen(items, sel=2, list_scroll=0)
        ui.scr = self.Rec()
        ui.run_tag = lambda iid: ("", 0)
        ui.list_rows = lambda: [("item", n) for n in range(3)]
        ui.status_attr = lambda status: 0
        saved = dict(TUI.LOOK)
        TUI.LOOK.clear()
        TUI.LOOK.update(chrome=curses.A_DIM, amber=curses.A_UNDERLINE)
        try:
            ui.draw_list(0, 10)
        finally:
            TUI.LOOK.clear()
            TUI.LOOK.update(saved)
        cell = lambda y, word: [p for p in ui.scr.puts if p[0] == y and p[2].strip() == word][-1]
        draft, plain = cell(0, "draft"), cell(1, "open")
        self.assertTrue(draft[3] & curses.A_BOLD and draft[3] & curses.A_UNDERLINE, "a draft is bold amber")
        self.assertFalse(draft[3] & curses.A_DIM, "and not the grey it was")
        self.assertEqual(plain[3], 0, "an open task's status stays plain")

    def test_a_draft_behind_a_break_still_says_draft_in_bold_amber(self):
        items = [dict(item("W1"), draft=1, waiting_on="W9"), item("W2"), item("W3")]
        ui = a_screen(items, sel=2, list_scroll=0)
        ui.scr = self.Rec()
        ui.run_tag = lambda iid: ("", 0)
        ui.list_rows = lambda: [("item", n) for n in range(3)]
        ui.status_attr = lambda status: 0
        saved = dict(TUI.LOOK)
        TUI.LOOK.clear()
        TUI.LOOK.update(chrome=curses.A_DIM, amber=curses.A_UNDERLINE)
        try:
            ui.draw_list(0, 10)
        finally:
            TUI.LOOK.clear()
            TUI.LOOK.update(saved)
        draft = [p for p in ui.scr.puts if p[0] == 0 and p[2].strip() == "draft"][-1]
        self.assertTrue(draft[3] & curses.A_BOLD and draft[3] & curses.A_UNDERLINE, draft)
        self.assertFalse([p for p in ui.scr.puts if p[0] == 0 and p[2].strip() == "»W9"])

    def test_a_done_task_whose_branch_is_not_merged_says_unmerged_and_is_not_dimmed(self):
        # W241: the list called it finished, though its code was only on its item branch.
        items = [item("W1", status="done"), dict(item("W2", status="done"), unmerged=1),
                 item("W3", status="open")]
        self.assertEqual([TUI.row_state(i) for i in items], ["done", "unmerged", "open"])
        ui = a_screen(items, sel=2, list_scroll=0)
        ui.scr = self.Rec()
        ui.run_tag = lambda iid: ("", 0)
        ui.list_rows = lambda: [("item", n) for n in range(3)]
        ui.status_attr = lambda status: 7
        saved = dict(TUI.LOOK)
        TUI.LOOK.clear()
        TUI.LOOK.update(chrome=curses.A_DIM, amber=curses.A_UNDERLINE)
        try:
            ui.draw_list(0, 10)
        finally:
            TUI.LOOK.clear()
            TUI.LOOK.update(saved)
        row = lambda y: [p for p in ui.scr.puts if p[0] == y]
        self.assertIn("✓ done", [p[2].strip() for p in row(0)])
        self.assertIn("unmerged", [p[2].strip() for p in row(1)])
        self.assertNotIn("✓ done", [p[2].strip() for p in row(1)])
        self.assertTrue(row(0)[0][3] & curses.A_DIM, "a merged done row recedes")
        self.assertFalse(row(1)[0][3] & curses.A_DIM, "an unmerged one does not")

    def test_the_whole_row_is_dim_and_the_status_says_done_with_a_tick(self):
        puts = self.draw()
        row = lambda y: [p for p in puts if p[0] == y]
        done, open_ = row(0)[0], row(1)[0]
        self.assertTrue(done[3] & curses.A_DIM, "a done row is drawn dim")
        self.assertFalse(open_[3] & curses.A_DIM, "an open row is not")
        self.assertIn("✓ done", [p[2].strip() for p in row(0)])
        self.assertIn("open", [p[2].strip() for p in row(1)])
        self.assertFalse(row(2)[0][3] & curses.A_DIM, "the cursor row keeps its band")


class ACardDrawsItsMarkdown(unittest.TestCase):
    """`code` and **bold** in a card were drawn with their markers."""

    def ui(self):
        ui = a_screen([item("W1")])
        ui.scr = ADoneTaskRecedesInTheList.Rec()
        return ui

    def test_the_markers_go_and_the_spans_are_drawn_as_runs(self):
        ui = self.ui()
        (text, attr), = ui.card_lines(80, [("text", "Run `scripts/x.py` and **both** `**`.")])
        ui.put(0, 0, text, attr)
        runs = {t: a for _, _, t, a in ui.scr.puts}
        self.assertEqual("".join(t for _, _, t, _ in ui.scr.puts), "  Run scripts/x.py and both **.")
        self.assertTrue(runs["both"] & curses.A_BOLD, "bold is bold")
        self.assertTrue(runs["scripts/x.py"] & curses.A_UNDERLINE, "code is set apart (no colour here)")
        self.assertFalse(runs["  Run "] & (curses.A_BOLD | curses.A_UNDERLINE), "the rest is plain")

    def test_a_span_the_wrap_splits_is_closed_and_reopened(self):
        ui = self.ui()
        lines = ui.card_lines(24, [("text", "one **two three four five six seven eight** nine")])
        self.assertGreater(len(lines), 2)
        for text, _ in lines:
            ons = sum(text.count(m) for m in (TUI.BOLD_ON, TUI.CODE_ON))
            offs = sum(text.count(m) for m in (TUI.BOLD_OFF, TUI.CODE_OFF))
            self.assertEqual(ons, offs, text)
        self.assertEqual(" ".join(TUI.unmark(t).strip() for t, _ in lines),
                         "one two three four five six seven eight nine")


class ATreeRowDrawsItsMarkdown(unittest.TestCase):
    """A node's title and the verdict skimmed under it were drawn with their backticks."""

    def lines(self, sel):
        text = TREE.replace("### W1.2 · step 2\nStatus: confirmed\nDetermination: step 2 is done.",
                            "### W1.2 · `--rev` with no pin\nStatus: confirmed\n"
                            "Determination: `agent.py` pins **it**.")
        ui = a_screen([item("W1")], pane="item", focus="tree" if sel else "list", tree_open=set())
        ui.tree_of = lambda task: (TUI.dfs_tree.parse(text, "W1"), "", {})
        ui.status_attr = lambda status: 0
        ui._tree_cache = {}
        ui.tree_item = "W1"
        ui.tree_sel = 2 if sel else 0
        return ui.lines_tree(100)

    def test_the_title_and_the_skim_show_no_backticks_and_draw_the_span_as_a_run(self):
        ui = a_screen([item("W1")])
        ui.scr = ADoneTaskRecedesInTheList.Rec()
        lines = self.lines(False)
        row = next(l for l in lines if "W1.2" in l[0])
        skim = lines[lines.index(row) + 1]
        for text, attr, *_ in (row, skim):
            self.assertNotIn("`", text)
            self.assertNotIn("**", text)
            ui.put(0, 0, text, attr)
        runs = {t: a for _, _, t, a in ui.scr.puts}
        self.assertTrue(runs["--rev"] & curses.A_UNDERLINE, "title code is set apart")
        self.assertTrue(runs["agent.py"] & curses.A_UNDERLINE, "skim code is set apart")
        self.assertTrue(runs["it"] & curses.A_BOLD, "skim bold is bold")

    def test_a_clipped_skim_closes_its_span(self):
        text = TUI.clip_marked("go `a very long span of code` now", 12)
        self.assertEqual(TUI.unmark(text), "go a very l…")
        self.assertEqual(text.count(TUI.CODE_ON), text.count(TUI.CODE_OFF))


class ArtefactsOfAWorkedTask(unittest.TestCase):
    """The pane lists, and titles, a page made on an item's branch before it is merged."""

    def test_a_page_in_an_item_worktree_is_listed_and_titled(self):
        import tempfile, shutil
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        main_dir, wt = root / ".dfs" / "artefacts", root / ".dfs" / "worktrees" / "W1"
        (wt / ".dfs" / "artefacts").mkdir(parents=True)
        main_dir.mkdir(parents=True)
        (wt / "elsewhere").mkdir()   # the gitdir its `.git` names
        (wt / ".git").write_text("gitdir: elsewhere\n")
        (main_dir / "main.html").write_text("<title>On main</title>")
        (wt / ".dfs" / "artefacts" / "wt.html").write_text("<title>On the\n branch</title>")
        real = (TUI.dfs_paths.work_root, TUI.ART_DIR)
        TUI.dfs_paths.work_root, TUI.ART_DIR = (lambda: root), main_dir
        self.addCleanup(lambda: setattr(TUI.dfs_paths, "work_root", real[0]))
        self.addCleanup(lambda: setattr(TUI, "ART_DIR", real[1]))
        ui = object.__new__(TUI.UI)
        ui.current, ui.data = (lambda: None), {"entries": []}
        arts = ui.artefacts()
        self.assertEqual([a["name"] for a in arts], ["main.html", "wt.html"])
        self.assertEqual([TUI.art_title(TUI.dfs_paths.artefact_file(a["name"])) for a in arts],
                         ["On main", "On the branch"])


def setUpModule():
    global _color_pair
    _color_pair, curses.color_pair = curses.color_pair, (lambda n: 0)   # no initscr here; attrs are opaque


def tearDownModule():
    curses.color_pair = _color_pair



class AMessageToTheRunningSession(unittest.TestCase):
    """`M` on a live chain's log leaves the author's message in its inbox (inbox.py
    hands it to the session), and the log lists each message waiting or delivered."""

    def setUp(self):
        import shutil
        import tempfile
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.chain = dict(dir=self.d, live=True, agent="claude", item="W1")
        saved = TUI.dfs_runs.run_dirs
        TUI.dfs_runs.run_dirs = lambda: [self.chain]
        self.addCleanup(setattr, TUI.dfs_runs, "run_dirs", saved)

    def send(self, typed):
        ui = a_screen([item("W1")], pane="agentlog", answers=[typed])
        ui.send_message(dict(run=dict(self.chain)))
        return ui

    def test_a_typed_message_waits_in_the_inbox_and_is_listed_so(self):
        ui = self.send("look at the README too")
        self.assertIn("next tool call", ui.msg)
        [m] = TUI.dfs_runs.messages(self.d)
        self.assertEqual((m["text"], m["state"]), ("look at the README too", "waiting"))
        [(line, _)] = ui.lines_messages(self.chain)
        self.assertIn("waiting · look at the README too", line)

    def test_a_delivered_message_says_so_and_one_left_when_the_chain_ended_was_never_read(self):
        import inbox
        TUI.dfs_runs.post_message(self.d, "first")
        inbox.claim(TUI.dfs_runs.os.path.join(self.d, "inbox"))
        TUI.dfs_runs.post_message(self.d, "second")
        ui = a_screen([item("W1")])
        lines = [t for t, _ in ui.lines_messages(dict(self.chain, live=False))]
        self.assertRegex(lines[0], r"delivered \d\d:\d\d · first")
        self.assertIn("never read · second", lines[1])

    def test_nothing_is_sent_to_an_ended_chain_an_agent_without_hooks_or_on_esc(self):
        self.chain["live"] = False
        self.assertIn("ended", self.send("x").msg)
        self.chain.update(live=True, agent="other")
        self.assertIn("a other session cannot take a message", self.send("x").msg)
        self.chain["agent"] = "claude"
        self.assertEqual(self.send("").msg, "sent nothing")
        self.assertEqual(TUI.dfs_runs.messages(self.d), [])

class OpeningAPullRequest(unittest.TestCase):
    """`P`: GitHub mode's Open PR mark on a finished item held for its pull request."""

    def setUp(self):
        self.real = TUI.dfs_github.open_pr
        self.opened = []
        TUI.dfs_github.open_pr = lambda t: self.opened.append(t) or "https://github.com/o/r/pull/3"
        self.addCleanup(setattr, TUI.dfs_github, "open_pr", self.real)

    def screen(self, answer="y", **kw):
        ui = a_screen([dict(item("W7", status="done"), **kw)])
        ui.prompt = lambda q: answer
        ui.reload = lambda: None
        ui.event = lambda kind, text: text
        return ui

    def test_it_opens_after_a_yes_and_says_the_url(self):
        ui = self.screen(pr_ready=1)
        ui.open_pr("W7")
        self.assertEqual(self.opened, ["W7"])
        self.assertIn("https://github.com/o/r/pull/3", ui.msg)

    def test_it_does_nothing_on_a_no_or_on_an_item_not_held_or_already_open(self):
        for ui in (self.screen("n", pr_ready=1), self.screen(), self.screen(pr="https://github.com/o/r/pull/2")):
            ui.open_pr("W7")
        self.assertEqual(self.opened, [])

    def test_a_failure_is_said_and_nothing_is_logged(self):
        def refuse(task):
            raise TUI.dfs_github.GithubError("gh is not logged in")
        TUI.dfs_github.open_pr = refuse
        ui = self.screen(pr_ready=1)
        ui.open_pr("W7")
        self.assertEqual(ui.msg, "no pull request: gh is not logged in")

    def test_the_tree_pane_shows_the_link_or_the_key(self):
        for row, want in ((dict(pr="https://github.com/o/r/pull/2"), "pull request: https://github.com/o/r/pull/2"),
                          (dict(pr_ready=1), "P opens it")):
            ui = self.screen(**row)
            ui.tree_of = lambda t: ({"nodes": [], "task": "W7"}, None, {})
            TUI.tree_entries, real = (lambda *a: []), TUI.tree_entries
            try:
                text = "\n".join(t for t, _ in ui.lines_tree(100))
            finally:
                TUI.tree_entries = real
            self.assertIn(want, text)


class WatchSignatureIdleCost(unittest.TestCase):
    """The screen's once-a-second watch is most of an idle screen's CPU: it must not
    ask git where the ignore files are every tick, and must still see a run directory."""

    def test_git_is_asked_for_the_ignore_files_once_per_ttl(self):
        TUI._ignore_files_seen.clear()
        with mock.patch.object(TUI.dfs_paths, "ignore_files", return_value=[Path("/x/.gitignore")]) as ask:
            first = TUI.ignore_files_cached()
            second = TUI.ignore_files_cached()
            self.assertEqual((first, second), ([Path("/x/.gitignore")],) * 2)
            self.assertEqual(ask.call_count, 1)
            with mock.patch.object(TUI.time, "monotonic", return_value=time.monotonic() + TUI.IGNORE_FILES_TTL + 1):
                TUI.ignore_files_cached()
            self.assertEqual(ask.call_count, 2)

    def test_task_part_files_match_what_the_two_globs_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            items = Path(tmp, "items")
            (items / "W1").mkdir(parents=True)
            (items / "W1" / "deep").mkdir()
            for name in ("W1.md", "W1.log.md", "notes.txt", "W1/main.md", "W1/main.log.md", "W1/x.json", "W1/deep/no.md", ".hid.md"):
                (items / name).write_text("x")
            want = sorted(str(p) for p in list(items.glob("*.md")) + list(items.glob("*/*.md")))
            self.assertEqual(TUI.task_part_files(str(items)), want)
            self.assertEqual(TUI.task_part_files(str(items / "missing")), [])

    def test_a_run_directory_and_its_files_are_in_the_signature(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp, "dfs_run_a")
            run.mkdir()
            Path(tmp, "unrelated").mkdir()
            (run / "run-1.json").write_text("{}")
            (run / "console.log").write_text("x")
            with mock.patch.object(TUI.dfs_runs, "run_roots", return_value=[tmp]):
                before = TUI.watch_signature()
                (run / "console.log").write_text("xy")
                after = TUI.watch_signature()
        named = [e[0] for e in before]
        self.assertIn(str(run / "run-1.json"), named)
        self.assertIn(str(run / "console.log"), named)
        self.assertFalse(any("unrelated" in n for n in named))
        self.assertNotEqual(before, after)


class OldRunDirectoriesAreNotRelisted(unittest.TestCase):
    """An old run directory is only stat-ed each tick; the screen still sees a file added to
    it at once, a file rewritten in place within COLD_RECHECK, and a recent one at once."""

    def setUp(self):
        TUI._run_dir_seen.clear()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.run = Path(self.tmp.name, "dfs_run_old")
        self.run.mkdir()
        self.log = self.run / "run-1.json"
        self.log.write_text("{}")
        (self.run / "console.log").write_text("x")
        self.age(self.log, 3600)
        self.age(self.run / "console.log", 3600)
        self.age(self.run, 3600)
        patcher = mock.patch.object(TUI.dfs_runs, "run_roots", return_value=[self.tmp.name])
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def age(path, seconds):
        then = time.time() - seconds
        os.utime(path, (then, then))

    def later(self, seconds):
        return mock.patch.object(TUI.time, "monotonic", return_value=time.monotonic() + seconds)

    def test_a_file_added_to_an_old_directory_shows_at_once(self):
        before = TUI.watch_signature()
        (self.run / "run-2.json").write_text("{}")
        after = TUI.watch_signature()
        self.assertIn(str(self.run / "run-2.json"), [e[0] for e in after])
        self.assertNotEqual(before, after)

    def test_a_file_rewritten_in_place_shows_after_the_recheck(self):
        before = TUI.watch_signature()
        self.log.write_text('{"a": 1}')
        self.assertEqual(TUI.watch_signature(), before)
        with self.later(TUI.COLD_RECHECK + 1):
            self.assertNotEqual(TUI.watch_signature(), before)

    def test_an_old_directory_is_not_listed_again_inside_the_recheck(self):
        TUI.watch_signature()
        real = os.scandir

        def scandir(path):
            self.assertNotEqual(os.fspath(path), str(self.run), "the old directory was listed again")
            return real(path)
        with mock.patch.object(TUI.os, "scandir", scandir):
            TUI.watch_signature()

    def test_a_recent_directory_is_followed_every_tick(self):
        self.age(self.log, 5)
        before = TUI.watch_signature()
        self.log.write_text('{"a": 1}')
        self.assertNotEqual(TUI.watch_signature(), before)


if __name__ == "__main__":
    unittest.main()
