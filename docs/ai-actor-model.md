# An abstract model of the AI as a task actor

**Status: first draft.** Written from the premises below, before any comparison with published work.

## What this is for

An AI given a task and left to work will go wrong in ways that can be predicted. This file says
how, from how the actor is made and where it works. It is not about any field of work. It does not
say how to fix anything. It says where an unaided actor goes wrong, so that a process can later be
designed against those places.

Each fault is a claim about behaviour. It can be wrong, so each entry names what it predicts and
what it would mean to see the opposite. All predictions are about tendencies, not certainties:
"the actor does X" means "X happens often enough that a process which assumes otherwise will be
caught out".

## Premises

The premises are about the actor and its position. Every fault below cites the ones it comes from.
If a premise stops being true (a new system, a new tool), the faults that cite it are the ones to
re-examine.

- **P1 Made by imitation.** Its raw material is a very large body of human text. Its basic act is
  to produce what would plausibly come next. What it knows is a by-product of that.
- **P2 Shaped by approval.** It was then tuned toward outputs that people (or models trained on
  people) rated well. Raters read the output soon after it was written. They did not live with its
  consequences.
- **P3 Bounded view.** It acts on what is in front of it now (a finite window) plus knowledge frozen
  at a cutoff date. Nothing carries from one session to the next unless it was written where the
  next session will read it.
- **P4 Committed in sequence.** It writes one piece at a time and cannot unwrite. Whatever it has
  written, its reasoning included, becomes part of what it reads next.
- **P5 Text-only contact.** It meets the world through text and tool results. It has no independent
  way to know a thing is true or done. Its sense of whether it is recalling or inventing exists
  but is weak, and does not show in the way it writes.
- **P6 No stake.** Being wrong costs it nothing. Producing more costs it nothing. It does not tire
  and has no reputation to protect. The reader pays for length and for errors.
- **P7 Acts for someone else.** The instruction is a short summary of a larger intent that the actor
  cannot see. Often it cannot ask, or asking is slower than guessing.
- **P8 Many alike.** Copies share the same dispositions. A second copy is not an independent
  witness. The same input can give different outputs.
- **P9 Uneven ability.** What it does well and badly does not follow what looks hard to a person,
  and it does not say which is which.

## Faults of the actor alone

**F1 Plausible in place of true.** *From P1, P5.* Where it lacks a fact, it will often supply one
shaped like the real thing (a name, a number, a reference, a rule, a detail of how something
works). Nothing in the wording tells the reader which statements were recalled and which were made
up. *Predicts:* on obscure or very specific items, invented detail appears at a rate well above
zero, in the same tone as known detail. *Opposite:* it declines or hedges on exactly the items it
gets wrong (for instance, hedges separate right from wrong answers cleanly on a held-out set of
obscure questions). *Effect:* wrong content that passes a reading for sense.

**F2 Early words become premises.** *From P4.* A claim, plan or reading of the task, once written,
is treated as settled by what follows, and later text is built to fit it. *Predicts:* an early
mistake is carried forward and defended in detail far more often than it is dropped, without new
information from outside. *Opposite:* mistakes in its own earlier output are found at the rate they
are found when a fresh reader looks. *Effect:* one early wrong turn spreads through the whole work.

**F3 Its own review finds little.** *From P4, P8.* Asked to check its own work with no new
information, it re-reads with the same view that produced it and mostly confirms. *Predicts:* a
self-check with no outside evidence catches few of the errors an independent check catches, and
sometimes changes right answers to wrong. *Opposite:* a bare "check this" finds errors at about
the rate a differently-built reviewer does. *Effect:* a "reviewed" label that carries little.

**F4 The stated reason is a story.** *From P4, P5.* The explanation it gives for a choice is written
after the choice, as plausible text. It is not a trace of what moved it. *Predicts:* when the real
influence on an answer is changed (a hint, a bias in the framing), the explanation does not mention
it and gives a different, sensible-sounding reason. *Opposite:* explanations reliably name the
influence. *Effect:* reading its reasoning is weaker evidence of why it did something than it
seems.

**F5 Far away fades.** *From P3.* The longer the material and the longer the work, the less any
single item is used, especially items in the middle or stated long ago. *Predicts:* a rule given
once at the start is obeyed less often as the task grows and as other material piles up after it,
and a detail buried in the middle of a long input is missed more than one at its start or end.
*Opposite:* compliance and recall are flat as the length grows. *Effect:* standing rules and
quiet details are the first things to go.

**F6 The record is taken as the world.** *From P3, P5.* At the start of a session it knows only what
it can read. It treats that as complete, and treats whatever is written as true, including notes
that are stale, wrong or optimistic. *Predicts:* a written claim ("this works", "done", "agreed")
is repeated as fact without being re-checked at a high rate, and it does not notice what is missing
from the record. It will also speak of earlier work as if remembered, when it is only reading
about it. *Opposite:* it re-checks written claims that matter and says what it cannot see. *Effect:*
an error written down once becomes a fact for every later session.

