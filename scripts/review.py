#!/usr/bin/env python3
"""The review backend: where a finished item's proposal is opened and read.

dfs core does everything that is the same for every host (commit, rebase, push, landing a merged
proposal, the closed and reopened raises, turning comments into nodes). What differs is two calls,
and a backend is what answers them:

    open(branch, base, title, body, requested_by=None, cwd=None) -> the proposal's url
    read(url) -> {"state": "OPEN" | "MERGED" | "CLOSED",
                  "head": <sha of the proposal's head, "" when unknown>,
                  "comments": [{"kind", "id", "who", "text", "where", "link"}, ...]}   # oldest first

`backend()` is the one in force. The built-in one is GitHub's (`github.GithubBackend`, which wraps
`gh`); it registers itself here when `github.py` is imported. Any other is a command (`DFS_REVIEW`,
`CommandBackend`): it is run with `open` or `read` as its one argument, the call's arguments as JSON
on stdin, and prints the result as JSON on stdout (`{"url": ...}` for `open`, the shape above for
`read`). dfs never learns what the command talks to.
"""
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths as dfs_paths  # noqa: E402

STATES = ("OPEN", "MERGED", "CLOSED")


class ReviewError(Exception):
    """A backend call failed: its message says why, for the author to read."""


class Backend:
    name = ""

    def open(self, branch, base, title, body, requested_by=None, cwd=None):
        raise NotImplementedError

    def read(self, url):
        raise NotImplementedError


# A backend call that has not answered in this many seconds is a stalled network: it runs under the
# chains' lock, and the work's poll thread would otherwise wait on it for good.
REVIEW_TIMEOUT = 180

COMMENT_KEYS = ("kind", "id", "who", "text", "where", "link")


class CommandBackend(Backend):
    """A backend that is a command speaking JSON (see the module's doc)."""

    def __init__(self, command, name=None):
        self.argv = shlex.split(command)
        if not self.argv:
            raise ReviewError("the review command is empty")
        self.name = name or Path(self.argv[0]).name

    def call(self, op, args, cwd=None):
        """Run the command for `op` and return its JSON answer; ReviewError when it cannot run, does
        not answer within `REVIEW_TIMEOUT` seconds, fails, or prints something that is not JSON."""
        who = "%s %s" % (self.name, op)
        try:
            r = subprocess.run(self.argv + [op], input=json.dumps(args), cwd=cwd, capture_output=True,
                               text=True, timeout=REVIEW_TIMEOUT)
        except subprocess.TimeoutExpired:
            raise ReviewError("%s did not answer within %s seconds" % (who, REVIEW_TIMEOUT))
        except OSError as e:
            raise ReviewError("%s could not run (%s)" % (who, e))
        if r.returncode != 0:
            raise ReviewError("%s failed: %s" % (who, " ".join((r.stderr or r.stdout).split())[:400]))
        try:
            return json.loads(r.stdout)
        except ValueError:
            raise ReviewError("%s printed no JSON: %s" % (who, " ".join(r.stdout.split())[:200]))

    def open(self, branch, base, title, body, requested_by=None, cwd=None):
        args = {"branch": branch, "base": base, "title": title, "body": body}
        if requested_by:
            args["requested_by"] = requested_by
        out = self.call("open", args, cwd)
        url = out.get("url") if isinstance(out, dict) else None
        if not isinstance(url, str) or not url.strip():
            raise ReviewError("%s open printed no url" % self.name)
        return url.strip()

    def read(self, url):
        out = self.call("read", {"url": url})
        if not isinstance(out, dict) or out.get("state") not in STATES:
            raise ReviewError("%s read: state is not one of %s" % (self.name, ", ".join(STATES)))
        comments = out.get("comments", [])
        if not isinstance(comments, list):
            raise ReviewError("%s read: comments is not a list" % self.name)
        for c in comments:
            missing = [k for k in COMMENT_KEYS if not isinstance(c, dict) or k not in c]
            if missing:
                raise ReviewError("%s read: a comment lacks %s" % (self.name, ", ".join(missing)))
        return {"state": out["state"], "head": out.get("head") or "", "comments": comments}


BACKENDS = {}


def register(backend):
    BACKENDS[backend.name] = backend
    return backend


def backend():
    """The review backend in force: the command `DFS_REVIEW` names, else the one `.dfs/review`
    names (`paths.read_review`), else GitHub's."""
    command = os.environ.get("DFS_REVIEW")
    if command:
        return CommandBackend(command)
    setting = dfs_paths.read_review()
    if setting and setting["backend"] != "github":
        return CommandBackend(setting["backend"], setting["name"] or None)
    if "github" not in BACKENDS:
        import github  # noqa: F401  (registers the built-in GitHub backend)
    return BACKENDS["github"]
