#!/usr/bin/env python3
"""A chat about a task, or about the project, that is THE chat session the screen's `c` opens.

One conversation per scope (a task, or `project`): an agent session (claude, codex, opencode
or kiro: the one it began under) whose id is kept in a
small file under the run root. The terminal's `c` (and `C`) starts or RESUMES that session
interactively; the web page resumes the same one a turn at a time, headless, with the same
permission-skipping flags as the screen's chat (`run.sh --chat-turn`): every tool works and
nothing is refused. What the page shows is read from the session's own transcript, so a message
typed at the screen shows on the page and one typed on the page shows when `c` is next opened.
It is the same conversation, not a copy.

With the terminal screen serving the page, a chat started on the page is an interactive agent that
screen runs in the BACKGROUND (ptyrelay.py): any number at once, one per task and one for the project,
none of them on the screen unless you ask. The page types into them and reads them from the
transcript; the screen's `c` attaches to the running one (ctrl-] leaves it running). They end with
the screen, when archived, or after DFS_CHAT_IDLE seconds (30 minutes; 0 never) with nobody using
them: the conversation stays, and the next message resumes it. With no screen (web.py alone) the page runs its own turns. An agent
running on the session in some OTHER terminal would tangle it, so then the page does not send.

Each scope keeps a log, `<run root>/chat/<scope>.log` (chatlog.py): what the page sent and what became of
it, each headless turn and why one failed, and, for a background chat, its start, its exit with the agent's
last screen, who closed it and a note when it went quiet after a message (DFS_CHAT_STALL).

A task can have more than one chat, and so can the project: `Chats.add` takes the next free `<task>_<n>`, or `project_<n>`
for the project (the page's "Another project chat", `O` in the chats pane). Each is its own conversation, in progress together.

A chat can be archived (`Chats.end`; the saved mark is `ended`): its agent is stopped and it is marked, so the Chats list keeps what is in
progress apart from what is over. The conversation stays, and a message sent to it later makes it in progress again.
Except that pressing "chat about the project" (the page's button, the screen's `C`) after the project chat was
ended starts a new chat (`Chats.renew_ended`): the ended one moves to `project_<n>` and stays in the Archived list.

A message sent on the page while a headless turn is answering STEERS it: it is left in the scope's inbox
(`<run root>/chat/<scope>/inbox`), and the hooks the turn runs under (inbox.py, as a chain session has them) hand it to
the agent's next request. One the turn never read goes as the next turn, or is dropped if the turn was stopped or failed.
A message sent while the screen's background chat is answering is typed into that agent at once (ptyrelay), and the page offers Steer for it too.
Every agent's turn takes one (`STEERED` lists them): claude and codex through two hooks, opencode through a plugin, kiro through an agent of its own named by the chat's box.

It spends a subscription, as a chain does, so the page gates it behind the same switch as the
work (`--no-work`): a server that may not start agents does not chat either.
"""
import datetime
import glob
import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths as dfs_paths    # noqa: E402
import runs as dfs_runs      # noqa: E402
import inbox as dfs_inbox   # noqa: E402
import tree as dfs_tree      # noqa: E402
import context as dfs_context   # noqa: E402
import chatlog   # noqa: E402
import limit as dfs_limit   # noqa: E402
import uuid
from work import AGENTS, CHAT_ROLE, MODEL_AGENTS, MODEL_CHOICES, MODEL_NAME, agent_file, kiro_models, read_agent, read_models   # noqa: E402


def turn_limit(agent, stdout, error):
    """(limit, resets) for a headless turn that failed: did the agent stop on a usage limit, and what does it say
    about when it lifts. claude's turn is its own JSON line, so limit.py reads its `api_error_status` (429) first and
    the words second. The others' turns are read down to {is_error, result} (codex_result and the rest), which keeps the
    error's words and not its status, so for them the words are all there is: the message of a failed turn,
    read as limit.py reads prose, and kiro's monthly and overage limits by their own wording."""
    if agent == "claude":
        lines = (stdout or "").strip().splitlines()
        result = ""
        for line in reversed(lines):        # the result line is not always last: a log line may follow it
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if isinstance(rec, dict) and rec.get("type") == "result":
                result = line
                break
        return dfs_limit.classify(result or (lines[-1] if lines else ""), "claude")
    if agent == "kiro" and dfs_limit.KIRO_LIMIT_RE.search(error or ""):
        return True, dfs_limit.resets_in(error)
    return dfs_limit.classify(error or "", "codex")


def signal_turn(p, sig):
    """Signal a turn's whole process group: whatever the agent started holds its output open, and
    the turn would not end until that did too."""
    try:
        os.killpg(p.pid, sig)
    except OSError:
        pass


def run_turn(argv, message, cwd, env, on_start=None):
    """`subprocess.run` with the agent's end done as ctrl-c would: on a timeout it is sent
    SIGTERM (the whole process group, so the agent and what it started; claude is run.sh's own exec, the others
    sit in a pipeline into chat.py's reader) and
    SIGKILLed only if it has not gone after a grace. `run` itself would SIGKILL at once."""
    p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, cwd=cwd, env=env, start_new_session=True)
    if on_start:
        on_start(p)         # so a Stop from the page has the process to end
    try:
        out, err = p.communicate(message, timeout=TURN_TIMEOUT)
    except subprocess.TimeoutExpired as e:
        signal_turn(p, signal.SIGTERM)
        try:
            out, err = p.communicate(timeout=TURN_GRACE)
        except subprocess.TimeoutExpired:
            signal_turn(p, signal.SIGKILL)
            out, err = p.communicate()
        e.output, e.stderr = out, err      # what the agent had said, for the log of a hang
        raise
    return subprocess.CompletedProcess(argv, p.returncode, out, err)


# A scope ending `.json` or `.log` is refused: `chat/<scope>.json` and `.log` sit beside the steering directory
# `chat/<scope>`, so scope `a.json` would name the file of scope `a`.
SCOPE = re.compile(r"^(?!.*\.(?:json|log)$)[A-Za-z0-9][A-Za-z0-9._@-]*$")
# A task can have more than one chat. Its first is keyed by the task id, as it always was (so every record that
# exists still opens), and each further one by `<task>_<n>` for n of 2 or more: `W13`, `W13_2`, `W13_3`. The
# separator is `_` because no task id holds one (a tag is lower-case letters, digits and dashes), so `W1@fix-2`,
# a task whose tag ends in a dash and a digit, is never read as a second chat of `W1@fix`.
MORE = re.compile(r"^([A-Za-z0-9@-]+)_([2-9]|[1-9]\d+)$")


def task_of(scope):
    """The task a chat is about: its scope without the `_<n>` of a second or later chat. `project` is its own."""
    m = MORE.match(scope or "")
    return m.group(1) if m else scope
MAX_MESSAGE = 4000
MAX_TITLE = 80      # characters: a chat's title is a line to find it by, not a message
ENDED_SLACK = 2     # seconds: an agent still writing its transcript as it is closed does not undo the end
                    # (so a message answered within this long of the end leaves the chat ended too)
TURN_GRACE = 5              # seconds an agent asked to stop has before it is killed
TURN_TIMEOUT = 600          # seconds; a turn that takes longer is one nobody is waiting on
COMPACT = "/compact"        # the agent's own command that replaces a session's history with a summary
COMPACTS = ("claude",)      # the agents whose headless turn runs COMPACT on the resumed session (`claude -p --resume <sid> "/compact"`; kiro v3's does not, codex and opencode were not run)
                            # every other chat agent is compacted by summary: it writes one, and the chat goes on in a new session that begins from it (`Chats.compact_by_summary`)
SUMMARY_ASK = ("Summarise this conversation so that a new session can carry on from your summary alone: what we set out to do, "
               "what has been decided and why, what is done, what is left, and the files, commands and names that matter. "
               "Reply with the summary only.")
SEEDED = "This chat carries on from an earlier session that was compacted. Its summary follows. Reply with one line saying you are ready.\n\n"
SUMMARY_CUT = "\n\n[... the middle of the summary was cut: it was too long to carry whole ...]\n\n"
SUMMARY_CAP = 30000         # characters of a summary taken into the new session: one argument of a command line has a limit
STEERED = ("claude", "codex", "opencode", "kiro")      # the agents whose headless turn reads the chat's inbox (inbox.py), so a message sent while it answers steers it


def transcript_messages(sid, agent="claude"):
    """The human turns and the agent's words in a session's transcript, in order:
    [{role: prompt|you|agent, text}], an agent's also with a `question` when it asked one through its own
    question tool (claude's AskUserQuestion, codex's request_user_input, opencode's question):
    [{text, header, multi, options: [{label, description}]}]. Other tool calls and results, thinking, and the harness's own
    notes are not part of a conversation. The opening prompt the screen's chat or the page's
    first turn starts with is the tool's, not something the author said, so it is a `prompt`,
    shown at the top for what the agent was asked. Each agent keeps its transcript
    in its own shape (`READERS`: a file of JSON lines, or opencode's sqlite store); one with
    no reader here reads as no conversation yet. A headless `claude -p` turn (the page's
    own turns) is not offered `AskUserQuestion` (claude 2.1.346 and 2.1.347, whatever `--tools` or `--allowedTools`
    say), so a real model asks in plain text, which shows as it is; a model that calls the tool anyway gets an
    error result, and the card shows the question, whose tap or typed answer resumes the chat as the next message.
    A screen chat's claude keeps the tool (its dialog is answered by the keys of `ptyrelay.claude_answer_keys`), and its codex
    and opencode are asked in the opening prompt to put a question in words (`run.sh --chat`); a question tool they call anyway
    is read here as a card. codex and opencode in a headless turn were not run."""
    return conversation(turns(sid, agent))


def conversation(pieces):
    """`transcript_messages` over the (role, text, message key[, questions]) pieces `turns` gives, or over the last
    of them (`tail_turns`): the same rules, so the last message of a tail is the last message of the whole."""
    out, agent_at = [], {}
    for role, text, key, *ask in pieces:
        text = text.strip()
        if ask and ask[0]:                                   # a question asked through the agent's own tool
            if key and key in agent_at:                      # it joins the message its words came in
                msg = out[agent_at[key]]
                msg["text"] = (msg["text"] + "\n" + text).strip()
                msg.setdefault("question", []).extend(ask[0])
            else:
                agent_at[key] = len(out)
                out.append(dict(role="agent", text=text, question=list(ask[0])))
            continue
        if not text:
            continue
        if role == "you":
            if text.startswith(("<command-", "<local-command", "<system-reminder")):
                continue
            if text.startswith(dfs_inbox.HEAD):     # opencode's plugin hands a steering message over as a user message; it shows as the steering row
                continue
            if "The author writes: " in text:                 # the page's first turn carries framing
                # split at the seeded summary's start when there is one: a summary may hold the phrase itself
                said = "The author writes: "
                at = text.find(said + SEEDED)
                if at < 0:
                    at = text.rfind(said)
                framing, text = text[:at].strip(), text[at + len(said):].strip()
                out.append(dict(role="prompt", text=framing))
            elif OPENING.match(text) or PAGE_OPENING.match(text):   # an opening prompt: the tool's words
                out.append(dict(role="prompt", text=text))
                continue
            if text.startswith((SUMMARY_ASK, SEEDED)):        # a compaction's own two messages (the second may be a first turn, with framing): the tool's words
                out.append(dict(role="prompt", text=text))
                continue
            out.append(dict(role="you", text=text))
        elif key and key in agent_at:                        # one message, one line per block
            msg = out[agent_at[key]]
            msg["text"] = (msg["text"] + "\n" + text).strip()   # a question may have come first, with no words
        else:
            agent_at[key] = len(out)
            out.append(dict(role="agent", text=text))
    return out


def authors(messages):
    """How many of a conversation's messages are the author's."""
    return sum(m["role"] == "you" for m in messages)


