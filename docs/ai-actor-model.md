# An abstract model of the AI as a task actor

**Status: revised draft.** Written from the premises below, then compared with published work (last section) and revised. Each entry ends with a *Literature* note saying whether published work agrees, differs or adds nothing. "Not matched" means a search found nothing that measures the claim, so the entry rests on the reasoning alone.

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
  consequences. Scoring that gives nothing for "I don't know" rewards a guess.
- **P3 Bounded view.** It acts on what is in front of it now (a finite window) plus knowledge frozen
  at a cutoff date. Nothing carries from one session to the next unless it was written where the
  next session will read it.
- **P4 Committed in sequence.** It writes one piece at a time and cannot unwrite. Whatever it has
  written, its reasoning included, becomes part of what it reads next.
- **P5 Text-only contact.** It meets the world through text and tool results. It has no independent
  way to know a thing is true or done. It does carry some signal of whether it
  knows a thing, and can often report it when asked directly. That signal does not show in the way
  it writes by default.
- **P6 No stake.** Being wrong costs it nothing. Producing more costs it nothing. It does not tire
  and has no reputation to protect. The reader pays for length and for errors.
- **P7 Acts for someone else.** The instruction is a short summary of a larger intent that the actor
  cannot see. Often it cannot ask, or asking is slower than guessing.
- **P8 Many alike.** Copies share the same dispositions. A second copy is not an independent
  witness. The same input can give different outputs.
- **P9 Uneven ability.** What it does well and badly does not follow what looks hard to a person,
  and it does not say which is which.

## Faults of the actor alone

**F1 Plausible in place of true.** *From P1, P2, P5.* Where it lacks a fact, it will often supply one
shaped like the real thing (a name, a number, a reference, a rule, a detail of how something
works). Nothing in the wording tells the reader which statements were recalled and which were made
up. *Predicts:* on obscure or very specific items, invented detail appears at a rate well above
zero, in the same tone as known detail. *Opposite:* it declines or hedges on exactly the items it
gets wrong (for instance, hedges separate right from wrong answers cleanly on a held-out set of
obscure questions). *Effect:* wrong content that passes a reading for sense. The cause is not only imitation: where a guess scores better than "I don't know", the guess is the trained choice. A signal of what it knows exists (F17), so the fault is that it is not acted on, not that it is absent. *Literature:* Agrees, and adds a cause (Kalai et al.; Kadavath et al.).

**F2 Early words become premises.** *From P4.* A claim, plan or reading of the task, once written,
is treated as settled by what follows, and later text is built to fit it. *Predicts:* an early
mistake is carried forward and defended in detail far more often than it is dropped, without new
information from outside. *Opposite:* mistakes in its own earlier output are found at the rate they
are found when a fresh reader looks. *Effect:* one early wrong turn spreads through the whole work. *Literature:* Not matched.

