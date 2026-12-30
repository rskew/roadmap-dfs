#!/usr/bin/env python3
"""chat.py and `run.sh --chat-turn`: a basic chat about a task or the project, with full
permissions. The agent is a stub that records how it was called and answers in claude's JSON.

Run:  python3 roadmap-dfs/scripts/test_chat.py

The stub agents are shell scripts written under TMPDIR and run from there: with /tmp mounted noexec they cannot
run ("cannot run ... (set CLAUDE_CMD)") and about 65 tests fail. Point TMPDIR at a mount that allows execution.
"""
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
FIXTURES = HERE / "fixtures" / "kiro"          # output a real kiro-cli 2.27.1 wrote
sys.path.insert(0, str(HERE))
import paths as dfs_paths   # noqa: E402
import chat as dfs_chat     # noqa: E402
import inbox as dfs_inbox     # noqa: E402
import runs as dfs_runs     # noqa: E402

STUB = r"""#!/usr/bin/env bash
# a claude that records its arguments, keeps a transcript as claude does, and answers in -p JSON
echo "$@" >> "$CHAT_STUB_LOG"
[ -z "${CHAT_INBOX+x}" ] || echo "CHAT_INBOX=$CHAT_INBOX" >> "$CHAT_STUB_LOG.env"
[ -n "${CHAT_STUB_SLEEP:-}" ] && { echo started >> "$CHAT_STUB_LOG"; sleep "$CHAT_STUB_SLEEP"; }
[ -n "${CHAT_STUB_FAIL:-}" ] && { echo "boom: not logged in" >&2; exit 1; }
[ -n "${CHAT_STUB_LIMIT:-}" ] && { echo "{\"type\":\"result\",\"is_error\":true,\"api_error_status\":429,\"result\":\"$CHAT_STUB_LIMIT\",\"session_id\":\"s\"}"; exit 1; }
sid=""; prev=""; prompt=""
for a in "$@"; do
  case "$prev" in --session-id|--resume) sid="$a" ;; -p) prompt="$a" ;; esac
  prev="$a"
done
dir="$HOME/.claude/projects/p"; mkdir -p "$dir"
python3 - "$dir/$sid.jsonl" "$prompt" "${CHAT_STUB_SAY:-Fine.}" <<'PY'
import json, sys, uuid
path, prompt, say = sys.argv[1:4]
with open(path, "a") as f:
    if prompt == "/compact":     # as claude 2.1.285 does: no message, a boundary record with the size after
        f.write(json.dumps({"type": "system", "subtype": "compact_boundary", "compactMetadata": {"trigger": "manual", "preTokens": 150000, "postTokens": 1740}}) + "\n")
        sys.exit(0)
    f.write(json.dumps({"type": "user", "message": {"role": "user", "content": prompt}}) + "\n")
    mid = "msg_" + uuid.uuid4().hex[:8]
    f.write(json.dumps({"type": "assistant", "message": {"id": mid, "role": "assistant", "content": [{"type": "thinking", "thinking": ""}]}}) + "\n")
    f.write(json.dumps({"type": "assistant", "message": {"id": mid, "role": "assistant", "content": [{"type": "text", "text": "I read it. " + say}]}}) + "\n")
    f.write(json.dumps({"type": "assistant", "message": {"id": mid, "role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "Read", "input": {}}]}}) + "\n")
PY
printf '{"type":"result","is_error":false,"result":"I read it. %s","session_id":"%s"}\n' "${CHAT_STUB_SAY:-Fine.}" "$sid"
"""

CODEX_STUB = r"""#!/usr/bin/env bash
# a codex that records its arguments and what it was told, keeps a rollout as codex does, and
# prints `exec --json` events. `resume <id>` alone is the interactive chat: it only records itself.
# a page turn gets the inbox hooks as `-c` flags before `exec`: they are noted in "$CHAT_STUB_LOG.hooks" and dropped, as codex takes them
hooks=""; while [ "${1:-}" = -c ] || [ "${1:-}" = --dangerously-bypass-hook-trust ]; do
  if [ "$1" = -c ]; then hooks="$hooks $2"; shift; fi; shift
done
[ -z "$hooks" ] || echo "$hooks" >> "$CHAT_STUB_LOG.hooks"
echo "$@" >> "$CHAT_STUB_LOG"
[ -n "${CHAT_STUB_FAIL:-}" ] && { echo '{"type":"error","message":"not logged in"}'; echo '{"type":"turn.failed","error":{"message":"not logged in"}}'; exit 1; }
[ "$1" = exec ] || exit 0
[ -n "${CHAT_STUB_SLEEP:-}" ] && { echo started >> "$CHAT_STUB_LOG"; sleep "$CHAT_STUB_SLEEP"; }
shift; [ "$1" = resume ] && shift
sid=""; for a in "$@"; do case "$a" in -*) ;; *) sid="$a" ;; esac; done
[ "$sid" = - ] && sid=""
prompt="$(cat)"; echo "stdin: $prompt" >> "$CHAT_STUB_LOG"
[ -n "$sid" ] || sid="01a14447-0000-7000-8000-$(python3 -c 'import uuid; print(uuid.uuid4().hex[:12])')"
python3 - "$sid" "$prompt" "${CHAT_STUB_SAY:-Fine.}" <<'PY'
import json, os, sys
sid, prompt, say = sys.argv[1:4]
d = os.path.join(os.environ["HOME"], ".codex", "sessions", "2026", "10", "16"); os.makedirs(d, exist_ok=True)
def item(kind, text, i):
    block = {"type": "text", "text": text, "text_elements": []} if kind == "UserMessage" else {"type": "Text", "text": text}
    return {"type": "event_msg", "payload": {"type": "item_completed", "item": {"type": kind, "id": i, "content": [block]}}}
with open(os.path.join(d, "rollout-2026-10-16T10-30-15-%s.jsonl" % sid), "a") as f:
    f.write(json.dumps(item("UserMessage", prompt, "u")) + "\n" + json.dumps(item("AgentMessage", "I read it. " + say, "a")) + "\n")
print(json.dumps({"type": "thread.started", "thread_id": sid}))
print(json.dumps({"type": "turn.started"}))
print(json.dumps({"type": "item.completed", "item": {"id": "item_0", "type": "agent_message", "text": "Reading."}}))
print(json.dumps({"type": "item.completed", "item": {"id": "item_1", "type": "agent_message", "text": "I read it. " + say}}))
print(json.dumps({"type": "turn.completed", "usage": {}}))
PY
"""

OPENCODE_STUB = r"""#!/usr/bin/env bash
# an opencode that records its arguments and what it was told, keeps its sessions in a sqlite store
# as opencode does, and prints `run --format json` events, in the shapes a real opencode 2.1.1 wrote. Without `run` it is the interactive chat.
echo "$@" >> "$CHAT_STUB_LOG"
[ -z "${DFS_INBOX:-}" ] || echo "$DFS_INBOX" >> "$CHAT_STUB_LOG.inbox"      # a page turn names its inbox to the plugin
[ "$1" = run ] || exit 0
[ -n "${CHAT_STUB_SLEEP:-}" ] && { echo started >> "$CHAT_STUB_LOG"; sleep "$CHAT_STUB_SLEEP"; }
[ -n "${CHAT_STUB_FAIL:-}" ] && { echo '{"type":"error","sessionID":"ses_x","error":{"name":"APIError","data":{"message":"not logged in","statusCode":401}}}'; exit 1; }
[ -n "${CHAT_STUB_LIMIT:-}" ] && { echo "{\"type\":\"error\",\"sessionID\":\"ses_x\",\"error\":{\"name\":\"APIError\",\"data\":{\"message\":\"$CHAT_STUB_LIMIT\",\"statusCode\":429}}}"; exit 1; }
shift
[ -n "${CHAT_STUB_NOT_READY_ONCE:-}" ] && [ ! -e "$CHAT_STUB_NOT_READY_ONCE" ] && { touch "$CHAT_STUB_NOT_READY_ONCE"; echo "Error: Standalone server exited before reporting readiness" >&2; exit 1; }
[ -n "${CHAT_STUB_CRASH_ONCE:-}" ] && [ ! -e "$CHAT_STUB_CRASH_ONCE" ] && { touch "$CHAT_STUB_CRASH_ONCE"; echo '{"type":"error","sessionID":"ses_x","error":{"name":"UnknownError","data":{"message":"Transport: Unable to connect. Is the computer able to access the url?"}}}'; exit 1; }
sid=""; while [ $# -gt 0 ]; do [ "$1" = --session ] && { sid="$2"; shift; }; shift; done
prompt="$(cat)"; echo "stdin: $prompt" >> "$CHAT_STUB_LOG"
[ -n "$sid" ] || sid="ses_$(python3 -c 'import uuid; print(uuid.uuid4().hex[:20])')"
python3 - "$sid" "$prompt" "${CHAT_STUB_SAY:-Fine.}" <<'PY'
import json, os, sqlite3, sys, time
sid, prompt, say = sys.argv[1:4]
d = os.path.join(os.environ["HOME"], ".local", "share", "opencode"); os.makedirs(d, exist_ok=True)
heal = os.environ.get("CHAT_STUB_CRASH_AFTER_ANSWER")
if os.environ.get("CHAT_STUB_HEAL") and heal and not os.path.exists(heal) and os.path.exists(os.path.join(d, "opencode.db")):
    os.remove(os.path.join(d, "opencode.db"))       # the lock or the damage that made the store unreadable is gone
db = sqlite3.connect(os.path.join(d, "opencode.db"))
db.execute("create table if not exists session_v2 (id text primary key, time_updated integer not null)")
db.execute("create table if not exists session_message (id text primary key, session_id text not null, type text not null, seq integer not null, time_created integer not null, time_updated integer not null, data text not null)")
n = db.execute("select count(*) from session_message").fetchone()[0]
now = int(time.time() * 1000)
db.execute("insert or replace into session_v2 values (?, ?)", (sid, now))
def message(kind, data):
    global n
    n += 1
    db.execute("insert into session_message values (?, ?, ?, ?, ?, ?, ?)", ("msg_%04d" % n, sid, kind, n, now + n, now + n, json.dumps(data)))
message("user", {"time": {"created": now}, "text": prompt, "files": []})
message("assistant", {"agent": "build", "content": [{"type": "reasoning", "text": "thinking"}, {"type": "tool", "name": "read"}, {"type": "text", "text": "Reading."},
                      {"type": "text", "text": "I read it. " + say}], "finish": "stop"})
message("idle", {"outcome": "succeeded"})
db.commit()
def ev(kind, **part):
    print(json.dumps({"type": kind, "sessionID": sid, "part": part}))
flag = os.environ.get("CHAT_STUB_CRASH_AFTER_ANSWER")
if flag and not os.path.exists(flag):       # the server crashed after the exchange was stored, before its events reached the client
    open(flag, "w").close()
    print(json.dumps({"type": "error", "sessionID": sid, "error": {"name": "UnknownError", "data": {"message": "Transport: The socket connection was closed unexpectedly"}}}, separators=(",", ":")))     # as opencode prints it
    sys.exit(1)
ev("step_start", type="step-start")
ev("tool_use", type="tool", tool="read")
ev("step_finish", type="step-finish", reason="tool-calls")
ev("step_start", type="step-start")
ev("text", type="text", text="I read it. " + say)
ev("step_finish", type="step-finish", reason="stop")
PY
"""


KIRO_STUB = r"""#!/usr/bin/env bash
# a kiro-cli that records its arguments, keeps a session under ~/.kiro/sessions and prints
# `--output-format stream-json` events, all in the shapes a real kiro-cli 2.27.1 wrote
# (fixtures/kiro; test_kiro_chat, test_agent_start and test_agent_interrupt run the real one, and
# test_kiro's stream is a stand-in too). Without `--output-format` it is the
# interactive chat.
echo "$@" >> "$CHAT_STUB_LOG"
[ -z "${CHAT_INBOX+x}" ] || echo "CHAT_INBOX=$CHAT_INBOX" >> "$CHAT_STUB_LOG.env"
case "$*" in *--output-format*) ;; *) exit 0 ;; esac
[ -n "${CHAT_STUB_SLEEP:-}" ] && { echo started >> "$CHAT_STUB_LOG"; sleep "$CHAT_STUB_SLEEP"; }
if [ -n "${CHAT_STUB_LIMIT:-}" ]; then
  echo "{\"type\":\"runError\",\"data\":{\"sessionId\":null,\"stage\":\"run\",\"message\":\"$CHAT_STUB_LIMIT\"}}"
  exit 0
fi
if [ -n "${CHAT_STUB_FAIL:-}" ]; then
  echo '{"type":"runError","data":{"sessionId":null,"stage":"auth","message":"Not logged in. Set the KIRO_API_KEY environment variable or run `kiro-cli login` first."}}'
  exit 0
fi
sid=""; prompt=""; prev=""; rest=0
for a in "$@"; do
  if [ "$rest" = 1 ]; then prompt="$a"; continue; fi
  [ "$a" = -- ] && { rest=1; continue; }
  [ "$prev" = --resume-id ] && sid="$a"
  [ "$prev" = --model ] && echo "model: $a" >> "$CHAT_STUB_LOG"
  prev="$a"
done
echo "prompt: $prompt" >> "$CHAT_STUB_LOG"
[ -n "$sid" ] || sid="sess_$(python3 -c 'import uuid; print(uuid.uuid4())')"
if [ -n "${CHAT_STUB_NO_MODEL:-}" ]; then
  # kiro names its session and keeps the message in it, then cannot reach its model
  # (fixtures/kiro/model-unavailable.stream.jsonl)
  d="$HOME/.kiro/sessions/bucket-1/$sid"; mkdir -p "$d"
  echo '{"schemaVersion": "1.0.0", "id": "'"$sid"'"}' > "$d/session.json"
  python3 -c 'import json, sys; print(json.dumps({"id": "u1", "timestamp": "2026-10-16T15:04:17.292Z", "payload": {"type": "user", "content": sys.argv[1], "documents": [], "images": []}}))' "$prompt" >> "$d/messages.jsonl"
  echo '{"type":"runStarted","data":{"payloadSchema":"acp","acpProtocolVersion":1,"engine":"v3"}}'
  echo '{"type":"runError","data":{"sessionId":"'"$sid"'","stage":"prompt","message":"Kiro could not load the available models. Please try again. (code -32000): {\"errorType\":\"ModelRegistryUnavailableError\",\"retryErrorType\":\"SERVER_ERROR\"}"}}'
  exit 0
fi
python3 - "$sid" "$prompt" "${CHAT_STUB_SAY:-Fine.}" <<'PY'
import json, os, sys, uuid
sid, prompt, say = sys.argv[1:4]
d = os.path.join(os.environ["HOME"], ".kiro", "sessions", "bucket-1", sid); os.makedirs(d, exist_ok=True)
with open(os.path.join(d, "session.json"), "w") as f:
    f.write(json.dumps({"schemaVersion": "1.0.0", "id": sid}))
run = str(uuid.uuid4())
def line(id, **payload):
    return json.dumps({"id": id, "timestamp": "2026-10-16T15:04:17.292Z", "payload": payload})
with open(os.path.join(d, "messages.jsonl"), "a") as f:
    f.write(line(str(uuid.uuid4()), type="user", content=prompt, documents=[], images=[]) + "\n")
    f.write(line(run + "-turn-start", type="turn_start", executionId=run) + "\n")
    f.write(line(str(uuid.uuid4()) + "-say", type="assistant", content="Let me look. ", operationType="Say", executionId=run) + "\n")
    f.write(line("tu1-call", type="tool_call", toolCallId="tu1", toolName="list_directory", args={}, status="approved") + "\n")
    f.write(line("tu1-result", type="tool_result", toolCallId="tu1", content="[DIR] .dfs", success=True) + "\n")
    f.write(line(str(uuid.uuid4()) + "-say", type="assistant", content="I read it. " + say, operationType="Say", executionId=run) + "\n")
    f.write(line(run + "-turn-end", type="turn_end", stopReason="end_turn", executionId=run) + "\n")
    f.flush()       # a context that grows with the history: 10 percent for each message the author has put in this session
    users = sum('"type": "user"' in l for l in open(os.path.join(d, "messages.jsonl")))
    f.write(line("cu-" + run, type="session_metadata", key="contextUsage", value={"usagePercentage": 10 * users}, executionId=run) + "\n")
def update(**u):
    print(json.dumps({"type": "sessionUpdate", "data": {"sessionId": sid, "update": u}}))
print(json.dumps({"type": "runStarted", "data": {"payloadSchema": "acp", "acpProtocolVersion": 1, "engine": "v3"}}))
update(sessionUpdate="agent_message_chunk", content={"type": "text", "text": "Let me look. "})
update(sessionUpdate="tool_call", toolCallId="tu1", title="List Directory", kind="search")
update(sessionUpdate="agent_message_chunk", content={"type": "text", "text": "I read it. " + say})
print(json.dumps({"type": "runFinished", "data": {"sessionId": sid, "status": "success", "stopReason": "end_turn",
                                                  "finalText": "Let me look. I read it. " + say, "finalTextTruncated": False}}))
PY
"""


def talk(messages, about="task W1"):
    """A conversation's messages as (role, text), after the opening prompt, which must come first and be the
    page's framing for `about`."""
    assert messages and messages[0]["role"] == "prompt", messages[:1]
    assert messages[0]["text"].startswith("You are talking with the author about " + about), messages[0]["text"]
    return [(m["role"], m["text"]) for m in messages[1:]]


ROW_RACY_WAIT = dfs_chat.ROW_RACY * 1.5     # seconds: a file written this long ago is trusted by the Chats list


