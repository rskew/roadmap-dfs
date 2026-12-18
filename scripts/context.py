#!/usr/bin/env python3
"""What this session has spent so far, read from its own transcript.

The budget is CONTEXT, not turns. A turn's weight varies about 3x — the 2026-09-06
overrun grew 532 tokens/turn against a 1,707 median, so its 136 turns cost about what
42 average ones would — and context is the quantity every turn is charged 0.1x on. A
turn count cannot see that difference; this can.

CLAUDE_CODE_SESSION_ID, CODEX_SESSION_ID and KIRO_SESSION_ID name their provider's
transcript, so a session can read its own state in one command rather than estimating it. Estimating
is what went wrong:
sessions reported "38 of 50" and "~36" while the transcript held 77 and 97 LINES, and
both numbers were wrong in different directions until the line/response distinction
was found.

  python3 <scripts>/context.py   exit 0 under the checkpoint, 1 over
  python3 <scripts>/context.py --measure <transcript> claude|codex|kiro|opencode
  python3 <scripts>/context.py --flat-to
  python3 <scripts>/context.py --chain-ceiling
"""
import glob
import json
import os
import re
import sys

# ⚠️ 140,000, not the corpus's 125,000, because a ROADMAP session has a different
# shape: a lower floor (46,718, being non-interactive) but a large MANDATORY
# orientation read, so its first work edit lands at a median 82,642. With that as F
# and the measured G = 984/turn, N = √(20·W·F/G) is 58 turns and the implied budget
# is 139,683 — which is where seven consecutive sessions had already been stopping
# and closing `overrun`. Provisional: it is set around a floor the AGENTS.md trim is
# meant to cut, and must be re-derived when that lands. §0.5b carries the argument.
# ⚠️ `metrics.py` reports a LOWER optimum (27 responses) from the same data and
# is not in conflict: it charges the mandatory roadmap read to G, this charges it to F.
# A restart really does re-read all of it, so F is its home. See the epic's finding.
CHECKPOINT = 140_000
FLAT_TO = 195_000      # within 10% of optimal from ~90k to here
BITES = 315_000        # where the curve stops being flat and starts costing

# ⚠️ THE CHAIN'S HARD STOP IS A DIFFERENT NUMBER FROM THE ADVICE, DELIBERATELY, AND
# WAS THE SAME ONE UNTIL 2026-09-17. `MAX_CONTEXT` read `FLAT_TO`, on the argument
# that "the number a session is told it has left and the number that ends the chain
# are one value" — which conflates two questions. `FLAT_TO` is a MEASURED fact about
# the cost curve and is what a session is asked to weigh when deciding whether to
# close; this is the point at which an UNATTENDED chain stops spending and fetches a
# person, and the only thing it has to be is far enough out that a session which
# overran its own checkpoint by a normal margin is not treated as machinery that has
# broken. A session at 224,700 — the 2026-09-16 W18 run — closed itself `overrun`
# with its work done, and stopping the whole work on it cost more than the context
# did. Raising `FLAT_TO` instead would have been the lie the REGIONS comment below
# is about: it would tell a session at 380,000 it was inside the flat region.
CHAIN_CEILING = 400_000

# A region's upper bound and what to SAY inside it are ONE entry, so a region cannot
# be described without a bound to reach it. ⚠️ They came apart once: FLAT_TO appeared
# in the middle sentence and in no comparison, so every peak from the checkpoint to
# BITES was told it was "still inside the flat region to 195,000" — which told a
# session measured at 217,867 it was inside a region it had left 22,867 tokens
# earlier. A false reassurance in the one number a session checks itself against is
# worse than no number, and this epic has already had one instrument be wrong by 1.7x.
REGIONS = [
    (CHECKPOINT,
     "{to_check:,} to the {CHECKPOINT:,} checkpoint."),
    (FLAT_TO,
     "{over:,} over the {CHECKPOINT:,} checkpoint, still inside the flat region to "
     "{FLAT_TO:,}. Decide: wrap up now (commit a finished node, or write the open "
     "node's evidence so far), or carry on and say why in the node."),
    (BITES,
     "{past_flat:,} PAST {FLAT_TO:,}, the end of the measured region within 10% of "
     "optimum — {over:,} over the checkpoint, and short of {BITES:,} where the curve "
     "bites. Wrapping up is the default here; carrying on wants a reason in the node."),
    (None,
     "{past_bites:,} past {BITES:,}, where the curve stops being flat and starts "
     "costing, and {over:,} over the {CHECKPOINT:,} checkpoint. Wrap up, or say in the "
     "node what the extra bought."),
]


