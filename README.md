# roadmap-dfs

todo list for agents:
- Blockers are raised for your review
- Assumptions are declared
- Agent sessions are short and non-interactive, for token and cache efficiency

## Usage

```sh
nix run github:rskew/roadmap-dfs#init                    # setup repo
nix run github:rskew/roadmap-dfs                         # the tui
nix run github:rskew/roadmap-dfs#sandbox exec dfs-tui    # the tui in a sandbox
```

## UI/UX review

Every final review's brief has a UI/UX step. The reviewer applies it when the work changed what a person sees or does in any UI of the system: the web pages, the terminal screen, and the MCP tools and their output. Where it did, the reviewer opens the screenshots the nodes name, runs the flow, and adds an open node for each finding that shows the Goal is not met. Where it changed none of them, the reviewer says so in a line and moves on.

The author can require the step in full for one task: the task page's "Require UI/UX review" button, or `X` in the terminal, writes a `ux` entry to the task's log (again, a `noux` entry puts it back to the reviewer's call). The step then says the author asked for it, so the reviewer does not skip it for a small change.

## Runs on the web page

**Runs**: a task's page lists the chains that worked it. A run opens as its console log (the runner's own lines, followed live) with a tab for each session it captured. A session tab reads as a chat: what the agent said and what you sent it are messages, a thought is a muted note, and each run of commands is one closed "Ran N commands" fold that opens to show them. The terminal screen's log pane still draws a session as lines.

## Review backends

A finished task can be held for a proposal on a review host instead of merged locally. dfs does the
same everywhere (commit, rebase, `git push --force-with-lease`, landing a merged proposal, the raise
for a closed one, turning comments into nodes). Only two calls differ, and a backend answers them:

- `open(branch, base, title, body, requested_by)` returns the proposal's url.
- `read(url)` returns `{state: OPEN|MERGED|CLOSED, head, comments: [{kind, id, who, text, where, link}]}`.

GitHub is built in and uses `gh`. `.dfs/github`, which holds the remote to push to, works as it
always has. Any other host is a command that dfs runs with `open` or `read` as its argument: the
arguments come in as JSON on stdin, and the result goes out as JSON on stdout (`{"url": ...}` for
`open`). A failed, hung or mis-shaped answer is an error that names the command. Set the command in
`DFS_REVIEW`, or write `.dfs/review`, one `key: value` per line, which wins over `.dfs/github`:

```
backend: gardenos-review --hub https://hub.example
name: gardenos
remote: hub
token: $GARDENOS_TOKEN
push: external
```

- `backend`: `github`, or the command. `name`: what marks on nodes are called (the command's first word if absent). `remote`: the git remote to push to. `token`: a file's path, or `$NAME` for an environment variable. `push`: `external` says another process pushes the held branch to its proposal, so dfs does not push the fixes a finish leaves there (it still pushes once, to open the proposal); left out, dfs pushes.
- dfs never reads the token. It passes its location to the backend (`DFS_REVIEW_TOKEN_FILE` or `DFS_REVIEW_TOKEN_ENV`) and gives git a credential helper (`scripts/review_credential.py`) that prints it, so the one token serves the backend and `git push`. The user name git sends is `DFS_REVIEW_USER`, else `token`.
- A node made from a comment ends with `(<name> <kind> <id>)`; old `(github <kind> <id>)` marks are still read, so old comments do not come back.
- A comment a command returns has a `kind` of one word (letters, digits, `_`), an `id` that is not empty and has no space or `)`, and `who`, `text`, `where` and `link` as strings; otherwise the read is an error that names the comment. A comment with no text is dropped. A command backend cannot be named `github`: that name is the built-in one's, and its ids would clash.
- `requested_by` is who asked for the proposal, as the caller claims it: the web page's `requested_by`, or `DFS_REQUESTED_BY` (an agent session's id). GitHub ignores it. dfs does not check it.
- Turning GitHub mode off with `.dfs/github` does not remove `.dfs/review`; delete that file as well.
