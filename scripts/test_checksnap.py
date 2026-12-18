#!/usr/bin/env python3
"""check.py's `Snapshot` (W243.2): the guard asks git once for HEAD's tree, the index and the
staged renames, and every answer matches what one `git show` per file gave.

Run:  python3 roadmap-dfs/scripts/test_checksnap.py
"""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check as dfs_check    # noqa: E402
import paths as dfs_paths    # noqa: E402

G = "git -c user.name=t -c user.email=t@t "


class Snap(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / ".dfs" / "items").mkdir(parents=True)
        (self.root / ".dfs" / "ROADMAP.md").write_text("# Roadmap\n")
        self._wr = dfs_paths.work_root
        dfs_paths.work_root = lambda: self.root
        self.addCleanup(shutil.rmtree, self.root, True)
        self.addCleanup(setattr, dfs_paths, "work_root", self._wr)
        self.addCleanup(setattr, dfs_check, "_snap", None)
        self.git("init -q -b master")
        self.put("W1.md", "one\r\ntwo\n")
        self.put("W2.md", "old name\n")
        self.git("add -A && " + G + "commit -qm base")

    def git(self, cmd):
        return subprocess.run("git " + cmd if not cmd.startswith("git") else cmd, shell=True, cwd=self.root,
                              check=True, capture_output=True, text=True).stdout

    def put(self, name, text):
        (self.root / ".dfs/items" / name).write_bytes(text.encode())

    def both(self, fn, *args):
        """The answer with no snapshot, then with one: they must agree."""
        dfs_check._snap = None
        want = fn(*args)
        dfs_check._snap = dfs_check.Snapshot(dfs_paths.state())
        try:
            self.assertEqual(want, fn(*args))
        finally:
            dfs_check._snap.close()
            dfs_check._snap = None
        return want

    def item(self, name):
        return dfs_paths.items() / name

    def test_head_and_index_copies_match_git_show(self):
        self.put("W1.md", "one\nchanged\n")
        self.put("W3.md", "new\n")
        self.git("add -A")
        self.assertEqual(self.both(dfs_check.at_head, self.item("W1.md")), "one\ntwo\n")
        self.assertIsNone(self.both(dfs_check.at_head, self.item("W3.md")))
        self.assertEqual(self.both(dfs_check.staged, self.item("W1.md")), "one\nchanged\n")
        self.assertEqual(self.both(dfs_check.staged, self.item("W3.md")), "new\n")
        self.assertIsNone(self.both(dfs_check.staged, self.item("W9.md")))

    def test_a_staged_rename_is_followed_to_its_source(self):
        self.git("mv .dfs/items/W2.md .dfs/items/W4.md")
        self.assertEqual(self.both(dfs_check.at_head, self.item("W4.md")), "old name\n")
        self.assertEqual(self.both(dfs_check.renamed_from, Path("items/W4.md")), ".dfs/items/W2.md")
        self.assertEqual(self.both(dfs_check.renamed_sources), {"items/W2.md"})

    def test_no_head_yet_is_empty_not_an_error(self):
        fresh = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, fresh, True)
        (fresh / ".dfs").mkdir()
        (fresh / ".dfs" / "a.md").write_text("a\n")
        subprocess.run("git init -q -b master && git add -A", shell=True, cwd=fresh, check=True)
        dfs_paths.work_root = lambda: fresh
        self.assertIsNone(self.both(dfs_check.at_head, dfs_paths.state() / "a.md"))
        self.assertEqual(self.both(dfs_check.staged, dfs_paths.state() / "a.md"), "a\n")
        self.assertEqual(self.both(dfs_check.renamed_sources), set())

    def test_a_run_starts_few_git_processes(self):
        for n in range(30):
            self.put("W%d.md" % (10 + n), "x\n")
        self.git("add -A")
        calls = []
        real = subprocess.run
        subprocess.run = lambda *a, **k: calls.append(a[0]) or real(*a, **k)
        try:
            for n in range(30):
                dfs_check._snap = dfs_check.Snapshot(dfs_paths.state()) if n == 0 else dfs_check._snap
                dfs_check.at_head(self.item("W%d.md" % (10 + n)))
                dfs_check.staged(self.item("W%d.md" % (10 + n)))
        finally:
            subprocess.run = real
            dfs_check._snap.close()
        self.assertLess(len(calls), 6, calls)


if __name__ == "__main__":
    unittest.main()
