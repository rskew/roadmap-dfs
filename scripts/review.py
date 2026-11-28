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
import re
import shlex
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths as dfs_paths  # noqa: E402

STATES = ("OPEN", "MERGED", "CLOSED")


def token_env():
    """What tells a child process where the review token lives, from `.dfs/review`'s `token`:
    `DFS_REVIEW_TOKEN_ENV` naming an environment variable (`$NAME`, which the child already
    inherits), or `DFS_REVIEW_TOKEN_FILE` with the file's path. {} when no token is set. dfs only
    passes the location on: it never reads the token, so it cannot print or log it."""
    token = dfs_paths.read_review().get("token", "")
    if token.startswith("$"):
        return {"DFS_REVIEW_TOKEN_ENV": token[1:]}
    if token:
        path = Path(token).expanduser()
        return {"DFS_REVIEW_TOKEN_FILE": str(path if path.is_absolute() else dfs_paths.work_root() / path)}
    return {}


def git_credential_args():
    """`git` options that make it push and fetch with the review token: a helper that prints it
    (`review_credential.py`). [] when no token is set, so the author's own credentials apply."""
    if not token_env():
        return []
    helper = "!%s %s" % (shlex.quote(sys.executable), shlex.quote(str(Path(__file__).with_name("review_credential.py"))))
    return ["-c", "credential.helper=", "-c", "credential.helper=" + helper]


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
        try:
            self.argv = shlex.split(command)
        except ValueError as e:   # an unbalanced quote
            raise ReviewError("the review command %r cannot be read: %s" % (command, e))
        if not self.argv:
            raise ReviewError("the review command is empty")
        # The name ends up in a node's mark, `(<name> <kind> <id>)`, so it has no spaces or brackets.
        self.name = re.sub(r"[^\w-]+", "-", name or Path(self.argv[0]).name).strip("-") or "review"
        if self.name == "github":   # GitHub's own marks (and old trees') carry that name: ids would clash
            raise ReviewError("a command backend cannot be named github (that is the built-in one's name "
                              "in node marks): give it another `name:` in .dfs/review")

    def call(self, op, args, cwd=None):
        """Run the command for `op` and return its JSON answer; ReviewError when it cannot run, does
        not answer within `REVIEW_TIMEOUT` seconds, fails, or prints something that is not JSON."""
        who = "%s %s" % (self.name, op)
        try:
            r = subprocess.run(self.argv + [op], input=json.dumps(args), cwd=cwd, capture_output=True,
                               text=True, timeout=REVIEW_TIMEOUT, env=dict(os.environ, **token_env()))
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
        kept = []
        for c in comments:
            missing = [k for k in COMMENT_KEYS if not isinstance(c, dict) or k not in c]
            if missing:
                raise ReviewError("%s read: a comment lacks %s" % (self.name, ", ".join(missing)))
            kind, cid = c["kind"], c["id"]
            if isinstance(cid, int) and not isinstance(cid, bool):
                cid = str(cid)
            # The comment's node ends with `(<backend> <kind> <id>)`, and `mark_re` must match that
            # mark, or `watch` would never know the comment and add its node again on every poll.
            if not isinstance(kind, str) or not re.fullmatch(r"\w+", kind):
                raise ReviewError("%s read: a comment's kind %r is not a single word of letters, digits "
                                  "or _ (comment id %r)" % (self.name, kind, c["id"]))
            if not isinstance(cid, str) or not re.fullmatch(r"[^\s)]+", cid):
                raise ReviewError("%s read: a %s comment's id %r is empty or holds a space or a )"
                                  % (self.name, kind, c["id"]))
            bad = [k for k in ("who", "text", "where", "link") if not isinstance(c[k], str)]
            if bad:
                raise ReviewError("%s read: %s comment %s has %s that %s not a string"
                                  % (self.name, kind, cid, ", ".join(bad), "is" if len(bad) == 1 else "are"))
            if c["text"].strip():   # a comment with no text is dropped, as the GitHub backend does
                kept.append(dict(c, id=cid))
        return {"state": out["state"], "head": out.get("head") or "", "comments": kept}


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


def mark_names():
    """The backend names a node's mark may carry: `github` always (marks already in trees), and the
    backend in force."""
    try:
        return {"github", backend().name}
    except ReviewError:
        return {"github"}


def mark_re():
    """What ends the Approach of a node made from a comment: `(<backend> <kind> <id>)`. Only a
    backend's own name is matched, so an ordinary parenthesis of three words is not taken for one."""
    return re.compile(r"\((?:%s) \w+ [^\s)]+\)$" % "|".join(sorted(map(re.escape, mark_names()))))
