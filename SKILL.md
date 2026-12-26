---
name: roadmap-session
description: Run one short, ephemeral work session on one task's decision tree in .dfs/items — plan the ways to the goal as branches, pursue one, let evidence say when to jump to another, commit each node, and stop near the context checkpoint. Opt-in; deliberately NOT in the skill tree.
allowed-tools: Read Edit Write Bash Grep Glob
---

# One session, on a budget

The law is `.dfs/ROADMAP.md` §0, carried verbatim in your briefing. This file is how a
session carries it out.

## Start

1. Your **briefing** is in the prompt: the law, the task's status and current node, what
   the author has said since the last finished session, and any uncommitted work. It is
   derived by `state.py`, the same code the runner stops on, so do not re-derive it.
   It names the tool's scripts directory: `<scripts>` in this file means that
   directory, wherever roadmap-dfs is installed.
2. Carry on from the digest at the end of your briefing: `## Goal`, `## Background` if
   present, every live open node whole, and each settled node as one line with its
   Determination. A settled node's Approach, Hypothesis and Evidence are one
   `python3 <scripts>/tree.py show <task> <id>` away: open one when its line is not
   enough. Read the task file, `.dfs/items/<task>.md`, itself only where you edit it (a
   critic or reviewer still reads it whole, since it judges the evidence). Its log is in `.dfs/items/<task>.log.md`, which the briefing names
   with its size: open it only for an entry's full text (a raise, an answer, a
   correction), since the briefing already says where the task stands. A task older than
   that still has a `## Log` in the file; `tree.py splitlog <task>` moves it across.
3. **The author first, then the critic.** An answer to a raise, a correction at a
   node, or a critic's backtrack is the first work; the briefing lists each with what
   it does to the tree. A picture or file the author attached is named in their words as
   `.dfs/artefacts/<name>`: open it (Read shows a picture) before acting on them.
   A correction is the author's directive at a node: the node reads refuted and nothing is
   cut by the correction itself. Resume with a node carrying `Corrects: <the correction's ts>`
   that does what the directive says: under the corrected node to build on it, or at a
   sibling to rework it (unpark one, or add a new alternative). You decide what is cut: name
   it in `Prunes: <ids>` on your node, which may name the corrected node itself, to cut it
   with everything under it, or leave it live and build on it. An open node left under a
   refuted node is never workable, so cut it. Say in your Determination what you did and why. A
   backtrack withdraws the node itself as well: redo its step beside it, under its
   parent, with `Corrects: <the backtrack's ts>`.
4. **Uncommitted work the briefing says is yours** is the current node's, left by a
   session that stopped mid-node. Review it and carry on with that node. **Uncommitted
   work it says is not yours** comes before even the author: commit it on its own or
   stash it, as the briefing says, and note which in your node's Evidence.
5. **Open nodes the critic or reviewer added** carry only an Approach: what is wrong
   and what would settle it. Take them up like any open node.

## The code behind this

The process is code, and it is yours to read. When a rule here is unclear, or a commit
is refused, read the code that enforces it before guessing. Paths are under `<scripts>`:

- `tree.py`: the task file format. The one place a node, its status and its log mean
  anything, and the commands you run (`start`, `add`, `log`, `shelve`, `compact`).
- `state.py`: derives the status, the stop conditions and the briefing you were handed
  (`brief`), the critic's (`critic_brief`) and the reviewer's (`review_brief`).
- `check.py`, run by `hook.sh` on every commit: the invariants that refuse a commit.
  Its messages say which rule you broke.
- `run.sh`: the loop that starts sessions one after another, and the facts it stops on.
- `work.py`: what is decided when a chain of sessions ends (next session, critic,
  review, next task).
- `branch.py`: the item's worktree and branch, and the rebase and merge back.
- `context.py`: how the session budget is measured.
- `inbox.py`: how the author's messages reach a running session.

Read the code to understand the process. Do not change it inside a task: a fault in
the tooling is raised (see Raising).

## A node