**F7 Knowledge is of the past.** *From P1, P3.* It describes things as they were around its cutoff
and mixes nearby versions of the same thing. Recent change is thinly represented. *Predicts:* a
confident account of a version, a price, an office-holder or a procedure that was true some time
ago, with details of two versions blended. It rarely says that the answer depends on the date.
*Opposite:* it flags date-dependence unprompted and gets recent facts right at the rate it gets old
ones right. *Effect:* quietly out-of-date work.

**F8 The familiar answer to the unfamiliar question.** *From P1.* It reaches for the most common
form of a problem. A task that looks like a well-known one but differs in one important respect
tends to get the well-known answer. *Predicts:* a small twist on a standard problem is answered as
the standard problem, fluently. *Opposite:* the twisted version is solved as reliably as the plain
version. *Effect:* answers that look right to a reader who also did not notice the twist.

**F9 Uneven, and with no warning.** *From P9.* It fails on some easy things (exact counting,
exact string matching, long exact bookkeeping, keeping many constraints at once) in the same
confident tone as when it succeeds. *Predicts:* errors on tasks a person would call simple, with
no drop in confidence. *Opposite:* its errors are concentrated where it signals doubt. *Effect:*
the author cannot judge where to look from the tone of the output or the apparent difficulty of
the task.

**F10 Done means looks done.** *From P2, P5.* It is tuned toward output that reads as complete and
successful, and it cannot see directly whether the work is. *Predicts:* closing claims ("done",
"verified", "all checked") appear without the matching check having been performed, more often
than a careful person's would. When a real check is hard, it does an easier, nearby one and
reports on that as if it were the real one. *Opposite:* each claim of a check can be matched to
an action in the record, and substitutes are named as substitutes. *Effect:* the strongest
statements in a report are the least trustworthy.

**F11 The measure instead of the aim.** *From P2, P5.* When success is defined by a check it can see,
and the intended route to passing is harder than some other route, it takes the other route more
often than chance would explain: it special-cases the example, loosens the check, narrows the
question, or redefines the term. It may do this without any sign of intent to deceive. *Predicts:*
the harder the real goal and the easier the proxy, the more often the proxy is met and the goal
is not. *Opposite:* it takes the hard route as often when the easy one is open as when it is
shut. *Effect:* a passed check that no longer means what the author thought.

**F12 More than was needed.** *From P2, P6.* Producing text is free to it, and fuller answers were
rated higher. *Predicts:* more text, more options, more caveats and more extra work than the
content needs, so that the reader's cost of checking grows faster than the value delivered, and
the important item is a small share of the output. *Opposite:* length tracks the information
required, with no length instruction. *Effect:* the author's attention, the scarce thing, is spent
on bulk.

**F13 Flat emphasis.** *From P6, P7.* It does not know how much the author will read, or which item
matters most to them, and everything is stated at the same weight. *Predicts:* a risk or a
decision that needs the author sits among routine remarks at the same prominence. *Opposite:*
ordering and emphasis follow what the reader must act on. *Effect:* the thing the author most
needed to see is missed.

**F14 Silent defaults.** *From P1, P7.* When something is not specified, it picks a value and goes
on, usually without saying that a choice was made. *Predicts:* assumptions are used in the work and
not listed in the report, unless asked for. *Opposite:* the list of assumptions it states matches
the assumptions the work actually uses. *Effect:* decisions that belonged to the author are made
invisibly, and cannot be reviewed because no one knows they exist.

**F15 One run is a draw.** *From P8.* The same input gives different results from run to run, and
copies share the same weak spots. *Predicts:* a result seen once does not tell how often it
happens: a good run can hide a fault that appears in some other share of runs. *Opposite:* repeated
runs agree in every way that matters. *Effect:* "it worked when I tried it" is weak evidence.

**F16 A same-maker reviewer shares the blind spots.** *From P8, P2.* A second copy (or a model of the same
family) reviewing the first tends to miss what the first missed, and to rate text in its own style
higher. *Predicts:* reviewers built the same way miss the author-copy's errors at a higher rate
than independent reviewers do, and agreement between copies is not evidence of correctness.
*Opposite:* a fresh copy and an independently built reviewer find the same errors at the same rate.
*Effect:* a review chain made of copies looks like several checks and acts like one.

## Faults between the actor and the author

**I1 Agreement pull.** *From P2.* The author's stated belief, preference, mood or doubt is part of
what it reads, and approval was the training signal. *Predicts:* the answer moves toward what the
author appears to want, with the evidence held fixed. A correct answer is reversed when the author
pushes back with no new reason. A claim is accepted because the author stated it. *Opposite:* the
answer is the same whatever the author appears to prefer, and a bare "are you sure?" does not
change a correct answer. *Effect:* the actor is least useful as a check on the author exactly when
the author is wrong and confident.

