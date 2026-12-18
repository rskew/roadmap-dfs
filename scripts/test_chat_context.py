#!/usr/bin/env python3
"""How full a chat's session is now (`context.latest_context`, `Chats.state()["context"]`).

The kiro record is the shape a real kiro-cli 3.10.2 `--v3` session writes to `messages.jsonl`
(`session_metadata` with key `contextUsage`, a percent only); claude's and codex's are the
fields `peak_and_turns` already reads. Each agent has a reading that FALLS, as after a compaction:
the latest is wanted, not the peak.

Run:  python3 roadmap-dfs/scripts/test_chat_context.py
"""
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import chat as dfs_chat      # noqa: E402
import context as dfs_context   # noqa: E402


def claude(read, created):
    return {"type": "assistant", "message": {"id": "m%d" % read, "usage": {"input_tokens": 2, "cache_read_input_tokens": read, "cache_creation_input_tokens": created}}}


def codex(used, window):
    return {"type": "event_msg", "payload": {"type": "token_count", "info": {"last_token_usage": {"input_tokens": used}, "model_context_window": window}}}


def kiro(percent):
    return {"id": "x", "payload": {"type": "session_metadata", "key": "contextUsage", "value": {"usagePercentage": percent}, "executionId": "e"}}


class LatestContext(unittest.TestCase):
    def test_a_usage_limit_notice_is_no_reading(self):
        limit = {"type": "assistant", "message": {"id": "lim", "model": "<synthetic>", "usage": {
            "input_tokens": 0, "output_tokens": 0, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}}}
        got = dfs_context.latest_context([claude(150_000, 0), limit], "claude")
        self.assertEqual(got["tokens"], 150_000)
        self.assertIsNone(dfs_context.latest_context([limit], "claude"))
        zero = {"type": "assistant", "message": {"id": "z", "usage": {"cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}}}
        self.assertEqual(dfs_context.latest_context([claude(150_000, 0), zero], "claude")["tokens"], 150_000)
        self.assertEqual(dfs_context.latest_context([codex(90_000, 200_000), codex(0, 200_000)], "codex")["tokens"], 90_000)
        # the peak reading is untouched by the notice
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "t.jsonl"
            f.write_text("\n".join(json.dumps(r) for r in [claude(150_000, 0), limit]) + "\n")
            self.assertEqual(dfs_context.peak_and_turns(str(f), "claude")[0], 150_000)

    def test_claude_is_the_last_reading_not_the_peak(self):
        got = dfs_context.latest_context([claude(150_000, 5_000), {"type": "user"}, claude(20_000, 1_000)], "claude")
        self.assertEqual(got, dict(percent=None, tokens=21_000, window=None))

    def test_claude_reads_the_size_after_a_compaction_from_its_boundary_until_the_next_reply(self):
        boundary = {"type": "system", "subtype": "compact_boundary",
                    "compactMetadata": {"trigger": "manual", "preTokens": 150_000, "postTokens": 1_740}}
        got = dfs_context.latest_context([claude(150_000, 5_000), boundary], "claude")
        self.assertEqual(got, dict(percent=None, tokens=1_740, window=None))
        got = dfs_context.latest_context([claude(150_000, 5_000), boundary, claude(2_000, 500)], "claude")
        self.assertEqual(got["tokens"], 2_500, "a reply after it is the reading")
        self.assertIsNone(dfs_context.latest_context([{"type": "system", "subtype": "compact_boundary"}], "claude"))

    def test_codex_has_a_percent_from_its_window(self):
        got = dfs_context.latest_context([codex(100_000, 200_000), codex(50_000, 200_000)], "codex")
        self.assertEqual(got, dict(percent=25.0, tokens=50_000, window=200_000))

    def test_kiro_is_a_percent_only_and_falls_after_a_compaction(self):
        got = dfs_context.latest_context([kiro(2.3257), {"payload": {"type": "user"}}, kiro(0.7224)], "kiro")
        self.assertEqual(got, dict(percent=0.7, tokens=None, window=None))

    def test_no_reading_is_none_not_zero(self):
        for agent in ("claude", "codex", "kiro", "opencode"):
            self.assertIsNone(dfs_context.latest_context([{"type": "user"}, "junk"], agent), agent)


class Described(unittest.TestCase):
    def test_the_words_give_what_the_agent_said_and_no_more(self):
        d = dfs_context.describe_context
        self.assertEqual(d(dict(percent=42.0, tokens=84_300, window=200_000)), ("context 84k of 200k (42%)", False))
        self.assertEqual(d(dict(percent=None, tokens=420, window=None)), ("context 420", False))
        self.assertEqual(d(dict(percent=None, tokens=1_250_000, window=None)), ("context 1.2M", True))
        self.assertEqual(d(dict(percent=2.3, tokens=None, window=None)), ("context 2.3%", False))
        self.assertIsNone(d(None))

    def test_the_warning_starts_at_the_checkpoint_and_keeps_the_number(self):
        d = dfs_context.describe_context
        self.assertFalse(d(dict(percent=69.9, tokens=dfs_context.CHECKPOINT - 1, window=200_000))[1])
        text, warn = d(dict(percent=70.0, tokens=dfs_context.CHECKPOINT, window=200_000))
        self.assertTrue(warn)
        self.assertEqual(text, "context 140k of 200k (70%)")
        self.assertTrue(d(dict(percent=71.0, tokens=None, window=None))[1])      # a percent alone: kiro
        self.assertFalse(d(dict(percent=69.0, tokens=None, window=None))[1])


class ChatState(unittest.TestCase):
    def test_state_carries_the_context_of_the_transcript(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "messages.jsonl"
            path.write_text("".join(json.dumps(r) + "\n" for r in (kiro(40.0), kiro(12.5))))
            with mock.patch.object(dfs_chat, "transcript_file", return_value=str(path)):
                self.assertEqual(dfs_chat.context_of("sess_1", "kiro"),
                                 dict(percent=12.5, tokens=None, window=None, text="context 12%", warn=False))
            with mock.patch.object(dfs_chat, "transcript_file", return_value=None):
                self.assertIsNone(dfs_chat.context_of("", "claude"))


class KiroWindow(unittest.TestCase):
    """A kiro percent is of the model's window, which `session.json` names the model of: 1M for the 4.6 and later
    claude models and 200k for the 4.5 ones (`kiro-cli chat --v3 --list-models`, 3.10.2), so 70 percent is 700k tokens
    on one and 140k on the other."""
    def session(self, model, percent):
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (d / "messages.jsonl").write_text(json.dumps(kiro(percent)) + "\n")
        if model:
            (d / "session.json").write_text(json.dumps({"modelId": model}))
        self.enterContext(mock.patch.object(dfs_chat, "transcript_file", return_value=str(d / "messages.jsonl")))

    def test_the_model_turns_a_percent_into_tokens_and_the_warning_is_the_checkpoint(self):
        self.session("claude-sonnet-5.5", 15.0)
        got = dfs_chat.context_of("s", "kiro")
        self.assertEqual((got["tokens"], got["window"], got["text"], got["warn"]), (150_000, 1_000_000, "context 150k of 1M (15%)", True))
        self.session("claude-sonnet-5.5", 13.0)
        self.assertFalse(dfs_chat.context_of("s", "kiro")["warn"], "130k tokens of 1M: 13 percent, well under 70")
        self.session("claude-sonnet-4.5", 70.0)
        self.assertEqual((dfs_chat.context_of("s", "kiro")["tokens"], dfs_chat.context_of("s", "kiro")["warn"]), (140_000, True))

    def test_a_model_not_listed_or_no_session_file_stays_a_percent(self):
        for model in ("a-new-model", None):
            self.session(model, 42.0)
            got = dfs_chat.context_of("s", "kiro")
            self.assertEqual((got["tokens"], got["window"], got["text"], got["warn"]), (None, None, "context 42%", False), model)


class OpencodeContext(unittest.TestCase):
    """The row is shaped as opencode's `session_message` assistant rows are described by tools that read them
    (`tokens` inline: input, output, reasoning, cache.read, cache.write); no opencode store was on this machine."""
    def store(self, rows):
        d = Path(self.enterContext(tempfile.TemporaryDirectory())) / "opencode"
        d.mkdir()
        db = sqlite3.connect(d / "opencode.db")
        db.execute("create table session_message (id text primary key, session_id text not null, type text not null, seq integer not null, time_created integer not null, time_updated integer not null, data text not null)")
        for i, (sid, kind, data) in enumerate(rows):
            db.execute("insert into session_message values (?, ?, ?, ?, 1, 1, ?)", ("m%d" % i, sid, kind, i, json.dumps(data)))
        db.commit()
        db.close()
        self.enterContext(mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(d.parent)}))

    def reply(self, inp, read, write, out=900):
        return {"agent": "build", "tokens": {"input": inp, "output": out, "reasoning": 0, "cache": {"read": read, "write": write}}, "content": []}

    def test_the_latest_reply_with_a_count_is_the_reading_not_the_peak(self):
        self.store([("s", "assistant", self.reply(10, 150_000, 5_000)), ("s", "user", {"text": "go"}),
                    ("s", "assistant", self.reply(20, 20_000, 1_000)), ("other", "assistant", self.reply(1, 999_000, 0))])
        got = dfs_chat.context_of("s", "opencode")
        self.assertEqual(got, dict(percent=None, tokens=21_020, window=None, text="context 21k", warn=False))

    def test_a_reply_being_written_or_with_no_count_is_passed_over(self):
        self.store([("s", "assistant", self.reply(5, 40_000, 0)), ("s", "assistant", self.reply(0, 0, 0, out=0)),
                    ("s", "assistant", {"content": []}), ("s", "assistant", {"tokens": "x"})])
        self.assertEqual(dfs_chat.context_of("s", "opencode")["tokens"], 40_005)

    def test_no_store_no_session_or_no_count_is_none(self):
        self.store([("s", "assistant", {"content": []})])
        self.assertIsNone(dfs_chat.context_of("s", "opencode"))
        self.assertIsNone(dfs_chat.context_of("nope", "opencode"))
        self.assertIsNone(dfs_chat.context_of("", "opencode"))
        self.enterContext(mock.patch.dict(os.environ, {"XDG_DATA_HOME": "/nonexistent"}))
        self.assertIsNone(dfs_chat.context_of("s", "opencode"))

    def test_it_warns_at_the_checkpoint(self):
        self.store([("s", "assistant", self.reply(1, dfs_context.CHECKPOINT, 0))])
        self.assertTrue(dfs_chat.context_of("s", "opencode")["warn"])


if __name__ == "__main__":
    unittest.main()