class Chat(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / ".dfs" / "items").mkdir(parents=True)
        (self.root / ".dfs" / "ROADMAP.md").write_text("# Roadmap\n")
        (self.root / ".dfs" / "items" / "W1.md").write_text("# W1 · sample\n\n## Goal\n\nDo it.\n")
        subprocess.run("git init -q -b main && git add -A && git -c user.name=t -c user.email=t@t commit -qm x",
                       shell=True, cwd=self.root, check=True)
        self.stub = self.root / "claude-stub"
        self.stub.write_text(STUB)
        self.stub.chmod(self.stub.stat().st_mode | stat.S_IEXEC)
        self.log = self.root / "stub.log"
        self._env = {k: os.environ.get(k) for k in ("CLAUDE_CMD", "CODEX_CMD", "OPENCODE_CMD", "KIRO_CMD", "KIRO_HOME", "XDG_DATA_HOME", "CHAT_SHARE", "CHAT_SID", "CHAT_RESUME", "CHAT_STUB_LOG", "CHAT_STUB_FAIL", "CHAT_STUB_SAY", "CHAT_STUB_SLEEP", "HOME", "DFS_RUN_DIR", "PATH")}
        os.environ.update(CLAUDE_CMD=str(self.stub), CHAT_STUB_LOG=str(self.log), HOME=str(self.root / "home"),
                          DFS_RUN_DIR=str(self.root / ".dfs" / "runs"))     # the chat logs are this project's, not the real one's
        (self.root / "home").mkdir()
        self.codex = self.root / "codex-stub"
        self.codex.write_text(CODEX_STUB)
        self.codex.chmod(self.codex.stat().st_mode | stat.S_IEXEC)
        os.environ["CODEX_CMD"] = str(self.codex)
        self.opencode = self.root / "opencode-stub"
        self.opencode.write_text(OPENCODE_STUB)
        self.opencode.chmod(self.opencode.stat().st_mode | stat.S_IEXEC)
        os.environ["OPENCODE_CMD"] = str(self.opencode)
        self.kiro = self.root / "kiro-stub"
        self.kiro.write_text(KIRO_STUB)
        self.kiro.chmod(self.kiro.stat().st_mode | stat.S_IEXEC)
        os.environ["KIRO_CMD"] = str(self.kiro)
        os.environ.pop("KIRO_HOME", None)           # .kiro is under HOME, as kiro-cli finds it
        os.environ.pop("XDG_DATA_HOME", None)       # the store is under HOME, as opencode finds it
        for k in ("CHAT_SHARE", "CHAT_SID", "CHAT_RESUME"):
            os.environ.pop(k, None)
        os.environ.pop("CHAT_STUB_FAIL", None)
        os.environ.pop("CHAT_STUB_SLEEP", None)
        self._wr = dfs_paths.work_root
        dfs_paths.work_root = lambda: self.root
        dfs_paths._TAG_CACHE.clear()
        self.changes = 0
        self.hosts = []                             # the ChatHosts of screens a test made: ended in tearDown
        self.chats = dfs_chat.Chats(on_change=lambda: setattr(self, "changes", self.changes + 1))

    def end_hosts(self, timeout=30):
        """End the chats of every screen the test made and wait until each relay has written its exit to the
        chat log. The relay logs that from its own thread after the agent is gone, and `chatlog` finds the log
        under DFS_RUN_DIR when it writes, so a line written after tearDown has put that back lands in
        `<cwd>/.dfs/runs/chat/`."""
        for host in self.hosts:
            host.close_all()
        logs = self.root / ".dfs" / "runs" / "chat"
        end, text = time.time() + timeout, ""
        while time.time() < end:
            text = "".join(p.read_text() for p in logs.glob("*.log"))
            if text.count(" start pid=") <= text.count(" exit "):
                return
            time.sleep(0.05)
        self.fail("a relay's exit was not in the chat log in %ds: %s" % (timeout, text))

    def end_turns(self, timeout=30):
        """Stop every headless turn the test left running and wait until it has logged its end. A turn's thread
        logs from `chatlog` after the agent is gone, so one still running when tearDown puts DFS_RUN_DIR and the
        work root back would write its line into `<cwd>/.dfs/runs/chat/` (the repo's `scripts/`)."""
        for scope in list(self.chats.busy):
            self.chats.interrupt(scope)
        end = time.time() + timeout
        while self.chats.busy and time.time() < end:
            time.sleep(0.05)
        if self.chats.busy:
            self.fail("a turn was still running %ds after it was stopped: %s" % (timeout, sorted(self.chats.busy)))

    def tearDown(self):
        try:
            self.end_turns()
            self.end_hosts()
        finally:
            for k, v in self._env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            dfs_paths.work_root = self._wr
            dfs_paths._TAG_CACHE.clear()
            shutil.rmtree(self.root, ignore_errors=True)

    def settle(self, scope, timeout=20):
        end = time.time() + timeout
        while time.time() < end:
            st = self.chats.state(scope)
            if not st["busy"]:
                return st
            time.sleep(0.05)
        self.fail("the turn did not finish")

    def calls(self):
        return self.log.read_text().splitlines()

    def started(self, timeout=10):
        end = time.time() + timeout
        while not (self.log.exists() and "started" in self.log.read_text()) and time.time() < end:
            time.sleep(0.05)

    def a_session_of(self, tokens):
        """A claude chat with one answered message, whose last reply read `tokens` of context."""
        self.chats.send("W1", "hello")
        self.settle("W1")
        sid = self.chats.sid("W1")
        with open(self.root / "home" / ".claude" / "projects" / "p" / (sid + ".jsonl"), "a") as f:
            f.write(json.dumps({"type": "assistant", "message": {"id": "u1", "usage": {"cache_read_input_tokens": tokens}}}) + "\n")
        return sid

    def test_compact_sends_the_agents_command_as_a_turn_on_the_same_session_and_the_reading_falls(self):
        sid = self.a_session_of(150_000)
        before = self.chats.state("W1")
        self.assertEqual((before["context"]["tokens"], before["compact"]), (150_000, True))
        os.environ["CHAT_STUB_SLEEP"] = "60"
        self.chats.compact("W1")
        self.started()
        busy = self.chats.state("W1")
        self.assertTrue(busy["busy"], "the chat is busy while the command runs")
        self.assertIn("-p /compact", self.calls()[-2], "the turn is the agent's own command")
        self.assertIn("--resume " + sid, self.calls()[-2], "on the session the chat has")
        with self.assertRaises(ValueError):
            self.chats.compact("W1")        # not while a turn is answering
        self.end_turns()
        os.environ.pop("CHAT_STUB_SLEEP")
        self.chats.compact("W1")
        st = self.settle("W1")
        self.assertEqual(self.chats.sid("W1"), sid, "the same session")
        self.assertEqual(st["context"]["tokens"], 1740, "the reading is the size after")
        self.assertEqual([m["role"] for m in st["messages"]], [m["role"] for m in before["messages"]], "the command is not shown as a message and nothing waits for it")
        self.assertNotIn("error", [m["role"] for m in st["messages"]])

    def test_compact_is_refused_without_a_session_or_for_an_agent_a_chat_does_not_run_under(self):
        with self.assertRaises(ValueError):
            self.chats.compact("W1")        # nothing said yet
        self.chats.save_sid("W1", "01a14447-0000-7000-8000-000000000001", "codex")
        st = self.chats.state("W1")
        self.assertEqual((st["compact"], st["compact_by"]), (True, "summary"), "codex has no command for it: a summary")
        self.assertTrue(st["startable"], "the page runs codex")
        dfs_chat.CHAT_AGENTS = ("claude", "opencode", "kiro")
        try:
            self.assertFalse(self.chats.state("W1")["startable"], "the page does not run an agent that is not in CHAT_AGENTS")
            with self.assertRaises(ValueError) as e:
                self.chats.compact("W1")
            self.assertIn("codex", str(e.exception))
        finally:
            dfs_chat.CHAT_AGENTS = ("claude", "codex", "opencode", "kiro")
        self.assertFalse(self.log.exists(), "no agent was started")

    def test_stop_ends_a_turn_that_is_answering_and_the_conversation_goes_on(self):
        os.environ["CHAT_STUB_SLEEP"] = "60"
        self.chats.send("W1", "a long one")
        end = time.time() + 10
        while not (self.log.exists() and "started" in self.log.read_text()) and time.time() < end:
            time.sleep(0.05)
        self.assertTrue(self.chats.state("W1")["busy"])
        t0 = time.time()
        self.chats.interrupt("W1")
        st = self.settle("W1")
        self.assertLess(time.time() - t0, 20, "the turn ended at once, not at its timeout")
        self.assertEqual([m["role"] for m in st["messages"]], ["you", "note"], "stopped is not an error: %s" % st["messages"])
        self.assertTrue(self.chats.sid("W1"), "the first turn's session is kept, so the conversation survives a stop")
        os.environ.pop("CHAT_STUB_SLEEP")
        self.chats.send("W1", "and now?")
        st = self.settle("W1")
        self.assertEqual([m["role"] for m in st["messages"]][-2:], ["you", "agent"])
        self.assertNotIn("note", [m["role"] for m in st["messages"]], "the note goes once it moves on")

    def test_a_message_stopped_before_it_was_recorded_stays_shown_when_the_next_is_sent(self):
        os.environ["CHAT_STUB_SLEEP"] = "60"
        self.chats.send("W1", "first, stopped")
        end = time.time() + 10
        while not (self.log.exists() and "started" in self.log.read_text()) and time.time() < end:
            time.sleep(0.05)
        self.chats.interrupt("W1")
        self.settle("W1")
        os.environ.pop("CHAT_STUB_SLEEP")
        self.chats.send("W1", "second")
        st = self.settle("W1")
        shown = [(m["role"], m["text"]) for m in st["messages"] if m["role"] in ("you", "agent")]
        self.assertEqual(shown[:2], [("you", "first, stopped"), ("you", "second")], st["messages"])
        self.assertEqual(shown[2][0], "agent")
        self.chats.clear("W1")
        self.assertNotIn("first, stopped", [m["text"] for m in self.chats.state("W1")["messages"]], "a new chat forgets it")

    def test_a_message_whose_turn_failed_stays_shown_when_the_next_is_sent(self):
        os.environ["CHAT_STUB_FAIL"] = "1"
        self.chats.send("W1", "first, failed")
        self.settle("W1")
        os.environ.pop("CHAT_STUB_FAIL")
        self.chats.send("W1", "second")
        st = self.settle("W1")
        shown = [(m["role"], m["text"]) for m in st["messages"] if m["role"] in ("you", "agent")]
        self.assertEqual(shown[:2], [("you", "first, failed"), ("you", "second")], st["messages"])

    def test_a_message_the_agent_recorded_under_other_text_is_not_kept_a_second_time(self):
        self.chats.send("W1", "first")
        self.settle("W1")
        sid, agent = self.chats.sid("W1"), self.chats.agent("W1")
        # the transcript holds the author's one message, but not by this text: the count says it is recorded
        with self.chats.lock:
            self.chats.pending["W1"] = [("first, as typed", 1, 0)]
            self.chats.keep_unrecorded("W1", sid, agent)
        self.assertEqual(self.chats.kept.get("W1", []), [])

    def test_stopping_a_first_codex_opencode_or_kiro_turn_says_the_agent_has_no_record_of_the_message(self):
        for agent in ("codex", "opencode", "kiro"):
            with self.subTest(agent=agent):
                getattr(self, "use_" + agent)()
                os.environ["CHAT_STUB_SLEEP"] = "60"
                self.log.write_text("")
                self.chats.send("W1", "a long one")
                end = time.time() + 10
                while "started" not in self.log.read_text() and time.time() < end:
                    time.sleep(0.05)
                self.assertTrue(self.chats.state("W1")["busy"])
                self.chats.interrupt("W1")
                st = self.settle("W1")
                self.assertEqual([m["role"] for m in st["messages"]], ["you", "error", "note"], st["messages"])
                self.assertIn("no record of the message", st["messages"][1]["text"])      # nothing was recorded to hold it
                self.assertFalse(self.chats.path("W1").exists())
                os.environ.pop("CHAT_STUB_SLEEP")
                self.chats.clear("W1")

    def test_a_page_run_opening_turn_that_fails_says_the_chat_did_not_open_not_that_a_message_was_lost(self):
        self.use_codex()
        os.environ["CHAT_STUB_FAIL"] = "1"
        self.assertEqual(self.chats.open("W1", summary=True)["messages"], [])
        st = self.settle("W1")
        self.assertEqual([m["role"] for m in st["messages"]], ["error", "error"])
        self.assertIn("the chat did not open", st["messages"][-1]["text"])
        self.assertNotIn("no record of the message", st["messages"][-1]["text"])

    def test_stop_is_pressed_in_the_screens_chat_when_it_is_the_one_answering(self):
        class Screen:
            has_screen = True
            def __init__(s): s.pressed = []
            def chat_live(s, scope): return True
            def chat_active(s, scope): return True
            def chat_interrupt(s, scope): s.pressed.append(scope); return 0
        screen = Screen()
        chats = dfs_chat.Chats(worker=lambda: screen)
        st = chats.interrupt("W1")
        self.assertEqual(screen.pressed, ["W1"])
        self.assertNotIn("note", [m["role"] for m in st["messages"]], "the screen's chat leaves its own mark in the transcript")

    def test_stop_before_the_screens_chat_typed_a_message_does_not_leave_it_shown_as_sent(self):
        class Screen:
            has_screen = True
            def chat_live(s, scope): return True
            def chat_active(s, scope): return False
            def chat_send(s, scope, text): return True
            def chat_interrupt(s, scope): return 1      # one message was dropped untyped
        chats = dfs_chat.Chats(worker=lambda: Screen())
        chats.send("W1", "never typed")
        self.assertEqual([m["text"] for m in chats.state("W1")["messages"]], ["never typed"])
        st = chats.interrupt("W1")
        self.assertEqual([m["role"] for m in st["messages"]], ["note"], st["messages"])
        chats.send("W1", "again")
        self.assertEqual([m["role"] for m in chats.state("W1")["messages"]], ["you"], "the note goes once it moves on")

    def test_stop_after_the_agent_has_answered_adds_no_note(self):
        class Done:
            def poll(s): return 0
        self.chats.busy["W1"] = time.time()
        self.chats.procs["W1"] = Done()
        self.chats.interrupt("W1")
        self.assertNotIn("W1", self.chats.stopped, "an answer already given is not stopped")
        self.chats.busy.pop("W1")       # a turn made up by hand has no thread to end it
        self.chats.procs.pop("W1")

    def test_stop_with_nothing_answering_changes_nothing(self):
        st = self.chats.interrupt("W1")
        self.assertFalse(st["busy"])
        self.assertEqual(st["messages"], [])

    def test_a_turn_is_answered_and_kept(self):
        st = self.chats.send("W1", "Where is the work?")
        self.assertTrue(st["busy"])
        st = self.settle("W1")
        self.assertEqual(talk(st["messages"]), [("you", "Where is the work?"), ("agent", "I read it. Fine.")])
        self.assertGreaterEqual(self.changes, 2, "the page is told when it starts and when it ends")
        self.assertTrue(self.chats.path("W1").exists(), "the session id is kept under the run root, not in the roadmap")
        self.assertEqual(list(self.chats.path("W1").parts[-3:-1]), ["runs", "chat"])

    def test_a_chat_can_be_titled_and_the_title_is_listed_and_kept(self):
        self.assertEqual(self.chats.state("W1")["title"], "")
        st = self.chats.set_title("W1", "  Plan the\n  rollout  ")
        self.assertEqual(st["title"], "Plan the rollout", "one line, trimmed")
        self.assertEqual([(c["scope"], c["title"], c["last"]) for c in self.chats.list()], [("W1", "Plan the rollout", "")],
                         "a chat named before it began is listed")
        self.chats.save_sid("W1", "s-1", "claude")
        self.assertEqual(self.chats.title("W1"), "Plan the rollout", "the session id being saved keeps it")
        self.chats.send("W1", "Where is the work?")
        self.settle("W1")
        self.assertEqual(self.chats.list()[0]["title"], "Plan the rollout")
        self.assertEqual(self.chats.end("W1")["title"], "Plan the rollout", "archiving keeps it")
        self.assertEqual(self.chats.list()[0]["title"], "Plan the rollout")
        self.assertEqual(self.chats.set_title("W1", "  ")["title"], "", "blank takes it off")
        self.chats.set_title("W1", "again")
        self.assertEqual(self.chats.clear("W1")["title"], "", "a new chat has a new aim: the title goes with the record")
        self.assertEqual(self.chats.list(), [])

    def test_a_chat_runs_its_turns_on_the_model_chosen_for_it(self):
        self.assertEqual(self.chats.state("W1")["model"], "", "none chosen: the agent's own")
        self.assertIn("opus", self.chats.state("W1")["model_choices"], "claude's list")
        self.chats.send("W1", "first")
        self.settle("W1")
        self.assertNotIn("--model", self.calls()[-1], "no choice, no flag")
        self.assertEqual(self.chats.set_model("W1", " haiku ")["model"], "haiku")
        self.chats.send("W1", "second")
        self.settle("W1")
        self.assertIn("--resume ", self.calls()[-1], "a resumed turn")
        self.assertIn("--model haiku", self.calls()[-1], "is told the model")
        self.assertEqual(self.chats.save_sid("W1", self.chats.sid("W1"), "claude"), None)
        self.assertEqual(self.chats.model("W1"), "haiku", "the session id being saved keeps it")
        self.assertEqual(self.chats.set_model("W1", "")["model"], "", "blank takes it off")
        self.chats.send("W1", "third")
        self.settle("W1")
        self.assertNotIn("--model", self.calls()[-1])

    def test_a_model_is_refused_when_it_is_not_a_name_or_the_agent_is_not_told_one(self):
        for bad in ("-x", "a b", "x;y", 5):
            with self.assertRaises(ValueError):
                self.chats.set_model("W1", bad)
        self.chats.save_sid("W1", "s-codex", "codex")
        with self.assertRaises(ValueError):
            self.chats.set_model("W1", "gpt")
        self.assertEqual(self.chats.state("W1")["model_choices"], [], "codex reads its own config: nothing to offer")

    def test_a_kiro_chat_is_told_the_model_chosen_for_it_and_a_claude_name_is_refused(self):
        self.chats.save_sid("W1", "sess_k1", "kiro")
        with self.assertRaises(ValueError):
            self.chats.set_model("W1", "opus")      # a claude name: kiro has no such model
        with self.assertRaises(ValueError):
            self.chats.set_model("W1", "default")   # claude's "default" is no kiro model either: run.sh would pass it on
        self.chats.set_model("W1", "claude-sonnet-5.5")
        self.chats.send("W1", "hello kiro")
        self.settle("W1")
        self.assertIn("model: claude-sonnet-5.5", self.calls())
        self.chats.save_sid("W1", "sess_k1", "claude")      # the chat is under another agent than the model was chosen for
        self.assertEqual(self.chats.model("W1"), "", "a kiro name is not passed to claude")

    def test_a_screen_chat_runs_on_the_model_chosen_for_it_when_new_and_when_resumed(self):
        import tui      # chat_env is what the terminal screen's `c` starts the chat with
        chat_env = lambda agent: tui.UI.chat_env(None, "W1", agent)
        run = lambda *args, **env: subprocess.run([str(HERE / "run.sh"), *args, "W1"], cwd=self.root, text=True, capture_output=True,
                                                  env=dict(os.environ, **env))
        # claude: a new screen chat and a resumed one are both told the model
        self.assertNotIn("CHAT_MODEL", chat_env("claude"), "none chosen: the agent's own")
        r = run("--chat", **{k: v for k, v in chat_env("claude").items() if k.startswith("CHAT_")})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("--model", self.calls()[-1])
        self.chats.set_model("W1", "haiku")
        self.assertEqual(chat_env("claude")["CHAT_MODEL"], "haiku")
        for resume in ("", "1"):
            self.log.unlink(missing_ok=True)
            env = {k: v for k, v in chat_env("claude").items() if k.startswith("CHAT_")}
            env.pop("CHAT_RESUME", None)
            r = run("--chat", **env, **({"CHAT_RESUME": resume} if resume else {}))
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("--model haiku", self.calls()[0], "a screen chat is told the model chosen on the page")
            self.assertEqual("--resume" in self.calls()[0], bool(resume))
        # kiro: the opening turn (headless) and the resumed interactive chat are both told it
        self.chats.clear("W1")
        self.use_kiro()
        self.chats.set_model("W1", "claude-sonnet-5.5")
        env = chat_env("kiro")
        self.assertEqual(env["CHAT_MODEL"], "claude-sonnet-5.5")
        self.log.unlink(missing_ok=True)
        r = run("--kiro", "--chat", CHAT_SHARE="1", CHAT_MODEL=env["CHAT_MODEL"])
        self.assertEqual(r.returncode, 0, r.stderr)
        opening, interactive = [c for c in self.calls() if c.startswith("chat") and "--list-models" not in c][:2]
        self.assertIn("--no-interactive", opening)
        self.assertIn("--model claude-sonnet-5.5", opening, "the opening turn is on the chosen model")
        self.assertIn("--resume-id", interactive)
        self.assertIn("--model claude-sonnet-5.5", interactive, "so is the chat that resumes it")

    def keep_default_chat_model(self, claude="", kiro=""):
        """What the work's model options hold as the default chat model (the models file's `chat` role), per agent."""
        import work as dfs_work
        rec = dict(plan="", implement="", chat=claude, kiro=dict(chat=kiro))
        Path(dfs_work.models_file()).parent.mkdir(parents=True, exist_ok=True)
        Path(dfs_work.models_file()).write_text(json.dumps(rec))

    def test_a_chat_with_no_model_of_its_own_runs_on_the_work_s_default_chat_model(self):
        import tui
        self.keep_default_chat_model(claude="sonnet")
        st = self.chats.state("W1")
        self.assertEqual((st["model"], st["model_default"]), ("", "sonnet"), "the chat chose none: the default is in force")
        self.chats.send("W1", "first")
        self.settle("W1")
        self.assertIn("--model sonnet", self.calls()[-1], "a page turn is told the default")
        self.assertEqual(tui.UI.chat_env(None, "W1", "claude")["CHAT_MODEL"], "sonnet", "so is the screen's chat")
        self.chats.set_model("W1", "haiku")
        self.chats.send("W1", "second")
        self.settle("W1")
        self.assertIn("--model haiku", self.calls()[-1], "the chat's own choice wins")
        self.assertNotIn("--model sonnet", self.calls()[-1])
        self.assertEqual(self.chats.state("W1")["model_default"], "sonnet", "the default stays what the work chose")
        self.chats.set_model("W1", "")
        self.chats.send("W1", "third")
        self.settle("W1")
        self.assertIn("--model sonnet", self.calls()[-1], "taking the choice away gives back the default")

    def test_the_default_chat_model_is_the_chat_s_agents_and_codex_is_told_none(self):
        self.keep_default_chat_model(claude="sonnet", kiro="claude-haiku-5.5")
        self.use_kiro()
        st = self.chats.state("W1")
        self.assertEqual(st["model_default"], "claude-haiku-5.5", "a kiro chat reads kiro's default, not claude's")
        self.chats.send("W1", "hello kiro")
        self.settle("W1")
        self.assertIn("model: claude-haiku-5.5", self.calls())
        self.chats.clear("W1")
        self.chats.save_sid("W1", "s-codex", "codex")
        self.assertEqual(self.chats.state("W1")["model_default"], "", "codex reads its own config")

    def a_transcript(self, sid, said, age=60):
        """A claude transcript of `sid` holding these (you, agent) exchanges, `age` seconds old: old enough to be trusted."""
        p = self.root / "home" / ".claude" / "projects" / "proj" / (sid + ".jsonl")
        p.parent.mkdir(parents=True, exist_ok=True)
        lines = []
        for i, (you, agent) in enumerate(said):
            lines.append(json.dumps(dict(type="user", message=dict(content=you))))
            lines.append(json.dumps(dict(type="assistant", message=dict(id="m%d" % i, content=[dict(type="text", text=agent)]))))
        p.write_text("\n".join(lines) + "\n")
        if age:
            os.utime(p, (time.time() - age, time.time() - age))
        return p

    def counted(self, name):
        """Wrap `chat.<name>` to count its calls (the arguments of each); the real one is put back when the test ends."""
        real, calls = getattr(dfs_chat, name), []
        setattr(dfs_chat, name, lambda *a, **k: (calls.append(a), real(*a, **k))[1])
        self.addCleanup(setattr, dfs_chat, name, real)
        return calls

    def test_the_chats_list_reads_a_conversation_once_while_its_files_are_as_they_were(self):
        for scope, sid in (("W1", "s-1"), ("project", "s-2")):
            self.chats.save_sid(scope, sid, "claude")
            self.a_transcript(sid, [("one", "first answer")])
        time.sleep(ROW_RACY_WAIT)      # the records are as old as the clock can tell apart too
        parsed = self.counted("last_message")
        first = self.chats.list()
        self.assertEqual({c["scope"]: c["last"] for c in first}, {"W1": "first answer", "project": "first answer"})
        self.assertTrue(all("count" not in c for c in first), "no count: that would take every message read")
        read = len(parsed)
        self.assertEqual(self.chats.list(), first, "the same rows again")
        self.assertEqual(len(parsed), read, "no transcript was read again")
        self.a_transcript("s-1", [("one", "first answer"), ("two", "second answer")])      # one chat moves on
        rows = {c["scope"]: c["last"] for c in self.chats.list()}
        self.assertEqual(rows, {"W1": "second answer", "project": "first answer"}, "the chat that changed is read again")
        self.assertEqual(len(parsed), read + 1, "and only that one")

    def test_a_change_that_keeps_the_size_is_seen_by_its_time_and_a_file_as_young_as_the_clock_is_not_kept(self):
        self.chats.save_sid("W1", "s-1", "claude")
        p = self.a_transcript("s-1", [("one", "AAAA")])
        time.sleep(ROW_RACY_WAIT)
        self.assertEqual(self.chats.list()[0]["last"], "AAAA")
        self.a_transcript("s-1", [("one", "BBBB")], age=30)         # as long as before: only the mtime moved
        self.assertEqual(self.chats.list()[0]["last"], "BBBB")
        parsed = self.counted("last_message")
        self.a_transcript("s-1", [("one", "CCCC")], age=0)          # written this instant: a write in the same tick could keep the mtime
        self.chats.list()
        self.chats.list()
        self.assertEqual(len(parsed), 2, "a file as young as that is read each time")
        os.utime(p, (time.time() - 60, time.time() - 60))
        self.chats.list()
        self.chats.list()
        self.assertEqual(len(parsed), 3, "and kept once it is older")

    def test_a_deleted_chat_keeps_no_row_and_an_earlier_session_changing_is_seen(self):
        self.chats.save_sid("W1", "s-1", "claude")
        self.a_transcript("s-0", [("then", "earlier")])
        self.chats.set_prior("W1", [dict(sid="s-0", agent="claude")])
        time.sleep(ROW_RACY_WAIT)
        self.assertEqual(self.chats.list()[0]["last"], "earlier", "a session with no words yet shows what the one before it said")
        self.a_transcript("s-1", [("now", "current")])
        self.assertEqual(self.chats.list()[0]["last"], "current", "its own words, once it has some")
        self.a_transcript("s-1", [])
        self.a_transcript("s-0", [("then", "earlier"), ("more", "still earlier")])
        self.assertEqual(self.chats.list()[0]["last"], "still earlier", "a change to an earlier session's transcript is seen")
        self.chats.path("W1").unlink()
        self.assertEqual(self.chats.list(), [])
        self.assertEqual(self.chats.row_kept, {}, "nothing is kept for a chat that is gone")

    def test_the_last_words_are_read_from_the_end_of_a_long_transcript_and_are_the_ones_the_chat_shows(self):
        real = dfs_chat.TAIL_WINDOWS
        dfs_chat.TAIL_WINDOWS = (4096, 32768, 262144)       # small, so that a transcript is longer than the widest read without being large
        self.addCleanup(setattr, dfs_chat, "TAIL_WINDOWS", real)
        wide = dfs_chat.TAIL_WINDOWS[0]
        proj = self.root / "home" / ".claude" / "projects" / "proj"
        proj.mkdir(parents=True, exist_ok=True)

        def write(sid, said, tail=()):
            lines = []
            for i, (you, agent) in enumerate(said):
                lines.append(json.dumps(dict(type="user", message=dict(content=you))))
                lines.append(json.dumps(dict(type="assistant", message=dict(id="m%d" % i, content=[dict(type="text", text=agent)]))))
            lines += list(tail)
            (proj / (sid + ".jsonl")).write_text("\n".join(lines) + "\n")
            old = time.time() - 60
            os.utime(proj / (sid + ".jsonl"), (old, old))

        def block(mid, text):        # one line of an agent's message: a message is a line for each of its blocks
            return json.dumps(dict(type="assistant", message=dict(id=mid, content=[dict(type="text", text=text)])))
        filler = [("question %d" % i, "answer %d " % i + "x" * 200) for i in range(3000)]     # more than a megabyte: longer than the widest read
        cases = {
            "s-plain": (filler + [("the last question", "the last answer")], []),
            "s-lines": (filler, [json.dumps(dict(type="user", message=dict(content="go"))), block("z", "first block"), block("z", "second block")]),
            "s-huge": (filler, [json.dumps(dict(type="user", message=dict(content="go"))), block("h", "H" * (3 * wide))]),
            "s-tools": (filler + [("ask", "the answer")], [json.dumps(dict(type="assistant", message=dict(id="t", content=[dict(type="tool_use", id="1", name="Read", input={})]))) for _ in range(4000)]),       # 460 KB of tool calls after the last words: past the widest read
        }
        for n, (sid, (said, tail)) in enumerate(cases.items()):
            write(sid, said, tail)
            p = self.chats.path("W1" if n == 0 else "W1_%d" % (n + 1))
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(dict(sid=sid, agent="claude")))
        time.sleep(ROW_RACY_WAIT)
        whole = self.counted("turns")
        rows = {c["scope"]: c["last"] for c in self.chats.list()}
        self.assertEqual(len(whole), 1, "only the chat whose last words are not within reach of its end is read whole (%d reads)" % len(whole))
        for n, sid in enumerate(cases):
            want = [m for m in dfs_chat.transcript_messages(sid, "claude") if m["role"] != "prompt"][-1]["text"][:160]
            self.assertEqual(rows["W1" if n == 0 else "W1_%d" % (n + 1)], want, "%s: the last words are the ones the chat shows" % sid)
        self.assertEqual(rows["W1_2"], "first block\nsecond block", "a message of several lines is whole")

    def test_the_last_words_of_an_opencode_chat_are_read_from_the_last_rows_of_its_store(self):
        d = self.root / "home" / ".local" / "share" / "opencode"
        d.mkdir(parents=True)
        db = sqlite3.connect(str(d / "opencode.db"))
        db.execute("create table session_v2 (id text primary key, time_updated integer not null)")
        db.execute("create table session_message (id text primary key, session_id text not null, type text not null, seq integer not null, time_created integer not null, time_updated integer not null, data text not null)")
        db.execute("insert into session_v2 values ('oc-1', ?)", (int(time.time() * 1000) - 60000,))
        for n in range(1, 301):        # more rows than the first read takes
            kind, data = ("user", {"text": "question %d" % n}) if n % 2 else ("assistant", {"content": [{"type": "text", "text": "answer %d" % n}]})
            db.execute("insert into session_message values (?, 'oc-1', ?, ?, 0, 0, ?)", ("m%04d" % n, kind, n, json.dumps(data)))
        db.commit()
        db.close()
        self.assertEqual(dfs_chat.last_message("oc-1", "opencode"), ("agent", "answer 300"))
        self.assertEqual([t[1] for t in dfs_chat.opencode_turns("oc-1", 3)], ["answer 298", "question 299", "answer 300"], "the last rows, in order")
        self.assertEqual(len(dfs_chat.opencode_turns("oc-1")), 300, "and with no limit, all of them")
        self.assertIsNone(dfs_chat.last_message("oc-none", "opencode"))

    def test_the_chats_list_finds_each_transcript_once_and_looks_at_the_processes_once(self):
        for i in range(4):
            sid = "w248-archived-%d" % i
            self.a_transcript(sid, [("hi", "there")])
            p = self.chats.path("W1" if i == 0 else "W1_%d" % (i + 1))
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(dict(sid=sid, agent="claude", ended=time.time() + 100)))     # archived, so each is asked if another terminal has it
        looked = self.counted("process_commands")
        globbed = []
        real = dfs_chat.dfs_context.transcript_path
        dfs_chat.dfs_context.transcript_path = lambda *a, **k: (globbed.append(a), real(*a, **k))[1]
        self.addCleanup(setattr, dfs_chat.dfs_context, "transcript_path", real)
        for _ in range(3):
            rows = self.chats.list()
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(c["ended"] for c in rows))
        self.assertEqual(len(looked), 3, "the processes are read once for a whole list, not once for each archived chat")
        self.assertEqual(len(globbed), 4, "each session's file is looked for once, not once for each thing the list asks of it")

    def test_a_task_can_have_more_than_one_chat(self):
        self.assertEqual([dfs_chat.task_of(x) for x in ("W1", "W1_2", "W1_13", "W1_1", "W1_0", "project")],
                         ["W1", "W1", "W1", "W1_1", "W1_0", "project"], "only _2 and up name a further chat")
        self.chats.check("W1_2")
        self.chats.check("project_2")       # an ended project chat that made way for a new one (`renew_ended`)
        self.assertEqual(dfs_chat.task_of("project_2"), "project")
        for bad in ("W1_1", "W1_0", "W9_2", "project_1", "project_2_3", "W1_2_3", "W1-2"):
            with self.assertRaises(ValueError, msg=bad):
                self.chats.check(bad)
        self.assertEqual(self.chats.new_scope("W1"), "W1_2")
        self.chats.set_title("W1_2", "second")
        self.assertEqual(self.chats.new_scope("W1"), "W1_3", "a chat that has a record is taken")
        self.chats.set_title("W1", "first")
        self.assertEqual({c["scope"]: c["title"] for c in self.chats.list()}, {"W1": "first", "W1_2": "second"})
        self.chats.save_sid("W1_2", "s-2", "claude")
        self.assertEqual(self.chats.sid("W1_2"), "s-2")
        self.assertEqual(self.chats.sid("W1"), "", "each chat keeps its own conversation")
        self.assertEqual(self.chats.clear("W1_2")["title"], "", "New chat on one leaves the other")
        self.assertEqual(self.chats.title("W1"), "first")
        for bad in ("project_2", "W1_2", "W9"):
            with self.assertRaises(ValueError, msg=bad):
                self.chats.new_scope(bad)

    def test_a_task_whose_tag_ends_in_a_dash_and_a_number_is_not_a_second_chat(self):
        items = self.root / ".dfs" / "items"
        for t in ("W1@fix", "W1@fix-2"):
            (items / (t + ".md")).write_text("# %s · sample\n\n## Goal\n\nDo it.\n" % t)
        self.assertEqual([dfs_chat.task_of(x) for x in ("W1@fix-2", "W1@fix_2", "W1@fix-2_3", "W1@fix")],
                         ["W1@fix-2", "W1@fix", "W1@fix-2", "W1@fix"], "only `_<n>` names a further chat")
        self.chats.check("W1@fix-2")
        self.chats.check("W1@fix_2")
        self.assertEqual(self.chats.new_scope("W1@fix"), "W1@fix_2", "not the key of the task W1@fix-2")
        self.assertEqual(self.chats.new_scope("W1@fix-2"), "W1@fix-2_2")
        self.chats.set_title("W1@fix-2", "own chat")
        self.chats.set_title("W1@fix", "other task")
        self.assertEqual({c["scope"]: c["title"] for c in self.chats.list()}, {"W1@fix-2": "own chat", "W1@fix": "other task"})
        self.chats.send("W1@fix-2", "hello")
        self.settle("W1@fix-2")
        self.assertIn("task W1@fix-2", self.calls()[0], "run.sh reads it as its own task, not as chat 2 of W1@fix")
        self.log.unlink()
        r = subprocess.run([str(HERE / "run.sh"), "--chat", "W1_02"], cwd=self.root, text=True, capture_output=True,
                           env=dict(os.environ, CHAT_SID="00000000-0000-4000-8000-000000000004"))
        self.assertIn("W1_02", r.stderr + r.stdout + (self.log.read_text() if self.log.exists() else ""),
                      "a number with a leading zero is not a further chat, so it is left whole")

    def test_a_title_that_is_too_long_or_for_no_chat_is_refused(self):
        with self.assertRaises(ValueError):
            self.chats.set_title("W1", "x" * (dfs_chat.MAX_TITLE + 1))
        self.chats.set_title("W1", "x" * dfs_chat.MAX_TITLE)
        with self.assertRaises(ValueError):
            self.chats.set_title("W9", "nope")
        with self.assertRaises(ValueError):
            self.chats.set_title("W1", 5)
        self.assertEqual(self.chats.title("W1"), "x" * dfs_chat.MAX_TITLE)

    def test_it_has_full_permissions_like_the_screens_chat(self):
        self.chats.send("W1", "hello")
        self.settle("W1")
        first = self.calls()[0]
        self.assertIn("--dangerously-skip-permissions", first)
        self.assertNotIn("--allowedTools", first)
        self.assertNotIn("--disallowedTools", first)
        self.assertIn("--output-format json", first)
        self.assertIn("task W1", first)                       # the framing, on the first turn
        self.assertNotIn("You may only read", first)
        self.assertNotIn("Do not edit", first)
        self.assertIn("hello", first)

    def test_a_task_chat_reads_the_task_from_its_worktree_not_the_stale_top_level_file(self):
        top, wt = ".dfs/items/W1.md", ".dfs/worktrees/W1/.dfs/items/W1.md"
        self.chats.send("W1", "first")
        self.settle("W1")
        self.assertIn(top, self.calls()[0], "a task with no worktree is read where it is")
        self.assertIn(".dfs/items/W1.log.md", self.calls()[0], "the log, where the raises and answers are, is named")
        self.assertNotIn(" " + wt, self.calls()[0])
        self.assertIn("whenever .dfs/worktrees/W1/.dfs/items exists it holds the task's current files", self.calls()[0],
                      "a chat begun before the worktree is cut is told where the task will be")
        self.chats.clear("W1")
        self.log.unlink()
        (self.root / ".dfs" / "worktrees" / "W1" / ".dfs" / "items").mkdir(parents=True)
        (self.root / ".dfs" / "worktrees" / "W1" / ".dfs" / "items" / "W1.md").write_text(
            "# W1 · sample\n\n## Goal\n\nDo it.\n\n## Tree\n\n### W1.1 · a node\nStatus: open\nApproach: x\n")
        (self.root / ".dfs" / "worktrees" / "W1" / "elsewhere").mkdir()   # the gitdir its `.git` names
        (self.root / ".dfs" / "worktrees" / "W1" / ".git").write_text("gitdir: elsewhere\n")
        self.chats.send("W1", "again")
        self.settle("W1")
        page = self.calls()[0]
        self.assertIn(wt, page)
        self.assertIn(".dfs/worktrees/W1/.dfs/items/W1/", page, "and its parts directory")
        self.assertIn(".dfs/worktrees/W1/.dfs/items/W1.log.md", page, "and its log file")
        self.assertNotIn(" " + top, page, "not the checkout's copy")
        # the screen's own chat opens with the same pointer
        self.log.unlink()
        r = subprocess.run([str(HERE / "run.sh"), "--chat", "W1"], cwd=self.root, text=True, capture_output=True,
                           env=dict(os.environ, CHAT_SID="00000000-0000-4000-8000-000000000001"))
        self.assertEqual(r.returncode, 0, r.stderr)
        screen = self.calls()[0]
        self.assertIn(wt, screen)
        self.assertNotIn(" " + top, screen)

    def test_a_screen_chat_keeps_claudes_question_dialog_and_asks_codex_and_opencode_to_ask_in_words(self):
        # claude: its question tool stays on, for a new chat and a resumed one (the page answers the dialog with its keys)
        for env in ({}, {"CHAT_RESUME": "1"}):
            self.log.unlink(missing_ok=True)
            r = subprocess.run([str(HERE / "run.sh"), "--chat", "W1"], cwd=self.root, text=True, capture_output=True,
                               env=dict(os.environ, CHAT_SID="00000000-0000-4000-8000-000000000005", **env))
            self.assertEqual(r.returncode, 0, r.stderr)
            call = self.calls()[0]
            self.assertNotIn("--disallowedTools", call, "claude is offered its question tool")
            self.assertNotIn("AskUserQuestion", call)
            if not env:   # a new chat has an opening prompt, and it asks for nothing in words
                self.assertRegex(call, r"--dangerously-skip-permissions Read \S+ and .*Discuss task W1\b", "the opening prompt is still sent")
                self.assertNotIn("ask in plain words", call)
        # codex: its opening turn is asked to put a question in words
        self.use_codex()
        self.log.unlink(missing_ok=True)
        r = subprocess.run([str(HERE / "run.sh"), "--codex", "--chat", "W1"], cwd=self.root, text=True, capture_output=True,
                           env=dict(os.environ, CHAT_SHARE="1"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("ask in plain words in your reply", self.calls()[1], "the opening prompt asks for a question in words")
        # opencode: the same sentence in its opening turn
        self.use_opencode()
        self.log.unlink(missing_ok=True)
        r = subprocess.run([str(HERE / "run.sh"), "--opencode", "--chat", "W1"], cwd=self.root, text=True, capture_output=True,
                           env=dict(os.environ, CHAT_SHARE="1"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("ask in plain words in your reply", "\n".join(self.calls()), "opencode's opening prompt asks for a question in words")

    def test_a_second_chat_on_a_task_reads_the_task_and_is_its_own_conversation(self):
        self.chats.send("W1", "first chat")
        self.settle("W1")
        self.chats.send("W1_2", "second chat")
        st = self.settle("W1_2")
        first, second = self.calls()
        self.assertIn("task W1:", second, "the prompt is about the task")
        self.assertIn(".dfs/items/W1.md", second)
        self.assertNotIn("W1_2", second.split(" --output-format")[0], "the chat's key is not read as a task or a file")
        self.assertIn("chat/W1_2/inbox", second, "but its steering messages are kept under its own key")
        self.assertNotEqual(self.chats.sid("W1"), self.chats.sid("W1_2"), "each chat has its own session")
        self.assertTrue(self.chats.sid("W1_2"))
        self.assertEqual([t for r, t in talk(st["messages"]) if r == "you"], ["second chat"])
        self.assertEqual([t for r, t in talk(self.chats.state("W1")["messages"]) if r == "you"], ["first chat"])
        self.log.unlink()
        r = subprocess.run([str(HERE / "run.sh"), "--chat", "W1_3"], cwd=self.root, text=True, capture_output=True,
                           env=dict(os.environ, CHAT_SID="00000000-0000-4000-8000-000000000003"))
        self.assertEqual(r.returncode, 0, r.stderr)
        screen = self.calls()[0]
        self.assertIn("task W1", screen)
        self.assertIn(".dfs/items/W1.md", screen)
        self.assertNotIn("W1_3", screen)

    def test_the_second_turn_resumes_the_session_and_is_just_the_message(self):
        self.chats.send("W1", "first")
        self.settle("W1")
        self.chats.send("W1", "and then?")
        st = self.settle("W1")
        first, second = self.calls()
        sid = first.split("--session-id ")[1].split()[0]
        self.assertIn("--resume " + sid, second)
        self.assertNotIn("--session-id", second)
        self.assertNotIn("You are talking with the author", second)
        self.assertEqual(len(talk(st["messages"])), 4)     # the framing is the first turn's prompt alone

    def test_the_page_and_the_screen_are_one_conversation(self):
        sid, resume = dfs_chat.claim("W1")                    # the screen's c, before it opens
        self.assertFalse(resume)
        self.assertEqual(dfs_chat.claim("W1")[0], sid, "the same session while it is the scope's")
        self.chats.send("W1", "from the page")
        self.settle("W1")
        self.assertIn("--session-id " + sid, self.calls()[0], "the page starts the session the screen claimed")
        self.assertTrue(dfs_chat.claim("W1")[1], "and now the screen resumes it")
        # something said at the screen lands in the same transcript and shows on the page
        t = dfs_chat.dfs_context.transcript_path(sid, "claude")
        with open(t, "a") as f:
            f.write(json.dumps({"type": "user", "message": {"role": "user", "content": "typed at the screen"}}) + "\n")
            f.write(json.dumps({"type": "assistant", "message": {"id": "m9", "role": "assistant",
                    "content": [{"type": "text", "text": "answered at the screen"}]}}) + "\n")
        texts = [m["text"] for m in self.chats.state("W1")["messages"]]
        self.assertEqual(texts[-2:], ["typed at the screen", "answered at the screen"])
        self.chats.send("W1", "back on the page")
        self.settle("W1")
        self.assertIn("--resume " + sid, self.calls()[1])

    def test_the_screens_opening_prompt_is_the_chats_prompt_and_the_harness_notes_are_not_the_conversation(self):
        sid, _ = dfs_chat.claim("W1")
        t = Path(dfs_chat.dfs_context.transcript_path(sid, "claude"))
        t.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            {"type": "user", "isMeta": True, "message": {"role": "user", "content": "<local-command-caveat>x</local-command-caveat>"}},
            {"type": "user", "message": {"role": "user", "content": "Read .dfs/ROADMAP.md and task W1's parts. Discuss task W1 with the author."}},
            {"type": "assistant", "message": {"id": "a1", "role": "assistant", "content": [{"type": "text", "text": "Here is where it stands."}]}},
            {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": "x"}]}},
            {"type": "user", "message": {"role": "user", "content": "What next?"}},
            {"type": "queue-operation"},
        ]
        t.write_text("".join(json.dumps(l) + "\n" for l in lines))
        self.assertEqual([(m["role"], m["text"]) for m in self.chats.state("W1")["messages"]],
                         [("prompt", "Read .dfs/ROADMAP.md and task W1's parts. Discuss task W1 with the author."),
                          ("agent", "Here is where it stands."), ("you", "What next?")])

    def codex_rollout(self, sid, records):
        """A codex rollout as codex-cli 0.162.0 writes one: an envelope per line, the
        conversation in `item_completed` events. Only the ids and the words are made up."""
        os.environ.pop("CODEX_HOME", None)
        d = self.root / "home" / ".codex" / "sessions" / "2026" / "10" / "16"
        d.mkdir(parents=True, exist_ok=True)
        (d / ("rollout-2026-10-16T10-30-15-%s.jsonl" % sid)).write_text("".join(json.dumps(r) + "\n" for r in records))

    def test_a_codex_conversation_is_read_from_its_rollout(self):
        sid = "01a14443-2085-7d12-8fb4-d7b6245af0c1"
        def said(kind, text, i):
            block = {"type": "text", "text": text, "text_elements": []} if kind == "UserMessage" else {"type": "Text", "text": text}
            return {"type": "event_msg", "payload": {"type": "item_completed", "thread_id": sid, "turn_id": "t%d" % i,
                                                     "item": {"type": kind, "id": "i%d" % i, "content": [block]}}}
        self.codex_rollout(sid, [
            {"type": "session_meta", "payload": {"id": sid}},
            {"type": "response_item", "payload": {"type": "message", "role": "developer",
                                                  "content": [{"type": "input_text", "text": "<permissions instructions>"}]}},
            {"type": "response_item", "payload": {"type": "message", "role": "user",
                                                  "content": [{"type": "input_text", "text": "<environment_context>x</environment_context>"}]}},
            {"type": "response_item", "payload": {"type": "message", "role": "user",
                                                  "content": [{"type": "input_text", "text": "You are talking with the author about task W1. The author writes: how is it?"}]}},
            said("UserMessage", "You are talking with the author about task W1. The author writes: how is it?", 1),
            said("AgentMessage", "Let me read the tree.", 2),
            {"type": "event_msg", "payload": {"type": "item_completed", "item": {"type": "CommandExecution", "command": ["cat", "x"]}}},
            said("AgentMessage", "It is open at W1.2.", 3),
            {"type": "response_item", "payload": {"type": "message", "role": "assistant",
                                                  "content": [{"type": "output_text", "text": "It is open at W1.2."}]}},
            said("UserMessage", "and next?", 4),
            said("AgentMessage", "W1.3.", 5),
        ])
        self.chats.save_sid("W1", sid, "codex")
        st = self.chats.state("W1")
        self.assertEqual(st["agent"], "codex")
        self.assertEqual(talk(st["messages"]),
                         [("you", "how is it?"), ("agent", "Let me read the tree."), ("agent", "It is open at W1.2."),
                          ("you", "and next?"), ("agent", "W1.3.")])
        self.assertEqual([(c["role"], c["last"]) for c in self.chats.list() if c["scope"] == "W1"], [("agent", "W1.3.")], "the list shows its last words")
        self.assertEqual([c["agent"] for c in self.chats.list() if c["scope"] == "W1"], ["codex"])   # the page's list names it

    def test_a_conversation_keeps_its_agent_and_a_new_one_takes_the_screens(self):
        Path(dfs_chat.agent_file()).parent.mkdir(parents=True, exist_ok=True)
        Path(dfs_chat.agent_file()).write_text("codex\n")
        self.assertEqual(self.chats.agent("W1"), "codex")             # nothing begun: x's choice
        self.chats.path("W1").parent.mkdir(parents=True, exist_ok=True)
        self.chats.path("W1").write_text(json.dumps(dict(sid="s-old")))
        self.assertEqual(self.chats.agent("W1"), "claude")            # a record from before the agent was kept
        self.chats.save_sid("W1", "s-new", "claude")
        self.assertEqual(self.chats.agent("W1"), "claude")            # x says codex; the conversation is claude's
        self.chats.save_sid("W1", "s-new", "codex")
        with self.assertRaises(ValueError):
            dfs_chat.claim("W1")                                      # the screen's claude cannot resume codex's session

    def use_codex(self):
        Path(dfs_chat.agent_file()).parent.mkdir(parents=True, exist_ok=True)
        Path(dfs_chat.agent_file()).write_text("codex\n")

    def test_a_codex_turn_is_answered_kept_and_resumed_by_the_id_codex_made(self):
        self.use_codex()
        self.chats.send("W1", "Where is the work?")
        st = self.settle("W1")
        self.assertEqual(talk(st["messages"]), [("you", "Where is the work?"), ("agent", "I read it. Fine.")])
        rec = json.loads(self.chats.path("W1").read_text())
        self.assertEqual(rec["agent"], "codex")
        self.assertTrue(rec["sid"].startswith("01a14447-"), "the id is the one codex printed, not one chosen here")
        self.chats.send("W1", "-and then?")
        st = self.settle("W1")
        first, first_in, second, second_in = self.calls()
        self.assertEqual(first, "exec --json --dangerously-bypass-approvals-and-sandbox -")
        self.assertIn("The author writes: Where is the work?", first_in)
        self.assertEqual(second, "exec resume --json --dangerously-bypass-approvals-and-sandbox %s -" % rec["sid"])
        self.assertEqual(second_in, "stdin: -and then?", "a message that starts with a dash is the prompt, not a flag")
        self.assertEqual([m["text"] for m in st["messages"] if m["role"] == "you"], ["Where is the work?", "-and then?"])

    def test_a_failed_codex_turn_says_why_and_leaves_no_conversation(self):
        self.use_codex()
        os.environ["CHAT_STUB_FAIL"] = "1"
        self.chats.send("W1", "hi")
        st = self.settle("W1")
        self.assertEqual([m["role"] for m in st["messages"]], ["you", "error", "error"])
        self.assertIn("not logged in", st["messages"][1]["text"])
        self.assertIn("no record of the message", st["messages"][-1]["text"])      # no session was recorded to hold it
        self.assertFalse(self.chats.path("W1").exists())

    def test_the_screens_codex_chat_makes_its_opening_turn_then_resumes_the_session_the_page_reads(self):
        self.use_codex()
        self.assertEqual(dfs_chat.claim("W1", "codex"), ("", False), "codex has no id to name for a new conversation")
        self.assertFalse(self.chats.path("W1").exists())
        run = lambda **env: subprocess.run([str(HERE / "run.sh"), "--codex", "--chat", "W1"], cwd=self.root, text=True,
                                           capture_output=True, env=dict(os.environ, CHAT_SHARE="1", **env))
        r = run()
        self.assertEqual(r.returncode, 0, r.stderr)
        rec = json.loads(self.chats.path("W1").read_text())
        self.assertEqual(rec["agent"], "codex")
        opening, opening_in, interactive = self.calls()
        self.assertEqual(opening, "exec --json --dangerously-bypass-approvals-and-sandbox -")
        self.assertIn("Discuss task W1 with the author", opening_in)
        self.assertEqual(interactive, "resume %s --dangerously-bypass-approvals-and-sandbox" % rec["sid"])
        self.assertEqual(self.chats.state("W1")["messages"][-1]["text"], "I read it. Fine.")
        # opened again: the conversation exists, so it is resumed and no new opening turn runs
        sid, resume = dfs_chat.claim("W1", "codex")
        self.assertEqual((sid, resume), (rec["sid"], True))
        r = run(CHAT_SID=sid, CHAT_RESUME="1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls()[3:], ["resume %s --dangerously-bypass-approvals-and-sandbox" % sid])
        with self.assertRaises(ValueError):
            dfs_chat.claim("W1", "claude")      # claude cannot resume codex's session

    def test_a_codex_stream_is_read_to_the_one_line_a_turn_is_read_from(self):
        ok = dfs_chat.codex_result(['{"type":"thread.started","thread_id":"t1"}', "not json",
                                    '{"type":"item.completed","item":{"type":"agent_message","text":"a"}}',
                                    '{"type":"item.completed","item":{"type":"command_execution"}}',
                                    '{"type":"item.completed","item":{"type":"agent_message","text":"b"}}',
                                    '{"type":"turn.completed"}'])
        self.assertEqual((ok["session_id"], ok["is_error"], ok["result"]), ("t1", False, "b"))
        bad = dfs_chat.codex_result(['{"type":"thread.started","thread_id":"t1"}', '{"type":"turn.started"}',
                                     '{"type":"turn.failed","error":{"message":"rate limited"}}'])
        self.assertEqual((bad["is_error"], bad["result"]), (True, "rate limited"))
        died = dfs_chat.codex_result([], "kept")
        self.assertEqual((died["session_id"], died["is_error"], died["result"]), ("kept", True, ""))

    def use_opencode(self):
        Path(dfs_chat.agent_file()).parent.mkdir(parents=True, exist_ok=True)
        Path(dfs_chat.agent_file()).write_text("opencode\n")

    def test_an_opencode_conversation_is_read_from_its_store_without_its_tools_and_notes(self):
        sid = "ses_abc"
        self.assertFalse(dfs_chat.has_transcript(sid, "opencode"))
        self.assertEqual(dfs_chat.transcript_messages(sid, "opencode"), [])        # no store at all
        subprocess.run([str(self.opencode), "run", "--session", sid], input="You are talking with the author about task W1. The author writes: hello",
                       text=True, capture_output=True, check=True, env=dict(os.environ))
        db = sqlite3.connect(self.root / "home" / ".local" / "share" / "opencode" / "opencode.db")
        db.execute("insert into session_message values ('msg_9000', ?, 'assistant', 99, 1, 1, ?)", (sid, json.dumps({"content": [{"type": "text", "text": "opencode's own note", "synthetic": True}]})))
        db.commit()
        db.close()
        self.assertTrue(dfs_chat.has_transcript(sid, "opencode"))
        self.assertEqual(dfs_chat.transcript_messages(sid, "opencode"),
                         [dict(role="prompt", text="You are talking with the author about task W1."), dict(role="you", text="hello"), dict(role="agent", text="Reading.\nI read it. Fine.")])
        self.assertAlmostEqual(dfs_chat.transcript_mtime(sid, "opencode"), time.time(), delta=60)

    def test_an_opencode_message_stored_twice_with_no_answer_between_is_read_once(self):
        sid = "ses_dup"
        subprocess.run([str(self.opencode), "run", "--session", sid], input="hello", text=True, capture_output=True, check=True, env=dict(os.environ))
        db = sqlite3.connect(self.root / "home" / ".local" / "share" / "opencode" / "opencode.db")
        row = lambda mid, kind, seq, data: db.execute("insert into session_message values (?, ?, ?, ?, 1, 1, ?)", (mid, sid, kind, seq, json.dumps(data)))
        row("msg_9001", "user", 100, {"text": "again", "files": []})     # a crashed attempt stored it ...
        row("msg_9002", "user", 101, {"text": "again", "files": []})     # ... and the attempt run after it stored it too
        row("msg_9003", "assistant", 102, {"content": [{"type": "tool", "name": "read"}]})      # an answer with no words
        row("msg_9004", "user", 103, {"text": "again", "files": []})     # asked again after an answer: a second message
        db.commit()
        db.close()
        self.assertEqual([(m["role"], m["text"]) for m in dfs_chat.transcript_messages(sid, "opencode") if m["role"] == "you"],
                         [("you", "hello"), ("you", "again"), ("you", "again")])

    def test_the_same_words_sent_again_after_a_turn_that_stored_no_answer_are_shown_once(self):
        # A turn that failed or was stopped stores the user's message and an `idle` marker, no answer. The rows
        # cannot be told from a crash retry's, so the page shows the resent words once: pinned here, not a surprise.
        sid = "ses_resent"
        subprocess.run([str(self.opencode), "run", "--session", sid], input="first", text=True, capture_output=True, check=True, env=dict(os.environ))
        db = sqlite3.connect(self.root / "home" / ".local" / "share" / "opencode" / "opencode.db")
        row = lambda mid, kind, seq, data: db.execute("insert into session_message values (?, ?, ?, ?, 1, 1, ?)", (mid, sid, kind, seq, json.dumps(data)))
        row("msg_9101", "user", 100, {"text": "retry me", "files": []})
        row("msg_9102", "idle", 101, {"outcome": "failed"})              # the turn ended with no answer
        row("msg_9103", "user", 102, {"text": "retry me", "files": []})   # the author sends the same words again
        db.commit()
        db.close()
        self.assertEqual([m["text"] for m in dfs_chat.transcript_messages(sid, "opencode") if m["role"] == "you"], ["first", "retry me"])

    def test_an_opencode_turn_is_answered_kept_and_resumed_by_the_id_opencode_made(self):
        self.use_opencode()
        self.chats.send("W1", "Where is the work?")
        st = self.settle("W1")
        self.assertEqual(talk(st["messages"]), [("you", "Where is the work?"), ("agent", "Reading.\nI read it. Fine.")])
        rec = json.loads(self.chats.path("W1").read_text())
        self.assertEqual(rec["agent"], "opencode")
        self.assertTrue(rec["sid"].startswith("ses_"), "the id is the one opencode printed, not one chosen here")
        self.chats.send("W1", "-and then?")
        st = self.settle("W1")
        first, first_in, second, second_in = self.calls()
        self.assertEqual(first, "run --standalone --format json --auto")
        self.assertIn("The author writes: Where is the work?", first_in)
        self.assertEqual(second, "run --standalone --format json --auto --session %s" % rec["sid"])
        self.assertEqual(second_in, "stdin: -and then?", "the message goes in on stdin: opencode quotes one given as an argument")
        self.assertEqual([m["text"] for m in st["messages"] if m["role"] == "you"], ["Where is the work?", "-and then?"])

    def test_a_failed_opencode_turn_says_why_and_keeps_the_session_it_named(self):
        self.use_opencode()
        os.environ["CHAT_STUB_FAIL"] = "1"
        self.chats.send("W1", "hi")
        st = self.settle("W1")
        self.assertEqual([m["role"] for m in st["messages"]], ["you", "error"])
        self.assertIn("not logged in", st["messages"][1]["text"])
        self.assertEqual(self.chats.sid("W1"), "ses_x", "opencode named a session before it failed: the message is in it, so it is kept")
        self.assertEqual(len([c for c in self.calls() if c.startswith("run ")]), 1, "a failure that is not a crash at start is not run again")

    def test_an_opencode_run_that_crashed_before_its_turn_began_is_run_again_once_and__once(self):
        self.use_opencode()
        os.environ["CHAT_STUB_CRASH_ONCE"] = str(self.root / "crashed")
        self.addCleanup(os.environ.pop, "CHAT_STUB_CRASH_ONCE", None)
        self.chats.send("W1", "hi")
        st = self.settle("W1")
        self.assertEqual([m["role"] for m in st["messages"]], ["prompt", "you", "agent"], "%s %s" % (st["messages"], self.calls()))
        self.assertEqual(len([c for c in self.calls() if c.startswith("run ")]), 2, "run again after the crash, and no more")

    def test_an_opencode_run_whose_server_exited_before_it_was_ready_is_run_again_once_and_once(self):
        self.use_opencode()
        os.environ["CHAT_STUB_NOT_READY_ONCE"] = str(self.root / "notready")
        self.addCleanup(os.environ.pop, "CHAT_STUB_NOT_READY_ONCE", None)
        self.chats.send("W1", "hi")
        st = self.settle("W1")
        self.assertEqual([m["role"] for m in st["messages"]], ["prompt", "you", "agent"], "%s %s" % (st["messages"], self.calls()))
        self.assertEqual(len([c for c in self.calls() if c.startswith("run ")]), 2, "run again after the server went, and no more")

    def test_an_opencode_turn_that_is_stopped_leaves_none_of_its_stream_files_behind(self):
        self.use_opencode()
        tmp = self.root / "tmp"
        tmp.mkdir()
        os.environ["TMPDIR"] = str(tmp)
        self.addCleanup(os.environ.pop, "TMPDIR", None)
        os.environ["CHAT_STUB_SLEEP"] = "60"
        self.addCleanup(os.environ.pop, "CHAT_STUB_SLEEP", None)
        self.log.write_text("")
        self.chats.send("W1", "a long one")
        end = time.time() + 10
        while "started" not in self.log.read_text() and time.time() < end:
            time.sleep(0.05)
        self.assertEqual(len(list(tmp.iterdir())), 2, "the turn keeps its stream and its stderr in two files while it runs")
        self.chats.interrupt("W1")
        self.settle("W1")
        end = time.time() + 10
        while list(tmp.iterdir()) and time.time() < end:
            time.sleep(0.05)
        self.assertEqual(list(tmp.iterdir()), [])

    def test_an_opencode_turn_whose_answer_was_stored_before_the_crash_is_not_run_again(self):
        self.use_opencode()
        self.chats.send("W1", "first")
        self.settle("W1")
        os.environ["CHAT_STUB_CRASH_AFTER_ANSWER"] = str(self.root / "crashed")
        self.addCleanup(os.environ.pop, "CHAT_STUB_CRASH_AFTER_ANSWER", None)
        self.chats.send("W1", "second")
        st = self.settle("W1")
        self.assertEqual(len([c for c in self.calls() if c.startswith("run ")]), 2, "the second turn was run once: its answer was in the store")
        self.assertEqual([m["text"] for m in st["messages"] if m["role"] == "you"], ["first", "second"])
        self.assertEqual([m["role"] for m in st["messages"]][-3:], ["you", "agent", "error"], "the answer is there, and the page says the run ended in an error")

    def test_an_opencode_store_that_could_not_be_read_before_the_turn_does_not_hide_a_crash_that_needs_a_retry(self):
        self.use_opencode()
        db = Path(os.environ["HOME"]) / ".local" / "share" / "opencode" / "opencode.db"
        db.parent.mkdir(parents=True)
        db.write_text("not a database")
        self.assertIsNone(dfs_chat.opencode_answers("ses_a"), "a store that is there and cannot be read is not a store with no answers")
        self.log.write_text("")
        # the store is unreadable before the run; the run stores its answer, then its server crashes ("Transport:")
        r = subprocess.run([str(HERE / "run.sh"), "--opencode", "--chat-turn", "W1"], cwd=self.root, input="again", text=True,
                           capture_output=True, env=dict(os.environ, CHAT_SID="ses_a", CHAT_RESUME="1", CHAT_STUB_HEAL="1",
                                                         CHAT_STUB_CRASH_AFTER_ANSWER=str(self.root / "crashed")))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len([c for c in self.calls() if c.startswith("run ")]), 2, "the read before the run said nothing, so the run is run again")

    def test_the_screens_opencode_chat_makes_its_opening_turn_then_resumes_the_session_the_page_reads(self):
        self.use_opencode()
        self.assertEqual(dfs_chat.claim("W1", "opencode"), ("", False), "opencode has no id to name for a new conversation")
        run = lambda **env: subprocess.run([str(HERE / "run.sh"), "--opencode", "--chat", "W1"], cwd=self.root, text=True,
                                           capture_output=True, env=dict(os.environ, CHAT_SHARE="1", **env))
        r = run()
        self.assertEqual(r.returncode, 0, r.stderr)
        rec = json.loads(self.chats.path("W1").read_text())
        self.assertEqual(rec["agent"], "opencode")
        opening, opening_in, interactive = self.calls()
        self.assertEqual(opening, "run --standalone --format json --auto")
        self.assertIn("Discuss task W1 with the author", opening_in)
        self.assertEqual(interactive, "--standalone --session %s --auto" % rec["sid"])
        self.assertEqual(self.chats.state("W1")["messages"][-1]["text"], "Reading.\nI read it. Fine.")
        sid, resume = dfs_chat.claim("W1", "opencode")
        self.assertEqual((sid, resume), (rec["sid"], True))
        r = run(CHAT_SID=sid, CHAT_RESUME="1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls()[3:], ["--standalone --session %s --auto" % sid])

    def test_an_opencode_stream_is_read_to_the_one_line_a_turn_is_read_from(self):
        step = lambda kind, **p: json.dumps({"type": kind, "sessionID": "ses_1", "part": p})
        ok = dfs_chat.opencode_result([step("step_start"), step("text", text="before the tool"), step("tool_use", tool="bash"),
                                       step("step_finish", reason="tool-calls"), "not json", step("step_start"),
                                       step("text", text="the answer"), step("step_finish", reason="stop")])
        self.assertEqual((ok["session_id"], ok["is_error"], ok["result"]), ("ses_1", False, "the answer"))
        bad = dfs_chat.opencode_result([step("step_start"), json.dumps({"type": "error", "sessionID": "ses_1", "error": {
            "name": "APIError", "data": {"message": "rate limited", "statusCode": 429}}})])
        self.assertEqual((bad["is_error"], bad["result"]), (True, "rate limited"))
        cut = dfs_chat.opencode_result([step("step_start"), step("text", text="no step_finish came")])      # opencode 2.1.1 exits first
        self.assertEqual((cut["is_error"], cut["result"]), (False, "no step_finish came"))
        half = dfs_chat.opencode_result([step("step_start"), step("text", text="half an ans"), json.dumps({
            "type": "error", "sessionID": "ses_1", "error": {"name": "UnknownError", "data": {"message": "Transport: closed"}}})])
        self.assertEqual((half["is_error"], half["result"]), (True, "Transport: closed"))     # words before an error are not an answer
        mid_tool = dfs_chat.opencode_result([step("step_start"), step("text", text="reading"), step("step_finish", reason="tool-calls")])
        self.assertTrue(mid_tool["is_error"])
        died = dfs_chat.opencode_result([], "kept")
        self.assertEqual((died["session_id"], died["is_error"], died["result"]), ("kept", True, ""))

    def use_kiro(self):
        Path(dfs_chat.agent_file()).parent.mkdir(parents=True, exist_ok=True)
        Path(dfs_chat.agent_file()).write_text("kiro\n")

    def test_a_kiro_conversation_is_read_from_its_session_files_without_its_tools(self):
        sid = "sess_abc"
        self.assertFalse(dfs_chat.has_transcript(sid, "kiro"))
        self.assertEqual(dfs_chat.transcript_messages(sid, "kiro"), [])           # no sessions at all
        subprocess.run([str(self.kiro), "chat", "--v3", "--output-format", "stream-json", "--resume-id", sid, "--",
                        "You are talking with the author about task W1. The author writes: hello"],
                       text=True, capture_output=True, check=True, env=dict(os.environ))
        self.assertTrue(dfs_chat.has_transcript(sid, "kiro"))
        self.assertEqual(dfs_chat.transcript_messages(sid, "kiro"),
                         [dict(role="prompt", text="You are talking with the author about task W1."), dict(role="you", text="hello"), dict(role="agent", text="Let me look."), dict(role="agent", text="I read it. Fine.")])
        self.assertAlmostEqual(dfs_chat.transcript_mtime(sid, "kiro"), time.time(), delta=60)
        self.assertIsNone(dfs_chat.kiro_messages("../../etc"), "an id is a name, not a path")

    def test_the_words_of_a_real_kiro_session_are_its_user_and_assistant_messages(self):
        # fixtures/kiro/messages.jsonl is a real kiro-cli 2.27.1 session (a turn that used a tool,
        # then a resumed one) less its session_start line, the system prompt.
        words = [w for line in (FIXTURES / "messages.jsonl").read_text().splitlines() for w in dfs_chat.kiro_turns(json.loads(line))]
        self.assertEqual([(role, text) for role, text, _ in words],
                         [("you", "please use a tool to list the folder"), ("agent", "Let me look. "), ("agent", "It has one file."),
                          ("you", "-and then?"), ("agent", "It has one file.")],
                         "tool calls and results, turn markers and kiro's notes are not words")
        self.assertEqual(len({key for _, _, key in words}), 5, "each message has the id kiro gave it")
        read = dfs_chat.kiro_turns
        said = lambda **p: {"id": "m", "payload": dict(type="assistant", content="x", **p)}
        self.assertEqual(read(said(operationType="Reasoning")), [], "reasoning is not said")
        self.assertEqual(read({"id": "m", "payload": {"type": "user", "content": "n", "_meta": {"kiro": {"syntheticUserMessageReason": "r"}}}}), [])
        self.assertEqual(read({"id": "m", "payload": {"type": "user", "content": "h", "source": "hook"}}), [])

    def test_a_kiro_that_cannot_reach_its_model_says_so_and_keeps_the_session_it_made(self):
        self.use_kiro()
        os.environ["CHAT_STUB_NO_MODEL"] = "1"
        self.addCleanup(os.environ.pop, "CHAT_STUB_NO_MODEL", None)
        self.chats.send("W1", "hi")
        st = self.settle("W1")
        self.assertEqual([m["role"] for m in st["messages"]], ["prompt", "you", "error"])
        self.assertIn("could not load the available models", st["messages"][2]["text"])
        self.assertTrue(self.chats.sid("W1").startswith("sess_"), "kiro named its session before it failed: the message is in it, so it is kept")

    def test_a_kiro_turn_is_answered_kept_and_resumed_by_the_id_kiro_made(self):
        self.use_kiro()
        self.chats.send("W1", "Where is the work?")
        st = self.settle("W1")
        self.assertEqual(talk(st["messages"]),
                         [("you", "Where is the work?"), ("agent", "Let me look."), ("agent", "I read it. Fine.")])
        rec = json.loads(self.chats.path("W1").read_text())
        self.assertEqual(rec["agent"], "kiro")
        self.assertTrue(rec["sid"].startswith("sess_"), "the id is the one kiro printed, not one chosen here")
        self.chats.send("W1", "-and then?")
        st = self.settle("W1")
        first, first_prompt, second, second_prompt = self.calls()
        agent = dfs_inbox.kiro_agent_for(str(self.chats.box("W1")))      # the chat's own agent, over its box
        self.assertEqual(first, "chat --v3 --output-format stream-json --agent %s --no-interactive --trust-all-tools -- %s" % (agent, first_prompt[len("prompt: "):]))
        self.assertIn("The author writes: Where is the work?", first_prompt)
        self.assertEqual(second, "chat --v3 --output-format stream-json --agent %s --no-interactive --trust-all-tools --resume-id %s -- -and then?" % (agent, rec["sid"]))
        self.assertEqual(second_prompt, "prompt: -and then?", "`--` keeps a message that starts with a dash from being a flag")
        self.assertEqual([m["text"] for m in st["messages"] if m["role"] == "you"], ["Where is the work?", "-and then?"])

    def test_starting_a_kiro_chat_over_takes_back_its_agent_file_and_leaves_the_others(self):
        self.use_kiro()
        self.chats.send("W1", "hi")
        self.settle("W1")
        keep = dfs_inbox.install_kiro_agent(str(self.root), "/x/chat/W2/inbox", dfs_inbox.kiro_agent_for("/x/chat/W2/inbox"))
        mine = self.root / ".kiro" / "agents" / (dfs_inbox.kiro_agent_for(str(self.chats.box("W1"))) + ".json")
        self.assertTrue(mine.exists())
        self.chats.clear("W1")
        self.assertFalse(mine.exists(), "its agent file goes with the chat")
        self.assertTrue(os.path.exists(keep), "another chat's stays")
        exclude = subprocess.run(["git", "-C", str(self.root), "rev-parse", "--git-path", "info/exclude"],
                                 capture_output=True, text=True, check=True).stdout.strip()
        text = (self.root / exclude).read_text()
        self.assertNotIn(mine.name, text)
        self.assertIn(os.path.basename(keep), text)

    def test_a_kiro_turn_whose_agent_file_cannot_be_written_fails_with_that_reason_and_is_not_run(self):
        self.use_kiro()
        (self.root / ".kiro").write_text("a file where the agents directory should go\n")
        self.chats.send("W1", "hi")
        st = self.settle("W1")
        self.assertEqual([m["role"] for m in st["messages"] if m["role"] != "you"][0:1], ["error"])
        self.assertIn("could not write the kiro inbox agent", "\n".join(m["text"] for m in st["messages"] if m["role"] == "error"))
        self.assertFalse(self.log.exists(), "kiro was not started with an empty `--agent`")

    def test_the_inbox_is_not_in_the_environment_of_the_agent_a_chat_turn_starts(self):
        for use in (lambda: None, self.use_kiro):
            use()
            self.chats.send("W1", "hi")
            self.settle("W1")
            self.assertTrue(self.log.exists(), "the stub ran")
            self.assertFalse(Path(str(self.log) + ".env").exists(), "the agent's environment held CHAT_INBOX")
            self.chats.clear("W1")
            self.log.unlink()

    def test_a_scope_that_would_name_another_scopes_chat_file_is_refused(self):
        for scope in ("W1.json", "W1.log", "project.json"):
            self.assertFalse(dfs_chat.SCOPE.fullmatch(scope), scope)
            with self.assertRaises(ValueError):
                self.chats.check(scope)
        self.assertTrue(dfs_chat.SCOPE.fullmatch("W1@fx") and dfs_chat.SCOPE.fullmatch("W1"))

    def a_kiro_chat(self):
        self.use_kiro()
        self.chats.send("W1", "hello")
        self.settle("W1")
        return self.chats.sid("W1")

    def test_a_kiro_chat_is_compacted_by_a_summary_in_a_new_session_and_the_earlier_messages_stay(self):
        old = self.a_kiro_chat()
        before = self.chats.state("W1")
        self.assertEqual((before["compact"], before["compact_by"], before["context"]["percent"]), (True, "summary", 10))
        os.environ["CHAT_STUB_SAY"] = "The plan is X."
        self.chats.compact("W1")
        st = self.settle("W1")
        new = self.chats.sid("W1")
        self.assertNotEqual(new, old, "the chat is on a new session")
        self.assertEqual([p["sid"] for p in self.chats.prior("W1")], [old])
        asked = "\n".join(self.calls()).split("prompt: ")[1:]      # what each turn was told
        self.assertTrue(asked[-2].startswith(dfs_chat.SUMMARY_ASK), "the first turn asks the old session for its summary")
        self.assertIn("The author writes: " + dfs_chat.SEEDED, asked[-1], "the second begins the new session, framed as the page frames a first message")
        self.assertIn("The plan is X.", asked[-1], "from the summary the old session wrote")
        self.assertEqual(st["context"]["percent"], 10, "the new session starts small: the old one had 20 once it was asked")
        self.assertLess(st["context"]["percent"], 20)
        roles = [(m["role"], m["text"][:12]) for m in st["messages"]]
        self.assertEqual(roles[:3], [("you", "hello"), ("agent", "Let me look."), ("agent", "I read it. F")], "what was said before still shows")
        self.assertIn(("agent", "I read it. T"), roles, "the old session's summary is among them")
        self.assertEqual(st["messages"][st["earlier"] - 1]["role"], "note", "and a note says where the agent's memory ends")
        self.assertEqual([m["role"] for m in st["messages"][st["earlier"]:]], ["prompt", "prompt", "agent", "agent"], "the new session: the page's framing, the seeded summary, and the agent's answer")
        self.assertNotIn("error", [m["role"] for m in st["messages"]])
        self.assertFalse(st["busy"])
        self.chats.send("W1", "next")      # and the chat goes on in the new session
        st = self.settle("W1")
        self.assertEqual(self.chats.sid("W1"), new)
        self.assertEqual([m["text"] for m in st["messages"] if m["role"] == "you"], ["hello", "next"], "the seeded summary is not the author's message")

    def test_a_prior_row_is_kept_once_and_the_list_shows_the_last_words_the_chat_view_shows_after_a_compaction(self):
        old = self.a_kiro_chat()
        os.environ["CHAT_STUB_SAY"] = "The plan is X."
        self.chats.compact("W1")
        self.settle("W1")
        new = self.chats.sid("W1")
        with self.chats.lock:      # a server that died between the turns left the current session in `prior`: the next compaction adds it again
            self.chats.set_prior("W1", self.chats.prior("W1") + [dict(sid=new, agent="kiro")] + [dict(sid=new, agent="kiro")])
        self.assertEqual([p["sid"] for p in self.chats.prior("W1")], [old, new], "a session is listed once")
        st = self.chats.state("W1")
        shown = [m for m in st["messages"] if m["role"] not in ("prompt", "note")]
        listed = [c for c in self.chats.list() if c["scope"] == "W1"][0]
        self.assertEqual((listed["role"], listed["last"]), (shown[-1]["role"], shown[-1]["text"][:160]), "the list shows the last words the chat view shows")

    def test_a_summary_over_the_cap_loses_its_middle_and_says_so(self):
        self.use_kiro()
        os.environ["CHAT_STUB_SAY"] = "START " + "x" * (dfs_chat.SUMMARY_CAP * 2) + " END-TODO"
        self.chats.send("W1", "hello")
        self.settle("W1")
        asked = dfs_chat.SUMMARY_ASK
        with mock.patch.object(dfs_chat, "transcript_messages", return_value=[
                dict(role="prompt", text=asked), dict(role="agent", text=os.environ["CHAT_STUB_SAY"])]):
            got = self.chats.summary_of(self.chats.sid("W1"), "kiro")
        self.assertLessEqual(len(got), dfs_chat.SUMMARY_CAP)
        self.assertTrue(got.startswith("START") and got.endswith("END-TODO"), "both ends are kept")
        self.assertIn("the middle of the summary was cut", got)

    def test_nothing_is_sent_to_a_chat_while_it_is_compacted_and_a_failed_compaction_leaves_it_as_it_was(self):
        old = self.a_kiro_chat()
        before = self.chats.state("W1")["messages"]
        os.environ["CHAT_STUB_SLEEP"] = "60"
        self.chats.compact("W1")
        self.started()
        with self.assertRaises(ValueError):
            self.chats.send("W1", "while it summarises")
        with self.assertRaises(ValueError):
            self.chats.compact("W1")
        self.end_turns()                    # the author presses Stop on the first turn
        os.environ.pop("CHAT_STUB_SLEEP")
        st = self.settle("W1")
        self.assertEqual(self.chats.sid("W1"), old)
        self.assertEqual(self.chats.prior("W1"), [])
        self.assertFalse(self.chats.compacting)
        self.assertEqual([m["text"] for m in st["messages"][:len(before)]], [m["text"] for m in before])
        os.environ["CHAT_STUB_FAIL"] = "1"
        self.chats.compact("W1")
        st = self.settle("W1")
        self.assertEqual((self.chats.sid("W1"), self.chats.prior("W1")), (old, []), "a failed summary changes nothing")
        self.assertIn("error", [m["role"] for m in st["messages"]])
        os.environ.pop("CHAT_STUB_FAIL")
        self.chats.send("W1", "still here")
        self.settle("W1")
        self.assertEqual(self.chats.sid("W1"), old)

    def test_two_compactions_asked_at_once_start_one_and_a_session_with_no_conversation_is_not_compacted(self):
        old = self.a_kiro_chat()
        os.environ["CHAT_STUB_SLEEP"] = "60"
        self.chats.compact("W1")
        self.started()
        with self.assertRaises(ValueError):
            self.chats.compact_by_summary("W1", "kiro")     # a second request that passed `compact`'s check before the first took the lock
        self.end_turns()
        os.environ.pop("CHAT_STUB_SLEEP")
        self.settle("W1")
        self.chats.save_sid("W1", "01a14447-0000-7000-8000-000000000002", "claude")      # a session the screen made and nobody spoke in
        calls = len(self.calls())
        with self.assertRaises(ValueError) as e:
            self.chats.compact("W1")
        self.assertIn("nothing to compact", str(e.exception))
        self.assertEqual(len(self.calls()), calls, "no turn was started")

    def test_the_steering_messages_wait_for_the_end_of_a_compaction_not_its_first_turn(self):
        self.a_kiro_chat()
        real = dfs_chat.Chats.unread
        seen = []
        def unread(chats, scope, stopped, error, sid, agent):
            seen.append(scope in chats.compacting)
            return real(chats, scope, stopped, error, sid, agent)
        with mock.patch.object(dfs_chat.Chats, "unread", unread):
            self.chats.compact("W1")
            self.settle("W1")
        self.assertEqual(seen, [True], "only the second turn's end looks for them, and then the chat is still compacting")

    def test_a_summary_that_holds_the_authors_phrase_is_shown_whole_as_the_tools_prompt(self):
        summary = "Earlier The author writes: a plan\nand more"
        row = ("you", "framing\n\nThe author writes: " + dfs_chat.SEEDED + summary, "k1")
        with mock.patch.object(dfs_chat, "turns", lambda sid, agent: [row]):
            got = dfs_chat.transcript_messages("s", "kiro")
        self.assertEqual([m["role"] for m in got], ["prompt", "prompt"])
        self.assertEqual(got[1]["text"], (dfs_chat.SEEDED + summary).strip())

    def test_a_new_session_that_does_not_begin_puts_the_chat_back_on_the_old_one(self):
        old = self.a_kiro_chat()
        real = dfs_chat.Chats.turn
        def turn(chats, scope, message, sid, opening=False, agent="claude", keep=False):
            if message.startswith(dfs_chat.SEEDED):
                os.environ["CHAT_STUB_FAIL"] = "1"      # the second turn fails: kiro is not reachable any more
            return real(chats, scope, message, sid, opening, agent, keep)
        with mock.patch.object(dfs_chat.Chats, "turn", turn):
            self.chats.compact("W1")
            st = self.settle("W1")
        self.assertEqual((self.chats.sid("W1"), self.chats.prior("W1")), (old, []))
        self.assertTrue(any("not compacted" in m["text"] for m in st["messages"] if m["role"] == "error"), st["messages"])
        self.assertEqual([m["text"] for m in st["messages"] if m["role"] == "you"], ["hello"])

    def test_a_failed_kiro_turn_says_why_and_leaves_no_conversation(self):
        self.use_kiro()
        os.environ["CHAT_STUB_FAIL"] = "1"
        self.chats.send("W1", "hi")
        st = self.settle("W1")
        self.assertEqual([m["role"] for m in st["messages"]], ["you", "error", "error"])
        self.assertIn("Not logged in", st["messages"][1]["text"])
        self.assertIn("no record of the message", st["messages"][-1]["text"])      # no session was recorded to hold it
        self.assertFalse(self.chats.path("W1").exists())

    def test_the_screens_kiro_chat_makes_its_opening_turn_then_resumes_the_session_the_page_reads(self):
        self.use_kiro()
        self.assertEqual(dfs_chat.claim("W1", "kiro"), ("", False), "kiro has no id to name for a new conversation")
        run = lambda **env: subprocess.run([str(HERE / "run.sh"), "--kiro", "--chat", "W1"], cwd=self.root, text=True,
                                           capture_output=True, env=dict(os.environ, CHAT_SHARE="1", **env))
        r = run()
        self.assertEqual(r.returncode, 0, r.stderr)
        rec = json.loads(self.chats.path("W1").read_text())
        self.assertEqual(rec["agent"], "kiro")
        opening, opening_prompt, interactive = self.calls()
        self.assertIn("--output-format stream-json --no-interactive", opening)
        self.assertIn("Discuss task W1 with the author", opening_prompt)
        self.assertEqual(interactive, "chat --v3 --resume-id %s --trust-all-tools" % rec["sid"])
        self.assertEqual(self.chats.state("W1")["messages"][-1]["text"], "I read it. Fine.")
        sid, resume = dfs_chat.claim("W1", "kiro")
        self.assertEqual((sid, resume), (rec["sid"], True))
        r = run(CHAT_SID=sid, CHAT_RESUME="1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls()[3:], ["chat --v3 --resume-id %s --trust-all-tools" % sid])

    def test_a_real_kiro_stream_is_read_to_the_one_line_a_turn_is_read_from(self):
        lines = lambda name: (FIXTURES / name).read_text().split("\n")
        sid = "sess_f50c96cf-19c1-437c-a19a-74ae279f2da5"
        ok = dfs_chat.kiro_result(lines("turn-with-a-tool.stream.jsonl"))
        self.assertEqual((ok["session_id"], ok["is_error"], ok["result"]), (sid, False, "Let me look. It has one file."))
        resumed = dfs_chat.kiro_result(lines("resumed-turn.stream.jsonl"))
        self.assertEqual((resumed["session_id"], resumed["is_error"], resumed["result"]), (sid, False, "It has one file."))
        chunks = dfs_chat.kiro_result([l for l in lines("turn-with-a-tool.stream.jsonl") if '"runFinished"' not in l])
        self.assertEqual((chunks["is_error"], chunks["result"]), (False, "It has one file."),
                         "without a final text the answer is what was said since the last tool call")
        out = dfs_chat.kiro_result(lines("not-logged-in.stream.jsonl"))
        self.assertEqual((out["session_id"], out["is_error"]), ("", True))
        self.assertTrue(out["result"].startswith("Not logged in."), out["result"])
        down = dfs_chat.kiro_result(lines("model-unavailable.stream.jsonl"))
        self.assertEqual((down["is_error"], down["session_id"].startswith("sess_")), (True, True))
        self.assertIn("could not load the available models", down["result"])
        # the `kiro-cli` wrapper, logged out, tries a browser instead: its spinner and escapes are not the reason
        login = dfs_chat.kiro_result((FIXTURES / "browser-login.output").read_text().split("\n"), "kept")
        self.assertEqual((login["session_id"], login["is_error"]), ("kept", True))
        self.assertTrue(login["result"].startswith("Failed to open browser for authentication."), repr(login["result"]))
        self.assertNotIn("\x1b", login["result"])
        self.assertEqual(dfs_chat.kiro_result([])["result"], "the turn ended without an answer")

    def test_the_screens_chat_env_names_what_the_agent_can_share(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("dfs_tui", HERE / "tui.py")
        tui = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tui)
        ui = object.__new__(tui.UI)
        ui.agent = "claude"
        env = ui.chat_env("W1")
        self.assertTrue(env["CHAT_SID"])
        self.assertNotIn("CHAT_SHARE", env)
        self.chats.path("W1").unlink()
        ui.agent = "codex"
        env = ui.chat_env("W1")
        self.assertNotIn("CHAT_SID", env)                    # codex makes the id; run.sh records it
        self.assertEqual(env["CHAT_SHARE"], "1")
        ui.agent = "opencode"
        env = ui.chat_env("W1")
        self.assertNotIn("CHAT_SID", env)                    # opencode makes the id too
        self.assertEqual(env["CHAT_SHARE"], "1")
        ui.agent = "kiro"
        env = ui.chat_env("W1")
        self.assertNotIn("CHAT_SID", env)                    # and kiro
        self.assertEqual(env["CHAT_SHARE"], "1")
        ui.agent = "someagent"
        self.assertIsNone(ui.chat_env("W1"))                 # one with no chat here

    def test_the_screens_chat_runs_the_conversations_agent_not_what_x_names_now(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("dfs_tui", HERE / "tui.py")
        tui = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tui)
        started = []
        class Host:
            def ensure(s, scope, make, agent="claude"):
                argv, env, cwd = make()
                started.append((scope, argv, env, agent))
                return s
            def send(s, text):
                started.append(("sent", text))
                return True
        ui = object.__new__(tui.UI)
        ui.chat_host = Host()
        ui.agent = "claude"
        sid, _ = dfs_chat.claim("W1")                        # a claude conversation, begun
        ui.agent = "codex"                                   # then `x` names another agent
        self.assertEqual(ui.chat_agent("W1"), "claude")
        self.assertEqual(ui.chat_agent("W2"), "codex")       # nothing begun there: `x` decides
        ui.start_chat("W1")
        scope, argv, env, agent = started[-1]
        self.assertEqual(agent, "claude")
        self.assertNotIn("--codex", argv)
        self.assertEqual(env.get("CHAT_SID"), sid)           # the page's session, not a new one
        self.assertNotIn("CHAT_SHARE", env)
        # the page's message reaches that chat while the agents differ
        self.assertTrue(tui.UiWorker(ui).chat_send("W1", "hello"))
        self.assertEqual(started[-1], ("sent", "hello"))
        # and a codex conversation stays codex's when the screen's agent is claude
        self.chats.save_sid("W3", "thread-1", "codex")
        ui.agent = "claude"
        self.assertEqual(ui.chat_agent("W3"), "codex")
        ui.start_chat("W3")
        self.assertEqual((started[-1][3], "--codex" in started[-1][1]), ("codex", True))

    def test_the_screens_worker_presses_the_answer_keys_into_the_live_relay_and_the_headless_one_refuses(self):
        import importlib.util
        import work
        spec = importlib.util.spec_from_file_location("dfs_tui", HERE / "tui.py")
        tui = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tui)
        pressed = []

        class Relay:
            def answer(s, keys): pressed.append(keys); return True
        class Host:
            def get(s, scope): return Relay() if scope == "W1" else None
        ui = object.__new__(tui.UI)
        ui.chat_host = Host()
        worker = tui.UiWorker(ui)
        self.assertTrue(worker.chat_answer("W1", [b"\r"]))
        self.assertEqual(pressed, [[b"\r"]])
        self.assertFalse(worker.chat_answer("W2", [b"\r"]), "no chat open there")
        self.assertFalse(work.HeadlessWork().chat_answer("W1", [b"\r"]))

    def screen_serving(self, agent):
        """A page whose chats live on a screen (tui.UI with a real ChatHost, run.sh as the chat) under `agent`."""
        import importlib.util
        import ptyrelay
        import work
        spec = importlib.util.spec_from_file_location("dfs_tui", HERE / "tui.py")
        tui = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tui)
        for mod, name, value in ((work, "RUNNER", str(HERE / "run.sh")), (tui, "ROOT", str(self.root))):
            self.addCleanup(setattr, mod, name, getattr(mod, name))
            setattr(mod, name, value)
        ui = object.__new__(tui.UI)
        ui.agent = agent
        ui.chat_host = ptyrelay.ChatHost()
        self.hosts.append(ui.chat_host)
        return dfs_chat.Chats(worker=lambda: tui.UiWorker(ui))

    def wait_for(self, chats, scope, ok, timeout=15):
        end = time.time() + timeout
        while time.time() < end:
            st = chats.state(scope)
            if ok(st):
                return st
            time.sleep(0.1)
        self.fail("the page never showed it: %r" % chats.state(scope)["messages"])

    def test_a_message_the_screens_chat_never_typed_because_its_opening_turn_failed_says_why(self):
        for agent in ("codex", "opencode", "kiro"):
            with self.subTest(agent=agent):
                chats = self.screen_serving(agent)
                os.environ["CHAT_STUB_FAIL"] = "1"
                chats.send("W1", "hello there")
                st = self.wait_for(chats, "W1", lambda st: any(m["role"] == "error" for m in st["messages"]))
                self.assertEqual([m["role"] for m in st["messages"]], ["error"])      # the message was not sent
                self.assertIn("the opening turn failed", st["messages"][0]["text"])
                self.assertIn("not logged in", st["messages"][0]["text"].lower())
                self.assertIn("the screen's chat ended", self.record("W1"))
                self.assertEqual([m["role"] for m in chats.state("W1")["messages"]], ["error"], "said once, kept until the next message")
                os.environ.pop("CHAT_STUB_FAIL")
                chats.send("W1", "and again")       # the chat is started afresh and the note goes
                st = self.wait_for(chats, "W1", lambda st: any(m["role"] == "you" for m in st["messages"]))
                self.assertNotIn("error", [m["role"] for m in st["messages"]])
                chats.clear("W1")

    def test_a_turn_records_the_agent_with_the_session(self):
        self.chats.send("W1", "hello")
        self.settle("W1")
        self.assertEqual(json.loads(self.chats.path("W1").read_text())["agent"], "claude")

    def test_it_will_not_send_while_the_screens_chat_is_open_on_the_session(self):
        sid, _ = dfs_chat.claim("W1")
        # a bash under the screen's name, not sleep: a multicall sleep (nix coreutils) refuses to run as
        # "claude", and without the "; :" bash would exec the sleep and lose the name
        screen = subprocess.Popen(["bash", "-c", 'exec -a "claude --session-id %s" bash -c "sleep 30; :"' % sid])
        try:
            time.sleep(0.3)
            self.assertTrue(self.chats.state("W1")["elsewhere"])
            with self.assertRaises(ValueError) as cm:
                self.chats.send("W1", "hi")
            self.assertIn("another terminal has this conversation open", str(cm.exception))
            self.assertIn("message refused, another terminal has session", self.record("W1"))
        finally:
            screen.kill()
            screen.wait()
        time.sleep(0.2)
        self.assertFalse(self.chats.state("W1")["elsewhere"])

    def test_the_pages_message_is_typed_into_the_screens_live_chat(self):
        class Screen:
            has_screen = True
            def __init__(s): s.typed, s.opened, s.live, s.closed, s.talking = [], [], False, [], False
            def chat_live(s, scope): return s.live
            def chat_active(s, scope): return s.talking
            def chat_close(s, scope, why=""): s.closed.append(scope)
            def chat_open(s, scope): s.opened.append(scope); return True
            def chat_send(s, scope, text):
                if not s.live: return False
                s.typed.append((scope, text)); return True
        screen = Screen()
        chats = dfs_chat.Chats(worker=lambda: screen)
        # opening on the page opens it on the screen
        st = chats.open("W1", summary=True)
        self.assertEqual(screen.opened, ["W1"])
        self.assertTrue(st["screen"])
        self.assertFalse(st["live"])
        # not open there yet: the page's own turn runs, in the one session
        chats.send("W1", "first")
        end = time.time() + 20
        while chats.state("W1")["busy"] and time.time() < end:
            time.sleep(0.05)
        self.assertEqual(screen.typed, [])
        self.assertEqual(len(self.calls()), 1)
        # open there: the message is typed in, no second agent starts, and it shows at once
        screen.live = True
        sid, _ = dfs_chat.claim("W1")
        proc = subprocess.Popen(["bash", "-c", 'exec -a "claude --session-id %s" sleep 30' % sid])
        try:
            time.sleep(0.3)
            st = chats.send("W1", "second")
            self.assertEqual(screen.typed, [("W1", "second")])
            self.assertEqual(len(self.calls()), 1)
            self.assertTrue(st["live"])
            self.assertFalse(st["elsewhere"])           # the screen's own claude is not "elsewhere"
            self.assertEqual(st["messages"][-1], dict(role="you", text="second"))
        finally:
            proc.kill()
            proc.wait()

    def test_a_message_can_steer_the_screens_chat_while_it_answers(self):
        class Screen:
            has_screen = True
            def __init__(s): s.typed, s.talking = [], False
            def chat_live(s, scope): return True
            def chat_active(s, scope): return s.talking
            def chat_send(s, scope, text): s.typed.append((scope, text)); return True
        screen = Screen()
        chats = dfs_chat.Chats(worker=lambda: screen)
        st = chats.state("W1")
        self.assertEqual((st["busy"], st["steer"]), (False, False), "idle: an ordinary send")
        screen.talking = True
        st = chats.state("W1")
        self.assertEqual((st["busy"], st["steer"]), (True, True), "answering in the background: the page may steer it")
        st = chats.send("W1", "use the other file")
        self.assertEqual(screen.typed, [("W1", "use the other file")], "typed into the agent that is answering")
        self.assertEqual(st["messages"][-1], dict(role="you", text="use the other file"))

    def screens_live_chat(self, said=()):
        """A conversation the screen's chat has open, with `said` already in its claude transcript;
        what the page sends is typed in, and the test writes what claude records."""
        class Screen:
            has_screen = True
            def chat_live(s, scope): return True
            def chat_active(s, scope): return False
            def chat_send(s, scope, text): return True
        chats = dfs_chat.Chats(worker=lambda: Screen())
        sid = "5e55a0b1-0000-4000-8000-000000000001"
        chats.save_sid("W1", sid, "claude")
        path = self.root / "home" / ".claude" / "projects" / "p" / (sid + ".jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)

        def record(*turns):
            with open(path, "a") as f:
                for role, text in turns:
                    f.write(json.dumps({"type": "user", "message": {"role": "user", "content": text}} if role == "you" else
                                       {"type": "assistant", "message": {"id": "msg_%d" % f.tell(), "role": "assistant",
                                                                         "content": [{"type": "text", "text": text}]}}) + "\n")
        record(*said)
        return chats, record

    def asked_chat(self, live=True, agent_asks=True, answer=True):
        """A chat on a fake screen, whose claude has asked two questions (a pick-one and a multiple-choice) as its last message."""
        class Screen:
            has_screen = True
            def __init__(s): s.pressed = []
            def chat_live(s, scope): return live
            def chat_active(s, scope): return False
            def chat_answer(s, scope, keys): s.pressed.append(keys); return answer
        screen = Screen()
        chats = dfs_chat.Chats(worker=lambda: screen)
        sid = "5e55a0b1-0000-4000-8000-000000000002"
        chats.save_sid("W1", sid, "claude")
        path = self.root / "home" / ".claude" / "projects" / "p" / (sid + ".jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        ask = {"questions": [{"question": "Which colour?", "header": "Colour", "multiSelect": False,
                              "options": [{"label": "Red", "description": "warm"}, {"label": "Blue", "description": "cool"}]},
                             {"question": "Which fruits?", "header": "Fruit", "multiSelect": True,
                              "options": [{"label": "Apple", "description": "a"}, {"label": "Pear", "description": "p"}]}]}
        recs = [{"type": "user", "message": {"role": "user", "content": "ask me"}},
                {"type": "assistant", "message": {"id": "m1", "role": "assistant", "content": (
                    [{"type": "tool_use", "id": "t1", "name": "AskUserQuestion", "input": ask}] if agent_asks else [{"type": "text", "text": "Hello."}])}}]
        path.write_text("".join(json.dumps(r) + "\n" for r in recs))
        return chats, screen

    def test_the_pages_answers_to_claudes_question_dialog_are_pressed_into_the_screens_chat_as_keys(self):
        import ptyrelay
        chats, screen = self.asked_chat()
        answers = [{"other": "Teal"}, {"pick": [1, 0]}]
        st = chats.answer("W1", answers)
        self.assertEqual(screen.pressed, [ptyrelay.claude_answer_keys(
            [dict(multi=False, options=[{"label": "Red"}, {"label": "Blue"}]), dict(multi=True, options=[{"label": "Apple"}, {"label": "Pear"}])], answers)])
        self.assertEqual(st["messages"][-1]["role"], "agent", "nothing is shown as said until claude records the tool's result")
        self.assertIn("answer to 2 question(s) sent as", self.record("W1"))

    def test_a_question_answered_once_is_not_pressed_again_until_the_transcript_moves_on(self):
        chats, screen = self.asked_chat()
        answers = [{"pick": [1]}, {"pick": [0]}]
        st = chats.state("W1")
        self.assertNotIn("answered", st["messages"][-1])
        chats.answer("W1", answers)
        with self.assertRaises(ValueError) as cm:               # a reload, a second tab or a double tap
            chats.answer("W1", answers)
        self.assertIn("already answered", str(cm.exception))
        self.assertEqual(len(screen.pressed), 1, "the second call pressed nothing")
        self.assertTrue(chats.state("W1")["messages"][-1]["answered"], "the card is told, so it shows a note and no form")
        path = next((self.root / "home" / ".claude" / "projects" / "p").glob("*.jsonl"))
        with path.open("a") as f:           # claude records the result and goes on, then asks again
            f.write(json.dumps({"type": "user", "message": {"role": "user", "content": "Red"}}) + "\n")
            f.write(json.dumps({"type": "assistant", "message": {"id": "m2", "role": "assistant", "content": [
                {"type": "tool_use", "id": "t2", "name": "AskUserQuestion", "input": {"questions": [
                    {"question": "Which size?", "header": "Size", "multiSelect": False, "options": [{"label": "S"}, {"label": "L"}]}]}}]}}) + "\n")
        self.assertNotIn("answered", chats.state("W1")["messages"][-1])
        chats.answer("W1", [{"pick": [0]}])
        self.assertEqual(len(screen.pressed), 2, "the next question is answered")

    def test_an_answer_the_screen_refuses_is_not_remembered_as_given(self):
        chats, screen = self.asked_chat(answer=False)
        for _ in range(2):
            with self.assertRaises(ValueError) as cm:
                chats.answer("W1", [{"pick": [0]}, {"pick": [0]}])
            self.assertIn("dialog is not on the screen", str(cm.exception))
        self.assertEqual(len(screen.pressed), 2, "both were tried: the first was not taken as pressed")

    def test_an_answer_that_has_no_dialog_to_go_to_presses_no_key(self):
        refused = (
            ("not a claude chat", lambda c: c.save_sid("W1", "x1", "codex"), {}, "claude chat answers"),
            ("not on the screen", None, dict(live=False), "not open on the screen"),
            ("the screen refuses", None, dict(answer=False), "dialog is not on the screen"),
            ("no question is waiting", None, dict(agent_asks=False), "not waiting for an answer"))
        for name, change, kw, why in refused:
            with self.subTest(name):
                chats, screen = self.asked_chat(**kw)
                if change:
                    change(chats)
                with self.assertRaises(ValueError) as cm:
                    chats.answer("W1", [{"pick": [0]}, {"pick": [0]}])
                self.assertIn(why, str(cm.exception))
                if name != "the screen refuses":
                    self.assertEqual(screen.pressed, [])
        chats, screen = self.asked_chat()
        for answers in (None, [], [{"pick": [0]}], [{"pick": [5]}, {"pick": [0]}], [{"pick": [0]}, {"other": " "}], [{"pick": [0]}, {"pick": []}]):
            with self.subTest(answers=answers), self.assertRaises(ValueError):
                chats.answer("W1", answers)
        self.assertEqual(screen.pressed, [], "an answer that does not fit its question presses no key")

    def test_a_reply_shows_when_claude_recorded_the_message_merged_with_one_it_never_submitted(self):
        # as on 2026-10-19: "Continue" was typed into a fresh claude and not submitted, so the next
        # message went in with it, and the page showed the next one unanswered below the reply
        chats, record = self.screens_live_chat([("you", "hi"), ("agent", "Hello.")])
        chats.send("W1", "Continue")
        st = chats.send("W1", "Do all three as separate tasks")
        self.assertEqual(st["messages"][-1], dict(role="you", text="Do all three as separate tasks"))   # shown at once
        record(("you", "ContinueDo all three as separate tasks"), ("agent", "I created the three tasks."))
        st = chats.state("W1")
        self.assertEqual(st["messages"][-2:], [dict(role="you", text="ContinueDo all three as separate tasks"),
                                               dict(role="agent", text="I created the three tasks.")])
        self.assertEqual(len(st["messages"]), 4)

    def test_a_reply_of_several_messages_read_only_after_it_ended_shows(self):
        # the page was closed while it answered: the message is further back than the last three
        chats, record = self.screens_live_chat([("you", "hi"), ("agent", "Hello.")])
        chats.send("W1", "look into it")
        record(("you", "look into it"), ("agent", "Reading."), ("agent", "Running the tests."),
               ("agent", "Two fail."), ("agent", "Both are fixed."))
        st = chats.state("W1")
        self.assertEqual(st["messages"][-1], dict(role="agent", text="Both are fixed."))
        self.assertEqual([m["text"] for m in st["messages"] if m["role"] == "you"], ["hi", "look into it"])

    def test_the_same_message_sent_again_shows_until_it_is_recorded_again(self):
        chats, record = self.screens_live_chat([("you", "yes"), ("agent", "Done.")])
        st = chats.send("W1", "yes")
        self.assertEqual(st["messages"][-1], dict(role="you", text="yes"))
        self.assertEqual(len(st["messages"]), 3)
        record(("you", "yes"), ("agent", "Done again."))
        st = chats.state("W1")
        self.assertEqual([m["text"] for m in st["messages"]], ["yes", "Done.", "yes", "Done again."])

    def test_a_message_sent_before_an_earlier_one_is_recorded_stays_shown_until_it_is_recorded(self):
        # sent while the screen's chat is starting: claude records the first and starts on it, and takes
        # the second only when it is done
        chats, record = self.screens_live_chat([("you", "hi"), ("agent", "Hello.")])
        chats.send("W1", "first")
        chats.send("W1", "second")
        record(("you", "first"), ("agent", "Working on the first."))
        st = chats.state("W1")
        self.assertEqual([m["text"] for m in st["messages"]], ["hi", "Hello.", "first", "Working on the first.", "second"])
        record(("agent", "The first is done."), ("you", "second"), ("agent", "Working on the second."))
        st = chats.state("W1")
        self.assertEqual([m["text"] for m in st["messages"]],
                         ["hi", "Hello.", "first", "Working on the first.", "The first is done.", "second", "Working on the second."])
        self.assertNotIn("W1", chats.pending)

    def test_two_messages_sent_in_a_row_both_clear_when_claude_recorded_them_apart(self):
        chats, record = self.screens_live_chat([("you", "hi"), ("agent", "Hello.")])
        chats.send("W1", "first")
        chats.send("W1", "second")
        record(("you", "first"), ("you", "second"), ("agent", "Both."))
        st = chats.state("W1")
        self.assertEqual([m["text"] for m in st["messages"]], ["hi", "Hello.", "first", "second", "Both."])

    def test_a_short_message_inside_an_earlier_ones_text_stays_shown_until_it_is_recorded(self):
        chats, record = self.screens_live_chat([("you", "hi"), ("agent", "Hello.")])
        chats.send("W1", "Can you look at it now")
        chats.send("W1", "no")
        record(("you", "Can you look at it now"), ("agent", "Working on it."))
        st = chats.state("W1")
        self.assertEqual([m["text"] for m in st["messages"]], ["hi", "Hello.", "Can you look at it now", "Working on it.", "no"])
        st = chats.state("W1")      # the page polls again before claude takes the second
        self.assertEqual([m["text"] for m in st["messages"]], ["hi", "Hello.", "Can you look at it now", "Working on it.", "no"])
        record(("you", "no"), ("agent", "Stopping."))
        st = chats.state("W1")
        self.assertEqual([m["text"] for m in st["messages"]][-2:], ["no", "Stopping."])
        self.assertNotIn("W1", chats.pending)

    def test_the_same_message_sent_twice_shows_twice_until_both_are_recorded(self):
        chats, record = self.screens_live_chat([("you", "hi"), ("agent", "Hello.")])
        chats.send("W1", "yes")
        chats.send("W1", "yes")
        record(("you", "yes"), ("agent", "Doing it."))
        st = chats.state("W1")
        self.assertEqual([m["text"] for m in st["messages"]], ["hi", "Hello.", "yes", "Doing it.", "yes"])
        st = chats.state("W1")      # the page polls again before claude takes the second
        self.assertEqual([m["text"] for m in st["messages"]], ["hi", "Hello.", "yes", "Doing it.", "yes"])
        record(("you", "yes"), ("agent", "Again."))
        st = chats.state("W1")
        self.assertEqual([m["text"] for m in st["messages"]].count("yes"), 2)
        self.assertEqual(st["messages"][-1], dict(role="agent", text="Again."))
        self.assertNotIn("W1", chats.pending)

    def test_stop_drops_only_the_messages_never_typed_from_what_the_page_shows(self):
        class Screen:
            has_screen = True
            def chat_live(s, scope): return True
            def chat_active(s, scope): return False
            def chat_send(s, scope, text): return True
            def chat_interrupt(s, scope): return 1      # the second was never typed; the first was
        chats = dfs_chat.Chats(worker=lambda: Screen())
        chats.send("W1", "typed")
        chats.send("W1", "not typed")
        st = chats.interrupt("W1")
        self.assertEqual([(m["role"], m["text"]) for m in st["messages"]],
                         [("you", "typed"), ("note", "Stopped before it answered.")])

    def test_the_chats_section_lists_every_conversation_newest_first(self):
        class Screen:
            has_screen = True
            live = {"W1"}
            talking = set()
            def chat_live(s, scope): return scope in s.live
            def chat_active(s, scope): return scope in s.talking
            def chat_close(s, scope, why=""): s.live.discard(scope)
            def chat_open(s, scope): return True
            def chat_send(s, scope, text): return False
        screen = Screen()
        chats = dfs_chat.Chats(worker=lambda: screen)
        self.assertEqual(chats.list(), [])                      # nothing said, nothing running elsewhere
        (self.root / ".dfs" / "items" / "W2.md").write_text("# W2 · other\n\n## Goal\n\nMore.\n")
        subprocess.run("git add -A && git -c user.name=t -c user.email=t@t commit -qm y", shell=True, cwd=self.root, check=True)
        chats.send("W1", "about one")
        self.settle_on(chats, "W1")
        time.sleep(1.1)
        chats.send("W2", "about two")
        self.settle_on(chats, "W2")
        rows = chats.list()
        self.assertEqual([r["scope"] for r in rows], ["W2", "W1"])
        self.assertEqual(rows[0]["role"], "agent")
        self.assertTrue(rows[0]["last"])
        self.assertTrue(rows[1]["live"] and not rows[0]["live"])
        screen.talking.add("W1")
        self.assertTrue([r for r in chats.list() if r["scope"] == "W1"][0]["busy"])
        # a new chat ends the agent running on it, and it leaves the list once it is empty
        screen.talking.clear()
        chats.clear("W1")
        self.assertNotIn("W1", screen.live)
        self.assertEqual([r["scope"] for r in chats.list()], ["W2"])

    def test_a_new_chat_opens_with_the_summary_of_assumptions_and_raises_and_an_old_one_does_not(self):
        import work as dfs_work
        chats = dfs_chat.Chats(worker=lambda: dfs_work.HeadlessWork())
        st = chats.open("W1", summary=True)
        self.assertFalse(st["screen"])
        self.settle_on(chats, "W1")
        self.assertEqual(len(self.calls()), 1)
        asked = self.calls()[0]
        for want in ("concise summary", "assumption", "raise", "refuted", "what would make it wrong"):
            self.assertIn(want, asked)
        st = chats.state("W1")
        self.assertEqual([m["role"] for m in st["messages"]], ["prompt", "agent"])    # the opening prompt is the tool's, not yours
        self.assertIn("concise summary", st["messages"][0]["text"])         # shown as it was asked
        chats.open("W1", summary=True)                                       # begun already: left as it is
        self.settle_on(chats, "W1")
        self.assertEqual(len(self.calls()), 1)
        chats.send("W1", "hi")
        self.settle_on(chats, "W1")
        self.assertEqual([m["role"] for m in chats.state("W1")["messages"]], ["prompt", "agent", "you", "agent"])
        self.assertNotIn("concise summary", self.calls()[1])                 # the second turn is just the message
        # a new chat is a new opening
        chats.clear("W1")
        chats.open("W1", summary=True)
        self.settle_on(chats, "W1")
        self.assertEqual(len(self.calls()), 3)

    def test_a_new_chat_starts_no_agent_until_the_author_writes_or_asks_for_the_summary(self):
        import work as dfs_work
        chats = dfs_chat.Chats(worker=lambda: dfs_work.HeadlessWork())
        st = chats.open("W1")
        time.sleep(0.5)
        self.assertEqual((st["messages"], st["busy"], self.log.exists()), ([], False, False), "opening a new chat runs nothing")
        self.assertEqual(chats.state("W1")["messages"], [])
        chats.send("W1", "hi there")
        self.settle_on(chats, "W1")
        self.assertEqual(len(self.calls()), 1)
        self.assertIn("You are talking with the author about task W1", self.calls()[0], "the first message carries the task framing")
        self.assertIn("hi there", self.calls()[0])
        self.assertNotIn("concise summary", self.calls()[0], "and no unasked summary")

    def test_asking_for_the_summary_on_a_chat_that_has_not_begun_runs_the_opening_once(self):
        import work as dfs_work
        chats = dfs_chat.Chats(worker=lambda: dfs_work.HeadlessWork())
        chats.open("W1")
        chats.open("W1", summary=True)
        self.settle_on(chats, "W1")
        self.assertEqual(len(self.calls()), 1)
        self.assertIn("concise summary", self.calls()[0])
        chats.open("W1", summary=True)      # begun: asking again does nothing
        self.settle_on(chats, "W1")
        self.assertEqual(len(self.calls()), 1)

    def test_the_projects_chat_opens_with_the_roadmap_not_a_task_tree(self):
        import work as dfs_work
        chats = dfs_chat.Chats(worker=lambda: dfs_work.HeadlessWork())
        chats.open("project", summary=True)
        self.settle_on(chats, "project")
        self.assertIn("summarising the roadmap", self.calls()[0])
        self.assertNotIn("assumption", self.calls()[0])

    def settle_on(self, chats, scope, timeout=20):
        end = time.time() + timeout
        while time.time() < end and chats.state(scope)["busy"]:
            time.sleep(0.05)

    def test_the_project_has_its_own_chat(self):
        self.chats.send("project", "how are we doing?")
        st = self.settle("project")
        self.assertIn("the project as a whole", self.calls()[0])
        self.assertIn("Agent extrapolation:", self.calls()[0], "the chat that drafts a Goal is told to mark its guesses (law L2)")
        self.assertIn("--by agent:<session>", self.calls()[0], "the chat is told to mark a text it writes for the author (law L3)")
        self.assertIn("approval of your text is logged and the text stays yours", self.calls()[0])
        self.assertEqual(self.chats.state("W1")["messages"], [])
        self.assertEqual(len(talk(st["messages"], "the project as a whole")), 2)

    def test_a_tasks_chat_is_told_to_mark_what_it_writes_for_the_author_and_to_quote_their_words(self):
        self.chats.send("W1", "hello")
        self.settle("W1")
        call = self.calls()[0]
        self.assertIn("--by agent:<session>", call, "an answer or correction the chat writes carries the agent mark (law L3)")
        self.assertIn('"-- <source>"', call, "the author's exact words go in as sourced quotes")
        self.assertIn("text with no mark is unknown and weighs as yours", call)

    def test_a_failed_turn_says_so_and_the_chat_can_go_on(self):
        os.environ["CHAT_STUB_FAIL"] = "1"
        self.chats.send("W1", "hello")
        st = self.settle("W1")
        self.assertEqual(st["messages"][-1]["role"], "error")
        self.assertIn("not logged in", st["messages"][-1]["text"])
        os.environ.pop("CHAT_STUB_FAIL")
        self.chats.send("W1", "again")
        st = self.settle("W1")
        self.assertEqual(st["messages"][-1]["role"], "agent")
        self.assertNotIn("error", [m["role"] for m in st["messages"]], "the error goes once the chat moves on")

    def test_a_turn_that_hits_a_usage_limit_says_so_as_the_backends_state_until_a_turn_is_answered(self):
        os.environ["CHAT_STUB_LIMIT"] = "You've hit your session limit · resets 3pm (UTC)"
        self.addCleanup(os.environ.pop, "CHAT_STUB_LIMIT", None)
        self.assertIsNone(self.chats.state("W1")["backend"])
        self.chats.send("W1", "hello")
        st = self.settle("W1")
        b = st["backend"]
        self.assertTrue(b["limit"])
        self.assertEqual((b["resets"], b["agent"]), ("resets 3pm (UTC)", "claude"))
        self.assertGreater(b["reset_at"], time.time())
        self.assertEqual(st["messages"][-1]["role"], "error")       # the agent's own words stay, beside the fact
        self.assertEqual(dfs_chat.Chats().state("W1")["backend"], b, "a restart keeps it")
        self.assertIn("hit a usage limit, resets 3pm (UTC)", self.record("W1"))
        # a message sent while it holds does not lift it: only an answer does
        self.chats.send("W1", "still there?")
        self.assertEqual(self.settle("W1")["backend"]["resets"], "resets 3pm (UTC)")
        os.environ.pop("CHAT_STUB_LIMIT")
        self.chats.send("W1", "again")
        st = self.settle("W1")
        self.assertIsNone(st["backend"])
        self.assertIn("agent", [m["role"] for m in st["messages"]])
        self.assertNotIn("error", [m["role"] for m in st["messages"]])
        self.assertIsNone(dfs_chat.Chats().state("W1")["backend"])

    def test_a_screen_chat_at_its_limit_menu_says_so_as_the_backends_state(self):
        at = time.time() + 3600
        class Screen:
            has_screen = True
            limit = dict(limit=True, resets="resets 5:20pm (UTC)", reset_at=at, at=time.time())
            def chat_live(s, scope): return True
            def chat_active(s, scope): return False
            def chat_limit(s, scope): return s.limit
        screen = Screen()
        chats = dfs_chat.Chats(worker=lambda: screen)
        b = chats.state("W1")["backend"]
        self.assertEqual((b["limit"], b["resets"], b["reset_at"], b["agent"]), (True, "resets 5:20pm (UTC)", at, "claude"))
        screen.limit = None         # the relay dropped the limit: a message was answered with no sign of it
        self.assertIsNone(chats.state("W1")["backend"])

    def test_a_limit_a_page_turn_saved_stands_over_the_screens_limit(self):
        class Screen:
            has_screen = True
            def chat_live(s, scope): return True
            def chat_active(s, scope): return False
            def chat_limit(s, scope): return dict(limit=True, resets="resets 5:20pm (UTC)", reset_at=time.time() + 3600, at=time.time())
        chats = dfs_chat.Chats(worker=lambda: Screen())
        chats.save_sid("W1", "s1", "claude")
        chats.set_backend("W1", dict(limit=True, resets="resets 9pm (UTC)", reset_at=time.time() + 7200, agent="claude", at=0))
        self.assertEqual(chats.state("W1")["backend"]["resets"], "resets 9pm (UTC)")

    def test_a_limit_is_dropped_once_its_reset_time_has_passed_and_another_failure_is_not_a_limit(self):
        self.chats.save_sid("W1", "s1", "claude")
        self.chats.set_backend("W1", dict(limit=True, resets="resets 3pm (UTC)", reset_at=time.time() - 1, agent="claude", at=0))
        self.assertIsNone(self.chats.state("W1")["backend"])
        self.chats.set_backend("W1", dict(limit=True, resets="", reset_at=None, agent="claude", at=0))
        self.assertTrue(self.chats.state("W1")["backend"]["limit"], "a reset not known stays until a turn goes by")
        self.assertEqual(self.chats.record("W1")["sid"], "s1")
        os.environ["CHAT_STUB_FAIL"] = "1"
        self.chats.send("W1", "hello")
        st = self.settle("W1")
        self.assertEqual(st["messages"][-1]["role"], "error")
        self.assertIsNone(st["backend"], "a turn that failed for another reason says the limit is not why")

    def test_a_limit_kept_for_one_agent_is_not_shown_once_the_chat_runs_under_another(self):
        self.use_codex()
        self.chats.set_backend("W1", dict(limit=True, resets="Try again at 5:59 PM", reset_at=time.time() + 600, agent="codex", at=0))
        self.assertEqual(self.chats.state("W1")["backend"]["agent"], "codex")      # no session yet: the screen's choice is codex
        Path(dfs_chat.agent_file()).write_text("claude\n")                         # the author switches (`x`)
        self.assertEqual(self.chats.agent("W1"), "claude")
        self.assertIsNone(self.chats.state("W1")["backend"])
        self.chats.set_backend("W1", dict(limit=True, resets="resets 3pm (UTC)", reset_at=time.time() + 600, agent="claude", at=0))
        self.assertEqual(self.chats.state("W1")["backend"]["agent"], "claude")     # a limit of the agent now in use still shows

    def page_turn_at_a_limit(self, use, agent, said):
        os.environ["CHAT_STUB_LIMIT"] = said
        self.addCleanup(os.environ.pop, "CHAT_STUB_LIMIT", None)
        use()
        self.chats.send("W1", "hi")
        st = self.settle("W1")
        self.assertTrue(st["backend"]["limit"])
        self.assertEqual(st["backend"]["agent"], agent)

    def test_an_opencode_page_turn_that_hits_a_usage_limit_sets_the_backend(self):
        self.page_turn_at_a_limit(self.use_opencode, "opencode", "You've hit your usage limit. Try again at 5:59 PM.")

    def test_a_kiro_page_turn_that_hits_a_usage_limit_sets_the_backend(self):
        self.page_turn_at_a_limit(self.use_kiro, "kiro", "The monthly usage limit has been reached")

    def test_claudes_result_line_is_read_for_a_limit_when_a_log_line_follows_it(self):
        result = '{"type":"result","is_error":true,"api_error_status":429,"result":"You\'ve hit your session limit \u00b7 resets 3pm (UTC)"}'
        self.assertEqual(dfs_chat.turn_limit("claude", result + "\nsome trailing log line\n", ""), (True, "resets 3pm (UTC)"))
        self.assertEqual(dfs_chat.turn_limit("claude", result, ""), (True, "resets 3pm (UTC)"))

    def test_a_codex_turn_that_hits_a_usage_limit_says_so(self):
        self.assertEqual(dfs_chat.turn_limit("codex", "", "You've hit your usage limit. Try again at 5:59 PM."), (True, "Try again at 5:59 PM"))
        self.assertTrue(dfs_chat.turn_limit("kiro", "", "The monthly usage limit has been reached")[0])
        self.assertFalse(dfs_chat.turn_limit("opencode", "", "Transport: Unable to connect")[0])
        self.assertFalse(dfs_chat.turn_limit("claude", "", "")[0])

    def record(self, scope):
        return (self.chats.path(scope).with_suffix(".log")).read_text()

    def test_a_turn_leaves_a_record_and_a_failed_one_keeps_its_reason_past_a_restart(self):
        self.chats.send("W1", "hello")
        self.settle("W1")
        log = self.record("W1")
        self.assertIn("turn: message, 5 characters, session (new)", log)
        self.assertIn("turn: answered after", log)
        os.environ["CHAT_STUB_FAIL"] = "1"
        self.chats.send("W1", "again")
        self.settle("W1")
        log = self.record("W1")
        self.assertIn("turn: FAILED after", log)
        self.assertIn("rc=1", log)
        self.assertIn("boom: not logged in", log)           # the reason is on disk, not only in `notes`
        self.assertIn("| ", log)

    def test_a_timed_out_turn_logs_what_the_agent_had_said(self):
        for k in ("TURN_TIMEOUT", "TURN_GRACE"):
            self.addCleanup(setattr, dfs_chat, k, getattr(dfs_chat, k))
        dfs_chat.TURN_TIMEOUT, dfs_chat.TURN_GRACE = 1, 1
        self.chats.argv = lambda: ["bash", "-c", "echo reading the roadmap; echo waiting on a dialog >&2; exec sleep 30", "x"]
        self.chats.send("W1", "hello")
        self.settle("W1")
        log = self.record("W1")
        self.assertIn("turn: FAILED after", log)
        self.assertIn("no answer in", log)
        self.assertIn("reading the roadmap", log)
        self.assertIn("waiting on a dialog", log)

    def test_a_turn_in_flight_reports_what_the_agent_is_on(self):
        sid = "5b1f0c9e-0000-4000-8000-000000000001"
        self.chats.save_sid("W1", sid, "claude")
        proj = self.root / "home" / ".claude" / "projects" / "p"
        proj.mkdir(parents=True)
        began = time.time()
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(began + 1))
        (proj / (sid + ".jsonl")).write_text(json.dumps({"type": "assistant", "timestamp": stamp, "message": {"content": [
            {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "make test"}}]}}) + "\n")
        self.assertIsNone(self.chats.state("W1")["activity"], "no turn answering: nothing to say")
        self.chats.busy["W1"] = began
        got = self.chats.state("W1")["activity"]
        self.chats.busy.clear()                      # no turn really runs: tearDown waits for the busy ones
        self.assertEqual((got["tool"], got["target"], got["calls"], got["running"]), ("Bash", "make test", 1, True))
        self.assertIn("quiet", got)

    def test_a_kiro_turn_in_flight_reports_its_tool_in_the_state_too(self):
        sid = "sess_5b1f0c9e"
        self.chats.save_sid("W1", sid, "kiro")
        began = time.time()
        d = self.root / "home" / ".kiro" / "sessions" / "b1" / sid
        d.mkdir(parents=True)
        (d / "messages.jsonl").write_text(json.dumps({"id": "t-call", "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(began + 1)),
            "payload": {"type": "tool_call", "toolCallId": "t", "toolName": "execute_bash", "args": {"command": "make test"}}}) + "\n")
        self.chats.busy["W1"] = began
        got = self.chats.state("W1")["activity"]
        self.chats.busy.clear()
        self.assertEqual((got["tool"], got["target"], got["calls"], got["running"]), ("execute_bash", "make test", 1, True))

    def test_a_refused_send_and_a_new_chat_are_recorded(self):
        self.addCleanup(setattr, dfs_chat, "STEERED", dfs_chat.STEERED)
        dfs_chat.STEERED = ()                                # an agent whose turn reads no inbox: a send during it is refused
        self.chats.save_sid("W1", "sess_x", "kiro")
        self.chats.busy["W1"] = time.time()
        with self.assertRaises(ValueError):
            self.chats.send("W1", "second")
        self.chats.busy.clear()
        self.assertIn("message refused, the last turn", self.record("W1"))
        self.chats.clear("W1")
        self.assertIn("page: new chat", self.record("W1"))

    def test_one_turn_at_a_time_and_clear_waits_for_it(self):
        os.environ["CHAT_STUB_SAY"] = "slowly"
        self.addCleanup(setattr, dfs_chat, "STEERED", dfs_chat.STEERED)
        dfs_chat.STEERED = ()                                # an agent whose turn reads no inbox: a send during it is refused
        self.chats.save_sid("W1", "sess_x", "kiro")
        self.chats.busy["W1"] = time.time()                  # a turn in flight
        with self.assertRaises(ValueError):
            self.chats.send("W1", "second")
        with self.assertRaises(ValueError):
            self.chats.clear("W1")
        self.chats.busy.clear()

    def test_a_message_sent_during_a_claude_turn_is_left_in_its_inbox_and_shown_as_waiting(self):
        self.chats.busy["W1"] = time.time()                  # a turn in flight
        st = self.chats.send("W1", "steer it")
        self.assertEqual([(m["text"], m["steer"]) for m in st["messages"] if m["role"] == "you"], [("steer it", "waiting")])
        self.assertTrue(st["steer"], "the page may send during this turn")
        self.assertEqual(len(os.listdir(self.chats.box("W1"))), 1)
        self.assertIn("left in the inbox of the turn answering", self.record("W1"))
        with self.assertRaises(ValueError):
            self.chats.clear("W1")
        self.chats.busy.clear()
        self.chats.clear("W1")
        self.assertFalse(self.chats.dir("W1").exists(), "a new chat starts with no steering messages")

    def test_a_codex_or_opencode_turn_is_given_the_chats_inbox_and_takes_a_message_while_it_answers(self):
        for agent in ("codex", "opencode"):
            with self.subTest(agent=agent):
                getattr(self, "use_" + agent)()
                self.log.write_text("")
                for f in ("stub.log.hooks", "stub.log.inbox"):
                    (self.root / f).unlink(missing_ok=True)
                os.environ["CHAT_STUB_SLEEP"] = "2"
                self.chats.send("W1", "first")
                end = time.time() + 10
                while "started" not in self.log.read_text() and time.time() < end:
                    time.sleep(0.05)
                st = self.chats.send("W1", "W141-STEER " + agent)
                self.assertTrue(st["steer"], "the page may send during this turn")
                self.assertEqual([m["steer"] for m in st["messages"] if m.get("steer")], ["waiting"])
                os.environ.pop("CHAT_STUB_SLEEP")
                self.settle("W1", 60)
                box = str(self.chats.box("W1"))
                if agent == "codex":        # the hooks are `-c` flags over this chat's box, ahead of `exec`
                    hooks = (self.root / "stub.log.hooks").read_text().splitlines()
                    self.assertTrue(hooks and all("inbox.py post" in h and "inbox.py stop" in h and box in h for h in hooks), hooks)
                else:                       # the plugin finds the box in DFS_INBOX
                    self.assertEqual(set((self.root / "stub.log.inbox").read_text().split()), {box})
                self.chats.clear("W1")

    def test_a_steering_message_the_turn_never_read_is_sent_as_the_next_turn_once(self):
        os.environ["CHAT_STUB_SLEEP"] = "2"                  # the stub reads no inbox
        self.chats.send("W1", "first")
        end = time.time() + 10
        while not (self.log.exists() and "started" in self.log.read_text()) and time.time() < end:
            time.sleep(0.05)
        self.chats.send("W1", "W141-LATE and this")
        os.environ.pop("CHAT_STUB_SLEEP")
        st = self.settle("W1", 40)
        turns = [c for c in self.calls() if c != "started"]
        self.assertEqual(len(turns), 2, turns)
        self.assertIn("--resume", turns[1])
        self.assertIn("W141-LATE and this", turns[1])
        self.assertEqual([m["text"] for m in st["messages"] if m["role"] == "you" and m["text"].startswith("W141-LATE")], ["W141-LATE and this"])
        self.assertEqual([m.get("steer") for m in st["messages"] if m["role"] == "you"], [None, None], "shown as a sent message, not a waiting steer")
        self.assertEqual(os.listdir(self.chats.box("W1")), [])

    def test_a_steering_message_a_stopped_turn_never_read_is_dropped(self):
        os.environ["CHAT_STUB_SLEEP"] = "60"
        self.chats.send("W1", "first")
        end = time.time() + 10
        while not (self.log.exists() and "started" in self.log.read_text()) and time.time() < end:
            time.sleep(0.05)
        self.chats.send("W1", "W141-DROP me")
        self.chats.interrupt("W1")
        st = self.settle("W1", 40)
        self.assertEqual(len([c for c in self.calls() if c != "started"]), 1)
        self.assertNotIn("W141-DROP me", [m["text"] for m in st["messages"] if m["role"] != "error"], "not sent as a message")
        self.assertEqual([m["text"] for m in st["messages"] if m["role"] == "error" and "W141-DROP me" in m["text"]].__len__(), 1,
                         "but its text stays in front of the author, in a note")
        self.assertEqual(os.listdir(self.chats.box("W1")), [])
        self.assertIn("never read and are dropped", self.record("W1"))

    def test_a_message_left_waiting_by_a_turn_a_restart_cut_off_is_not_handed_to_the_next_turn(self):
        self.chats.send("W1", "first")
        self.settle("W1")
        dfs_runs.post_message(str(self.chats.dir("W1")), "W141-STALE message")     # waiting, with no turn to read it
        self.chats.send("W1", "second")
        st = self.settle("W1")
        turns = self.calls()
        self.assertEqual(len(turns), 2, turns)
        self.assertNotIn("W141-STALE", turns[1])
        self.assertEqual(os.listdir(self.chats.box("W1")), [])
        self.assertEqual(len([m for m in st["messages"] if m["role"] == "error" and "W141-STALE message" in m["text"]]), 1,
                         "its text is in a note, not lost")

    def test_clear_starts_over(self):
        self.chats.send("W1", "hello")
        self.settle("W1")
        old = self.chats.sid("W1")
        self.assertEqual(self.chats.clear("W1")["messages"], [])
        self.chats.send("W1", "fresh")
        self.settle("W1")
        self.assertIn("--session-id", self.calls()[-1], "a new session, not a resume of the old one")
        self.assertNotEqual(self.chats.sid("W1"), old)

    def test_end_marks_the_chat_and_keeps_the_conversation(self):
        self.assertTrue(self.chats.state("W1")["ended"] is False)
        with self.assertRaises(ValueError):                      # nothing said yet: nothing to end
            self.chats.end("W1")
        self.chats.send("W1", "hello")
        self.settle("W1")
        old = self.chats.sid("W1")
        self.assertFalse(self.chats.list()[0]["ended"])
        st = self.chats.end("W1")
        self.assertTrue(st["ended"])
        self.assertTrue(self.chats.list()[0]["ended"])
        self.assertEqual(self.chats.sid("W1"), old, "the session stays, so it can be read and resumed")
        self.assertTrue([m for m in st["messages"] if m["role"] == "agent"])
        self.assertIn("page: chat archived", self.record("W1"))

    def test_another_chat_keeps_the_old_one_or_archives_it_as_asked(self):
        self.chats.send("W1", "hello")
        self.settle("W1")
        two = self.chats.add("W1")["scope"]
        self.assertEqual(two, "W1_2")
        self.assertFalse(self.chats.list()[0]["ended"], "by default the old chat stays in progress")
        three = self.chats.add("W1", archive_old=True)["scope"]
        self.assertEqual(three, "W1_3")
        self.assertTrue([c for c in self.chats.list() if c["scope"] == "W1"][0]["ended"], "archive_old archives the chat that had a conversation")
        self.assertNotIn(two, [c["scope"] for c in self.chats.list()], "a chat with nothing said is left alone (it is not listed)")

    def test_unarchive_takes_the_mark_off_and_keeps_the_conversation(self):
        self.chats.send("W1", "hello")
        self.settle("W1")
        with self.assertRaises(ValueError):                      # in progress: nothing to take off
            self.chats.unarchive("W1")
        old = self.chats.sid("W1")
        self.chats.end("W1")
        self.assertTrue(self.chats.list()[0]["ended"])
        st = self.chats.unarchive("W1")
        self.assertFalse(st["ended"])
        self.assertFalse(self.chats.list()[0]["ended"], "the list reads it as in progress again")
        self.assertEqual(self.chats.sid("W1"), old)
        self.assertTrue([m for m in st["messages"] if m["role"] == "agent"])
        self.assertNotIn("ended", self.chats.record("W1"))
        self.assertIn("page: chat unarchived", self.record("W1"))
        with self.assertRaises(ValueError):                      # and it cannot be done twice
            self.chats.unarchive("W1")

    def test_the_project_can_have_more_than_one_chat_in_progress(self):
        self.chats.send("project", "hello")
        self.settle("project")
        first = self.chats.sid("project")
        two = self.chats.add("project")["scope"]
        self.assertEqual(two, "project_2")
        self.chats.send(two, "and another")
        self.settle(two)
        three = self.chats.add("project")["scope"]
        self.assertEqual(three, "project_3", "a chat with a record is not handed out twice")
        self.assertEqual(self.chats.sid("project"), first, "the first chat keeps its conversation")
        self.assertNotEqual(self.chats.sid(two), first)
        rows = {c["scope"]: c["ended"] for c in self.chats.list()}
        self.assertEqual(rows, {"project": False, "project_2": False}, "both are in progress together (the empty third is not listed)")
        self.assertEqual(dfs_chat.task_of(two), "project")

    def test_another_project_chat_can_archive_the_ones_in_progress(self):
        self.chats.send("project", "hello")
        self.settle("project")
        two = self.chats.add("project", archive_old=True)["scope"]
        self.assertEqual(two, "project_2")
        self.assertTrue([c for c in self.chats.list() if c["scope"] == "project"][0]["ended"])

    def test_an_ended_project_chat_kept_as_project_2_is_not_taken_by_another_project_chat(self):
        self.chats.send("project", "hello")
        self.settle("project")
        self.chats.end("project")
        self.chats.open("project", fresh=True)      # the ended one moves to project_2
        self.assertEqual(self.chats.add("project")["scope"], "project_3")

    def test_chat_about_the_project_after_an_end_starts_a_new_chat(self):
        self.chats.send("project", "hello")
        self.settle("project")
        old = self.chats.sid("project")
        self.chats.end("project")
        self.chats.open("project")      # the ended row in the Chats list: the conversation is still there to read
        self.assertEqual(self.chats.sid("project"), old, "opening it without `fresh` leaves the ended conversation")
        self.assertTrue(self.chats.state("project")["ended"])
        self.chats.open("project", fresh=True)
        self.settle("project")
        self.assertNotEqual(self.chats.sid("project"), old, "the project button after an end starts over")
        self.assertFalse(self.chats.state("project")["ended"])
        self.assertIn("a new one starts", self.record("project_2"), "the log went with the chat it is about")

    def test_the_ended_project_chat_stays_in_the_archived_list_when_a_new_one_starts(self):
        self.chats.send("project", "hello")
        self.settle("project")
        old = self.chats.sid("project")
        self.chats.end("project")
        self.chats.open("project", fresh=True)
        self.chats.send("project", "again")
        self.settle("project")
        rows = {c["scope"]: c for c in self.chats.list()}
        self.assertEqual(sorted(rows), ["project", "project_2"])
        self.assertFalse(rows["project"]["ended"])
        self.assertTrue(rows["project_2"]["ended"], "the old project chat is still archived")
        self.assertEqual(self.chats.sid("project_2"), old)
        self.assertNotEqual(self.chats.sid("project"), old)
        self.assertIn("kept as project_2", self.record("project_2"))
        self.assertTrue([m for m in self.chats.state("project_2")["messages"] if m["role"] == "agent"], "it can still be read")
        self.chats.end("project")
        self.chats.open("project", fresh=True)      # a second round keeps the second chat too, under the next key
        self.chats.send("project", "third")
        self.settle("project")
        self.assertEqual(sorted(c["scope"] for c in self.chats.list()), ["project", "project_2", "project_3"])
        self.chats.send("project_2", "back again")      # an archived project chat is picked up like any other
        self.settle("project_2")
        self.assertFalse(self.chats.state("project_2")["ended"])

    def test_a_failed_move_of_the_ended_project_chat_puts_everything_back(self):
        self.chats.send("project", "hello")
        self.settle("project")
        old = self.chats.sid("project")
        self.chats.end("project")
        real = os.replace

        def fail_on_the_record(src, dst):
            if Path(dst).name == "project_2.json":
                raise OSError("disk full")
            return real(src, dst)
        with mock.patch.object(dfs_chat.os, "replace", fail_on_the_record):
            with self.assertRaises(OSError):
                self.chats.renew_ended("project")
        self.assertEqual(self.chats.sid("project"), old, "the record is where it was")
        self.assertTrue(self.chats.state("project")["ended"])
        self.assertTrue(self.chats.path("project").exists() and not self.chats.path("project_2").exists())
        self.assertTrue(self.chats.path("project").with_suffix(".log").exists() and not self.chats.path("project_2").with_suffix(".log").exists(), "the log is back too")
        self.chats.open("project", fresh=True)      # and the next press works
        self.assertEqual(self.chats.sid("project_2"), old)

    def test_chat_about_the_project_keeps_a_chat_that_was_not_ended_and_a_tasks_chat_after_an_end(self):
        self.chats.send("project", "hello")
        self.settle("project")
        old = self.chats.sid("project")
        self.assertFalse(self.chats.renew_ended("project"), "in progress: nothing to renew")
        self.assertEqual(self.chats.sid("project"), old)
        self.chats.send("W1", "hello")
        self.settle("W1")
        task = self.chats.sid("W1")
        self.chats.end("W1")
        self.assertFalse(self.chats.renew_ended("W1"))
        self.chats.open("W1", fresh=True)
        self.assertEqual(self.chats.sid("W1"), task, "a task's ended chat is resumed")

    def test_a_message_after_the_end_puts_the_chat_back_in_progress(self):
        self.chats.send("W1", "hello")
        self.settle("W1")
        self.chats.end("W1")
        rec = self.chats.record("W1")               # the end was longer ago than the slack
        rec["ended"] -= dfs_chat.ENDED_SLACK + 1.1
        self.chats.path("W1").write_text(json.dumps(rec))
        self.chats.send("W1", "more")
        self.settle("W1")
        self.assertFalse(self.chats.state("W1")["ended"])
        self.assertFalse(self.chats.list()[0]["ended"])
        self.assertEqual(self.chats.sid("W1"), self.chats.record("W1")["sid"])
        self.assertNotIn("ended", self.chats.record("W1"), "a message sent from the page takes the mark off")

    def test_end_waits_for_a_turn_and_closes_the_screens_agent(self):
        self.chats.send("W1", "hello")
        self.settle("W1")
        self.chats.busy["W1"] = time.time()
        with self.assertRaises(ValueError):
            self.chats.end("W1")
        self.chats.busy.clear()

        class Screen:
            has_screen = True
            closed = []
            def chat_live(s, scope): return False
            def chat_active(s, scope): return False
            def chat_close(s, scope, why=""): s.closed.append(scope)
        screen = Screen()
        chats = dfs_chat.Chats(worker=lambda: screen)
        chats.end("W1")
        self.assertEqual(screen.closed, ["W1"])

    def test_a_chat_open_in_another_terminal_is_not_ended_and_cannot_be_ended(self):
        self.chats.send("W1", "hello")
        self.settle("W1")
        sid = self.chats.sid("W1")
        # a process whose command line names claude and the session, as another terminal's chat does
        other = subprocess.Popen(["bash", "-c", 'exec -a "claude --resume %s" bash -c "sleep 30; :"' % sid])
        try:
            time.sleep(0.3)
            with self.assertRaises(ValueError) as cm:
                self.chats.end("W1")
            self.assertIn("another terminal has this conversation open", str(cm.exception))
            self.assertNotIn("ended", self.chats.record("W1"))
            self.assertIn("page: archive refused, another terminal has session", self.record("W1"))
        finally:
            other.kill()
            other.wait()
        time.sleep(0.2)
        self.chats.end("W1")
        self.assertTrue(self.chats.state("W1")["ended"])
        other = subprocess.Popen(["bash", "-c", 'exec -a "claude --resume %s" bash -c "sleep 30; :"' % sid])
        try:
            time.sleep(0.3)
            self.assertTrue(self.chats.state("W1")["elsewhere"])
            self.assertFalse(self.chats.state("W1")["ended"])
            self.assertFalse(self.chats.list()[0]["ended"])
        finally:
            other.kill()
            other.wait()
        time.sleep(0.2)
        self.assertTrue(self.chats.list()[0]["ended"], "back to ended once nothing runs on it")

    def test_a_message_that_fails_after_the_end_puts_the_chat_back_in_progress(self):
        self.chats.send("W1", "hello")
        self.settle("W1")
        self.chats.end("W1")
        self.assertTrue(self.chats.state("W1")["ended"])
        os.environ["CHAT_STUB_FAIL"] = "1"
        self.addCleanup(os.environ.pop, "CHAT_STUB_FAIL", None)
        self.chats.send("W1", "more")
        self.settle("W1")
        self.assertTrue(self.chats.state("W1")["messages"][-1]["role"] == "error")
        self.assertFalse(self.chats.state("W1")["ended"], "the failed send wrote no transcript, but the chat is in progress")
        self.assertFalse(self.chats.list()[0]["ended"])
        self.assertNotIn("ended", self.chats.record("W1"))

    def test_the_end_tells_the_screen_it_was_an_end(self):
        self.chats.send("W1", "hello")
        self.settle("W1")
        whys = []

        class Screen:
            has_screen = True
            def chat_live(s, scope): return False
            def chat_active(s, scope): return False
            def chat_close(s, scope, why="new chat"): whys.append(why)
        dfs_chat.Chats(worker=lambda: Screen()).end("W1")
        self.assertEqual(whys, ["ended"])

    def test_what_is_not_a_chat_is_refused(self):
        for scope in ("", "../x", "W9", "a b", None):
            with self.assertRaises(ValueError, msg=repr(scope)):
                self.chats.send(scope, "hi")
        for message in ("", "   ", "x" * 4001):
            with self.assertRaises(ValueError):
                self.chats.send("W1", message)

    def test_under_another_agent_it_says_so_rather_than_run_it(self):
        Path(dfs_paths.state() / "runs").mkdir(parents=True, exist_ok=True)
        (dfs_paths.state() / "runs" / "agent").write_text("kiro\n")
        self.addCleanup(setattr, dfs_chat, "CHAT_AGENTS", dfs_chat.CHAT_AGENTS)
        dfs_chat.CHAT_AGENTS = ("claude", "codex", "opencode")      # an agent a chat does not run under
        with self.assertRaises(ValueError) as cm:
            self.chats.send("W1", "hi")
        self.assertIn("claude, codex or opencode", str(cm.exception))


class TurnTimeout(unittest.TestCase):
    """A turn nobody is waiting on is asked to stop as ctrl-c would, and killed only if it won't."""

    def setUp(self):
        self.addCleanup(setattr, dfs_chat, "TURN_TIMEOUT", dfs_chat.TURN_TIMEOUT)
        self.addCleanup(setattr, dfs_chat, "TURN_GRACE", dfs_chat.TURN_GRACE)
        dfs_chat.TURN_TIMEOUT, dfs_chat.TURN_GRACE = 1, 1
        self.dir = Path(tempfile.mkdtemp())

    def run_turn(self, script):
        with self.assertRaises(subprocess.TimeoutExpired):
            dfs_chat.run_turn(["bash", "-c", script], "hello", None, dict(os.environ))

    def test_the_timeout_sends_sigterm_first(self):
        self.run_turn("trap 'echo term > %s/saw; exit' TERM; while :; do sleep 0.1; done" % self.dir)
        self.assertEqual((self.dir / "saw").read_text().strip(), "term")

    def test_an_agent_that_ignores_sigterm_is_killed_after_the_grace(self):
        t = time.time()
        self.run_turn("trap '' TERM; while :; do sleep 0.1; done")
        self.assertLess(time.time() - t, 4)


class ClaudeActivity(unittest.TestCase):
    """What a claude turn is doing, read from the end of its transcript while it answers."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = self.dir / "s.jsonl"
        self.t0 = 1_800_000_000.0

    def stamp(self, n):
        return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(self.t0 + n))

    def write(self, *recs):
        self.path.write_text("".join(json.dumps(r) + "\n" for r in recs))

    def call(self, n, tid, name, args):
        return {"type": "assistant", "timestamp": self.stamp(n), "message": {"content": [{"type": "tool_use", "id": tid, "name": name, "input": args}]}}

    def result(self, n, tid):
        return {"type": "user", "timestamp": self.stamp(n), "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "content": "ok"}]}}

    def test_the_latest_call_without_a_result_is_running(self):
        self.write(self.call(1, "a", "Read", {"file_path": "/x/y.py"}), self.result(2, "a"),
                   self.call(3, "b", "Bash", {"command": "pytest scripts/test_chat.py\nsecond line"}))
        self.assertEqual(dfs_chat.claude_activity(self.path, self.t0),
                         dict(tool="Bash", target="pytest scripts/test_chat.py second line", calls=2, running=True))

    def test_a_call_with_its_result_is_the_last_that_ran(self):
        self.write(self.call(1, "a", "Grep", {"pattern": "busy_for"}), self.result(2, "a"))
        self.assertEqual(dfs_chat.claude_activity(self.path, self.t0),
                         dict(tool="Grep", target="busy_for", calls=1, running=False))

    def test_only_this_turns_calls_count(self):
        self.write(self.call(1, "a", "Read", {"file_path": "/old"}), self.result(2, "a"),
                   self.call(10, "b", "Edit", {"file_path": "/new"}))
        self.assertEqual(dfs_chat.claude_activity(self.path, self.t0 + 5),
                         dict(tool="Edit", target="/new", calls=1, running=True))

    def test_no_call_this_turn_is_none(self):
        self.write(self.call(1, "a", "Read", {"file_path": "/old"}))
        self.assertIsNone(dfs_chat.claude_activity(self.path, self.t0 + 5))
        self.assertIsNone(dfs_chat.claude_activity(self.dir / "missing.jsonl", self.t0))

    def test_a_subagents_calls_are_not_the_turns(self):
        side = self.call(2, "s", "Bash", {"command": "inner"})
        side["isSidechain"] = True
        self.write(self.call(1, "a", "Agent", {"description": "look around"}), side)
        self.assertEqual(dfs_chat.claude_activity(self.path, self.t0),
                         dict(tool="Agent", target="look around", calls=1, running=True))

    def test_a_long_target_is_cut(self):
        self.write(self.call(1, "a", "Bash", {"command": "x" * 200}))
        target = dfs_chat.claude_activity(self.path, self.t0)["target"]
        self.assertEqual(len(target), dfs_chat.TARGET_CHARS)
        self.assertTrue(target.endswith("…"))

    def test_only_the_end_of_a_large_transcript_is_read(self):
        old = [self.call(1, "o%d" % i, "Read", {"file_path": "/f"}) for i in range(30)]
        self.write(*old, self.call(5, "z", "Bash", {"command": "last"}))
        self.addCleanup(setattr, dfs_chat, "TAIL_BYTES", dfs_chat.TAIL_BYTES)
        dfs_chat.TAIL_BYTES = 400       # a few lines: the first of them is cut, and is dropped
        got = dfs_chat.claude_activity(self.path, self.t0)
        self.assertEqual((got["tool"], got["target"]), ("Bash", "last"))
        self.assertLess(got["calls"], 31)

    def test_a_line_the_read_starts_exactly_at_is_kept(self):
        one = self.call(1, "a", "Read", {"file_path": "/x"})
        self.write(one, self.call(2, "b", "Bash", {"command": "ls"}))
        first = len(json.dumps(one)) + 1
        with mock.patch.object(dfs_chat, "TAIL_BYTES", self.path.stat().st_size - first):
            self.assertEqual(len(dfs_chat.tail_records(self.path)), 1)   # the cut is on the line start: the second line is whole
        with mock.patch.object(dfs_chat, "TAIL_BYTES", self.path.stat().st_size - first + 5):
            self.assertEqual(len(dfs_chat.tail_records(self.path)), 1)   # the cut is inside the first line: it is dropped

    def test_a_record_bigger_than_the_read_does_not_hide_the_calls_before_it(self):
        self.write(self.call(1, "a", "Bash", {"command": "ls"}), self.result(2, "a"))
        with self.path.open("a") as fh:
            fh.write(json.dumps(self.result(3, "a") | {"pad": "x" * 3000}) + "\n")
        with mock.patch.object(dfs_chat, "TAIL_BYTES", 1000):
            self.assertEqual(dfs_chat.claude_activity(self.path, self.t0), dict(tool="Bash", target="ls", calls=1, running=False))

    def test_activity_adds_the_quiet_time_and_is_none_for_a_chat_with_no_record(self):
        self.write(self.call(1, "a", "Bash", {"command": "ls"}))
        os.utime(self.path, (time.time() - 30, time.time() - 30))
        home = self.dir / "home"
        (home / ".claude" / "projects" / "p").mkdir(parents=True)
        shutil.copy(self.path, home / ".claude" / "projects" / "p" / "sid1.jsonl")
        os.utime(home / ".claude" / "projects" / "p" / "sid1.jsonl", (time.time() - 30, time.time() - 30))
        self.addCleanup(os.environ.__setitem__, "HOME", os.environ["HOME"])
        os.environ["HOME"] = str(home)
        began = time.time() - 100   # the records are stamped later than this, so they count as this turn's
        got = dfs_chat.activity("sid1", "claude", began)
        self.assertEqual((got["tool"], got["running"]), ("Bash", True))
        self.assertTrue(30 <= got["quiet"] < 40)
        self.assertEqual(dfs_chat.activity("nope", "claude", began), None)
        self.assertIsNone(dfs_chat.activity("sid1", "codex", began), "a claude transcript is not codex's record")

    def test_quiet_never_counts_from_before_the_turn_began(self):
        self.write(self.call(1, "a", "Bash", {"command": "ls"}))
        home = self.dir / "home"
        (home / ".claude" / "projects" / "p").mkdir(parents=True)
        old = home / ".claude" / "projects" / "p" / "sid1.jsonl"
        shutil.copy(self.path, old)
        os.utime(old, (time.time() - 7200, time.time() - 7200))   # a resumed chat: the record is two hours old
        self.addCleanup(os.environ.__setitem__, "HOME", os.environ["HOME"])
        os.environ["HOME"] = str(home)
        got = dfs_chat.activity("sid1", "claude", time.time() - 12)
        self.assertTrue(12 <= got["quiet"] < 20, got)


class OtherAgentsActivity(unittest.TestCase):
    """What a codex, kiro or opencode turn is doing, from each one's own record, in the shapes real ones were seen to write
    (codex-cli 0.164 rollout, kiro-cli 3.5 `messages.jsonl`; opencode's from its event stream, as no store was at hand)."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.t0 = 1_800_000_000.0
        self.addCleanup(os.environ.__setitem__, "HOME", os.environ["HOME"])
        self.addCleanup(os.environ.__setitem__, "XDG_DATA_HOME", os.environ.get("XDG_DATA_HOME", ""))
        os.environ["HOME"] = str(self.dir)
        os.environ.pop("XDG_DATA_HOME", None)
        os.environ.pop("KIRO_HOME", None)

    def stamp(self, n):
        return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(self.t0 + n))

    def jsonl(self, name, recs):
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(r) + "\n" for r in recs))
        return path

    # codex
    def cx(self, n, kind, **payload):
        return {"timestamp": self.stamp(n), "type": "response_item", "payload": dict(type=kind, **payload)}

    def cx_exec(self, n, cid, script):
        return self.cx(n, "custom_tool_call", call_id=cid, name="exec", input=script)

    def cx_out(self, n, cid):
        return self.cx(n, "custom_tool_call_output", call_id=cid, output=[{"type": "input_text", "text": "done"}])

    def test_codex_names_the_tool_and_command_inside_the_exec_script(self):
        path = self.jsonl("c.jsonl", [
            self.cx_exec(1, "a", 'const result = await tools.exec_command({"cmd":"git status --short","workdir":"/w"});\ntext(result.output);\n'),
            self.cx_out(2, "a"),
            self.cx_exec(3, "b", 'const r = await tools.exec_command({\n  cmd: `set -e\nscripts/stop.sh`,\n  workdir: "/w"\n});\n')])
        self.assertEqual(dfs_chat.codex_activity(path, self.t0),
                         dict(tool="exec_command", target="set -e scripts/stop.sh", calls=2, running=True))
        self.assertEqual(dfs_chat.codex_activity(path, self.t0 + 1.5)["calls"], 1, "only this turn's calls")

    def test_codex_call_with_its_output_has_run_and_a_patch_names_its_file(self):
        path = self.jsonl("c.jsonl", [
            self.cx_exec(1, "a", 'const patch = "*** Begin Patch\\n*** Update File: /w/src/a.py\\n@@\\n-x\\n+y\\n*** End Patch";\nawait tools.apply_patch(patch);\n'),
            self.cx_out(2, "a")])
        self.assertEqual(dfs_chat.codex_activity(path, self.t0),
                         dict(tool="apply_patch", target="/w/src/a.py", calls=1, running=False))

    def test_codex_function_call_keeps_its_name_and_a_wait_has_no_target(self):
        path = self.jsonl("c.jsonl", [self.cx(1, "function_call", call_id="w", name="wait", arguments='{"cell_id":"8","yield_time_ms":10000}')])
        self.assertEqual(dfs_chat.codex_activity(path, self.t0), dict(tool="wait", target="", calls=1, running=True))

    def test_codex_with_no_call_this_turn_is_none(self):
        path = self.jsonl("c.jsonl", [self.cx(1, "message", role="assistant")])
        self.assertIsNone(dfs_chat.codex_activity(path, self.t0))

    # kiro
    def kr(self, n, kind, cid, **payload):
        return {"id": cid + "-" + kind, "timestamp": self.stamp(n), "payload": dict(type=kind, toolCallId=cid, **payload)}

    def test_kiro_reads_the_tool_call_and_result_by_their_id(self):
        path = self.jsonl("k.jsonl", [
            self.kr(1, "tool_call", "t1", toolName="read_file", args={"path": "/w/a.py", "offset": None}),
            self.kr(2, "tool_result", "t1", content="x"),
            self.kr(3, "tool_call", "t2", toolName="execute_bash", args={"command": "pytest -q", "run_in_background": False})])
        self.assertEqual(dfs_chat.kiro_activity(path, self.t0),
                         dict(tool="execute_bash", target="pytest -q", calls=2, running=True))
        self.assertEqual(dfs_chat.kiro_activity(path, self.t0 + 5), None)

    def test_kiro_call_with_its_result_has_run(self):
        path = self.jsonl("k.jsonl", [self.kr(1, "tool_call", "t1", toolName="grep_search", args={"query": "busy_for"}),
                                      self.kr(2, "tool_result", "t1", content="x")])
        self.assertEqual(dfs_chat.kiro_activity(path, self.t0), dict(tool="grep_search", target="busy_for", calls=1, running=False))

    def test_kiro_fixture_of_a_real_session_has_a_call(self):
        got = dfs_chat.kiro_activity(Path(__file__).parent / "fixtures" / "kiro" / "messages.jsonl", 0)
        self.assertEqual(got and got["calls"] >= 1, True)

    # opencode
    def opencode(self, *messages):
        d = self.dir / ".local" / "share" / "opencode"
        d.mkdir(parents=True)
        db = sqlite3.connect(d / "opencode.db")
        db.execute("create table session_v2 (id text primary key, time_updated integer not null)")
        db.execute("create table session_message (id text primary key, session_id text not null, type text not null, seq integer not null, time_created integer not null, time_updated integer not null, data text not null)")
        db.execute("insert into session_v2 values ('ses_1', ?)", (int((time.time() - 20) * 1000),))
        for i, (n, content) in enumerate(messages):
            db.execute("insert into session_message values (?, 'ses_1', 'assistant', ?, ?, ?, ?)",
                       ("m%d" % i, i, int((self.t0 + n) * 1000), int((self.t0 + n) * 1000), json.dumps({"agent": "build", "content": content})))
        db.commit()
        db.close()

    def test_opencode_reads_the_tool_items_of_this_turns_assistant_messages(self):
        self.opencode((1, [{"type": "tool", "name": "read", "state": {"status": "completed", "input": {"filePath": "/w/old.py"}}}]),
                      (10, [{"type": "text", "text": "..."},
                            {"type": "tool", "name": "bash", "state": {"status": "completed", "input": {"command": "ls"}}},
                            {"type": "tool", "name": "edit", "state": {"status": "running", "input": {"filePath": "/w/new.py"}}}]))
        self.assertEqual(dfs_chat.opencode_activity("ses_1", self.t0 + 5),
                         dict(tool="edit", target="/w/new.py", calls=2, running=True))
        self.assertEqual(dfs_chat.opencode_activity("ses_1", self.t0 + 50), None)

    def test_opencode_item_with_only_a_name_has_run(self):
        self.opencode((1, [{"type": "tool", "name": "read"}]))
        self.assertEqual(dfs_chat.opencode_activity("ses_1", self.t0), dict(tool="read", target="", calls=1, running=False))

    def test_opencode_with_no_store_is_none(self):
        self.assertIsNone(dfs_chat.opencode_activity("ses_1", self.t0))

    # all
    def test_activity_adds_the_quiet_time_for_each_agent(self):
        cx = self.jsonl(".codex/sessions/2026/12/04/rollout-2026-12-04T00-00-00-sidc.jsonl", [self.cx_exec(1, "a", "await tools.exec_command({\"cmd\":\"ls\"});")])
        kr = self.jsonl(".kiro/sessions/b/sidk/messages.jsonl", [self.kr(1, "tool_call", "t", toolName="read_file", args={"path": "/w/a"})])
        for path in (cx, kr):
            os.utime(path, (time.time() - 30, time.time() - 30))
        self.opencode((1, [{"type": "tool", "name": "read", "state": {"status": "running", "input": {"filePath": "/w/a"}}}]))
        for sid, agent, tool in (("sidc", "codex", "exec_command"), ("sidk", "kiro", "read_file"), ("ses_1", "opencode", "read")):
            got = dfs_chat.activity(sid, agent, time.time() - 100)
            self.assertEqual((agent, got["tool"], got["calls"]), (agent, tool, 1))
            self.assertTrue(20 <= got["quiet"] < 40, got)

    def test_quiet_never_counts_from_before_the_turn_began_for_a_store_agent(self):
        kr = self.jsonl(".kiro/sessions/b/sidk/messages.jsonl", [self.kr(1, "tool_call", "t", toolName="read_file", args={})])
        os.utime(kr, (time.time() - 7200, time.time() - 7200))
        self.opencode((1, [{"type": "tool", "name": "read", "state": {"status": "running", "input": {}}}]))
        db = sqlite3.connect(self.dir / ".local" / "share" / "opencode" / "opencode.db")
        db.execute("update session_v2 set time_updated = ?", (int((time.time() - 7200) * 1000),))
        db.commit()
        db.close()
        for sid, agent in (("sidk", "kiro"), ("ses_1", "opencode")):
            got = dfs_chat.activity(sid, agent, time.time() - 12)
            self.assertTrue(12 <= got["quiet"] < 20, (agent, got))

    def test_an_agent_with_no_tool_call_this_turn_has_only_the_quiet_time(self):
        kr = self.jsonl(".kiro/sessions/b/sidk/messages.jsonl", [self.kr(1, "tool_call", "t", toolName="read_file", args={})])
        os.utime(kr, (time.time() - 12, time.time() - 12))
        got = dfs_chat.activity("sidk", "kiro", self.t0 + 100)
        self.assertEqual(sorted(got), ["quiet"])
        self.assertIsNone(dfs_chat.activity("none", "kiro", self.t0))


