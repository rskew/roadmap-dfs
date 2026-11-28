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
`gh`); it registers itself here when `github.py` is imported.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

STATES = ("OPEN", "MERGED", "CLOSED")


class ReviewError(Exception):
    """A backend call failed: its message says why, for the author to read."""


class Backend:
    name = ""

    def open(self, branch, base, title, body, requested_by=None, cwd=None):
        raise NotImplementedError

    def read(self, url):
        raise NotImplementedError


BACKENDS = {}


def register(backend):
    BACKENDS[backend.name] = backend
    return backend


def backend():
    """The review backend in force."""
    if "github" not in BACKENDS:
        import github  # noqa: F401  (registers the built-in GitHub backend)
    return BACKENDS["github"]
