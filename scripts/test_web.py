#!/usr/bin/env python3
"""web.py: who may talk to it, what it shows, and that what it writes is what the
terminal screen writes (the same log entries, through the same code).

Run:  python3 roadmap-dfs/scripts/test_web.py
"""
import http.client
import inspect
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import paths as dfs_paths   # noqa: E402
import tree as dfs_tree     # noqa: E402
import web as dfs_web       # noqa: E402
import work as dfs_work     # noqa: E402
import test_worker          # noqa: E402  (its in-memory world, for the work endpoints)

TASK = """# W1 · Bound the limiter

## Goal

Keep the limiter's memory bounded.

## Tree

### W1.1 · Measure the table
Status: confirmed
Approach: Count entries after a day of one-off ids in src/limiter.py.
Determination: Confirmed: it grows without bound. Next, evict.

### W1.2 · Evict idle buckets
Parent: W1.1
Status: confirmed
Approach: In src/limiter.py drop buckets that have fully refilled, on each refill pass.
Hypothesis: Idle buckets are safe to drop. Wrong if a client returns inside one window.
Ask: Should we log each eviction?
Determination: Confirmed: memory is flat over 10k ids.

### W1.3 · Check under churn
Parent: W1.2
Status: open
Approach: Run test_churn.py with 10k ids and confirm the table stays under 1k entries.

## Log

- 2026-09-25T09:00:00Z · session · work · run-1
- 2026-09-25T09:05:00Z · raise · W1.3
  Is churn from one client or many?
"""