def recorded_apart(waiting, texts):
    """The (message, need, base) entries of `waiting`, all those sent and not yet cleared, that the author's
    messages `texts` do not hold by text. A recorded message holds a waiting one whose text is in it, each
    stretch of it once and in order: "no" is not held by a "Can you look at it now" that is an earlier
    message's own, and one "yes" does not hold two."""
    base = min((b for _, _, b in waiting), default=0)
    left = list(waiting)
    for t in texts[base:]:
        at = 0
        for entry in list(left):
            i = t.find(entry[0], at)
            if i >= 0:
                at = i + len(entry[0])
                left.remove(entry)
    return left


def turns(sid, agent):
    """(role, text, message key) for each piece of a session's transcript, as its agent's
    reader finds them: a line at a time from the transcript file, or from a store."""
    read = READERS.get(agent)
    if not sid or not read:
        return
    if agent in STORES:
        yield from read(sid)
        return
    path = transcript_file(sid, agent)
    if not path or not os.path.exists(path):
        return
    try:
        fh = open(path, errors="replace")
    except OSError:
        return
    with fh:
        for line in fh:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            yield from read(rec)


TAIL_WINDOWS = (128 * 1024, 1024 * 1024, 8 * 1024 * 1024)   # how much of the end of a transcript is read for the last words, then the whole of it
STORE_ROWS = (40, 400)      # and how many of the last rows of opencode's store, then all of them


def tail_turns(sid, agent, window):
    """(pieces, whole): what `turns` gives for the last `window` bytes of a session's transcript (or its last `window`
    rows of opencode's store), and whether that is the whole conversation (`window` None, or as big as it). A line the
    read cut is dropped."""
    read = READERS.get(agent)
    if not sid or not read:
        return [], True
    if agent in STORES:
        return list(opencode_turns(sid, window)), window is None
    path = transcript_file(sid, agent)
    try:
        size = os.path.getsize(path) if path else 0
    except OSError:
        return [], True
    if window is None or window >= size:
        return list(turns(sid, agent)), True
    try:
        with open(path, "rb") as fh:
            fh.seek(size - window)
            data = fh.read()
    except OSError:
        return [], True
    out = []
    for line in data.decode("utf-8", errors="replace").splitlines()[1:]:       # the first is cut
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        out += read(rec)
    return out, False


def last_message(sid, agent):
    """(role, text) of the last message of a conversation, as `transcript_messages` shows it (not an opening prompt), or
    None when it has none. Read from the end of the transcript, a wider piece of it each time until that holds a whole
    message that something comes before (a message of several lines, or one longer than the piece, may begin before it),
    so a chat's last words cost the end of the file and not the whole of it."""
    for window in (*(STORE_ROWS if agent in STORES else TAIL_WINDOWS), None):
        pieces, whole = tail_turns(sid, agent, window)
        got = conversation(pieces)
        said = [i for i, m in enumerate(got) if m["role"] != "prompt"]
        if said and (whole or said[-1] > 0):
            return got[said[-1]]["role"], got[said[-1]]["text"]
        if whole:
            return None
    return None


def claude_turns(rec):
    """(role, text, message id) for what one line of claude's jsonl transcript says."""
    msg = rec.get("message") or {}
    content = msg.get("content")
    if rec.get("type") == "user" and not rec.get("isMeta") and not rec.get("isSidechain"):
        text = content if isinstance(content, str) else "\n".join(
            b.get("text", "") for b in (content or []) if isinstance(b, dict) and b.get("type") == "text")
        answers = (rec.get("toolUseResult") or {}).get("answers") if isinstance(rec.get("toolUseResult"), dict) else None
        if not text and isinstance(answers, dict):      # an answer typed into (or picked in) claude's question dialog is recorded as the tool's result, not as a message
            text = "\n".join(str(a) for a in answers.values())
        return [("you", text, None)]
    if rec.get("type") == "assistant" and not rec.get("isSidechain") and isinstance(content, list):
        text = "".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
        asked = [q for b in content if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == "AskUserQuestion"
                 for q in tool_questions(b.get("input"))]
        return [("agent", text, msg.get("id"), asked)] if asked else [("agent", text, msg.get("id"))]
    return []


def tool_questions(args):
    """The questions of one question-tool call as the page shows them: [{text, header, multi,
    options: [{label, description}]}]. The three agents that have such a tool write the same arguments, `questions[]`,
    each with `question`, `header` and `options[]` of `label` and `description`; they differ in `multiSelect`
    (claude, read from its own transcripts), `multiple` (opencode's `packages/schema/src/question.ts`) and none
    (codex's `request_user_input`, one answer each). A question with no words, or a shape that is not that, is not shown."""
    out = []
    for q in (args or {}).get("questions") or [] if isinstance(args, dict) else []:
        if not isinstance(q, dict) or not isinstance(q.get("question"), str) or not q["question"].strip():
            continue
        options = [dict(label=o["label"], description=o.get("description") if isinstance(o.get("description"), str) else "")
                   for o in q.get("options") or [] if isinstance(o, dict) and isinstance(o.get("label"), str)]
        out.append(dict(text=q["question"].strip(), header=q.get("header") if isinstance(q.get("header"), str) else "",
                        multi=bool(q.get("multiSelect") or q.get("multiple")), options=options))
    return out


def codex_turns(rec):
    """(role, text, item id) for one record of a codex rollout. The conversation is its
    `item_completed` events: a `UserMessage` is what was typed, without the environment and
    instructions codex sends beside it as user messages of its own, and an `AgentMessage`
    is what it said (a `commentary` phase between tool calls as well as the final answer).
    Read from codex-cli 0.162.0's rollout (and found to read the same under 0.163.0), `exec`
    and `exec resume` both appending to one file. A question it asks through `request_user_input` is a
    `function_call` response item whose `arguments` is a JSON string (from codex's source, not a rollout
    read here: none of the local ones asks one)."""
    if rec.get("type") == "response_item":              # a question is a tool call, not an item_completed event: the rollout keeps no event for it
        call = rec.get("payload")
        if isinstance(call, dict) and call.get("type") == "function_call" and str(call.get("name")).endswith("request_user_input"):
            try:
                asked = tool_questions(json.loads(call.get("arguments")))
            except (ValueError, TypeError):
                asked = []
            if asked:
                return [("agent", "", call.get("call_id"), asked)]
        return []
    payload = rec.get("payload") if rec.get("type") == "event_msg" else None
    if not isinstance(payload, dict) or payload.get("type") != "item_completed":
        return []
    item = payload.get("item") if isinstance(payload.get("item"), dict) else {}
    role = {"UserMessage": "you", "AgentMessage": "agent"}.get(item.get("type"))
    if not role:
        return []
    text = "\n".join(b.get("text", "") for b in item.get("content") or []
                     if isinstance(b, dict) and isinstance(b.get("text"), str))
    return [(role, text, item.get("id"))]


def opencode_db():
    """opencode's sqlite store (`opencode.db`), where all its sessions live. Under
    $XDG_DATA_HOME/opencode, or ~/.local/share/opencode, as opencode itself finds it."""
    data = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(data, "opencode", "opencode.db")


def opencode_query(sql, args=(), unreadable=()):
    """Rows from opencode's store, opened read-only (it is opencode's, and may be in use);
    none if there is no store, and `unreadable` (none, unless a caller asks) if it cannot be read."""
    db = opencode_db()
    if not os.path.exists(db):
        return []
    try:
        con = sqlite3.connect("file:%s?mode=ro" % db, uri=True, timeout=2)
        try:
            return con.execute(sql, args).fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return unreadable


def opencode_turns(sid, last=None):
    """(role, text, message id) for an opencode session, from its `session_message` table
    (opencode 2.1.1): a row's `type` is `user`, `assistant` or `idle` (a turn marker), and its
    `data` holds the words, a user's as `text` and an assistant's as the `text` items of
    `content`, in order. Tool and reasoning items are not words (but a `question` tool item is the
    agent's question, read from `state.input` as the source's schema writes it, not from a store here), and a `synthetic` or
    `ignored` text is opencode's own note to the model. A user message repeated with no answer
    between is read once: run.sh runs a turn again when opencode's server crashes as it starts
    (a Bun bug), and the crashed attempt may already have stored the message the new one stores.
    The rows alone cannot tell that from an author who sends the same words again after a turn
    that stored no answer (an error, or Stop): that is read once too."""
    if last:        # only the last rows (the Chats list wants the last words): the newest first, then put in order
        rows = opencode_query(
            "select id, type, data from session_message where session_id = ? and type in ('user', 'assistant') "
            "order by seq desc, id desc limit ?", (sid, last))[::-1]
    else:
        rows = opencode_query(
            "select id, type, data from session_message where session_id = ? and type in ('user', 'assistant') "
            "order by seq, id", (sid,))
    out, last = [], None        # last: the (type, text) of the row before, to see a repeated message
    for mid, kind, data in rows:
        try:
            body = json.loads(data)
        except (ValueError, TypeError):
            continue
        if not isinstance(body, dict):
            continue
        before, last = last, (kind, body.get("text") if kind == "user" else None)
        if kind == "user":
            if before == last:
                continue
            items = [body]
        else:
            items = [i for i in body.get("content") or [] if isinstance(i, dict) and i.get("type") == "text"]
        for item in items:
            if isinstance(item.get("text"), str) and not item.get("synthetic") and not item.get("ignored"):
                out.append(("you" if kind == "user" else "agent", item["text"], mid))
        if kind == "assistant":             # a question is a `question` tool item; after the words, so it joins their message
            asked = [q for i in body.get("content") or [] if isinstance(i, dict) and i.get("type") == "tool" and i.get("name") == "question"
                     for q in tool_questions((i.get("state") or {}).get("input") if isinstance(i.get("state"), dict) else None)]
            if asked:
                out.append(("agent", "", mid, asked))
    return out


def opencode_answers(sid):
    """How many answers (assistant messages) opencode's store holds for the session: 0 with no store,
    None when the store is there and cannot be read (locked, corrupt), which is not the same as none."""
    rows = opencode_query("select count(*) from session_message where session_id = ? and type = 'assistant'", (sid,),
                          unreadable=None)
    if rows is None:
        return None
    return rows[0][0] if rows else 0


def kiro_home():
    """Where kiro-cli keeps its `.kiro` directory: $KIRO_HOME, else the home directory."""
    return os.environ.get("KIRO_HOME") or os.path.expanduser("~")


def kiro_messages(sid):
    """The `messages.jsonl` of a kiro session, or None. kiro-cli 2.27.1's `--v3` sessions
    (read the same under 2.31.1) are `sess_<uuid>` directories (`session.json`,
    `messages.jsonl`) under `.kiro/sessions/`, in a bucket per workspace (as a real run
    writes them); its sqlite database holds only auth and history."""
    if not sid or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,255}", sid) or ".." in sid:
        return None
    root = os.path.join(kiro_home(), ".kiro", "sessions")
    for pattern in (os.path.join(root, "*", sid, "messages.jsonl"), os.path.join(root, sid, "messages.jsonl")):
        found = sorted(glob.glob(pattern))
        if found:
            return found[0]
    return None


def kiro_turns(rec):
    """(role, text, message id) for one line of a kiro session's `messages.jsonl`, which a real
    kiro writes as `{"id", "timestamp", "payload": {"type", ...}}`. The words are a `user`
    payload's `content` and an `assistant` payload's `content` when it is something said
    (`operationType` Say). Tool calls and results, reasoning, summaries, kiro's notes and turn
    markers are not words, nor is a message kiro sent itself (a hook's, a notification, a
    synthetic one)."""
    body = rec.get("payload")
    if not isinstance(body, dict) or not isinstance(body.get("content"), str):
        return []
    meta = (body.get("_meta") or {}).get("kiro") or {}
    if body.get("type") == "user":
        if body.get("source") == "hook" or meta.get("syntheticUserMessageReason") or meta.get("notification"):
            return []
        role = "you"
    elif body.get("type") == "assistant" and body.get("operationType", "Say") == "Say":
        role = "agent"
    else:
        return []
    return [(role, body["content"], rec.get("id"))]