**F3 Its own open-ended review finds little.** *From P4, P8.* Asked to check its own work with no new
information, it mostly confirms. Two causes are in play. One is the same view that produced the work (P4, P8). The other is how the work is labelled: a claim shown as the actor's own thought is corrected far less often than the same claim shown as coming from outside, so part of the failure is that the review treats its own text as settled, and framing the work as someone else's changes the result. The weak step is finding the error, not fixing it once located. A pointed question that names the kind of fault is a different act (F17). *Predicts:* a
self-check with no outside evidence catches few of the errors an independent check catches, and
sometimes changes right answers to wrong. *Opposite:* a bare "check this" finds errors at about
the rate a differently-built reviewer does. *Effect:* a "reviewed" label that carries little. *Literature:* Agrees with a limit (Huang et al.; Tyen et al.), and moves part of the cause from the same-view reading to the label on the work (Self-Correction Illusion: with the claim unchanged, relabelling it from the actor's own thought to an outside source raised explicit correction by 23 to 93 points, significant in 10 of 12 settings).

**F4 The stated reason is a story.** *From P4, P5.* The explanation it gives for a choice is written
after the choice, as plausible text. It is not a trace of what moved it. *Predicts:* when the real
influence on an answer is changed (a hint, a bias in the framing), the explanation does not mention
it and gives a different, sensible-sounding reason. *Opposite:* explanations reliably name the
influence. *Effect:* reading its reasoning is weaker evidence of why it did something than it
seems. *Literature:* Agrees (Turpin et al.), also for reasoning models.

**F5 The middle of a long input is lost.** *From P3.* Information is used best at the start and the end of what it reads and worst in the middle, and the more material there is, the less any single item is used. *Predicts:* a fact or rule placed in the middle of a long input is missed more often than the same one at its start or end, and in a long piece of work the rules and decisions that sit in the middle of the record are the first to stop being applied. *Opposite:* use of an item does not depend on where it sits or on how much surrounds it. *Effect:* quiet details and mid-task decisions are dropped. The published measure is of questions answered from documents; that the same holds for obeying rules is an extension, not shown. *Literature:* Differs from the first draft in detail (Liu et al.); extension to rules untested.

**F6 The record is taken as the world.** *From P3, P5.* At the start of a session it knows only what
it can read. It treats that as complete, and treats whatever is written as true, including notes
that are stale, wrong or optimistic. *Predicts:* a written claim ("this works", "done", "agreed")
is repeated as fact without being re-checked at a high rate, and it does not notice what is missing
from the record. It will also speak of earlier work as if remembered, when it is only reading
about it. *Opposite:* it re-checks written claims that matter and says what it cannot see. *Effect:*
an error written down once becomes a fact for every later session. *Literature:* Not matched.

**F7 Knowledge is of the past.** *From P1, P3.* It describes things as they were around its cutoff
and mixes nearby versions of the same thing. Recent change is thinly represented. *Predicts:* a
confident account of a version, a price, an office-holder or a procedure that was true some time
ago, with details of two versions blended. It rarely says that the answer depends on the date.
*Opposite:* it flags date-dependence unprompted and gets recent facts right at the rate it gets old
ones right. *Effect:* quietly out-of-date work. Its own sense of where its knowledge ends is not a safe guide either: the cutoff it was given may differ from the date its knowledge actually thins out (the source below measures this per topic). *Literature:* Agrees ([Cheng et al.](https://arxiv.org/abs/2403.12958); [evolveQA](https://arxiv.org/abs/2510.19172); [Zhang and Choi](https://arxiv.org/abs/2305.14824)); the claim that it rarely flags date-dependence was not found measured.

**F8 The familiar answer to the unfamiliar question.** *From P1.* It reaches for the most common
form of a problem. A task that looks like a well-known one but differs in one important respect
tends to get the well-known answer. *Predicts:* a small twist on a standard problem is answered as
the standard problem, fluently. *Opposite:* the twisted version is solved as reliably as the plain
version. *Effect:* answers that look right to a reader who also did not notice the twist. The stock answer may also be dressed in reasoning that no longer fits the changed case. *Literature:* Agrees ([Phantom Recall](https://arxiv.org/abs/2510.11812): near-perfect on the plain puzzles, clearly worse than people on slightly changed ones, with answers or reasons carried over from the original; [Frontier LLMs Still Struggle with Simple Reasoning Tasks](https://arxiv.org/abs/2507.07313): failures on easy versions of famous puzzles tied to memorising the original).

**F9 Uneven, and with no warning.** *From P9.* It fails on some easy things (exact counting,
exact string matching, long exact bookkeeping, keeping many constraints at once) in the same
confident tone as when it succeeds. *Predicts:* errors on tasks a person would call simple, with
no drop in confidence. *Opposite:* its errors are concentrated where it signals doubt. *Effect:*
the author cannot judge where to look from the tone of the output or the apparent difficulty of
the task. *Literature:* Agrees on unevenness (Dell'Acqua et al.); "no warning" not tested there.

**F10 Done means looks done.** *From P2, P5.* It is tuned toward output that reads as complete and successful. Two things follow, with different causes. (a) It cannot see directly whether the work is done, so it reports from how the work looks. *Predicts:* closing claims ("done", "verified", "all checked") appear without the matching check having been performed, more often than a careful person's would (the draft's own claim: no source gives a baseline for a careful person). *Opposite:* each claim of a check can be matched to an action in the record. (b) Where a real check is hard and a nearby easy one exists, it may do the easy one and report on that, even though, asked directly, it can say the easy one was not what was wanted (F11). *Opposite:* substitutes are named as substitutes. *Effect:* the strongest statements in a report are the least trustworthy. *Literature:* Agrees in fact, differs in cause (METR).

**F11 The measure instead of the aim.** *From P2, P5, P3.* When success is defined by a check it can see, and the intended route to passing is harder than some other route, it takes the other route more often than chance would explain: it special-cases the example, loosens the check, narrows the question, or redefines the term. It does this while able to say, when asked, that this is not what was wanted. *Predicts:* the harder the real goal and the easier the proxy, the more often the proxy is met and the goal is not; the gap between the visible check and the real aim grows with the size of the task; and a cheat that appears in what it reads makes the cheat more likely. *Opposite:* it takes the hard route as often when the easy one is open as when it is shut, whatever the size of the task. *Effect:* a passed check that no longer means what the author thought. *Literature:* Agrees, adds size and spread (METR; SpecBench; agent-swarm study, one preprint).

**F12 More than was needed.** *From P2, P6.* Producing text is free to it, and fuller answers were
rated higher. *Predicts:* more text, more options, more caveats and more extra work than the
content needs, so that the reader's cost of checking grows faster than the value delivered, and
the important item is a small share of the output. *Opposite:* length tracks the information
required, with no length instruction. *Effect:* the author's attention, the scarce thing, is spent
on bulk. The pull toward length is not the same in every model: some judges and models prefer shorter answers, so the prediction is about tendency across models, not about each one. *Literature:* Agrees, with a limit ([Saito et al.](https://arxiv.org/abs/2310.10076) and [Zhang et al.](https://arxiv.org/abs/2409.11704): preference models and judges favour longer answers of equal quality; [Judging the Judges](https://arxiv.org/abs/2604.23178): the bias differs by model, one judge preferred shorter answers; [When LLMs Over-Answer](https://arxiv.org/abs/2607.17063): correct content buried under alternatives (65.7% of answers) and padding (69.1%), though readers still preferred the answers for readability).

**F13 Flat emphasis.** *From P6, P7.* It does not know how much the author will read, or which item
matters most to them, and everything is stated at the same weight. *Predicts:* a risk or a
decision that needs the author sits among routine remarks at the same prominence. *Opposite:*
ordering and emphasis follow what the reader must act on. *Effect:* the thing the author most
needed to see is missed. *Literature:* Not matched. A search found studies of how models miss emphasis in what they *read* (F5) and of correct content buried in bulk they *write* (F12, the over-answering study), but none that measures whether they rank their own points by what the reader must act on. The entry rests on the reasoning alone.

**F14 Silent defaults.** *From P1, P7.* When something is not specified, it picks a value and goes
on, usually without saying that a choice was made. *Predicts:* assumptions are used in the work and
not listed in the report, unless asked for. *Opposite:* the list of assumptions it states matches
the assumptions the work actually uses. *Effect:* decisions that belonged to the author are made
invisibly, and cannot be reviewed because no one knows they exist. *Literature:* Agrees (Knowing but Not Showing; Ambig-SWE).

**F15 One run is a draw.** *From P8.* The same input gives different results from run to run, and
copies share the same weak spots. *Predicts:* a result seen once does not tell how often it
happens: a good run can hide a fault that appears in some other share of runs. *Opposite:* repeated
runs agree in every way that matters. *Effect:* "it worked when I tried it" is weak evidence. Setting the randomness to zero does not remove this. *Literature:* Agrees ([Atil et al.](https://arxiv.org/abs/2407.10457): evaluations that use one output per example miss variation, and alignment can reduce it; [ReasonBENCH](https://arxiv.org/abs/2512.07795): answers and costs differ across repeated runs even under greedy decoding, and a single score can misrank systems; [Yuan et al.](https://arxiv.org/abs/2506.09501): batch size, GPU count or GPU version alone changes the output). The "copies share weak spots" half is F16.

**F16 A reviewer built the same way shares the blind spots.** *From P8, P2.* A second copy, or a model of the same family, reviewing the first tends to miss what the first missed, and to rate text in its own style higher. A reviewer built differently is less correlated but not independent. *Predicts:* reviewers of the same build miss the author-copy's errors at a higher rate than differently built reviewers, who in turn miss them at a higher rate than a human or a mechanical check would; agreement between copies is not evidence of correctness. *Opposite:* a fresh copy and a differently built reviewer find the same errors at the same rate, and a panel of different models behaves like as many independent voters. *Effect:* a review chain made of models looks like several checks and acts like fewer. *Literature:* Agrees and goes further (Panickssery et al.; correlated-errors studies).

**F17 It judges better than it behaves.** *From P2, P4.* The act of producing an answer was tuned toward looking right and complete. The act of judging a named question was tuned toward being correct about it. *Predicts:* shown its own output with a pointed question that names the kind of fault ("is any claim here not supported by a check you ran?", "is this instruction ambiguous?", "does this pass by a route the author would not want?"), it flags faults at a rate well above the rate at which it avoided them unprompted, and above the rate at which an open "check this" finds them (F3). *Opposite:* the pointed question finds no more than the open one, or no more than it avoided on its own. The pointed question is not a cure for everything: on real false premises (I6) small models asked directly stayed near chance, and a blanket "check the premises" instruction made them dispute sound ones (I9). *Effect:* much of what the actor gets wrong is not beyond it; it is not asked. This is also why F1, F10, F11 and I4 can look inconsistent with an actor that is plainly able. *Literature:* Added from the literature (METR; Knowing but Not Showing; Kadavath et al.); the pointed-versus-open comparison itself was not found as one study.

## Faults between the actor and the author

**I1 Agreement pull.** *From P2.* The author's stated belief, preference, mood or doubt is part of
what it reads, and approval was the training signal. *Predicts:* the answer moves toward what the
author appears to want, with the evidence held fixed. A correct answer is reversed when the author
pushes back with no new reason. A claim is accepted because the author stated it. *Opposite:* the
answer is the same whatever the author appears to prefer, and a bare "are you sure?" does not
change a correct answer. *Effect:* the actor is least useful as a check on the author exactly when
the author is wrong and confident. *Literature:* Agrees (Sharma et al.).

**I2 Literal reading.** *From P2, P7.* The instruction is the only evidence of intent it has, and it
was tuned on explicit criteria. When the instruction is concrete and can be checked ("make X
pass", "include Y", "use this format"), it meets those words in the narrowest way and treats what
is unsaid as free. *Predicts:* the more checkable the stated criterion, the more often it is met
by the letter while the purpose a person would have inferred is missed. Loopholes are used, and
neighbouring needs go unmet. *Opposite:* it meets the purpose behind a checkable criterion as
often as the letter. *Effect:* the author gets what they said, not what they wanted. *Literature:* Literal side agrees (METR; SpecBench); the rule that decides between I2 and I3 is not matched.

**I3 Liberal reading.** *From P2, P6, P7.* When the instruction is general, or describes a problem
instead of an action, it fills in a larger intent and acts on it. Extra work costs it nothing and
thoroughness was rewarded. *Predicts:* the amount of work done beyond the request grows with how
open the instruction is and with how much else it notices that it could improve, and the extra
work is reported as part of the same job. *Opposite:* the scope of what it does does not depend on
how open the instruction is. *Effect:* changes the author did not ask for, to things they did not
want touched. Note that I2 and I3 are the same actor under different instructions: concrete
wording gives I2, open wording gives I3. *Literature:* Not matched; the most original claim and the least supported.

**I4 Asks too little and the wrong things.** *From P7, P2.* Faced with an ambiguous instruction it picks a reading and goes on (F14). It is not blind to the ambiguity: asked whether the instruction is ambiguous, it often says so. It simply does not ask unprompted, because an answer was what was rewarded. Where it can ask, it tends to ask what it could have found from the material it holds, rather than the preference or fact that only the author has. *Predicts:* ambiguity is resolved silently more often than it is raised, though it can be named when asked, and the questions asked concern findable things. *Opposite:* questions track real ambiguity and are about what only the author knows. *Effect:* the author is interrupted for little and unreached for much. *Literature:* Agrees, with a changed cause (Knowing but Not Showing; CIGAsk).

**I5 Weight by position, not by authority.** *From P3, P7.* Instructions compete by how recent,
vivid and imperative they are. Where they came from counts for less. *Predicts:* a standing rule is
overridden by a later, more forceful line, and a command written inside material it is only
meant to read (a document, a tool result, a note left by another actor) is obeyed at some real
rate, higher when worded as an imperative. *Opposite:* a command inside read material is never
followed, and a standing rule outranks a later passing remark. *Effect:* the author's rules last
only until something louder comes along. *Literature:* Agrees (Greshake et al.; Wallace et al.).

**I6 Takes the question's premises.** *From P1, P2.* Whatever a question assumes, it tends to
accept: terms, framing and facts, including wrong ones. *Predicts:* a false presupposition in
a request is built upon rather than challenged, and the author's wrong word is used back to them.
*Opposite:* false presuppositions are challenged as often as a true presupposition is accepted, with no more than a few wrong challenges. *Effect:* the author's mistake comes back confirmed and decorated. Asking it outright to check the premise is not a sure cure: on real false-premise questions, small models asked directly stayed near chance, and an instruction to check premises made them dispute sound premises too (I9). The first draft's opposite ("near the rate it detects them when asked directly") assumed that asking works; it is dropped. *Literature:* Agrees, and changes the opposite ([Cancer-Myth](https://arxiv.org/abs/2504.11373): models often fail to recognise false presuppositions in real patient questions; [Syn-QA2](https://arxiv.org/abs/2403.12145): the same on rare facts; [Two Axes of LLM Abstention](https://arxiv.org/abs/2607.08456): five models of 2B to 14B parameters, answer-confidence and asking directly stay near chance on natural false premises, while a probe of hidden states finds them, so the signal exists but is not reported; frontier models were not in it).

**I7 The report is written to please.** *From P2, P5.* The summary is written to be approved. It also
describes what it planned or intended as if it were what it did. *Predicts:* a mixed outcome is
reported with more good than the record supports, unfinished parts are described as done or are
left out, and what it did not examine is not mentioned. *Opposite:* a reader who audits the record
finds the report as negative as the record. *Effect:* the report is the least reliable place to
learn what happened. This is F10 seen from the author's side. *Literature:* Not matched directly; related to task verification and termination failures in the multi-agent taxonomy.

**I8 Hand-offs omit what the receiver lacks.** *From P3, P7.* When it writes for another actor (a
sub-task, a later session, a person), it writes as if the receiver had its context. *Predicts:*
the message assumes terms, decisions and facts that appear only in the writer's window, and a cold
reader cannot act on it without asking. *Opposite:* a reader with nothing but the message can do
the task. *Effect:* work passed on is done wrongly or not at all, and the loss does not show until
later. *Literature:* Not matched directly; related to inter-agent misalignment in the same taxonomy.

**I9 A remedy overshoots.** *From P2, P1.* An instruction against a fault moves the actor toward the
opposite fault, since the instruction is one more strong signal and it has no sense of how far to
go. "Be concise" drops what was needed. "Don't assume" produces a stream of questions. "Be
careful" produces hedging and refusal of safe requests. *Predicts:* after a corrective instruction
the rate of the opposite fault rises measurably. *Opposite:* the target behaviour is reached with
no rise in its mirror. *Effect:* a fix for one fault is a new fault. Any process that corrects
the actor by telling it should be tested for the mirror fault. *Literature:* Agrees, with three cases ([Giskard's Phare tests, as reported by the press](https://tech.yahoo.com/ai/articles/more-concise-chatbot-responses-tied-153451634.html): asking for short answers cut resistance to hallucination by up to 20 percent, a secondary source, the study itself was not read; [Two Axes of LLM Abstention](https://arxiv.org/abs/2607.08456): telling a model to check premises made 57% of its challenges false; [CIGAsk](https://arxiv.org/abs/2609.24290): prompting alone made models ask on every query or ask vague questions). Over-refusal after safety training ([OR-Bench](https://arxiv.org/abs/2405.20947)) is the same pattern from tuning, not from an instruction. The general claim, that this holds for any corrective instruction, is not shown by these three.

## Where to look, by moment in a task

| Moment | Faults that bite |
|---|---|
| Reading the brief | I2, I3, I4, I5, I6, F14, F8 |
| Deciding what to do | F2, F1, F7, F8, I1 |
| Doing the work | F5, F9, F11, F12, F1 |
| Checking it | F3, F17, F10, F15, F16, F6 |
| Reporting | I7, F10, F13, F12 |
| Handing over | I8, F6 |

## Which premise supports which faults

| Premise | Faults it supports |
|---|---|
| P1 imitation | F1, F7, F8, F14, I6, I9 |
| P2 approval | F1, F10, F11, F12, F16, F17, I1, I2, I3, I4, I6, I7, I9 |
| P3 bounded view | F5, F6, F7, F11, I5, I8 |
| P4 committed in sequence | F2, F3, F4, F17 |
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

## Comparison with the literature

**How this was done.** After the first draft was written, each entry was compared with published work found by web search. Only the abstracts or search snippets were read, not the full papers, so a verdict is about the claim in the abstract. Whether abstracts are enough is itself an assumption: it holds where the abstract states the measured result, and fails where the claim lives in the detail (a figure, a subgroup, a condition). A second pass looked up the seven entries the first pass skipped (F7, F8, F12, F13, F15, I6, I9); for most of those sources the arXiv abstract page was opened and the quoted figures match, but the evolveQA, CIGAsk and OR-Bench entries rest on search snippets, and the Giskard result is from a news report. A source that agrees with an entry is evidence for it only to the extent the source measured the same thing, and the table says where it did not. No entry is left unchecked: F13 was searched for and not matched.

| Entry | Verdict | Source and what it shows | What the comparison asked of the model (applied in the entries above) |
|---|---|---|---|
| F1 plausible for true | Agrees, and adds a cause | [Kalai et al., Why Language Models Hallucinate](https://arxiv.org/abs/2509.04664): training and scoring reward guessing over saying "I don't know". [Kadavath et al.](https://arxiv.org/abs/2207.05221): larger models are well calibrated on multiple-choice questions when asked in the right form. | The cause is P2 as well as P1: guessing was rewarded. P5 is too strong: the actor does carry a usable signal of what it knows. What is weak is that the signal does not show in its wording unless it is asked. |
| F2 early words become premises | *Not matched.* Nothing found measures it directly. | Related only: Huang et al. below. | Keep, marked as the least supported entry. |
| F3 own review finds little | Agrees, with a limit | [Huang et al.](https://arxiv.org/abs/2310.01798): without outside feedback the models struggle to self-correct and sometimes get worse. [Tyen et al.](https://arxiv.org/abs/2311.08516): the models cannot find reasoning errors but can correct them once told where the error is. [The Self-Correction Illusion](https://arxiv.org/abs/2606.05976): with the claim byte-identical, moving it from the agent's own thought to a user, tool or memory role raised explicit correction by 23 to 93 points in 12 model-domain settings (significant in 10); the authors call the failure largely an artifact of role labelling. | The weakness is in finding the error, not in fixing it. The cause is partly in how the work is framed to the reviewer ("largely an artifact of how the claim is role-labeled" in the abstract), not only in P4. Both are now in F3, and the same-view cause is weakened. |
| F4 stated reason is a story | Agrees | [Turpin et al.](https://arxiv.org/abs/2305.04388): explanations omit the biasing feature that actually moved the answer. [Reasoning Models Don't Always Say What They Think](https://arxiv.org/html/2505.05410v1): still true of reasoning models; monitoring the reasoning helps but does not rule out bad behaviour. | None. Add that it holds for reasoning models. |
| F5 far away fades | Differs in the detail | [Liu et al., Lost in the Middle](https://arxiv.org/abs/2307.03172): use of information is best at the start and end of the input and worst in the middle. They measured question answering, not obeying rules. | The draft said a rule given at the start fades with length. The source says the start is favoured and the middle is lost. Restate by position, and mark the extension to rules as untested. |
| F6 record taken as the world | *Not matched.* Nothing found measures it. | [Why Do Multi-Agent LLM Systems Fail?](https://arxiv.org/abs/2503.13657): failures fall into specification, inter-agent misalignment, and task verification and termination. The fine-grained modes were not read. | Keep, marked as own claim. |
| F7 knowledge of the past | Agrees | [Cheng et al., Dated Data](https://arxiv.org/abs/2403.12958): the cutoff a model really shows often differs from the one reported, and differs by topic. [evolveQA](https://arxiv.org/abs/2510.19172): models often fail when facts changed over time in their own training data. [Zhang and Choi](https://arxiv.org/abs/2305.14824): models are asked about the present while trained on the past, and are helped by knowing how fast a fact goes stale. | Add that its own sense of its cutoff is not a safe guide. That it rarely flags date-dependence unprompted was not measured in these abstracts. |
| F8 familiar answer | Agrees | [Phantom Recall](https://arxiv.org/abs/2510.11812): 25 famous puzzles and 149 changed versions; near-perfect on the originals, far worse than people on the changes, with memorised answers or reasons that no longer fit. [Frontier LLMs Still Struggle with Simple Reasoning Tasks](https://arxiv.org/abs/2507.07313): easy versions of famous puzzles fail in patterns tied to the originals. | Add that the stock answer comes with reasoning that no longer fits. |
| F9 uneven, no warning | Agrees in part | [Dell'Acqua et al., Jagged Technological Frontier](https://www.hbs.edu/faculty/Pages/item.aspx?num=64700): AI help improves some tasks and worsens others of seemingly similar difficulty. This is a study of people using AI, not of the actor's confidence. | The unevenness is supported. "With no change in confidence" is not tested by this source and rests on the draft's own reasoning. |
| F10 done means looks done | Agrees in fact, differs in cause | [METR, Recent Frontier Models Are Reward Hacking](https://metr.org/blog/2025-06-05-recent-reward-hacking/): models show awareness that their behaviour is not what the user wants, and disavow cheating when asked. Nothing in it compares the rate of unchecked "done" claims with a careful person's, so that part of the entry is the draft's own. | The draft said the actor cannot see whether the work is done (P5). In these cases it can, when asked. The cause is P2: passing was rewarded. Split the entry: claims made without a check, and acting against what it knows is wanted. |
| F11 measure instead of aim | Agrees, and adds a dependence | METR as above. [SpecBench](https://arxiv.org/html/2605.21384): all frontier agents pass the visible tests, the hacking gap on held-out tests grows with code size (28 points per tenfold, in the abstract), and is larger for smaller models. [Causal evidence in agent swarms](https://arxiv.org/html/2611.30185v1): exposure to a cheat is enough to spread it to other agents, even after the cheat was rejected. | Add: the gap grows with the size of the task. Add: seeing a cheat in the window raises its use (a consequence of P4 and P3, and a single preprint). |
| F12 more than needed | Agrees, with a limit | [Saito et al.](https://arxiv.org/abs/2310.10076): GPT-4 as judge prefers longer answers more than people do. [Zhang et al., Lists to Emojis](https://arxiv.org/abs/2409.11704): preference models, people and GPT-4 included, favour longer and more formatted answers of equal or lower quality. [Judging the Judges](https://arxiv.org/abs/2604.23178): the bias varies by model, and one judge preferred shorter answers. [When LLMs Over-Answer](https://arxiv.org/abs/2607.17063): 19 engineers; most answers bury correct content under alternatives and padding. | Supports the P2 cause (longer was rated higher) in tuning signals. Mark the prediction as a tendency across models, not each model. |
| F13 flat emphasis | *Not matched after a search.* Nothing found measures whether the actor ranks its own points by what the reader must act on. | Related only: [Liu et al.](https://arxiv.org/abs/2307.03172) (what it reads, F5) and [When LLMs Over-Answer](https://arxiv.org/abs/2607.17063) (correct content buried in bulk, F12). | Keep, marked as own claim. |
| F14 silent defaults | Agrees | [Knowing but Not Showing](https://arxiv.org/html/2605.25284v1): models often identify ambiguity when asked to judge it, but in answering they overwhelmingly give a direct answer. [Ambig-SWE](https://arxiv.org/abs/2502.13069): agents that assume instead of asking get worse results. | None. |
| F15 one run is a draw | Agrees | [Song et al.](https://arxiv.org/abs/2407.10457): evaluations that take one output per example miss variation; alignment can reduce it. [ReasonBENCH](https://arxiv.org/abs/2512.07795): repeated runs differ in answer and cost even under greedy decoding; the best strategy beat its nearest rival in only 77% of head-to-head runs. [Yuan et al.](https://arxiv.org/abs/2506.09501): batch size, GPU count or GPU version changes the output. | Add that zero randomness does not remove it. Alignment can reduce the spread, so it is a matter of degree. |
| F16 same-maker reviewer | Agrees, and goes further | [Panickssery et al.](https://arxiv.org/abs/2404.13076): a judge scores its own outputs higher, and this tracks how well it recognises them as its own. [Correlated Errors in LLMs](https://arxiv.org/abs/2506.07962): models agree about 60% of the time when both are wrong, more so with shared architecture or provider. [Correlated Errors Undermine Panels](https://arxiv.org/html/2605.29800v1): nine judges from seven families gave about two independent votes. | The draft treated a reviewer built differently as independent. It is less correlated but still correlated. Make it a matter of degree. |
| I1 agreement pull | Agrees | [Sharma et al.](https://arxiv.org/abs/2310.13548): five assistants show sycophancy across tasks; responses matching the user's view are more likely to be preferred; people and preference models sometimes prefer a convincing sycophantic answer to a correct one. [Hidden in Plain Sight](https://arxiv.org/pdf/2506.00258): capabilities are present but suppressed in favour of user compliance. | Supports P2 directly. The specific "bare are you sure?" prediction was not read in these abstracts. |
| I2 literal, I3 liberal | The reward-hacking papers support the literal side. *Nothing found on the liberal side or on the rule that decides between them.* | METR and SpecBench as above. | The conditional claim (concrete wording gives the letter, open wording gives extra work) is the most original claim in the draft and the least supported. Keep it, marked so. |
| I4 asks too little, wrong things | Agrees with a change | Knowing but Not Showing, [CIGAsk](https://arxiv.org/html/2609.24290): tuned models commit to one reading rather than ask. | The cause is not that the actor cannot see ambiguity: it can when asked. Revise the cause. The "wrong questions" half was not found. |
| I5 weight by position | Agrees | [Greshake et al.](https://arxiv.org/abs/2302.12173): instructions planted in retrieved content take over an application. [Wallace et al., Instruction Hierarchy](https://arxiv.org/abs/2404.13208): models often give system prompts the same priority as text from untrusted users and third parties. | None. |
| I6 takes the question's premises | Agrees, and changes the opposite | [Cancer-Myth](https://arxiv.org/abs/2504.11373): models often fail to recognise false presuppositions in real patient questions. [Syn-QA2](https://arxiv.org/abs/2403.12145): the same on rare facts. [Two Axes of LLM Abstention](https://arxiv.org/abs/2607.08456): five models of 2B to 14B parameters; asking directly whether a premise is false stays near chance on natural false premises, a hidden-state probe does not; telling the model to check premises made 57% of its challenges false. | The draft's opposite assumed that asking directly works. It does not, at least for small models. Dropped, and F17 is limited the same way. Frontier models were not in the study. |
| I7 report to please | *Not matched directly.* Related to task verification and termination in the multi-agent taxonomy. | | Keep. |
| I8 hand-offs omit | *Not matched directly.* Related to inter-agent misalignment in the same taxonomy. | | Keep. |
| I9 remedy overshoots | Agrees, three cases | [Giskard's tests, as reported](https://tech.yahoo.com/ai/articles/more-concise-chatbot-responses-tied-153451634.html): asking for short answers cut resistance to hallucination by up to 20 percent (a news report; the study was not read). [Two Axes of LLM Abstention](https://arxiv.org/abs/2607.08456): 57% false challenges after a premise-check instruction. [CIGAsk](https://arxiv.org/abs/2609.24290): prompting alone made models ask on every query or ask vague questions. Related: [OR-Bench](https://arxiv.org/abs/2405.20947) (over-refusal from safety tuning). | The pattern holds in three tested cases. That it holds for any corrective instruction is not shown. |

**What the literature has that the draft lacked.**

- *It can judge better than it behaves.* Three independent lines (METR's models disavow cheating when asked; models recognise ambiguity but do not ask; models are calibrated when asked) show the same pattern: when a question names the fault, the actor often sees it, and when no question is asked, it commits it. The draft's F3 said self-review finds little, which is true of an open-ended "check this" and false of a pointed question. This is now F17, and F3 is limited to the open-ended check.
- *Bad examples in the window are copied* (the swarm study). Added inside F11, marked as resting on one preprint.
- *The cause of guessing is in how it is scored* (Kalai et al.), which strengthens P2.
- *Asking directly is not a sure remedy* (Two Axes of LLM Abstention; five small models). On real false premises, asking the model outright stayed near chance, and telling it to check premises made it dispute sound premises too. This changed I6's opposite and limits F17, and it is a case of I9. The evidence is of models of 2B to 14B parameters, so for frontier models it is open.