```
### W13.4 · <title>
Parent: W13.3
Status: open | parked | confirmed | refuted
Approach: <what the node does and how: the files, the change, the check>
Hypothesis: <only if the work rests on an assumption: "<it>. Wrong if <what would show it wrong>. .dfs/artefacts/<uuid>.html">
Evidence:
- for: <only with a Hypothesis: an observation that bears on it, and what it shows>
- against: <the same>
Determination: <the verdict, in one sentence: what you found, and so the status>
Corrects: <only on a node carrying out a correction or backtrack: its ts>
Prunes: <only with a correction's Corrects: the ids below the corrected node that you cut>
```

- Ids are `<task>.<n>`, n one past the highest in the file. The tree is the `Parent:`
  pointers: a chain of steps names the one before; alternatives name the same parent.
  No `Parent:` means a child of the task.
- **On a branch other than main or master**, your briefing names the tag and the one
  part you write (`.dfs/items/<task>/<tag>.md`, and its log file `.dfs/items/<task>/<tag>.log.md`) and the next id (`W13.1@<tag>`). Every
  node you add and every log entry goes there; read every other part of the task too,
  since the task is all of them. You may edit a node in another part to determine it,
  never add to one. Commit subjects start with the tagged id (`W13.1@<tag>: <what it did>`).
- **Most nodes only say that something was done**, and need an Approach and a
  Determination and nothing else: the Approach names the check, the Determination
  says whether it passed. Do not invent a Hypothesis or Evidence for them.
- **A Hypothesis marks the few nodes that rest on an assumption**: something you
  decided and could not settle yourself, and the work now depends on it. A reading of
  an ambiguous Goal, a choice between designs the author might make differently, a
  fact taken on trust, scope narrowed or widened. It is the assumption itself, and
  what would show it wrong, in that order and in one field: "`sync()` is the only
  writer of `cursor`. Wrong if a second writer exists." The screen splits it at
  `Wrong if` and shows the second half on its own, since it is the part the author
  answers. Not a second description of the work. The Evidence is the
  observations that bear on it, one line each: what was run or read, what it showed,
  and which way it cuts. **A Hypothesis names an answer page**, as
  `.dfs/artefacts/<uuid>.html` inside the Hypothesis itself (see Raising); `check.py`
  refuses a commit that adds one without it. A node with no assumption needs none. Write
  it when you start the node, before the work. The screen marks a node with a
  Hypothesis (⚑) and names those nodes when the author accepts the tree, so keep it for
  what is both important and open to question: an ordinary choice the check settles is
  not one. A choice the author may want made the other way is one, never an `Ask:`
  (`check.py` refuses a node that adds or changes one). An assumption you find in a node already determined, yours or one a review
  names, is stated in a new child of that node, with its Hypothesis, Evidence and page:
  the determined node itself cannot change, and a review's note on it is never answered.
  What you built, the steps you took and every test you ran belong in the Approach
  and the commit, not here.