READERS = dict(claude=claude_turns, codex=codex_turns, opencode=opencode_turns, kiro=kiro_turns)
STORES = ("opencode",)       # the agents whose conversation is read from a store, not a transcript file


_found = {}     # (agent, sid, where the agents keep their files) -> the transcript file last found there


def transcript_file(sid, agent):
    """The file a session's transcript is in, or None (kiro's is its own `messages.jsonl`:
    `dfs_context.transcript_path` gives a chain's run log for kiro, which a chat has none of).
    Finding it is a glob (claude's over every project directory, codex's over every rollout ever
    written), and the Chats list asks for each chat's file several times, so a file that was found
    is remembered, and looked for again only when it is gone. A session's file does not move."""
    if not sid:
        return None
    key = (agent, sid, os.environ.get("HOME"), os.environ.get("CODEX_HOME"), os.environ.get("KIRO_HOME"))
    hit = _found.get(key)
    if hit and os.path.exists(hit):
        return hit
    path = kiro_messages(sid) if agent == "kiro" else dfs_context.transcript_path(sid, agent)
    if path and os.path.exists(path):
        _found[key] = path
    else:
        _found.pop(key, None)
    return path


def has_transcript(sid, agent):
    """Whether this session has a conversation to resume yet (one the screen opened and the
    author left at once has none, and the agent would refuse to resume it)."""
    if not sid:
        return False
    if agent in STORES:
        return bool(opencode_query("select 1 from session_v2 where id = ?", (sid,)))
    p = transcript_file(sid, agent)
    return bool(p and os.path.exists(p))


def transcript_mtime(sid, agent):
    """When the conversation last changed, or None."""
    if agent in STORES:
        rows = opencode_query("select time_updated from session_v2 where id = ?", (sid,))
        return rows[0][0] / 1000 if rows else None
    p = transcript_file(sid, agent)
    try:
        return os.path.getmtime(p) if p else None
    except OSError:
        return None


def opencode_context(sid):
    """`{percent, tokens, window}` for an opencode session, from the latest assistant message in its store that
    holds token counts, or None. A row's `data` carries `tokens` inline (`input`, `output`, `reasoning`, `cache.read`,
    `cache.write`: opencode's `packages/schema/src/session-message.ts` and `token-usage.ts`, v2.1.1 to 2.6.3), and the
    context the response read is `input + cache.read + cache.write`, as opencode's own `SessionCompaction.promptTokens`
    and `context._opencode_peak` count it. A message with no count, or all zero (one still being written), is passed
    over. The store names no window, so only tokens. The shape is read from opencode's source; no real opencode store
    was on the machine this was written on, so no row was read."""
    rows = opencode_query("select data from session_message where session_id = ? and type = 'assistant' order by seq desc, id desc",
                          (sid,))
    for (data,) in rows:
        try:
            body = json.loads(data)
        except (ValueError, TypeError):
            continue
        tokens = body.get("tokens") if isinstance(body, dict) else None
        if not isinstance(tokens, dict):
            continue
        cache = tokens.get("cache") if isinstance(tokens.get("cache"), dict) else {}
        used = sum(v for v in (tokens.get("input"), cache.get("read"), cache.get("write"))
                   if isinstance(v, int) and not isinstance(v, bool) and v > 0)
        if used:
            return dict(percent=None, tokens=used, window=None)
    return None


def kiro_window(messages_path):
    """The context window in tokens of the model a kiro session runs (`session.json` beside its `messages.jsonl`,
    through `dfs_context.KIRO_WINDOWS`), or None when the file, the model or its window is not known."""
    try:
        with open(os.path.join(os.path.dirname(messages_path), "session.json")) as fh:
            model = json.load(fh).get("modelId")
    except (OSError, ValueError, AttributeError):
        return None
    return dfs_context.KIRO_WINDOWS.get(model)


def context_of(sid, agent):
    """How full the chat's session is now (`dfs_context.latest_context`: `{percent, tokens, window}`, with `text` and
    `warn` from `dfs_context.describe_context` for drawing it), or None when the agent's record says nothing yet.
    opencode's sessions are in its store, read by `opencode_context`."""
    if agent in STORES:
        got = opencode_context(sid) if sid else None
    else:
        path = transcript_file(sid, agent)
        got = dfs_context.latest_context(tail_records(path), agent) if path else None
        if got and agent == "kiro" and got.get("tokens") is None and got.get("percent") is not None:
            window = kiro_window(path)
            if window:      # the session's model says how big a percent is: tokens, so the warning is the same as for the others
                got["window"], got["tokens"] = window, round(got["percent"] * window / 100)
    if got:
        got["text"], got["warn"] = dfs_context.describe_context(got)     # the words the page and the screen draw, and whether it is at the checkpoint
    return got


CHAT_AGENTS = ("claude", "codex", "opencode", "kiro")      # the agents a chat can run under, here and on the screen

TAIL_BYTES = 512 * 1024     # how much of the end of a transcript is read for the activity: a turn's tool calls are in the last of it
ROW_RACY = 0.05             # seconds: a file this young may be written again in the same clock tick, so a row read from it is not kept


def _stamp(path):
    """(mtime in ns, size) of a file, None when it is not there."""
    try:
        st = os.stat(path)
    except (OSError, TypeError):
        return None
    return (st.st_mtime_ns, st.st_size)
TARGET_CHARS = 60           # characters of a tool's command or file shown on the status line


def tool_target(name, args):
    """A short phrase for what a tool call is about: the command's first line, the file, the pattern, the address.
    Empty for a tool with none of these, and cut to TARGET_CHARS."""
    args = args if isinstance(args, dict) else {}
    key = {"Bash": "command", "Read": "file_path", "Edit": "file_path", "Write": "file_path", "NotebookEdit": "notebook_path",
           "Grep": "pattern", "Glob": "pattern", "WebFetch": "url", "WebSearch": "query",
           "Agent": "description", "Task": "description"}.get(name)
    text = args.get(key) if key else ""
    text = " ".join(str(text or "").split())
    return text if len(text) <= TARGET_CHARS else text[:TARGET_CHARS - 1] + "…"


def iso_time(text):
    """Seconds since the epoch for a transcript's ISO timestamp (`2026-12-04T14:07:00.143Z`), or None."""
    try:
        return datetime.datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def tail_records(path):
    """The JSON lines in the last TAIL_BYTES of a transcript file, as dicts, oldest first; none if it cannot be read.
    A long conversation's transcript is large and a turn's tool calls are at its end, so only that end is read. A first
    line cut by the read is dropped (one the read starts exactly at is whole and kept). If one record, such as a big
    tool result, is larger than the read, so that no whole line is left, the read goes back further, up to 16 times
    TAIL_BYTES."""
    window = TAIL_BYTES
    while True:
        try:
            with open(path, "rb") as fh:
                size = fh.seek(0, os.SEEK_END)
                start = max(0, size - window)
                fh.seek(max(0, start - 1))
                data = fh.read()
        except OSError:
            return []
        cut = start > 0 and data[:1] != b"\n"   # the byte before the read is a newline when the first line is whole
        lines = data[1:].decode("utf-8", errors="replace").splitlines() if start > 0 else data.decode("utf-8", errors="replace").splitlines()
        if cut:
            lines = lines[1:]
        if lines or start == 0 or window >= 16 * TAIL_BYTES:
            break
        window *= 2
    out = []
    for line in lines:
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict):
            out.append(rec)
    return out


def activity_of(calls, answered):
    """{tool, target, calls, running} from a turn's tool calls, oldest first, each (id, tool, target), and the ids that
    have a result; None when there are none. The latest call is the one shown, and it is `running` when it has no result.
    `calls` counts only the calls the reader saw: a reader of a transcript sees its last TAIL_BYTES, so a very long turn
    is undercounted."""
    if not calls:
        return None
    cid, tool, target = calls[-1]
    return dict(tool=tool, target=target, calls=len(calls), running=cid not in answered)


def claude_activity(path, since):
    """What claude's turn is doing, from the end of its jsonl transcript: {tool, target, calls, running}, or None when
    it has made no tool call since `since` (a time). `calls` counts the tool calls made since then, `tool` and `target`
    are the latest, and `running` is whether that one has no result yet. claude writes a line for each call and each
    result as it happens, so the end of the file is the turn as it stands."""
    calls, answered = [], set()
    for rec in tail_records(path):
        if rec.get("isSidechain"):
            continue
        at = iso_time(rec.get("timestamp"))
        if at is None or at < since:
            continue
        content = (rec.get("message") or {}).get("content")
        for b in content if isinstance(content, list) else []:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use" and rec.get("type") == "assistant":
                calls.append((b.get("id"), str(b.get("name") or ""), tool_target(b.get("name"), b.get("input"))))
            elif b.get("type") == "tool_result":
                answered.add(b.get("tool_use_id"))
    return activity_of(calls, answered)


def short(text):
    """One line, cut to TARGET_CHARS."""
    text = " ".join(str(text or "").split())
    return text if len(text) <= TARGET_CHARS else text[:TARGET_CHARS - 1] + "…"


CODEX_CMD = re.compile(r"""["']?\bcmd["']?\s*:\s*("(?:[^"\\]|\\.)*"|`[^`]*`)""")      # `"cmd":"git status"` (or a `template string`) in the script codex runs a command by
CODEX_FILE = re.compile(r"\*\*\* (?:Update|Add|Delete) File: ([^\\\n\"]+)")        # a patch's first file, in the script's string (its line ends are the two characters `\n`)
CODEX_PATH = re.compile(r"""["']?\bpath["']?\s*:\s*("(?:[^"\\]|\\.)*"|`[^`]*`)""")


def codex_call(payload):
    """(tool, target) for one tool call of a codex rollout, or None for a record that is not one. codex-cli 0.16x runs most
    tools as a `custom_tool_call` named `exec`, whose `input` is a short script calling `tools.<name>({...})`: the tool is
    that name, and the target the command (`cmd`), the patched file or the path in the script. A `function_call` (such as
    `wait`) names its tool and keeps its `arguments` as JSON, which may hold `cmd`, `command` or `path`."""
    kind, name = payload.get("type"), str(payload.get("name") or "")
    if kind == "custom_tool_call":
        script = str(payload.get("input") or "")
        inner = re.search(r"tools\.(\w+)", script)
        tool = inner.group(1) if inner else name
        target = ""
        for rx in (CODEX_CMD, CODEX_PATH):
            m = rx.search(script)
            if m:
                target = m.group(1)[1:-1]
                if target and m.group(1)[0] == '"':
                    try:
                        target = json.loads(m.group(1))
                    except ValueError:
                        pass
                break
        if not target:
            m = CODEX_FILE.search(script)
            target = m.group(1).strip() if m else ""
        return tool, short(target)
    if kind == "function_call":
        try:
            args = json.loads(payload.get("arguments") or "{}")
        except ValueError:
            args = {}
        args = args if isinstance(args, dict) else {}
        target = args.get("cmd") or args.get("command") or args.get("path") or ""
        if isinstance(target, list):
            target = " ".join(str(x) for x in target)
        return name, short(target)
    return None


def codex_activity(path, since):
    """What codex's turn is doing, from the end of its rollout: {tool, target, calls, running}, or None for no tool call
    since `since`, as `claude_activity` reads claude's. A call is a `response_item` record (see `codex_call`) with a
    `call_id`, answered by a `*_output` record of the same id. Read from codex-cli 0.161 to 0.164 rollouts."""
    calls, answered = [], set()
    for rec in tail_records(path):
        payload = rec.get("payload")
        if rec.get("type") != "response_item" or not isinstance(payload, dict):
            continue
        at = iso_time(rec.get("timestamp"))
        if at is None or at < since:
            continue
        kind = str(payload.get("type") or "")
        if kind.endswith("_output"):
            answered.add(payload.get("call_id"))
            continue
        got = codex_call(payload)
        if got:
            calls.append((payload.get("call_id"), got[0], got[1]))
    return activity_of(calls, answered)


KIRO_TARGETS = ("command", "path", "query", "pattern", "url", "includePattern", "file_path")      # the argument of a kiro tool call that says what it is about, first found


