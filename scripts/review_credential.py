#!/usr/bin/env python3
"""A git credential helper that answers with the review token: `git push` and `git fetch` to the
review remote use the same token the backend does (README, "Review backends").

Git runs it as `review_credential.py get` (and `store` or `erase`, which it ignores) with
`DFS_REVIEW_TOKEN_FILE` (a file holding the token) or `DFS_REVIEW_TOKEN_ENV` (the name of an
environment variable holding it) set by `review.py`. This is the one place that reads the token,
and it runs inside git: dfs itself only ever passes the location on. The user name is
`DFS_REVIEW_USER`, else `token`.
"""
import os
import sys


def token():
    path, env = os.environ.get("DFS_REVIEW_TOKEN_FILE"), os.environ.get("DFS_REVIEW_TOKEN_ENV")
    if path:
        try:
            with open(path) as f:
                return f.read().strip()
        except OSError:
            return ""
    return (os.environ.get(env) or "").strip() if env else ""


def main(argv):
    if argv[1:2] != ["get"]:
        return 0
    t = token()
    if not t:
        print("review_credential: no token at DFS_REVIEW_TOKEN_FILE or DFS_REVIEW_TOKEN_ENV", file=sys.stderr)
        return 1
    print("username=%s\npassword=%s" % (os.environ.get("DFS_REVIEW_USER") or "token", t))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