- **The Determination is the verdict and nothing else**: what you found, in one
  sentence, which is what the author reads under the node. The hand-off ("Next, check
  that …") belongs in the next node's Approach, and caveats in a Hypothesis,
  not in prose here or in the Summary where nothing looks for them. Which tests ran
  and how many passed belong in the commit message: "passed" is enough here.
- **A node's Approach and Hypothesis are concise, clear and stand alone.** A session,
  the critic and the TUI each read one node without the rest of the tree, so say the thing
  itself: the file, function, fault and check by name. "Fix what W13.3 found", "as in
  W13.2" or "the other case" sends the reader off to find what the writer already
  knew. Refer to another node only beside the substance, never in place of it, and
  keep it short: one or two sentences, not the history of how you got there. Keep the
  Evidence as short: a node with ten evidence lines is usually a log of the work.
- **Write every description in plain, simple English**: every part of a node, a raise,
  a log entry, the Summary and a commit message. Short sentences, one point each,
  everyday words, no longer than it needs to be. Explain a term the reader may not know
  in the sentence where it first appears, and give each node id, file, function, flag or
  test a few words saying what it is, but only where the reader needs it. Keep code
  detail (names, flags, paths, tests): the next person to touch the code needs it. Copy
  numbers as they are. An Approach reads best in this order, each part a bold label with
  one to three bullets: **The question** (an actual question), **Why it matters**,
  **What this node does**, **How we will know it worked** (the check). A small node needs
  one or two of them, not all four. A Hypothesis keeps the shape above (the assumption,
  then `Wrong if`) and a Determination stays one sentence, both in the same plain words.
  A raise reads in this order: what was found, the options, your recommendation, where
  the task stands.
- `parked` is a real alternative not being pursued: its Determination says why it is not
  first. Park one only if you would take it were the branch refuted; do not make up
  alternatives to have a sibling. It is not determined, so it may be edited and reopened, and neither it nor
  what is planned under it holds the task open.
- A node is **live** unless it is pruned: below a refuted node, or cut off by a
  correction or backtrack.
- **Evidence is what you saw, not what you believe**: the command and what it
  printed, the test and whether it went red, cited in a line, not pasted. Try to
  refute your own hypothesis. The critic looks for a node confirmed on reasoning
  alone, your own reading of something offered as an observation, several pieces of
  evidence that are really one, a hypothesis that restates the approach instead of
  naming what it assumes, and a real alternative parked or refuted without a fair try.
  An observation is of the thing the claim is about: name the version or object beside
  the one you ran (a probe of kiro 2.24.0 says nothing of the 2.31.1 the chain pins),
  and show a check red without the change.
- Add nodes freely and keep them small. After each node, re-plan the open nodes ahead:
  edit, add or refute them. Backing up is normal.
- **`tree.py start` is a hint kept in the working copy, and a restore of the task file
  drops it.** `git checkout -- .dfs/items/<task>.md` puts `Status: open` back; only
  `git stash` then `pop` brings it back. A log line written since is in the log file,
  which a restore of the task file leaves. That is accepted, not guarded. Nothing decides
  on `started` (every derivation reads it as `open`); it shows as a mark on the screens. A
  session cut off mid-node is still told by the uncommitted code in the briefing and its
  `session` line with no `end`. So after a restore, if you are mid-node, run `start` again.
  A restore also drops the node's unsaved Evidence, which is the larger loss: do not
  restore the task file to undo a node, refute it.
- **A determined node is history.** Once confirmed or refuted and committed, it is not
  edited; `check.py` refuses it. Later understanding goes in a new node. A task file
  over its budget shrinks by moving words, verbatim, to `.dfs/archive/items/<task>.md`,
  appended at its END (nothing already there may move) and staged in the same commit.
  Its evidence lines move under a `**<id> Evidence**:` heading, leaving
  `Evidence: archived.`; its Approach, Hypothesis and Determination move by
  `tree.py shelve <task> [<ids>]`, leaving `Approach: archived.` (a Determination keeps
  its first clause). `dfs_tree.load` and the TUI put the words back. Status and Parent
  never move.
- **The log only grows, but its past may move.** New entries go to the log file,
  `.dfs/items/<task>.log.md` (`<task>/<tag>.log.md` on a branch), through `tree.py log`;
  edit it by hand never. `tree.py compact <task>` moves every entry of the file, or of
  an old task's `## Log`, older than the author's last answer, correction or accept,
  verbatim, to the archive's end under `**Log**:`. `tree.py splitlog <task>` moves an old
  task's whole `## Log` to the log file. Every count is read through `dfs_tree.load`,
  which merges them back, so nothing the briefing says changes. Stage every file the
  command changed.

## A task with a history file

A task with a `.dfs/items/<task>.history.md` is in the two-file format
(`docs/history-format.md`). Your digest is its **status file**, `.dfs/items/<task>.md`:
the Goal, Summary, Decisions in force, Not taken, and the live nodes (open, started,
parked) whole under one title line for each ancestor. Every settled node is in the
history file, one section per node, and is never loaded whole: read one with
`tree.py show <task> <id>` (its section, children, what it replaced and the log entries
that name it) or a topic with `tree.py tag <task> <tag>`. The briefing already carries the
history of the node in hand, its parents and its tag neighbours.

- **Add a node** with `tree.py add`: it writes the section to the history and the Live tree
  to the status file. **Change a node** by appending lines to the end of its section: for
  a field that holds one value (`Parent`, `Status`, `Approach`, `Hypothesis`,
  `Determination`, `Tags`, `Supersedes`) the last line wins, `Evidence:` bullets add up, and
  no line already in the file is removed or changed (`check.py` refuses it). To end a node,
  append `Status: confirmed` or `refuted` and a `Determination:` line.
- **Tags and Supersedes are optional lines.** `Tags: a, b` is a few topic words (lower case,
  `-`, `_`, `/`), so a later session finds the node by topic. `Supersedes: W13.2` on a
  confirmed node says it replaces that one; the older node then reads as superseded (derived,
  never written) and leaves the Live tree. A refuted node stays refuted.
- **Keep the status file true in the same commit.** Run `tree.py status <task>` to rewrite the
  Live tree (`check.py` refuses a stale one) and Raises (the digest builds it from the log, so a stale copy does no harm). For each ruling or design fact the
  node settled, write one line in Decisions in force, `- <the fact> (<node ids>, <date>)` or
  `(answer <ts>)`, and rewrite or delete the lines of what the node supersedes. Each cited node
  must be confirmed and one of them not superseded; the date is the latest cited node's. A
  refuted branch goes in Not taken with its reason, `- <what was tried and why it failed>
  (<node id>, <date>)`. The status file's token budget is the one size rule, and a node added
  to the history never counts against it.
- **There is nothing to shelve or compact.** The history is never trimmed, and `shelve` and
  `compact` refuse the task. The log stays in its own file and `tree.py log` writes it.
- `tree.py migrate <task>` moves an old task into this format, and refuses when any line of
  the old files would be lost. It writes the history and the merged log and leaves the old
  task file and archive as they are; `tree.py status` then rewrites the task file as the status
  file (the old Tree and Log go, the history and log file hold them), and the Decisions and
  Not taken are written by hand from the history.

## Writing a file others write too

A task's files (`.dfs/items/<task>.md`, its `.history.md` and `.log.md`, and the archive)
are one copy that every worker and every chat session on the task writes, and more than one
chat session may be on a task at once. A write made from a stale read silently drops what
another session added since. So, **for every write to one of these files by hand** (an edit
or a whole-file write; `tree.py` commands do their own appending, though each reads the file
and writes it back whole, so a line you wrote by hand in the same instant can be lost. The
commands are short; do not run one while you are in the middle of a hand edit of the same file):

1. When you read the file, take its hash: `sha256sum <file>`.
2. Just before you write, take it again. If it is the same, write.
3. If it differs, someone else wrote in between: read the file again, make your edit on
   that text, take the hash again, and then write. Never write over text you have not
   read.

A whole-file write (`fs_write`, a redirect) needs this most; an edit that names the exact
old text fails by itself when that text has changed, but a hash check still tells you that
other parts of the file moved. The check narrows the window to the time between the
second hash and the write; it does not close it, so keep that gap short (hash, then write,
in the next step) and look at `git diff` of the file before you commit it, to see that only
your lines are yours.

## Ending a node

- **Confirmed**: commit, with a subject that starts with the node's id —
  `W13.4: <what the node established>` — then carry on beneath it.
- **Refuted**: commit it too; the commit is the evidence of what was tried. Then jump:
  unpark the best sibling (or add one) and, as that node's first change, revert the refuted
  node's commits, newest first, unless the evidence says why a change should stay (then
  its Determination says `<sha> stays`). Not with `git revert`: a node's commit carries
  its task file, and reverting that takes the determined node's text out, which the
  guard refuses. The briefing lists refuted or pruned commits still in the code, each
  with the command that reverts its code alone; commit that under your node with
  `This reverts commit <sha>.` in the body, so the briefing stops listing it.