def kiro_activity(path, since):
    """What kiro's turn is doing, from the end of its `messages.jsonl`: {tool, target, calls, running}, or None for no tool
    call since `since`. A `tool_call` payload carries `toolCallId`, `toolName` and `args`, and a `tool_result` payload the same
    `toolCallId`; both sit in a record stamped `timestamp`. Read from kiro-cli 2.27 to 3.5 sessions."""
    calls, answered = [], set()
    for rec in tail_records(path):
        payload = rec.get("payload")
        if not isinstance(payload, dict):
            continue
        at = iso_time(rec.get("timestamp"))
        if at is None or at < since:
            continue
        if payload.get("type") == "tool_call":
            args = payload.get("args") if isinstance(payload.get("args"), dict) else {}
            target = next((args[k] for k in KIRO_TARGETS if args.get(k)), "")
            calls.append((payload.get("toolCallId"), str(payload.get("toolName") or ""), short(target)))
        elif payload.get("type") == "tool_result":
            answered.add(payload.get("toolCallId"))
    return activity_of(calls, answered)


OPENCODE_TARGETS = ("command", "filePath", "path", "pattern", "url", "query", "description")


def opencode_activity(sid, since):
    """What opencode's turn is doing, from the assistant messages stored since `since` (`session_message`, opencode 2.1.1):
    {tool, target, calls, running}, or None for no tool call. A tool is an item of the message's `content` with
    `type` "tool", named by `name` (or `tool`); its input is `input` or `state.input`. It is `running` only when its
    `state.status` says pending or running: a record that carries no status reads as having run. No real opencode store
    was on the machine this was written on, so the item's shape beyond `type` and `name` is read from opencode's own
    event stream (`tool_use` parts: `tool`, `state.status`, `state.input`) and not checked against a store."""
    rows = opencode_query(
        "select data from session_message where session_id = ? and type = 'assistant' and time_created >= ? order by seq, id",
        (sid, int(since * 1000)))
    calls, answered = [], set()
    for (data,) in rows:
        try:
            body = json.loads(data)
        except (ValueError, TypeError):
            continue
        for i in body.get("content") or [] if isinstance(body, dict) else []:
            if not isinstance(i, dict) or i.get("type") != "tool":
                continue
            state = i.get("state") if isinstance(i.get("state"), dict) else {}
            args = i.get("input") if isinstance(i.get("input"), dict) else state.get("input")
            args = args if isinstance(args, dict) else {}
            target = next((args[k] for k in OPENCODE_TARGETS if args.get(k)), "")
            cid = len(calls)
            calls.append((cid, str(i.get("name") or i.get("tool") or ""), short(target)))
            if state.get("status") not in ("pending", "running"):
                answered.add(cid)
    return activity_of(calls, answered)


def activity(sid, agent, since):
    """What the agent answering a turn begun at `since` is doing, for the status under "Working on it": {tool, target,
    calls, running} for the latest tool call, with `quiet`, the seconds since the transcript last changed. `quiet` never
    counts from before the turn began: a resumed chat's record may be hours old and the agent slow to write its first
    line, so it is capped at the seconds since `since`. Without a tool call this turn (or an agent whose record cannot
    be read) it is just `quiet`; None when nothing has been written yet."""
    changed = transcript_mtime(sid, agent)
    if changed is None:
        return None
    if agent == "opencode":
        found = opencode_activity(sid, since)
    else:
        path = transcript_file(sid, agent)
        reader = dict(claude=claude_activity, codex=codex_activity, kiro=kiro_activity).get(agent)
        found = reader(path, since) if reader and path else None
    now = time.time()
    return dict(found or {}, quiet=max(0, int(now - max(changed, since))))


def codex_result(lines, sid=""):
    """One turn of `codex exec --json` as the single JSON line a turn is read from, the shape
    claude's `--output-format json` prints: {session_id, is_error, result}. The id is the
    stream's `thread.started` (codex mints it, on a resumed turn too), the result is the last
    `agent_message`, and a failure is an `error` or `turn.failed` event. With nothing said at
    all, `result` is empty and the caller has the agent's stderr."""
    answer, error, done = "", "", False
    for line in lines:
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if not isinstance(rec, dict):
            continue
        kind = rec.get("type")
        if kind == "thread.started":
            sid = rec.get("thread_id") or sid
        elif kind == "item.completed" and isinstance(rec.get("item"), dict) and rec["item"].get("type") == "agent_message":
            answer = rec["item"].get("text") or answer
        elif kind == "error":
            error = rec.get("message") or error
        elif kind == "turn.failed":
            error = (rec.get("error") or {}).get("message") or error or "the turn failed"
        elif kind == "turn.completed":
            done = True
    failed = bool(error) or not done
    return dict(type="result", session_id=sid, is_error=failed, result=(error or answer) if failed else answer)


def opencode_result(lines, sid=""):
    """One turn of `opencode run --format json` as the single JSON line a turn is read from
    ({session_id, is_error, result}, as codex_result). Every event carries the `sessionID`
    (opencode mints it, on a resumed turn too). The answer is the `text` of the last step,
    after its tool calls; a failure is an `error` event (its `error.data.message`), a last step
    that ended on anything but `stop`, or one with no words. opencode 2.1.1 often ends the stream
    without the last step's `step_finish` (the process exits first), so a last step that said
    something and was not stopped is a finished one."""
    answer, error, finish = [], "", ""
    for line in lines:
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if not isinstance(rec, dict):
            continue
        sid = rec.get("sessionID") or sid
        kind, part = rec.get("type"), rec.get("part") if isinstance(rec.get("part"), dict) else {}
        if kind == "step_start":
            answer, finish = [], ""
        elif kind == "text" and isinstance(part.get("text"), str):
            answer.append(part["text"])
        elif kind == "step_finish":
            finish = part.get("reason") or "stop"
        elif kind == "error":
            err = rec.get("error") if isinstance(rec.get("error"), dict) else {}
            error = (err.get("data") or {}).get("message") or err.get("message") or err.get("name") or error or "the turn failed"
    text = "".join(answer).strip()
    failed = bool(error) or not text or finish not in ("", "stop")
    return dict(type="result", session_id=sid, is_error=failed, result=(error or text) if failed else text)


KIRO_LOG = re.compile(r"^\[(INFO|DEBUG|WARN|ERROR)\]|^\(Use `node ")
KIRO_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|[▰▱]{7} [^▰▱]*?\(\^\) \+ C to cancel")


def kiro_result(lines, sid=""):
    """One turn of `kiro-cli chat --output-format stream-json` as the single JSON line a turn is
    read from ({session_id, is_error, result}, as codex_result). Each line is `{"type", "data"}`:
    `runStarted`, `sessionUpdate`s (ACP's, the session's id in `data.sessionId`), then
    `runFinished` (`data.finalText`, the turn's words) or `runError` (`data.message`). Without a
    final text the answer is what was said since the last tool call. Lines that are not JSON are
    kiro's own words (its log, a login it could not open) and the error when no answer came."""
    chunks, final, noise, error = [], None, [], ""
    for line in lines:
        try:
            rec = json.loads(line)
        except ValueError:
            line = KIRO_ANSI.sub("", line).strip()
            if line and not KIRO_LOG.match(line):
                noise.append(line)
            continue
        if not isinstance(rec, dict):
            continue
        data = rec.get("data") if isinstance(rec.get("data"), dict) else {}
        sid = sid or dfs_context.kiro_session_id([rec])
        if rec.get("type") == "runFinished":
            if isinstance(data.get("finalText"), str):
                final = data["finalText"]
            if data.get("status") not in (None, "success"):
                error = "the turn ended: %s" % (data.get("stopReason") or data["status"])
        elif rec.get("type") == "runError":
            error = data.get("message") or "the turn failed"
        for u in dfs_context.acp_updates(rec):
            kind, content = u.get("sessionUpdate"), u.get("content")
            if kind == "tool_call":
                chunks = []
            elif kind == "agent_message_chunk" and isinstance(content, dict) and isinstance(content.get("text"), str):
                chunks.append(content["text"])
    answer = (final if final is not None else "".join(chunks)).strip()
    failed = bool(error) or not answer
    reason = error or "\n".join(noise[-3:]) or "the turn ended without an answer"
    return dict(type="result", session_id=sid, is_error=failed, result=reason if failed else answer)


PAGE_OPENING = re.compile(r"^You are talking with the author about ", re.S)
OPENING = re.compile(r"^Read \S*ROADMAP\.md\b.*(Discuss|discuss)", re.S)


