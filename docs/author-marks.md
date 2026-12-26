# Whose words a text is

The author's side writes five texts: a task's Goal and Background, and the log's `answer`,
`correct` and `accept` entries. Many of them are put into words by an agent for the author.
So each records who composed it, and a session weighs it by that. Law L3
(`.dfs/ROADMAP.md`) is the rule; this page is the format.

## The four readings

| Reading | Meaning | Weighs as |
|---|---|---|
| author | The author typed it (`by=author`). | The author's will. |
| agent | An agent composed it (`by=agent:<session>`). | The agent's reading, which may be questioned. |
| approved agent | The author approved an agent's text (`approve`). | Still the agent's. Approval is often a skim. |
| unknown | No mark: text from before the marks. | The agent's. |

A quote is the exception inside an agent's text: the author's exact words, with their source,
weigh as the author's. Only a raise may overrule them. A paraphrase or a summary is the agent's,
however faithful.

Whose pass it is does not change. An answer, correction or accept an agent writes for the author
still unblocks the task and still counts as "the author's last word". Only how its words are
weighed changes.

## Writing a text for the author

From the terminal, pass `--by` on the log command, with the author's words as quotes in the body:

```
python3 <scripts>/tree.py log W13 answer <raise ts> --by agent:<session> <<'EOF'
Use the second option, so the cache stays per user.

> keep it per user, not global
-- chat turn 4
EOF
```

A quote is a block of `> ` lines, then a line `-- <source>` (a chat turn, a transcript line, a
log entry). A block with no source line is refused in an agent's text: the reader could not find
the words. `by` is `author` or `agent:<session>`, where the session is a name with no spaces; an
agent mark without one is refused. Only `answer`, `correct`, `accept` and `wrote` take `by`.

From code, `append_log`, `create_task` and `edit_task` take `by` and `quotes` (a list of
`{text, source}`, added to the text as the blocks above). `create_task` and `edit_task` record a
`wrote` entry for the Goal, which carries the mark and the hash of the text it was given on, so a
later edit does not keep it.

Over the web API (`/api/new`, `/api/answer`, `correct`, `accept`, `edit_task`, `approve`, `own`) and
the hub bridge, the body carries `by` (`"author"` or `"agent"`), `session` (required with
`"agent"`) and `quotes` (`[{"text": ..., "source": ...}]`). A request with no `by` writes no
mark, and the text reads unknown. An answer page made from an older template does not send `by`
either, so an answer given on it reads unknown until the author confirms it.

## Marking a Goal or Background you wrote in the file

When you write the Goal or Background into the task file yourself, mark it after the text is
there:

```
python3 <scripts>/tree.py log W13 wrote Background --by agent:<session>   # or Goal
```

The command reads the section from the task file and records a hash of it, so you do not pass one.
It is refused with no `--by`, or when the section is empty. Run it last: a later edit to the section
voids the mark and the text reads unknown again. (`create_task` and `edit_task` record the Goal's
mark themselves; the log command is the way to mark a Background.)

## Approving and owning

```
python3 <scripts>/tree.py log W13 approve <ts|Goal|Background> --by author   # the author skimmed an agent's text
python3 <scripts>/tree.py log W13 own <ts|Goal|Background> --by author       # the author confirms it is their own
```

The target is the timestamp of an answer, correction or accept, or `Goal` or `Background`
(the hash of its text then is recorded). `approve` leaves the text the agent's. `own` makes it
the author's, so write it only when the author said so; an edit to a section after either entry
voids it. The screens' buttons write the same entries.

Only an entry marked `by=author` counts. `approve` and `own` marked `agent:<session>`, or with no
mark, are refused when written (the web API answers 400), and one found in a log anyway is ignored,
so an agent cannot make its own or an unknown text the author's. The limit: a session can still
type `--by author`, so the mark is a claim, not a proof. An app acting for the author that has
the author's word sends `by: "author"`; one that does not has no way to confirm a text.

## What a session does with the marks

- The work, critic and review briefs label each Goal, Background, answer, correction and accept
  with its reading.
- A node that rests on what the author wants cites an author quote or states it as a Hypothesis.
  The critic treats an agent's text presented as the author's will as a fault.
- A choice resting on an agent's text is a Hypothesis, and the text may be questioned.
- Law L2's `Author's words:` and `Agent extrapolation:` line prefixes are a reading aid inside a
  drafted Goal; the mark is the record.