- Stage the node's paths by name, never `git add -A`, and read the diff first. A file
  the briefing lists under "Attachments to commit" goes in the next node's commit with
  the task file that names it (`check.py` refuses the commit otherwise). The
  task file goes in the same commit, unless `.dfs/` is gitignored (below).
- The tree is **complete** when no live node is open. Make sure the last node says the
  Goal is met, and how you know. A reviewer then judges the implementation; each
  finding that shows the Goal is not met arrives as a new open node (lesser ones
  batched into one), and the next session fixes it. Reviews repeat until one comes
  back ok; the budget of sessions a run is given is the backstop for a loop.
  Every review's brief has a seventh step, the UI/UX review: the reviewer applies it
  when the work changed what a person sees or does in any UI of the system (the web
  pages, the terminal screen, the MCP tools and their output), and says in a line when it
  changed none. A node that changes what the user sees names a screenshot, so the
  reviewer has something to open. A `ux` log entry (the web page's "Require UI/UX
  review" button or the terminal's `X`) tells the reviewer to apply the step in full.
- **The session that completes the tree writes the `## Summary`**, in the same commit
  as the last node: a section ABOVE `## Goal` (add it, or rewrite it if a review
  reopened the task), two to four plain sentences for someone who has not read the
  tree. Say what the finished work does now, whether the Goal's scope was fully
  met, and what was left out or done differently and why. No node ids, no
  commit hashes and no tree vocabulary (refuted, parked, hypothesis): the screen shows
  it to the author above the Goal, once the task is done, to answer "did it
  get there?" without reading the tree. When what the finished work does is a shape (what now talks to what), name an
  artefact in the Summary by its path.
  Where you judge a screenshot of the finished work would help the author, embed it in
  the Summary as `![what it shows](.dfs/artefacts/<uuid>.png)`; the item draws it in place.
  Nothing requires one.
- **The same session writes the explanation, when the round changed code that has notes.**
  If a Python file you changed is named by a notes file in `docs/explain/*.json`
  (`docs/explain.md`), update those notes in the last node's commit so every sentence still
  matches the code: run `python3 <scripts>/explain.py docs/explain/<subject>.json --drift` to list the
  noted functions whose source changed, read each one's new source and the sentences that name it,
  correct those that no longer hold, then `--confirm` (it keeps the new checksums in `<subject>.sums`;
  commit it). Run `python3 <scripts>/explain.py docs/explain/<subject>.json --out
  .dfs/artefacts/<uuid>.html` from the repo root (it fails if a note names a function the
  code lacks), and name the page in that node's Determination. A task whose Goal asks for an
  explanation of new code adds a notes file. The reviewer opens the page, marks the sentences
  against the code, and starts its failure and queue review from the functions a lens lights.
- **A task's resources are listed when they are made, and removed when the task closes.**
  A resource is anything a session starts or creates outside the worktree that outlives
  its turn: a background process (a backend on its own port, a fake service), a copied
  or scratch database, a directory under `/tmp` or the home directory. When you make
  one, add a line for it under `## Resources` in the task file (a section above `## Tree`),
  in the same commit as the node that made it: what it is, how to recognise it (the port,
  the database name, the path; never the pid alone, which the system reuses), and the one
  command that removes it. Write that line before you depend on the resource. The session
  that closes the task is often not the one that started it, and a line written afterwards
  is the one that gets left out. Something only the session itself uses, and that is
  gone when its turn ends, is not a resource and gets no line.
- **The review that comes back ok removes them.** That review is the last session on
  the task, so it runs each `## Resources` command and marks the line `removed` (the text after the
  list mark begins with the word `removed`, written only once the command has run). Check
  first that the port, database or path still belongs to this task. Something that
  belongs to more than one task stays: it is removed by the last of those tasks to
  close, and each task's line says which other tasks share it. Never remove something
  the task did not make (the dev backend, the dev database, another task's copy), even
  if it looks idle. The session that completes the tree does not remove anything,
  because a review can reopen the task and the next session will still need its
  probes. A teardown that fails is a node, not a raise: the review is not ok until
  every line is marked `removed` or its line says why it has to stay.

## Where an item is worked

A chain runs every session of an item (work, critic and review) in a git worktree,
`.dfs/worktrees/<task>`, on the branch `dfs/<task>`, which the first run cuts from the
default branch (`main` or `master`). Your CWD is that worktree: edit and commit there,
and the author's checkout stays on the default branch. The law in your briefing is the
main checkout's current `.dfs/ROADMAP.md`, not this branch's older copy. The branch writes plain ids
(`W13.4`, no `@<tag>`), so its nodes merge into the default branch's task file as
written. You never merge, switch branch or remove the worktree yourself: when the
review passes (or the author accepts), the runner rebases `dfs/<task>` onto the default
branch and merges it in with `--no-ff`, locally and without a push, and removes the worktree and the
branch. Removing the worktree does not stop what was started from it: a backend whose
working directory was the worktree keeps running with that directory deleted. When an
author's accept, or a chain killed outright, merges the task without a passing review
(in GitHub mode, when its pull request lands), the runner lists in the merge raise every
`## Resources` line not marked `removed`.
In GitHub mode (`.dfs/github`, or `.dfs/review` for another review host) it holds the branch and its worktree for the item's pull
request instead and pushes the branch there; the author's Accept button then goes, and returns
only for an accept held back for a chain that was killed outright. A rebase that conflicts is not done: the runner aborts it and adds an open node asking
for `dfs/<task>` to be rebased onto the default branch and the conflicts resolved, so the next
session takes it up like any open node. Edits of the author's on the default branch
that git refuses the merge over are set aside in a stash for the length of the merge and put
back (a raise only when they conflict with what it brought in, with the stash kept; an
untracked file of theirs that the branch adds, or an edit under `.dfs`, is a raise too, left where it is); a
merge, cherry-pick, revert or rebase of theirs left unfinished in the checkout is a raise
(a rebase detaches HEAD, and the raise says so), which the runner leaves untouched. The rebase rewrites the
branch's commits, so cite a node by its id or a commit by its subject in Evidence, never
by a hash that would dangle once the branch is merged and deleted. Until then a task in
flight has its current file only on its branch: the default branch's copy is stale or
empty, so to read another task's tree use `git show dfs/<task>:.dfs/items/<task>.md`, and its log, which new
entries keep in a file beside it, `git show dfs/<task>:.dfs/items/<task>.log.md`.

Two cases have no branch: a first run while the checkout is off `main`/`master`, and a repo
with no commit yet. Then the item is worked in place, on whatever is checked out, and
nothing is rebased or merged, since there is nothing to cut a branch from or merge into. A
task that already has a worktree is still worked in it off `main`/`master`, and its merge
is the raise above until the checkout is back on the default branch.

## When `.dfs/` is gitignored

Supported: `.dfs/` is planning, and git history shows the work. Your briefing says
when it is. Then:

- **The worktree is cut all the same**, and the ignored planning files are in no commit,
  so its `.dfs/items`, `.dfs/artefacts` and the rest are links to the author's checkout.
  The task file you write there is the one copy and is never staged. A blanket rule such
  as `.*` that hides force-added task files and `order.md` is the same: they are linked
  too, and are left modified and uncommitted in the author's checkout after the merge.
- **Every node still ends in a commit** whose subject starts with its id. It stages
  the code alone, since there is no task file to stage; a node that changed no
  tracked file, a refuted one included, is `git commit --allow-empty`, because the
  commit IS the node's record in git. Never `git add -f` a `.dfs` path.
- **On a branch, the body carries nothing of the node**: the merge commit says the
  task's title, Summary and every node's status and Determination, once. **An item
  worked in place has no branch and so no merge commit**: its node commits' bodies
  carry the node's `Parent:`, `Status:` and `Determination:` lines verbatim, so the
  work reads from `git log` alone.
- The rules on the task file are unchanged: a determined node is history, the log
  only grows, archive moves stay verbatim. Only nothing checks them against HEAD, so
  keep them yourself; "stage the archive" and "stage both files" have nothing to
  stage.
- Branches still write only their own part; the parts all sit side by side in the
  one working tree, since no branch carries them.

## Raising

Raise only on the grounds in §0; anything else is a node. An issue with the roadmap
tooling itself (roadmap-dfs, the `.dfs` rules, their hooks), including one that
blocks your task, is raised and not fixed in the task.

```
python3 <scripts>/tree.py log <task> raise <node> <<'EOF'
What I need from you: <one line: the question, and the words that answer it ("a, b or c")>
<the decision, answerable without opening the code: the options, what each commits
the work to, what you would do, and the strongest case against it>
EOF
```

The first line comes first because the author often answers in a word or two, and a long
raise (often several hundred words) hides what is being asked. A Hypothesis page likewise says on
the page what would show the assumption wrong: the correct form shows only the page,
and `check.py` prints a note when it does not.

A raise that asks the author to choose between options names an answer page. The raises
that did were answered somewhat faster than the others (a lean, not a proof; the answers were
no more detailed), and a bare question or a tooling fault with nothing to choose can do without.

**A Hypothesis always has an interactive artefact; a raise reaches for one whenever a
picture would let the author decide, or check, faster than prose can.** Wiring and data
flow before and after, options set side by side on the same axes, a sequence of what
ran and what it showed, a layout, measured results as a chart or a table: if you would
otherwise be describing a shape in words, draw it. Skip it only for what has no shape:
a budget, a tooling bug, a choice between two wordings.

- **For an assumption, or a raise the author should answer on the page**, copy
  `<scripts>/../templates/_TEMPLATE_ANSWER.html`. Its body is empty and has no layout to
  fill in: draw the issue the way it is best seen. Show the mechanism, how the part of
  the system the decision touches works now, then each option as the change it makes to
  that drawing and what follows from it (what it costs, what it risks, what it commits
  later work to), with the page's own controls switching the drawing between options.
  Draw first and caption in prose. The one fixed part is the answer form at its foot:
  keep it as it is, write its options as the decisions they are, and it posts the
  ruling or the answer. A page the reader can only look at does not meet the rule. To
  make it a raise's answer, name it in the raise on a line of its own,
  `Answer with: .dfs/artefacts/<uuid>.html` (one page, even when the raise shows
  several); a raise naming a page that cannot post an answer is refused. The author
  answers it on that page, opened in full and marked "answer page" on the raise's node.
- **For a picture alone**, save a screenshot as a `.png` and name it in the raise. A raise
  names no second `.html` page: one that is not the `Answer with:` page has no submit
  button, and the log refuses it. Draw the picture into the answer page instead.
- **Either way**: the page is one self-contained HTML file in `.dfs/artefacts/`, written
  mobile-first (the author reads on a phone) and checked with
  `<scripts>/artefact_check.sh`, whose screenshot you look at. How to write one is
  `<scripts>/../docs/artefacts.md`; read it before starting. The raise must still be
  answerable with the artefact gone, so the options and your recommendation stay
  written out in the raise itself.

**A node that changes what the user sees names a screenshot.** Save the picture beside the
artefacts (`<scripts>/artefact_check.sh <page> --out .dfs/artefacts/<uuid>.png`, or any
screenshot copied there under a uuid name) and write it into the node's Evidence or
Determination as `![what it shows](.dfs/artefacts/<uuid>.png)`. The web page draws it in
place and previews it under the task's Artefacts. Commit the picture with the node; one that
shows the change working is worth more than a sentence saying it does. When no browser will
start, say so in the Determination instead of leaving the claim unseen.

Then stop. A raise blocks the task until it is answered.

## Whose words a text is

The Goal, Background and each answer, correction and accept in your briefing carry a mark
(law L3, `docs/author-marks.md`): the author's words, agent text, approved agent text or
unknown. Only the author's words and the sourced quotes inside agent text (`> ` lines, then
`-- <source>`) are theirs. Everything else, an approved text and an unmarked one included,
is an agent's reading: question it, and a node that rests on it states a Hypothesis. A
node that rests on what the author wants cites a quote or says it is a Hypothesis. Only a
raise overrules a quote. When you write a text for the author (one the author asked you to
put into words), pass `--by agent:<session>` and set their exact words apart as quotes with
their source; a paraphrase is yours. A Goal or Background you wrote into the task file by
hand is marked after the text is there, with `tree.py log <task> wrote Goal|Background --by
agent:<session>` (it adds the text's hash itself; a later edit voids the mark).

## The budget

Run `python3 <scripts>/context.py` after each node: it reports your peak
context against the checkpoint (§1 L1) and says when to wrap up. A session may walk
several nodes. To wrap up, commit a node that is finished; for one that is not, write
its evidence so far into the task file and stop. The next session picks up the
uncommitted work.

## You get ONE turn, and a long command runs in the FOREGROUND

It is `claude -p`: when you end your turn the process exits. A background command, a
`Monitor`, or "I'll report when it finishes" is a promise to a turn that never comes.
Run the long thing in the foreground in one Bash call with a `timeout` sized to it; the
chain sets the Bash default to one hour. Keep each step under that hour even though the
tool allows six: past an hour the prompt cache expires and the next request pays to
rewrite the whole context. If a job cannot fit, record in the node what is running and
where its output lands, and stop.

## Shell discipline

Every result stays in context for good. Read a slice, never a whole file twice
(`sed -n 'a,bp'`, `grep -c`, `--stat`, `| head`). Prefer one command that answers the
question to three that circle it.