def verdict_for(peak):
    """Which measured region `peak` is in, said in that region's own words."""
    fields = dict(CHECKPOINT=CHECKPOINT, FLAT_TO=FLAT_TO, BITES=BITES,
                  peak=peak, to_check=CHECKPOINT - peak, over=peak - CHECKPOINT,
                  past_flat=peak - FLAT_TO, past_bites=peak - BITES)
    for bound, text in REGIONS:
        if bound is None or peak < bound:
            return text.format(**fields)


# What counts as a WRITE, and the one place it is defined. `metrics.py` owns
# the cost model and defined this first; `runs.py` asks the same question to
# find out what a cut-off session left behind, and a second regex agreeing with this
# one today is the duplicate nobody deletes.
WRITE = re.compile(r'(^|[;&|]\s*)(cat|tee)\s*>|>>|\bsed -i\b|python3 - <<|\bgit (commit|add|apply)\b|>\s*\S', re.I)
EDIT_TOOLS = ("Edit", "Write", "NotebookEdit")


# How a path is recovered from a shell command. Not exhaustive and not meant to be:
# a command whose target cannot be read is still COUNTED as a write, so the answer
# degrades to "it wrote something" rather than to "it wrote nothing".
REDIRECT = re.compile(r"(?:^|[;&|]\s*)(?:cat|tee)\s*>>?\s*['\"]?([^\s'\";|&<>]+)")
SED_INPLACE = re.compile(r"\bsed -i\b[^;|&]*?\s(['\"]?)([^\s'\";|&<>]+)\1\s*(?:$|[;|&])")
# These sessions edit through `python3 - <<PY` heredocs, so the path is a literal in
# the script rather than a shell word.
PY_PATH = re.compile(r"(?:open\(|^\s*p\s*=\s*|\bp\s*=\s*)['\"]([^'\"]+\.[A-Za-z0-9_]{1,6})['\"]")
FD_REDIRECT = re.compile(r"\d>|&>")


def _paths_in(cmd):
    """Best-effort write targets named by one shell command."""
    found = []
    for m in REDIRECT.finditer(cmd):
        found.append(m.group(1))
    for m in SED_INPLACE.finditer(cmd):
        found.append(m.group(2))
    if "<<" in cmd:
        for m in PY_PATH.finditer(cmd):
            found.append(m.group(1))
    return [f for f in found if f not in ("/dev/null", "/dev/stderr", "/dev/stdout")]


def _codex_writes(rec):
    """(write calls, paths) named by one codex rollout record.

    ⚠️ A CODEX SESSION'S WRITES ARE NOT SHELL COMMANDS, and reading them as if they
    were answered zero for every codex run in this tree until 2026-09-21: the reader
    asked for `payload["command"]`, a key no rollout here carries at all. What a
    rollout does carry is `item_completed` items — a `FileChange` naming every path
    the patch tool changed, and a `CommandExecution` whose `command` is the argv list.
    So the patch tool is read from the CHANGE it made rather than from the call it
    was made by, which is also the only shape that cannot count a patch that failed
    to match as a write. Entry 685 is the false "nothing written" this produced,
    about a 161-response session that had rewritten four files.
    """
    payload = rec.get("payload") or {}
    if not isinstance(payload, dict):
        return 0, []
    item = payload.get("item") if isinstance(payload.get("item"), dict) else {}
    kind = item.get("type") or item.get("item_type")
    if kind == "FileChange":
        # ⚠️ Two shapes for one fact: the rollout keys `changes` BY PATH, while the
        # `--json` stream a runner reads writes a list of `{path, kind}`. Both are
        # read, because a reader that knew only the one it was written against
        # reports zero paths for the other and zero paths reads as nothing written.
        changes = item.get("changes") or []
        if isinstance(changes, dict):
            return 1, [k for k in changes if k]
        return 1, [c.get("path") for c in changes
                   if isinstance(c, dict) and c.get("path")]
    raw = item.get("command") if kind == "CommandExecution" else payload.get("command")
    cmd = " ".join(raw) if isinstance(raw, list) else str(raw or "")
    if cmd and WRITE.search(cmd) and not FD_REDIRECT.search(cmd):
        return 1, _paths_in(cmd)
    return 0, []