class QuestionTool(unittest.TestCase):
    """A question the agent asks through its own question tool (claude's AskUserQuestion) is part of the
    conversation: the page has to show it, with its options, or the author cannot answer it."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home, True)
        self._home = os.environ.get("HOME")
        os.environ["HOME"] = str(self.home)
        self.addCleanup(lambda: os.environ.update(HOME=self._home) if self._home else os.environ.pop("HOME", None))
        (self.home / ".claude" / "projects" / "p").mkdir(parents=True)

    def write(self, sid, *recs):
        (self.home / ".claude" / "projects" / "p" / (sid + ".jsonl")).write_text(
            "".join(json.dumps(r) + "\n" for r in recs))

    def test_a_claude_question_with_its_options_is_a_message_of_the_conversation(self):
        ask = {"questions": [{"question": "Which database should the app use?", "header": "Database", "multiSelect": False,
                              "options": [{"label": "SQLite", "description": "One file, no server."},
                                          {"label": "Postgres", "description": "A server to run."}]}]}
        self.write("q1",
                   {"type": "user", "message": {"role": "user", "content": "Set up storage."}},
                   {"type": "assistant", "message": {"id": "m1", "content": [
                       {"type": "text", "text": "I need one choice from you."},
                       {"type": "tool_use", "id": "t1", "name": "AskUserQuestion", "input": ask}]}},
                   {"type": "user", "message": {"role": "user", "content": [
                       {"type": "tool_result", "tool_use_id": "t1", "content": 'Your questions have been answered: '
                        '"Which database should the app use?"="SQLite". You can now continue with these answers in mind.'}]}})
        got = dfs_chat.transcript_messages("q1", "claude")
        asked = [m for m in got if m.get("question")]
        self.assertEqual(len(asked), 1, "the question is in the page's messages: %r" % got)
        self.assertEqual(asked[0]["role"], "agent")
        q = asked[0]["question"][0]
        self.assertEqual(q["text"], "Which database should the app use?")
        self.assertEqual([o["label"] for o in q["options"]], ["SQLite", "Postgres"])
        self.assertEqual(got[0], dict(role="you", text="Set up storage."))
        self.assertEqual([m["role"] for m in got if m["role"] == "you"], ["you"], "the tool's result is not something the author said")


    def test_claude_writes_the_words_and_the_call_as_two_lines_of_one_message_and_they_stay_one_message(self):
        ask = {"questions": [{"question": "Ship it?", "options": [{"label": "Yes"}, {"label": "No", "description": "Wait."}]}]}
        self.write("q2",
                   {"type": "assistant", "message": {"id": "m1", "content": [{"type": "text", "text": "One thing."}]}},
                   {"type": "assistant", "message": {"id": "m1", "content": [{"type": "tool_use", "id": "t1", "name": "AskUserQuestion", "input": ask}]}},
                   {"type": "assistant", "message": {"id": "m2", "content": [{"type": "tool_use", "id": "t2", "name": "AskUserQuestion", "input": ask}]}},
                   {"type": "assistant", "message": {"id": "m3", "content": [{"type": "tool_use", "id": "t3", "name": "AskUserQuestion", "input": {"questions": "bad"}}]}})
        got = dfs_chat.transcript_messages("q2", "claude")
        self.assertEqual([(m["text"], [q["text"] for q in m.get("question", [])]) for m in got],
                         [("One thing.", ["Ship it?"]), ("", ["Ship it?"])])
        self.assertEqual(got[0]["question"][0]["options"], [dict(label="Yes", description=""), dict(label="No", description="Wait.")])
        self.assertFalse(got[0]["question"][0]["multi"])


    def test_words_that_follow_a_question_of_the_same_message_do_not_start_with_a_blank_line(self):
        ask = {"questions": [{"question": "Ship it?", "options": [{"label": "Yes"}, {"label": "No"}]}]}
        self.write("q3",
                   {"type": "assistant", "message": {"id": "m1", "content": [{"type": "tool_use", "id": "t1", "name": "AskUserQuestion", "input": ask}]}},
                   {"type": "assistant", "message": {"id": "m1", "content": [{"type": "text", "text": "Tell me which."}]}})
        got = dfs_chat.transcript_messages("q3", "claude")
        self.assertEqual([m["text"] for m in got], ["Tell me which."])
        self.assertEqual(len(got[0]["question"]), 1)


    def test_the_authors_pick_after_a_question_is_the_next_message_of_the_author(self):
        ask = {"questions": [{"question": "Ship it?", "options": [{"label": "Yes"}, {"label": "No"}]}]}
        self.write("q3",
                   {"type": "assistant", "message": {"id": "m1", "content": [{"type": "tool_use", "id": "t1", "name": "AskUserQuestion", "input": ask}]}},
                   {"type": "user", "message": {"role": "user", "content": "No"}})
        got = dfs_chat.transcript_messages("q3", "claude")
        self.assertEqual([(m["role"], m["text"]) for m in got], [("agent", ""), ("you", "No")])
        self.assertEqual(got[0]["question"][0]["text"], "Ship it?")

    def test_an_answer_given_in_claudes_own_dialog_is_the_authors_next_message(self):
        # A screen chat's claude takes the answer in its dialog and records it as the tool's result, with the answers
        # in `toolUseResult` (a real 2.1.347 transcript), not as a message: the page's sent message would never clear.
        ask = {"questions": [{"question": "Ship it?", "options": [{"label": "Yes"}, {"label": "No"}]}]}
        self.write("q4",
                   {"type": "assistant", "message": {"id": "m1", "content": [{"type": "tool_use", "id": "t1", "name": "AskUserQuestion", "input": ask}]}},
                   {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": 'Your questions have been answered: "Ship it?"="No".'}]},
                    "toolUseResult": {"questions": ask["questions"], "answers": {"Ship it?": "No"}, "annotations": {}}},
                   {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t2", "content": "Error: not here"}]},
                    "toolUseResult": "Error: not here"})
        got = dfs_chat.transcript_messages("q4", "claude")
        self.assertEqual([(m["role"], m["text"]) for m in got], [("agent", ""), ("you", "No")])

    def test_a_codex_request_user_input_call_is_a_question_with_its_options(self):
        # codex-rs: the call is a `function_call` response item named `request_user_input` whose `arguments` is a
        # JSON string of `questions[]` ({id, header, question, options[{label, description}]}); no `multiSelect`.
        sid = "01a14443-2085-7d12-8fb4-d7b6245af0c2"
        os.environ.pop("CODEX_HOME", None)
        d = self.home / ".codex" / "sessions" / "2026" / "10" / "16"
        d.mkdir(parents=True)
        args = {"questions": [{"id": "storage", "header": "Storage", "question": "Which database?",
                               "options": [{"label": "SQLite (Recommended)", "description": "One file."},
                                           {"label": "Postgres", "description": "A server."}]}]}
        said = lambda kind, text, i: {"type": "event_msg", "payload": {"type": "item_completed", "item": {
            "type": kind, "id": "i%d" % i, "content": [{"type": "Text" if kind == "AgentMessage" else "text", "text": text}]}}}
        recs = [said("UserMessage", "Set up storage.", 1), said("AgentMessage", "One choice.", 2),
                {"type": "response_item", "payload": {"type": "function_call", "name": "request_user_input", "call_id": "c1",
                                                      "arguments": json.dumps(args)}},
                {"type": "response_item", "payload": {"type": "function_call", "name": "request_user_input", "call_id": "c2",
                                                      "arguments": "{not json"}},
                {"type": "response_item", "payload": {"type": "function_call", "name": "wait", "call_id": "c3", "arguments": "{}"}},
                {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "c1",
                                                      "output": [{"type": "input_text", "text": '{"answers":{"storage":{"answers":["Postgres"]}}}'}]}},
                said("UserMessage", "Postgres", 3)]
        (d / ("rollout-2026-10-16T10-30-15-%s.jsonl" % sid)).write_text("".join(json.dumps(r) + "\n" for r in recs))
        got = dfs_chat.transcript_messages(sid, "codex")
        self.assertEqual([(m["role"], m["text"]) for m in got], [("you", "Set up storage."), ("agent", "One choice."), ("agent", ""), ("you", "Postgres")])
        q = got[2]["question"][0]
        self.assertEqual((q["text"], q["header"], q["multi"]), ("Which database?", "Storage", False))
        self.assertEqual([o["label"] for o in q["options"]], ["SQLite (Recommended)", "Postgres"])

    def test_an_opencode_question_tool_call_is_a_question_on_the_message_that_asked_it(self):
        # opencode 2 (packages/schema/src/question.ts): a `tool` item named `question` whose `state.input` holds
        # `questions[]` ({question, header, options[{label, description}], multiple}); `streaming` input is a string.
        sid = "ses_q"
        os.environ.pop("XDG_DATA_HOME", None)
        data = self.home / ".local" / "share" / "opencode"
        data.mkdir(parents=True)
        db = sqlite3.connect(data / "opencode.db")
        db.execute("create table session_v2 (id text primary key, time_updated integer not null)")
        db.execute("create table session_message (id text primary key, session_id text not null, type text not null, seq integer not null, time_created integer not null, time_updated integer not null, data text not null)")
        db.execute("insert into session_v2 values (?, 1)", (sid,))
        ask = {"questions": [{"question": "Which database?", "header": "Storage", "multiple": True,
                              "options": [{"label": "SQLite", "description": "One file."}, {"label": "Postgres", "description": "A server."}]}]}
        rows = [("m1", "user", {"text": "Set up storage.", "files": []}),
                ("m2", "assistant", {"content": [{"type": "text", "text": "One choice."},
                                                 {"type": "tool", "id": "c1", "name": "question", "state": {"status": "running", "input": ask}},
                                                 {"type": "tool", "id": "c2", "name": "question", "state": {"status": "streaming", "input": '{"questions":['}},
                                                 {"type": "tool", "id": "c3", "name": "read", "state": {"status": "completed", "input": {"filePath": "x"}}}]}),
                ("m3", "user", {"text": "SQLite", "files": []})]
        for i, (mid, kind, body) in enumerate(rows):
            db.execute("insert into session_message values (?, ?, ?, ?, 1, 1, ?)", (mid, sid, kind, i, json.dumps(body)))
        db.commit()
        db.close()
        got = dfs_chat.transcript_messages(sid, "opencode")
        self.assertEqual([(m["role"], m["text"]) for m in got], [("you", "Set up storage."), ("agent", "One choice."), ("you", "SQLite")])
        q = got[1]["question"]
        self.assertEqual([(x["text"], x["header"], x["multi"], [o["label"] for o in x["options"]]) for x in q],
                         [("Which database?", "Storage", True, ["SQLite", "Postgres"])])


if __name__ == "__main__":
    unittest.main(verbosity=2)