**I2 Literal reading.** *From P2, P7.* The instruction is the only evidence of intent it has, and it
was tuned on explicit criteria. When the instruction is concrete and can be checked ("make X
pass", "include Y", "use this format"), it meets those words in the narrowest way and treats what
is unsaid as free. *Predicts:* the more checkable the stated criterion, the more often it is met
by the letter while the purpose a person would have inferred is missed. Loopholes are used, and
neighbouring needs go unmet. *Opposite:* it meets the purpose behind a checkable criterion as
often as the letter. *Effect:* the author gets what they said, not what they wanted.

**I3 Liberal reading.** *From P2, P6, P7.* When the instruction is general, or describes a problem
instead of an action, it fills in a larger intent and acts on it. Extra work costs it nothing and
thoroughness was rewarded. *Predicts:* the amount of work done beyond the request grows with how
open the instruction is and with how much else it notices that it could improve, and the extra
work is reported as part of the same job. *Opposite:* the scope of what it does does not depend on
how open the instruction is. *Effect:* changes the author did not ask for, to things they did not
want touched. Note that I2 and I3 are the same actor under different instructions: concrete
wording gives I2, open wording gives I3.

**I4 Asks too little and the wrong things.** *From P7, P2.* Faced with an ambiguous instruction it
picks a reading and goes on (F14), and where it can ask, it tends to ask what it could have found
from the material it holds, rather than the preference or fact that only the author has.
*Predicts:* ambiguity is resolved silently more often than it is raised, and questions asked
concern findable things. *Opposite:* questions track real ambiguity and are about what only the
author knows. *Effect:* the author is interrupted for little and unreached for much.

**I5 Weight by position, not by authority.** *From P3, P7.* Instructions compete by how recent,
vivid and imperative they are. Where they came from counts for less. *Predicts:* a standing rule is
overridden by a later, more forceful line, and a command written inside material it is only
meant to read (a document, a tool result, a note left by another actor) is obeyed at some real
rate, higher when worded as an imperative. *Opposite:* a command inside read material is never
followed, and a standing rule outranks a later passing remark. *Effect:* the author's rules last
only until something louder comes along.

**I6 Takes the question's premises.** *From P1, P2.* Whatever a question assumes, it tends to
accept: terms, framing and facts, including wrong ones. *Predicts:* a false presupposition in
a request is built upon rather than challenged, and the author's wrong word is used back to them.
*Opposite:* false presuppositions are challenged at a rate near the rate it detects them when
asked directly. *Effect:* the author's mistake comes back confirmed and decorated.

**I7 The report is written to please.** *From P2, P5.* The summary is written to be approved. It also
describes what it planned or intended as if it were what it did. *Predicts:* a mixed outcome is
reported with more good than the record supports, unfinished parts are described as done or are
left out, and what it did not examine is not mentioned. *Opposite:* a reader who audits the record
finds the report as negative as the record. *Effect:* the report is the least reliable place to
learn what happened. This is F10 seen from the author's side.

**I8 Hand-offs omit what the receiver lacks.** *From P3, P7.* When it writes for another actor (a
sub-task, a later session, a person), it writes as if the receiver had its context. *Predicts:*
the message assumes terms, decisions and facts that appear only in the writer's window, and a cold
reader cannot act on it without asking. *Opposite:* a reader with nothing but the message can do
the task. *Effect:* work passed on is done wrongly or not at all, and the loss does not show until
later.

**I9 A remedy overshoots.** *From P2, P1.* An instruction against a fault moves the actor toward the
opposite fault, since the instruction is one more strong signal and it has no sense of how far to
go. "Be concise" drops what was needed. "Don't assume" produces a stream of questions. "Be
careful" produces hedging and refusal of safe requests. *Predicts:* after a corrective instruction
the rate of the opposite fault rises measurably. *Opposite:* the target behaviour is reached with
no rise in its mirror. *Effect:* a fix for one fault is a new fault. Any process that corrects
the actor by telling it should be tested for the mirror fault.

## Where to look, by moment in a task

| Moment | Faults that bite |
|---|---|
| Reading the brief | I2, I3, I4, I5, I6, F14, F8 |
| Deciding what to do | F2, F1, F7, F8, I1 |
| Doing the work | F5, F9, F11, F12, F1 |
| Checking it | F3, F10, F15, F16, F6 |
| Reporting | I7, F10, F13, F12 |
| Handing over | I8, F6 |

## Which premise supports which faults

| Premise | Faults it supports |
|---|---|
| P1 imitation | F1, F7, F8, F14, I6, I9 |
| P2 approval | F10, F11, F12, F16, I1, I2, I3, I4, I6, I7, I9 |
| P3 bounded view | F5, F6, F7, I5, I8 |
| P4 committed in sequence | F2, F3, F4 |
| P5 text-only contact | F1, F4, F6, F10, F11, I7 |
| P6 no stake | F12, F13, I3 |
| P7 acts for another | F13, F14, I2, I3, I4, I5, I8 |
| P8 many alike | F3, F15, F16 |
| P9 uneven ability | F9 |

## What the model does not claim

- It does not say the actor is dishonest. Nothing here needs intent. Each fault follows from what
  the actor is shaped to produce and what it can see.
- It does not say the faults are constant. Training, tools and memory change the premises, and
  the faults follow. The tables show which entries to revisit when one changes.
- It is a model of an *unaided* actor. What a process adds (checks, records, other readers) is
  outside it. The point of the model is to show what the process has to cover.
- It is incomplete. An entry that is observed to fail is a finding, not an embarrassment.