class Web(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / ".dfs" / "items").mkdir(parents=True)
        (self.root / ".dfs" / "ROADMAP.md").write_text("# Roadmap\n")
        (self.root / ".dfs" / "items" / "W1.md").write_text(TASK)
        self._wr = dfs_paths.work_root
        dfs_paths.work_root = lambda: self.root
        dfs_paths._TAG_CACHE.clear()
        subprocess.run("git init -q -b master && git add -A && git -c user.name=t "
                       "-c user.email=t@t commit -qm x", shell=True, cwd=self.root, check=True)
        self.server = dfs_web.make_server("127.0.0.1", 0)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        dfs_web._commit_cache.clear()
        dfs_web._FULL.update(sig=None, data=None)
        self.fake = test_worker.FakeWorker()
        dfs_web.WORK.update(enabled=True, worker=self.fake)

    def tearDown(self):
        dfs_web.ALLOW_HOSTS.clear()
        dfs_web.WORK.update(enabled=True, worker=None)
        self.fake.restore()
        self.server.shutdown()
        self.server.server_close()
        dfs_paths.work_root = self._wr
        dfs_paths._TAG_CACHE.clear()
        shutil.rmtree(self.root, ignore_errors=True)

    def call(self, method, path, body=None, ctype="application/json", headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = dict(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body) if ctype == "application/json" else body
            headers["Content-Type"] = ctype
        conn.request(method, path, data, headers)
        r = conn.getresponse()
        raw = r.read()
        try:
            return r.status, json.loads(raw), r
        except ValueError:
            return r.status, raw, r

    def test_big_text_is_gzipped_for_a_client_that_accepts_it_and_nothing_else_is(self):
        import gzip
        status, plain, r = self.call("GET", "/")
        self.assertEqual(status, 200)
        self.assertIsNone(r.getheader("Content-Encoding"))              # not asked for: sent as it was
        self.assertEqual(r.getheader("Vary"), "Accept-Encoding")
        status, packed, r = self.call("GET", "/", headers={"Accept-Encoding": "gzip, br"})
        self.assertEqual(r.getheader("Content-Encoding"), "gzip")
        self.assertEqual(int(r.getheader("Content-Length")), len(packed))
        self.assertLess(len(packed), len(plain) // 2)
        self.assertEqual(gzip.decompress(packed), plain)                # the same page, byte for byte
        status, _, r = self.call("GET", "/icon-192.png", headers={"Accept-Encoding": "gzip"})
        self.assertIsNone(r.getheader("Content-Encoding"))              # a picture is already compressed
        status, small, r = self.call("GET", "/api/archived", headers={"Accept-Encoding": "gzip"})
        self.assertIsNone(r.getheader("Content-Encoding"))              # too small to be worth it
        self.assertEqual(small["items"], [])
        self.assertEqual(r.getheader("Vary"), "Accept-Encoding")        # a body never compressed still varies, as a cache must know
        for refused in ("gzip;q=0", "identity", "gzip; q=0.0"):
            self.assertIsNone(self.call("GET", "/", headers={"Accept-Encoding": refused})[2].getheader("Content-Encoding"), refused)
        self.assertEqual(self.call("GET", "/", headers={"Accept-Encoding": "br, gzip;q=0.5"})[2].getheader("Content-Encoding"), "gzip")
        self.assertEqual(self.call("GET", "/", headers={"Accept-Encoding": "*;q=0, gzip"})[2].getheader("Content-Encoding"), "gzip")      # named beats the wildcard
        self.assertIsNone(self.call("GET", "/", headers={"Accept-Encoding": "gzip;q=0, *"})[2].getheader("Content-Encoding"))
        self.assertTrue(dfs_web.accepts_gzip("*"))
        self.assertFalse(dfs_web.accepts_gzip("br, *;q=0"))

    def settle(self):
        """Wait out the rebuild a read started behind itself."""
        for _ in range(400):
            if not dfs_web._FULL["bg"] and not dfs_web._FULL_LOCK.locked():
                return
            time.sleep(0.025)
        self.fail("the rebuild behind a read never finished")

    def test_the_list_and_the_work_share_one_state_build_until_a_file_changes(self):
        real = dfs_web.dfs_state.full
        with mock.patch.object(dfs_web.dfs_state, "full", side_effect=real) as built:
            self.call("GET", "/api/state")
            self.call("GET", "/api/work")
            self.call("GET", "/api/state")
            self.assertEqual(built.call_count, 1)                       # a render's two reads cost one build
            with mock.patch.object(dfs_web, "FULL_LOOK", 0.0):
                self.call("GET", "/api/state")                           # a look at unchanged files rebuilds nothing
                self.settle()
                self.assertEqual(built.call_count, 1)
                path = self.root / ".dfs" / "items" / "W1.md"
                path.write_text(path.read_text().replace("Bound the limiter", "Bound the table"))
                os.utime(path, ns=(1, 2 * 10**18))
                self.call("GET", "/api/state")                           # starts the rebuild behind it
                self.settle()
                self.assertEqual(built.call_count, 2)
                self.assertEqual(self.call("GET", "/api/state")[1]["items"][0]["goal"], "Bound the table")
                with mock.patch.object(dfs_web, "FULL_TTL", 0.0):         # what the files do not show ages out
                    self.call("GET", "/api/state")
                    self.settle()
                self.assertEqual(built.call_count, 3)

    def test_a_read_does_not_wait_for_a_rebuild_and_the_watcher_builds_before_it_tells(self):
        """W248: the list and the work are answered from the last build while a newer one is made, so a link
        followed in the page never waits on the whole-state build; `watch` builds first and then notifies."""
        self.call("GET", "/api/state")
        path = self.root / ".dfs" / "items" / "W1.md"
        path.write_text(path.read_text().replace("Bound the limiter", "Bound the table"))
        os.utime(path, ns=(1, 2 * 10**18))
        started, release = threading.Event(), threading.Event()
        real = dfs_web.dfs_state.full

        def slow():
            started.set()
            release.wait(10)
            return real()
        try:
            with mock.patch.object(dfs_web.dfs_state, "full", side_effect=slow), mock.patch.object(dfs_web, "FULL_LOOK", 0.0):
                t0 = time.monotonic()
                _, old, _ = self.call("GET", "/api/state")
                self.assertLess(time.monotonic() - t0, 2.0, "the read waited for the build")
                self.assertEqual(old["items"][0]["goal"], "Bound the limiter", "answered from the held build")
                self.assertTrue(started.wait(5), "the rebuild began behind the read")
                release.set()
                self.settle()
                self.assertEqual(self.call("GET", "/api/state")[1]["items"][0]["goal"], "Bound the table")
        finally:
            release.set()
        # The watcher: it sees the signature move, builds, and only then tells the pages.
        path.write_text(path.read_text().replace("Bound the table", "Bound the chair"))
        os.utime(path, ns=(1, 3 * 10**18))
        order = []
        with mock.patch.object(dfs_web.HUB, "notify", side_effect=lambda tasks=None: order.append(("notify", tasks))), \
                mock.patch.object(dfs_web.dfs_state, "full", side_effect=lambda: order.append(("build",)) or real()):
            stop = threading.Event()
            threading.Thread(target=dfs_web.watch, args=(stop, 0.05), daemon=True).start()
            dfs_web._FULL.update(at=time.monotonic())       # the build is young; the signature alone must move it
            path.write_text(path.read_text().replace("Bound the chair", "Bound the lamp"))
            os.utime(path, ns=(1, 4 * 10**18))
            for _ in range(200):
                if any(o[0] == "notify" for o in order):
                    break
                time.sleep(0.025)
            stop.set()
        kinds = [o[0] for o in order]
        self.assertIn("notify", kinds)
        self.assertLess(kinds.index("build"), kinds.index("notify"), "the build is made before the pages are told")
        self.assertEqual(dfs_web.full_cached()["items"][0]["goal"], "Bound the lamp")

    def test_a_git_only_change_shows_after_the_ttl_and_every_page_action_shows_at_once(self):
        """The shared build may be up to `FULL_TTL` old for what the files do not show. Committing
        the task file moves only git (`uncommitted`), so it lags; a page action writes a task file, so
        the next read waits for a fresh build and sees it."""
        def row():
            return self.call("GET", "/api/state")[1]["items"][0]
        path = self.root / ".dfs" / "items" / "W1.md"
        path.write_text(path.read_text().replace("Bound the limiter", "Bound the table"))
        os.utime(path, ns=(1, 2 * 10**18))
        dfs_web._FULL.update(sig=None)
        self.assertTrue(row()["uncommitted"], "an edit not yet committed")
        subprocess.run("git add -A && git -c user.name=t -c user.email=t@t commit -qm y",
                       shell=True, cwd=self.root, check=True)
        dfs_web.dfs_tree._uncommitted_seen.clear()                    # tree.py keeps git's answer 5 s of its own
        with mock.patch.object(dfs_web, "FULL_TTL", 3600.0), mock.patch.object(dfs_web, "FULL_LOOK", 0.0):      # inside the ttl, however slow the machine
            self.assertTrue(row()["uncommitted"], "git moved, no watched file did: the build is reused")
            self.settle()
            self.assertTrue(row()["uncommitted"])
        with mock.patch.object(dfs_web, "FULL_TTL", 0.0), mock.patch.object(dfs_web, "FULL_LOOK", 0.0):
            row()                                                     # still the held build, and starts a fresh one
            self.settle()
            self.assertFalse(row()["uncommitted"], "after the ttl the build is fresh")
        self.assertFalse(row()["draft"])
        self.assertEqual(self.call("POST", "/api/draft", dict(task="W1", draft=True))[0], 200)
        self.assertTrue(row()["draft"], "a page action is seen by the very next read, inside the ttl")

    def test_a_change_from_outside_is_pushed_after_it_is_built_even_when_a_read_began_the_build(self):
        """W248.7: a read made just after an edit from outside (the terminal, a work session) is answered from
        the old build; that is accepted. What must hold is that the page is then told, and that what it reads
        on being told is the new state, also when the read itself started the rebuild and `watch` finds
        nothing left to build."""
        self.call("GET", "/api/state")
        path = self.root / ".dfs" / "items" / "W1.md"
        told, stop = threading.Event(), threading.Event()
        seen = []

        def notify(tasks=None):
            seen.append(self.call("GET", "/api/state")[1]["items"][0]["goal"])     # what a page reads when it is told
            told.set()
        try:
            with mock.patch.object(dfs_web.HUB, "notify", side_effect=notify), mock.patch.object(dfs_web, "FULL_LOOK", 0.0):
                threading.Thread(target=dfs_web.watch, args=(stop, 0.3), daemon=True).start()
                time.sleep(0.1)
                path.write_text(path.read_text().replace("Bound the limiter", "Bound the table"))
                os.utime(path, ns=(1, 2 * 10**18))
                self.assertEqual(self.call("GET", "/api/state")[1]["items"][0]["goal"], "Bound the limiter",
                                 "a read before the watcher fires is answered from the old build")
                self.settle()                                  # that read's own rebuild is done before `watch` looks
                self.assertEqual(dfs_web.full_cached()["items"][0]["goal"], "Bound the table")
                self.assertTrue(told.wait(5), "the page was never told of the change")
        finally:
            stop.set()
        self.assertEqual(seen[0], "Bound the table", "on being told, the page reads the new state")

    def test_a_page_write_leaves_no_stale_list_and_a_chat_write_has_nothing_to_leave_stale(self):
        """W248.7: every write the page makes except a chat's empties the held build, so the next read waits
        for a fresh one. A chat's does not, and the state it leaves is the same as a fresh build's."""
        def list_now():
            return [(i["id"], i["goal"], i["status"], i["needs_you"]) for i in self.call("GET", "/api/state")[1]["items"]]
        self.call("GET", "/api/state")
        self.assertEqual(self.call("POST", "/api/new", dict(name="W2", goal="Count the lamps"))[0], 200)
        self.assertIn("W2", [i[0] for i in list_now()], "a task made from the page is in the very next read")
        order_before = [i[0] for i in list_now()]
        self.assertEqual(self.call("POST", "/api/order", dict(item="W2", move="down"))[0], 200)
        self.assertNotEqual([i[0] for i in list_now()], order_before, "a move made from the page is in the very next read")
        saved = dfs_web.CHAT["chats"]
        dfs_web.CHAT["chats"] = None
        try:
            held_before = (list_now(), self.call("GET", "/api/work")[1]["live"])
            gen = dfs_web._FULL["gen"]
            for name, body in (("new", dict(task="W1")), ("title", dict(scope="W1_2", title="the second"))):
                self.assertEqual(self.call("POST", "/api/chat/" + name, body)[0], 200, name)
            self.assertEqual(dfs_web._FULL["gen"], gen, "a chat write does not throw the held build away")
            dfs_web.refresh_full(force=True)
            self.assertEqual((list_now(), self.call("GET", "/api/work")[1]["live"]), held_before,
                             "a fresh build shows nothing the held one lacked")
        finally:
            dfs_web.CHAT["chats"] = saved

    def test_the_artefact_names_in_prose_are_those_the_one_regex_finds_and_the_archive_is_parsed_once(self):
        """W248.10: `art_names` looks only at the words with a file extension, and a task page reads an archive once
        for all its nodes. Both are for speed, so each must give what the plain way does."""
        prose = ("see .hidden.html and foo_bar.png, a.b-c.html x.y.htmlx q-.svg ok.md. 9.json, a.html_x b.html é.png.é "
                 "a.html.png-x.md -.md .md a-.md\nUPPER.PNG (a.csv) [l](.dfs/artefacts/w.pdf)")
        plain = re.findall(dfs_web.ART_NAMED, prose, re.I)
        self.assertEqual(dfs_web.art_names(prose), plain)
        self.assertIn("w.pdf", plain)
        self.assertNotIn("x.y.htmlx", plain)
        for text in ("", "no names here", "x.html", "a.html.png"):
            self.assertEqual(dfs_web.art_names(text), re.findall(dfs_web.ART_NAMED, text, re.I), text)
        arc = "**W1.1 Approach**: shelved words\n\n**W1.1 Evidence**:\n- one\n  wrapped\n- two\n"
        first = dfs_web.dfs_tui.archived_fields(arc, "W1.1")
        self.assertEqual(first["Approach"], "shelved words")
        self.assertEqual(first["Evidence"], ["one wrapped", "two"])
        first["Evidence"].append("scribble")                        # a caller's edit is not kept for the next
        self.assertEqual(dfs_web.dfs_tui.archived_fields(arc, "W1.1")["Evidence"], ["one wrapped", "two"])
        self.assertEqual(dfs_web.dfs_tui.archived_fields(arc, "W9"), {})
        with mock.patch.object(dfs_web.dfs_tree, "archived_fields", wraps=dfs_web.dfs_tree.archived_fields) as parsed:
            other = arc + "**W1.2 Approach**: more\n"
            for _ in range(5):
                dfs_web.dfs_tui.archived_fields(other, "W1.2")
            self.assertEqual(parsed.call_count, 1, "five nodes of one archive, one parse")

    def test_a_cold_task_read_asks_git_once_for_its_commits_and_once_for_its_artefacts(self):
        """W248.13: the first read of a task started one git process per commit and per artefact (60 to 80 of
        them, most of the time of a big task). The batch must give what the single ask gives, in one process."""
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            git = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=repo,
                                            capture_output=True, text=True, check=True).stdout.strip()
            git("init", "-q")
            shas, arts = [], []
            for i in range(6):
                (repo / ("f%d.py" % i)).write_text("x")
                (repo / "a").mkdir(exist_ok=True)
                (repo / "a" / ("%d.html" % i)).write_text("<title>t</title>")
                git("add", "-A")
                git("commit", "-qm", "W1.%d: step" % i, "--date", "@%d" % (1700000000 + i * 100))
                shas.append(git("rev-parse", "HEAD"))
                arts.append(repo / "a" / ("%d.html" % i))
            tui, real = dfs_web.dfs_tui, subprocess.run
            with mock.patch.object(tui, "ROOT", repo), mock.patch.object(tui, "_COMMIT_PATHS", {}):
                with mock.patch.object(tui.subprocess, "run", wraps=real) as ran:
                    tui.prime_commit_paths(shas + [shas[0], shas[1][:12]])
                    self.assertEqual(ran.call_count, 1, "six commits, one git process")
                    got = [tui.commit_paths(s) for s in shas] + [tui.commit_paths(shas[1][:12])]
                    self.assertEqual(ran.call_count, 1, "and none more to read them")
                self.assertEqual(got[2], ["a/2.html", "f2.py"])
                single = {}
                for s in shas:
                    tui._COMMIT_PATHS.clear()
                    single[s] = tui.commit_paths(s)
                self.assertEqual(got[:6], [single[s] for s in shas])
                with mock.patch.object(tui.subprocess, "run", wraps=real) as ran:
                    tui._COMMIT_PATHS.clear()
                    tui.prime_commit_paths(shas[:3] + ["0" * 40])
                    self.assertEqual(ran.call_count, 1)
                    self.assertEqual(tui._COMMIT_PATHS, {}, "one sha git cannot show keeps nothing: each is asked alone")
            with mock.patch.object(dfs_web, "_made_cache", {}):
                with mock.patch.object(dfs_web.subprocess, "run", wraps=real) as ran:
                    dfs_web.prime_made(arts)
                    self.assertEqual(ran.call_count, 1, "six artefacts, one git log")
                    batch = [dfs_web.made_at(p) for p in arts]
                    self.assertEqual(ran.call_count, 1, "and none more to read them")
                dfs_web._made_cache.clear()
                self.assertEqual(batch, [dfs_web.made_at(p) for p in arts])
                self.assertEqual(batch, [1700000000 + i * 100 for i in range(6)])
                dfs_web._made_cache.clear()
                with mock.patch.object(dfs_web.subprocess, "run", wraps=real) as ran:
                    dfs_web.prime_made(arts[:2])
                    self.assertEqual(ran.call_count, 0, "a few artefacts are cheaper alone")
                # A name with non-ASCII letters, which git quotes by default, is matched by the batch too.
                (repo / "n").mkdir()
                odd = [repo / "n" / ("é%d.html" % i) for i in range(6)]
                for p in odd:
                    p.write_text("<title>t</title>")
                git("add", "-A")
                git("commit", "-qm", "W1.9: odd names", "--date", "@1700009000")
                dfs_web._made_cache.clear()
                with mock.patch.object(dfs_web.subprocess, "run", wraps=real) as ran:
                    dfs_web.prime_made(odd)
                    self.assertEqual([dfs_web.made_at(p) for p in odd], [1700009000] * 6)
                    self.assertEqual(ran.call_count, 1, "six non-ASCII names, one git log and none more")

    def test_it_listens_on_this_machine_only_unless_told_otherwise(self):
        old = os.environ.pop("DFS_WEB_HOST", None)
        try:
            self.assertEqual(dfs_web.default_host(), "127.0.0.1")
            os.environ["DFS_WEB_HOST"] = "0.0.0.0"
            self.assertEqual(dfs_web.default_host(), "0.0.0.0")       # an explicit opt-in
        finally:
            os.environ.pop("DFS_WEB_HOST", None)
            if old is not None:
                os.environ["DFS_WEB_HOST"] = old

    def test_a_foreign_host_name_is_refused_on_loopback_dns_rebinding(self):
        for host, ok in (("127.0.0.1:%d" % self.port, True), ("localhost:%d" % self.port, True),
                         ("[::1]:%d" % self.port, True), ("evil.example:%d" % self.port, False),
                         ("evil.example", False), ("127.0.0.1.evil.example:1", False)):
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
            conn.putrequest("GET", "/api/state", skip_host=True)
            conn.putheader("Host", host)
            conn.endheaders()
            status = conn.getresponse().status
            self.assertEqual(status == 200, ok, host)
            if not ok:
                self.assertEqual(status, 421)

    def test_a_tls_proxys_name_is_answered_on_loopback_only_when_allowed(self):
        def ask(host, method="GET", path="/manifest.json", origin=None):
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
            conn.putrequest(method, path, skip_host=True)
            conn.putheader("Host", host)
            if method == "POST":
                conn.putheader("Content-Type", "application/json")
                conn.putheader("Content-Length", "2")
                conn.putheader("Origin", origin)
            conn.endheaders(b"{}" if method == "POST" else None)
            return conn.getresponse().status
        name = "phone.tail1234.ts.net"
        self.assertEqual(ask(name), 421)
        dfs_web.ALLOW_HOSTS.update(["phone.tail1234.ts.net"])
        self.assertEqual(ask(name), 200)
        self.assertEqual(ask(name.upper()), 200, "host names are not case-sensitive")
        self.assertEqual(ask("evil.example"), 421, "only the named host is added")
        self.assertEqual(ask(name, "POST", "/api/nope", "https://" + name), 400, "same origin passes the write guard")
        self.assertEqual(ask(name, "POST", "/api/nope", "https://evil.example"), 403)

    def test_serve_takes_allowed_hosts_from_the_environment(self):
        def status(handle, host):
            conn = http.client.HTTPConnection("127.0.0.1", int(handle.url.rsplit(":", 1)[1].strip("/")), timeout=10)
            conn.putrequest("GET", "/manifest.json", skip_host=True)
            conn.putheader("Host", host)
            conn.endheaders()
            return conn.getresponse().status
        saved = os.environ.get("DFS_WEB_ALLOW_HOST")
        try:
            os.environ["DFS_WEB_ALLOW_HOST"] = "phone.tail1234.ts.net, other.ts.net"
            handle = dfs_web.serve("127.0.0.1", 0, work_enabled=False, allow_hosts=["flag.ts.net"])
            try:
                self.assertEqual([status(handle, h) for h in ("phone.tail1234.ts.net", "other.ts.net", "flag.ts.net", "evil.example")],
                                 [200, 200, 200, 421])
            finally:
                handle.stop()
            os.environ.pop("DFS_WEB_ALLOW_HOST")
            handle = dfs_web.serve("127.0.0.1", 0, work_enabled=False)
            try:
                self.assertEqual(status(handle, "phone.tail1234.ts.net"), 421, "unset adds nothing")
            finally:
                handle.stop()
        finally:
            if saved is not None:
                os.environ["DFS_WEB_ALLOW_HOST"] = saved

    def test_the_claude_account_is_signed_in_through_the_page(self):
        import stat
        import time as _t
        import test_login
        stub = self.root / "claude-stub"
        stub.write_text(test_login.STUB)
        stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
        saved = {k: os.environ.get(k) for k in ("CLAUDE_CMD", "LOGIN_STUB_DIR")}
        os.environ.update(CLAUDE_CMD=str(stub), LOGIN_STUB_DIR=str(self.root))
        old, dfs_web.LOGIN = dfs_web.LOGIN, dfs_web.dfs_login.Login()
        try:
            status, st, _ = self.call("GET", "/api/login")
            self.assertEqual((status, st["phase"], st["account"]["loggedIn"]), (200, "idle", False))
            self.assertEqual(self.call("POST", "/api/login/code", dict(code="good#code"))[0], 409, "nothing waits for one")
            self.assertEqual(self.call("POST", "/api/login/start", {})[0], 200)
            for _ in range(200):
                st = self.call("GET", "/api/login")[1]
                if st["phase"] != "starting":
                    break
                _t.sleep(0.05)
            self.assertEqual((st["phase"], st["url"]), ("waiting", test_login.URL))
            self.assertEqual(self.call("POST", "/api/login/code", dict(code=""))[0], 400)
            self.assertEqual(self.call("POST", "/api/login/code", dict(code="good#code"))[0], 200)
            for _ in range(200):
                st = self.call("GET", "/api/login")[1]
                if st["phase"] != "checking":
                    break
                _t.sleep(0.05)
            self.assertEqual((st["phase"], st["account"]["email"]), ("done", "a@example.com"))
            self.assertEqual(self.call("POST", "/api/login/nope", {})[0], 404)
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
            conn.request("POST", "/api/login/start", "{}", {"Content-Type": "application/json",
                                                            "Origin": "http://evil.example"})
            self.assertEqual(conn.getresponse().status, 403, "another site cannot start a sign-in")
        finally:
            dfs_web.LOGIN.cancel()
            dfs_web.LOGIN = old
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_another_chat_on_a_task_is_started_through_the_page(self):
        saved = dfs_web.CHAT["chats"]
        dfs_web.CHAT["chats"] = None
        try:
            status, st, _ = self.call("POST", "/api/chat/new", dict(task="W1"))
            self.assertEqual((status, st["scope"]), (200, "W1_2"))
            self.assertEqual(self.call("POST", "/api/chat/new", dict(task="W1"))[1]["scope"], "W1_3", "the first is kept, not handed out twice")
            self.assertEqual(self.call("POST", "/api/chat/new", dict(task="project"))[1]["scope"], "project_2", "the project has further chats too")
            for bad in ("W9", "project_2", "W1_2"):
                self.assertEqual(self.call("POST", "/api/chat/new", dict(task=bad))[0], 409, bad)
            self.assertEqual(self.call("POST", "/api/chat/new", {})[0], 400)
            self.call("POST", "/api/chat/title", dict(scope="W1_2", title="the second"))
            self.assertEqual([(c["scope"], c["title"]) for c in self.call("GET", "/api/chats")[1]["chats"]], [("W1_2", "the second")])
            dfs_web.WORK["enabled"] = False
            self.assertEqual(self.call("POST", "/api/chat/new", dict(task="W1"))[0], 403)
        finally:
            dfs_web.WORK["enabled"] = True
            dfs_web.CHAT["chats"] = saved

    def test_the_server_reads_every_chat_once_at_its_start_so_a_visit_to_chats_does_not(self):
        saved = dfs_web.CHAT["chats"]
        calls = []

        class Counting:
            def list(self):
                calls.append(1)
                if len(calls) == 2:
                    raise OSError("a transcript is unreadable")
                return []
        dfs_web.CHAT["chats"] = Counting()
        try:
            dfs_web._chats_behind()
            self.assertEqual(len(calls), 1, "one list is read behind the server's start")
            dfs_web._chats_behind()       # a failure there is the first visit's to meet, not a crash of the start
            self.assertEqual(len(calls), 2)
            src = inspect.getsource(dfs_web.serve)
            self.assertIn("work_enabled:\n        threading.Thread(target=_chats_behind", src, "serve starts it with the work on")
        finally:
            dfs_web.CHAT["chats"] = saved

    def test_a_chat_is_compacted_through_the_page_with_the_work_on_and_a_session(self):
        saved = dfs_web.CHAT["chats"]
        dfs_web.CHAT["chats"] = None
        try:
            self.assertEqual(self.call("POST", "/api/chat/compact", {})[0], 400, "a scope is needed")
            status, body, _ = self.call("POST", "/api/chat/compact", dict(scope="W1"))
            self.assertEqual(status, 409, "no session yet: %s" % body)
            dfs_web.chats().save_sid("W1", "01a14447-0000-7000-8000-000000000001", "codex")
            st = self.call("GET", "/api/chat/W1")[1]
            self.assertEqual((st["compact"], st["compact_by"]), (True, "summary"), "codex has no headless /compact: it is compacted by a summary")
            dfs_web.chats().save_sid("W1", "s1", "claude")
            self.assertEqual(self.call("GET", "/api/chat/W1")[1]["compact_by"], "command")
            dfs_web.WORK["enabled"] = False
            self.assertEqual(self.call("POST", "/api/chat/compact", dict(scope="W1"))[0], 403)
        finally:
            dfs_web.WORK["enabled"] = True
            dfs_web.CHAT["chats"] = saved

    def test_a_chat_is_given_a_model_through_the_page_and_it_is_off_with_the_work(self):
        saved = dfs_web.CHAT["chats"]
        dfs_web.CHAT["chats"] = None
        try:
            status, st, _ = self.call("POST", "/api/chat/model", dict(scope="W1", model="haiku"))
            self.assertEqual((status, st["model"]), (200, "haiku"))
            self.assertEqual(self.call("GET", "/api/chat/W1")[1]["model"], "haiku")
            self.assertEqual(self.call("POST", "/api/chat/model", dict(scope="W1", model="-x"))[0], 409)
            self.assertEqual(self.call("POST", "/api/chat/model", dict(scope="W9", model="haiku"))[0], 409)
            self.assertEqual(self.call("POST", "/api/chat/model", dict(scope="W1", model=""))[1]["model"], "")
            dfs_web.WORK["enabled"] = False
            self.assertEqual(self.call("POST", "/api/chat/model", dict(scope="W1", model="haiku"))[0], 403)
        finally:
            dfs_web.WORK["enabled"] = True
            dfs_web.CHAT["chats"] = saved

    def test_a_chat_is_titled_through_the_page_and_the_title_is_off_with_the_work(self):
        saved = dfs_web.CHAT["chats"]
        dfs_web.CHAT["chats"] = None
        try:
            status, st, _ = self.call("POST", "/api/chat/title", dict(scope="W1", title=" Where are we "))
            self.assertEqual((status, st["title"]), (200, "Where are we"))
            self.assertEqual(self.call("GET", "/api/chat/W1")[1]["title"], "Where are we")
            self.assertEqual([c["title"] for c in self.call("GET", "/api/chats")[1]["chats"]], ["Where are we"])
            self.assertEqual(self.call("POST", "/api/chat/title", dict(scope="W9", title="x"))[0], 409)
            self.assertEqual(self.call("POST", "/api/chat/title", dict(scope="W1", title="x" * 81))[0], 409)
            self.assertEqual(self.call("POST", "/api/chat/title", dict(scope="W1", title=""))[1]["title"], "")
            dfs_web.WORK["enabled"] = False
            self.assertEqual(self.call("POST", "/api/chat/title", dict(scope="W1", title="x"))[0], 403)
        finally:
            dfs_web.WORK["enabled"] = True
            dfs_web.CHAT["chats"] = saved

    def test_chat_goes_through_the_page_and_is_off_with_the_work(self):
        import stat
        import time as _t
        import test_chat
        stub = self.root / "claude-stub"
        stub.write_text(test_chat.STUB)
        stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
        saved = {k: os.environ.get(k) for k in ("CLAUDE_CMD", "CHAT_STUB_LOG", "HOME", "CHAT_STUB_SAY")}
        os.environ.update(CLAUDE_CMD=str(stub), CHAT_STUB_LOG=str(self.root / "stub.log"), HOME=str(self.root / "home"),
                          CHAT_STUB_SAY="Hello from the agent.")
        (self.root / "home").mkdir()
        dfs_web.CHAT["chats"] = None
        try:
            status, st, _ = self.call("GET", "/api/chat/W1")
            self.assertEqual((status, st["messages"], st["busy"]), (200, [], False))
            self.assertEqual(self.call("GET", "/api/chat/W9")[0], 409)
            self.assertEqual(self.call("POST", "/api/chat/send", dict(scope="W1", message=""))[0], 409)
            status, st, _ = self.call("POST", "/api/chat/send", dict(scope="W1", message="Where are we?"))
            self.assertEqual(status, 200)
            for _ in range(100):
                st = self.call("GET", "/api/chat/W1")[1]
                if not st["busy"]:
                    break
                _t.sleep(0.1)
            self.assertEqual([(m["role"], m["text"][:37]) for m in st["messages"]],
                             [("prompt", "You are talking with the author about"), ("you", "Where are we?"),
                              ("agent", "I read it. Hello from the agent.")])
            status, st, _ = self.call("POST", "/api/chat/interrupt", dict(scope="W1"))
            self.assertEqual((status, st["busy"]), (200, False), "Stop with nothing answering changes nothing")
            self.assertEqual(self.call("POST", "/api/chat/interrupt", dict(scope="W9"))[0], 409)
            self.assertEqual(self.call("POST", "/api/chat/answer", dict(scope="W9", answers=[]))[0], 409)
            self.assertEqual(self.call("POST", "/api/chat/answer", dict(scope="W1", answers=[{"pick": [0]}]))[0], 409,
                             "no chat is open on a screen here, so there is no dialog to press keys into")
            status, st, _ = self.call("POST", "/api/chat/end", dict(scope="W1"))
            self.assertEqual((status, st["ended"]), (200, True), "Archive marks the chat and keeps what was said")
            self.assertTrue(st["messages"])
            self.assertEqual([c["ended"] for c in self.call("GET", "/api/chats")[1]["chats"]], [True])
            self.assertEqual(self.call("POST", "/api/chat/end", dict(scope="W9"))[0], 409)
            status, st, _ = self.call("POST", "/api/chat/unarchive", dict(scope="W1"))
            self.assertEqual((status, st["ended"]), (200, False), "Unarchive puts the chat back in progress")
            self.assertTrue(st["messages"])
            self.assertEqual([c["ended"] for c in self.call("GET", "/api/chats")[1]["chats"]], [False])
            self.assertEqual(self.call("POST", "/api/chat/unarchive", dict(scope="W1"))[0], 409, "a chat in progress is not unarchived")
            self.assertEqual(self.call("POST", "/api/chat/unarchive", dict(scope="W9"))[0], 409)
            self.assertEqual(self.call("POST", "/api/chat/clear", dict(scope="W1"))[0], 404, "the page has no New chat: the route is gone")
            fresh = self.call("POST", "/api/chat/new", dict(task="W1"))[1]["scope"]
            again = self.call("POST", "/api/chat/new", dict(task="W1", archive_old=True))[1]["scope"]
            self.assertNotEqual(fresh, again, "Chat + with archive_old starts a further chat")
            self.assertEqual(self.call("POST", "/api/chat/end", dict(scope=fresh))[0], 409, "a chat with nothing said is not archived")
            dfs_web.WORK["enabled"] = False
            self.assertEqual(self.call("POST", "/api/chat/interrupt", dict(scope="W1"))[0], 403)
            self.assertEqual(self.call("POST", "/api/chat/send", dict(scope="W1", message="hi"))[0], 403)
            self.assertEqual(self.call("GET", "/api/chat/W1")[0], 403)
        finally:
            dfs_web.WORK["enabled"] = True
            dfs_web.CHAT["chats"] = None
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def raise_unchecked(self, body):
        """A raise written as an older one was, before the log refused a second page: the server must still
        treat the pages in it as it always has."""
        ts = dfs_tree.now_ts()
        dfs_tree.write_log_entry("W1", dfs_tree.make_entry(ts, "raise", (), body))
        return ts

    def put_artefact(self, name="0a1b2c.html", title="How the limiter is wired"):
        d = self.root / ".dfs" / "artefacts"
        d.mkdir(parents=True, exist_ok=True)
        (d / name).write_text("<!doctype html><title>%s</title><p>hello</p><button id=dfs-send>Send</button><script>"
                              "document.getElementById('dfs-send').addEventListener('click', () => "
                              "fetch('/artefact-state/%s', {body: JSON.stringify({answer: 'x'})}))</script>"
                              % (title, name))
        (d / "_TEMPLATE.html").write_text("<title>template</title>")
        (self.root / ".dfs" / "secret.html").write_text("<title>not an artefact</title>")

    def test_artefacts_are_served_sandboxed_and_only_by_bare_name(self):
        self.put_artefact()
        status, raw, r = self.call("GET", "/artefacts/0a1b2c.html")
        self.assertEqual((status, r.getheader("Content-Type")), (200, "text/html; charset=utf-8"))
        csp = r.getheader("Content-Security-Policy")
        self.assertIn("sandbox", csp)
        self.assertIn("default-src 'none'", csp)
        for bad in ("/artefacts/../secret.html", "/artefacts/%2e%2e/secret.html", "/artefacts/missing.html",
                    "/artefacts/.hidden.html", "/artefacts/0a1b2c.py", "/artefacts/sub/x.html", "/artefacts/"):
            self.assertEqual(self.call("GET", bad)[0], 404, bad)

    def test_an_artefact_and_a_picture_are_revalidated_with_an_etag_and_a_repeat_costs_a_304(self):
        import base64
        self.put_artefact()
        status, raw, r = self.call("GET", "/artefacts/0a1b2c.html")
        tag = r.getheader("ETag")
        self.assertEqual((status, bool(tag), r.getheader("Cache-Control")), (200, True, "no-cache"))
        status, raw, r = self.call("GET", "/artefacts/0a1b2c.html", headers={"If-None-Match": tag})
        self.assertEqual((status, raw, r.getheader("ETag"), r.getheader("Content-Security-Policy") is not None),
                         (304, b"", tag, True))
        self.assertIsNone(r.getheader("Content-Encoding"))
        status, raw, r = self.call("GET", "/artefacts/0a1b2c.html", headers={"If-None-Match": 'W/"other", ' + tag})
        self.assertEqual(status, 304)
        status, _, r = self.call("GET", "/artefacts/0a1b2c.html", headers={"If-None-Match": 'W/"other"'})
        self.assertEqual((status, r.getheader("ETag")), (200, tag))
        (self.root / ".dfs" / "artefacts" / "0a1b2c.html").write_text("<title>changed</title>")     # rewritten under the same name
        status, _, r = self.call("GET", "/artefacts/0a1b2c.html", headers={"If-None-Match": tag})
        self.assertEqual((status, r.getheader("ETag") != tag), (200, True))
        png = b"\x89PNG\r\n\x1a\n" + b"pixels"
        self.call("POST", "/api/background-image", dict(image=base64.b64encode(png).decode()))
        status, raw, r = self.call("GET", "/background-image")
        tag = r.getheader("ETag")
        self.assertEqual((status, raw, r.getheader("Cache-Control"), len(r.msg.get_all("Cache-Control"))), (200, png, "no-cache", 1))
        status, raw, r = self.call("GET", "/background-image", headers={"If-None-Match": tag})
        self.assertEqual((status, raw), (304, b""))

    def test_a_worked_task_and_its_pages_are_served_from_its_item_worktree(self):
        """The branch's copy is what the page shows while the item is worked: its tree,
        and a page a session made there that the main checkout does not have."""
        wt = self.root / ".dfs" / "worktrees" / "W1"
        r = subprocess.run("git -c user.name=t -c user.email=t@t worktree add -q %s -b dfs/W1" % wt,
                           shell=True, cwd=self.root, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        (wt / ".dfs" / "artefacts").mkdir()
        (wt / ".dfs" / "artefacts" / "9f9f9f.html").write_text("<title>made on the branch</title>")
        self.assertEqual(self.call("GET", "/artefacts/9f9f9f.html")[0], 200)
        self.assertEqual(self.call("GET", "/artefacts/8e8e8e.html")[0], 404)
        mine = (wt / ".dfs" / "items" / "W1.md")
        mine.write_text(mine.read_text().replace("## Tree\n", "## Tree\n\n### W1.7 · only on the branch\nStatus: open\n", 1))
        status, data, _ = self.call("GET", "/api/task/W1")
        self.assertEqual(status, 200)
        self.assertIn("W1.7", json.dumps(data))
        self.assertIn(str(mine), [p for p, _ in dfs_web.roadmap_signature() if p == str(mine)])

    def test_a_task_is_answered_from_the_last_read_until_a_file_it_came_from_changes(self):
        """W248: a link to a task waited on a rebuild of its page data (0.1 to 0.4 s for a large task)
        every time. It is kept by the stamps of the task's files and the artefact directories; the
        chains are read afresh; a file written within the clock tick of the build is never trusted."""
        item = self.root / ".dfs" / "items" / "W1.md"
        log = self.root / ".dfs" / "items" / "W1.log.md"
        old = time.time_ns() - 10**10
        for p in (item, log, self.root / ".dfs" / "artefacts"):
            if p.exists():
                os.utime(p, ns=(old, old))
        real = dfs_tree.load
        with mock.patch.object(dfs_web.dfs_tree, "load", side_effect=real) as built:
            first = self.call("GET", "/api/task/W1?archived=1")[1]        # as the page asks
            self.call("GET", "/api/task/W1?archived=1")
            self.assertEqual(built.call_count, 1)                       # the second read built nothing
            with mock.patch.object(dfs_web, "runs_for", return_value=["a chain"]):
                self.assertEqual(self.call("GET", "/api/task/W1")[1]["runs"], ["a chain"])
            self.assertEqual(built.call_count, 1)                       # and the chains were read afresh
            item.write_text(item.read_text().replace("Check under churn", "Check under load"))
            os.utime(item, ns=(old, old))                               # the same mtime: the size shows it
            self.assertEqual(item.stat().st_mtime_ns, old)
            third = self.call("GET", "/api/task/W1")[1]
            self.assertEqual(built.call_count, 2)
            self.assertNotEqual(first["rows"], third["rows"])
            self.assertIn("Check under load", json.dumps(third))
            self.call("GET", "/api/task/W1")
            self.assertEqual(built.call_count, 2)
            with open(log, "a") as fh:                                   # a log entry is a write to the task too
                fh.write("\n- 2026-09-25T09:10:00Z · note · W1.3\n  A word.\n")
            os.utime(log, ns=(old, old))
            self.call("GET", "/api/task/W1")
            self.assertEqual(built.call_count, 3)
            with mock.patch.object(dfs_web, "TASK_CACHE_TTL", 0.0):      # what the stamps do not show ages out
                self.call("GET", "/api/task/W1")
            self.assertEqual(built.call_count, 4)

    def test_a_task_written_just_now_is_never_kept(self):
        """A write in the same clock tick as the last keeps the mtime, and may keep the size: a file as
        young as the tick is read again on every request."""
        item = self.root / ".dfs" / "items" / "W1.md"
        item.write_text(item.read_text())                               # as new as it can be
        real = dfs_tree.load
        with mock.patch.object(dfs_web.dfs_tree, "load", side_effect=real) as built:
            self.call("GET", "/api/task/W1")
            self.call("GET", "/api/task/W1")
            self.assertEqual(built.call_count, 2)

    def test_a_node_row_carries_what_is_below_it_for_the_fold_chips(self):
        f = self.root / ".dfs" / "items" / "W1.md"
        f.write_text(f.read_text().replace(
            "## Tree\n", "## Tree\n\n### W1.7 · top\nStatus: confirmed\nDetermination: ok.\n\n"
            "### W1.8 · unfinished\nParent: W1.7\nStatus: open\nApproach: a.\n\n"
            "### W1.9 · assumed\nParent: W1.8\nStatus: open\nApproach: b.\n"
            "Hypothesis: it holds. Wrong if it does not.\n", 1))
        rows = {r["id"]: r for r in self.call("GET", "/api/task/W1")[1]["rows"] if r["kind"] == "node"}
        self.assertEqual(rows["W1.7"]["under"], {"raises": 0, "open": 2, "assumes": 1})
        self.assertEqual(rows["W1.9"]["under"], {"raises": 0, "open": 0, "assumes": 0})

    def test_the_signature_moves_when_a_file_changes_size_within_the_same_mtime(self):
        """A rewrite in the same clock tick as the last keeps the mtime: the size is what shows it."""
        f = self.root / ".dfs" / "items" / "W1.md"
        st = f.stat()
        key = str(f)
        before = dict(dfs_web.roadmap_signature())[key]
        f.write_text(f.read_text() + "\nmore\n")
        os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertEqual(f.stat().st_mtime_ns, st.st_mtime_ns)
        self.assertNotEqual(dict(dfs_web.roadmap_signature())[key], before)

    def page_call(self, method, page, body=None, origin="null"):
        """What a sandboxed page sends: a plain-text body (no preflight) and the origin `null`."""
        headers = {"Origin": origin} if origin else {}
        return self.call(method, "/artefact-state/" + page, None if body is None else json.dumps(body),
                         ctype="text/plain", headers=headers)

    def test_an_answer_page_reaches_its_state_by_an_address_relative_to_itself(self):
        # The template builds `'../artefact-state/' + <its file name>`; a page made when it said `'/artefact-state/'` is
        # served saying the relative one. Both resolve to the sibling route under any prefix.
        from urllib.parse import urljoin
        template = (HERE.parent / "templates" / "_TEMPLATE_ANSWER.html").read_text()
        self.assertIn("'../artefact-state/' + location.pathname", template)
        self.assertNotIn("'/artefact-state/'", template)
        d = self.root / ".dfs" / "artefacts"
        d.mkdir(parents=True, exist_ok=True)
        (d / "old.html").write_text("<script>var API = ok ? '/artefact-state/' + location.pathname.split('/').pop() : '';</script>")
        (d / "new.html").write_text("<script>var API = ok ? " + "'../artefact-state/' + location.pathname.split('/').pop() : '';</script>")
        for name in ("old.html", "new.html"):
            page = self.call("GET", "/artefacts/" + name)[1].decode()
            self.assertIn("'../artefact-state/' + location.pathname", page, name)
            self.assertNotIn("'/artefact-state/'", page, name)
        for prefix in ("/", "/dfs/"):
            self.assertEqual(urljoin(prefix + "artefacts/old.html", "../artefact-state/old.html"), prefix + "artefact-state/old.html")
        self.assertEqual(self.page_call("GET", "old.html")[0], 200)

    def test_a_page_may_reach_only_its_own_state_and_is_served_with_the_right_to(self):
        self.put_artefact()
        csp = self.call("GET", "/artefacts/0a1b2c.html")[2].getheader("Content-Security-Policy")
        self.assertIn("connect-src 'self'", csp)
        status, data, r = self.page_call("GET", "0a1b2c.html")
        self.assertEqual((status, data, r.getheader("Access-Control-Allow-Origin")),
                         (200, {"state": None, "answered": None, "raise": None, "node": None}, "*"))
        status, data, r = self.page_call("POST", "0a1b2c.html", {"state": {"chosen": "b", "knob": 7}})
        self.assertEqual((status, data["state"]), (200, {"chosen": "b", "knob": 7}))
        self.assertEqual(self.page_call("GET", "0a1b2c.html")[1]["state"], {"chosen": "b", "knob": 7})
        self.assertTrue((self.root / ".dfs" / "artefact-state" / "0a1b2c.html.json").is_file())
        for bad in ("missing.html", "..%2fsecret.html", "0a1b2c.png", ".hidden.html", "sub/x.html", ""):
            self.assertEqual(self.page_call("GET", bad)[0], 404, bad)
            self.assertEqual(self.page_call("POST", bad, {"state": 1})[0], 404, bad)
        self.assertEqual(self.page_call("POST", "0a1b2c.html", {"state": 1}, origin="https://elsewhere.example")[0], 403)
        self.assertEqual(self.call("POST", "/artefact-state/0a1b2c.html", "[1]", ctype="text/plain")[0], 400)
        self.assertEqual(self.call("POST", "/artefact-state/0a1b2c.html", "{", ctype="text/plain")[0], 400)

    def test_the_api_still_refuses_what_a_sandboxed_page_can_send(self):
        self.put_artefact()
        ts = dfs_tree.append_log("W1", "raise", (), "Which?\nAnswer with: .dfs/artefacts/0a1b2c.html")
        body = dict(task="W1", ts=ts, body="Forged.")
        self.assertEqual(self.call("POST", "/api/answer", json.dumps(body), ctype="text/plain",
                                   headers={"Origin": "null"})[0], 403)
        self.assertEqual(self.call("POST", "/api/answer", body, headers={"Origin": "null"})[0], 403)
        self.assertEqual([e for e in self.log() if e["kind"] == "answer"], [])

    def test_the_page_a_raise_names_records_the_answer_and_no_other_page_can(self):
        self.put_artefact()
        self.put_artefact("other.html", "Another page")
        ts = self.raise_unchecked("Which design? Look at .dfs/artefacts/other.html, then\n"
                                  "Answer with: .dfs/artefacts/0a1b2c.html\nI would pick A.")
        self.assertEqual(self.page_call("GET", "0a1b2c.html")[1]["raise"], {"task": "W1", "ts": ts})
        self.assertIsNone(self.page_call("GET", "other.html")[1]["raise"])
        status, data, _ = self.page_call("POST", "other.html", {"answer": "From the wrong page."})
        self.assertEqual((status, [e for e in self.log() if e["kind"] == "answer"]), (409, []))
        self.assertEqual(self.page_call("POST", "0a1b2c.html", {"answer": "  "})[0], 400)
        status, data, _ = self.page_call("POST", "0a1b2c.html", {"state": {"pick": "A"}, "answer": "Design A, because it is smaller."})
        self.assertEqual((status, data["answered"], data["raise"], data["state"]),
                         (200, {"task": "W1", "ts": ts}, None, {"pick": "A"}))
        answers = [e for e in self.log() if e["kind"] == "answer"]
        self.assertEqual([(e["args"], e["body"].strip()) for e in answers], [([ts], "Design A, because it is smaller.")])
        self.assertNotIn(ts, [r["ts"] for r in dfs_tree.open_raises(dfs_tree.load("W1"))])
        self.assertEqual(self.page_call("POST", "0a1b2c.html", {"answer": "Again."})[0], 409)

    def test_a_refused_answer_leaves_the_kept_state_and_a_bad_length_says_why(self):
        self.put_artefact()
        self.page_call("POST", "0a1b2c.html", {"state": {"pick": "A"}})
        self.assertEqual(self.page_call("POST", "0a1b2c.html", {"state": {"pick": "B"}, "answer": "Mine."})[0], 409)
        self.assertEqual(self.page_call("GET", "0a1b2c.html")[1]["state"], {"pick": "A"})
        status, data, r = self.call("POST", "/artefact-state/0a1b2c.html", "{}", ctype="text/plain",
                                    headers={"Content-Length": "many"})
        self.assertEqual((status, r.getheader("Access-Control-Allow-Origin")), (400, "*"))

    def assume(self, page="0a1b2c.html"):
        f = self.root / ".dfs" / "items" / "W1.md"
        f.write_text(f.read_text().replace(
            "Approach: Run test_churn.py", "Hypothesis: Churn is from many clients. Wrong if one client. "
            ".dfs/artefacts/%s\nApproach: Run test_churn.py" % page))

    def test_the_page_a_hypothesis_names_corrects_its_node_and_no_other_page_can(self):
        self.put_artefact()
        self.put_artefact("other.html", "Another page")
        self.assume()
        self.assertEqual(self.page_call("GET", "0a1b2c.html")[1]["node"], {"task": "W1", "id": "W1.3"})
        rows = {r["key"]: r for r in self.task()["rows"]}
        self.assertEqual((rows["W1.3"]["page"], rows["W1.1"]["page"]), ("0a1b2c.html", ""),
                         "the row tells the page which artefact is its node's")
        self.assertIsNone(self.page_call("GET", "other.html")[1]["node"])
        post = lambda page, **b: self.page_call("POST", page, b)[0]
        self.assertEqual(post("other.html", directive="From the wrong page."), 409)
        self.assertEqual(post("0a1b2c.html", directive=" "), 400)
        self.assertEqual(post("0a1b2c.html", verdict="maybe", answer="x"), 400)
        self.assertEqual(post("0a1b2c.html", verdict="confirmed", answer="Fine."), 400,
                         "confirming is gone: the page is told to give a directive")
        self.assertEqual([e for e in self.log() if e["kind"] == "correct"], [])
        status, data, _ = self.page_call("POST", "0a1b2c.html", {
            "state": {"pick": "one"}, "directive": "It was one client."})
        self.assertEqual((status, data["answered"], data["node"], data["state"]),
                         (200, {"task": "W1", "node": "W1.3"}, None, {"pick": "one"}))
        e = [e for e in self.log() if e["kind"] == "correct"][-1]
        self.assertEqual((e["args"], e["body"].strip()), (["W1.3"], "It was one client."))
        self.assertEqual(post("0a1b2c.html", directive="Again."), 409,
                         "the author has corrected it; the page no longer decides it")

    def test_a_page_made_before_one_correction_still_refutes_its_node(self):
        self.put_artefact()
        self.assume()
        status, data, _ = self.page_call("POST", "0a1b2c.html", {"verdict": "refuted", "answer": "It was one client."})
        self.assertEqual((status, data["answered"]), (200, {"task": "W1", "node": "W1.3"}))
        e = [e for e in self.log() if e["kind"] == "correct"][-1]
        self.assertEqual((e["args"], e["body"].strip()), (["W1.3"], "It was one client."))

    def test_a_parked_nodes_page_decides_nothing(self):
        self.put_artefact()
        self.assume()
        f = self.root / ".dfs" / "items" / "W1.md"
        f.write_text(f.read_text().replace("Status: open\nHypothesis", "Status: parked\nHypothesis"))
        self.assertIsNone(self.page_call("GET", "0a1b2c.html")[1]["node"])
        self.assertEqual(self.page_call("POST", "0a1b2c.html", {"directive": "x"})[0], 409)

    def test_a_raise_that_names_no_answering_page_is_answered_by_no_page(self):
        self.put_artefact()
        self.raise_unchecked("Which design? See .dfs/artefacts/0a1b2c.html")
        self.assertEqual(self.page_call("POST", "0a1b2c.html", {"answer": "Mine."})[0], 409)
        self.assertEqual([e for e in self.log() if e["kind"] == "answer"], [])

    def test_a_raise_cannot_name_an_answering_page_that_cannot_answer(self):
        self.put_artefact()
        (self.root / ".dfs" / "artefacts" / "still.html").write_text("<title>A picture</title><p>hello</p>")
        with self.assertRaisesRegex(ValueError, "cannot answer"):
            dfs_tree.append_log("W1", "raise", (), "Which?\nAnswer with: .dfs/artefacts/still.html")
        # The route and the word are not a form: a page that posts on load answers nothing the author chose.
        (self.root / ".dfs" / "artefacts" / "noform.html").write_text(
            "<p>hello</p><script>fetch('/artefact-state/noform.html', {body: JSON.stringify({answer: 'x'})})</script>")
        with self.assertRaisesRegex(ValueError, "needs a form"):
            dfs_tree.append_log("W1", "raise", (), "Which?\nAnswer with: .dfs/artefacts/noform.html")
        # A text box and a handler are a form with no way to send it: the page needs a submit button.
        (self.root / ".dfs" / "artefacts" / "nobutton.html").write_text(
            "<!-- answer /artefact-state/nobutton.html --><textarea id=a></textarea>"
            "<script>document.getElementById('a').addEventListener('input', function () {})</script>")
        with self.assertRaisesRegex(ValueError, "submit button"):
            dfs_tree.append_log("W1", "raise", (), "Which?\nAnswer with: .dfs/artefacts/nobutton.html")
        # Buttons that only pick an option are not the button that sends the answer.
        picks = ("<textarea id=a></textarea><button id=x>Option A</button><button id=y>Option B</button>"
                 "<script>x.addEventListener('click', f);y.addEventListener('click', f);"
                 "fetch('/artefact-state/pick.html', {body: JSON.stringify({answer: 'x'})})</script>")
        for name, page in (("pick.html", picks),
                           ("incomment.html", picks + "<!-- <button id=dfs-send>Send</button> $('dfs-send').onclick=f -->"),
                           ("unused.html", picks + "<button id=dfs-send>Send</button>")):
            (self.root / ".dfs" / "artefacts" / name).write_text(page)
            with self.assertRaisesRegex(ValueError, "do not send"):
                dfs_tree.append_log("W1", "raise", (), "Which?\nAnswer with: .dfs/artefacts/%s" % name)
        dfs_tree.append_log("W1", "raise", (), "Which?\nAnswer with: .dfs/artefacts/0a1b2c.html")
        # The template's own options are placeholders: the author would send one as their answer.
        shutil.copy(Path(__file__).resolve().parent.parent / "templates" / "_TEMPLATE_ANSWER.html",
                    self.root / ".dfs" / "artefacts" / "tpl.html")
        with self.assertRaisesRegex(ValueError, "placeholders"):
            dfs_tree.append_log("W1", "raise", (), "Which?\nAnswer with: .dfs/artefacts/tpl.html")

    def test_a_raise_cannot_name_a_page_that_is_not_its_answer_page(self):
        self.put_artefact()
        self.put_artefact("other.html", "Another page")
        # A page linked "to look at" is a page with nothing to press: the log refuses it, with or without an answer page.
        for body in ("Which?\nSee .dfs/artefacts/other.html", "Which?\nSee 8e1a0c2b-1f3d-4a5e-9b7c-0d2e4f6a8b1c.html",
                     "Which? Look at .dfs/artefacts/other.html, then\nAnswer with: .dfs/artefacts/0a1b2c.html"):
            with self.assertRaisesRegex(ValueError, "not its answer page"):
                dfs_tree.append_log("W1", "raise", (), body)
        # The answer page named again, a screenshot and an ordinary reference to a .html file are not second pages.
        before = len([e for e in self.log() if e["kind"] == "raise"])
        dfs_tree.append_log("W1", "raise", (), "Which? See .dfs/artefacts/0a1b2c.html and .dfs/artefacts/x.png\n"
                            "Answer with: .dfs/artefacts/0a1b2c.html")
        self.assertEqual(len([e for e in self.log() if e["kind"] == "raise"]), before + 1)

    def test_a_button_in_a_comment_is_not_a_submit_button(self):
        self.assertFalse(dfs_tree.has_submit_button("<!-- <button>Send</button> --><textarea></textarea>"))
        self.assertTrue(dfs_tree.has_submit_button("<!-- note --><button>Send</button>"))

    def test_a_raise_cannot_name_an_answering_page_that_does_not_exist(self):
        with self.assertRaises(ValueError):
            dfs_tree.append_log("W1", "raise", (), "Which?\nAnswer with: .dfs/artefacts/nothing.html")
        self.assertEqual(dfs_tree.answer_page("Answer with: gone.html"), "gone.html")
        self.assertIsNone(dfs_tree.answer_page("Look at .dfs/artefacts/x.html. Answer with words."))

    def test_an_attachment_is_kept_as_an_artefact_and_its_reference_names_it_in_the_text(self):
        import base64
        png = b"\x89PNG\r\n\x1a\n" + b"pixels"
        send = lambda name, raw: self.call("POST", "/api/attach", dict(name=name, data=base64.b64encode(raw).decode()))
        status, body, _ = send("the [bad] bar.png", png)
        self.assertEqual(status, 200, body)
        shot = body["file"]
        self.assertRegex(shot, r"^[0-9a-f-]{36}\.png$")
        self.assertEqual(body["ref"], "![the bad bar.png](.dfs/artefacts/%s)" % shot)
        self.assertEqual((self.root / ".dfs" / "artefacts" / shot).read_bytes(), png)
        status, body, _ = send("notes.PDF", b"%PDF-1.4 ...")
        doc = body["file"]
        self.assertEqual((status, body["ref"]), (200, "[notes.PDF](.dfs/artefacts/%s)" % doc))
        self.assertEqual(send("photo.jpeg", b"\xff\xd8\xff...")[1]["file"][-4:], ".jpg")
        self.assertEqual(send("log.txt", b"line")[0], 200)
        text = "see [the notes](.dfs/artefacts/%s) and ![the bad bar.png](.dfs/artefacts/%s)" % (doc, shot)
        self.assertEqual({a["file"]: a["title"] for a in dfs_web.artefacts_for(text)},
                         {doc: "the notes", shot: shot}, "a document's tile is named for what the author called it")
        status, raw, r = self.call("GET", "/artefacts/" + doc)
        self.assertEqual((status, raw, r.getheader("Content-Type"), r.getheader("X-Content-Type-Options")),
                         (200, b"%PDF-1.4 ...", "application/pdf", "nosniff"))
        self.assertEqual(r.getheader("Content-Disposition"), 'attachment; filename="%s"' % doc)
        self.assertIn("sandbox", r.getheader("Content-Security-Policy"))
        dfs_tree.append_log("W1", "answer", (), "Like this: ![bar](.dfs/artefacts/%s), and [notes](.dfs/artefacts/%s)." % (shot, doc))
        arts = self.call("GET", "/api/task/W1")[1]["artefacts"]
        self.assertEqual([(a["file"], a["kind"]) for a in arts], [(shot, "image"), (doc, "file")])
        for bad, code in ((dict(name="x.png"), 400), (dict(data="eA=="), 400), (dict(name="x.png", data="not base64!"), 400),
                          (dict(name="x.png", data=""), 400), (dict(name="x.exe", data="eA=="), 415),
                          (dict(name="x.html", data="eA=="), 415), (dict(name="x.png", data=base64.b64encode(b"GIF89a").decode()), 415),
                          (dict(name="x.png", data=base64.b64encode(png + b"\0" * dfs_paths.IMAGE_MAX).decode()), 413)):
            self.assertEqual(self.call("POST", "/api/attach", bad)[0], code, str(bad)[:40])
        big = png + b"\0" * (2 * dfs_web.MAX_BODY)        # a picture past the usual body limit
        self.assertEqual(send("big.png", big)[0], 200)
        self.assertEqual(self.call("POST", "/api/attach", dict(name="x.png", data=""), headers={"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(len(list((self.root / ".dfs" / "artefacts").iterdir())), 5)

    def test_a_task_lists_only_the_artefacts_it_names(self):
        self.put_artefact()
        self.put_artefact("standing-map.html", "The standing map")
        self.raise_unchecked("Which design? See .dfs/artefacts/0a1b2c.html, "
                             "or http://localhost:3016/0a1b2c.html, or gone.html.")
        arts = self.call("GET", "/api/task/W1")[1]["artefacts"]
        self.assertEqual([(a["file"], a["title"]) for a in arts],
                         [("0a1b2c.html", "How the limiter is wired")])

    def test_a_tasks_artefacts_are_newest_first_by_when_git_added_them(self):
        """The prose names old, mid, new in that order; the list is the reverse, by the author time of the adding commit."""
        for name, day in (("old.html", "2024-01-01"), ("mid.html", "2024-02-01"), ("new.html", "2024-03-01")):
            self.put_artefact(name, name)
            env = dict(os.environ, GIT_AUTHOR_DATE=day + "T12:00:00Z", GIT_COMMITTER_DATE="2030-01-01T00:00:00Z")
            subprocess.run("git add .dfs/artefacts/%s && git -c user.name=t -c user.email=t@t commit -qm %s" % (name, name),
                           shell=True, cwd=self.root, check=True, env=env)
        self.raise_unchecked("See old.html, then mid.html, then new.html.")
        arts = self.call("GET", "/api/task/W1")[1]["artefacts"]
        self.assertEqual([a["file"] for a in arts], ["new.html", "mid.html", "old.html"])

    def test_an_artefact_git_does_not_know_is_dated_by_its_file_and_sorts_by_that(self):
        self.put_artefact("tracked.html", "t")
        env = dict(os.environ, GIT_AUTHOR_DATE="2020-01-01T12:00:00Z")
        subprocess.run("git add .dfs/artefacts/tracked.html && git -c user.name=t -c user.email=t@t commit -qm t",
                       shell=True, cwd=self.root, check=True, env=env)
        self.put_artefact("fresh.html", "f")      # never committed: its mtime (now) is later than 2020
        self.raise_unchecked("See tracked.html and fresh.html.")
        arts = self.call("GET", "/api/task/W1")[1]["artefacts"]
        self.assertEqual([a["file"] for a in arts], ["fresh.html", "tracked.html"])

    def test_an_artefact_carries_when_it_was_made_for_the_viewer_header(self):
        self.put_artefact("dated.html", "dated")
        env = dict(os.environ, GIT_AUTHOR_DATE="2024-03-05T12:30:00Z")
        subprocess.run("git add .dfs/artefacts/dated.html && git -c user.name=t -c user.email=t@t commit -qm d",
                       shell=True, cwd=self.root, check=True, env=env)
        self.raise_unchecked("See dated.html.")
        arts = self.call("GET", "/api/task/W1")[1]["artefacts"]
        self.assertEqual([a["made"] for a in arts], [1709641800])

    def test_a_task_lists_screenshots_as_images_beside_the_pages(self):
        self.put_artefact()
        d = self.root / ".dfs" / "artefacts"
        for n in ("shot-1.png", "other.svg", "_scratch.png", ".hidden.png", "notes.txt"):
            (d / n).write_bytes(b"x")
        dfs_tree.append_log("W1", "raise", (), "Looks like ![the bar](.dfs/artefacts/shot-1.png) not gone.png.")
        arts = self.call("GET", "/api/task/W1")[1]["artefacts"]
        self.assertEqual([(a["file"], a["kind"]) for a in arts], [("shot-1.png", "image")])
        self.assertEqual(arts[0]["title"], "shot-1.png")
        self.assertEqual(self.call("GET", "/artefacts/shot-1.png")[2].getheader("Content-Type"), "image/png")

    def test_an_artefact_names_the_first_node_that_names_it(self):
        self.put_artefact("aa.html", "Made by W1.2")
        self.put_artefact("bb.html", "Raised on W1.3")
        d = self.root / ".dfs" / "artefacts"
        for n in ("cc.png", "dd.png"):
            (d / n).write_bytes(b"x")
        f = self.root / ".dfs" / "items" / "W1.md"
        text = f.read_text()
        text = text.replace("drop buckets that", "drop buckets (see .dfs/artefacts/aa.html) that")
        text = text.replace("confirm the table stays", "cite aa.html again, ![shot](.dfs/artefacts/dd.png) and confirm the table stays")
        f.write_text(text)
        dfs_tree.append_log("W1", "raise", ("W1.3",), "Which?\nAnswer with: .dfs/artefacts/bb.html")
        dfs_tree.append_log("W1", "answer", (), "See ![x](.dfs/artefacts/cc.png)")
        want = {"aa.html": "W1.2", "bb.html": "W1.3", "cc.png": "", "dd.png": "W1.3"}
        arts = self.call("GET", "/api/task/W1")[1]["artefacts"]
        self.assertEqual({a["file"]: a["node"] for a in arts}, want)
        # answering the raise takes it off the row, but the page it named is still the node's;
        # a page only the answer names (the card shows the answer) is no node's
        self.put_artefact("ee.html", "Only the answer names it")
        want["ee.html"] = ""
        raise_ts = next(e["ts"] for e in dfs_tree.load("W1")["log"] if e["kind"] == "raise" and "bb.html" in e["body"])
        dfs_tree.append_log("W1", "answer", (raise_ts,), "Take the first. See ee.html")
        arts = self.call("GET", "/api/task/W1")[1]["artefacts"]
        self.assertEqual({a["file"]: a["node"] for a in arts}, want)

    def test_a_done_tasks_summary_screenshot_is_one_of_its_artefacts_and_in_its_summary_row(self):
        """The item shows the change: the Summary section carries the embed, and the image is listed."""
        d = self.root / ".dfs" / "artefacts"
        d.mkdir(parents=True, exist_ok=True)
        (d / "0a1b2c.png").write_bytes(b"\x89PNG")
        done = TASK.split("## Log")[0].replace("Status: open", "Status: confirmed").replace(
            "## Goal", "## Summary\n\nThe bar is wider. ![the wider bar](.dfs/artefacts/0a1b2c.png)\n\n## Goal", 1) + "## Log\n"
        (self.root / ".dfs" / "items" / "W1.md").write_text(done)
        t = self.call("GET", "/api/task/W1")[1]
        self.assertEqual([(a["file"], a["kind"]) for a in t["artefacts"]], [("0a1b2c.png", "image")])
        summary = [r for r in t["rows"] if r["kind"] == "section" and r["name"] == "Summary"]
        self.assertEqual(len(summary), 1)
        self.assertIn("![the wider bar](.dfs/artefacts/0a1b2c.png)", summary[0]["text"])
        self.assertTrue(summary[0]["open"])

    def test_prose_draws_a_named_screenshot_and_links_a_named_page(self):
        """rich() in index.html, run under node (skipped when there is none)."""
        node = shutil.which("node") or os.environ.get("DFS_NODE")
        if not node:
            self.skipTest("no node on PATH (or DFS_NODE) to run the page's rich()")
        src = (HERE / "web" / "index.html").read_text()
        body = src[src.index("const artHref"):src.index("/* Prose is markdown")]
        js = ("const esc = s => String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/\"/g,'&quot;');"
              "const S = {task: {id: 'W1', artefacts: [{file:'s.png',title:'s.png',kind:'image'},"
              "{file:'m.html',title:'The map',kind:'page'}]}};" + body +
              "console.log(JSON.stringify([rich('a ![the bar](.dfs/artefacts/s.png) b'),"
              "rich('.dfs/artefacts/m.html'), rich('artefacts/gone.png <i>'), rich('![x](artefacts/s.png'),"
              "rich('see m.html, or s.png'), rich('not-m.html x/m.html gone.html')]))")
        out = json.loads(subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out[0], 'a <a class="shot" href="#/a/W1/s.png">'
                                 '<img src="artefacts/s.png" alt="the bar" loading="lazy"></a> b')
        self.assertIn('<a class="art" href="#/a/W1/m.html"', out[1])
        self.assertEqual(out[2:4], ["artefacts/gone.png &lt;i>", "![x](artefacts/s.png"])
        # a bare filename of an artefact the task has is linked the same way, relative to the page
        self.assertIn('see <a class="art" href="#/a/W1/m.html"', out[4])
        self.assertIn('or <a class="shot" href="#/a/W1/s.png"', out[4])
        # but not one inside a longer name or path, nor a file the task does not have
        self.assertEqual(out[5], "not-m.html x/m.html gone.html")
        # a link in prose opens the viewer in the page: none opens a window of its own
        self.assertNotIn("target", "".join(out))

    def test_the_phone_page_keeps_its_small_faults_fixed(self):
        """Read from the page's source: a --no-work server's Chats route says chat is off, the fold button is 44px, the phone
        adds a task from a plus button at the bottom right on every width, not from a tab, and a scrolling note box shows a shadow."""
        src = (HERE / "web" / "index.html").read_text()
        css = (HERE / "web" / "design.css").read_text()
        self.assertIn("drawChatsOff(list.off)", src)
        self.assertRegex(src, r"\.row \.fold \{ flex: 0 0 calc\(44px")
        self.assertIn('class="btn primary fab" data-act="newtask" aria-label="Add task">+</button>', src)
        self.assertIn('if (!S.reorder) html += `<div class="fab-gap"></div><button class="btn primary fab"', src)
        self.assertNotIn("tab-add", src)
        self.assertNotRegex(src, r"\.fab, \.fab-gap \{ display: none")
        quote = css[css.index("dialog .quote {"):]
        self.assertIn("no-repeat local", quote[:quote.index("}")])
        # The form is a flex column that scrolls: without `flex: none` the box shrank to its padding (20px) in the
        # Accept dialog of a task with several assumptions, and its notes could not be read.
        self.assertIn("flex: none", quote[:quote.index("}")])
        # The answer page's frame is in the same column: without `flex: none` it shrank to ~150px of its 40dvh, so the
        # options and the Send button inside it could be reached through a slot three lines high.
        frame = css[css.index("dialog .answerpage {"):]
        self.assertIn("flex: none", frame[:frame.index("}")])
        # A raise with an answer page is answered on that page, opened in full in the viewer, not in a frame inside the dialog.
        self.assertIn("if (r && openRaisePage([r])) return;", src)
        self.assertNotIn('Or in your own words, instead of the page"', src.split("function correctForm")[0].split("function answerForm")[1])

    def test_a_raise_with_an_answer_page_is_marked_on_its_row_and_its_card(self):
        """Read from the page's source: the row chip and the raise card both say "answer page" when answerPage() finds one,
        so a tap on the node is not a surprise."""
        src = (HERE / "web" / "index.html").read_text()
        self.assertIn('r.raises.some(answerPage) ? `<span class="tag page"', src)
        self.assertIn('${answerPage(r) ? ` <span class="tag page">answer page</span>` : ""}</h4>', src)

    def test_the_correct_form_says_what_will_happen_and_offers_no_confirm(self):
        """Read from the page's source: the one Correct form asks for a directive only, and says before it is sent that the
        node reads as refuted, nothing is cut for the author, and the next session keeps, reworks or cuts."""
        src = (HERE / "web" / "index.html").read_text()
        i = src.index("function correctForm(id)")
        form = src[i:src.index("/* ── chat: basic", i)]
        self.assertIn("then reads as refuted", form)
        self.assertIn("Nothing is cut for you", form)
        self.assertIn("keeps, reworks or cuts", form)
        self.assertIn('name="body" required', form)
        for old in ('name="verdict"', "park", "Confirm", "Refute"):
            self.assertNotIn(old, form)
        self.assertNotIn("verdict", form[form.index("api("):])

    def test_only_the_chat_about_the_project_button_asks_for_a_fresh_chat(self):
        """Read from the page's source: the project button carries data-fresh, the chat action passes it to chatOpen and
        chatBegin, and /api/chat/open gets it, so an ended project chat starts over; the Chats list rows do not carry it."""
        src = (HERE / "web" / "index.html").read_text()
        self.assertIn('data-act="chat" data-scope="project" data-fresh="1">Chat about the project', src)
        self.assertEqual(src.count('data-fresh="1"'), 1)
        self.assertIn("chat: () => chatOpen(d.scope, !!d.fresh)", src)
        self.assertIn('api("api/chat/open", fresh ? { scope, fresh: true } : { scope })', src)
        self.assertIn('chats().open(need(body, "scope", "a scope"), fresh=bool(body.get("fresh")), summary=bool(body.get("summary")))', (HERE / "web.py").read_text())

    def test_an_answered_message_from_the_viewer_frame_returns_to_the_task(self):
        """Read from the page's source: the listener for the full-screen viewer's frame ignores any other sender,
        then clears the task signature and redraws, so the closed raise is read again."""
        src = (HERE / "web" / "index.html").read_text()
        i = src.index('document.querySelector("iframe.artview")')
        handler = src[i:src.index("});", i)]
        self.assertIn("ev.source !== frame.contentWindow", handler)
        self.assertIn('ev.data.dfs !== "answered"', handler)
        self.assertIn('S.sig = ""; up();', handler)

    def test_the_work_boxs_activity_list_wraps_the_runner_line_and_is_a_44px_target(self):
        """Read from the page's source: the Activity line `$ <path>/run.sh W7 1 (pid N)` is one unbreakable word, which
        pushed the work box sideways at 320px (377 of 320 wide), and the Activity summary was 40px high."""
        src = (HERE / "web" / "index.html").read_text()
        self.assertRegex(src, r"\.work \.ev li span \{[^}]*overflow-wrap: anywhere")
        self.assertRegex(src, r"\.work details > summary \{ min-height: var\(--hit\);")

    def test_the_chats_list_wraps_a_long_word_in_a_rows_last_message(self):
        """Read from the page's source: a row's title and goal wrapped, but its last-message line `.item .why` did not, so one
        long URL or path in a chat's last message ran to 1169px in a 360px column."""
        src = (HERE / "web" / "index.html").read_text()
        self.assertRegex(src, r"\.item \.why \{[^}]*overflow-wrap: anywhere")

    def test_the_viewer_route_and_its_frame_are_keyed_on_task_and_name(self):
        """route() and drawArtefact() in index.html, run under node (skipped when there is none)."""
        node = shutil.which("node") or os.environ.get("DFS_NODE")
        if not node:
            self.skipTest("no node on PATH (or DFS_NODE) to run the page's drawArtefact()")
        src = (HERE / "web" / "index.html").read_text()
        body = (src[src.index("function route() {"):src.index("const go =")]
                + src[src.index("const artefactOf"):src.index("function drawChats")])
        js = ("const esc = s => String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/\"/g,'&quot;');"
              "const location = {hash: '#/a/W1/m%20x.html'};"
              "const view = {dataset: {}, innerHTML: '', classList: {remove() {}},"
              "  querySelector(q) { return /artview/.test(q) && /artview/.test(this.innerHTML) ? 1 : null; }};"
              "const $ = () => view; const S = {task: null};" + body +
              "const out = [route()];"
              "S.task = {artefacts: [{file: 'm.html', title: 'A map', kind: 'page'}]};"
              "drawArtefact({task: 'W1', name: 'm.html'}); out.push(view.innerHTML);"
              "view.innerHTML += '<!-- kept -->'; drawArtefact({task: 'W1', name: 'm.html'}); out.push(view.innerHTML.includes('kept'));"
              "drawArtefact({task: 'W2', name: 'm.html'}); out.push(view.innerHTML.includes('kept'));"
              "drawArtefact({task: 'W2', name: 'gone.html'}); out.push(view.innerHTML);"
              "console.log(JSON.stringify(out))")
        out = json.loads(subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out[0], {"view": "artefact", "task": "W1", "name": "m x.html"})
        self.assertIn('<iframe class="artview" src="artefacts/m.html" title="A map" sandbox="allow-scripts">', out[1])
        self.assertTrue(out[2], "the same artefact is not drawn again, so a push does not reload it")
        self.assertFalse(out[3], "the same name under another task is drawn afresh")
        self.assertIn("No such artefact: gone.html", out[4])
        self.assertNotIn("<iframe", out[4])

    def test_an_assumption_row_in_the_list_and_rail_is_unfilled(self):
        """The task list and the rail mark an assumption by its stripe, so the page shows through."""
        src = (HERE / "web" / "index.html").read_text()
        for sel in (".item.assumes", ".railitem.assumes"):
            rule = re.search(r"^" + re.escape(sel) + r" \{([^}]*)\}", src, re.M)
            self.assertTrue(rule, sel + " has a rule")
            self.assertNotIn("background", rule.group(1), sel + " must not fill the row")
        # a row is a blocker or an assumption, never both, so the red fill never meets the amber stripe
        self.assertEqual(src.count("assumes = !blocks && it.assumptions.length > 0"), 2)

    def test_a_folded_row_draws_the_chips_from_the_rows_under_counts(self):
        """The page's own script cannot run here without node, so the source is read: a folded row,
        and only when not searching, gets underChips(r), and underChips reads r.under."""
        src = (HERE / "web" / "index.html").read_text()
        self.assertIn("folded.has(r.id) && !S.q ? underChips(r) : \"\"", src)
        chips = re.search(r"function underChips\(r\) \{(.*?)\n\}", src, re.S).group(1)
        for part in ("r.under", "u.raises", "u.open", "u.assumes"):
            self.assertIn(part, chips)

    def test_a_task_opens_with_its_branches_folded_and_keeps_the_authors_folds(self):
        """foldByDefault() and unfoldTo() in index.html, run under node (skipped when there is none)."""
        node = shutil.which("node") or os.environ.get("DFS_NODE")
        if not node:
            self.skipTest("no node on PATH (or DFS_NODE) to run the page's fold functions")
        src = (HERE / "web" / "index.html").read_text()
        body = src[src.index("/* A task's branches (nodes that have children) start folded."):src.index("function visibleRows(t) {")]
        js = ("const S = {folded: {}};" + body +
              "const row = (id, p, kids, raises) => ({kind:'node', id, parent:p, kids, raises: raises || [], assumes:false, ask:false});"
              "const t = {id:'T', rows: [{kind:'section'}, row('a','',2), row('b','a',1), row('c','b',0), row('d','a',0), row('e','',0)]};"
              "const out = {};"
              "foldByDefault(t, null); out.first = [...S.folded.T].sort();"
              "S.folded.T.delete('a'); foldByDefault(t, null); out.kept = [...S.folded.T].sort();"      # a second read keeps the author's fold
              "S.folded.T = undefined; foldByDefault(t, 'c'); out.routed = [...S.folded.T].sort();"      # a node opened by link: its way is open
              "const u = {id:'U', rows: [row('a','',2), row('b','a',1), row('c','b',0), row('d','a',1), row('e','d',0,[1])]};"
              "foldByDefault(u, null); out.raised = [...S.folded.U].sort();"      # a raise on e: the way to e is open, the rest stays folded
              "console.log(JSON.stringify(out))")
        got = json.loads(subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(got["first"], ["a", "b"], "the nodes with children start folded, the leaves have nothing to fold")
        self.assertEqual(got["kept"], ["b"], "a task read again keeps the author's folds")
        self.assertEqual(got["routed"], [], "a node opened by link has every ancestor unfolded")
        self.assertEqual(got["raised"], ["b"], "only the way to the raised node opens; other branches stay folded")

    def test_the_first_read_of_a_task_opens_the_way_to_each_raised_node(self):
        """The page's source is read (the node run above is skipped without node)."""
        src = (HERE / "web" / "index.html").read_text()
        body = re.search(r"function foldByDefault\(t, node\) \{(.*?)\n\}", src, re.S).group(1)
        self.assertIn("r.raises.length) unfoldTo(t, r.id)", body)

    def test_reorder_swaps_the_rows_for_ones_that_carry_moves(self):
        """drawTasks() in index.html, run under node (skipped when there is none)."""
        node = shutil.which("node") or os.environ.get("DFS_NODE")
        if not node:
            self.skipTest("no node on PATH (or DFS_NODE) to run the page's drawTasks()")
        src = (HERE / "web" / "index.html").read_text()
        body = src[src.index("function drawTasks("):src.index("// One tap, one move")]
        js = ("const esc = s => String(s), chatOn = () => false, workHtml = () => '', workTags = () => '', iidHtml = s => s, tagHtml = () => '', typingInBox = () => false, findEnter = () => null, findLeave = () => {}, document = {activeElement: null}, pinSizes = null, showArchived = () => false, wide = () => false, tableWide = () => false, listStyle = () => 'card';"
              "const view = {}; const $ = s => s === '#view' ? view : null;"
              "const row = (id, segment) => ({id, goal: 'g', depth: 0, status: 'open', segment, raises: 0,"
              " assumptions: [], rev: '', waiting_on: '', blocked_by: '', why: '', needs_you: false});"
              "const S = {reorder: false, moved: null, pending: new Set(),"
              " state: {needs_you: 0, items: [row('W1', 0), row('W2', 1)]}};" + body +
              "drawTasks(); const off = view.innerHTML; S.reorder = true; drawTasks();"
              "console.log(JSON.stringify([off, view.innerHTML]))")
        off, on = json.loads(subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertNotIn("data-act=\"move\"", off)
        self.assertEqual(off.count('<button class="item'), 2, "a row is one button to open the task")
        self.assertNotIn('<button class="item', on, "a row holding buttons is not itself a button")
        for move in ("break", "stop"):
            self.assertEqual(on.count('data-move="%s"' % move), 2, move)
        self.assertEqual(on.count("Stop break"), 2, "a plain or absent break offers a stop break")
        for move in ("up", "down", "out", "in"):
            self.assertNotIn('data-move="%s"' % move, on, "a drag replaces the up and down buttons, and there are no out and in buttons")
        self.assertEqual(on.count('data-grip="W'), 2, "each row has a grip to drag it by")
        self.assertIn("nest it", on, "the grip says it can nest the row, which the arrow buttons no longer do")
        self.assertNotIn("\u2190", on, "no left arrow")
        self.assertNotIn("\u2192", on, "no right arrow")
        self.assertEqual(on.count("Remove break"), 1, "only W2 sits behind a fence")

    def test_the_grip_nests_and_lifts_a_row_with_the_arrow_keys_and_a_sideways_drag(self):
        """index.html is read as text (there is no node to run it here): the grip's keys and its sideways drag post the
        server's `in` and `out` moves, which test_web checks through /api/order."""
        src = (HERE / "web" / "index.html").read_text()
        self.assertRegex(src, r'ArrowRight:\s*"in"')
        self.assertRegex(src, r'ArrowLeft:\s*"out"')
        self.assertIn('moveTask(D.id, side > 0 ? "in" : "out")', src)
        self.assertIn("in", dfs_web.MOVES)
        self.assertIn("out", dfs_web.MOVES)

    def test_the_table_style_draws_one_row_per_task_on_a_wide_screen_only(self):
        """drawTasks() in index.html, run under node (skipped when there is none): the table style is one
        row per task with a cell for status, review, branch and run; the phone, Reorder and the default stay on the card."""
        node = shutil.which("node") or os.environ.get("DFS_NODE")
        if not node:
            self.skipTest("no node on PATH (or DFS_NODE) to run the page's drawTasks()")
        src = (HERE / "web" / "index.html").read_text()
        body = src[src.index("function drawTasks("):src.index("// One tap, one move")]
        js = ("const esc = s => String(s), chatOn = () => false, workHtml = () => '', workTags = it => it.running ? '<span class=\"tag settled\">running</span>' : '', iidHtml = s => s, tagHtml = () => '', typingInBox = () => false, findEnter = () => null, findLeave = () => {}, document = {activeElement: null}, pinSizes = null, showArchived = () => false;"
              "let isWide = true, style = 'table'; const tableWide = () => isWide, listStyle = () => style;"
              "const view = {}; const $ = s => s === '#view' ? view : null;"
              "const row = (id, extra) => Object.assign({id, goal: 'g' + id, depth: 0, status: 'open', segment: 0, raises: 0,"
              " assumptions: [], rev: '', waiting_on: '', blocked_by: '', why: '', needs_you: false, base: 'main'}, extra);"
              "const S = {reorder: false, moved: null, pending: new Set(), state: {needs_you: 0, items: ["
              "row('W1', {rev: 'rev 2', ahead: 3, running: 'work 1'}), row('W2', {status: 'blocked', blocked_by: 'W1', why: 'held'}),"
              "row('W3', {status: 'done', archivable: true})]}};" + body +
              "const out = {}; drawTasks(); out.table = [view.innerHTML, view.className];"
              "isWide = false; drawTasks(); out.phone = [view.innerHTML, view.className];"
              "isWide = true; S.reorder = true; drawTasks(); out.reorder = [view.innerHTML, view.className];"
              "S.reorder = false; style = 'card'; drawTasks(); out.card = [view.innerHTML, view.className];"
              "console.log(JSON.stringify(out))")
        out = json.loads(subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout)
        html, cls = out["table"]
        self.assertEqual(cls, "col tbl")
        self.assertEqual(html.count(' tbl" data-act="task"'), 3, "a row each")
        self.assertEqual(html.count('class="tblhead"'), 1)
        self.assertIn('aria-pressed="true"', html)
        self.assertIn('class="tag assumption">rev 2<', html, "the review cell")
        self.assertIn("3 not on main", html, "the branch cell")
        self.assertIn("held by W1", html, "the status cell says what holds it")
        self.assertIn('class="why">held<', html, "a blocked task keeps its reason on a line under it")
        self.assertEqual(html.count('data-act="archive"'), 1)
        self.assertEqual(html.count('class="noarch"'), 2)
        for name in ("phone", "reorder", "card"):
            h, c = out[name]
            self.assertEqual(c, "col", name)
            self.assertNotIn("tblhead", h, name)
            self.assertNotIn(" tbl\" data-act", h, name)
        self.assertNotIn("liststyle", out["reorder"][0], "Reorder has no style button")
        self.assertIn('aria-pressed="false"', out["card"][0])
        # the header row is aria-hidden, so each filled cell names its column for a screen reader, and an empty one says nothing
        self.assertIn('<span class="vh">Status: </span>', html)
        self.assertIn('<span class="vh">Review: </span><span class="tag assumption">rev 2<', html)
        self.assertIn('<span class="vh">Branch: </span><span class="tag">3 not on main<', html)
        self.assertIn('<span class="vh">Run: </span><span class="tag settled">running<', html)
        self.assertEqual(html.count('<span class="vh">Review: '), 1, "only W1 has a review cell to name")
        self.assertEqual(html.count('<span class="vh">Run: '), 1, "only W1 is running")

    def test_the_table_needs_the_viewport_and_the_page_without_its_scrollbar_to_be_wide(self):
        """tableWide() and the observer that redraws on a crossing, in index.html, run under node (skipped when there is none)."""
        node = shutil.which("node") or os.environ.get("DFS_NODE")
        if not node:
            self.skipTest("no node on PATH (or DFS_NODE) to run the page's tableWide()")
        src = (HERE / "web" / "index.html").read_text()
        min_line = src[src.index("const TABLE_MIN"):src.index("\n", src.index("const tableWide"))]
        observer = src[src.index("// One redraw path"):src.index('addEventListener("hashchange"')]
        js = ("let mq = true, cw = 1280; const matchMedia = () => ({matches: mq, addEventListener: (_, f) => { media = f; }}); let media = null;"
              "const document = {documentElement: {clientWidth: 0}}; Object.defineProperty(document.documentElement, 'clientWidth', {get: () => cw});"
              + min_line + "\n"
              "const out = {};"
              "out.wide = tableWide(); cw = 1011; out.scrollbar = tableWide(); cw = 1012; out.edge = tableWide(); mq = false; out.narrow = tableWide(); mq = true; cw = 1280;"
              "let renders = 0, fire = null; const render = () => { renders++; };"
              "class ResizeObserver { constructor(f) { fire = f; } observe() {} }"
              + observer + "\n"
              "fire(); out.unchanged = renders; cw = 1000; fire(); out.crossed = renders; fire(); out.again = renders; cw = 1280; fire(); out.back = renders;"
              "console.log(JSON.stringify(out))")
        out = json.loads(subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertTrue(out["wide"])
        self.assertFalse(out["scrollbar"], "a classic scrollbar leaves the page under 1012px though the media query holds")
        self.assertTrue(out["edge"])
        self.assertFalse(out["narrow"])
        self.assertEqual((out["unchanged"], out["crossed"], out["again"], out["back"]), (0, 1, 1, 2), "one redraw per crossing, none when nothing changed")

    def test_a_nested_row_that_only_ends_its_branch_does_not_offer_to_remove_the_break_above(self):
        """drawTasks() in index.html, run under node (skipped when there is none): a break sits between
        root tasks, so a nested last child of a branch is not the task the fence above belongs to."""
        node = shutil.which("node") or os.environ.get("DFS_NODE")
        if not node:
            self.skipTest("no node on PATH (or DFS_NODE) to run the page's drawTasks()")
        src = (HERE / "web" / "index.html").read_text()
        body = src[src.index("function drawTasks("):src.index("// One tap, one move")]
        js = ("const esc = s => String(s), chatOn = () => false, workHtml = () => '', workTags = () => '', iidHtml = s => s, tagHtml = () => '', typingInBox = () => false, findEnter = () => null, findLeave = () => {}, document = {activeElement: null}, pinSizes = null, showArchived = () => false, wide = () => false, tableWide = () => false, listStyle = () => 'card';"
              "const view = {}; const $ = s => s === '#view' ? view : null;"
              "const row = (id, depth, segment) => ({id, goal: 'g', depth, status: 'open', segment, stop: false, raises: 0,"
              " assumptions: [], rev: '', waiting_on: '', blocked_by: '', why: '', needs_you: false});"
              "const S = {reorder: true, moved: null, pending: new Set(), state: {needs_you: 0, items: ["
              "row('A', 0, 0), row('A1', 1, 0), row('B', 0, 1)]}};" + body +
              "drawTasks(); console.log(JSON.stringify(view.innerHTML))")
        html = json.loads(subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout)
        a = html[html.index('data-row="A"'):]
        a1 = html[html.index('data-row="A1"'):html.index('data-row="A"')]
        self.assertIn("Remove the break above", a, "A owns the fence above it")
        self.assertNotIn("Remove the break above", a1, "A1 only ends A's branch")
        self.assertEqual(html.count("Remove the break above"), 1)

    def test_a_task_nested_deeper_than_three_levels_says_its_depth(self):
        """drawTasks() in index.html, run under node (skipped when there is none): the indent stops at
        three levels, so a deeper task carries a `depth N` tag in the card, table and reorder views."""
        node = shutil.which("node") or os.environ.get("DFS_NODE")
        if not node:
            self.skipTest("no node on PATH (or DFS_NODE) to run the page's drawTasks()")
        src = (HERE / "web" / "index.html").read_text()
        body = src[src.index("function drawTasks("):src.index("// One tap, one move")]
        for mode in ("card", "table", "reorder"):
            js = ("const esc = s => String(s), chatOn = () => false, workHtml = () => '', workTags = () => '', iidHtml = s => s, tagHtml = () => '', typingInBox = () => false, findEnter = () => null, findLeave = () => {}, document = {activeElement: null}, pinSizes = null, showArchived = () => false, wide = () => false, tableWide = () => true, finished = () => false, stWord = () => 'open', scrollY = 0, listStyle = () => '%s';" % ("table" if mode == "table" else "card")
                  + "const view = {}; const $ = s => s === '#view' ? view : null;"
                  "const row = (id, depth) => ({id, goal: 'g', depth, status: 'open', segment: 0, stop: false, raises: 0,"
                  " assumptions: [], rev: '', waiting_on: '', blocked_by: '', why: '', needs_you: false});"
                  "const S = {reorder: %s, moved: null, pending: new Set(), state: {needs_you: 0, items: ["
                  "row('D0', 0), row('D3', 3), row('D4', 4), row('D7', 7)]}};" % ("true" if mode == "reorder" else "false")
                  + body + "drawTasks(); console.log(JSON.stringify(view.innerHTML))")
            html = json.loads(subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout)
            self.assertEqual(html.count('class="tag depth"'), 2, mode)
            self.assertIn(">depth 4<", html, mode)
            self.assertIn(">depth 7<", html, mode)
            self.assertNotIn(">depth 3<", html, mode)
            self.assertNotIn(">depth 0<", html, mode)

    def test_a_stop_break_is_drawn_apart_from_a_plain_one_and_offers_to_be_plain(self):
        """drawTasks() in index.html, run under node (skipped when there is none)."""
        node = shutil.which("node") or os.environ.get("DFS_NODE")
        if not node:
            self.skipTest("no node on PATH (or DFS_NODE) to run the page's drawTasks()")
        src = (HERE / "web" / "index.html").read_text()
        body = src[src.index("function drawTasks("):src.index("// One tap, one move")]
        js = ("const esc = s => String(s), chatOn = () => false, workHtml = () => '', workTags = () => '', iidHtml = s => s, tagHtml = () => '', typingInBox = () => false, findEnter = () => null, findLeave = () => {}, document = {activeElement: null}, pinSizes = null, showArchived = () => false, wide = () => false, tableWide = () => false, listStyle = () => 'card';"
              "const view = {}; const $ = s => s === '#view' ? view : null;"
              "const row = (id, segment, stop, w) => ({id, goal: 'g', depth: 0, status: 'open', segment, stop, raises: 0,"
              " assumptions: [], rev: '', waiting_on: w || '', blocked_by: '', why: '', needs_you: false});"
              "const S = {reorder: true, moved: null, pending: new Set(), state: {needs_you: 0, items: ["
              "row('W1', 0, false), row('W2', 1, true), row('W3', 2, false, 'W2')]}};" + body +
              "drawTasks(); console.log(JSON.stringify(view.innerHTML))")
        html = json.loads(subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(html.count('class="break cap stop"'), 1, "only the stop break is drawn as one")
        self.assertEqual(html.count('class="break cap"'), 1)
        self.assertIn("stop break, below is done", html)
        self.assertNotIn("above is done", html)
        self.assertIn("break, waiting on W2", html)
        at = lambda needle: html.index(needle)
        self.assertLess(at('data-row="W3"'), at("break, waiting on W2"), "the reorder rows run last task first")
        self.assertLess(at("break, waiting on W2"), at('data-row="W2"'))
        self.assertLess(at('data-row="W2"'), at("stop break, below is done"))
        self.assertLess(at("stop break, below is done"), at('data-row="W1"'))
        # The buttons act on the break ABOVE the task on the screen: the one right after it in the work order.
        self.assertEqual(html.count("Put a break above"), 1, "only W3, the top task, has no break above it")
        self.assertEqual(html.count("Remove the break above"), 2, "W1 and W2 each have one above them")
        self.assertNotIn("break below", html)
        self.assertEqual(html.count("Plain break"), 1, "the break above W1 is a stop break")
        self.assertEqual(html.count(">Stop break<"), 2, "the break above W2 is plain and W3 has none")
        self.assertIn("Plain break", html[html.index('data-row="W1"'):], "W1 is the last row and offers the plain break")

    def test_the_task_list_is_drawn_last_task_first_with_a_break_under_the_task_it_holds(self):
        """drawTasks() in index.html, run under node: the work climbs the page (skipped when there is none)."""
        node = shutil.which("node") or os.environ.get("DFS_NODE")
        if not node:
            self.skipTest("no node on PATH (or DFS_NODE) to run the page's drawTasks()")
        src = (HERE / "web" / "index.html").read_text()
        body = src[src.index("function drawTasks("):src.index("// One tap, one move")]
        js = ("const esc = s => String(s), chatOn = () => false, workHtml = () => '', workTags = () => '', iidHtml = s => s, tagHtml = () => '', typingInBox = () => false, findEnter = () => null, findLeave = () => {}, document = {activeElement: null}, pinSizes = null, showArchived = () => false, wide = () => false, tableWide = () => false, listStyle = () => 'card';"
              "const view = {}; const $ = s => s === '#view' ? view : null;"
              "const row = (id, segment, w) => ({id, goal: 'g' + id, depth: 0, status: 'open', segment, stop: false, raises: 0,"
              " assumptions: [], rev: '', waiting_on: w || '', blocked_by: '', why: '', needs_you: false});"
              "const S = {reorder: false, moved: null, pending: new Set(), state: {needs_you: 0, items: ["
              "row('W1', 0), row('W2', 1, 'W1'), row('W3', 1, 'W1')]}};" + body +
              "drawTasks(); console.log(JSON.stringify(view.innerHTML))")
        html = json.loads(subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout)
        at = lambda needle: html.index(needle)
        self.assertLess(at('data-id="W3"'), at('data-id="W2"'))
        self.assertLess(at('data-id="W2"'), at("break, waiting on W1"))
        self.assertLess(at("break, waiting on W1"), at('data-id="W1"'))
        self.assertEqual(html.count('class="break cap"'), 1, "the fence sits once, between W2 and W1")

    def test_reorder_drag_and_arrow_keys_mean_up_and_down_on_the_screen(self):
        """siblingsOf() and the arrow-key handler from index.html, under node: the siblings come in screen order,
        and a gap above a row is after its subtree in the order file (skipped when there is no node)."""
        node = shutil.which("node") or os.environ.get("DFS_NODE")
        if not node:
            self.skipTest("no node on PATH (or DFS_NODE) to run the page's drag code")
        src = (HERE / "web" / "index.html").read_text()
        body = src[src.index("const isFence = "):src.index("function dragUpdate(")]
        drag = src[src.index("function dragUpdate("):src.index("function dragEnd(")]
        js = ("var document, window; const CSS = {escape: s => s};"
              "const row = (id, segment, depth) => ({id, depth: depth || 0, segment});"
              "const S = {state: {items: [row('W1', 0), row('W2', 0), row('W2a', 0, 1), row('W3', 1), row('W4', 1)]}};"
              "const marks = []; let SCREEN = [], DRAG = null;"
              "const box = x => ({getBoundingClientRect: () => ({top: SCREEN.indexOf(x) * 10, height: 10})});"
              "const rowOf = id => ({...box(id), style: {}, classList: {add: c => marks.push(id + '.' + c)}});"
              "const $ = sel => box('|' + sel.match(/data-fence=\"(.*)\"/)[1]);"
              + body + drag +
              "const at = (id, y) => { marks.length = 0; document = {querySelectorAll: () => []}; window = {scrollY: 0};"
              " SCREEN = siblingsOf(id); DRAG = {id, y, y0: y, scroll0: 0, sibs: SCREEN, span: spanOf(id), drop: null}; dragUpdate();"
              " return [DRAG.drop, marks.slice()]; };"
              "console.log(JSON.stringify({sibs: siblingsOf('W3'), here: at('W4', 3), belowW3: at('W4', 20), aboveW2: at('W4', 30)}))")
        out = json.loads(subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out["sibs"], ["W4", "W3", "|W3", "W2", "W1"], "last task first, a break after the task it holds")
        self.assertEqual(out["here"], [None, []], "dropped back where it is changes nothing")
        # the gap over the break is the end of the segment above it: below W3 on the screen, before it in the order file
        self.assertEqual(out["belowW3"], [{"target": "W3", "where": "before"}, ["W3.drop-after"]])
        # the gap under the break is above W2 on the screen: after W2's subtree, whose top row on the screen is its last descendant
        self.assertEqual(out["aboveW2"], [{"target": "W2", "where": "after"}, ["W2a.drop-before"]])
        keys = src[src.index('document.addEventListener("keydown", async e => {\n  const g = e.target.closest'):]
        keys = keys[:keys.index("});")]
        self.assertIn('e.key === "ArrowUp" ? "up" : "down"', keys, "the arrow keys move a row up and down the screen")

    def test_reorder_guess_moves_up_the_screen_later_in_the_order(self):
        """guessMove() from index.html, under node: the drawn guess agrees with what the server writes for up and down."""
        node = shutil.which("node") or os.environ.get("DFS_NODE")
        if not node:
            self.skipTest("no node on PATH (or DFS_NODE) to run the page's move code")
        src = (HERE / "web" / "index.html").read_text()
        guess = src[src.index("function guessMove("):src.index("let SENT = 0")]
        js = ("const row = (id, segment) => ({id, depth: 0, segment});"
              "const S = {state: {items: [row('W1', 0), row('W2', 0), row('W3', 0)]}};" + guess +
              "const ids = s => s && s.items.map(x => x.id).join();"
              "console.log(JSON.stringify({up: ids(guessMove('W2', 'up')), down: ids(guessMove('W2', 'down')),"
              " top: ids(guessMove('W3', 'up')), bottom: ids(guessMove('W1', 'down'))}))")
        out = json.loads(subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, {"up": "W1,W3,W2", "down": "W2,W1,W3", "top": None, "bottom": None},
                         "up the screen is later in the work order, and the top row cannot go further up")

    def test_start_work_asks_nothing_and_its_note_carries_the_permission_warning(self):
        """index.html read as text (no node needed): the work starts at once, so no confirmation dialog
        is left, and the note under Start work says what a work does, since no dialog does."""
        src = (HERE / "web" / "index.html").read_text()
        self.assertNotIn("Start the work?", src)
        note = src[src.index('id="workhow"'):]
        note = note[:note.index("</p>")]
        self.assertIn("permission prompts off", note)
        start = src[src.index("async function workStart()"):src.index("async function workStop()")]
        self.assertNotIn("form(", start, "Start work opens no dialog")
        self.assertIn("workStarting", start, "a second click while the request is out sends nothing")

    def test_every_kind_of_button_looks_different_when_pressed(self):
        """design.css and index.html's style, run in headless chromium (skipped when there is none): one of
        each control, with `:active` swapped for a class, changes its computed background (or, for the
        primary button, its opacity) when pressed, also with `:hover` forced on every control (only rows have
        a hover fill to beat). A Reorder row, whose button is pressed, keeps its look."""
        chrome = (os.environ.get("DFS_CHROMIUM") or shutil.which("chromium") or shutil.which("chromium-browser")
                  or shutil.which("google-chrome"))
        if not chrome:
            self.skipTest("no chromium on PATH (or DFS_CHROMIUM) to run the page's styles")
        css = (HERE / "web" / "design.css").read_text()
        html = (HERE / "web" / "index.html").read_text()
        css += "".join(re.findall(r"<style[^>]*>(.*?)</style>", html, re.S))
        css = css.replace("@media (hover: hover)", "@media all").replace(":active", ".P").replace(":hover", ".H")
        cases = {
            "btn": '<button class="btn">x</button>', "link btn": '<a class="btn" href="#">x</a>', "primary": '<button class="btn primary">x</button>',
            "textbtn": '<button class="textbtn">x</button>', "iconbtn": '<button class="iconbtn">x</button>',
            "fold": '<div class="row"><button class="fold">x</button></div>',
            "grip": '<button class="grip">x</button>', "rename": '<button class="rename">x</button>',
            "row": '<div class="row"><button class="main">x</button></div>',
            "row assumes": '<div class="row assumes"><button class="main">x</button></div>',
            "row hasraise": '<div class="row hasraise"><button class="main">x</button></div>',
            "item": '<button class="item">x</button>', "item blocks": '<button class="item blocks">x</button>',
            "railitem": '<button class="railitem">x</button>',
            "sheet-nav": '<div class="sheet-nav"><button>x</button></div>',
            "ctx": '<div id="ctx"><button>x</button></div>',
            "summary": '<details><summary>x</summary></details>',
            "work summary": '<details class="work"><summary>x</summary></details>',
            "work summary open": '<details class="work" open><summary>x</summary></details>',
            "seg": '<div class="seg"><label>x</label></div>', "from": '<a class="from" href="#">x</a>',
        }
        # the reverse: a browser sets :active on every ancestor of the pressed button, so pressing a button inside a
        # Reorder row presses the row too, and the row must keep its look (the button inside shows the press)
        stays = {
            "reorder row": '<div class="item reorder"><button class="grip">x</button></div>',
            "reorder row moved": '<div class="item reorder moved"><button class="grip">x</button></div>',
        }
        body = "".join(f'<div data-k="{k}">{h}</div>' for k, h in cases.items())
        body += "".join(f'<div data-s="{k}">{h}</div>' for k, h in stays.items())
        js = """
const out = [], stays = [];
const look = e => { const c = getComputedStyle(e); return c.backgroundColor + "|" + c.opacity; };
for (const box of document.querySelectorAll("[data-k]")) {
  const e = box.querySelector("button, summary, label, a");
  const row = [box.dataset.k];
  for (const hover of [false, true]) {
    e.classList.toggle("H", hover); e.classList.remove("P"); const a = look(e);
    e.classList.add("P"); row.push(a !== look(e));
  }
  out.push(row);
}
for (const box of document.querySelectorAll("[data-s]")) {
  const row = box.firstElementChild, grip = row.querySelector("button");
  const r = [box.dataset.s];
  for (const hover of [false, true]) {
    row.classList.toggle("H", hover); row.classList.remove("P"); grip.classList.remove("P"); const a = look(row);
    row.classList.add("P"); grip.classList.add("P"); r.push(a === look(row));
  }
  stays.push(r);
}
document.body.textContent = "RESULT" + JSON.stringify({pressed: out, stays}) + "END";
"""
        with tempfile.TemporaryDirectory() as d:
            page = Path(d) / "pressed.html"
            page.write_text(f"<!doctype html><style>{css}</style><body>{body}<script>{js}</script></body>")
            dom = subprocess.run([chrome, "--headless", "--no-sandbox", "--disable-gpu", "--virtual-time-budget=2000",
                                  f"--user-data-dir={d}/profile", "--dump-dom", page.as_uri()],
                                 capture_output=True, text=True, timeout=60).stdout
        m = re.search(r"RESULT(.*?)END", dom, re.S)
        self.assertTrue(m, f"the page produced no result: {dom[:300]}")
        res = json.loads(m.group(1))
        got = res["pressed"]
        self.assertEqual([r[0] for r in got], list(cases))
        self.assertEqual([r[0] for r in got if not (r[1] and r[2])], [], "these controls do not change when pressed")
        self.assertEqual([r[0] for r in res["stays"]], list(stays))
        self.assertEqual([r[0] for r in res["stays"] if not (r[1] and r[2])], [], "these rows change when a button in them is pressed")

    def test_work_start_and_stop_run_once_fold_the_box_and_stop_is_silent(self):
        """workStart/workStop/collapseWork from index.html, run in headless chromium (skipped when
        there is none) against stubbed api, toast and drawTasks: one request however many clicks,
        the box folded after a start and after a stop, no toast on stop, and a failure retryable."""
        chrome = (os.environ.get("DFS_CHROMIUM") or shutil.which("chromium") or shutil.which("chromium-browser")
                  or shutil.which("google-chrome"))
        if not chrome:
            self.skipTest("no chromium on PATH (or DFS_CHROMIUM) to run the page's work functions")
        src = (HERE / "web" / "index.html").read_text()
        body = src[src.index("function collapseWork()"):src.index("function chainStopForm")]
        js = """
const out = [];
const calls = [], toasts = []; let draws = 0, fail = false;
const elems = {"#bud": {value: "5", reportValidity: () => true}, "#par": {value: "2", reportValidity: () => true}};
const $ = s => elems[s] || null;
const S = {workOpen: true, workDraft: {}, work: null};
const toast = (m, bad) => toasts.push([m, !!bad]);
const drawTasks = () => { draws++; };
const api = async (p, b) => { calls.push([p, b]); await new Promise(r => setTimeout(r, 20));
  if (fail) throw new Error("no"); return {on: p.endsWith("start")}; };
""" + body + """
(async () => {
  await Promise.all([workStart(), workStart()]);
  out.push(["starts", calls.filter(c => c[0] === "api/work/start").length, calls[0][1].budget, calls[0][1].parallel]);
  out.push(["after start", S.workOpen, draws, toasts.length]);
  S.workOpen = true; toasts.length = 0; draws = 0;
  await workStop();
  out.push(["after stop", S.workOpen, draws, toasts.length]);
  fail = true; await workStart();
  out.push(["failed start", JSON.stringify(toasts)]);
  fail = false; calls.length = 0; await workStart();
  out.push(["retry", calls.length]);
  document.body.textContent = "RESULT" + JSON.stringify(out) + "END";
})();
"""
        with tempfile.TemporaryDirectory() as d:
            page = Path(d) / "work.html"
            page.write_text("<!doctype html><body><script>" + js + "</script></body>")
            dom = subprocess.run([chrome, "--headless", "--no-sandbox", "--disable-gpu", "--virtual-time-budget=5000",
                                  f"--user-data-dir={d}/profile", "--dump-dom", page.as_uri()],
                                 capture_output=True, text=True, timeout=60).stdout
        m = re.search(r"RESULT(.*?)END", dom, re.S)
        self.assertTrue(m, f"the page produced no result: {dom[:300]}")
        got = {r[0]: r[1:] for r in json.loads(m.group(1))}
        self.assertEqual(got["starts"], [1, 5, 2], "two clicks send one request, with the box's numbers")
        self.assertEqual(got["after start"], [False, 1, 1], "start folds the box (one toast: Working.)")
        self.assertEqual(got["after stop"], [False, 1, 0], "stop folds the box and toasts nothing")
        self.assertEqual(got["failed start"], ['[["no",true]]'], "a failure is an error toast")
        self.assertEqual(got["retry"], [1], "a failed start does not lock out the next one")

    def test_the_chat_waiting_line_says_what_the_agent_is_on_and_updates_in_place(self):
        """chatDraw and chatWaitText from index.html, run in headless chromium (skipped when there is none): a turn
        answering shows its seconds, and with the server's `activity` the tool it is on, the tool calls so far and
        a quiet time of 10 seconds or more; a poll that changes only these rewrites the line and leaves the log's
        nodes (the Copy buttons) in place; the tool's words are text, not markup."""
        chrome = (os.environ.get("DFS_CHROMIUM") or shutil.which("chromium") or shutil.which("chromium-browser")
                  or shutil.which("google-chrome"))
        if not chrome:
            self.skipTest("no chromium on PATH (or DFS_CHROMIUM) to run the chat's functions")
        src = (HERE / "web" / "index.html").read_text()
        dialog = src[src.index('<dialog id="chat"'):src.index("</dialog>", src.index('<dialog id="chat"'))] + "</dialog>"
        dialog = dialog.replace('<span id="chat-actions">', '<span class="attach"><button type="button"></button></span><span id="chat-actions">')   # the Attach button is added by code outside the part run here, and chatButtons turns it off
        body = src[src.index("const CHAT = {"):src.index('$("#chat-stop").addEventListener')]
        js = """
const $ = (s, el = document) => el.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const md = s => esc(s), SCROLL = { at: {} }, TOP_SCROLL = { on: false }, PROJECT = "p", toasts = [];
const toast = (m, bad) => toasts.push(m), chatGrow = () => {};
""" + body + """
const wait = () => $("#chat-log .msg.wait .what").textContent;
(async () => {
  const out = {}; CHAT.scope = "W9";
  const base = { scope: "W9", messages: [{ role: "you", text: "q" }], busy: true, busy_for: 1, live: false, elsewhere: false, note: "", steer: true };
  chatDraw(base); out.plain = wait();
  const copy = $("#chat-log [data-act=chatcopy]");
  chatDraw({ ...base, busy_for: 2, activity: { tool: "Bash", target: "pytest -q", calls: 1, running: true, quiet: 3 } });
  out.running = wait();
  chatDraw({ ...base, busy_for: 30, activity: { tool: "Read", target: "<b>x</b>", calls: 4, running: false, quiet: 12 } });
  out.last = wait(); out.markup = $("#chat-log .msg.wait b") === null; out.same = $("#chat-log [data-act=chatcopy]") === copy;
  chatDraw({ ...base, busy_for: 31, activity: { quiet: 13 } }); out.none = wait();
  document.body.textContent = "RESULT" + JSON.stringify(out) + "END";
})();
"""
        with tempfile.TemporaryDirectory() as d:
            page = Path(d) / "chat.html"
            page.write_text("<!doctype html><body>" + dialog + "<script>" + js + "</script></body>")
            dom = subprocess.run([chrome, "--headless", "--no-sandbox", "--disable-gpu", "--virtual-time-budget=5000",
                                  f"--user-data-dir={d}/profile", "--dump-dom", page.as_uri()],
                                 capture_output=True, text=True, timeout=60).stdout
        m = re.search(r"RESULT(.*?)END", dom, re.S)
        self.assertTrue(m, f"the page produced no result: {dom[:300]}")
        got = json.loads(__import__("html").unescape(m.group(1)))      # the dumped DOM writes < and & as entities
        self.assertEqual(got["plain"], "Working on it (1 second)")
        self.assertEqual(got["running"], "Working on it (2 seconds) · running Bash: pytest -q · 1 tool call")
        self.assertEqual(got["last"], "Working on it (30 seconds) · last ran Read: <b>x</b> · 4 tool calls · quiet for 12 seconds")
        self.assertTrue(got["markup"], "the tool's words are text")
        self.assertTrue(got["same"], "a poll that changes only the waiting line leaves the log's nodes alone")
        self.assertEqual(got["none"], "Working on it (31 seconds) · quiet for 13 seconds", "no tool yet: the quiet time alone")

    def test_the_chat_header_shows_the_context_length_and_warns_at_the_checkpoint(self):
        """chatDraw from index.html, run in headless chromium (skipped when there is none): the header tag holds the
        server's `context.text`; at the checkpoint (`warn`) it carries the `attention` class and the number stays; with no
        reading it is hidden, and a reading that goes away hides it again."""
        chrome = (os.environ.get("DFS_CHROMIUM") or shutil.which("chromium") or shutil.which("chromium-browser")
                  or shutil.which("google-chrome"))
        if not chrome:
            self.skipTest("no chromium on PATH (or DFS_CHROMIUM) to run the chat's functions")
        src = (HERE / "web" / "index.html").read_text()
        dialog = src[src.index('<dialog id="chat"'):src.index("</dialog>", src.index('<dialog id="chat"'))] + "</dialog>"
        dialog = dialog.replace('<span id="chat-actions">', '<span class="attach"><button type="button"></button></span><span id="chat-actions">')
        body = src[src.index("const CHAT = {"):src.index('$("#chat-stop").addEventListener')]
        js = """
const $ = (s, el = document) => el.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const md = s => esc(s), SCROLL = { at: {} }, TOP_SCROLL = { on: false }, PROJECT = "p", toasts = [];
const toast = (m, bad) => toasts.push(m), chatGrow = () => {};
""" + body + """
const tag = () => { const el = $("#chat-context"); return { hidden: el.hidden, text: el.textContent, warn: el.classList.contains("attention") }; };
(async () => {
  const out = {}; CHAT.scope = "W9";
  const base = { scope: "W9", messages: [{ role: "you", text: "q" }], busy: false, live: false, elsewhere: false, note: "" };
  chatDraw({ ...base, context: { percent: 42, tokens: 84000, window: 200000, text: "context 84k of 200k (42%)", warn: false } }); out.low = tag();
  chatDraw({ ...base, messages: [{ role: "you", text: "q2" }], context: { percent: 75, tokens: 150000, window: 200000, text: "context 150k of 200k (75%)", warn: true } }); out.high = tag();
  chatDraw({ ...base, messages: [{ role: "you", text: "q3" }], context: null }); out.none = tag();
  document.body.textContent = "RESULT" + JSON.stringify(out) + "END";
})();
"""
        with tempfile.TemporaryDirectory() as d:
            page = Path(d) / "chat.html"
            page.write_text("<!doctype html><body>" + dialog + "<script>" + js + "</script></body>")
            dom = subprocess.run([chrome, "--headless", "--no-sandbox", "--disable-gpu", "--virtual-time-budget=5000",
                                  f"--user-data-dir={d}/profile", "--dump-dom", page.as_uri()],
                                 capture_output=True, text=True, timeout=60).stdout
        m = re.search(r"RESULT(.*?)END", dom, re.S)
        self.assertTrue(m, f"the page produced no result: {dom[:300]}")
        got = json.loads(__import__("html").unescape(m.group(1)))
        self.assertEqual(got["low"], dict(hidden=False, text="context 84k of 200k (42%)", warn=False))
        self.assertEqual(got["high"], dict(hidden=False, text="context 150k of 200k (75%)", warn=True))
        self.assertTrue(got["none"]["hidden"], "no reading: nothing is shown")

    def test_the_chat_offers_compact_for_a_chat_with_a_session_and_not_while_it_answers(self):
        """chatDraw from index.html, run in headless chromium (skipped when there is none): the Compact button in the
        chat's nav is hidden unless the server says `compact`, says by what it compacts (`compact_by`), and is off while a turn is answering."""
        chrome = (os.environ.get("DFS_CHROMIUM") or shutil.which("chromium") or shutil.which("chromium-browser")
                  or shutil.which("google-chrome"))
        if not chrome:
            self.skipTest("no chromium on PATH (or DFS_CHROMIUM) to run the chat's functions")
        src = (HERE / "web" / "index.html").read_text()
        dialog = src[src.index('<dialog id="chat"'):src.index("</dialog>", src.index('<dialog id="chat"'))] + "</dialog>"
        dialog = dialog.replace('<span id="chat-actions">', '<span class="attach"><button type="button"></button></span><span id="chat-actions">')
        body = src[src.index("const CHAT = {"):src.index('$("#chat-stop").addEventListener')]
        js = """
const $ = (s, el = document) => el.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const md = s => esc(s), SCROLL = { at: {} }, TOP_SCROLL = { on: false }, PROJECT = "p", toasts = [];
const toast = (m, bad) => toasts.push(m), chatGrow = () => {};
""" + body + """
const btn = () => { const el = $("[data-act=chatcompact]"); return { hidden: el.hidden, disabled: el.disabled }; };
(async () => {
  const out = {}; CHAT.scope = "W9";
  const base = { scope: "W9", messages: [{ role: "you", text: "q" }], busy: false, live: false, elsewhere: false, note: "" };
  chatDraw({ ...base, compact: true }); out.can = btn();
  chatDraw({ ...base, messages: [{ role: "you", text: "q2" }], compact: true, busy: true }); out.busy = btn();
  chatDraw({ ...base, messages: [{ role: "you", text: "q3" }], compact: false }); out.cannot = btn();
  chatDraw({ ...base, compact: true, compact_by: "summary" }); out.summaryTitle = $("[data-act=chatcompact]").title;
  chatDraw({ ...base, compact: true, compact_by: "command" }); out.commandTitle = $("[data-act=chatcompact]").title;
  document.body.textContent = "RESULT" + JSON.stringify(out) + "END";
})();
"""
        with tempfile.TemporaryDirectory() as d:
            page = Path(d) / "chat.html"
            page.write_text("<!doctype html><body>" + dialog + "<script>" + js + "</script></body>")
            dom = subprocess.run([chrome, "--headless", "--no-sandbox", "--disable-gpu", "--virtual-time-budget=5000",
                                  f"--user-data-dir={d}/profile", "--dump-dom", page.as_uri()],
                                 capture_output=True, text=True, timeout=60).stdout
        m = re.search(r"RESULT(.*?)END", dom, re.S)
        self.assertTrue(m, f"the page produced no result: {dom[:300]}")
        got = json.loads(__import__("html").unescape(m.group(1)))
        self.assertEqual(got["can"], dict(hidden=False, disabled=False))
        self.assertEqual(got["busy"], dict(hidden=False, disabled=True))
        self.assertTrue(got["cannot"]["hidden"], "an agent that cannot compact has no button")
        self.assertIn("new session", got["summaryTitle"], "a compaction by summary says it starts a new session")
        self.assertNotIn("new session", got["commandTitle"])

    def test_a_chat_that_has_not_begun_offers_summarise_and_one_that_has_does_not(self):
        """chatDraw from index.html, run in headless chromium (skipped when there is none): a chat with no messages and no
        agent running offers "Summarise" (the opening summary is asked for, not run unasked), and loses it once it has a message,
        an earlier session, a running turn or the agent running on the screen; Summarise asks api/chat/open with `summary`."""
        chrome = (os.environ.get("DFS_CHROMIUM") or shutil.which("chromium") or shutil.which("chromium-browser")
                  or shutil.which("google-chrome"))
        if not chrome:
            self.skipTest("no chromium on PATH (or DFS_CHROMIUM) to run the chat's functions")
        src = (HERE / "web" / "index.html").read_text()
        dialog = src[src.index('<dialog id="chat"'):src.index("</dialog>", src.index('<dialog id="chat"'))] + "</dialog>"
        dialog = dialog.replace('<span id="chat-actions">', '<span class="attach"><button type="button"></button></span><span id="chat-actions">')
        body = src[src.index("const CHAT = {"):src.index('$("#chat-stop").addEventListener')]
        self.assertIn('api("api/chat/open", { scope: CHAT.scope, summary: true })', src)
        js = """
const $ = (s, el = document) => el.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const md = s => esc(s), SCROLL = { at: {} }, TOP_SCROLL = { on: false }, PROJECT = "p", toasts = [];
const toast = (m, bad) => toasts.push(m), chatGrow = () => {};
""" + body + """
const offered = () => !!$("[data-act=chatsummary]");
(async () => {
  const out = {}; CHAT.scope = "W9";
  const base = { scope: "W9", messages: [], busy: false, live: false, elsewhere: false, note: "", earlier: 0 };
  chatDraw(base); out.empty = offered();
  chatDraw({ ...base, messages: [{ role: "you", text: "q" }] }); out.said = offered();
  chatDraw({ ...base, earlier: 2 }); out.earlier = offered();
  chatDraw({ ...base, busy: true }); out.busy = offered();
  chatDraw({ ...base, live: true }); out.live = offered();
  chatDraw({ ...base, agent: "gemini", startable: false }); out.unstartable = offered(); out.unstartableSays = $("#chat-log").textContent;
  chatDraw({ ...base, agent: "claude", startable: true }); out.startable = offered();
  document.body.textContent = "RESULT" + JSON.stringify(out) + "END";
})();
"""
        with tempfile.TemporaryDirectory() as d:
            page = Path(d) / "chat.html"
            page.write_text("<!doctype html><body>" + dialog + "<script>" + js + "</script></body>")
            dom = subprocess.run([chrome, "--headless", "--no-sandbox", "--disable-gpu", "--virtual-time-budget=5000",
                                  f"--user-data-dir={d}/profile", "--dump-dom", page.as_uri()],
                                 capture_output=True, text=True, timeout=60).stdout
        m = re.search(r"RESULT(.*?)END", dom, re.S)
        self.assertTrue(m, f"the page produced no result: {dom[:300]}")
        got = json.loads(__import__("html").unescape(m.group(1)))
        self.assertEqual({k: v for k, v in got.items() if k != "unstartableSays"},
                         dict(empty=True, said=False, earlier=False, busy=False, live=False, unstartable=False, startable=True))
        self.assertIn("cannot start a chat under gemini", got["unstartableSays"], "a chat the page cannot run says so, with no Summarise or typing prompt")
        self.assertNotIn("Type a message", got["unstartableSays"])

    def test_the_chat_lets_the_author_steer_a_busy_turn_and_tags_the_message(self):
        """The chat dialog's markup, chatDraw and the send handler from index.html, run in headless
        chromium (skipped when there is none) with `api` stubbed and read as DOM text, not pixels:
        Send stays on, as Steer, while a steerable turn answers; a steering message is tagged
        waiting, then read; a turn that cannot take one keeps Send off; and Send is usable again
        after a steer whose reply changes nothing the page draws."""
        chrome = (os.environ.get("DFS_CHROMIUM") or shutil.which("chromium") or shutil.which("chromium-browser")
                  or shutil.which("google-chrome"))
        if not chrome:
            self.skipTest("no chromium on PATH (or DFS_CHROMIUM) to run the chat's functions")
        src = (HERE / "web" / "index.html").read_text()
        dialog = src[src.index('<dialog id="chat"'):src.index("</dialog>", src.index('<dialog id="chat"'))] + "</dialog>"
        dialog = dialog.replace('<span id="chat-actions">', '<span class="attach"><button type="button"></button></span><span id="chat-actions">')   # the Attach button is added by code outside the part run here, and chatButtons turns it off
        body = src[src.index("const CHAT = {"):src.index('$("#chat-stop").addEventListener')]
        js = """
const $ = (s, el = document) => el.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const md = s => esc(s), SCROLL = { at: {} }, TOP_SCROLL = { on: false }, PROJECT = "p", toasts = [];
const toast = (m, bad) => toasts.push(m), chatGrow = () => {};   // chatGrow sizes the box to its text: no layout here
let reply = null; const sent = [];
const api = async (p, b) => { if (b) sent.push(p); await new Promise(r => setTimeout(r, 5)); return JSON.parse(JSON.stringify(reply)); };
""" + body + """
const seen = () => ({ disabled: $("#chat-send").disabled, label: $("#chat-send").textContent, log: $("#chat-log").textContent });
const submit = async () => { $("#chat-input").value = "also check the tests"; $("#chat-form").requestSubmit(); await new Promise(r => setTimeout(r, 80)); };
(async () => {
  const out = {}; CHAT.scope = "W9";
  const base = { scope: "W9", messages: [{ role: "you", text: "a long question" }], busy: true, busy_for: 3, live: false, elsewhere: false, note: "", steer: true };
  chatDraw(base); out.steerable = seen();
  reply = { ...base, messages: [...base.messages, { role: "you", text: "also check the tests", steer: "waiting" }] };
  await submit(); out.waiting = seen();
  chatDraw({ ...reply, messages: [reply.messages[0], { ...reply.messages[1], steer: "delivered" }] }); out.read = seen();
  chatDraw({ ...base, busy_for: 4, steer: false }); out.cannot = seen();
  CHAT.last = ""; chatDraw(base); reply = base; await submit(); out.nochange = seen(); out.sent = sent.length; out.toasts = toasts.length;
  document.body.textContent = "RESULT" + JSON.stringify(out) + "END";
})();
"""
        with tempfile.TemporaryDirectory() as d:
            page = Path(d) / "chat.html"
            page.write_text("<!doctype html><body>" + dialog + "<script>" + js + "</script></body>")
            dom = subprocess.run([chrome, "--headless", "--no-sandbox", "--disable-gpu", "--virtual-time-budget=5000",
                                  f"--user-data-dir={d}/profile", "--dump-dom", page.as_uri()],
                                 capture_output=True, text=True, timeout=60).stdout
        m = re.search(r"RESULT(.*?)END", dom, re.S)
        self.assertTrue(m, f"the page produced no result: {dom[:300]}")
        got = json.loads(m.group(1))
        self.assertEqual(got["toasts"], 0, "no send failed")
        self.assertEqual(got["steerable"]["disabled"], False, "while a steerable turn answers, Send stays on")
        self.assertEqual(got["steerable"]["label"], "Steer", "and says it steers")
        self.assertIn("steering, waiting to be read", got["waiting"]["log"])
        self.assertEqual(got["waiting"]["disabled"], False, "after a steer, Send is on for the next")
        self.assertIn("steering, read", got["read"]["log"])
        self.assertNotIn("waiting to be read", got["read"]["log"])
        self.assertEqual((got["cannot"]["disabled"], got["cannot"]["label"]), (True, "Send"), "a turn that cannot take one keeps Send off")
        self.assertEqual(got["sent"], 2, "each of the two steers went to the server")
        self.assertEqual(got["nochange"]["disabled"], False, "Send is usable again after a steer that changes nothing drawn")

    def test_a_screen_claudes_several_or_multiple_choice_questions_are_one_form_that_posts_the_picks(self):
        """chatDraw, questionCard and chatAnswer from index.html, run in headless chromium (skipped when there is none) with `api`
        stubbed: a screen chat of claude whose last message asks two questions (pick-one and multiple-choice) shows one form of radio
        buttons, a "Something else" line and check boxes, not option buttons; it posts nothing until every question has an answer, then
        posts each pick (counted from 0) or the author's own words to `api/chat/answer`. A lone pick-one question keeps its tap that sends
        typed words, a lone multiple-choice question is a form too, codex's and opencode's are still listed to answer in the terminal,
        and a question the conversation has gone past is only listed."""
        chrome = (os.environ.get("DFS_CHROMIUM") or shutil.which("chromium") or shutil.which("chromium-browser")
                  or shutil.which("google-chrome"))
        if not chrome:
            self.skipTest("no chromium on PATH (or DFS_CHROMIUM) to run the chat's functions")
        src = (HERE / "web" / "index.html").read_text()
        dialog = src[src.index('<dialog id="chat"'):src.index("</dialog>", src.index('<dialog id="chat"'))] + "</dialog>"
        dialog = dialog.replace('<span id="chat-actions">', '<span class="attach"><button type="button"></button></span><span id="chat-actions">')
        body = src[src.index("const CHAT = {"):src.index('$("#chat-stop").addEventListener')]
        js = """
const $ = (s, el = document) => el.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const md = s => esc(s), SCROLL = { at: {} }, TOP_SCROLL = { on: false }, PROJECT = "p", toasts = [];
const toast = (m, bad) => toasts.push(m), chatGrow = () => {};
const sent = []; let reply = null;
const api = async (p, b) => { if (b) sent.push([p, b]); await new Promise(r => setTimeout(r, 5)); return JSON.parse(JSON.stringify(reply)); };
""" + body + """
const opt = (l) => ({ label: l, description: "d " + l });
const colour = { text: "Which colour?", header: "Colour", multi: false, options: [opt("Red"), opt("Blue")] };
const fruit = { text: "Which fruits?", header: "Fruit", multi: true, options: [opt("Apple"), opt("Pear"), opt("Plum")] };
const base = { scope: "W9", busy: false, live: true, screen: true, elsewhere: false, note: "", agent: "claude" };
let n = 0;
const draw = (qs, extra = {}) => { const st = { ...base, ...extra, messages: [{ role: "you", text: "q" + n++ }, { role: "agent", text: "", question: qs }] }; chatDraw(st); return st; };
const shape = () => ({ forms: document.querySelectorAll("#chat-log form.ask-form").length, sets: document.querySelectorAll("#chat-log fieldset").length,
  radios: document.querySelectorAll("#chat-log input[type=radio]").length, boxes: document.querySelectorAll("#chat-log input[type=checkbox]").length,
  texts: document.querySelectorAll("#chat-log input[type=text]").length, taps: document.querySelectorAll("#chat-log [data-act=chatpick]").length,
  terminal: $("#chat-log").textContent.includes("screen's terminal") });
const check = (q, v) => { const el = $("#chat-log " + q); el.checked = true; if (v) el.value = v; };
const submit = async () => { $("#chat-log form.ask-form").requestSubmit(); await new Promise(r => setTimeout(r, 60)); };
(async () => {
  const out = {}; CHAT.scope = "W9";
  const st = draw([colour, fruit]); reply = st;
  out.two = shape();
  await submit(); out.empty = { sent: sent.length, toast: toasts.slice() };
  check("input[name=q0][value='1']"); await submit(); out.half = { sent: sent.length, toasts: toasts.length };
  check("input[name=q1][value='0']"); check("input[name=q1][value='2']"); await submit();
  out.picks = sent.slice();
  sent.length = 0; draw([colour, fruit]);
  check("input[name=q0][value=other]"); await submit(); out.noWords = { sent: sent.length, last: toasts[toasts.length - 1] };
  $("#chat-log input.ask-other").value = "  Teal,  a bit dark "; check("input[name=q1][value='1']"); await submit(); out.words = sent.slice();
  sent.length = 0; draw([fruit]); check("input[name=q0][value='1']"); check("input[name=q0][value=other]"); await submit(); out.fruitNoWords = { sent: sent.length, last: toasts[toasts.length - 1] };
  $("#chat-log input.ask-other").value = " Kiwi,  ripe "; await submit(); out.fruitWords = sent.slice();
  sent.length = 0; draw([fruit]); check("input[name=q0][value=other]"); $("#chat-log input.ask-other").value = "Kiwi"; await submit(); out.fruitOnlyWords = sent.slice();
  draw([fruit]); out.lonely = shape();
  draw([colour]); out.pickOne = shape();
  draw([colour, fruit], { agent: "codex" }); out.codex = shape();
  draw([colour, fruit], { live: false, screen: true }); out.notLive = shape();
  chatDraw({ ...base, messages: [{ role: "agent", text: "", question: [colour, fruit] }, { role: "you", text: "later" }] }); out.past = shape();
  chatDraw({ ...base, messages: [{ role: "you", text: "q" }, { role: "agent", text: "", question: [colour, fruit], answered: true }] });
  out.sent = { ...shape(), note: $("#chat-log").textContent.includes("answers were sent") };
  document.body.textContent = "RESULT" + JSON.stringify(out) + "END";
})();
"""
        with tempfile.TemporaryDirectory() as d:
            page = Path(d) / "chat.html"
            page.write_text("<!doctype html><body>" + dialog + "<script>" + js + "</script></body>")
            dom = subprocess.run([chrome, "--headless", "--no-sandbox", "--disable-gpu", "--virtual-time-budget=8000",
                                  f"--user-data-dir={d}/profile", "--dump-dom", page.as_uri()],
                                 capture_output=True, text=True, timeout=60).stdout
        m = re.search(r"RESULT(.*?)END", dom, re.S)
        self.assertTrue(m, f"the page produced no result: {dom[:300]}")
        got = json.loads(__import__("html").unescape(m.group(1)))
        self.assertEqual(got["two"], dict(forms=1, sets=2, radios=3, boxes=4, texts=2, taps=0, terminal=False), "one form: each question has its own-words line")
        self.assertEqual(got["empty"], dict(sent=0, toast=["Answer every question first."]))
        self.assertEqual(got["half"]["sent"], 0, "one question left unanswered sends nothing")
        self.assertEqual(got["picks"], [["api/chat/answer", dict(scope="W9", answers=[dict(pick=[1]), dict(pick=[0, 2])])]])
        self.assertEqual(got["noWords"], dict(sent=0, last="Type your own answer, or pick an option."))
        self.assertEqual(got["words"], [["api/chat/answer", dict(scope="W9", answers=[dict(other="Teal, a bit dark"), dict(pick=[1])])]])
        self.assertEqual(got["fruitNoWords"], dict(sent=0, last="Type your own answer, or pick an option."), "the box of a multiple-choice question's own words is ticked, so it needs words")
        self.assertEqual(got["fruitWords"], [["api/chat/answer", dict(scope="W9", answers=[dict(pick=[1], other="Kiwi, ripe")])]], "words go beside the ticked options")
        self.assertEqual(got["fruitOnlyWords"], [["api/chat/answer", dict(scope="W9", answers=[dict(other="Kiwi")])]], "or alone")
        self.assertEqual(got["lonely"]["forms"], 1, "a lone multiple-choice question is a form")
        self.assertEqual((got["lonely"]["radios"], got["lonely"]["boxes"]), (0, 4))
        self.assertEqual((got["pickOne"]["forms"], got["pickOne"]["taps"]), (0, 2), "a lone pick-one question keeps its tap")
        self.assertEqual((got["codex"]["forms"], got["codex"]["taps"], got["codex"]["terminal"]), (0, 0, True))
        self.assertEqual((got["notLive"]["forms"], got["notLive"]["taps"]), (0, 5), "a chat not open on the screen answers by messages, so each option is a tap")
        self.assertEqual((got["past"]["forms"], got["past"]["taps"]), (0, 0), "a question the chat has gone past is only listed")
        self.assertEqual((got["sent"]["forms"], got["sent"]["taps"], got["sent"]["note"]), (0, 0, True), "an answered question shows a note and no form")

    def test_the_chat_text_box_keeps_its_size_between_send_steer_and_stop(self):
        """The chat dialog with the page's real stylesheets, laid out in headless chromium (skipped when there is none),
        as `chatButtons` leaves it: Send alone (idle), Stop and Steer (a turn that takes a message), Stop alone (one that
        takes none). The text box must have the same width and height in all three, at a phone width and a wide one.
        The paperclip is a plain `+` button here, not the page's SVG one, so the Attach column is not the real width;
        the three states share it, so the comparison between them holds."""
        chrome = (os.environ.get("DFS_CHROMIUM") or shutil.which("chromium") or shutil.which("chromium-browser")
                  or shutil.which("google-chrome"))
        if not chrome:
            self.skipTest("no chromium on PATH (or DFS_CHROMIUM) to lay the chat out")
        src = (HERE / "web" / "index.html").read_text()
        css = (HERE / "web" / "design.css").read_text() + src[src.index("<style>") + 7:src.index("</style>")]
        dialog = src[src.index('<dialog id="chat"'):src.index("</dialog>", src.index('<dialog id="chat"'))] + "</dialog>"
        dialog = dialog.replace('<dialog id="chat"', '<dialog open id="chat"', 1).replace(
            '<span id="chat-actions">', '<span class="attach"><button class="btn" type="button">+</button></span><span id="chat-actions">')
        js = """
const set = (stop, send) => { $("#chat-stop").hidden = !stop; $("#chat-send").hidden = !send; $("#chat-send").textContent = stop && send ? "Steer" : "Send"; };
const $ = s => document.querySelector(s), out = {};
const box = () => { const t = $("#chat-input").getBoundingClientRect(); return [Math.round(t.width), Math.round(t.height), Math.round($("#chat-form").getBoundingClientRect().height)]; };
set(false, true); out.idle = box(); set(true, true); out.steer = box(); set(true, false); out.stop = box();
document.body.textContent = "RESULT" + JSON.stringify(out) + "END";
"""
        for width in (360, 800):
            with tempfile.TemporaryDirectory() as d:
                page = Path(d) / "chatbox.html"
                page.write_text(f"<!doctype html><style>{css}#chat{{width:{width}px!important;max-width:{width}px!important}}</style><body>"
                                f"{dialog}<script>{js}</script></body>")
                dom = subprocess.run([chrome, "--headless", "--no-sandbox", "--disable-gpu", "--virtual-time-budget=2000",
                                      f"--user-data-dir={d}/profile", "--dump-dom", page.as_uri()],
                                     capture_output=True, text=True, timeout=60).stdout
            m = re.search(r"RESULT(.*?)END", dom, re.S)
            self.assertTrue(m, f"the page produced no result: {dom[:300]}")
            got = json.loads(m.group(1))
            self.assertEqual(got["idle"], got["steer"], f"the box keeps its size when Steer and Stop join Send ({width}px)")
            self.assertEqual(got["idle"], got["stop"], f"and when Stop replaces Send ({width}px)")

    def test_the_work_panel_is_collapsed_until_the_reader_opens_it(self):
        """workHtml() in index.html, run under node (skipped when there is none): closed
        even while a work is on, and open only once the reader's own toggle said so."""
        node = shutil.which("node") or os.environ.get("DFS_NODE")
        if not node:
            self.skipTest("no node on PATH (or DFS_NODE) to run the page's workHtml()")
        src = (HERE / "web" / "index.html").read_text()
        body = src[src.index("function workHtml() {"):src.index("async function setNext")]
        js = ("const esc = s => String(s); let S;" + body +
              "const work = on => ({enabled: true, on, hold: 0, used: 1, budget: 5, chain: null, live: [],"
              " candidates: [], agents: ['claude'], agent: 'claude', events: [], auto: 'W1', pinned: null});"
              "const head = h => h.slice(0, h.indexOf('>') + 1);"
              "console.log(JSON.stringify([[true, undefined], [false, undefined], [true, false], [false, true]]"
              ".map(([on, open]) => { S = {work: work(on), workOpen: open}; return head(workHtml()); })))")
        out = json.loads(subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(["open" in h for h in out], [False, False, False, True],
                         "only a reader's own toggle opens the panel, working or not")

    def test_the_models_are_drop_downs_of_the_agents_models(self):
        """modelFields() and workSeen() in index.html, run under node (skipped when there is none);
        the source is checked either way, since the script is not always run."""
        src = (HERE / "web" / "index.html").read_text()
        fields = src[src.index("const OTHER_MODEL"):src.index("async function setModel")]
        self.assertIn("<select", fields)
        self.assertIn("Other (type a name)", fields, "a name the list lacks can be typed")
        node = shutil.which("node") or os.environ.get("DFS_NODE")
        if not node:
            self.skipTest("no node on PATH (or DFS_NODE) to run the page's modelFields()")
        seen = src[src.index("function workSeen("):src.index("function workHtml()")]
        js = ("const esc = s => String(s); let S = {modelOther: {implement: true}};" + fields + seen +
              "const claude = modelFields({agent: 'claude', models: {plan: 'opus', implement: ''}, model_defaults: {plan: 'opus', implement: 'sonnet'}, model_choices: ['opus', 'sonnet', 'haiku', 'default']});"
              "const kiro = modelFields({agent: 'kiro', models: {plan: '', implement: ''}, model_defaults: {plan: '', implement: ''}, model_choices: ['auto', 'claude-opus-5.5']});"
              "const codex = modelFields({agent: 'codex', models: {plan: '', implement: ''}, model_defaults: {plan: '', implement: ''}, model_choices: []});"
              "S = {workDraft: {budget: '3'}}; workSeen({on: true});"
              "S.modelOther = {};"
              "const closed = modelFields({agent: 'kiro', models: {plan: '', implement: ''}, model_defaults: {plan: '', implement: ''}, model_choices: ['auto']});"
              "console.log(JSON.stringify([claude, kiro, codex, S.workDraft, closed]))")
        claude, kiro, codex, draft, closed = json.loads(subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(claude.count("<select"), 2)
        self.assertIn('<option value="opus" selected>opus</option>', claude, "the kept model is the selected one")
        self.assertIn("opus (the runner's)", claude, "an unchosen plan model says what the runner uses")
        self.assertIn("claude's own default", claude)
        self.assertIn('value="claude-opus-5.5"', kiro)
        self.assertNotIn('value="opus"', kiro, "claude's aliases are not kiro's models")
        self.assertIn("kiro's own", kiro)
        self.assertEqual(claude.count('value="__other__"'), 2, "each drop-down ends in the Other option")
        self.assertEqual(claude.count('data-other="1"'), 1, "only the role opened for typing has a text box")
        self.assertIn('<option value="__other__" selected>', claude, "the opened role shows Other chosen")
        self.assertNotIn("data-other", closed, "no text box until Other is picked")
        self.assertNotIn("__other__", codex, "nothing to choose, nothing to type")
        self.assertEqual(codex.count("disabled"), 2, "codex reads its model from its own config: nothing to choose")
        self.assertIsNone(draft, "a work starting drops the typed numbers")

    def test_the_artefacts_section_previews_each_artefact_and_offers_no_list_of_the_rest(self):
        """artefactsHtml() in index.html, run under node (skipped when there is none)."""
        node = shutil.which("node") or os.environ.get("DFS_NODE")
        if not node:
            self.skipTest("no node on PATH (or DFS_NODE) to run the page's artefactsHtml()")
        src = (HERE / "web" / "index.html").read_text()
        body = src[src.index("const artHref"):src.index("\n", src.index("const artHref"))] + src[src.index("const THUMB_W"):src.index("function raiseCard")]
        js = ("const esc = s => String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/\"/g,'&quot;');"
              "const S = {task: {id: 'W1'}};" + body + "console.log(artefactsHtml({artefacts: ["
              "{file:'s.png',title:'s.png',kind:'image'},"
              "{file:'m.html',title:'The <map>',kind:'page'}]}), artefactsHtml({artefacts: []}))")
        out = subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout
        self.assertIn('<img src="artefacts/s.png"', out)
        self.assertIn('<iframe src="artefacts/m.html" title="The &lt;map>"', out)
        self.assertEqual(out.count("<iframe"), 1)
        # a tile opens the page's own viewer, with its Back, and never a window the installed app cannot leave
        self.assertIn('<a class="tile" href="#/a/W1/m.html">', out)
        self.assertNotIn("_blank", out)
        self.assertNotIn("project", out)
        self.assertNotIn("<li>", out)

    def test_the_name_starts_from_git_then_the_file_is_the_name(self):
        subprocess.run(["git", "remote", "add", "origin", "git@github.com:acme/payments-api.git"],
                       cwd=self.root, check=True)
        self.assertFalse((self.root / ".dfs" / "title").exists())
        self.assertEqual(dfs_paths.project_title(), "payments-api")          # from the remote, once
        self.assertEqual((self.root / ".dfs" / "title").read_text(), "payments-api\n")
        subprocess.run(["git", "remote", "set-url", "origin", "git@github.com:acme/renamed.git"],
                       cwd=self.root, check=True)
        self.assertEqual(dfs_paths.project_title(), "payments-api")          # the file wins from here

    def test_the_page_and_the_app_carry_the_project_name_and_it_is_editable(self):
        (self.root / ".dfs" / "title").write_text('My <proj> "x"\n')
        status, raw, _ = self.call("GET", "/")
        page = raw.decode()
        self.assertIn("<title>My &lt;proj&gt; &quot;x&quot;</title>", page)
        self.assertIn('let PROJECT = "My <proj> \\"x\\"", COLOUR', page)
        self.assertNotIn("{{", page)
        self.assertEqual(self.call("GET", "/manifest.json")[1]["name"], 'My <proj> "x"')
        status, body, _ = self.call("POST", "/api/title", dict(title="  Gateway   core  "))
        self.assertEqual((status, body["title"]), (200, "Gateway core"))
        self.assertEqual((self.root / ".dfs" / "title").read_text(), "Gateway core\n")
        self.assertEqual(self.call("GET", "/manifest.json")[1]["name"], "Gateway core")
        for bad in ("", "   ", "x" * 81):
            self.assertEqual(self.call("POST", "/api/title", dict(title=bad))[0], 400, bad)

    def test_the_project_colour_marks_the_page_and_the_app_and_is_choosable(self):
        (self.root / ".dfs" / "title").write_text("Gateway\n")
        made = dfs_paths.colour_from_name("Gateway")
        page = self.call("GET", "/")[1].decode()
        self.assertIn('style="--project: %s"' % made, page)
        self.assertIn('<meta name="theme-color" content="%s">' % made, page)
        self.assertIn('CHOSEN = false', page)
        self.assertEqual(self.call("GET", "/manifest.json")[1]["theme_color"], made)
        st = self.call("GET", "/api/state")[1]
        self.assertEqual((st["colour"], st["colour_chosen"]), (made, False))
        status, body, _ = self.call("POST", "/api/theme", dict(colour="#AA3355"))
        self.assertEqual((status, body), (200, dict(colour="#aa3355", chosen=True)))
        self.assertEqual((self.root / ".dfs" / "theme").read_text(), "#aa3355\n")
        self.assertEqual(self.call("GET", "/manifest.json")[1]["theme_color"], "#aa3355")
        self.assertIn("CHOSEN = true", self.call("GET", "/")[1].decode())
        for bad in ("red", "#fff", None, 5):
            self.assertEqual(self.call("POST", "/api/theme", dict(colour=bad))[0], 400, bad)
        status, body, _ = self.call("POST", "/api/theme", dict(colour=""))
        self.assertEqual((status, body), (200, dict(colour=made, chosen=False)))
        self.assertFalse((self.root / ".dfs" / "theme").exists())

    def test_the_page_background_is_choosable_per_mode_apart_from_the_project_colour(self):
        (self.root / ".dfs" / "title").write_text("Gateway\n")
        made = dfs_paths.colour_from_name("Gateway")
        none = dict(light="", dark="")
        self.assertIn('BACKGROUND = {"light": "", "dark": ""}', self.call("GET", "/")[1].decode())
        self.assertEqual(self.call("GET", "/api/state")[1]["background"], none)
        status, body, _ = self.call("POST", "/api/background", dict(light="#FFF2CC"))
        self.assertEqual((status, body["background"], body["palettes"]["dark"]), (200, dict(light="#fff2cc", dark=""), {}))
        self.assertEqual(body["palettes"]["light"]["paper"], "#fff2cc")
        status, body, _ = self.call("POST", "/api/background", dict(dark="#10243a"))
        self.assertEqual(body["background"], dict(light="#fff2cc", dark="#10243a"))
        self.assertEqual((self.root / ".dfs" / "background").read_text(), "light #fff2cc\ndark #10243a\n")
        page = self.call("GET", "/")[1].decode()
        self.assertIn('BACKGROUND = {"light": "#fff2cc", "dark": "#10243a"}', page)
        self.assertIn('"dark": {"paper": "#10243a"', page)
        st = self.call("GET", "/api/state")[1]
        self.assertEqual((st["background"], st["colour"], st["colour_chosen"]),
                         (dict(light="#fff2cc", dark="#10243a"), made, False))
        for bad in (dict(light="red"), dict(dark="#fff"), dict(light=None), dict(dark=5), dict(), dict(sepia="#ffffff")):
            self.assertEqual(self.call("POST", "/api/background", bad)[0], 400, bad)
        self.call("POST", "/api/background", dict(light=""))
        status, body, _ = self.call("POST", "/api/background", dict(dark=""))
        self.assertEqual((status, body["background"]), (200, none))
        self.assertFalse((self.root / ".dfs" / "background").exists())

    def test_a_background_image_is_set_served_and_cleared_apart_from_the_colours(self):
        import base64
        png = b"\x89PNG\r\n\x1a\n" + b"pixels"
        send = lambda raw: self.call("POST", "/api/background-image", dict(image=base64.b64encode(raw).decode()))
        none = dict(light="", dark="")
        self.assertIn("IMAGE = " + json.dumps(none), self.call("GET", "/")[1].decode())
        self.assertEqual(self.call("GET", "/api/state")[1]["background_image"], none)
        self.assertEqual(self.call("GET", "/background-image")[0], 404)
        self.call("POST", "/api/background", dict(light="#fff2cc"))
        status, body, _ = send(png)
        ver = body["background_image"]
        self.assertEqual((status, bool(ver["light"]), ver["light"] == ver["dark"]), (200, True, True))
        status, raw, r = self.call("GET", "/background-image")
        self.assertEqual((status, raw, r.getheader("Content-Type"), r.getheader("Cache-Control")),
                         (200, png, "image/png", "no-cache"))
        self.assertEqual(r.getheader("X-Content-Type-Options"), "nosniff")
        st = self.call("GET", "/api/state")[1]
        self.assertEqual((st["background_image"], st["background"]["light"]), (ver, "#fff2cc"))
        self.assertIn("IMAGE = " + json.dumps(ver), self.call("GET", "/")[1].decode())
        os.utime(self.root / ".dfs" / "background-image", ns=(1, 1))
        self.assertNotEqual(self.call("GET", "/api/state")[1]["background_image"], ver)
        self.assertEqual(send(b"GIF89a....")[1]["background_image"] != ver, True)
        self.assertEqual(self.call("GET", "/background-image")[2].getheader("Content-Type"), "image/gif")
        for bad in (dict(), dict(image=5), dict(image="not base64!"), dict(image="", mode="dusk"), dict(image="", mode=5), dict(image=base64.b64encode(b"text").decode()),
                    dict(image=base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\0" * dfs_paths.IMAGE_MAX).decode())):
            self.assertEqual(self.call("POST", "/api/background-image", bad)[0], 400, str(bad)[:30])
        self.assertEqual(self.call("GET", "/background-image")[2].getheader("Content-Type"), "image/gif")
        def declared(path, n):          # a body of length n announced, not sent: the answer comes first
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
            conn.request("POST", path, headers={"Content-Type": "application/json", "Content-Length": str(n)})
            return conn.getresponse().status
        self.assertEqual(declared("/api/background-image", dfs_web.IMAGE_BODY + 1), 413)
        big = b"\x89PNG\r\n\x1a\n" + b"\0" * (2 * dfs_web.MAX_BODY)        # a picture past the usual body limit
        self.assertEqual((send(big)[0], len(self.call("GET", "/background-image")[1])), (200, len(big)))
        self.assertEqual(declared("/api/background", dfs_web.MAX_BODY + 1), 413)
        self.assertEqual(self.call("POST", "/api/background-image", dict(image=""), headers={"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.call("POST", "/api/background-image", "{}", ctype="text/plain")[0], 415)
        self.assertEqual(self.call("POST", "/api/background-image", dict(image=""), headers={"Host": "evil.example"})[0], 421)
        self.assertEqual(self.call("GET", "/background-image", headers={"Host": "evil.example"})[0], 421)
        status, body, _ = self.call("POST", "/api/background-image", dict(image=""))
        self.assertEqual((status, body), (200, dict(background_image=none)))
        self.assertEqual(self.call("GET", "/background-image")[0], 404)
        self.assertFalse((self.root / ".dfs" / "background-image").exists())
        self.assertEqual(self.call("GET", "/api/state")[1]["background"]["light"], "#fff2cc")

    def test_a_project_title_that_names_a_placeholder_is_shown_as_it_is(self):
        self.assertEqual(self.call("POST", "/api/title", dict(title="{{colour}} {{icon_query}}"))[0], 200)
        page = self.call("GET", "/")[1].decode()
        self.assertIn("{{colour}} {{icon_query}}", page)
        self.assertIn('PROJECT = "{{colour}} {{icon_query}}"', page.replace("const PROJECT", "PROJECT").replace("let PROJECT", "PROJECT"))

    def test_the_installed_icon_is_set_served_everywhere_it_is_asked_for_and_cleared(self):
        import base64
        png, gif = b"\x89PNG\r\n\x1a\n" + b"icon", b"GIF89a...."
        send = lambda raw, **kw: self.call("POST", "/api/icon", dict(image=base64.b64encode(raw).decode(), **kw))
        paths = ("/icon", "/icon-192.png", "/icon-512.png", "/icon-1024.png", "/icon-maskable-512.png",
                 "/icon-maskable-1024.png", "/apple-touch-icon.png")
        built_in = {p: self.call("GET", p)[1] for p in paths[1:]}
        self.assertEqual(self.call("GET", "/icon")[0], 404)
        self.assertEqual(self.call("GET", "/api/state")[1]["icon"], "")
        self.assertIn("ICON = \"\"", self.call("GET", "/")[1].decode())
        manifest = self.call("GET", "/manifest.json")[1]
        self.assertEqual(sorted({i["src"] for i in manifest["icons"]}), ["icon-1024.png", "icon-192.png", "icon-512.png",
                                                                        "icon-maskable-1024.png", "icon-maskable-512.png"])
        status, body, _ = send(png)
        ver = body["icon"]
        self.assertEqual((status, bool(ver)), (200, True))
        for p in paths:
            status, raw, r = self.call("GET", p)
            self.assertEqual((status, raw, r.getheader("Content-Type"), r.getheader("Cache-Control")), (200, png, "image/png", "no-cache"), p)
        self.assertEqual(self.call("GET", "/icon?v=" + ver)[1], png)
        icons = self.call("GET", "/manifest.json")[1]["icons"]
        self.assertEqual({(i["src"], i["type"]) for i in icons}, {("icon?v=" + ver, "image/png")})
        self.assertTrue({"192x192", "512x512"} <= {i["sizes"] for i in icons}, "Chromium installs only with a 192 and a 512 icon")
        self.assertTrue(any(i.get("purpose") == "maskable" for i in icons), "a custom icon is offered as maskable, or Android puts a white ring round it")
        self.assertEqual(self.call("GET", "/api/state")[1]["icon"], ver)
        page = self.call("GET", "/")[1].decode()
        self.assertIn("ICON = " + json.dumps(ver), page)
        self.assertIn('href="apple-touch-icon.png?v=' + ver + '"', page)
        self.assertEqual(send(gif)[1]["icon"] != ver, True)
        self.assertEqual(self.call("GET", "/icon-512.png")[2].getheader("Content-Type"), "image/gif")
        for bad in (dict(), dict(image=5), dict(image="not base64!"), dict(image=base64.b64encode(b"text").decode()),
                    dict(image=base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\0" * dfs_paths.IMAGE_MAX).decode())):
            self.assertEqual(self.call("POST", "/api/icon", bad)[0], 400, str(bad)[:30])
        self.assertEqual(self.call("GET", "/icon")[1], gif)
        self.assertEqual(self.call("POST", "/api/icon", dict(image=""), headers={"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.call("POST", "/api/icon", "{}", ctype="text/plain")[0], 415)
        self.assertEqual(self.call("GET", "/icon", headers={"Host": "evil.example"})[0], 421)
        self.assertEqual(self.call("POST", "/api/icon", dict(image=""))[1], dict(icon=""))
        self.assertFalse((self.root / ".dfs" / "icon").exists())
        self.assertEqual(self.call("GET", "/icon")[0], 404)
        self.assertEqual({p: self.call("GET", p)[1] for p in paths[1:]}, built_in)
        self.assertEqual(len(self.call("GET", "/manifest.json")[1]["icons"]), 5)

    def test_each_mode_has_its_own_picture_and_one_for_both_serves_the_rest(self):
        import base64
        png, gif = b"\x89PNG\r\n\x1a\n" + b"pixels", b"GIF89a...."
        send = lambda raw, **kw: self.call("POST", "/api/background-image", dict(image=base64.b64encode(raw).decode(), **kw))
        get = lambda mode="": self.call("GET", "/background-image" + ("?mode=" + mode if mode else ""))
        state = lambda: self.call("GET", "/api/state")[1]["background_image"]
        self.assertEqual(send(png, mode="dark")[0], 200)
        self.assertEqual((get("dark")[1], get("light")[0], get()[0]), (png, 404, 404))
        self.assertEqual((bool(state()["dark"]), state()["light"]), (True, ""))
        self.assertEqual(send(gif, mode="light")[0], 200)
        self.assertEqual((get("light")[1], get("light")[2].getheader("Content-Type"), get("dark")[1]), (gif, "image/gif", png))
        for name in ("background-image-light", "background-image-dark"):
            self.assertTrue((self.root / ".dfs" / name).exists(), name)
        self.assertEqual(get("dusk")[0], 404)                  # a mode that is neither is the one for both: none
        send(png)                                              # no mode: one picture for both, the old ones go
        self.assertEqual((get("light")[1], get("dark")[1], get()[1]), (png, png, png))
        self.assertFalse((self.root / ".dfs" / "background-image-light").exists())
        self.assertEqual(send(gif, mode="light")[0], 200)      # one mode changes, the other keeps the shared picture
        self.assertEqual((get("light")[1], get("dark")[1], get()[0]), (gif, png, 404))
        self.assertEqual(send("".encode(), mode="light")[0], 200)
        self.assertEqual((get("light")[0], get("dark")[1]), (404, png))
        self.assertEqual(send(b"", mode="dark")[0], 200)
        self.assertEqual((state(), get("dark")[0]), (dict(light="", dark=""), 404))

    def test_the_viewers_theme_reaches_an_artefact_frame_as_its_color_scheme(self):
        """An artefact's `prefers-color-scheme` follows the `color-scheme` its frame inherits from the page root
        (measured in Chromium: forced dark under a light system gives a dark frame, and the reverse). So the root
        must say which scheme it is in, in every state, and no rule may pin a frame to one."""
        import re
        web = Path(dfs_web.__file__).parent / "web"
        css, html = (web / "design.css").read_text(), (web / "index.html").read_text()
        self.assertEqual(re.findall(r"color-scheme:\s*(\w+);", css), ["light", "dark", "dark"])
        self.assertRegex(css, r':root:not\(\[data-theme="light"\]\)')
        for page in (css, html):
            for rule in re.findall(r"[^{}]*iframe[^{}]*\{[^}]*\}", page):
                self.assertNotIn("color-scheme", rule, rule)

    def test_the_dark_washes_stay_visible_and_their_text_readable(self):
        import re
        css = (Path(dfs_web.__file__).parent / "web" / "design.css").read_text()
        media = css[css.index("prefers-color-scheme: dark"):css.index(':root[data-theme="dark"]')]
        switch = css[css.index(':root[data-theme="dark"]'):]
        def block(text):
            return dict(re.findall(r"(--[\w-]+):\s*(#[0-9a-fA-F]{6})", text[:text.index("}")]))
        dark = block(media)
        self.assertEqual(dark, block(switch), "the two dark blocks must carry the same colours")

        def lum(h):
            c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            c = [x / 12.92 if x <= .03928 else ((x + .055) / 1.055) ** 2.4 for x in c]
            return .2126 * c[0] + .7152 * c[1] + .0722 * c[2]

        def ratio(a, b):
            hi, lo = sorted((lum(dark[a]), lum(dark[b])), reverse=True)
            return (hi + .05) / (lo + .05)
        for kind in ("settled", "attention", "assumption"):
            wash = "--%s-wash" % kind
            self.assertGreaterEqual(ratio(wash, "--paper"), 1.6, wash + " against the page")
            self.assertGreaterEqual(ratio("--" + kind, wash), 4.5, kind + " mark on its wash")
            self.assertGreaterEqual(ratio("--muted", wash), 4.5, "muted text on " + wash)
            self.assertGreaterEqual(ratio("--ink", wash), 4.5, "ink on " + wash)
        self.assertGreaterEqual(ratio("--on-attention", "--attention"), 4.5, "error toast text")

    def test_the_design_system_is_served_and_the_page_uses_it(self):
        status, css, r = self.call("GET", "/design.css")
        self.assertEqual((status, r.getheader("Content-Type")), (200, "text/css; charset=utf-8"))
        for token in (b"--attention", b"--settled", b"--assumption", b"--hit", b"--fs-body", b"--s4"):
            self.assertIn(token, css)
        status, page, r = self.call("GET", "/design")
        self.assertEqual((status, r.getheader("Content-Type")), (200, "text/html; charset=utf-8"))
        self.assertIn(b"Design system", page)
        index = self.call("GET", "/")[1]
        self.assertIn(b'href="design.css"', index)
        # one set of names: the page and the system agree on the meanings' tokens
        for old in (b"var(--red", b"var(--yellow", b"var(--blue"):
            self.assertNotIn(old, index)
            self.assertNotIn(old, css)

    def test_the_dfs_mark_is_the_first_thing_in_the_bar_drawn_in_ink(self):
        index = self.call("GET", "/")[1].decode()
        bar = index[index.index('<header id="bar">'):index.index("</header>")]
        mark = bar.index('class="mark"')
        self.assertLess(mark, bar.index('id="back"'))
        self.assertLess(mark, bar.index('id="title"'))
        css = self.call("GET", "/design.css")[1].decode()
        self.assertRegex(css, r"\.mark \{[^}]*fill: var\(--ink\)")

    def test_the_page_says_it_is_loading_until_the_first_draw_and_while_a_request_waits(self):
        # Only the served text is checked here; the behaviour (the label after 250 ms, gone on landing,
        # the error and Retry after a failed first load) is the browser flows loading and loadfail in
        # test_ui.py, which are skipped when there is no playwright.
        page = self.call("GET", "/")[1].decode()
        self.assertRegex(page, r'<main id="view"[^>]*><p class="wait">Loading')
        for part in ('id="loading"', 'id="stripe"', "function loading(", "aria-busy", "prefers-reduced-motion"):
            self.assertIn(part, page)
        self.assertIn("finally { if (!quiet) loading(-1); }", page, "a failed request clears it too")
        self.assertIn('data-act="retry"', page, "a failed first load offers a retry")

    def test_it_is_installable_a_manifest_icons_and_a_worker(self):
        status, m, _ = self.call("GET", "/manifest.json")
        self.assertEqual((status, m["display"], m["start_url"], m["scope"]), (200, "standalone", ".", "."))
        sizes = {i["sizes"]: i for i in m["icons"]}
        self.assertIn("192x192", sizes)
        self.assertIn("512x512", sizes)
        self.assertTrue(any(i.get("purpose") == "maskable" for i in m["icons"]))
        for i in m["icons"]:
            status, raw, r = self.call("GET", "/" + i["src"])
            self.assertEqual((status, r.getheader("Content-Type")), (200, "image/png"), i["src"])
            self.assertTrue(raw.startswith(b"\x89PNG"))
            w, h = int.from_bytes(raw[16:20], "big"), int.from_bytes(raw[20:24], "big")
            self.assertEqual(f"{w}x{h}", i["sizes"], i["src"])
        self.assertTrue(any(int(i["sizes"].split("x")[0]) >= 768 for i in m["icons"] if i.get("purpose") == "maskable"),
                        "Android 12's launch screen draws the launcher icon built from the maskable icon, so offer it a large one")
        status, raw, r = self.call("GET", "/sw.js")
        self.assertEqual(status, 200)
        self.assertIn("javascript", r.getheader("Content-Type"))
        self.assertEqual(self.call("GET", "/apple-touch-icon.png")[0], 200)
        self.assertNotIn("caches.open", raw.decode(), "the worker caches nothing")
        self.assertEqual(self.call("GET", "/web/index.html")[0], 404, "only the listed files are served")
        page = self.call("GET", "/")[1].decode()
        self.assertIn("!isSecureContext && /Android/", page, "an Android page on plain http says why Install is missing")
        self.assertIn("isSecureContext ? \"\" : `<p class=\"muted\" style=\"margin:0\">${esc(NO_INSTALL)}</p>`", page, "the project-name dialog repeats the note")
        helped = subprocess.run([sys.executable, str(HERE / "web.py"), "--help"], capture_output=True, text=True).stdout
        self.assertIn("tailscale serve", helped, "--help gives the https routes")
        self.assertIn("--cert cert.pem", helped)
        no_install = next(l for l in page.splitlines() if l.startswith("const NO_INSTALL"))
        self.assertNotIn("README", no_install, "the Install note does not send the reader to a README section that may not exist")
        self.assertRegex(page, r'<link rel="manifest"[^>]*crossorigin="use-credentials"',
                         "behind a proxy's basic auth Chrome fetches the manifest without the login unless the link asks for credentials")
        paint = page[page.index("function paintIcon()"):]
        paint = paint[:paint.index("\n}\n")]
        self.assertNotIn("crossorigin", paint, "painting a new icon leaves the manifest link's crossorigin alone")
        self.assertNotIn("removeAttribute", paint)

    def test_no_link_the_page_makes_starts_at_the_root(self):
        # Another app may serve this one under a prefix (/dfs/); a path from the root would ask that app, not this one.
        # The pattern knows only these call forms (href/src attributes, url(), api, fetch, EventSource, register,
        # setAttribute("href")): a root path built by joining strings elsewhere is not caught, so a new way to make a link
        # needs its form added here.
        root_path = re.compile(r"""(?:\b(?:href|src)=\\?["']|\burl\(["']?|\b(?:api|fetch|EventSource|register|setAttribute\("href",)\(?\s*[\\"'`])/(?!/)""")
        for name in ("index.html", "design.html", "sw.js"):
            text = (HERE / "web" / name).read_text()
            lines = [l.strip()[:90] for l in text.splitlines() if root_path.search(l) and not l.lstrip().startswith(("//", "*", "/*"))]
            self.assertEqual(lines, [], name + " has a link from the root")
        m = self.call("GET", "/manifest.json")[1]
        for value in [m["id"], m["start_url"], m["scope"]] + [i["src"] for i in m["icons"]]:
            self.assertFalse(value.startswith("/"), "the manifest's %r is from the root" % value)

    def mount(self, keep_host=False):
        """A reverse proxy that mounts this server under /dfs/ and strips the prefix, as another app would. It
        sends the upstream's own Host (nginx's default) unless `keep_host`, when it passes the browser's on
        (`proxy_set_header Host $host`). Returns `through(url, method, body, headers)` -> (status, bytes)."""
        import http.server
        import socketserver
        upstream = self.port

        class Proxy(http.server.BaseHTTPRequestHandler):
            def forward(self):
                if not self.path.startswith("/dfs/"):
                    self.send_error(404)        # what the outer app answers for anything outside the mount
                    return
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else None
                headers = {k: v for k, v in self.headers.items() if k.lower() in ("origin", "content-type")}
                headers["Host"] = self.headers["Host"] if keep_host else "127.0.0.1:%d" % upstream
                conn = http.client.HTTPConnection("127.0.0.1", upstream, timeout=10)
                conn.request(self.command, self.path[len("/dfs"):], body, headers)
                r = conn.getresponse()
                raw = r.read()
                self.send_response(r.status)
                self.send_header("Content-Type", r.getheader("Content-Type") or "text/plain")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            do_GET = do_POST = forward

            def log_message(self, *a):
                pass

        proxy = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Proxy)
        threading.Thread(target=proxy.serve_forever, daemon=True).start()
        self.addCleanup(proxy.server_close)
        self.addCleanup(proxy.shutdown)

        def through(url, method="GET", body=None, headers=None):
            conn = http.client.HTTPConnection("127.0.0.1", proxy.server_address[1], timeout=10)
            conn.request(method, url, body, headers or {})
            r = conn.getresponse()
            return r.status, r.read()
        return through

    def test_a_write_through_a_mounting_proxy_needs_the_proxy_to_pass_the_outer_host_on(self):
        # A browser on the outer app sends `Origin: http://outer.example` and a Host of the same. This server accepts a
        # write only when the two agree, so a proxy that swaps the Host for the upstream's makes every write 403.
        outer = {"Origin": "http://outer.example", "Host": "outer.example", "Content-Type": "application/json"}
        d = self.root / ".dfs" / "artefacts"
        d.mkdir(parents=True, exist_ok=True)
        (d / "ask.html").write_text("<p>a page</p>")
        writes = (("/dfs/api/title", json.dumps(dict(title="Outer"))),
                  ("/dfs/artefact-state/ask.html", json.dumps(dict(state=dict(option="a")))))

        def title():
            return (self.root / ".dfs" / "title").read_text().strip() if (self.root / ".dfs" / "title").exists() else None
        swapped = self.mount()
        for url, body in writes:
            self.assertEqual(swapped(url, "POST", body, outer)[0], 403, "an upstream Host does not match the outer Origin: " + url)
        self.assertIsNone(title(), "a refused write changes nothing")
        kept = self.mount(keep_host=True)
        self.assertEqual(kept(*writes[0][:1], "POST", writes[0][1], outer)[0], 421, "the outer name is not allowed until it is named")
        dfs_web.ALLOW_HOSTS.add("outer.example")
        for url, body in writes:
            self.assertEqual(kept(url, "POST", body, outer)[0], 200, url)
        self.assertEqual(title(), "Outer")
        self.assertEqual(self.page_call("GET", "ask.html")[1]["state"], dict(option="a"))
        evil = dict(outer, Origin="http://evil.example")
        self.assertEqual(kept("/dfs/api/title", "POST", writes[0][1], evil)[0], 403, "another site is still refused")

    def test_the_page_works_behind_a_proxy_that_mounts_it_under_a_prefix(self):
        from urllib.parse import urljoin
        through = self.mount()

        page_url = "/dfs/"
        status, raw = through(page_url)
        self.assertEqual(status, 200)
        page = raw.decode()
        links = re.findall(r'<link [^>]*href="([^"]+)"', page)
        self.assertTrue({"design.css", "manifest.json"} <= {l.split("?")[0] for l in links}, links)
        for link in links:
            if not link.startswith("data:"):
                self.assertEqual(through(urljoin(page_url, link))[0], 200, link)
        for path in ("api/state", "api/work", "sw.js", "design"):
            self.assertEqual(through(urljoin(page_url, path))[0], 200, path)
        self.assertEqual(through("/api/state")[0], 404, "a root path is the outer app's, so the page must not use one")
        manifest_url = urljoin(page_url, "manifest.json")
        m = json.loads(through(manifest_url)[1])
        self.assertEqual(urljoin(manifest_url, m["start_url"]), page_url)
        self.assertEqual(urljoin(manifest_url, m["scope"]), page_url)
        for icon in m["icons"]:
            self.assertEqual(through(urljoin(manifest_url, icon["src"]))[0], 200, icon["src"])

    def task(self):
        return self.call("GET", "/api/task/W1")[1]

    def log(self):
        return dfs_tree.load("W1")["log"]

    # ── who may write ───────────────────────────────────────────────────────────
    def test_a_write_from_another_site_is_refused_and_one_from_this_one_is_not(self):
        ts = self.task()["rows"][-1]["raises"][0]["ts"]
        body = dict(task="W1", ts=ts, body="Many.")
        status, data, _ = self.call("POST", "/api/answer", body,
                                    headers={"Origin": "http://evil.example"})
        self.assertEqual(status, 403)
        self.assertEqual([e for e in self.log() if e["kind"] == "answer"], [])
        own = "http://127.0.0.1:%d" % self.port
        self.assertEqual(self.call("POST", "/api/answer", body, headers={"Origin": own})[0], 200)

    # ── who composed the text ───────────────────────────────────────────────────
    def raise_ts(self):
        return self.task()["rows"][-1]["raises"][0]["ts"]

    def voices(self, kind):
        t = dfs_tree.load("W1")
        return [dfs_tree.voice(t, e) for e in t["log"] if e["kind"] == kind]

    def test_an_answer_with_by_agent_and_quotes_is_logged_marked_and_still_answers(self):
        quotes = [dict(text="use the cache", source="chat turn 3")]
        status, _, _ = self.call("POST", "/api/answer", dict(
            task="W1", ts=self.raise_ts(), body="Cache it.", by="agent", session="hub-1", quotes=quotes))
        self.assertEqual(status, 200)
        v = self.voices("answer")[0]
        self.assertEqual((v["who"], v["session"], v["quotes"]), ("agent", "hub-1", quotes))
        self.assertEqual(dfs_tree.open_raises(dfs_tree.load("W1")), [])

    def test_the_pages_own_forms_send_by_author_and_a_bare_request_writes_no_mark(self):
        html = (HERE / "web" / "index.html").read_text()
        for call in ('api("api/answer", {', 'api("api/correct", {', 'api("api/new", {',
                     'api("api/edit_task", {', 'api("api/accept", {'):
            i = html.index(call)
            self.assertIn('by: "author"', html[i:html.index("\n", i)], call)
        self.assertIn("by: 'author'", (HERE.parent / "templates" / "_TEMPLATE_ANSWER.html").read_text())
        self.call("POST", "/api/answer", dict(task="W1", ts=self.raise_ts(), body="Many.", by="author"))
        self.assertEqual(self.voices("answer")[0]["who"], "author")
        bare = self.call("POST", "/api/new", dict(name="Bare", goal="No mark."))[1]["added"]
        self.assertEqual(dfs_tree.voice_of_section(dfs_tree.load(bare), "Goal")["who"], "unknown")

    def test_a_malformed_mark_is_a_400_and_writes_nothing(self):
        ts = self.raise_ts()
        for extra in (dict(by="robot"), dict(by="agent"), dict(by="agent", session=" "), dict(by=3),
                      dict(by="agent", session="s", quotes=[dict(text="x")]),
                      dict(by="agent", session="s", quotes="x"),
                      dict(by="agent", session="s", quotes=[dict(text="x", source="")]),
                      dict(session="s"), dict(by="author", quotes=[dict(text="x", source="y")])):
            status, data, _ = self.call("POST", "/api/answer", dict(task="W1", ts=ts, body="a", **extra))
            self.assertIn(status, (400, 409), extra)
        self.assertEqual([e for e in self.log() if e["kind"] == "answer"], [])

    def test_new_task_and_edit_task_with_by_agent_record_the_goal_as_the_agents(self):
        quotes = [dict(text="make it fast", source="transcript line 12")]
        new = self.call("POST", "/api/new", dict(name="Fast", goal="Speed up.", by="agent",
                                                  session="talk-4", quotes=quotes))[1]["added"]
        v = dfs_tree.voice_of_section(dfs_tree.load(new), "Goal")
        self.assertEqual((v["who"], v["session"], v["quotes"]), ("agent", "talk-4", quotes))
        self.call("POST", "/api/edit_task", dict(task=new, name="Fast", goal="Speed up more.", by="author"))
        self.assertEqual(dfs_tree.voice_of_section(dfs_tree.load(new), "Goal")["who"], "author")

    def test_a_correction_carries_the_mark_and_approve_and_own_are_recorded_beside_it(self):
        self.call("POST", "/api/correct", dict(task="W1", node="W1.1", body="Do B.", by="agent", session="app-2"))
        t = dfs_tree.load("W1")
        c = [e for e in t["log"] if e["kind"] == "correct"][0]
        self.assertEqual(dfs_tree.voice(t, c)["who"], "agent")
        self.assertEqual(self.call("POST", "/api/approve", dict(task="W1", target=c["ts"], by="author"))[0], 200)
        t = dfs_tree.load("W1")
        self.assertEqual((dfs_tree.voice(t, c)["who"], dfs_tree.voice(t, c)["approved"]), ("agent", True))
        self.assertEqual(self.call("POST", "/api/own", dict(task="W1", target=c["ts"], by="author"))[0], 200)
        self.assertEqual(dfs_tree.voice(dfs_tree.load("W1"), c)["who"], "author")
        self.assertEqual(self.call("POST", "/api/own", dict(task="W1", target="nope", by="author"))[0], 409)

    def test_an_own_or_approve_with_an_agent_mark_or_none_is_a_400_and_writes_nothing(self):
        self.call("POST", "/api/correct", dict(task="W1", node="W1.1", body="Do B.", by="agent", session="app-2"))
        c = [e for e in dfs_tree.load("W1")["log"] if e["kind"] == "correct"][0]
        before = (self.root / ".dfs" / "items" / "W1.log.md").read_text()
        for act in ("own", "approve"):
            for extra in ({}, dict(by="agent", session="app-9")):
                code, out, _ = self.call("POST", "/api/" + act, dict(task="W1", target=c["ts"], **extra))
                self.assertEqual(code, 400, (act, extra, out))
                self.assertIn("is the author's", out["error"])
        self.assertEqual((self.root / ".dfs" / "items" / "W1.log.md").read_text(), before)
        v = dfs_tree.voice(dfs_tree.load("W1"), c)
        self.assertEqual((v["who"], v["owned"], v["approved"]), ("agent", False, False))

    def test_the_task_the_page_reads_marks_whose_words_each_text_is(self):
        """The Goal, an answer and a correction are read with who composed them: the author's, an agent's
        (its quote drawn as the author's with its source) or unknown. An agent-written correction carries the
        approve and own targets the page posts, and an agent-written accept still accepts."""
        goal = self.task()["rows"][0]
        self.assertEqual((goal["name"], goal["voice"]["who"]), ("Goal", "unknown"))      # written before the marks
        self.assertIn("unknown origin", goal["voice"]["label"])
        self.call("POST", "/api/edit_task", dict(task="W1", name="One", goal="Agent's goal.", by="agent",
                                                  session="talk-9", quotes=[dict(text="ship it", source="chat turn 2")]))
        goal = self.task()["rows"][0]
        self.assertEqual(goal["voice"]["who"], "agent")
        self.assertIn(["quote", "ship it"], goal["parts"])
        self.assertIn(["source", "the author's words, from chat turn 2"], goal["parts"])
        self.assertEqual(goal["parts"][0][0], "agent")
        self.call("POST", "/api/correct", dict(task="W1", node="W1.1", body="Do B.", by="agent", session="app-2"))
        row = next(r for r in self.task()["rows"] if r.get("id") == "W1.1")
        marks = [b for b in row["card"] if b[0].startswith("mark_")]
        self.assertEqual([m[0] for m in marks], ["mark_agent"])
        self.assertEqual((marks[0][2]["kind"], marks[0][2]["approved"], marks[0][2]["owned"]), ("correct", False, False))
        self.assertIn(["agent", "Do B."], row["card"])
        self.call("POST", "/api/own", dict(task="W1", target=marks[0][2]["ts"], by="author"))
        row = next(r for r in self.task()["rows"] if r.get("id") == "W1.1")
        self.assertEqual([b[0] for b in row["card"] if b[0].startswith("mark_")], ["mark_author"])

    def test_the_page_draws_the_three_styles_and_the_buttons_to_approve_or_own(self):
        html = (HERE / "web" / "index.html").read_text()
        for style in (".voice.author", ".voice.agent", ".voice.unknown"):
            self.assertIn(style, html)
        for act in ('data-act="${act}"', "approve: async", "own: async", 'api("api/approve"', 'api("api/own"'):
            self.assertIn(act, html)

    def dump_page(self, route):
        """The page's DOM after its own script has run against this server, from headless chromium's
        `--dump-dom` (it needs no fonts: it reads the DOM, not pixels). Skipped when there is no chromium."""
        chrome = (os.environ.get("DFS_CHROMIUM") or shutil.which("chromium") or shutil.which("chromium-browser")
                  or shutil.which("google-chrome"))
        if not chrome:
            self.skipTest("no chromium on PATH (or DFS_CHROMIUM) to run the page")
        # The page's `/api/events` stream never ends, and headless chromium waits for it before it dumps the DOM
        # (90 s and a timeout here). The page falls back to polling with no EventSource, so serve it without one.
        served = dfs_web.index_html
        no_stream = lambda *a, **k: served(*a, **k).replace(b"<head>", b"<head><script>window.EventSource = undefined</script>", 1)
        with mock.patch.object(dfs_web, "index_html", no_stream), tempfile.TemporaryDirectory() as d:
            run = subprocess.run([chrome, "--headless", "--no-sandbox", "--disable-gpu", "--virtual-time-budget=8000",
                                  f"--user-data-dir={d}/profile", "--dump-dom",
                                  "http://127.0.0.1:%d/#/%s" % (self.port, route)],
                                 capture_output=True, text=True, timeout=90)
        self.assertIn("<html", run.stdout, run.stderr[-400:])
        return run.stdout

    def buttons(self, dom, act):
        return re.findall(r'<button[^>]*data-act="%s"[^>]*>' % act, dom)

    def test_the_page_run_against_texts_of_each_kind_draws_each_style_quote_and_button(self):
        """The real page, loaded in headless chromium against this server and read as DOM (not a string
        search of its source): an unknown Goal, an agent's Goal with a quoted source, and a node whose
        corrections are the author's, an agent's with a quote, unknown and an approved agent's. Each is drawn in
        its own `voice` class, the quote shows its source, and Approve and "These are my words" are offered on
        every text but the author's (an approved text offers only the second)."""
        dom = self.dump_page("t/W1")
        self.assertRegex(dom, r'<div class="voice unknown">', "the unmarked Goal reads unknown")
        self.assertIn("unknown origin", dom)
        self.assertEqual(len(self.buttons(dom, "approve")), 1)
        self.assertEqual(len(self.buttons(dom, "own")), 1)
        self.assertIn('data-target="Goal"', dom)
        self.call("POST", "/api/edit_task", dict(task="W1", name="One", goal="Agent's goal.", by="agent", session="talk-9",
                                                  quotes=[dict(text="ship it", source="chat turn 2")]))
        dom = self.dump_page("t/W1")
        self.assertRegex(dom, r'<div class="voice agent">')
        self.assertNotIn('<div class="voice unknown">', dom)
        self.assertIn("talk-9", dom)
        self.assertIn('<div class="quote">ship it</div><div class="source">the author\'s words, from chat turn 2</div>', dom)
        self.call("POST", "/api/approve", dict(task="W1", target="Goal", by="author"))
        dom = self.dump_page("t/W1")
        self.assertEqual((len(self.buttons(dom, "approve")), len(self.buttons(dom, "own"))), (0, 1))
        self.assertIn("approved", dom)
        self.call("POST", "/api/own", dict(task="W1", target="Goal", by="author"))
        dom = self.dump_page("t/W1")
        self.assertRegex(dom, r'<div class="voice author">')
        self.assertEqual((len(self.buttons(dom, "approve")), len(self.buttons(dom, "own"))), (0, 0))

        for who, body in (("author", "Do A."), (dict(by="agent", session="app-2"), "Do B."), (None, "Do C.")):
            mark = dict(by="author") if who == "author" else who or {}
            self.call("POST", "/api/correct", dict(task="W1", node="W1.1", body=body, **mark))
        dom = self.dump_page("t/W1/W1.1")
        for cls in ("author", "agent", "unknown"):
            self.assertRegex(dom, r'<div class="mark %s">' % cls)
        self.assertEqual((len(self.buttons(dom, "approve")), len(self.buttons(dom, "own"))), (2, 2))
        ts = [e["ts"] for e in dfs_tree.load("W1")["log"] if e["kind"] == "correct" and e["by"] == "agent:app-2"][0]
        self.call("POST", "/api/approve", dict(task="W1", target=ts, by="author"))
        dom = self.dump_page("t/W1/W1.1")
        self.assertEqual((len(self.buttons(dom, "approve")), len(self.buttons(dom, "own"))), (1, 2))

    def test_a_write_must_be_json_and_a_read_changes_nothing(self):
        before = (self.root / ".dfs" / "items" / "W1.md").read_text()
        self.assertEqual(self.call("POST", "/api/accept", "task=W1",
                                   ctype="application/x-www-form-urlencoded")[0], 415)
        for path in ("/api/state", "/api/task/W1", "/api/assumptions"):
            self.assertEqual(self.call("GET", path)[0], 200)
        self.assertEqual((self.root / ".dfs" / "items" / "W1.md").read_text(), before)

    # ── being told, not asking ──────────────────────────────────────────────────
    def events(self, last=None, preamble=False, since=None):
        """An open `/api/events`: a function that returns the next `event:` as (name, data)."""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("GET", "/api/events" + ("?since=%s" % since if since is not None else ""), headers={"Last-Event-ID": last} if last else {})
        r = conn.getresponse()
        self.assertEqual((r.status, r.getheader("Content-Type")), (200, "text/event-stream"))
        self.addCleanup(conn.close)

        def next_event():
            name = None
            while True:
                line = r.fp.readline().decode()
                if line.startswith("id:"):
                    next_event.id = line.split(":", 1)[1].strip()
                if line.startswith("event:"):
                    name = line.split(":", 1)[1].strip()
                elif line.startswith("data:") and name:
                    return name, json.loads(line.split(":", 1)[1])
                if not line:
                    return None
        next_event.id = None
        while preamble:                               # the lines before any event: retry and the number to start from
            line = r.fp.readline().decode()
            if line.startswith("id:"):
                next_event.id = line.split(":", 1)[1].strip()
            if line in ("\n", ""):
                break
        return next_event

    def test_a_page_that_has_heard_no_change_is_caught_up_on_reconnecting(self):
        """The first connection hands the page the number it starts from, so a drop before any change
        still reconnects with an id, and the changes made while it was away are told."""
        first = self.events(preamble=True)
        self.assertIsNotNone(first.id)
        dfs_web.HUB.notify(["W1"])                    # made while the page was away
        again = self.events(first.id)
        name, data = again()
        self.assertEqual(name, "change")
        self.assertEqual(data["v"], int(first.id) + 1)
        # a server that restarted holds a new number: the page's old one is not it
        restarted = self.events(str(int(first.id) - 10 ** 6))
        self.assertEqual(restarted()[0], "change")

    def test_a_new_page_is_told_what_came_after_the_number_its_reads_were_made_at(self):
        """A read says the number it was begun at; a page that connects after its reads says it as `since`,
        and a change made between the two is told. A page whose reads are as new is told nothing."""
        status, _, resp = self.call("GET", "/api/state")
        read_at = resp.getheader("X-Roadmap-Version")
        self.assertEqual((status, read_at), (200, str(dfs_web.HUB.version)))
        self.assertIsNone(self.call("GET", "/")[2].getheader("X-Roadmap-Version"), "only the API's reads carry a number")
        self.assertIsNone(self.call("POST", "/api/accept", dict(task="W1"))[2].getheader("X-Roadmap-Version"))
        up_to_date = self.events(since=read_at)
        dfs_web.HUB.notify(["W1"])                    # made between the read and the connection
        late = self.events(since=read_at)
        name, data = late()
        self.assertEqual(name, "change")
        self.assertGreater(data["v"], int(read_at))          # not "== read_at + 1": another notifier may have bumped it too
        # Told nothing at connecting: what it hears is the notify. A watcher left running by an earlier test also
        # notifies on the accept's write above, so an event that names no task may come first: wait for W1's.
        def hear(stream, tasks):
            heard = []
            while tasks not in heard and len(heard) < 4:
                name, data = stream()
                self.assertEqual(name, "change")
                heard.append(data["tasks"])
            self.assertIn(tasks, heard)
            return data
        data = hear(up_to_date, ["W1"])
        again = self.events(since=read_at, last=str(data["v"]))     # a reconnect's own number wins over the first one
        dfs_web.HUB.notify(["W2"])
        hear(again, ["W2"])
        odd = self.events(since="%C2%B2", preamble=True)         # a superscript two passes str.isdigit but is no number: it is taken as no number (smoke only; green on the old check too)
        self.assertEqual(odd.id, str(dfs_web.HUB.version))        # treated as no number: told nothing, given the number to hold

    def test_a_page_that_failed_to_load_connects_with_since_zero_and_is_told_at_once(self):
        """`?since=0` is behind every number the hub holds (it starts at the epoch in ms), so the stream queues one
        catch-up and a page that shows "Could not load" reads again without a Retry."""
        self.assertGreater(dfs_web.HUB.version, 0)
        name, data = self.events(since="0")()
        self.assertEqual(name, "change")
        self.assertIsNone(data["tasks"])              # not said which: reread everything

    def test_a_new_page_is_told_nothing_until_a_write_lands_and_a_reconnecting_one_is_told_it_missed_some(self):
        nxt = self.events()
        ts = self.task()["rows"][-1]["raises"][0]["ts"]
        self.assertEqual(self.call("POST", "/api/answer", dict(task="W1", ts=ts, body="Many."))[0], 200)
        name, data = nxt()                            # the write is the first thing it hears
        self.assertEqual((name, data["tasks"]), ("change", None))     # a write does not say which task
        behind = self.events(str(data["v"] - 1))      # a page that last heard an older number
        self.assertEqual(behind()[0], "change")

    def test_a_change_made_elsewhere_reaches_the_listener_with_the_task_it_changed(self):
        """A chain or the terminal screen writing the task file: the watcher notices."""
        stop = threading.Event()
        self.addCleanup(stop.set)
        threading.Thread(target=dfs_web.watch, args=(stop, 0.05), daemon=True).start()
        nxt = self.events()
        dfs_tree.append_log("W1", "answer", [dfs_tree.open_raises(dfs_tree.load("W1"))[0]["ts"]], "Many.")
        name, data = nxt()
        self.assertEqual((name, data["tasks"]), ("change", ["W1"]))

    def test_which_tasks_a_change_names(self):
        sig = [("/r/.dfs/items/W1.md", 1), ("/r/.dfs/items/W2/a.md", 1), ("/r/.dfs/state/archive/items/W3.md", 1),
               ("order", 1), ("activity", 1), ("/tmp/runs/d1/meta.json", 1)]
        bump = lambda key: [(k, v + 1 if k == key else v) for k, v in sig]
        self.assertEqual(dfs_web.changed_tasks(sig, bump("/r/.dfs/items/W1.md")), ["W1"])
        self.assertEqual(dfs_web.changed_tasks(sig, bump("/r/.dfs/items/W2/a.md")), ["W2"])
        self.assertEqual(dfs_web.changed_tasks(sig, bump("/r/.dfs/state/archive/items/W3.md")), ["W3"])
        self.assertEqual(dfs_web.changed_tasks(sig, bump("order")), [])
        self.assertEqual(dfs_web.changed_tasks(sig, bump("activity")), [])
        self.assertIsNone(dfs_web.changed_tasks(sig, bump("/tmp/runs/d1/meta.json")))      # a chain's progress: any task page may show it
        self.assertEqual(dfs_web.changed_tasks(sig, sig + [("/r/.dfs/items/W9.md", 1)]), ["W9"])    # a new task
        self.assertEqual(dfs_web.changed_tasks(sig, sig[1:]), ["W1"])      # a removed one
        self.assertEqual(dfs_web.changed_tasks(sig, bump("/r/.dfs/items/W1.md") + [("/r/.dfs/items/W13@tag.md", 1)]), ["W1", "W13"])      # a branch's part is its task

    def test_a_repo_under_an_items_directory_names_its_own_tasks(self):
        # `~/items/app2/` holds the repo: the first `items/<name><digits>/` in the path is the directory, not a task.
        for base in ("/home/u/items/app2", "/tmp/x/items/a1/.dfs/worktrees/W9", "C:\\items\\app2"):
            sep = "\\" if "\\" in base else "/"
            key = sep.join([base, ".dfs", "items", "W9.md"])
            sig = [(key, 1), ("order", 1)]
            self.assertEqual(dfs_web.changed_tasks(sig, [(key, 2), ("order", 1)]), ["W9"], base)
            part = sep.join([base, ".dfs", "items", "W9", "a.md"])
            self.assertEqual(dfs_web.changed_tasks([], [(part, 1)]), ["W9"], base)
            arch = sep.join([base, ".dfs", "state", "archive", "items", "W3.md"])
            self.assertEqual(dfs_web.changed_tasks([], [(arch, 1)]), ["W3"], base)
        # a file in the repo that is no task's must not be named after the directory: rereads everything
        self.assertIsNone(dfs_web.changed_tasks([], [("/home/u/items/app2/.dfs/runs/d1/meta.json", 1)]))

    def test_a_burst_of_changes_is_one_with_the_tasks_of_all_and_unsaid_wins(self):
        self.assertEqual(dfs_web.merge_changes((1, ["W2"]), (2, ["W1"])), (2, ["W1", "W2"]))
        self.assertEqual(dfs_web.merge_changes((1, ["W2"]), (2, None)), (2, None))
        self.assertEqual(dfs_web.merge_changes((1, None), (2, ["W1"])), (2, None))

    # ── what it shows ───────────────────────────────────────────────────────────
    def test_the_list_says_what_waits_on_the_author(self):
        status, data, _ = self.call("GET", "/api/state")
        self.assertEqual(status, 200)
        w1 = data["items"][0]
        self.assertEqual((w1["id"], w1["status"]), ("W1", "blocked"))
        self.assertTrue(w1["needs_you"])
        self.assertEqual(w1["assumptions"], ["W1.2"])
        self.assertEqual(w1["rev"], "rev 2")          # the raise and the assumption
        self.assertNotIn("2026-09-25T", w1["why"], "a timestamp is shown as an age")

    def test_a_row_says_if_a_chain_is_running_on_it_and_if_the_work_takes_it_next(self):
        row = lambda: self.call("GET", "/api/state")[1]["items"][0]
        self.fake.next_item = None
        self.assertEqual((row()["running"], row()["next"]), ("", False))
        self.fake.next_item = "W1"
        self.fake.run_dirs = [test_worker.run("d1", "W1", live=True, run_no="2", cap="5")]
        self.assertEqual((row()["running"], row()["next"]), ("run 2/5", True))

    def test_the_works_pin_is_the_next_task_while_it_is_open_and_the_order_otherwise(self):
        self.fake.pin("W2")
        self.fake.next_item = "W1"
        self.assertEqual(self.call("GET", "/api/work")[1]["next"], "W2")
        self.fake.world_items[1]["status"] = "done"
        self.assertEqual(self.call("GET", "/api/work")[1]["next"], "W1")

    def test_with_the_work_off_the_rows_still_say_what_runs_and_what_is_next(self):
        dfs_web.WORK.update(enabled=False)
        self.assertEqual(dfs_web.work_marks(dict(items=[], next_item="W4")), ({}, "W4"))
        work = self.call("GET", "/api/work")[1]
        self.assertEqual((work["enabled"], work["live"]), (False, []))

    def test_a_node_drawn_at_its_parents_column_says_it_is_a_chain_step(self):
        rows = {r["key"]: r for r in self.task()["rows"] if r["kind"] == "node"}
        self.assertEqual({k: (r["depth"], r["chain"]) for k, r in rows.items()},
                         {"W1.1": (0, False), "W1.2": (0, True), "W1.3": (0, True)})

    def test_a_node_says_whether_it_is_done_started_or_not_begun(self):
        path = self.root / ".dfs" / "items" / "W1.md"
        path.write_text(path.read_text().replace(
            "## Log", "### W1.4 · Park\nParent: W1.1\nStatus: parked\n\n"
            "### W1.5 · Under it\nParent: W1.4\nStatus: started\n\n"
            "### W1.6 · Backed out\nParent: W1.1\nStatus: refuted\n\n## Log"))
        progress = lambda: {r["key"]: r["progress"] for r in self.task()["rows"] if r["kind"] == "node"}
        self.assertEqual(progress(), {"W1.1": "done", "W1.2": "done", "W1.3": "open", "W1.4": "",
                                      "W1.5": "", "W1.6": ""})
        dfs_tree.start_node("W1", "W1.3")
        self.assertEqual(progress()["W1.3"], "started")
        rows = {r["key"]: r for r in self.task()["rows"] if r["kind"] == "node"}
        self.assertEqual((rows["W1.3"]["status"], rows["W1.5"]["status"]), ("open", "dormant"))

    def test_a_node_carries_its_skim_flags_and_card(self):
        rows = {r["key"]: r for r in self.task()["rows"]}
        n = rows["W1.2"]
        self.assertEqual(n["skim"], "memory is flat over 10k ids.")
        self.assertTrue(n["assumes"] and n["ask"])
        self.assertEqual(n["wrong"], "a client returns inside one window.")
        self.assertEqual(rows["W1.1"]["wrong"], "", "a node with no Hypothesis has none")
        roles = [r for r, _ in n["card"]]
        self.assertNotIn("head", roles, "the heading is the row")
        self.assertIn(["amber", "Idle buckets are safe to drop."], n["card"])
        self.assertIn(["amber", "a client returns inside one window."], n["card"])
        raised = rows["W1.3"]
        self.assertEqual(len(raised["raises"]), 1)
        self.assertEqual(raised["raises"][0]["body"], "Is churn from one client or many?")
        self.assertNotIn("Raise", [t for _, t in raised["card"]], "the page draws raises itself")

    def test_a_rows_wrong_if_leaves_out_the_answer_page_path_and_keeps_the_page(self):
        path = self.root / ".dfs" / "items" / "W1.md"
        page = ".dfs/artefacts/e1ab3804-4db6-4358-a8dc-45beed23a27c.html"
        path.write_text(path.read_text().replace(
            "Wrong if a client returns inside one window.",
            "Wrong if a client returns inside one window. " + page))
        n = {r["key"]: r for r in self.task()["rows"]}["W1.2"]
        self.assertEqual(n["wrong"], "a client returns inside one window.")
        self.assertEqual(n["page"], "e1ab3804-4db6-4358-a8dc-45beed23a27c.html")
        status, data, _ = self.call("GET", "/api/assumptions")
        self.assertEqual(data["assumed"][0]["wrong"], "a client returns inside one window.")

    def test_the_accept_dialogs_assumption_carries_its_first_evidence_lines(self):
        """The dialog's assumptions list shows each one's Evidence: four lines at most, each cut at a word, a picture's
        markdown dropped, and how many more the node sheet holds. A shelved node's lives in the archive."""
        path = self.root / ".dfs" / "items" / "W1.md"
        long = "for: " + "word " * 80
        lines = ["for: a line ![shot](.dfs/artefacts/aa.png) with a picture and [a page](.dfs/artefacts/bb.html) link", long, "against: b", "for: c", "for: d", "for: e"]
        text = path.read_text().replace("Determination: Confirmed: memory is flat over 10k ids.",
                                        "Evidence:\n" + "".join("- %s\n" % l for l in lines) +
                                        "Determination: Confirmed: memory is flat over 10k ids.", 1)
        path.write_text(text)
        os.utime(path, (time.time() + 10, time.time() + 10))     # the page reads a task again when its file's time moves
        ev = self.task()["assumed"][0]["evidence"]
        self.assertEqual(len(ev["lines"]), 4)
        self.assertEqual(ev["more"], 2)
        self.assertEqual(ev["lines"][0], "for: a line with a picture and a page link")
        self.assertTrue(ev["lines"][1].endswith(" …") and len(ev["lines"][1]) <= 222, ev["lines"][1][-30:])
        # Evidence shelved to the archive is read from there.
        path.write_text(text.replace("Evidence:\n" + "".join("- %s\n" % l for l in lines), "Evidence: archived.\n"))
        arc = self.root / ".dfs" / "archive" / "items" / "W1.md"
        arc.parent.mkdir(parents=True, exist_ok=True)
        arc.write_text("**W1.2 Evidence**:\n- for: shelved.\n- against: and this.\n")
        for f in (path, arc):
            os.utime(f, (time.time() + 20, time.time() + 20))
        ev = self.task()["assumed"][0]["evidence"]
        self.assertEqual((ev["lines"], ev["more"]), (["for: shelved.", "against: and this."], 0))

    def test_a_dialog_opens_at_its_heading_not_scrolled_to_its_first_box(self):
        # A source check: plain unittest has no browser. `docs/ux-web-dialogs.py` draws it. It found chromium scrolling
        # the focused box into view after showModal even with preventScroll, so the form is put back until touched.
        src = (HERE / "web" / "index.html").read_text()
        body = src[src.index("function form(html, onsubmit)"):]
        body = body[:body.index("f.addEventListener(\"submit\"")]
        self.assertIn("if (!touched) f.scrollTop = 0", body)
        for ev in ("pointerdown", "touchstart", "wheel", "keydown"):
            self.assertIn(ev, body)              # the reader's own scroll is never undone

    def test_the_accept_dialog_lists_assumptions_in_a_box_that_scrolls_and_keeps_its_buttons(self):
        src = (HERE / "web" / "index.html").read_text()
        css = (HERE / "web" / "design.css").read_text()
        self.assertIn("evidenceHtml(x)", src)
        self.assertIn('<span class="way ${m[1]}">', src)   # "for:" and "against:" are drawn apart from the line
        self.assertIn("dialog ul.ev .way.against", css)
        self.assertIn('<ul class="assume"', src)
        box = css[css.index("dialog ul.assume {"):]
        box = box[:box.index("}")]
        self.assertIn("flex: none", box)         # a flex column shrinks a box without it to its padding
        self.assertIn("max-height", box)         # so Cancel and Accept stay on screen
        self.assertIn("overflow: auto", box)

    def test_the_assumptions_across_tasks(self):
        status, data, _ = self.call("GET", "/api/assumptions")
        self.assertEqual([a["id"] for a in data["assumed"]], ["W1.2"])
        self.assertEqual(data["assumed"][0]["wrong"], "a client returns inside one window.")

    # ── what it writes ──────────────────────────────────────────────────────────
    def test_an_answer_is_the_log_entry_the_terminal_writes_and_cannot_be_given_twice(self):
        ts = self.task()["rows"][-1]["raises"][0]["ts"]
        self.assertEqual(self.call("POST", "/api/answer", dict(task="W1", ts=ts, body=" "))[0], 400)
        status, data, _ = self.call("POST", "/api/answer", dict(task="W1", ts=ts, body="Many."))
        self.assertEqual(status, 200)
        e = self.log()[-1]
        self.assertEqual((e["kind"], e["args"], e["body"].strip()), ("answer", [ts], "Many."))
        self.assertEqual(self.call("POST", "/api/answer", dict(task="W1", ts=ts, body="Again"))[0], 409)

    def test_a_correction_overrules_a_node_and_says_so(self):
        self.assertEqual(self.call("POST", "/api/correct", dict(
            task="W1", node="W1.2", verdict="maybe", body="x"))[0], 400)
        self.assertEqual(self.call("POST", "/api/correct", dict(task="W1", node="W1.2", body=" "))[0], 400)
        status, data, _ = self.call("POST", "/api/correct", dict(
            task="W1", node="W1.2", body="It leaks under churn."))
        self.assertEqual(status, 200)
        e = self.log()[-1]
        self.assertEqual((e["kind"], e["args"], e["body"].strip()), ("correct", ["W1.2"], "It leaks under churn."))
        row = {r["key"]: r for r in data["task"]["rows"]}["W1.2"]
        self.assertTrue(row["overruled"])
        self.assertTrue(row["skim"].startswith("overruled by you:"))
        self.assertFalse(row["assumes"], "a refuted node's assumption is moot")

    def add_worked_sibling(self):
        f = self.root / ".dfs" / "items" / "W1.md"
        f.write_text(f.read_text().replace(
            "## Log", "### W1.4 · Another way\nParent: W1.2\nStatus: confirmed\n"
            "Determination: Done.\n\n### W1.5 · Idle\nParent: W1.2\nStatus: open\n\n## Log"))

    def test_confirming_is_refused_and_a_correction_prunes_and_asks_nothing_about_siblings(self):
        self.add_worked_sibling()
        rows = {r["key"]: r for r in self.task()["rows"] if r["kind"] == "node"}
        self.assertNotIn("parks", rows["W1.3"])
        ask = dict(task="W1", node="W1.3", verdict="confirmed", body="Fine as it is.")
        status, data, _ = self.call("POST", "/api/correct", ask)
        self.assertEqual(status, 400)
        self.assertIn("directive", data["error"])
        self.assertEqual([e for e in self.log() if e["kind"] == "correct"], [])
        self.assertEqual(self.call("POST", "/api/correct", dict(
            task="W1", node="W1.3", body="No."))[0], 200, "no sibling holding work is asked about")
        e = self.log()[-1]
        self.assertEqual((e["kind"], e["args"]), ("correct", ["W1.3"]))

    def test_an_older_form_that_refutes_still_works(self):
        status, _, _ = self.call("POST", "/api/correct", dict(
            task="W1", node="W1.3", verdict="refuted", body="No."))
        self.assertEqual(status, 200)
        self.assertEqual(self.log()[-1]["args"], ["W1.3"])

    def test_a_node_an_older_confirmation_ruled_on_is_not_ticked(self):
        """An older `correct <node> confirmed` line is the author's word; nothing may be built, so no tick."""
        dfs_tree.append_log("W1", "correct", ["W1.3", "confirmed"], "Fine as it is.")
        rows = {r["key"]: r for r in self.task()["rows"] if r["kind"] == "node"}
        self.assertEqual((rows["W1.3"]["status"], rows["W1.3"]["progress"]), ("confirmed", "ruled"))
        self.assertEqual(rows["W1.1"]["progress"], "done")

    # ── reordering the task list ────────────────────────────────────────────────
    def three_tasks(self):
        for n in ("W2", "W3"):
            (self.root / ".dfs" / "items" / (n + ".md")).write_text(
                "# %s · Task %s\n\n## Goal\n\nGoal %s.\n\n## Tree\n\n## Log\n" % (n, n, n))

    def ids(self, data):
        return [i["id"] for i in data["items"]]

    def order_file(self):
        return (self.root / ".dfs" / "order.md").read_text()

    def test_a_task_moves_among_its_siblings_and_the_order_is_written(self):
        self.three_tasks()
        status, data, _ = self.call("POST", "/api/order", dict(item="W2", move="up"))   # up the screen is later in the order
        self.assertEqual((status, self.ids(data)), (200, ["W1", "W3", "W2"]))
        self.assertEqual(self.order_file().splitlines()[-3:], ["- W1", "- W3", "- W2"])
        self.assertEqual(self.ids(self.call("GET", "/api/state")[1]), ["W1", "W3", "W2"])
        status, data, _ = self.call("POST", "/api/order", dict(item="W1", move="up"))
        self.assertEqual((status, self.ids(data)), (200, ["W3", "W1", "W2"]))
        status, data, _ = self.call("POST", "/api/order", dict(item="W1", move="down"))
        self.assertEqual((status, self.ids(data)), (200, ["W1", "W3", "W2"]))

    def test_a_task_is_placed_beside_a_sibling_and_a_stranger_is_refused(self):
        self.three_tasks()
        status, data, _ = self.call("POST", "/api/order", dict(item="W1", move="place", target="W3", where="after"))
        self.assertEqual((status, self.ids(data)), (200, ["W2", "W3", "W1"]))
        self.assertEqual(self.order_file().splitlines()[-3:], ["- W2", "- W3", "- W1"])
        status, data, _ = self.call("POST", "/api/order", dict(item="W1", move="place", target="W2", where="before"))
        self.assertEqual((status, self.ids(data)), (200, ["W1", "W2", "W3"]))
        self.call("POST", "/api/order", dict(item="W3", move="in"))      # W3 now under W2
        before = self.order_file()
        for body, code in ((dict(item="W3", target="W1", where="after"), 409),
                           (dict(item="W1", target="W1", where="after"), 409),
                           (dict(item="W1", target="W9", where="after"), 404),
                           (dict(item="W1", target="W2", where="beside"), 400),
                           (dict(item="W1", where="after"), 400)):
            self.assertEqual(self.call("POST", "/api/order", dict(move="place", **body))[0], code, body)
        self.assertEqual(self.order_file(), before)

    def test_a_task_goes_under_the_one_above_and_back_out(self):
        self.three_tasks()
        _, data, _ = self.call("POST", "/api/order", dict(item="W2", move="in"))
        self.assertEqual([(i["id"], i["depth"]) for i in data["items"]],
                         [("W1", 0), ("W2", 1), ("W3", 0)])
        _, data, _ = self.call("POST", "/api/order", dict(item="W2", move="out"))
        self.assertEqual([(i["id"], i["depth"]) for i in data["items"]],
                         [("W1", 0), ("W2", 0), ("W3", 0)])

    def test_a_break_is_added_and_taken_away_and_survives_other_moves(self):
        self.three_tasks()
        _, data, _ = self.call("POST", "/api/order", dict(item="W1", move="break"))
        self.assertEqual([(i["id"], i["segment"]) for i in data["items"]],
                         [("W1", 0), ("W2", 1), ("W3", 1)], "the break goes above W1 on the screen: after it in the file")
        self.assertIn("---", self.order_file())
        _, data, _ = self.call("POST", "/api/order", dict(item="W2", move="up"))
        self.assertEqual([(i["id"], i["segment"]) for i in data["items"]],
                         [("W1", 0), ("W3", 1), ("W2", 1)], "a move keeps the fence")
        _, data, _ = self.call("POST", "/api/order", dict(item="W1", move="break"))
        self.assertEqual({i["segment"] for i in data["items"]}, {0})
        self.assertNotIn("---", self.order_file())

    def test_a_stop_break_is_made_flipped_and_survives_other_moves(self):
        self.three_tasks()
        _, data, _ = self.call("POST", "/api/order", dict(item="W1", move="stop"))
        self.assertEqual([(i["id"], i["segment"], i["stop"]) for i in data["items"]],
                         [("W1", 0, False), ("W2", 1, True), ("W3", 1, True)],
                         "no fence there: one is put in that stops a work")
        self.assertIn("--- stop", self.order_file())
        _, data, _ = self.call("POST", "/api/order", dict(item="W2", move="up"))
        self.assertEqual([(i["id"], i["stop"]) for i in data["items"]],
                         [("W1", False), ("W3", True), ("W2", True)], "a move keeps the stop")
        _, data, _ = self.call("POST", "/api/order", dict(item="W1", move="stop"))
        self.assertEqual({i["stop"] for i in data["items"]}, {False}, "a stop break made plain")
        self.assertEqual({i["segment"] for i in data["items"]}, {0, 1}, "the fence stays")
        self.assertNotIn("--- stop", self.order_file())
        _, data, _ = self.call("POST", "/api/order", dict(item="W1", move="break"))
        self.assertEqual({i["segment"] for i in data["items"]}, {0})
        self.assertNotIn("---", self.order_file())

    def test_a_stop_break_that_cannot_be_made_is_refused_and_writes_nothing(self):
        self.three_tasks()
        status, data, _ = self.call("POST", "/api/order", dict(item="W3", move="stop"))
        self.assertEqual(status, 409)
        self.assertIn("top item", data["error"])
        self.assertFalse((self.root / ".dfs" / "order.md").exists())

    def test_a_move_that_cannot_be_made_is_refused_with_the_reason_and_writes_nothing(self):
        self.three_tasks()
        for item, move, why in (("W3", "up", "first"), ("W1", "down", "last"),
                                ("W1", "out", "root"), ("W1", "in", "no sibling below"),
                                ("W3", "break", "top item")):
            status, data, _ = self.call("POST", "/api/order", dict(item=item, move=move))
            self.assertEqual(status, 409, (item, move))
            self.assertIn(why, data["error"])
        self.assertFalse((self.root / ".dfs" / "order.md").exists())
        self.assertEqual(self.call("POST", "/api/order", dict(item="W9", move="up"))[0], 404)
        self.assertEqual(self.call("POST", "/api/order", dict(item="W1", move="sideways"))[0], 400)
        self.assertEqual(self.call("POST", "/api/order", dict(move="up"))[0], 400)

    def test_a_tree_is_accepted_only_when_it_is_finished(self):
        self.assertEqual(self.call("POST", "/api/accept", dict(task="W1"))[0], 409)
        self.assertFalse(self.task()["acceptable"])

    def test_a_done_accepted_task_whose_branch_is_unmerged_with_no_chain_left_is_acceptable_again(self):
        import runs as dfs_runs
        done = ("# W1 · Bound the limiter\n\n## Goal\n\nKeep it bounded.\n\n## Tree\n\n"
                "### W1.1 · Measure\nStatus: confirmed\nApproach: Count.\n"
                "Determination: Confirmed: it grows.\n\n## Log\n\n"
                "- 2026-09-25T09:00:00Z · session · work · run-1\n"
                "- 2026-09-25T09:05:00Z · end · work · ok\n"
                "- 2026-09-25T09:06:00Z · accept\n")
        (self.root / ".dfs" / "items" / "W1.md").write_text(done)
        old = dfs_runs.live_for
        try:
            dfs_runs.live_for = lambda task, mode="work": None
            self.assertFalse(self.task()["acceptable"], "merged or never branched: nothing to accept")
            wt = self.root / ".dfs" / "worktrees" / "W1"
            (wt / ".dfs" / "items").mkdir(parents=True)
            (wt / "elsewhere").mkdir()   # the gitdir its `.git` names
            (wt / ".git").write_text("gitdir: elsewhere\n")
            (wt / ".dfs" / "items" / "W1.md").write_text(done)
            self.assertTrue(self.task()["acceptable"], "accepted, branch unmerged, no chain left")
            dfs_runs.live_for = lambda task, mode="work": {"item": task}
            self.assertFalse(self.task()["acceptable"], "a live chain merges the accept itself")
        finally:
            dfs_runs.live_for = old

    def test_a_node_is_added_open_under_its_parent_and_a_missing_parent_is_refused(self):
        status, data, _ = self.call("POST", "/api/add", dict(
            task="W1", parent="W1.3", title="  Add a   metric ", approach="In src/metrics.py."))
        self.assertEqual(status, 200)
        self.assertEqual(data["added"], "W1.4")
        nd = dfs_tree.by_id(dfs_tree.load("W1"))["W1.4"]
        self.assertEqual((nd["status"], nd["parent"], nd["title"]), ("open", "W1.3", "Add a metric"))
        self.assertEqual(self.call("POST", "/api/add", dict(task="W1", parent="W1.9", title="x"))[0], 400)
        self.assertEqual(self.call("POST", "/api/add", dict(task="W1", title=""))[0], 400)

    def test_a_task_is_edited_in_its_name_and_goal(self):
        before = dfs_tree.load("W1")
        status, data, _ = self.call("POST", "/api/edit_task", dict(task="W1", name=" Faster  lookups ", goal="Hits above 90%.\n\nWhy: cost."))
        self.assertEqual(status, 200)
        self.assertEqual((data["task"]["name"], data["task"]["goal_text"]), ("Faster lookups", "Hits above 90%.\n\nWhy: cost."))
        t = dfs_tree.load("W1")
        self.assertEqual([n["raw"] for n in t["nodes"]], [n["raw"] for n in before["nodes"]])
        self.assertEqual(self.call("POST", "/api/edit_task", dict(task="W1", name="", goal="x"))[0], 400)
        self.assertEqual(self.call("POST", "/api/edit_task", dict(task="W1", name="x", goal="  "))[0], 400)
        self.assertEqual(self.call("POST", "/api/edit_task", dict(task="W99", name="x", goal="x"))[0], 404)
        self.assertEqual(self.call("POST", "/api/edit_task", dict(task="W1", name="x", goal="a\n## Log\nb"))[0], 409)
        self.assertEqual(dfs_tree.load("W1")["goal"], "Hits above 90%.\n\nWhy: cost.")

    def test_an_open_node_is_edited_and_a_determined_one_is_refused(self):
        status, data, _ = self.call("POST", "/api/edit_node", dict(task="W1", node="W1.3", title=" Check  churn ", approach="Run it twice."))
        self.assertEqual(status, 200)
        row = next(r for r in data["task"]["rows"] if r.get("id") == "W1.3")
        self.assertEqual((row["title"], row["approach"], row["editable"]), ("Check churn", "Run it twice.", True))
        self.assertFalse(next(r for r in data["task"]["rows"] if r.get("id") == "W1.2")["editable"])
        self.assertEqual(self.call("POST", "/api/edit_node", dict(task="W1", node="W1.2", title="x"))[0], 409)
        self.assertEqual(self.call("POST", "/api/edit_node", dict(task="W1", node="W1.9", title="x"))[0], 404)
        self.assertEqual(self.call("POST", "/api/edit_node", dict(task="W1", node="W1.3", title=""))[0], 400)

    def test_a_node_is_deleted_with_its_subtree_whatever_its_status(self):
        status, data, _ = self.call("POST", "/api/delete_node", dict(task="W1", node="W1.2"))
        self.assertEqual(status, 409, data)   # W1.3 under it is named by an open raise
        self.assertIn("answer it first", data["error"])
        self.call("POST", "/api/answer", dict(task="W1", ts="2026-09-25T09:05:00Z", body="go on"))
        status, data, _ = self.call("POST", "/api/delete_node", dict(task="W1", node="W1.2"))
        self.assertEqual(status, 200, data)
        self.assertEqual(data["deleted"], ["W1.2", "W1.3"])
        ids = [r.get("id") for r in data["task"]["rows"]]
        for gone in data["deleted"]:
            self.assertNotIn(gone, ids)
        self.assertIn("delete", [e["kind"] for e in dfs_tree.load("W1")["log"]])
        self.assertEqual(self.call("POST", "/api/delete_node", dict(task="W1", node="W1.2"))[0], 404)
        self.assertEqual(self.call("POST", "/api/delete_node", dict(task="W1"))[0], 400)

    def test_a_task_is_deleted_by_retiring_its_files_and_the_list_forgets_it(self):
        status, data, _ = self.call("POST", "/api/delete_task", dict(task="W1"))
        self.assertEqual((status, data["deleted"]), (200, "W1"))
        self.assertFalse(dfs_tree.exists("W1"))
        self.assertTrue((self.root / ".dfs" / "archive" / "deleted" / "items" / "W1.md").is_file())
        self.assertEqual(self.call("POST", "/api/delete_task", dict(task="W1"))[0], 404)

    def test_a_task_not_done_reviewed_and_pushed_is_not_archived_and_its_row_says_so(self):
        status, data, _ = self.call("POST", "/api/archive_task", dict(task="W1"))
        self.assertEqual(status, 409)
        self.assertIn("cannot be archived", data["error"])
        self.assertTrue(dfs_tree.exists("W1"))
        self.assertFalse((self.root / ".dfs" / "archive" / "archived").exists())
        self.assertEqual(self.call("POST", "/api/archive_task", dict(task="W9"))[0], 404)
        row = [i for i in self.call("GET", "/api/state")[1]["items"] if i["id"] == "W1"][0]
        self.assertIs(row["archivable"], False)

    def archive_by_hand(self, task="W1"):
        """What `archive_task` leaves: the task's files under `.dfs/archive/archived`, mirrored."""
        dest = self.root / ".dfs" / "archive" / "archived" / "items"
        dest.mkdir(parents=True)
        (self.root / ".dfs" / "items" / ("%s.md" % task)).rename(dest / ("%s.md" % task))

    def test_archived_tasks_are_listed_apart_and_read_only(self):
        self.archive_by_hand()
        status, data, _ = self.call("GET", "/api/state")
        self.assertEqual((status, [i["id"] for i in data["items"]], data["archived_count"]), (200, [], 1))
        status, data, _ = self.call("GET", "/api/archived")
        self.assertEqual([(i["id"], i["archived"], i["status"]) for i in data["items"]], [("W1", True, "blocked")])
        self.assertEqual(data["archived_count"], 1)
        status, task, _ = self.call("GET", "/api/task/W1?archived=1")
        self.assertEqual((status, task["archived"], task["id"], task["goal"]), (200, True, "W1", data["items"][0]["goal"]))
        self.assertIn("W1.3", [r.get("id") for r in task["rows"]])
        # An archived task is looked for only when asked, and a task that is neither is not found.
        self.assertEqual(self.call("GET", "/api/task/W1")[0], 404)
        self.assertEqual(self.call("GET", "/api/task/W2?archived=1")[0], 404)
        # Nothing the page posts reaches it.
        self.assertEqual(self.call("POST", "/api/answer", dict(task="W1", ts="2026-09-25T09:05:00Z", body="go"))[0], 404)
        self.assertEqual(self.call("POST", "/api/delete_task", dict(task="W1"))[0], 404)
        self.assertTrue((self.root / ".dfs" / "archive" / "archived" / "items" / "W1.md").is_file())
        self.assertFalse(dfs_tree.exists("W1"))

    def test_a_live_task_is_the_live_one_even_when_archived_ones_are_asked_for(self):
        text = (self.root / ".dfs" / "items" / "W1.md").read_text()
        (self.root / ".dfs" / "items" / "W2.md").write_text(text.replace("W1", "W2"))
        self.archive_by_hand("W1")
        self.assertEqual([i["id"] for i in self.call("GET", "/api/state")[1]["items"]], ["W2"])
        self.assertEqual([i["id"] for i in self.call("GET", "/api/archived")[1]["items"]], ["W1"])
        self.assertIs(self.call("GET", "/api/task/W2?archived=1")[1]["archived"], False)

    def test_a_new_task_is_written_as_run_open_writes_it(self):
        status, data, _ = self.call("POST", "/api/new", dict(name="Cache the lookups", goal="Hits above 90%."))
        self.assertEqual(status, 200)
        new = data["added"]
        self.assertEqual(dfs_tree.by_id(dfs_tree.load(new)), {})      # no first steps: nodes are added after
        self.assertIn(new, [i["id"] for i in self.call("GET", "/api/state")[1]["items"]])
        self.assertEqual(self.call("POST", "/api/new", dict(name=""))[0], 400)
        self.assertEqual(self.call("POST", "/api/new", dict(name="x", id="W1"))[0], 409)     # taken

    def test_a_new_task_can_be_a_draft_the_work_passes_over(self):
        new = self.call("POST", "/api/new", dict(name="Later, maybe", draft=True))[1]["added"]
        plain = self.call("POST", "/api/new", dict(name="Now"))[1]["added"]
        rows = {i["id"]: i for i in self.call("GET", "/api/state")[1]["items"]}
        self.assertEqual((rows[new]["draft"], rows[new]["status"]), (True, "open"))
        self.assertIs(rows[plain]["draft"], False)
        self.assertNotEqual(self.call("GET", "/api/state")[1]["next_item"], new)

    def test_a_new_task_refuses_a_draft_that_is_not_true_or_false(self):
        self.assertEqual(self.call("POST", "/api/new", dict(name="Later", draft="yes"))[0], 400)

    def test_a_task_is_marked_a_draft_and_ready_again(self):
        task = self.call("POST", "/api/new", dict(name="Later, maybe"))[1]["added"]
        self.assertIs(self.call("GET", "/api/task/" + task)[1]["draft"], False)
        status, data, _ = self.call("POST", "/api/draft", dict(task=task, draft=True))
        self.assertEqual((status, data["task"]["draft"]), (200, True))
        rows = {i["id"]: i for i in self.call("GET", "/api/state")[1]["items"]}
        self.assertEqual((rows[task]["draft"], rows[task]["status"]), (True, "open"))
        self.assertNotEqual(self.call("GET", "/api/state")[1]["next_item"], task)
        self.call("POST", "/api/draft", dict(task=task, draft=True))     # already one: nothing more is written
        self.assertEqual([e["kind"] for e in dfs_tree.load(task)["log"] if e["kind"] in ("draft", "ready")], ["draft"])
        self.assertIs(self.call("POST", "/api/draft", dict(task=task, draft=False))[1]["task"]["draft"], False)
        self.assertEqual(self.call("POST", "/api/draft", dict(task=task))[0], 400)
        self.assertEqual(self.call("POST", "/api/draft", dict(task="W99", draft=True))[0], 404)

    def test_a_task_gets_a_ux_review_and_loses_it_again(self):
        task = self.call("POST", "/api/new", dict(name="Screens"))[1]["added"]
        self.assertIs(self.call("GET", "/api/task/" + task)[1]["ux"], False)
        status, data, _ = self.call("POST", "/api/ux", dict(task=task, ux=True))
        self.assertEqual((status, data["task"]["ux"]), (200, True))
        self.call("POST", "/api/ux", dict(task=task, ux=True))           # already on: nothing more is written
        self.assertEqual([e["kind"] for e in dfs_tree.load(task)["log"] if e["kind"] in ("ux", "noux")], ["ux"])
        self.assertIs(self.call("POST", "/api/ux", dict(task=task, ux=False))[1]["task"]["ux"], False)
        self.assertEqual(self.call("POST", "/api/ux", dict(task=task))[0], 400)
        self.assertEqual(self.call("POST", "/api/ux", dict(task="W99", ux=True))[0], 404)

    def test_a_row_says_whether_its_branch_is_unmerged(self):
        # W241: the page shows `unmerged` instead of `done` for a finished task whose branch is held.
        task = self.call("POST", "/api/new", dict(name="Held"))[1]["added"]
        row = lambda: {i["id"]: i for i in self.call("GET", "/api/state")[1]["items"]}[task]
        dfs_web._FULL.update(sig=None)
        self.assertIs(row()["unmerged"], False)
        with mock.patch.object(dfs_tree, "unmerged", lambda t: t["task"] == task):
            dfs_web._FULL.update(sig=None)
            self.assertIs(row()["unmerged"], True)
        dfs_web._FULL.update(sig=None)

    def test_open_pr_is_refused_unless_github_mode_holds_the_task_and_carries_the_link(self):
        task = self.call("POST", "/api/new", dict(name="Later, maybe"))[1]["added"]
        data = self.call("GET", "/api/task/" + task)[1]
        self.assertEqual((data["pr"], data["pr_ready"]), ("", False))
        status, data, _ = self.call("POST", "/api/open_pr", dict(task=task))
        self.assertEqual(status, 409)
        self.assertIn("GitHub mode is off", data["error"])
        dfs_tree.append_log(task, "pr", ["https://github.com/o/r/pull/9"])
        self.assertEqual(self.call("GET", "/api/task/" + task)[1]["pr"], "https://github.com/o/r/pull/9")
        row = {i["id"]: i for i in self.call("GET", "/api/state")[1]["items"]}[task]
        self.assertEqual((row["pr"], row["pr_ready"]), ("https://github.com/o/r/pull/9", False))

    def test_open_pr_runs_github_open_pr_and_answers_with_the_task(self):
        opened, meanwhile = [], []
        real = dfs_web.dfs_github.push_pr

        def fake(t):
            opened.append(t)
            # the push and `gh` run here: no other web write waits behind them
            meanwhile.append((dfs_web.LOCK.locked(), self.call("POST", "/api/new", dict(name="Meanwhile"))[0]))
            return "https://github.com/o/r/pull/9"
        dfs_web.dfs_github.push_pr = fake
        self.addCleanup(setattr, dfs_web.dfs_github, "push_pr", real)
        task = self.call("POST", "/api/new", dict(name="Later, maybe"))[1]["added"]
        status, data, _ = self.call("POST", "/api/open_pr", dict(task=task))
        self.assertEqual((status, opened, data["task"]["id"]), (200, [task], task))
        self.assertEqual(meanwhile, [(False, 200)])
        self.assertEqual(data["task"]["pr"], "https://github.com/o/r/pull/9")

    def test_open_pr_passes_on_who_the_page_says_asked(self):
        asked = []
        real = dfs_web.dfs_github.push_pr
        dfs_web.dfs_github.push_pr = lambda t, *by: asked.append(by) or "https://github.com/o/r/pull/9"
        self.addCleanup(setattr, dfs_web.dfs_github, "push_pr", real)
        task = self.call("POST", "/api/new", dict(name="Later, maybe"))[1]["added"]
        self.call("POST", "/api/open_pr", dict(task=task, requested_by="ana"))
        self.call("POST", "/api/open_pr", dict(task=task))
        self.assertEqual(asked, [("ana",), ()])

    def test_a_delete_and_an_accept_during_an_open_pr_push_wait_for_it_and_nothing_deadlocks(self):
        """Open PR holds the git lock for its push and `gh`; a delete or an accept holds the web LOCK
        and then wants the git lock. Open PR must not take LOCK while it holds the git lock, or both wait
        for good. The real `open_pr` runs here, with its git and `gh` calls stubbed."""
        task = self.call("POST", "/api/new", dict(name="Later, maybe"))[1]["added"]
        other = self.call("POST", "/api/new", dict(name="Delete me"))[1]["added"]
        third = self.call("POST", "/api/new", dict(name="Accept me"))[1]["added"]
        (self.root / ".dfs" / "github").write_text("hub\n")
        wt = self.root / ".dfs" / "worktrees" / other        # a worked task: its delete releases the worktree
        r = subprocess.run("git add -A && git -c user.name=t -c user.email=t@t commit -qm tasks && "
                           "git -c user.name=t -c user.email=t@t worktree add -q %s -b dfs/%s" % (wt, other),
                           shell=True, cwd=self.root, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        inside, go = threading.Event(), threading.Event()

        def gh(*args, cwd=None):
            inside.set()
            go.wait(20)
            return "https://github.com/o/r/pull/9\n"
        ok = subprocess.CompletedProcess([], 0, "", "")
        gh_mod = dfs_web.dfs_github
        patches = [(gh_mod.dfs_tree, "status_of", lambda t: ("done", "")),
                   (gh_mod.dfs_paths, "worktree", lambda t, real=dfs_paths.worktree: self.root if t == task else real(t)),
                   (gh_mod.dfs_branch, "_commit_task_files", lambda *a, **k: None),
                   (gh_mod.dfs_branch, "_rebase", lambda *a, **k: True),
                   (gh_mod.dfs_branch, "_git_net", lambda *a, **k: ok),
                   (gh_mod, "gh", gh)]
        for obj, name, fake in patches:
            self.addCleanup(setattr, obj, name, getattr(obj, name))
            setattr(obj, name, fake)
        done = {}

        def post(key, path, body):
            done[key] = self.call("POST", path, body)[0]
        opening = threading.Thread(target=post, args=("open", "/api/open_pr", dict(task=task)), daemon=True)
        opening.start()
        self.assertTrue(inside.wait(10), "Open PR never reached gh")
        deleting = threading.Thread(target=post, args=("delete", "/api/delete_task", dict(task=other)), daemon=True)
        deleting.start()
        accepting = threading.Thread(target=post, args=("accept", "/api/accept", dict(task=third)), daemon=True)
        accepting.start()                            # an accept also holds LOCK and then wants the git lock
        for _ in range(100):                         # the delete holds LOCK, waiting on the git lock
            if dfs_web.LOCK.locked():
                break
            threading.Event().wait(0.05)
        self.assertTrue(dfs_web.LOCK.locked(), done)
        go.set()
        opening.join(10)
        deleting.join(10)
        accepting.join(10)
        self.assertEqual((opening.is_alive(), deleting.is_alive(), accepting.is_alive()), (False,) * 3, "deadlock")
        self.assertEqual(done, {"open": 200, "delete": 200, "accept": 200})
        self.assertEqual(dfs_tree.pr_url(dfs_tree.load(task)), "https://github.com/o/r/pull/9")

    def test_marking_a_draft_tells_the_work_only_when_it_becomes_one(self):
        told = []
        dfs_web.WORK["worker"] = type("W", (), {"draft_marked": lambda self, t: told.append(t)})()
        self.addCleanup(dfs_web.WORK.update, worker=None)
        task = self.call("POST", "/api/new", dict(name="Later, maybe"))[1]["added"]
        self.call("POST", "/api/draft", dict(task=task, draft=True))
        self.call("POST", "/api/draft", dict(task=task, draft=False))
        self.assertEqual(told, [task])

    def test_an_unknown_task_or_action_is_not_found(self):
        self.assertEqual(self.call("GET", "/api/task/W99")[0], 404)
        self.assertEqual(self.call("POST", "/api/accept", dict(task="W99"))[0], 404)
        self.assertEqual(self.call("POST", "/api/nonsense", dict(task="W1"))[0], 404)

    def test_a_branch_tagged_task_opens_by_its_percent_encoded_id(self):
        """The page asks for `/api/task/` + encodeURIComponent(id), which writes `@` as `%40`:
        the server decodes the one segment, so `W1@serve-real-records` opens as itself."""
        (self.root / ".dfs" / "items" / "W1@serve-real-records.md").write_text(
            TASK.replace("# W1 ·", "# W1@serve-real-records ·").replace("### W1.", "### W1@serve-real-records."))
        dfs_paths._TAG_CACHE.clear()
        status, t, _ = self.call("GET", "/api/task/W1%40serve-real-records")
        self.assertEqual((status, t["id"]), (200, "W1@serve-real-records"))
        self.assertEqual(self.call("GET", "/api/task/W1@serve-real-records")[1]["id"], "W1@serve-real-records")
        for bad in ("/api/task/W1%2Fx", "/api/task/%2e%2e%2fW1", "/api/task/W1%40", "/api/task/W1%zz",
                    "/api/task/", "/api/task/W1/W1.1"):
            self.assertEqual(self.call("GET", bad)[0], 404, bad)
        dfs_web.CHAT["chats"] = None
        status, st, _ = self.call("GET", "/api/chat/W1%40serve-real-records")
        self.assertEqual((status, st["messages"]), (200, []))
        self.put_artefact()
        self.assertEqual(self.call("GET", "/artefacts/0a1b2c%2Ehtml")[0], 200)
        self.assertEqual(self.call("GET", "/artefact-state/0a1b2c%2Ehtml")[0], 200)
        self.assertEqual(self.call("GET", "/artefact-state/%2e%2e%2fsecret.html")[0], 404)

    # ── the work ────────────────────────────────────────────────────────────────
    def test_the_work_starts_with_a_budget_and_says_where_it_stands(self):
        status, snap, _ = self.call("GET", "/api/work")
        self.assertEqual((status, snap["on"], snap["enabled"]), (200, False, True))
        self.assertEqual([c["id"] for c in snap["candidates"]], ["W1", "W2"])
        status, snap, _ = self.call("POST", "/api/work/start", dict(budget=6))
        self.assertEqual((status, snap["on"], snap["budget"]), (200, True, 6))
        self.assertEqual(self.fake.started_chains, [("W1", "6")])

    def test_the_work_starts_with_the_chains_at_once_and_lists_them(self):
        status, snap, _ = self.call("POST", "/api/work/start", dict(budget=6, parallel=2))
        self.assertEqual((status, snap["parallel"]), (200, 2))
        self.assertEqual(self.fake.started_chains, [("W1", "3"), ("W2", "3")])
        self.fake.run_dirs = [test_worker.run("d1", "W1", live=True), test_worker.run("d2", "W2", live=True)]
        snap = self.call("GET", "/api/work")[1]
        self.assertEqual([(c["item"], c["live"]) for c in snap["chains"]], [("W1", True), ("W2", True)])

    def test_the_work_can_be_told_to_stop_at_a_usage_limit_and_says_so(self):
        self.assertFalse(self.call("GET", "/api/work")[1]["stop_on_limit"])
        status, snap, _ = self.call("POST", "/api/work/start", dict(budget=6, stop_on_limit=True))
        self.assertEqual((status, snap["on"], snap["stop_on_limit"]), (200, True, True))
        self.call("POST", "/api/work/stop", {})
        status, snap, _ = self.call("POST", "/api/work/start", dict(budget=6))
        self.assertEqual((status, snap["stop_on_limit"]), (200, False), "the option is one work's")

    def test_a_stop_on_limit_that_is_not_true_or_false_is_refused(self):
        for bad in ("yes", 1, None):
            self.assertEqual(self.call("POST", "/api/work/start", dict(budget=6, stop_on_limit=bad))[0], 409, bad)
        self.assertFalse(self.fake.work_on)

    def test_a_number_of_chains_that_is_not_a_work_is_refused(self):
        for bad in (0, "two", None, -1, 17):
            self.assertEqual(self.call("POST", "/api/work/start", dict(budget=6, parallel=bad))[0], 409, bad)
        self.assertFalse(self.fake.work_on)

    def test_a_budget_that_is_not_a_number_of_sessions_is_refused(self):
        for bad in (0, "many", None, -1):
            self.assertEqual(self.call("POST", "/api/work/start", dict(budget=bad))[0], 409)
        self.assertFalse(self.fake.work_on)

    def test_next_is_chosen_from_the_open_tasks_and_a_task_that_cannot_be_worked_is_refused(self):
        status, snap, _ = self.call("POST", "/api/work/pin", dict(item="W2"))
        self.assertEqual((status, snap["pinned"]), (200, "W2"))
        self.assertEqual(self.call("POST", "/api/work/pin", dict(item="W3"))[0], 409)
        status, snap, _ = self.call("POST", "/api/work/pin", dict(item=None))
        self.assertIsNone(snap["pinned"])

    def test_the_agent_is_chosen_for_the_next_chain(self):
        status, snap, _ = self.call("POST", "/api/work/agent", dict(agent="codex"))
        self.assertEqual((status, snap["agent"]), (200, "codex"))
        self.assertEqual(self.call("POST", "/api/work/agent", dict(agent="bash"))[0], 409)

    def test_the_models_are_chosen_per_role_for_the_next_chain(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"DFS_RUN_DIR": tmp}):
            status, snap, _ = self.call("POST", "/api/work/model", dict(role="plan", model="haiku"))
            self.assertEqual((status, snap["models"]), (200, dict(plan="haiku", implement="", chat="")))
            status, snap, _ = self.call("POST", "/api/work/model", dict(role="plan", model=""))
            self.assertEqual(snap["models"]["plan"], "")
            self.assertEqual(self.call("POST", "/api/work/model", dict(role="review", model="opus"))[0], 409)
            self.assertEqual(self.call("POST", "/api/work/model", dict(role="plan", model="--help"))[0], 409)

    def test_a_task_chooses_its_own_models_and_the_instance_default_stays(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"DFS_RUN_DIR": tmp}):
            self.call("POST", "/api/work/model", dict(role="plan", model="opus"))
            status, snap, _ = self.call("POST", "/api/work/model", dict(role="plan", model="haiku", item="W1"))
            self.assertEqual((status, snap["task_models"], snap["models"]["plan"]),
                             (200, dict(W1=dict(plan="haiku")), "opus"))
            status, snap, _ = self.call("POST", "/api/work/model", dict(role="plan", model="", item="W1"))
            self.assertEqual((status, snap["task_models"]), (200, {}))
            self.assertEqual(self.call("POST", "/api/work/model", dict(role="plan", model="haiku", item="../x"))[0], 409)

    def test_a_kiro_work_answers_409_for_the_claude_name_opus_and_names_kiros_models(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"DFS_RUN_DIR": tmp}), \
                mock.patch.object(dfs_work, "fetch_kiro_models", return_value=[]), \
                mock.patch.dict(dfs_work._kiro_models, {"ids": [], "at": time.time(), "busy": False}):
            self.call("POST", "/api/work/agent", dict(agent="kiro"))
            try:
                status, body, _ = self.call("POST", "/api/work/model", dict(role="implement", model="opus"))
                self.assertEqual(status, 409)
                self.assertIn("claude-opus-5.5", json.dumps(body))
                status, snap, _ = self.call("POST", "/api/work/model", dict(role="implement", model="claude-opus-5.5"))
                self.assertEqual((status, snap["models"]["implement"]), (200, "claude-opus-5.5"))
            finally:
                self.call("POST", "/api/work/agent", dict(agent="claude"))

    def test_the_snapshot_gives_the_defaults_of_the_agent_the_next_chain_uses(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"DFS_RUN_DIR": tmp}):
            self.assertEqual(self.call("GET", "/api/work")[1]["model_defaults"], dict(plan="opus", implement="sonnet", chat=""))
            snap = self.call("POST", "/api/work/agent", dict(agent="codex"))[1]
            self.assertEqual(snap["model_defaults"], dict(plan="", implement="", chat=""))
            self.call("POST", "/api/work/agent", dict(agent="claude"))

    def test_stopping_the_work_ends_its_chain(self):
        self.call("POST", "/api/work/start", dict(budget=6))
        self.fake.run_dirs = [test_worker.run("d1", "W1", live=True, run_no="2")]
        status, snap, _ = self.call("POST", "/api/work/stop", {})
        self.assertEqual((status, snap["on"]), (200, False))
        self.assertEqual(self.fake.lowered, [("d1", 2)])

    def test_a_chain_is_interrupted_by_item_and_one_that_is_not_running_is_refused(self):
        self.assertEqual(self.call("POST", "/api/chain/stop", dict(item="W1"))[0], 409)
        self.assertEqual(self.call("POST", "/api/chain/stop", {})[0], 400)

    def test_with_the_work_off_the_page_can_still_read_and_write_but_not_start_agents(self):
        dfs_web.WORK["enabled"] = False
        status, snap, _ = self.call("GET", "/api/work")
        self.assertEqual((status, snap), (200, dict(enabled=False, live=[], next=None)))
        self.assertEqual(self.call("POST", "/api/work/start", dict(budget=3))[0], 403)
        self.assertEqual(self.fake.started_chains, [])
        self.assertEqual(self.call("GET", "/api/state")[0], 200)
        old, dfs_web.LOGIN = dfs_web.LOGIN, dfs_web.dfs_login.Login(read=lambda: dict(loggedIn=False))
        try:
            for act in ("start", "code", "cancel"):
                self.assertEqual(self.call("POST", "/api/login/" + act, dict(code="x"))[0], 403, act)
            self.assertIsNone(dfs_web.LOGIN.proc, "no sign-in was started")
            status, st, _ = self.call("GET", "/api/login")
            self.assertEqual((status, st["phase"], st["enabled"]), (200, "idle", False), "the account can still be read")
            self.assertEqual(self.call("POST", "/api/login/check", {})[0], 200)
        finally:
            dfs_web.LOGIN = old

    def make_run(self, name, item="W1", console="", **meta):
        d = self.root / ".dfs" / "runs" / name
        d.mkdir(parents=True)
        (d / "meta.json").write_text(json.dumps(dict(
            item=item, agent="claude", mode="work", cap="5", run="2", started="2026-10-09T03:47:39+00:00",
            pid="4000000", finished="2026-10-09T03:54:17+00:00", rc="0", **meta)))
        if console is not None:
            (d / "console.log").write_text(console)
        return d

    def test_a_tasks_runs_are_listed_and_a_runs_log_is_read_by_its_name(self):
        self.make_run("dfs_run_aaa", console="$ run.sh W1 5\n── run 1/5 · work ──\n   exit 0\n")
        self.make_run("dfs_run_bbb", item="W2", console="other task\n")
        self.make_run("dfs_run_ccc", console=None, stop="limit")
        status, task, _ = self.call("GET", "/api/task/W1")
        self.assertEqual(status, 200)
        self.assertEqual(sorted(r["name"] for r in task["runs"]), ["dfs_run_aaa", "dfs_run_ccc"])
        ccc = next(r for r in task["runs"] if r["name"] == "dfs_run_ccc")
        self.assertEqual((ccc["state"], ccc["stop"], ccc["has_log"], ccc["progress"]), ("finished", "limit", False, "run 2/5"))
        self.assertNotIn("dir", ccc, "the page is given a name, not a path")
        status, log, _ = self.call("GET", "/api/run/dfs_run_aaa")
        self.assertEqual(status, 200)
        self.assertIn("── run 1/5 · work ──", log["text"])
        self.assertEqual((log["start"], log["end"]), (0, len(log["text"].encode())))
        self.assertEqual(self.call("GET", "/api/run/dfs_run_ccc")[1]["text"], "")

    def test_a_codex_runs_sessions_are_listed_and_read_condensed_as_the_terminal_draws_them(self):
        d = self.make_run("dfs_run_cdx", console="dfs_run: task W1, cap 5, agent codex\n── run 1/5 · work ──\n")
        meta = json.loads((d / "meta.json").read_text())
        meta["agent"] = "codex"
        (d / "meta.json").write_text(json.dumps(meta))
        stream = [
            {"type": "thread.started", "thread_id": "01a14374-0252-7903-b819-bc05e4439f47"},
            {"type": "turn.started"},
            {"type": "item.completed", "item": {"id": "item_0", "type": "agent_message", "text": "Reading the task file first."}},
            {"type": "item.started", "item": {"id": "item_1", "type": "command_execution",
                                              "command": "/bin/bash -lc \"sed -n '1,40p' .dfs/items/W1.md\"", "status": "in_progress"}},
            {"type": "item.completed", "item": {"id": "item_1", "type": "command_execution",
                                                "command": "/bin/bash -lc \"sed -n '1,40p' .dfs/items/W1.md\"",
                                                "aggregated_output": "# W1 · Something\n", "exit_code": 0, "status": "completed"}},
            {"type": "turn.failed", "error": {"message": "You've hit your usage limit. Try again at 8:51 AM."}},
        ]
        (d / "run-1.json").write_text("".join(json.dumps(e) + "\n" for e in stream))
        (d / "run-2.json").write_text("")        # a session that has written nothing yet is not a tab
        task = self.call("GET", "/api/task/W1")[1]
        self.assertEqual(next(r for r in task["runs"] if r["name"] == "dfs_run_cdx")["sessions"], ["run-1"])
        status, got, _ = self.call("GET", "/api/run/dfs_run_cdx?session=run-1")
        self.assertEqual(status, 200)
        self.assertEqual((got["session"], got["sid"], got["cut"]), ("run-1", "01a14374-0252-7903-b819-bc05e4439f47", 0))
        rows = [tuple(r) for r in got["rows"]]
        self.assertIn(("  Reading the task file first.", "say"), rows)
        self.assertIn(("  → exec  sed -n '1,40p' .dfs/items/W1.md", "run"), rows)
        self.assertEqual(sum(1 for t, _ in rows if "→ exec" in t), 1, "a command started and completed is one command")
        self.assertTrue(any(role == "err" and "usage limit" in t for t, role in rows))
        self.assertIn("── run 1/5 · work ──", self.call("GET", "/api/run/dfs_run_cdx")[1]["text"], "the console is still the default")
        for bad in ("run-2", "run-9", "meta", "..%2Fdfs_run_cdx%2Frun-1", "run-1.json"):
            self.assertEqual(self.call("GET", "/api/run/dfs_run_cdx?session=" + bad)[0], 404, bad)

    def test_a_claude_session_is_read_as_its_result(self):
        d = self.make_run("dfs_run_cld", console="x\n")
        (d / "run-1.json").write_text(json.dumps({"type": "result", "session_id": "abc", "result": "W1.2 confirmed.\nDone.", "is_error": False}))
        got = self.call("GET", "/api/run/dfs_run_cld?session=run-1")[1]
        self.assertEqual((got["sid"], [tuple(r) for r in got["rows"]]), ("abc", [("  W1.2 confirmed.", "say"), ("  Done.", "say")]))

    def test_a_session_is_also_given_as_chat_messages(self):
        d = self.make_run("dfs_run_msg", console="x\n")
        stream = [
            {"type": "thread.started", "thread_id": "t1"},
            {"type": "item.completed", "item": {"id": "a", "type": "agent_message", "text": "Reading the task file.\nThen the code."}},
            {"type": "item.completed", "item": {"id": "b", "type": "command_execution", "command": "ls", "aggregated_output": "x\n", "exit_code": 0, "status": "completed"}},
            {"type": "item.completed", "item": {"id": "c", "type": "command_execution", "command": "false", "aggregated_output": "no\n", "exit_code": 1, "status": "completed"}},
            {"type": "item.completed", "item": {"id": "d", "type": "agent_message", "text": "Done."}},
            {"type": "turn.failed", "error": {"message": "You've hit your usage limit."}},
        ]
        (d / "run-1.json").write_text("".join(json.dumps(e) + "\n" for e in stream))
        got = self.call("GET", "/api/run/dfs_run_msg?session=run-1")[1]
        shown = [(m["role"], m.get("text", "")) for m in got["messages"]]
        self.assertEqual([r for r, _ in shown if r != "note"], ["agent", "tool", "agent", "error"])
        self.assertEqual(shown[1 if got["messages"][0]["role"] == "note" else 0][1], "Reading the task file.\nThen the code.")
        tool = next(m for m in got["messages"] if m["role"] == "tool")
        self.assertEqual(tool["count"], 2, "two commands, one folded message, the failed one's output included")
        self.assertEqual(sum(1 for ln in tool["lines"] if ln.startswith("→")), 2)
        self.assertTrue(any("exit 1" in ln for ln in tool["lines"]))
        self.assertIn("usage limit", got["messages"][-1]["text"])
        self.assertTrue(got["rows"], "the rows are kept for older clients")

    def test_a_multi_line_claude_error_is_one_error_message(self):
        d = self.make_run("dfs_run_err", console="x\n")
        text = "Failed:\n\nreason one\nreason two"
        (d / "run-1.json").write_text(json.dumps({"type": "result", "session_id": "s", "result": text, "is_error": True}))
        got = self.call("GET", "/api/run/dfs_run_err?session=run-1")[1]
        self.assertEqual([(m["role"], m["text"]) for m in got["messages"]], [("error", text)])

    def test_an_agent_message_keeps_its_indentation_and_paragraph_breaks(self):
        answer = "Plan:\n\n- one\n  - nested\n\n```python\ndef f():\n    return 1\n```\n\nDone."
        d = self.make_run("dfs_run_ind", console="x\n")
        (d / "run-1.json").write_text(json.dumps({"type": "item.completed", "item": {"id": "a", "type": "agent_message", "text": answer}}) + "\n"
                                      + json.dumps({"type": "turn.completed", "usage": {}}) + "\n")
        got = self.call("GET", "/api/run/dfs_run_ind?session=run-1")[1]
        self.assertEqual([m["text"] for m in got["messages"] if m["role"] == "agent"], [answer], "codex")
        d = self.make_run("dfs_run_ind2", console="x\n")
        (d / "run-1.json").write_text(json.dumps({"type": "result", "session_id": "s", "result": answer, "is_error": False}))
        got = self.call("GET", "/api/run/dfs_run_ind2?session=run-1")[1]
        self.assertEqual([m["text"] for m in got["messages"] if m["role"] == "agent"], [answer], "claude")
        # kiro and opencode rows carry no prefix and already hold their own line breaks.
        self.assertEqual(dfs_web.session_messages([(answer, "say")])[0]["text"], answer)

    def test_rows_group_into_messages_by_kind(self):
        rows = [("  one", "say"), ("  two", "say"), ("you: please stop", "you"), ("you: and wait", "you"),
                ("  … hmm", "think"), ("  ~ reasoning, 5 chars", "think"), ("  → exec  ls", "run"), ("    ← x", "out"),
                ("  ⨯ broke", "err"), ("  ⨯ again", "err"), ("3 items", "head")]
        got = dfs_web.session_messages(rows)
        self.assertEqual([(m["role"], m.get("text")) for m in got],
                         [("agent", "one\ntwo"), ("you", "please stop"), ("you", "and wait"), ("think", "hmm\nreasoning, 5 chars"),
                          ("tool", None), ("error", "broke"), ("error", "again"), ("note", "3 items")])
        self.assertEqual((got[4]["count"], got[4]["lines"]), (1, ["→ exec  ls", "← x"]))
        self.assertEqual(dfs_web.session_messages([]), [])
        self.assertEqual(dfs_web.session_messages([("3 items", "head"), ("", "dim"), ("  one", "say")]),
                         [dict(role="note", text="3 items"), dict(role="agent", text="one")], "a blank row is no note")

    def test_the_readme_says_where_the_page_shows_a_runs_log(self):
        readme = (HERE.parent / "README.md").read_text()
        self.assertIn("**Runs**", readme)
        self.assertIn("console log", readme)

    def test_a_runs_log_is_refused_for_a_name_that_is_not_a_run_directory(self):
        self.make_run("dfs_run_aaa", console="x\n")
        (self.root / "secret.txt").write_text("no")
        for name in ("nope", "..%2F..%2Fsecret.txt", "..", "dfs_run_aaa%2F..%2F..%2Fitems"):
            self.assertEqual(self.call("GET", "/api/run/" + name)[0], 404, name)

    def test_a_long_log_is_cut_to_its_tail_at_a_line_and_followed_from_its_end(self):
        lines = "".join("line %06d\n" % i for i in range(30000))        # 360 KB
        self.make_run("dfs_run_aaa", console=lines)
        _, log, _ = self.call("GET", "/api/run/dfs_run_aaa")
        self.assertLessEqual(len(log["text"].encode()), dfs_web.RUN_CHUNK)
        self.assertTrue(log["text"].startswith("line "), "the tail begins at a line")
        self.assertTrue(log["text"].endswith("line 029999\n"))
        self.assertEqual(log["end"], len(lines))
        with open(self.root / ".dfs" / "runs" / "dfs_run_aaa" / "console.log", "a") as fh:
            fh.write("more\n")
        _, more, _ = self.call("GET", "/api/run/dfs_run_aaa?from=%d" % log["end"])
        self.assertEqual((more["text"], more["start"]), ("more\n", log["end"]))
        _, again, _ = self.call("GET", "/api/run/dfs_run_aaa?from=%d" % more["end"])
        self.assertEqual(again["text"], "")
        _, reset, _ = self.call("GET", "/api/run/dfs_run_aaa?from=99999999")
        self.assertTrue(reset["text"].endswith("more\n"), "a log shorter than the reader's offset is read afresh")

    def test_a_live_chains_half_written_line_waits_for_the_next_ask(self):
        d = self.make_run("dfs_run_live", console="one\ntw")
        meta = json.loads((d / "meta.json").read_text())
        meta.pop("finished"); meta["pid"] = str(os.getpid())
        (d / "meta.json").write_text(json.dumps(meta))
        import runs as dfs_runs
        orig = dfs_runs.pid_is_chain
        dfs_runs.pid_is_chain = lambda pid: True
        try:
            _, log, _ = self.call("GET", "/api/run/dfs_run_live")
            self.assertEqual((log["state"], log["text"], log["end"]), ("live", "one\n", 4))
        finally:
            dfs_runs.pid_is_chain = orig

    def test_a_message_is_left_in_a_live_claude_chains_inbox_and_listed_on_its_run(self):
        d = self.make_run("dfs_run_msg", console="one\n")
        meta = json.loads((d / "meta.json").read_text())
        meta.pop("finished"); meta["pid"] = str(os.getpid())
        (d / "meta.json").write_text(json.dumps(meta))
        self.make_run("dfs_run_done", console="one\n")
        import runs as dfs_runs
        orig = dfs_runs.pid_is_chain
        dfs_runs.pid_is_chain = lambda pid: True
        self.addCleanup(setattr, dfs_runs, "pid_is_chain", orig)
        status, run, _ = self.call("POST", "/api/run/message", dict(run="dfs_run_msg", message=" look at the README "))
        self.assertEqual(status, 200, run)
        self.assertTrue(run["takes_messages"])
        self.assertEqual([(m["text"], m["state"]) for m in run["messages"]], [("look at the README", "waiting")])
        self.assertEqual([m["text"] for m in dfs_runs.messages(str(d))], ["look at the README"])
        _, log, _ = self.call("GET", "/api/run/dfs_run_msg")
        self.assertEqual(log["messages"][0]["state"], "waiting")
        self.assertEqual(self.call("POST", "/api/run/message", dict(run="dfs_run_done", message="x"))[0], 409)
        self.assertEqual(self.call("POST", "/api/run/message", dict(run="dfs_run_nope", message="x"))[0], 404)
        self.assertEqual(self.call("POST", "/api/run/message", dict(run="dfs_run_msg", message=" "))[0], 400)
        self.assertEqual(self.call("POST", "/api/run/message", dict(run="dfs_run_msg", message="x" * 4001))[0], 400)
        self.assertEqual(self.call("POST", "/api/run/message", dict(run="dfs_run_msg", message="x" * 4000))[0], 200)
        meta["agent"] = "codex"
        (d / "meta.json").write_text(json.dumps(meta))
        self.assertEqual(self.call("POST", "/api/run/message", dict(run="dfs_run_msg", message="for codex"))[0], 200)
        meta["agent"] = "kiro"
        (d / "meta.json").write_text(json.dumps(meta))
        self.assertEqual(self.call("POST", "/api/run/message", dict(run="dfs_run_msg", message="for kiro"))[0], 200)
        meta["agent"] = "other"
        (d / "meta.json").write_text(json.dumps(meta))
        self.assertEqual(self.call("POST", "/api/run/message", dict(run="dfs_run_msg", message="x"))[0], 409)

    def test_the_page_is_served_with_no_login(self):
        status, body, r = self.call("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(("<title>%s</title>" % dfs_web.project_title()).encode(), body)
        self.assertIn("text/html", r.getheader("Content-Type"))


class NoWorkFlag(unittest.TestCase):
    """--no-work turns the work controls off, and --no-walk (its old name) is kept as an alias."""

    def enabled_after(self, flag):
        seen = {}

        def serve(host, port, **kw):
            seen.update(kw)
            raise SystemExit(0)     # stop main() before it prints and waits on a server
        with mock.patch.object(dfs_web, "serve", serve), mock.patch.object(dfs_web, "_the_worker"), \
                mock.patch.object(dfs_paths, "has_roadmap", return_value=True):
            with self.assertRaises(SystemExit):
                dfs_web.main(([flag] if flag else []) + ["--host", "127.0.0.1"])
        return seen["work_enabled"]

    def test_the_work_is_on_unless_a_flag_turns_it_off(self):
        self.assertTrue(self.enabled_after(None))
        self.assertFalse(self.enabled_after("--no-work"))

    def test_the_old_flag_name_still_turns_it_off(self):
        self.assertFalse(self.enabled_after("--no-walk"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