def process_commands(own=()):
    """The command line of every process but ours (and `own`), one at a time: what `running_elsewhere` looks in. Reading
    them is one file per process on the machine, so a caller with many sessions to ask about makes a list of them once."""
    me = {os.getpid(), *own}
    try:
        pids = [int(p) for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        return
    for pid in pids:
        if pid in me:
            continue
        try:
            yield Path("/proc/%d/cmdline" % pid).read_bytes().replace(b"\0", b" ").decode(errors="replace")
        except OSError:
            continue


def running_elsewhere(sid, own=(), agent="claude", cmds=None):
    """Whether some process other than ours has the agent running on this session: the
    screen's chat, open now. Found by its command line (it names the session id). `cmds` is
    `list(process_commands())`, read before, for a caller that asks about many sessions."""
    if cmds is None:
        cmds = process_commands(own)
    return any(sid in cmd and agent in cmd and "--chat-turn" not in cmd for cmd in cmds)


class Chats:
    def __init__(self, on_change=None, worker=lambda: None):
        self.worker = worker        # the screen's side of the chat, if there is a screen
        self.lock = threading.RLock()
        self.on_change = on_change or (lambda: None)
        self.busy = {}      # scope -> when its turn started
        self.pending = {}   # scope -> [(a message sent, kept until every one of the scope's is in the transcript, how many of the author's messages the transcript holds once it is, how many it held when the first of them was sent)]
        self.notes = {}     # scope -> [errors], until the conversation moves on
        self.procs = {}     # scope -> the process of its headless turn, while it runs
        self.stopped = set()    # scopes whose running turn the author has just stopped
        self.compacting = set()     # scopes being compacted by summary: two turns that nothing may be sent between
        self.stops = {}     # scope -> the message whose turn was stopped, until the conversation moves on
        self.answered = {}  # scope -> how many messages the transcript held when its question dialog was answered by keys (`answer`), until it holds more
        self.kept = {}      # scope -> [(a message whose turn was stopped or failed before the transcript recorded it, how many transcript messages came before it)]
        self.row_kept = {}  # scope -> (what its Chats row was read from, the parts of the row that took reading a conversation)
        self.list_lock = threading.Lock()   # one Chats list is built at a time
        self.reading = threading.local()    # `.records`: the records read so far by the list this thread is building

    # ── the record: just the session id ────────────────────────────────────────────────
    def path(self, scope):
        return Path(dfs_runs.ensure_run_root()) / "chat" / (scope + ".json")

    def dir(self, scope):
        """The scope's steering directory: `inbox/` for the messages the turn has not read, `delivered/`
        beside it for those it has (inbox.py), and `steers.json`, where each one stood in the conversation."""
        return Path(dfs_runs.ensure_run_root()) / "chat" / scope

    def box(self, scope):
        return str(self.dir(scope) / dfs_runs.INBOX)

    def steers(self, scope):
        """[{name, text, at}] steering messages sent to this scope's turns: `at` is how many messages the
        conversation held when it was sent, which is where it shows."""
        try:
            rows = json.loads((self.dir(scope) / "steers.json").read_text())
        except (OSError, ValueError):
            return []
        return [r for r in rows if isinstance(r, dict) and isinstance(r.get("text"), str)] if isinstance(rows, list) else []

    def check(self, scope):
        if not SCOPE.fullmatch(scope or ""):
            raise ValueError("a chat is about a task, or the project")
        if task_of(scope) != "project" and not dfs_tree.exists(task_of(scope)):
            raise ValueError("no task %s" % task_of(scope))

    def new_scope(self, task):
        """The key for another chat on `task`: the first `<task>_<n>` (n from 2) with no record, steering
        directory or log of its own. The task's first chat is the task's own key and is not offered here. The project
        is a scope like a task: its further chats are `project_<n>`, the keys `renew_ended` keeps an ended one under."""
        self.check(task)
        if task_of(task) != task:
            raise ValueError("another chat is started on a task or the project, not on a chat")
        n = 2
        while any(x.exists() for x in (self.path("%s_%d" % (task, n)), self.dir("%s_%d" % (task, n)), chatlog.path("%s_%d" % (task, n)))):
            n += 1
        return "%s_%d" % (task, n)

    def add(self, task, archive_old=False):
        """Start another chat on `task` (or on `project`): take the next free key (`new_scope`) and keep it with an empty record, so a
        second call does not hand the same key out again. It shows in the Chats list once it has a title or a message.
        With `archive_old`, the task's chats that are in progress are archived first (`end`), and none is started if one
        cannot be (it is still answering): the user chose to archive the old ones, not to leave them running."""
        if archive_old:
            for c in self.list():
                if task_of(c["scope"]) == task and not c["ended"] and self.sid(c["scope"]):
                    self.end(c["scope"])
        with self.lock:
            scope = self.new_scope(task)
            p = self.path(scope)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("{}")
            chatlog.log(scope, "another chat on %s" % task)
        return self.state(scope)

    def record(self, scope):
        memo = getattr(self.reading, "records", None)       # while this thread builds the Chats list, each record is read once
        if memo is not None and scope in memo:
            return memo[scope]
        try:
            rec = json.loads(self.path(scope).read_text())
        except (OSError, ValueError):
            rec = {}
        if not isinstance(rec, dict):
            rec = {}
        if memo is not None:
            memo[scope] = rec
        return rec

    def sid(self, scope):
        return self.record(scope).get("sid", "")

    def agent(self, scope):
        """The agent this scope's conversation runs under. A conversation keeps the agent it
        began with, since none can resume another's session; one not begun yet takes the
        screen's choice (`x`). A record from before the agent was kept is claude's."""
        rec = self.record(scope)
        if not rec.get("sid"):
            return read_agent(agent_file())
        return rec.get("agent") if rec.get("agent") in AGENTS else "claude"

    def save_sid(self, scope, sid, agent):
        p = self.path(scope)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        rec = dict(sid=sid, agent=agent)
        for kept in ("ended", "backend", "title", "prior", "model", "model_agent"):       # ending a chat, the limit its backend is under, its title, its model and the earlier sessions a compaction left are kept when its session id is rewritten
            if kept in self.record(scope):
                rec[kept] = self.record(scope)[kept]
        tmp.write_text(json.dumps(rec))
        os.replace(tmp, p)

    def prior(self, scope):
        """The earlier sessions of this chat, oldest first: [{sid, agent}]. A compaction by summary goes on in a new session
        and leaves the one it summarised here, so what was said before stays readable."""
        rows = self.record(scope).get("prior")
        out, seen = [], set()
        for r in rows if isinstance(rows, list) else []:
            if isinstance(r, dict) and isinstance(r.get("sid"), str) and r.get("sid") and r["sid"] not in seen:
                seen.add(r["sid"])      # a session once: a crash between the two turns of a compaction leaves the current one here, and the next adds it again
                out.append(r)
        return out

    def set_prior(self, scope, rows):
        """Keep the earlier sessions in the scope's record, each session once. The caller holds the lock."""
        seen = set()
        rows = [r for r in rows if isinstance(r, dict) and r.get("sid") not in seen and not seen.add(r.get("sid"))]
        rec = self.record(scope)
        if rows:
            rec["prior"] = rows
        elif "prior" in rec:
            del rec["prior"]
        else:
            return
        p = self.path(scope)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(rec))
        os.replace(tmp, p)

    def earlier(self, scope, sid):
        """The messages of the earlier sessions (`prior`), then a note saying where the agent's memory of them ends: what
        `state` puts before the current session's. A session that is the current one is not an earlier one (a compaction
        keeps the old session here while its summary is being carried into the new one)."""
        out = []
        for r in self.prior(scope):
            if r["sid"] != sid:
                out += [m for m in transcript_messages(r["sid"], r.get("agent") if r.get("agent") in AGENTS else "claude") if m["role"] != "prompt"]
        if out:
            out.append(dict(role="note", text="Compacted: the agent goes on from a summary of the messages above."))
        return out

    def title(self, scope):
        """The title the author gave this chat, or "" if it has none."""
        t = self.record(scope).get("title")
        return t if isinstance(t, str) else ""

    def set_title(self, scope, text):
        """Name this chat, so the Chats list can be read, and searched, by what each is for. The text is one
        line of at most MAX_TITLE characters; blank takes the title off. A chat that has not begun can be named
        too (its record then has the title alone). `clear` deletes the record, and so the title:
        a new conversation has a new aim."""
        self.check(scope)
        title = " ".join((text or "").split()) if isinstance(text, str) or text is None else None
        if title is None:
            raise ValueError("a title is text")
        if len(title) > MAX_TITLE:
            raise ValueError("a title is %d characters or fewer" % MAX_TITLE)
        with self.lock:
            rec = self.record(scope)
            if title:
                rec["title"] = title
            elif "title" in rec:
                del rec["title"]
            else:
                return self.state(scope)
            p = self.path(scope)
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps(rec))
            os.replace(tmp, p)
            chatlog.log(scope, "chat titled: %s" % (title or "(none)"))
        self.on_change()
        return self.state(scope)

    def model(self, scope):
        """The model the author chose for this chat's next turns: "" when none (the agent's own default), and
        for a chat that has begun under another agent than the choice was made for, since a model's name is one
        agent's (claude's `opus`, kiro's `claude-opus-5.5`)."""
        rec = self.record(scope)
        name = rec.get("model")
        agent = self.agent(scope)
        if not isinstance(name, str) or agent not in MODEL_AGENTS or rec.get("model_agent") != agent:
            return ""
        return name

    def default_model(self, scope):
        """The work's default chat model for this chat's agent (the models file's `chat` role): what the chat runs
        on when it has chosen none, "" when none is set or the agent is told no model."""
        agent = self.agent(scope)
        if agent not in MODEL_AGENTS:
            return ""
        return read_models(agent=agent).get(CHAT_ROLE, "")

    def model_in_force(self, scope):
        """The model this chat's next turn is told: the chat's own choice, else the work's default, else "" (the
        agent's own)."""
        return self.model(scope) or self.default_model(scope)

    def model_choices(self, scope):
        """The models the page offers for this chat's agent, as the work does (`kiro_models()` for kiro, claude's
        aliases for claude); empty for codex and opencode, which read theirs from their own config. A name kept
        that is not listed is added."""
        agent = self.agent(scope)
        listed = kiro_models() if agent == "kiro" else list(MODEL_CHOICES.get(agent, []))
        kept = self.model(scope)
        if listed and kept and kept not in listed:
            listed.append(kept)
        return listed

    def set_model(self, scope, name):
        """Choose the model this chat's agent (claude or kiro) runs on from its next turn; "" takes the choice
        away (the agent's own default). A turn already answering is not changed. ValueError says why not."""
        self.check(scope)
        if not isinstance(name, str):
            raise ValueError("a model is a name")
        name = name.strip()
        agent = self.agent(scope)
        if agent not in MODEL_AGENTS:
            raise ValueError("%s reads its model from its own config, not from here" % agent)
        if name and name != "default" and not MODEL_NAME.match(name):
            raise ValueError("%r is not a model name: letters, digits and . _ : [ ] -, not starting with -" % name)
        if agent == "kiro" and name in MODEL_CHOICES["claude"] and name not in kiro_models():
            raise ValueError("kiro has no model %r (that is a claude name); its models are: %s" % (name, ", ".join(kiro_models())))
        with self.lock:
            rec = self.record(scope)
            if name:
                rec["model"], rec["model_agent"] = name, agent
            elif "model" in rec:
                del rec["model"]
                rec.pop("model_agent", None)
            else:
                return self.state(scope)
            p = self.path(scope)
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps(rec))
            os.replace(tmp, p)
            chatlog.log(scope, "chat model: %s" % (name or "(the agent's own)"))
        self.on_change()
        return self.state(scope)

    def backend(self, scope):
        """What the agent behind this chat last said about itself, as a fact apart from the messages: a usage
        limit (`{limit, resets, reset_at, agent, at}`), kept in the scope's record so a restart keeps it. None
        once the time it lifts has passed (when that was known), or once a later turn went by without hitting a
        limit (`turn` clears it)."""
        b = self.record(scope).get("backend")
        if not isinstance(b, dict) or not b.get("limit"):
            return None
        at = b.get("reset_at")
        if isinstance(at, (int, float)) and at <= time.time():
            return None
        if b.get("agent") != self.agent(scope):     # a chat with no session yet follows the screen's choice (`x`): another agent's limit says nothing of this one
            return None
        return b

    def set_backend(self, scope, backend):
        """Keep (or, with None, take off) the scope's backend state in its record. The caller holds the lock."""
        rec = self.record(scope)
        if backend is None and "backend" not in rec:
            return
        if backend is None:
            del rec["backend"]
        else:
            rec["backend"] = backend
        p = self.path(scope)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(rec))
        os.replace(tmp, p)

    def is_ended(self, scope, live=False, busy=False, mtime=False):
        """Ended by the author and not spoken in since: a message sent from the page or typed at the
        screen makes the transcript newer than the mark, so the chat is in progress again. Not ended
        while an agent runs on it (`live`, or `busy`: answering, or open in another terminal). A chat
        with no transcript yet reads as ended, as it was when the author ended it. `mtime` is the
        transcript's `transcript_mtime` when the caller has it (the Chats list does)."""
        ended = self.record(scope).get("ended")
        if not isinstance(ended, (int, float)) or live or busy:
            return False
        if mtime is False:
            mtime = transcript_mtime(self.sid(scope), self.agent(scope))
        return (mtime or 0) <= ended + ENDED_SLACK

    def state(self, scope):
        self.check(scope)
        with self.lock:
            sid, agent = self.sid(scope), self.agent(scope)
            messages = transcript_messages(sid, agent)
            if self.answered.get(scope) == len(messages) and messages and messages[-1].get("question"):
                messages[-1] = dict(messages[-1], answered=True)    # its keys were pressed: the card says so, claude has not recorded the result yet
            w = self.worker()
            failed = w and getattr(w, "chat_failure", lambda s: None)(scope)
            if failed:      # the screen's chat ended on its own (its opening turn failed): say why, and the message is not sent
                chatlog.log(scope, "the screen's chat ended: %s" % failed)
                self.notes[scope] = [failed]
                self.pending.pop(scope, None)
            # A message is in once the transcript holds the author's messages it was sent after, and one more.
            # Not by its text alone: an agent may record it merged with one typed before it that was never
            # submitted; then its text is within a message recorded since.
            held, texts = authors(messages), [m["text"] for m in messages if m["role"] == "you"]
            waiting = self.pending.get(scope, [])
            unrecorded = [e for e in recorded_apart(waiting, texts) if held < e[1]]
            if unrecorded:      # the recorded ones stay in the list, so the message that held them is not matched again by the rest
                messages += [dict(role="you", text=text) for text, _, _ in unrecorded]
            else:
                self.pending.pop(scope, None)
            for text, at in reversed(self.kept.get(scope, [])):     # last first, so an earlier `at` is not moved by a later insert
                messages.insert(min(at, len(messages)), dict(role="you", text=text))
            waiting_names = {m["name"] for m in dfs_runs.messages(str(self.dir(scope))) if m["state"] == "waiting"}
            for r in reversed(self.steers(scope)):      # last first, so an earlier `at` is not moved by a later insert
                messages.insert(min(r.get("at", len(messages)), len(messages)),
                                dict(role="you", text=r["text"], steer="waiting" if r.get("name") in waiting_names else "delivered"))
            messages += [dict(role="error", text=t) for t in self.notes.get(scope, [])]
            if scope in self.stops:
                messages.append(dict(role="note", text="Stopped before it answered."))
            started = self.busy.get(scope)
            live = bool(w and w.chat_live(scope))
            talking = bool(live and w.chat_active(scope))      # a background chat that is answering
            elsewhere = bool(sid) and not started and not live and running_elsewhere(sid, agent=agent)
            backend = self.backend(scope)
            hit = live and getattr(w, "chat_limit", lambda s: None)(scope)       # the screen's chat sits at its limit menu: a fact about the agent, which no turn of ours reported
            if hit and not backend:
                backend = dict(hit, agent=agent)
            earlier = self.earlier(scope, sid)
            return dict(scope=scope, title=self.title(scope), messages=earlier + messages, earlier=len(earlier), busy=bool(started) or talking,
                        ended=self.is_ended(scope, live, bool(started) or talking or elsewhere),
                        busy_for=int(time.time() - started) if started else 0,
                        activity=activity(sid, agent, started - 1) if started else None,   # -1: the turn's first line may be stamped just before it began here
                        screen=bool(w and w.has_screen), live=live,
                        elsewhere=elsewhere, agent=agent, backend=backend, context=context_of(sid, agent),
                        model=self.model(scope), model_default=self.default_model(scope), model_choices=self.model_choices(scope),   # the page's list: empty for an agent that is not told a model
                        startable=agent in CHAT_AGENTS,      # the page can start and run this chat: not for an agent it does not run (`open` and `send` refuse it)
                        compact=agent in CHAT_AGENTS and bool(sid), compact_by="command" if agent in COMPACTS else "summary",      # the page offers Compact; by the agent's own command (the session stays) or by a summary (a new session)
                        steer=bool(started or talking) and agent in STEERED)    # steer: a message sent now reaches the turn answering (a headless one through its inbox, a background chat typed into)

    def reopen(self, scope):
        """A message is sent to the chat: take off its end mark, so the chat is in progress even
        if the agent fails to answer and writes nothing to the transcript."""
        rec = self.record(scope)
        if "ended" not in rec:
            return
        del rec["ended"]
        tmp = self.path(scope).with_suffix(".tmp")
        tmp.write_text(json.dumps(rec))
        os.replace(tmp, self.path(scope))

    def expect(self, scope, message, agent, sid=None):
        """Show `message` until the transcript records it. One sent before an earlier one is recorded
        waits for the author's message after that one."""
        held = authors(transcript_messages(sid or self.sid(scope), agent))
        waiting = self.pending.get(scope, [])
        self.pending[scope] = waiting + [(message, max(held, waiting[-1][1] if waiting else 0) + 1,
                                          waiting[0][2] if waiting else held)]

    # ── a turn ────────────────────────────────────────────────────────────────────────
    def send(self, scope, message, shown=True):
        """A message to the chat's agent. `shown` is false for a command the transcript does not hold as a message
        (`compact`): it is not waited for in the conversation, and it is never steered into a turn that is answering."""
        self.check(scope)
        message = (message or "").strip()
        if not message:
            raise ValueError("a message is needed")
        if len(message) > MAX_MESSAGE:
            raise ValueError("a message is %d characters or fewer" % MAX_MESSAGE)
        agent = self.agent(scope)
        if agent not in CHAT_AGENTS:
            raise ValueError("chat on the page runs under %s or %s; the agent is %s" % (", ".join(CHAT_AGENTS[:-1]), CHAT_AGENTS[-1], agent))
        w = self.worker()
        with self.lock:
            # A chat running on this screen has the session: type into it, as the keyboard does.
            if scope not in self.busy and w and w.chat_send(scope, message):
                chatlog.log(scope, "page: message of %d characters handed to the screen's chat" % len(message))
                self.reopen(scope)
                if shown:
                    self.expect(scope, message, agent)
                self.notes.pop(scope, None)
                self.stops.pop(scope, None)
                self.on_change()
                return self.state(scope)
            if scope in self.compacting:
                raise ValueError("it is compacting: wait for it to finish")
            if scope in self.busy and agent in STEERED and shown:
                return self.steer(scope, message)
            if scope in self.busy:
                chatlog.log(scope, "page: message refused, the last turn (%ds) is still answering"
                            % (time.time() - self.busy[scope]))
                raise ValueError("it is still answering the last message")
            sid = self.sid(scope)
            if sid and running_elsewhere(sid, agent=agent):
                chatlog.log(scope, "page: message refused, another terminal has session %s open" % sid)
                raise ValueError("another terminal has this conversation open: type there, or "
                                 "close it and send from here")
            self.reopen(scope)
            if shown:
                self.expect(scope, message, agent, sid)
            self.notes.pop(scope, None)
            self.stops.pop(scope, None)
            self.unread(scope, True, "", sid, agent)    # no turn runs, so a message still waiting is left by one a restart cut off
            self.busy[scope] = time.time()
        threading.Thread(target=self.turn, args=(scope, message, sid, False, agent), daemon=True).start()
        self.on_change()
        return self.state(scope)

    def answer(self, scope, answers):
        """The author's answers to the question dialog a claude chat on the screen is waiting at, pressed into it as keys
        (`ptyrelay.claude_answer_keys`): the last message of the conversation must be the agent's question, the chat must be
        open on the screen with the question's dialog drawn (`Relay.answer`: a claude resumed at a question nobody answered shows none),
        and `answers` (one per question, `{"pick": [option numbers]}`, `{"other": "words"}`, or both for a multiple-choice question)
        must fit it, or nothing is pressed. The answer shows as the author's message once claude records the tool's result. For the questions
        typed words do not answer (several, or a multiple-choice one); a single pick-one question is answered by typing its label."""
        import ptyrelay
        self.check(scope)
        agent = self.agent(scope)
        if agent != "claude":
            raise ValueError("only a claude chat answers its question dialog by keys; %s's question is answered in the screen's terminal" % agent)
        w = self.worker()
        with self.lock:
            if scope in self.busy or not (w and w.chat_live(scope)):
                raise ValueError("the chat is not open on the screen: its question is answered there, or the answer is sent as a message")
            messages = transcript_messages(self.sid(scope), agent)
            asked = messages[-1].get("question") if messages and messages[-1]["role"] == "agent" else None
            if not asked:
                raise ValueError("the agent is not waiting for an answer")
            if self.answered.get(scope) == len(messages):
                raise ValueError("this question was already answered: claude has not recorded the result yet")
            keys = ptyrelay.claude_answer_keys(asked, answers)
            if not w.chat_answer(scope, keys):
                raise ValueError("the question's dialog is not on the screen (the chat is not open there, claude shows no dialog, or an earlier answer is still being pressed): answer it in the screen's terminal, or send a message")
            self.answered[scope] = len(messages)
            chatlog.log(scope, "page: answer to %d question(s) sent as %d keys to the screen's chat" % (len(asked), len(keys)))
            self.reopen(scope)
            self.notes.pop(scope, None)
            self.stops.pop(scope, None)
        self.on_change()
        return self.state(scope)

    def compact(self, scope):
        """Compact the chat's session so the agent has room again. An agent in `COMPACTS` is sent its own command
        (`COMPACT`) as a turn, through `send`, so the log, the inbox and the limit check are as for a message, and the
        session is the same one afterwards. Any other chat agent writes a summary and goes on in a new session
        (`compact_by_summary`). Only with a session and with no turn answering."""
        self.check(scope)
        agent = self.agent(scope)
        if agent not in CHAT_AGENTS:
            raise ValueError("%s cannot compact a chat from here; start a new chat instead" % agent)
        sid = self.sid(scope)
        if not sid or not has_transcript(sid, agent):     # a session with no conversation cannot be resumed: its turn would start a new one
            raise ValueError("there is nothing to compact yet")
        w = self.worker()
        if scope in self.busy or (w and w.chat_live(scope) and w.chat_active(scope)):
            raise ValueError("it is still answering: compact when it has finished")
        if agent not in COMPACTS:
            return self.compact_by_summary(scope, agent)
        chatlog.log(scope, "page: compact asked of session %s" % self.sid(scope))
        return self.send(scope, COMPACT, shown=False)

    def compact_by_summary(self, scope, agent):
        """Compact a chat whose agent's headless turn has no command for it: one turn asks the session for a summary of
        itself, and a second begins a new session from that summary. The chat is busy for both, and nothing can be sent
        between them. The old session stays in the record's `prior`, so the page and the screen keep showing what was
        said; if either turn fails or is stopped the chat is left on the old session, as it was."""
        w = self.worker()
        with self.lock:
            sid = self.sid(scope)
            if scope in self.busy or scope in self.compacting:      # checked again under the lock: two requests may both have passed `compact`
                raise ValueError("it is still answering: compact when it has finished")
            if w and w.chat_live(scope):
                raise ValueError("the chat is open on the screen and holds the session: close it there, then compact")
            if running_elsewhere(sid, agent=agent):
                raise ValueError("another terminal has this conversation open: close it, then compact")
            chatlog.log(scope, "page: compact by summary asked of session %s (%s)" % (sid, agent))
            self.reopen(scope)
            self.notes.pop(scope, None)
            self.stops.pop(scope, None)
            self.compacting.add(scope)
            self.busy[scope] = time.time()
        threading.Thread(target=self.summarise_then_begin, args=(scope, sid, agent), daemon=True).start()
        self.on_change()
        return self.state(scope)

    def summarise_then_begin(self, scope, sid, agent):
        """The thread of `compact_by_summary`. The chat is busy from the first turn to the end of the second (`turn` is
        told to keep it), and `compacting` while it is."""
        try:
            if not self.turn(scope, SUMMARY_ASK, sid, False, agent, keep=True):
                chatlog.log(scope, "compact: the summary was not written, the chat stays as it was")
                return
            summary = self.summary_of(sid, agent)
            if not summary:
                with self.lock:
                    self.notes[scope] = ["The agent wrote no summary, so the chat was not compacted."]
                    self.busy.pop(scope, None)
                chatlog.log(scope, "compact: no summary in session %s, the chat stays as it was" % sid)
                return
            with self.lock:
                before = self.prior(scope)
                self.set_prior(scope, before + [dict(sid=sid, agent=agent)])
            if not self.turn(scope, SEEDED + summary, "", False, agent):
                with self.lock:     # the new session did not begin: back to the old one, with what was said kept as it was
                    self.set_prior(scope, before)
                    self.save_sid(scope, sid, agent)
                    self.notes[scope] = self.notes.get(scope, []) + ["The chat was not compacted: the new session did not begin, and it is on the old one."]
                chatlog.log(scope, "compact: the new session did not begin, the chat is back on session %s" % sid)
                return
            chatlog.log(scope, "compact: session %s summarised (%d characters), the chat goes on in %s" % (sid, len(summary), self.sid(scope)))
        finally:
            with self.lock:
                self.compacting.discard(scope)
                self.busy.pop(scope, None)      # the turn that ended the chain left it only if it failed before the second began
            self.on_change()

    def summary_of(self, sid, agent):
        """What the agent answered to the last `SUMMARY_ASK` in its session: its words after that message, whole (a summary over
        `SUMMARY_CAP` characters loses its middle, marked). Empty if the transcript holds no answer to it."""
        messages = transcript_messages(sid, agent)
        asked = [i for i, m in enumerate(messages) if m["role"] == "prompt" and m["text"].startswith(SUMMARY_ASK)]
        if not asked:
            return ""
        text = "\n\n".join(m["text"] for m in messages[asked[-1] + 1:] if m["role"] == "agent").strip()
        if len(text) > SUMMARY_CAP:     # keep both ends: the start says what the work is, the end what is left to do
            keep = (SUMMARY_CAP - len(SUMMARY_CUT)) // 2
            text = text[:keep] + SUMMARY_CUT + text[-keep:]
        return text

    def steer(self, scope, message):
        """A message sent while the headless turn answers: left in the scope's inbox, where the hooks the
        turn runs under (run.sh `--chat-turn`, inbox.py) hand it to the agent's next request, or as one more
        turn if it is about to stop. The caller holds the lock."""
        name = dfs_runs.post_message(str(self.dir(scope)), message)
        rows = self.steers(scope) + [dict(name=name, text=message, at=self.held(scope))]
        d = self.dir(scope)
        tmp = d / ".steers.tmp"
        tmp.write_text(json.dumps(rows))
        os.replace(tmp, d / "steers.json")
        chatlog.log(scope, "page: message of %d characters left in the inbox of the turn answering (%ds in)"
                    % (len(message), time.time() - self.busy[scope]))
        self.notes.pop(scope, None)
        self.on_change()
        return self.state(scope)

    def unread(self, scope, stopped, error, sid, agent):
        """What becomes of the steering messages the turn that just ended never read (it ended before
        its hooks fired again). A turn that was answered sends them as one new turn on the same session, which
        the caller starts: the text is returned, and they show as the author's sent messages from then on.
        A turn that was stopped or failed drops them, and says so. The caller holds the lock."""
        names = [m["name"] for m in dfs_runs.messages(str(self.dir(scope))) if m["state"] == "waiting"]
        if not names:
            return ""
        texts = dfs_inbox.take(self.box(scope), names)
        gone = set(names)
        rows = self.steers(scope)
        keep = [r for r in rows if r.get("name") not in gone]
        d = self.dir(scope)
        (d / ".steers.tmp").write_text(json.dumps(keep))
        os.replace(d / ".steers.tmp", d / "steers.json")
        if stopped or error:
            chatlog.log(scope, "turn: %d steering message(s) were never read and are dropped" % len(texts), "\n\n".join(texts))
            # dropped from the box, but not lost to the author: the note shows the text, to send again if it still matters
            self.notes[scope] = self.notes.get(scope, []) + [
                "%d message(s) sent during the turn were never read and are not sent: %s" % (len(texts), " / ".join(texts))]
            return ""
        text = "\n\n".join(texts)
        chatlog.log(scope, "turn: %d steering message(s) arrived after the last step and go as the next turn" % len(texts))
        self.expect(scope, text, agent, sid)
        self.busy[scope] = time.time()
        return text

    def keep_unrecorded(self, scope, sid, agent):
        """A turn that was stopped or failed ended without the agent recording some message sent to it, so
        `pending` would wait for a transcript message that never comes, and drop the message once a later one
        is recorded. Move each such message to `kept`, where it stays in the conversation at the place it was
        sent. The caller holds the lock."""
        waiting = self.pending.get(scope, [])
        messages = transcript_messages(sid, agent)
        held = authors(messages)
        # as `state` counts: one the transcript holds enough of the author's messages for is recorded, under
        # whatever text, and showing it again from `kept` would show it twice
        gone = [e for e in recorded_apart(waiting, [m["text"] for m in messages if m["role"] == "you"]) if held < e[1]]
        if not gone:
            return
        self.kept[scope] = self.kept.get(scope, []) + [(text, len(messages)) for text, _, _ in gone]
        left = [e for e in waiting if not any(e is g for g in gone)]
        if left:
            self.pending[scope] = left
        else:
            self.pending.pop(scope, None)

    def held(self, scope):
        """How many messages the conversation shows now, the author's sent ones not yet recorded among
        them, and so where a steering message sent now stands."""
        st = self.state(scope)
        return sum(m["role"] in ("prompt", "you", "agent") and "steer" not in m for m in st["messages"][st["earlier"]:])

    def interrupt(self, scope):
        """Stop pressed: end what the chat is doing and leave the conversation as it is. The screen's
        chat (a background agent) is sent that agent's own interrupt keys (ptyrelay's INTERRUPT); a headless turn's process is ended
        as ctrl-c would, and the turn then says it was interrupted rather than that it failed."""
        self.check(scope)
        w = self.worker()
        with self.lock:
            if scope in self.busy:
                p = self.procs.get(scope)
                if p is not None and p.poll() is not None:     # the agent has answered; the turn is only writing it down
                    chatlog.log(scope, "page: stop, the turn had already answered")
                else:
                    chatlog.log(scope, "page: stop, ending the turn (%ds in)" % (time.time() - self.busy[scope]))
                    self.stopped.add(scope)
                    self.end_turn(scope)
            elif w and (dropped := w.chat_interrupt(scope)) is not None:
                chatlog.log(scope, "page: stop, interrupt sent to the screen's chat")
                if dropped:     # the message was stopped before it was typed: it is not sent, and not shown as sent
                    chatlog.log(scope, "page: stop, %d message(s) were never typed" % dropped)
                    kept = self.pending.get(scope, [])[:-dropped]      # the last ones sent: an earlier one was typed
                    if kept:
                        self.pending[scope] = kept
                    else:
                        self.pending.pop(scope, None)
                    self.stops[scope] = True
            else:
                chatlog.log(scope, "page: stop, nothing was answering")
        self.on_change()
        return self.state(scope)

    def end_turn(self, scope):
        """Stop the headless turn's process if it has started (else `started` does as it does)."""
        p = self.procs.get(scope)
        if p is None or p.poll() is not None:
            return
        signal_turn(p, signal.SIGTERM)      # the group: the agent, which stops what it started, and the reader after it

        def reap():
            try:
                p.wait(TURN_GRACE)
            except subprocess.TimeoutExpired:
                signal_turn(p, signal.SIGKILL)
        threading.Thread(target=reap, daemon=True).start()

    def started(self, scope, p):
        with self.lock:
            self.procs[scope] = p
            if scope in self.stopped:       # Stop was pressed before the process existed
                self.end_turn(scope)

    def argv(self):
        return [str(dfs_paths.SCRIPTS / "run.sh")]

    def turn(self, scope, message, sid, opening=False, agent="claude", keep=False):
        """One headless turn, run to its end. True if the agent answered it: not stopped, not failed. `keep` leaves the
        chat busy when it did (a compaction goes on with a second turn); the caller then ends the busy mark."""
        error, new_sid, began, said, stdout = "", sid, time.time(), "", ""
        chatlog.log(scope, "turn: %s, %d characters, session %s" % (
            "opening" if opening else "message", len(message), sid or "(new)"))
        rc = None
        try:
            env = dict(os.environ)
            if opening:
                env["CHAT_OPENING"] = "1"      # nobody has spoken: the turn is the summary, unprompted
            env.pop("RUNDIR", None)
            env.pop("CHAT_SID", None)
            env.pop("CHAT_RESUME", None)
            env.pop("CHAT_INBOX", None)
            env.pop("CHAT_MODEL", None)
            chosen = self.model_in_force(scope)
            if chosen and agent == self.agent(scope):
                env["CHAT_MODEL"] = chosen     # run.sh adds `--model` for claude and kiro, a first turn or a resumed one
            if agent in STEERED:
                env["CHAT_INBOX"] = self.box(scope)      # run.sh names it in the agent's hooks
            if not new_sid and agent == "claude":
                # chosen here, not by run.sh, so a first turn that is stopped still has its session
                new_sid = str(uuid.uuid4())
            if new_sid:         # codex, opencode and kiro mint their own: a first turn has none to name, and is read from the stream
                env["CHAT_SID"] = new_sid
            if sid:
                # Resume only a session that has a transcript: one the screen made and the
                # author left at once has none, and `--resume` would refuse it.
                if has_transcript(sid, agent):
                    env["CHAT_RESUME"] = "1"
            r = run_turn(self.argv() + ["--" + agent] * (agent != "claude") + ["--chat-turn", scope], message, dfs_paths.work_root(), env,
                         on_start=lambda p: self.started(scope, p))
            rc = r.returncode
            stdout = r.stdout or ""
            out = {}
            try:
                out = json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {}
            except ValueError:
                pass
            if r.returncode == 0 and isinstance(out, dict) and not out.get("is_error"):
                new_sid = out.get("session_id") or sid
            else:
                error = ((out.get("result") if isinstance(out, dict) else "") or r.stderr.strip()
                         or r.stdout.strip() or "the agent exited %d" % r.returncode)[-600:]
                if not new_sid and isinstance(out, dict):
                    new_sid = out.get("session_id") or ""      # it minted a session before it failed: the message is in it
        except subprocess.TimeoutExpired as e:
            error = "no answer in %d minutes" % (TURN_TIMEOUT // 60)
            said = "\n".join(x for x in (e.stderr, e.output) if isinstance(x, str) and x.strip())[-600:]
        except OSError as e:
            error = "could not start the agent: %s" % e
        except Exception as e:      # the turn's thread would die unseen, and the page wait forever
            error = "the turn failed: %s: %s" % (type(e).__name__, e)
        with self.lock:
            stopped = scope in self.stopped
        if stopped:
            error = ""      # ended on purpose: not a failure, whatever the killed agent left behind
        # a first turn that codex, opencode or kiro did not finish names no session to record, so
        # the message is in one of the agent's own that nothing here knows: say so
        lost = ("%s: %s had not recorded a session to continue" % ("the chat did not open" if opening else "the agent has no record of the message", agent)
                if agent != "claude" and not new_sid and (error or stopped) else "")
        chatlog.log(scope, "turn: %s after %ds, rc=%s, session %s" % (
            "STOPPED" if stopped else "FAILED" if error else "answered", time.time() - began, rc, new_sid or "(none)"),
            (error + "\n" + said) if said else error)
        with self.lock:
            if new_sid and new_sid != sid:
                self.save_sid(scope, new_sid, agent)
            if error or lost:
                self.notes[scope] = [x for x in (error, lost) if x]
            if stopped:
                self.stops[scope] = True
                saved = self.record(scope).get("backend")
                if isinstance(saved, dict) and saved.get("agent") != agent:     # a turn under another agent went by: the old limit is not this one's
                    self.set_backend(scope, None)
            elif error:     # a turn that failed says whether it was the limit; one that answered, or failed otherwise, lifts it
                hit, resets = turn_limit(agent, stdout, error)
                self.set_backend(scope, dict(limit=True, resets=resets, reset_at=dfs_limit.reset_at(resets, time.time()),
                                             agent=agent, at=time.time()) if hit else None)
                if hit:
                    chatlog.log(scope, "turn: the agent hit a usage limit%s" % (", " + resets if resets else ""))
            else:
                self.set_backend(scope, None)
            if stopped or error or lost:
                self.keep_unrecorded(scope, new_sid or sid, agent)
            self.stopped.discard(scope)
            self.procs.pop(scope, None)
            answered = not (stopped or error or lost)
            if not (keep and answered):
                self.busy.pop(scope, None)
            # A compaction's first turn is followed by its second, not by the steering messages: they wait for the second's end
            follow = "" if (keep and answered) else self.unread(scope, stopped, error, new_sid or sid, agent)
        self.on_change()
        if follow:
            threading.Thread(target=self.turn, args=(scope, follow, new_sid or sid, False, agent), daemon=True).start()
        return answered

    def renew_ended(self, scope):
        """Pressing "chat about the project" after the project chat was ended starts a new one. The ended
        conversation is not thrown away: its record, steering directory and log move to the next free
        `project_<n>` key (as a task's further chats are `W1_2`), still ended, so it stays in the Archived list,
        and `project` is free for the new chat. Only the project chat: a task's chat keeps its conversation,
        which a later message picks up. True if it was renewed."""
        if scope != "project":
            return False
        self.check(scope)
        with self.lock:
            if not self.state(scope)["ended"]:
                return False
            if not self.sid(scope):
                chatlog.log(scope, "the project chat was ended: a new one starts")
                self.clear(scope)
                return True
            # No `chat_close` here, unlike `clear`: `state()["ended"]` was true above, so no turn is live to close.
            kept = self.new_project_scope()
            chatlog.log(scope, "the project chat was ended: a new one starts, and this one is kept as %s" % kept)
            dfs_inbox.remove_kiro_agent(str(dfs_paths.work_root()), dfs_inbox.kiro_agent_for(self.box(scope)))   # kiro's agent is over the box that moves
            moved = []
            try:
                for was, now in ((self.dir(scope), self.dir(kept)), (chatlog.path(scope), chatlog.path(kept)), (self.path(scope), self.path(kept))):
                    if was.exists():
                        os.replace(was, now)        # the record last: it is what makes the new key a chat
                        moved.append((was, now))
            except OSError:
                for was, now in reversed(moved):    # all or nothing: a half-moved chat would have its directory under one key and its record under another
                    os.replace(now, was)
                chatlog.log(scope, "the move to %s failed and was put back" % kept)
                raise
            for table in (self.pending, self.kept, self.notes, self.stops, self.row_kept):
                table.pop(scope, None)
        self.on_change()
        return True

    def new_project_scope(self):
        """The next free `project_<n>` (n from 2) for a project chat that was ended and made way for a new one."""
        n = 2
        while any(x.exists() for x in (self.path("project_%d" % n), self.dir("project_%d" % n), chatlog.path("project_%d" % n))):
            n += 1
        return "project_%d" % n

    def open(self, scope, fresh=False, summary=False):
        """The page opened this chat. A conversation that has begun is left as it is. A new one starts
        no agent until `summary` asks for the opening: the agent the screen runs for it does (that is
        where the page's chats live), and with no screen the page runs the opening turn itself. Without
        `summary` the author's first message starts it, with the task's framing (`run.sh --chat-turn`).
        `fresh` is the page's "Chat about the project" button: an ended project chat is not resumed
        (`renew_ended`)."""
        self.check(scope)
        if fresh:
            self.renew_ended(scope)
        w = self.worker()
        note = ""
        agent = self.agent(scope)
        if agent in CHAT_AGENTS:
            sid = self.sid(scope)
            began = has_transcript(sid, agent) or bool(w and w.chat_live(scope))
            if not began and summary:
                chatlog.log(scope, "page: opened a new chat%s" % (", on the screen" if w and w.has_screen else ""))
                if w and w.has_screen:
                    try:
                        w.chat_open(scope)
                    except ValueError as e:
                        note = str(e)
                        chatlog.log(scope, "page: the screen would not start the chat: %s" % e)
                else:
                    with self.lock:
                        if scope not in self.busy:
                            self.busy[scope] = time.time()
                            self.notes.pop(scope, None)
                            threading.Thread(target=self.turn, args=(scope, "", sid, True, agent), daemon=True).start()
            self.on_change()
        return dict(self.state(scope), note=note)

    def row_key(self, scope, sid, agent):
        """What a row of the Chats list is read from, as stamps: the chat's record (its earlier sessions are in
        it) and the transcript of the session and of each earlier one (opencode's are in one store, so its
        file and journal). Stat only. The key, and the newest mtime in it (ns)."""
        sessions = [(sid, agent)] + [(r["sid"], r.get("agent") if r.get("agent") in AGENTS else "claude")
                                     for r in self.prior(scope) if r["sid"] != sid]
        stamps = [_stamp(self.path(scope))]
        for s, a in sessions:
            if a in STORES:
                db = opencode_db()
                stamps += [_stamp(db), _stamp(db + "-wal")]
            else:
                stamps.append(_stamp(transcript_file(s, a)))
        return (tuple(sessions), tuple(stamps)), max((st[0] for st in stamps if st), default=0)

    def row_parts(self, scope, sid, agent):
        """The parts of a Chats row that come from reading a conversation: its last words (read from the end of the
        transcript, not the whole of it: `last_message`; an earlier session's when this one has none yet, as a
        compaction by summary leaves it), when it last changed, and how full its context is. Kept (`row_kept`) while
        the files they were read from are as they were."""
        got = last_message(sid, agent)
        if got is None:     # what a compaction by summary left: the chat view shows it too
            for r in reversed(self.prior(scope)):
                if r["sid"] != sid:
                    got = last_message(r["sid"], r.get("agent") if r.get("agent") in AGENTS else "claude")
                    if got is not None:
                        break
        role, text = got or ("", "")
        return dict(has=got is not None, role=role, last=text[:160],
                    mtime=transcript_mtime(sid, agent), context=context_of(sid, agent))

    def list(self):
        """Every conversation there is, newest first: what the page's Chats section shows. Reading a conversation is
        the cost of a row and grows with the chat, so a row's parts are kept while the record and transcripts they came
        from are as they were (`row_key`; a file as new as the clock can tell apart is never trusted, since a write in
        the same tick keeps the mtime); what changes without a file (is an agent running on it, is it answering, who
        has it open) is asked each time. One list is built at a time, so a page that asks while the server's first
        build runs waits for it and then finds every row kept, and does not read every transcript again beside it."""
        with self.list_lock:
            self.reading.records = {}       # a row asks for its record seven times; the list changes none, so it is read once
            try:
                return self.build_list()
            finally:
                self.reading.records = None

    def build_list(self):
        out = []
        w = self.worker()
        d = Path(dfs_runs.ensure_run_root()) / "chat"
        cmds = None     # the processes, read once and only if a chat needs them
        now = time.time_ns()
        files = sorted(d.glob("*.json")) if d.is_dir() else []
        names = {p.stem for p in files}
        for gone in [s for s in self.row_kept if s not in names]:
            self.row_kept.pop(gone, None)     # a chat that was deleted keeps no row
        for p in files:
            scope = p.stem
            if not SCOPE.fullmatch(scope) or (task_of(scope) != "project" and not dfs_tree.exists(task_of(scope))):
                continue
            sid, agent = self.sid(scope), self.agent(scope)
            key, newest = self.row_key(scope, sid, agent)
            kept = self.row_kept.get(scope)
            if kept and kept[0] == key:
                parts = kept[1]
            else:
                parts = self.row_parts(scope, sid, agent)
                if newest < now - int(ROW_RACY * 1e9) and self.row_key(scope, sid, agent)[0] == key:
                    self.row_kept[scope] = (key, parts)
                else:
                    self.row_kept.pop(scope, None)
            live = bool(w and w.chat_live(scope))
            busy = scope in self.busy or bool(live and w.chat_active(scope))
            title = self.title(scope)
            if not parts["has"] and not live and not busy and not title:     # a chat named before it began is kept in the list
                continue
            marked = isinstance(self.record(scope).get("ended"), (int, float))
            elsewhere = False
            if marked and not live and not busy and bool(sid):
                if cmds is None:
                    cmds = list(process_commands())
                elsewhere = running_elsewhere(sid, agent=agent, cmds=cmds)
            updated = parts["mtime"] or p.stat().st_mtime
            out.append(dict(scope=scope, title=title, role=parts["role"], last=parts["last"],
                            updated=updated, live=live, busy=busy, agent=agent, backend=self.backend(scope),
                            context=dict(parts["context"]) if parts["context"] else None,
                            ended=self.is_ended(scope, live, busy or elsewhere, mtime=parts["mtime"])))
        return sorted(out, key=lambda c: -c["updated"])

    def end(self, scope):
        """Done with this chat: its agent is stopped and it is marked archived, so the Chats list can keep
        what is in progress apart from what is over. The conversation stays and can be read; a message
        sent to it later (here or at the screen) makes it in progress again. A chat with no
        conversation has nothing to mark."""
        self.check(scope)
        with self.lock:
            if scope in self.busy:
                raise ValueError("it is still answering: stop it or wait for it")
            rec = self.record(scope)
            if not rec.get("sid"):
                raise ValueError("there is no conversation to archive: a chat that only has a title is dropped by blanking the title")
            w = self.worker()
            if w and w.chat_active(scope):
                raise ValueError("it is still answering: stop it or wait for it")
            if not (w and w.chat_live(scope)) and running_elsewhere(rec["sid"], agent=self.agent(scope)):
                chatlog.log(scope, "page: archive refused, another terminal has session %s open" % rec["sid"])
                raise ValueError("another terminal has this conversation open: close it there, then archive it")
            chatlog.log(scope, "page: chat archived (session %s)" % rec["sid"])
            if w:
                w.chat_close(scope, why="ended")
            rec["ended"] = time.time()
            tmp = self.path(scope).with_suffix(".tmp")
            tmp.write_text(json.dumps(rec))
            os.replace(tmp, self.path(scope))
        self.on_change()
        return self.state(scope)

    def unarchive(self, scope):
        """The opposite of `end`: take the archive mark off, so the chat is in progress again without a
        message being sent to it. The conversation was kept, so nothing else changes. A chat that is not
        archived (as the list reads it) has nothing to take off."""
        self.check(scope)
        with self.lock:
            if not self.state(scope)["ended"]:
                raise ValueError("this chat is not archived")
            chatlog.log(scope, "page: chat unarchived (session %s)" % self.sid(scope))
            self.reopen(scope)
        self.on_change()
        return self.state(scope)

    def clear(self, scope):
        """Start over: the next message is a new session. The old one stays in the agent's own history."""
        self.check(scope)
        with self.lock:
            if scope in self.busy:
                raise ValueError("it is still answering: wait for it")
            w = self.worker()
            chatlog.log(scope, "page: new chat, ending the old one (session %s)" % (self.sid(scope) or "none"))
            if w:
                w.chat_close(scope)                  # the agent running on it goes with it
            try:
                self.path(scope).unlink()
            except OSError:
                pass
            self.pending.pop(scope, None)
            self.kept.pop(scope, None)
            self.notes.pop(scope, None)
            self.stops.pop(scope, None)
            dfs_inbox.remove_kiro_agent(str(dfs_paths.work_root()), dfs_inbox.kiro_agent_for(self.box(scope)))   # kiro's agent over its box
            shutil.rmtree(self.dir(scope), ignore_errors=True)      # its steering messages go with it
        self.on_change()
        return self.state(scope)


def claim(scope, agent="claude"):
    """For the screen's `c`: the session to open for this scope, as (sid, resume). The record
    is made now, before the chat starts, so the page can resume it, and `resume` is whether
    there is a transcript to resume (else it starts the session under that id). An agent that
    mints its own id (codex, opencode, kiro) has none to name for a new conversation: it comes back ("", False)
    and run.sh records the id once the opening turn has made it (`save`)."""
    chats = Chats()
    chats.check(scope)
    sid = chats.sid(scope)
    if sid and chats.agent(scope) != agent:
        raise ValueError("the %s conversation is %s's" % (scope, chats.agent(scope)))
    if agent != "claude":
        return (sid, True) if has_transcript(sid, agent) else ("", False)
    if not sid:
        sid = str(uuid.uuid4())
        chats.save_sid(scope, sid, "claude")
    p = dfs_context.transcript_path(sid, "claude")
    return sid, bool(p and os.path.exists(p))


def save(scope, sid, agent):
    """The conversation for this scope is session `sid` under `agent` (run.sh, once codex has
    minted the id of a chat the screen opened)."""
    chats = Chats()
    chats.check(scope)
    chats.save_sid(scope, sid, agent)


def main(argv):
    """`--codex-result [sid]`, `--opencode-result [sid]`, `--kiro-result [sid]`: that agent's
    JSON stream of a turn on stdin, the turn's one JSON line on stdout (exit 1 if it failed).
    `--opencode-answers sid`: how many answers opencode's store holds for a session (`unreadable`
    when it cannot be read).
    `--save scope sid agent`: record a scope's conversation."""
    results = {"--codex-result": codex_result, "--opencode-result": opencode_result, "--kiro-result": kiro_result}
    if argv[:1] and argv[0] in results:
        out = results[argv[0]](sys.stdin, argv[1] if len(argv) > 1 else "")
        print(json.dumps(out))
        return 1 if out["is_error"] else 0
    if argv[:1] == ["--opencode-answers"] and len(argv) == 2:
        answers = opencode_answers(argv[1])
        print("unreadable" if answers is None else answers)
        return 0
    if argv[:1] == ["--save"] and len(argv) == 4:
        save(*argv[1:])
        return 0
    print("usage: chat.py --codex-result [sid] | --opencode-result [sid] | --kiro-result [sid]"
          " | --opencode-answers sid | --save scope sid agent", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
