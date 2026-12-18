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
    def test_claude_is_the_last_reading_not_the_peak(self):
        got = dfs_context.latest_context([claude(150_000, 5_000), {"type": "user"}, claude(20_000, 1_000)], "claude")
        self.assertEqual(got, dict(percent=None, tokens=21_000, window=None))

    def test_codex_has_a_percent_from_its_window(self):
        got = dfs_context.latest_context([codex(100_000, 200_000), codex(50_000, 200_000)], "codex")
        self.assertEqual(got, dict(percent=25.0, tokens=50_000, window=200_000))

    def test_kiro_is_a_percent_only_and_falls_after_a_compaction(self):
        got = dfs_context.latest_context([kiro(2.3257), {"payload": {"type": "user"}}, kiro(0.7224)], "kiro")
        self.assertEqual(got, dict(percent=0.7, tokens=None, window=None))

    def test_no_reading_is_none_not_zero(self):
        for agent in ("claude", "codex", "kiro", "opencode"):
            self.assertIsNone(dfs_context.latest_context([{"type": "user"}, "junk"], agent), agent)


class ChatState(unittest.TestCase):
    def test_state_carries_the_context_of_the_transcript(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "messages.jsonl"
            path.write_text("".join(json.dumps(r) + "\n" for r in (kiro(40.0), kiro(12.5))))
            with mock.patch.object(dfs_chat, "transcript_file", return_value=str(path)):
                self.assertEqual(dfs_chat.context_of("sess_1", "kiro"), dict(percent=12.5, tokens=None, window=None))
                self.assertIsNone(dfs_chat.context_of("sess_1", "opencode"))
            with mock.patch.object(dfs_chat, "transcript_file", return_value=None):
                self.assertIsNone(dfs_chat.context_of("", "claude"))


if __name__ == "__main__":
    unittest.main()
