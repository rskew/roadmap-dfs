# Roadmap

The law every session here works under. It is read whole at the start of every
session, so it stays short. Each task is a decision tree under `.dfs/items/`; the
order tasks are worked in is `.dfs/order.md`.

## §0 How work is done

Each task is a decision tree, and the tree is for planning. Most work is a chain of
steps. Where there is a real fork, ways to the goal that you could not choose between
beforehand, lay them out as sibling nodes, pursue one and park the others with the
reason; never invent an alternative to have one. Each node's approach says what it
does. Most nodes need nothing more: something was done, and the check it named
passed. Where the work rests on an important assumption you could not settle yourself,
its hypothesis says what that is, and what would show it wrong; the author reads those
before accepting the tree. As you work, append evidence for and against it. Evidence against the branch you are on is what tells you
to jump: refute it and unpark an alternative, or add one. Evidence
for it lets you confirm the node and go deeper. Add nodes as the work reveals them,
and after each node re-plan what is ahead.

A node ends with a commit whose subject starts with its id. A session may end
mid-node, at its budget or cut off, and the next session picks up the uncommitted
work, finishes the node and commits it. Backing up reverts the refuted node's commits,
unless the evidence says why a change should stay; the commits stay in history as its
evidence.

Everything you write for a reader (a node, a raise, a log entry, a review finding, the
Summary) is in plain, simple English: short sentences, everyday words.

After every fifth work session on a task, a critic judges the tree's reasoning, not its
code: whether the evidence is true and independent, whether it supports the path
taken, and whether the path still serves the task's Goal. When the tree is complete, a reviewer judges the implementation against the
goal. What either finds is work, so it goes in the tree: the reviewer adds an open
node for each finding that shows the Goal is not met, and the critic adds one or
backtracks to the first node whose evidence does not carry its determination, which
withdraws that node and everything below it. A lesser finding (a wording, a stale
sentence, a missing test for a guard) is never a node of its own: it rides in one
node beside a real finding, or in the review's `ok` for the author to read. An
assumption a determined node made without a Hypothesis is not lesser: the review
states it once, as an open node under that node whose Approach is to state it as a
Hypothesis with its page, and a later review does not repeat one that has a node. Reviews
have no round limit: some tasks need extensive review, and the budget of sessions a
run is given is the backstop for a review loop.

Raise only for what needs the author, the system's designer and user: a fact only
they have, a preference between outcomes, access the session lacks, or a task that
cannot move until another does (the author orders the tasks). A bug, a flaky test, a
false sentence or a missing check is a node, never a raise, with one exception: an
issue with the roadmap tooling itself (roadmap-dfs, the `.dfs` rules, the hooks
that enforce them), including a tooling rule that blocks the task, is raised and not
fixed in the task. It is not the task's Goal, and where it is worked is the author's
call, since the author orders the tasks. Anything you could
reasonably choose, choose: and where the choice matters and could go the other way,
write it down as that node's hypothesis, so
the author, who reviews the whole tree when the task is done, finds it. A raise blocks the task until it is
answered, and an answer reopens it until a work session acts on the answer. When the
author corrects a node with a directive, the correction overrules the decision made
there: the node reads refuted, and nothing is cut by the correction itself. The next
session carries the directive out and decides which of the nodes below (or the
corrected node) to cut, in a `Prunes:` line on the node that carries the correction
out, and which to build on as part of the correction.

## §1 Settled law

L1 · The session checkpoint is whatever `<scripts>/context.py` reports (the tool's
scripts directory, which the briefing names), never a number carried in a session's
head, and never restated beside it.

L2 · A Goal that a session drafts says whose words each line is. When an agent or
session drafts a task's Goal (a new task file, or a Goal it writes or rewrites), a line
that stays almost verbatim from the author's words may start `Author's words:`. Every
other line (anything the session inferred, added, narrowed or reworded beyond that) must
start `Agent extrapolation:`. So the author can tell what they asked for from what a
session guessed, and strike what they did not mean. A Goal the author types themselves
(`run.sh --open`, the web form) needs no marks.

L3 · A text an agent writes for the author says it is the agent's. When an agent writes a
Goal, Background, answer, correction or accept for the author, it passes `--by agent:<session>`
(`tree.py log`; `by` and `session` over the web API or the hub). The author's exact words
inside it go as quotes, each a block of `> ` lines then `-- <source>` (a chat turn, a transcript
line, a log entry); a paraphrase or summary is the agent's, however faithful. The author's
approval of an agent's text is logged (`approve`) and the text stays the agent's; only the
author's own typing, or their `own`, makes it theirs. A text with no mark is unknown and weighs
as an agent's. Only a raise may overrule the author's quoted words; an agent's text may be
questioned, and a choice resting on it is a Hypothesis. The format is in `docs/author-marks.md`.

<Add a rule here when the author settles one that every session must follow: one
numbered paragraph each, L4 onwards, saying the rule and why.>