# ── kiro ──────────────────────────────────────────────────────────────────────────
#
# ⚠️ A KIRO SESSION'S TRANSCRIPT IS THE RUN LOG ITSELF. kiro-cli keeps its sessions in
# a sqlite database, not in a file per session, so there is nothing to glob for the
# way there is for claude and codex. What a chain DOES have is the stream it captured:
# `kiro-cli chat --output-format stream-json` writes the run's ACP events as JSON
# Lines, one self-describing event per line, and among them every session update
# (`agent_message_chunk`, `tool_call`, `usage_update`, ...). So the run log under
# `.dfs/runs/` is read as the transcript, and a session started outside a chain has
# none — which `main` says rather than measuring the wrong thing.
#
# ⚠️ THE ENVELOPE AROUND THE UPDATES IS NOT PINNED HERE. No captured run exists yet
# to write it against, so the readers below look for ACP's own field names
# (`sessionId`, `sessionUpdate`) at any depth of a record rather than at one path.
# When a real log is to hand, check `peak_and_turns` against it before trusting the
# turn count: it is the number of `usage_update` events, on the assumption that kiro
# sends one per model response.

def _work(obj, depth=0):
    """Every dict inside one decoded record, the record first."""
    if depth > 6:
        return
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from _work(v, depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            yield from _work(v, depth + 1)


def acp_updates(rec):
    """The ACP session updates one kiro stream record carries."""
    return [d for d in _work(rec) if isinstance(d.get("sessionUpdate"), str)]


def kiro_session_id(records):
    """The session a kiro stream belongs to, or "": the first `sessionId` in it."""
    for rec in records:
        for d in _work(rec):
            sid = d.get("sessionId")
            if isinstance(sid, str) and sid:
                return sid
    return ""


# ⚠ THIS KIRO SENDS NO `usage_update`. Read from a real run (KAS 0.66.34, 2026-10-28):
# its stream carries `session_info_update` records whose `_meta.kiro.contextUsage`
# holds `usagePercentage`, the share of the model's window in use, and the first of
# them also a `breakdown` of tokens and percent per part (`tools`, `yourPrompts`...).
# Read only for `usage_update`, every such session measured 0 and the runner wrote
# `peak 0` into the Log for all of them — a figure that looked measured and was not,
# and that kept the §1 L1 checkpoint from ever firing. The window is not in the
# stream, so it is the one the breakdown implies (tokens / percent), snapped to the
# nearest size a model has: percent is rounded to 0.1, so one entry is good to about
# 15%, and the sizes are five times apart.
WINDOWS = (128_000, 200_000, 1_000_000, 2_000_000)


def kiro_context_usage(rec):
    """[(usagePercentage, window estimates)] for the `contextUsage` blocks in one record."""
    out = []
    for d in _work(rec):
        cu = d.get("contextUsage")
        if not isinstance(cu, dict) or not isinstance(cu.get("usagePercentage"), (int, float)):
            continue
        sizes = []
        for part in (d.get("breakdown") or {}).values():
            tok, pct = (part.get("tokens"), part.get("percent")) if isinstance(part, dict) else (0, 0)
            if isinstance(tok, (int, float)) and isinstance(pct, (int, float)) and tok > 0 and pct >= 0.3:
                sizes.append(tok * 100 / pct)
        out.append((float(cu["usagePercentage"]), sizes))
    return out


def snap_window(estimates):
    """The model window nearest (in ratio) to the LARGEST of `estimates`, or None.

    ⚠ Not the median. In 3 of 54 real runs a later breakdown carried a `kiroResponses`
    part whose tokens / percent was ~410k beside the ~985k every `tools` entry gave, the
    median of the three was ~410k, and the snap chose 200k: a 7.6% reading became 15k
    tokens instead of 76k. A window too small under-reports the peak, which is the
    unsafe side for a ceiling, so the largest estimate decides."""
    if not estimates:
        return None
    est = max(estimates)
    return min(WINDOWS, key=lambda w: max(w / est, est / w))


def _kiro_log(session_id, root=None):
    """The newest chain run log under `.dfs/runs/` that names `session_id`, or None.

    Opencode's is found the same way: see the section below."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import paths as dfs_paths
    logs = [f for d in dfs_paths.run_dirs() for f in glob.glob(os.path.join(str(d), "*", "run-*.json"))]
    logs.sort(key=lambda f: os.path.getmtime(f) if os.path.exists(f) else 0, reverse=True)
    needle = session_id.encode()
    for log in logs:
        try:
            with open(log, "rb") as fh:
                # The id is in the stream's first events; 256k is a bound, not a guess.
                if needle in fh.read(256 * 1024):
                    return log
        except OSError:
            continue
    return None


def _kiro_files_written(path):
    """(paths, write calls) from a kiro stream's tool calls.

    ACP gives every tool call a `kind`; an edit, delete or move is a write and names
    its paths in `locations`, and an `execute` is a shell command judged by WRITE like
    any other. `tool_call` and its `tool_call_update`s share a `toolCallId`, so each
    call is counted once, from whatever fields its records carried between them.
    """
    calls = {}
    with open(path, errors="replace") as fh:
        for line in fh:
            try:
                rec = json.loads(line)
            except Exception:
                continue
            for u in acp_updates(rec):
                if u["sessionUpdate"] not in ("tool_call", "tool_call_update"):
                    continue
                tid = u.get("toolCallId") or "anon-%d" % len(calls)
                merged = calls.setdefault(tid, {})
                for k, v in u.items():
                    if v not in (None, "", [], {}):
                        merged[k] = v
    seen, paths, n = set(), [], 0
    def note(val):
        if val and val not in seen:
            seen.add(val); paths.append(val)
    for c in calls.values():
        if c.get("status") == "failed":
            continue
        kind = c.get("kind")
        raw = c.get("rawInput") if isinstance(c.get("rawInput"), dict) else {}
        if kind in ("edit", "delete", "move"):
            n += 1
            for loc in c.get("locations") or []:
                if isinstance(loc, dict):
                    note(loc.get("path"))
            note(raw.get("path") or raw.get("file_path"))
        elif kind == "execute":
            cmd = raw.get("command") or raw.get("cmd") or ""
            cmd = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
            hits = _paths_in(cmd)
            if hits or (WRITE.search(cmd) and not FD_REDIRECT.search(cmd)):
                n += 1
                for f in hits:
                    note(f)
    return paths, n


# ── opencode ──────────────────────────────────────────────────────────────────────
#
# ⚠️ AS KIRO'S, AN OPENCODE SESSION'S TRANSCRIPT IS THE RUN LOG. Its sessions live in
# a sqlite database (`opencode.db`, under its data directory), and what a chain
# captured is `opencode run --format json`: one JSON object per line, each with a
# `type` (`step_start`, `text`, `tool_use`, `step_finish`, `error`) and the
# `sessionID` at the top. Captured against opencode 1.18.34 (2.1.1 prints the same
# shapes, but often ends without a `step_finish`); the shapes read here are those:
#
#   tool_use     part.tool (`bash`, `edit`, `write`, ...), part.state.{status,input,output},
#                emitted once, when the call has finished (`completed` or `error`)
#   step_finish  part.tokens {input, output, reasoning, cache: {read, write}}, one per
#                model response, with `reason` `tool-calls` or `stop`
#   error        error.{name, data: {message, statusCode, ...}}, after which it exits 1
#
# Opencode exports no session id to the tools it runs, so a session cannot read its
# own budget from the environment as the other three do (`session_from_env`); a chain
# measures it from here.

OPENCODE_WRITE_TOOLS = ("edit", "write", "multiedit", "patch", "apply_patch")


def opencode_session_id(records):
    """The session an opencode stream belongs to, or "": the first `sessionID` in it."""
    for rec in records:
        if isinstance(rec, dict):
            sid = rec.get("sessionID")
            if isinstance(sid, str) and sid:
                return sid
    return ""


def _opencode_tools(rec):
    """The finished tool call one stream record carries, as its `part`, or None."""
    if not isinstance(rec, dict) or rec.get("type") != "tool_use":
        return None
    part = rec.get("part")
    return part if isinstance(part, dict) else None


def _opencode_files_written(path):
    """(paths, write calls) from an opencode stream's tool calls.

    A call that errored wrote nothing. The file tools name their target in
    `filePath`; `apply_patch` carries a patch whose paths are not read here, so it is
    counted and the count is the answer, as `files_written` says. `bash` is judged by
    WRITE like any other shell command.
    """
    seen, paths, n = set(), [], 0
    def note(val):
        if val and val not in seen:
            seen.add(val); paths.append(val)
    with open(path, errors="replace") as fh:
        for line in fh:
            try:
                rec = json.loads(line)
            except Exception:
                continue
            part = _opencode_tools(rec)
            if not part:
                continue
            state = part.get("state") if isinstance(part.get("state"), dict) else {}
            if state.get("status") == "error":
                continue
            inp = state.get("input") if isinstance(state.get("input"), dict) else {}
            tool = part.get("tool")
            if tool in OPENCODE_WRITE_TOOLS:
                n += 1
                note(inp.get("filePath") or inp.get("file_path") or inp.get("path"))
            elif tool == "bash":
                cmd = str(inp.get("command") or "")
                hits = _paths_in(cmd)
                if hits or (WRITE.search(cmd) and not FD_REDIRECT.search(cmd)):
                    n += 1
                    for f in hits:
                        note(f)
    return paths, n


def _opencode_peak(rec):
    """The context one `step_finish` record reports, or None when it is not one.

    `input` is only the part that was not served from the cache, so the window the
    response read is `input + cache.read + cache.write` — which is what the record's
    own `total` is, less the output.
    """
    if not isinstance(rec, dict) or rec.get("type") != "step_finish":
        return None
    part = rec.get("part")
    tokens = part.get("tokens") if isinstance(part, dict) else None
    if not isinstance(tokens, dict):
        return None
    cache = tokens.get("cache") if isinstance(tokens.get("cache"), dict) else {}
    return sum(v for v in (tokens.get("input"), cache.get("read"), cache.get("write"))
               if isinstance(v, int))


def transcript_path(session_id, agent="claude", root=None):
    """Where a session's transcript is. GLOBBED first, derived only as a fallback.

    ⚠️ The project directory is named for the directory a session STARTED in, which a
    session that cd'd is no longer in — so deriving the name from the repo root
    answers wrongly for exactly the sessions most likely to be interesting. This
    file's own `main` globbed for that reason while `tui.py` derived, which
    is two answers to one question; the glob is the correct one and is now the only
    one. The derived path is still returned when nothing matches, because a caller
    waiting on a session that has not written its transcript yet needs a name to
    show rather than a None.
    """
    if not session_id:
        return None
    if agent in ("kiro", "opencode"):
        return _kiro_log(session_id, root)
    if agent == "codex":
        home = os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex")
        found = glob.glob(os.path.join(home, "sessions", "**",
                                       "rollout-*-%s.jsonl" % session_id),
                          recursive=True)
        return found[0] if found else None
    found = glob.glob(os.path.expanduser("~/.claude/projects/*/%s.jsonl" % session_id))
    if found:
        return found[0]
    proj = re.sub(r"[^A-Za-z0-9]", "-", str(root or os.getcwd()))
    return os.path.join(os.path.expanduser("~/.claude/projects"), proj,
                        session_id + ".jsonl")


def files_written(path, provider="claude"):
    """What a session's OWN transcript says it wrote: (paths, number of write calls).

    ⚠️ THE TRANSCRIPT, NOT THE TREE, and that is the whole point. A working tree
    holding several sessions' uncommitted work cannot answer "did THIS session leave
    anything": `git status --porcelain` lists a file that was already modified
    identically before and after, so a session that edited four already-dirty files
    is indistinguishable from one that did nothing. That is not hypothetical — it is
    how entry 73 came to record a session as having "left the working tree unchanged"
    when it had made four edits in its last hundred seconds.

    ⚠️ Read across EVERY line sharing a message id. One response is written as one
    line per content block, so a scan that tests only the first line misses the
    tool_use and reports a session as having written nothing — the same trap the
    turn-count instrument fell into and was wrong by 2x for.

    ⚠️ The COUNT is the load-bearing half, not the paths. A redirection target is
    recovered by pattern and a heredoc's may not be recoverable at all, so the paths
    are evidence and the count is the answer: a session with write calls and no
    readable paths still did not do nothing.
    """
    if provider == "kiro":
        return _kiro_files_written(path)
    if provider == "opencode":
        return _opencode_files_written(path)
    seen, paths, calls = set(), [], 0
    def note(val):
        if val and val not in seen:
            seen.add(val); paths.append(val)
    with open(path, errors="replace") as fh:
        for line in fh:
            try:
                rec = json.loads(line)
            except Exception:
                continue
            if provider == "codex":
                made, found = _codex_writes(rec)
                calls += made
                for f in found:
                    note(f)
                continue
            msg = rec.get("message") or {}
            for b in (msg.get("content") or []):
                if not isinstance(b, dict) or b.get("type") != "tool_use":
                    continue
                inp = b.get("input") or {}
                if b.get("name") in EDIT_TOOLS:
                    calls += 1
                    note(inp.get("file_path"))
                elif b.get("name") == "Bash":
                    cmd = inp.get("command") or ""
                    hits = _paths_in(cmd)
                    # A bare `2>/dev/null` is not a write. Require either a
                    # recovered target or a write form that is not just a redirect.
                    if hits or (WRITE.search(cmd) and not FD_REDIRECT.search(cmd)):
                        calls += 1
                        for f in hits:
                            note(f)
    return paths, calls


def peak_and_turns(path, provider):
    """Peak context and response count for a Claude or Codex rollout, or a Kiro or Opencode stream."""
    best, seen = 0, set()
    percents, windows, best_pct = set(), [], 0.0
    with open(path, errors="replace") as fh:
        for line in fh:
            try:
                rec = json.loads(line)
            except Exception:
                continue
            if provider == "opencode":
                used = _opencode_peak(rec)
                if used is not None:
                    seen.add(len(seen))
                    best = max(best, used)
                continue
            if provider == "kiro":
                # ACP's `usage_update` says how much of the context window is in
                # use (`used`, out of `size`), which is the quantity the budget is
                # written in — not a sum over requests.
                for u in acp_updates(rec):
                    if u["sessionUpdate"] == "usage_update" and isinstance(u.get("used"), int):
                        seen.add(len(seen))
                        best = max(best, u["used"])
                for pct, sizes in kiro_context_usage(rec):
                    percents.add(pct)
                    windows.extend(sizes)
                    best_pct = max(best_pct, pct)
                continue
            if provider == "codex":
                if rec.get("type") != "event_msg":
                    continue
                payload = rec.get("payload") or {}
                if payload.get("type") != "token_count":
                    continue
                usage = ((payload.get("info") or {}).get("last_token_usage") or {})
                if usage:
                    seen.add(rec.get("ordinal", len(seen)))
                    best = max(best, usage.get("input_tokens", 0) or 0)
                continue
            if rec.get("type") != "assistant":
                continue
            msg = rec.get("message") or {}
            usage = msg.get("usage") or {}
            if not usage or msg.get("id") in seen:
                continue
            seen.add(msg.get("id"))
            # `input_tokens` is left out deliberately and not by oversight: measured
            # over 12,026 responses it totals 23,892 tokens, at most 2 per response.
            best = max(best, (usage.get("cache_read_input_tokens") or 0)
                             + (usage.get("cache_creation_input_tokens") or 0))
    if provider == "kiro" and not seen and percents:
        window = snap_window(windows)
        if window:
            return round(best_pct * window / 100), len(percents)
    return best, len(seen)


# A kiro model's context window in tokens, from `kiro-cli chat --v3 --list-models --format json` (kiro-cli 3.10.2).
# A kiro session's `messages.jsonl` gives a percent of the model's window and not the window, and the models differ
# by five times (the 4.5 models and minimax are about 200k, the 4.6 and later claude models 1M), so the reading is
# turned into tokens through this table by the model named in the session's `session.json`. A model not listed has
# no window, and its reading stays a percent.
KIRO_WINDOWS = {
    "auto": 1_000_000, "claude-opus-5.5": 1_000_000, "claude-sonnet-5.5": 1_000_000, "claude-haiku-5.5": 1_000_000,
    "claude-opus-5": 1_000_000, "claude-sonnet-5": 1_000_000, "claude-opus-4.8": 1_000_000, "claude-opus-4.7": 1_000_000,
    "claude-opus-4.6": 1_000_000, "claude-sonnet-4.6": 1_000_000,
    "gpt-5.6-sol": 986_000, "gpt-5.6-terra": 986_000, "gpt-5.6-luna": 986_000,
    "claude-opus-4.5": 200_000, "claude-sonnet-4.5": 200_000, "claude-haiku-4.5": 200_000,
    "minimax-m2.5": 196_000, "minimax-m2.1": 196_000, "qwen3-coder-next": 256_000,
}

WARN_PERCENT = 70       # the warning for a reading that gives a percent and no token count, which is a kiro session of a model not in `KIRO_WINDOWS`: its window is not known, so this is a guess at "well on the way to full", not `CHECKPOINT`


def short_tokens(n):
    """A token count as a person reads it: 420, 84k, 1.2M."""
    if n < 1000:
        return str(n)
    if n < 1_000_000:
        return "%dk" % round(n / 1000)
    return "%sM" % ("%.1f" % (n / 1_000_000)).rstrip("0").rstrip(".")


def describe_context(ctx):
    """The words and the warning for a `latest_context` reading: `(text, warn)`, or None for no reading.

    `text` is "context 84k of 200k (42%)", with what the agent did not say left out ("context 84k", "context 2.3%").
    `warn` is true at the checkpoint (`CHECKPOINT` tokens), or at `WARN_PERCENT` where only a percent is known. The
    number is always in the text: a warning changes how it is drawn, never whether."""
    if not ctx:
        return None
    tokens, window, percent = ctx.get("tokens"), ctx.get("window"), ctx.get("percent")
    pct = None if percent is None else ("%d%%" % round(percent) if percent >= 10 else "%.1f%%" % percent)
    if tokens is None:
        text, warn = "context %s" % pct, percent >= WARN_PERCENT
    else:
        text = "context %s" % short_tokens(tokens)
        if window:
            text += " of %s" % short_tokens(window)
        if pct:
            text += " (%s)" % pct
        warn = tokens >= CHECKPOINT
    return text, warn


def latest_context(records, provider):
    """How full a session's context is NOW, from its transcript records (oldest first), or None.

    Not `peak_and_turns`: that is the largest the context ever was, which a compaction does not lower,
    and a chat wants the size after it. Returns `{percent, tokens, window}`; a part the agent does not
    say is None, and an agent that says nothing gives None, never 0.
      claude: the last assistant record's cache read + cache creation tokens, as `peak_and_turns` counts
        them (a `<synthetic>` record, such as the usage-limit notice, or a zero count is skipped); a `compact_boundary` record (a compaction just ran) gives `postTokens` until the next reply
        is counted. Its transcript names no window, so there is no percent.
      codex: the last `token_count` event's `last_token_usage.input_tokens`, over `model_context_window`.
      kiro (a v3 session's `messages.jsonl`): the last `session_metadata` record with key `contextUsage`,
        which holds `usagePercentage` only.
    opencode keeps its sessions in a store, not in records: it is read by the caller, not here."""
    tokens = window = percent = None
    for rec in records:
        if not isinstance(rec, dict):
            continue
        if provider == "claude":
            msg = rec.get("message") or {}
            usage = msg.get("usage") if rec.get("type") == "assistant" else None
            if isinstance(usage, dict) and usage:
                used = (usage.get("cache_read_input_tokens") or 0) + (usage.get("cache_creation_input_tokens") or 0)
                # A usage-limit notice is an assistant record claude writes itself (model "<synthetic>") with an
                # all-zero usage: no request was made, so it is no reading and the last real one stands.
                if msg.get("model") != "<synthetic>" and used > 0:
                    tokens = used
            elif rec.get("type") == "system" and rec.get("subtype") == "compact_boundary":
                meta = rec.get("compactMetadata") if isinstance(rec.get("compactMetadata"), dict) else rec
                if isinstance(meta.get("postTokens"), int):
                    tokens = meta["postTokens"]
        elif provider == "codex":
            payload = rec.get("payload") or {}
            if rec.get("type") == "event_msg" and payload.get("type") == "token_count":
                info = payload.get("info") or {}
                used = (info.get("last_token_usage") or {}).get("input_tokens")
                if isinstance(used, int) and used > 0:     # a zero is no request, as for claude
                    tokens = used
                    window = info.get("model_context_window") if isinstance(info.get("model_context_window"), int) else window
        elif provider == "kiro":
            body = rec.get("payload") or {}
            value = body.get("value") if body.get("type") == "session_metadata" and body.get("key") == "contextUsage" else None
            if isinstance(value, dict) and isinstance(value.get("usagePercentage"), (int, float)):
                percent = float(value["usagePercentage"])
    if percent is None and tokens is not None and window:
        percent = tokens * 100 / window
    if percent is None and tokens is None:
        return None
    return dict(percent=None if percent is None else round(percent, 1), tokens=tokens, window=window)


def unmeasured_turns(path, provider):
    """Responses in a stream that carries no context reading, counted without one.

    ⚠ The runner's fallback ceiling (`MAX_TURNS`, in run.sh) is for exactly these
    streams, and it reads `$turns` beside `peak -1`. A turn count of -1 there made
    `-1 -gt 100` false, so a session with no reading had no ceiling at all. A kiro
    response is not marked in its stream, so its tool calls (each its own request to
    the model) stand for it; opencode writes a `step_finish` per response, tokens or
    not; claude's assistant message ids are counted as `peak_and_turns` dedupes them.
    Codex has no response marker without its token count, so it counts none."""
    seen = set()
    with open(path, errors="replace") as fh:
        for line in fh:
            try:
                rec = json.loads(line)
            except Exception:
                continue
            if provider == "kiro":
                for u in acp_updates(rec):
                    if u["sessionUpdate"] == "tool_call":
                        seen.add(u.get("toolCallId") or len(seen))
            elif provider == "opencode":
                if isinstance(rec, dict) and rec.get("type") == "step_finish":
                    seen.add(len(seen))
            elif provider == "claude" and rec.get("type") == "assistant":
                msg = rec.get("message") or {}
                seen.add(msg.get("id") or len(seen))
    return len(seen)


def _is_verdict_call(text):
    """Whether a tool call is the session logging its own verdict (`tree.py log ...`):
    that is how a critic ENDS, so it cannot be what shows it looked."""
    return "tree.py" in text and re.search(r"\blog\b", text) is not None


# The claude tools that LOOK: read, search, run, or hand a question to another agent. Found
# by running a real critic (a subagent) and reading its transcript: the harness adds a
# `SubagentHandback` call to the end of a subagent's, `TodoWrite` and the plan tools are
# bookkeeping, and `Edit`/`Write` change things rather than look at them; none of those is
# a check. An `mcp__` tool is a look at something outside.
LOOKING = {"Bash", "Read", "Grep", "Glob", "LS", "NotebookRead", "WebFetch", "WebSearch",
           "Agent", "Task"}


def _looks(name):
    return name in LOOKING or str(name).startswith("mcp__")


def tool_uses(path, provider="claude"):
    """How many tool calls a session made to LOOK at things: reads, searches and
    commands, not counting the one that logs its verdict. -1 when the transcript is
    unreadable, which callers must treat as unknown rather than as zero.

    ⚠️ This is the question "did the critic check anything", asked of the record rather
    than of the critic: an `ok` that comes from a session that never opened a file or
    ran a command is a reading of the briefing, and the briefing is what the critic is
    meant to be checking AGAINST. A tool call is counted once however many JSONL lines
    carry its message (claude writes one line per content block)."""
    try:
        fh = open(path, errors="replace")
    except OSError:
        return -1
    seen, calls = set(), 0
    with fh:
        for line in fh:
            try:
                rec = json.loads(line)
            except Exception:
                continue
            if provider == "opencode":
                part = _opencode_tools(rec)
                if part is not None and not _is_verdict_call(json.dumps(part)):
                    calls += 1
                continue
            if provider == "kiro":
                for u in acp_updates(rec):
                    if u.get("sessionUpdate") == "tool_call" and not _is_verdict_call(json.dumps(u)):
                        key = u.get("toolCallId") or len(seen)
                        if key not in seen:
                            seen.add(key)
                            calls += 1
                continue
            if provider == "codex":
                payload = rec.get("payload") or {}
                item = payload.get("item") if isinstance(payload.get("item"), dict) else {}
                if (item.get("type") or item.get("item_type")) in ("CommandExecution", "FileChange") \
                        and not _is_verdict_call(json.dumps(item)):
                    calls += 1
                continue
            for b in ((rec.get("message") or {}).get("content") or []):
                if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("id") not in seen:
                    seen.add(b.get("id"))
                    if not _looks(b.get("name")):
                        continue
                    if b.get("name") == "Bash" and _is_verdict_call(json.dumps(b.get("input") or {})):
                        continue
                    calls += 1
    return calls


def session_from_env():
    """(provider, session id) of the session this process runs inside, or (None, "")."""
    for provider, names in (("claude", ("CLAUDE_CODE_SESSION_ID",)),
                            ("codex", ("CODEX_SESSION_ID", "CODEX_THREAD_ID")),
                            ("kiro", ("KIRO_SESSION_ID",))):
        for name in names:
            if os.environ.get(name):
                return provider, os.environ[name]
    return None, ""


def main(argv):
    # The runner measures a session it LAUNCHED, so it cannot read an env var for it,
    # and the TUI measures a run dir's transcript. Both go through this file rather
    # than carrying their own copy: a loop, a screen and a session that disagreed
    # about the budget is the failure this roadmap keeps writing down. -1 is the
    # "unavailable" the runner's ceilings already branch on.
    if argv[:1] == ["--measure"]:
        try:
            peak, turns = peak_and_turns(argv[1], argv[2])
        except (FileNotFoundError, IsADirectoryError):
            peak, turns = -1, -1
        # ⚠ No reading is not a reading of 0: a transcript with no usage in it was
        # logged `peak 0` for a whole day, and 0 looked measured. -1 is "unavailable".
        # The turns stay a count: run.sh's fallback ceiling reads them beside peak -1,
        # and a -1 there can never exceed it.
        if peak == 0 and turns == 0:
            peak = -1
            try:
                turns = unmeasured_turns(argv[1], argv[2])
            except OSError:
                turns = -1
        print(peak, turns)
        return 0
    if argv[:1] == ["--tool-uses"]:
        print(tool_uses(argv[1], argv[2]))
        return 0
    if argv[:1] == ["--flat-to"]:
        print(FLAT_TO)
        return 0
    if argv[:1] == ["--chain-ceiling"]:
        print(CHAIN_CEILING)
        return 0

    provider, sid = session_from_env()
    if not sid:
        print("dfs_context: no Claude, Codex or Kiro session id is set — run this inside a session")
        return 2
    found = transcript_path(sid, provider)
    if not found or not os.path.exists(found):
        print(f"dfs_context: no transcript for {sid}")
        return 2

    peak, turns = peak_and_turns(found, provider)
    print(f"turns {turns} · context {peak:,} · {verdict_for(peak)}")
    return 1 if peak >= CHECKPOINT else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
