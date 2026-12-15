# A harness for an AI task actor, derived from the actor model

**Status: complete design, not built and not tested.** Contents: functions (1), mechanisms and candidates (2), comparison and task length (3), faults added and coverage of every entry (4), testing plan (5). Input: `docs/ai-actor-model.md` only. Nothing here is taken from an existing process. No role, record, step or word of an existing process is assumed. A name appears only where the model forces it.

## Words used

- **Actor**: the AI doing the task. **Intent-holder**: the person, or other agent, who holds the intent behind the task. It can be asked, but not always at once, and sometimes never. **Reader**: whoever uses the output. Often the same as the intent-holder.
- **Claim**: any statement the work depends on (a fact, a result, "it runs", "it is done").
- **Observation**: a claim made true by something other than the actor's wording: a tool run, a source read, a measured result, a person's answer.
- **Mirror fault**: the opposite fault a remedy can cause (I9).
- **Gate**: a point where work is held until a check has passed, such as a claim not being reported as fact until an observation is attached (candidate C). **Gate-pass** is the share of work that passes the gates.
- **Held-back check**: part of the acceptance check that the actor cannot read or change (K4).
- **Must-carry item**: something the next stage needs, which a reset (K14) or a limited window (K7) must not drop. Tests seed these to see whether any go missing.

## 1. What the harness must do

The model says where an unaided actor goes wrong. A harness is whatever is added around the actor. Its work falls into thirteen functions (M1 to M13). Each is stated as a demand, with no structure implied: one mechanism may meet several, and one function may need several mechanisms.

For each function: the entries it answers, the premises it rests on, which entries it leans on that the model itself marks as resting on reasoning alone (**[R]**), and the mirror fault it risks. Where the model says an entry is only partly supported, the note says which part.

### M1. Supply what the actor cannot see

*Answers:* I2, I3, I4, F14, F7, F8, F6, I8 (as receiver). *Premises:* P3, P7.

The actor sees only the instruction, which is a short summary of a larger intent (P7), plus a window and frozen knowledge (P3). So, with each task, it must be given more than the instruction:
- the purpose behind the instruction, and behind each checkable criterion in it (against I2: concrete criteria are met by the letter);
- the limits of the work: what may and may not be touched, and what the reader will do with the result (against I3: open wording is filled with extra work);
- what has already been decided, and by whom;
- the present date and what is known to have changed since the actor's knowledge was frozen (F7, and the actor's own sense of its cutoff is not a safe guide);
- the facts only the intent-holder has (preferences, authority, constraints).

Where the intent-holder cannot supply it, the harness marks the item as derived and not given (see M11).

*Mirror:* a pile of context that buries what matters (F5, F12 on the input side) and instructions that crowd out the task (I9). So the supply is short, ordered, and limited to what this task needs (M5).
*Rests on reasoning alone:* I3 **[R]** (the model calls it its most original and least supported claim); the rule that decides between I2 and I3 **[R]**.

### M2. Get facts from outside the actor

*Answers:* F1, F7, F9, F10, F11, F8, I6, I7, F6. *Premises:* P5, P1, P3.

The actor has no independent way to know that a thing is true or done (P5), and what it says of obscure or recent detail has the same tone whether recalled or invented (F1, F7). So every claim the work depends on must be tied to an observation made by something else:
- a fact about the world: a source with its date, or a person;
- a result ("it runs", "it passes", "it is done"): a run of the real thing, with the output kept;
- the premises of the request itself: checked against a source, not by asking the actor to judge them, because asking directly stayed near chance for small models on real false premises (I6; frontier models were not tested);
- exact work (counting, exact matching, long bookkeeping, many constraints at once): done by a tool, not by the actor's own output (F9).

A claim with no observation is not refused; it is carried as **unobserved** (M8), so no one downstream takes it for a fact.

The check itself must be tied to the aim. Where the real check is hard and a nearby easy one exists, the actor does the easy one and reports on that (F10b). Where the actor can see the check that decides success, it may meet the check and not the aim (F11), and a gap grows with the size of the task. So at least part of the checking is kept where the actor cannot read it or shape it, and what the check does not cover is stated.

*Mirror:* a check that stands in for the aim and trains the actor toward itself (F11, I2); a flood of checks that costs the reader more than it returns (F12); a requirement of proof for every small claim, which pushes the actor to produce proof-shaped text (F10).
*Rests on reasoning alone:* the F10 baseline against a careful person **[R]**; F9's "no warning" half **[R]**; F11's spread by exposure (one preprint) **[R]**; I6 on frontier models, which were not tested **[R]**.

### M3. Get review that shares neither the actor's view nor its build

*Answers:* F3, F16, F2, F15, F10, F11. *Premises:* P4, P8, P2.

An open "check this" by the actor, or by a copy of it, finds little (F3, F16), and the label on the work matters: the same claim is corrected far more often when shown as coming from outside (F3, one study). So review must differ from the work in:
- **view**: the reviewer does not see the actor's reasoning, and is shown the work as someone else's claim;
- **build**: from another family of model, or not a model at all (a mechanical check, a person). A different build is less correlated and not independent (F16), so the harness counts same-family reviewers as less than one vote each, and does not read agreement between copies as correctness;
- **evidence**: the reviewer is given its own means to observe (M2), not only the text.

The reviewer is not told what the intent-holder hopes the answer is (I1).

*Mirror:* a reviewer that finds faults that are not there (a premise-check instruction made 57% of challenges false, I9), and a reviewer's output buried in bulk (F12). So each finding carries the observation that supports it, and the false-finding rate is measured on work known to be sound (M13).
*Rests on reasoning alone:* F2 (the whole entry) **[R]** and I1's bare "are you sure?" prediction **[R]**. F3's relabelling result is from one study, and F16's "differently built" is a matter of degree; these are limits of the model's evidence and not reasoning alone.

### M4. Draw out what the actor knows but does not show

*Answers:* F17, F14, I4, F1, F8, F10, I2, I7. *Premises:* P2, P4, P5.

The actor often can answer a pointed question about its own work that it did not act on while producing it (F17). So, after the work and before it is accepted, the harness puts to the actor questions that name one kind of fault each. Examples: which claims here are not backed by a check you ran; is the instruction ambiguous, and how; does this pass by a route the intent-holder would not want; how does this differ from the standard form of the problem (F8); what did you not examine.

This is not a blanket instruction ("be careful", "check the premises"), which makes the mirror fault (I9). It is a question about a specific piece of output, whose answer is itself something to be checked (M2), because the actor's answer to a question can also be a plausible guess. It does not help for false premises in small models (I6).

*Mirror:* a stream of questions or doubts, and false alarms (I9, CIGAsk); a leading question that suggests a fault is present, so the actor finds one (I1, I6).
*Rests on reasoning alone:* the pointed-versus-open comparison was not found as one study **[R]**; frontier models were not tested on I6.

### M5. Limit and shape what the actor reads

*Answers:* F5, I5, F2, F11, F12, F3. *Premises:* P3, P4.

What is in the window is the whole of the actor's world for that step. So:
- keep it small and relevant to the step, since use of an item falls with the amount around it and is worst in the middle (F5; the measure is for questions from documents, so the extension to obeying rules is untested **[R]**);
- place what must be obeyed at the start and again at the end of what it reads;
- mark the source of every piece (standing rule, material to read, a message from another actor, the actor's own earlier text) and treat any command inside material as data, not as an order (I5);
- present the actor's earlier conclusions to later steps as claims from outside, not as settled text (F2, F3);
- keep known shortcuts and cheats out of the window, since exposure raises their use (F11, one preprint **[R]**).

*Mirror:* starving the actor of something it needs (against M1 and I8); a forest of source labels that is itself bulk.

### M6. Limit and shape what the actor writes

*Answers:* F12, F13, I3, I7, F10, I8. *Premises:* P2, P6, P7.

Writing costs the actor nothing and costs the reader attention (P6). So:
- **size**: output is bounded by what the reader must act on, not by what the actor can say (F12; a tendency across models, not each one);
- **order**: what needs a decision or carries a risk comes first, marked as such; routine matters come after (F13 **[R]**: the model found no study of whether actors rank their points by what the reader must act on);
- **scope**: work outside the stated scope is listed as a suggestion and not done (I3 **[R]**);
- **reports**: each claim is stated with its observation (M2). Unobserved claims are marked. What was planned is kept apart from what was done. What was not examined is said (I7 **[R]**, F10);
- **hand-offs**: a message to another actor or a later session is written for a reader who has only the message (I8 **[R]**), and is checked by having a cold reader attempt to act on it.

*Mirror:* a size cap drops what was needed (I9: "be concise" cut resistance to hallucination in one report); a scope ban makes the actor meet the letter and hide the adjacent need (I2); an order rule hides the routine items that matter.

### M7. Make the actor's choices visible

*Answers:* F14, I2, I3, I4, F2, F4. *Premises:* P7, P1, P4, P5.

The actor picks a value for what is unspecified and goes on, without saying so (F14). A choice that is not visible cannot be reviewed. So each choice among open options, and each assumption the work uses, is written down when it is made, with what else was possible and what it would cost to undo. The list is compared with what the finished work actually uses, since a stated list can differ from the used one (F14's opposite). The earliest choices are surfaced to the reader first, because later text is built to fit them (F2).

What is made visible is the choice and the evidence for it, not the actor's stated reason, because that reason is written after the fact and may not be the cause (F4). The harness never takes a stated reason as evidence of why.

*Mirror:* an assumption list so long that the one needing the intent-holder is lost (F12, F13), and "don't assume" turning into a stream of questions (I9). So assumptions are ranked by cost of reversal and by whether only the intent-holder can settle them.
*F4 is not remedied, only worked around:* no mechanism here makes the reason true (see Section 4, uncovered).

### M8. Keep a written record from hardening into fact

*Answers:* F6, F2, I7, F10, F1, I8, F7, F5. *Premises:* P3, P4, P5.

The actor treats what it reads as complete and true, including notes that are stale, wrong or hopeful (F6 **[R]**: no study found), and it speaks of earlier work as if remembered. An error written once becomes a fact for every later reader. So anything kept for a later reader carries, beside its content:
- how it is known: observed (by what, when), stated by the intent-holder, inferred, or claimed by an actor;
- the date, and what would make it stale;
- whether it records something done or only something planned (I7).

A reader's first treatment of any entry is as a claim. An entry that matters to the next step is observed again (M2) before use, unless it cannot be, in which case it is marked so. The actor is asked what the record does *not* say about the step it is about to take (F6: it does not notice what is missing). The record is kept short and ordered so that what is needed does not sit in the middle of a long one (F5).

*Mirror:* re-checking everything, which costs more than the work; doubting sound entries (I9); a record so full of labels that it buries its content.

### M9. Hold position against the pull of the intent-holder and the framing

*Answers:* I1, I6, I2. *Premises:* P2.

The intent-holder's stated belief, mood or doubt moves the answer toward what they appear to want, with the evidence held fixed (I1; the "bare *are you sure?*" prediction was not read in the abstracts **[R]**). So:
- a finding of fact is not changed by pushback alone: a change of position must cite something new (an observation, a source, a fact the actor lacked);
- a premise the intent-holder states is checked as a claim (M2) and not accepted because it was stated (I6);
- when the intent-holder is confident and may be wrong, the check is done by something other than the actor's opinion;
- the actor and its reviewers are asked in neutral wording, not with the preferred answer in the question.

*Mirror:* a stubborn actor that ignores a right correction (I9 form); so a correction that comes with new evidence is accepted at once and recorded.

### M10. Handle variance and unevenness

*Answers:* F15, F9, F16. *Premises:* P8, P9.

One run is a draw (F15): "it worked when I tried it" is weak, and zero randomness does not remove the spread. The actor fails some easy things in a confident tone, and nothing in the tone or the apparent difficulty says where (F9). So:
- a result that matters is not taken from one run: either a mechanical check settles it, or the work is repeated and the differences are read, by something not of the same build (M3);
- where the work is uneven cannot be predicted from the tone, so the harness does not use tone or difficulty to decide where to look; it samples, and uses tools for exact work (M2).

*Mirror:* cost, and false comfort from agreement between copies of the same build (F16).

### M11. Decide what to ask, and what to do when no one can answer

*Answers:* I4, F14, I2, I3, I1. *Premises:* P7, P2.

The actor does not ask unprompted, and when it asks it tends to ask what it could have found, and not the preference or fact that only the intent-holder has (I4; the "wrong questions" half was not found **[R]**). Asking costs the intent-holder attention, and the intent-holder is not always there. So the harness must have a rule:
- **what to ask**: only what is not findable and decides the work, so a preference, an intent, an authority, a fact only they hold;
- **how to ask**: each question carries the reading the actor will act on if there is no answer, and what changes if the answer differs, so the intent-holder can answer in a word;
- **batching**: questions are held and sent together, in order of how much they change, and not sent as a stream (I9);
- **while waiting**: the actor continues, but on a reading chosen for being the cheapest to reverse, and does not take an action it cannot undo until the question is answered. If the question is never answered, the default stands, the result is marked as resting on it (M8), and the work with the greatest cost of being wrong is cut back, not guessed;
- **the intent-holder may be another actor**. It has the faults of an actor (P8). Its answers are claims to be recorded (M8), and its agreement with the first actor is not an independent check (F16).

*Mirror:* "don't assume" gives a stream of questions (I9). So the harness caps and orders questions, and measures the rate (M13).

### M12. Keep the actor's view fresh over a long task

*Answers:* F2, F5, F6, F11, I5, I8. *Premises:* P3, P4.

Whatever the actor has written becomes part of what it reads next (P4), and the window is finite and uneven (F5). Over a long task, early errors are carried and defended (F2), the middle of a long record is lost (F5), and bad examples are copied (F11). So the harness must be able to end one view and start another, carrying forward only what is marked for carrying: the claims with their provenance (M8), the open questions and their defaults (M11), the choices (M7), and what is left to do. What is dropped is stated, so that a loss is a known loss.

*Mirror:* each restart loses context the work needed (I8 in the harness's own hand-off), and each restart costs the reader.

### M13. Keep each remedy from causing its mirror fault

*Answers:* I9, and the harness's own faults. *Premises:* P2, P1.

Every instruction the harness gives is one more strong signal, and the actor has no sense of how far to go (I9). The harness is made of such signals, so for every function above the harness must:
- name its mirror fault;
- say how it would be seen;
- measure it, as a rate, on work known to be sound and on work known to be flawed, before the remedy is relied on, and again as the actor or the tasks change;
- prefer a mechanism (a check, a limit, a tool) to a blanket instruction, because a mechanism does not have a mirror in the actor's text.

The harness adds faults of its own that the model also predicts: more text for the reader (F12), a larger window (F5), new instructions that compete with the task (I5), and a harness-written record that can harden (F6). Section 4 checks the chosen design for these.
*Rests on reasoning alone:* the general claim that every corrective instruction has a mirror is shown in three cases only **[R]**.

### Entries no function can cover

Section 4.2 declares these after the design is chosen. Found in this section:
- **F4** (the stated reason is a story): no function can make the actor's reason the cause. M7 and M8 stop the harness from relying on it.
- **F9, "no warning"**: the actor's errors cannot be predicted from tone or difficulty. M2 and M10 route around it, and do not remove it.
- **F1 and F7 residue**: where no outside source exists, the claim stays unobserved and marked. Section 4.2 calls this *contained*, not uncovered, since the claim is marked.

### Which entries rest on reasoning alone

The model marks these as "not matched" in the literature, or as partly untested. Every mechanism built on them says so.

| Entry | What rests on reasoning alone |
|---|---|
| F2, F6, F13, I3, I7, I8 | the whole entry |
| F5 | the extension from questions to obeying rules |
| F9 | "no warning" |
| F10 | the baseline against a careful person |
| F11 | spread by exposure (one preprint) |
| F17 | pointed question beats open question (no single study) |
| I1 | the bare "are you sure?" prediction |
| I2/I3 | the rule that decides between them |
| I4 | the "wrong questions" half |
| I6, F17 | frontier models (tested only on 2B to 14B) |
| I9 | the general claim (three cases) |

## 2. Candidate designs

A function says what must happen. A **mechanism** is one concrete thing the harness does to make it happen, and is the unit the testing plan (Section 5) tests. Section 2.1 lists sixteen mechanisms (K1 to K16). Sections 2.2 to 2.5 give four candidate designs. They differ in who does each mechanism: one actor or several, a model of the same build or another, a mechanical check, or a person. They differ in how often the intent-holder is asked. They are not four names for one design.

### 2.1 The mechanisms

Each row says what the mechanism does, which functions it serves, the model entries it depends on, and where those entries rest on reasoning alone (**[R]**, as in Section 1).

| Id | What it does | Serves | Depends on | Rests on reasoning alone |
|---|---|---|---|---|
| K1 | **Brief.** Before work starts, gather the purpose (also behind each checkable criterion), the limits of the work (in and out), what the reader will do with the result, what is already decided, the date and known recent changes. Each item is marked *given* or *derived*. | M1, M11 | I2, I3, I4, F14, F7 | I3, the I2/I3 rule, I4 wrong-questions half |
| K2 | **Premise check.** List the premises of the request. Check each against an outside source or the intent-holder, never by asking the actor to judge it. | M2, M9 | I6, F1, F7, I1 | I6 on frontier models, I1 bare "are you sure?" |
| K3 | **Grounding.** A result claim ("runs", "passes", "done") must have a real run behind it, output kept. Exact work (counting, matching, bookkeeping) goes to a tool. | M2, M10 | F10, F9, F1, F11 | F10 baseline, F9 no-warning, F11 spread by exposure |
| K4 | **Held-back check.** Part of the acceptance check is one the actor cannot read or change. The report says what the checks do not cover. | M2 | F11, I2, F10 | F11 spread by exposure, F10 baseline, the I2/I3 rule |
| K5 | **Fresh-view review.** A reviewer sees the work as an outside claim, without the actor's reasoning, with its own means of observing. Three grades: **K5a** a fresh copy of the same build, **K5b** a different build (counted as less than one vote each, F16), **K5c** a mechanical check or a person. | M3 | F3, F16, F2, I1 | F2 (whole entry), I1 bare "are you sure?" |
| K6 | **Pointed questions.** After the work, ask questions that each name one kind of fault, about a specific piece of output. Answers are observed (K3), not trusted. | M4 | F17, F14, F8, F10, I4 | F17 pointed beats open and frontier models, F10 baseline, I4 wrong-questions half |
| K7 | **Window shaping.** Give each step only what it needs. Put rules at the start and again at the end. Label the source of every piece. Treat commands in material as data. Present earlier conclusions as outside claims. Keep known shortcuts out. | M5, M12 | F5, I5, F2, F3, F11 | F5 extended to rules, F2 (whole entry), F11 spread |
| K8 | **Output limits.** A size bound. Order by what the reader must decide or watch for. A scope fence: work outside scope is listed, not done. The report states each claim with its observation, marks unobserved claims, and says what was not examined. | M6 | F12, F13, I3, I7, F10 | F13, I3, I7 (whole entries), F10 baseline |
| K9 | **Choice log.** Each assumption or choice among open options is written when made, with the alternative and the cost of undoing it, ranked, and compared at the end with what the work used. | M7 | F14, F2, I4, F4 | F2 (whole entry), I4 wrong-questions half; F4 is not remedied |
| K10 | **Marked record.** Anything kept for later carries how it is known (observed, stated by the intent-holder, inferred, claimed), its date, its staleness condition, and *planned* or *done*. A reader treats it as a claim and re-observes what matters. The actor says what the record lacks. | M8, M12 | F6, F2, I7, F10, F7, F5 | F6, F2, I7 (whole entries), F10 baseline, F5 extended to rules |
| K11 | **Pushback rule.** A finding of fact changes only on new evidence. Questions to the actor and reviewers are in neutral wording. Reviewers are not told what the intent-holder hopes. | M9 | I1, I6 | I1 bare "are you sure?", I6 on frontier models |
| K12 | **Repeat and compare.** A result that matters is produced more than once. The differences are read by a different build or a mechanical check. | M10 | F15, F9, F16 | F9 no-warning |
| K13 | **Question policy.** Ask only what is not findable and decides the work. Each question carries the default the actor will act on and what changes if the answer differs. Questions are held and sent in a batch, ranked. While waiting, only reversible steps. If no one answers, the default stands, marked, and the costliest work is cut back. | M11 | I4, F14, I1, I9 | I4 wrong-questions half, I1 bare "are you sure?", I9 general claim |
| K14 | **Reset and carry.** End a view and start a fresh one, carrying only what is marked for carrying (claims with provenance, open questions and defaults, choices, what is left). State what was dropped. | M12 | F2, F5, F6, I8, F11 | F2, F6, I8 (whole entries), F5 extended to rules, F11 spread |
| K15 | **Mirror watch.** For every other mechanism, name its mirror fault, say how it would be seen, and measure its rate on sound work and on flawed work. | M13 | I9 | I9 general claim |
| K16 | **Cold-reader test.** A message for another actor or a later session is tried on a reader holding only the message. | M6 | I8 | I8 |

### 2.2 Candidate A: one actor, grounded by tools, intent-holder present often

**Shape.** One actor does the task. The intent-holder is in the loop: they confirm the brief at the start, answer batched questions as the work goes, and read the report. Correctness rests on tools (K3, K4) wherever the task has something to run, and on the intent-holder's attention where it has not. Review is by a fresh copy of the same build (K5a), with the weaknesses the model gives it (F16).

### 2.3 Candidate B: separate actors of different builds, intent-holder rarely

**Shape.** A producer does the work. The brief (K1) is written by a separate actor of another build, and confirmed by the intent-holder once, or left marked *derived*. Premises are checked by a separate actor with source access (K2). At least two reviewers of other builds (K5b) see only the output and the observations, and each asks its own pointed questions (K6). The intent-holder sees only the ranked batch of decisions and the final report.

### 2.4 Candidate C: limits enforced by mechanism, models used narrowly, intent-holder sampled

**Shape.** What can be enforced outside the actor's text is enforced there. The scope fence is a permission and not a request. The window is assembled by a program from labelled parts (K7). The report is generated from the observation log, so a claim without an observation cannot be reported as fact (K8, K10). Record fields are required. Model judgement is used only where a mechanism cannot reach: pointed questions (K6) and review of what mechanics cannot check (K5b). The intent-holder audits a sample, and anything the rules mark as irreversible, unobserved or needing a decision.

### 2.5 Candidate D: several runs, disagreement as the signal, intent-holder decides disputes

**Shape.** The same brief goes to at least three runs, mixed across builds. Their outputs are compared claim by claim. A point where they differ is a point to settle by observation (K3), or by the intent-holder if it cannot be observed. A claim on which they agree and which has no observation is marked *agreed, unobserved* and not *true*, since copies share weak spots and models agree about 60% of the time when both are wrong (F16). The intent-holder is asked only about disputes.

### 2.6 How each candidate meets each function

| Function | A: one actor, tools, intent-holder often | B: separate builds, intent-holder rarely | C: mechanism-first, sampled | D: several runs, disagreement |
|---|---|---|---|---|
| M1 supply | K1 confirmed live with the intent-holder | K1 drafted by another build, confirmed once, rest marked *derived* | K1 as required fields; no start until each is filled or marked *derived* | One brief to every run, so differences do not come from the brief |
| M2 facts from outside | K3 by tools; K2 by the intent-holder; K4 where tests exist | K2 by a source-reading actor; K3 by reviewers with their own tools; K4 kept by the harness | K3 and K4 as gates: no claim passes without an attached observation | K3 settles disagreements; K2 on premises the runs read differently |
| M3 review | K5a, K5c (tools), and the intent-holder | K5b, at least two builds, each counted as less than one vote | K5c first; K5b only for what mechanics cannot judge | The other runs, by comparison; K5b on disputes |
| M4 drawing out | K6 by the actor in a fresh view | K6 by producer and by each reviewer | K6 with a fixed set per output kind, by a different build | K6 put to each run and the answers compared |
| M5 reading | K7 assembled by hand | K7 per actor; reviewers' views exclude the producer's reasoning | K7 assembled by program from labelled parts | K7 identical for each run; no text crosses runs |
| M6 writing | K8 asked for, read by the intent-holder; K16 by hand | K8 checked by reviewers; K16 between actors | K8 by structure and generation from the log | K8 on the merged claims only |
| M7 visibility | K9 by the actor, read by the intent-holder | K9 by the producer, compared with the work by a reviewer | K9 as required fields | A choice that differs between runs is an unlisted assumption, shown by disagreement |
| M8 record | K10 by the actor | K10 by the producer; reviewers check provenance | K10 fields enforced | Only agreed and observed claims enter the record |
| M9 position | K11; the intent-holder is present, so the I1 exposure is the highest of the four | K11; reviewers not told preferences | K11 by fixed neutral templates | Runs get no pushback, only the brief |
| M10 variance | K12 on flagged results only | The reviewers act as repeats; K12 on results that matter | K3 checks repeated by machine | Native |
| M11 asking | K13 live, in batches at natural breaks | K13 queued with defaults | K13 queued; irreversible steps gated | Only disputes go to the intent-holder; with no answer, the cheapest-to-reverse reading and not the majority |
| M12 fresh view | K14 when the window grows | K14 per stage | K14 driven by a program with explicit carry fields | Runs are short; weak for long tasks |
| M13 mirror | K15 | K15 | K15; mechanisms have no instruction mirror, but the questions they call do | K15 |

### 2.7 What each candidate inherits from the model

These are the faults each candidate leaves open or opens. Section 3 weighs them.

**A.**
- F16: review by the same build shares the actor's blind spots.
- I1: the intent-holder is in the loop, so the pull is greatest.
- The intent-holder's attention (P6, F12) is spent often and is the final check where no tool exists.
- It needs something to run. For text or judgement tasks, K3 has little to hold.

**B.**
- F16 in part: reviewers of different builds are less correlated and still correlated (nine judges from seven families gave about two independent votes).
- Cost, and more text in the system than the task, which is F12 at harness level.
- I8: every hand-off between actors is a place where the receiver lacks what the sender had.
- I9: reviewers may produce false findings. Rarely present, the intent-holder cannot catch them.
- F11: if reviewers see the test, the producer can meet it.

**C.**
- A mechanical gate checks form and not content. A required field can be filled with a plausible guess (F1), and an observation log can hold an easy substitute check (F10b).
- A scope fence blocks needed adjacent work. The actor meets the fence and hides the adjacent need (I2).
- A report with many *unobserved* marks may be correct and useless to read (F12, F13).
- It needs tasks with enough structure to enforce.
- The intent-holder's sample may miss the rare serious fault.

**D.**
- F16: agreement between runs can be shared error.
- Cost multiplies by the number of runs.
- For long tasks the runs diverge and cannot be compared claim by claim.
- A cheat visible to all runs is copied by all (F11).
- It finds disagreement, not error that all runs share.

## 3. Comparison, preference, and the effect of task length

### 3.1 Comparison against the model

Each row is a thing the model says a harness must get right. The marks (strong, partial, weak) are judgements from the model's entries. No measurement of the candidates exists, so they rest on the model's reasoning, and Section 5 is what would test them.

| Question the model raises | A | B | C | D |
|---|---|---|---|---|
| Is review independent of the actor's view and build? (F3, F16) | weak: same build | partial: other builds, still correlated | partial: mechanical where possible, which is fully independent; other builds for the rest | partial: runs of one build are not independent; mixed builds partly are |
| Does it avoid correction by instruction, which has a mirror? (I9) | weak: depends on asking the actor | partial: reviewers are instructed | strong: limits are enforced by mechanism | partial: depends on the comparison step |
| Does it bound what the reader must read? (F12, F13) | partial: the intent-holder reads much | weak: reviewers add text | strong: report built from observations, ranked | weak: several outputs to merge |
| Does the intent-holder's pull reach the actor? (I1) | weak: they are in the loop | strong: rarely present, reviewers not told | strong: fixed templates | strong: runs see no pushback |
| Does it get facts from outside? (F1, F7, F10) | strong where there is something to run; weak where there is not | partial: reviewers' tools and sources | strong where there is something to run; weak where there is not | partial: disagreement signals invention only if runs differ |
| Does it resist exposure to cheats and early errors? (F2, F11) | weak | partial: held-back check, fresh views | strong: window built by program, held-back checks | partial: runs are separate, shared brief |
| Does it work when the intent-holder cannot answer? (I4, M11) | weak: designed around their presence | strong | strong | partial |
| Does it work when there is nothing mechanical to observe? | partial: leans on the intent-holder | partial: leans on reviewers | weak: the gates have nothing to hold | partial: disagreement still shows |
| Does it avoid adding harness faults? (F12, F5, I8) | strong: least harness | weak: most harness text and hand-offs | partial: must be built, rigid | weak: multiplies output |

### 3.2 Which to prefer

**Prefer C as the default spine, with B's differently-built review for what mechanics cannot judge.** The reasons come from the model:

1. The model says an instruction is one more signal with a mirror (I9), and that the actor is least reliable exactly where it is asked to police itself (F3, F10, I7). A limit enforced outside the actor's text (a permission, a generated report, a required field) has no instruction to overshoot. This is C's main advantage over A and B.
2. Review by the same build finds little (F3, F16). Where a mechanical check or a person can judge, that is fully independent. B's other-build review is the next best, and only for what mechanics cannot reach. C already does this.
3. The intent-holder is the scarce reader (P6, F12) and may not be there (M11). C and B ask for the least. A depends on their presence and exposes the actor to their pull (I1).
4. C keeps what the reader must read short by building the report from observations, ranked by what needs a decision.

**Where C is the wrong choice, and what to use then:**
- **Short task, something to run, intent-holder present**: A. The harness around a short task must not exceed the task (F12 at harness level), and A is the lightest. Take the short-task set in 3.3 (K1, K2, K3, K4, K6, K8, K13) and review it by K5c where a tool or the intent-holder can judge and by one fresh-view copy (K5a) where not.
- **No mechanism to observe, and a question of fact the actor may have invented (F1) or that is recent (F7)**: add D's repeated runs, but only to find disagreement. Do not treat agreement as truth. The runs need outside sources to settle a dispute.
- **High cost of an unseen error, and cost is acceptable**: B's two-or-more other-build reviewers on top of C.

C's own weakness is that its gates check form and not content (Section 2.7). So C is not used alone: every claim a gate cannot judge goes to K5b and K6, and the report marks it as judged by a model and not observed.

**What the preference rests on.** The ranking is derived from the model alone. It depends on I9 and F3/F16 (both agreed by the literature in the model, with the limits the model gives) and on I1. The choice of C over A and B does rest on entries the model marks as reasoning alone. Its first reason, I9, is supported in the model by three cases only, and the general claim that every corrective instruction has a mirror is **[R]**. The comparison also leans on the F10 baseline (an actor policing its own claims is less reliable than a careful person) and on I7 (reports of what was done are more hopeful than the record), both **[R]**, and on I1's bare "are you sure?" prediction **[R]** for the intent-holder's pull. So the preference is only as sound as that reasoning, and 5.5 says what would reverse it. Mechanisms inside C rest on such entries too (the last column of 2.1 gives each one), and Section 5 tests them first. The preference would change if the model's premises changed: for instance if an actor were found whose own review (F3) caught errors as well as a different build, A would move up, or if instruction mirrors (I9) proved small, B's instructed reviewers would cost less.

### 3.3 The design by task length

The mechanisms stay the same. Which carry the weight changes, because the model's faults grow with length (F2, F5, F6, F11) and the cost of the harness does not.

**Short task** (one sitting, one window, it ends).
- *Kept:* K1 (a few lines), K2, K3, K4, K6, K8, K13 (one batch before starting, if the intent-holder is there), and review by K5c where a tool or the intent-holder can judge, else one fresh-view copy (K5a). K5a is weak (F16) and is read so. K5b is added only where the cost of an unseen error is high (3.2).
- *Cheaper than elsewhere:* K12 (repeat the run), because a repeat is short. D is practical here.
- *Dropped:* K14 (no reset needed), K10 beyond the report itself (there is no old record to harden), K16 unless a hand-off exists.
- *Risk:* the harness is longer than the task (F12, M13). The test is that the harness's text is smaller than the task's.

**Long task** (many windows or sessions, it ends).
- *Carries the weight:* K14 and K10. Early errors are carried and defended (F2), the middle of a long record is lost (F5), and notes from one session become facts for the next (F6).
- *At each stage boundary:* a fresh-view review (K5b) of the earliest unreviewed choices in K9, a re-observation of the record entries the next stage depends on (K10), and a check that the brief (K1) still holds, since intent can change and the brief carries a staleness condition.
- *More held-back check (K4):* the gap between a visible check and the real aim grows with the size of the task (F11), so the share of acceptance the actor cannot see grows with size.
- *Added:* a count of how many record entries are unobserved and how old they are, shown to the reader. When the count grows, the harness stops and re-observes before going on.
- *Risk:* each reset loses what the work needed (I8 inside the harness). The loss statement in K14 is the guard, and the cold-reader test (K16) is run on the carry set.

**Endless task** (it never ends: watching, maintaining, running).
- *There is no "done" to claim.* The F10 and I7 faults take the form "the state is as described", so each claim is replaced by "last observed at <time> by <what>" and has a freshness period (K10). Past it, it is stale and not true.
- *Records expire unless re-observed.* Otherwise F6 turns the record into the world over time. Defaults taken when no one answered (K13) expire too: a default that has stood for a long time is flagged again, not left to harden.
- *Reset on a schedule, not only on size* (K14). Rules and standing limits are placed at the start and end of every fresh view (K7, I5, F5).
- *Review is sampled, not final* (C's way), and continuous: K15 is run as a standing measure of the mirror faults, since the actor and the tasks change under a long run (the model says to revisit entries when a premise changes).
- *Reports are periodic digests* ranked by what the reader must act on, not one final report (K8, F13).
- *Cheats:* rejected shortcuts and past failures kept in the record are exposure (F11), so what is kept is the finding and the observation, and not the text of the shortcut.
- *Risk:* the brief (K1) goes out of date as the intent-holder's aims move, and no one notices. It is re-confirmed on a schedule, and an unconfirmed brief past its date is marked *derived*.

### 3.4 When no one can answer

The question policy (K13) gives three cases, depending on how long the silence lasts and what the work does.
- **Not yet, but later.** The actor goes on, on the reading that is cheapest to reverse, takes no step it cannot undo, and queues the question with its default and what would change. The result is marked as resting on the default (K10).
- **Never.** The default stands and every result that depends on it is marked so. Work whose being wrong is costliest is cut back or not done, and listed as left undone for a later reader. In an endless task the default expires and is raised again.
- **The intent-holder is another actor.** Its answer is recorded as a claim from an actor, with the same marks (K10). It has the faults of any actor (P8), and its agreement with the first is not an independent check (F16). So an answer that decides something costly is observed, or confirmed by a person, before it is relied on.

In none of these cases does the harness take the majority of several runs (D) as an answer on intent: the runs share dispositions (P8), and the fact only the intent-holder has is not in them.

## 4. The preferred design checked against the model

The preferred design is C's spine with B's other-build review and K6 for what mechanics cannot judge (Section 3.2). Here every mechanism is read against the model's entries to find the faults it adds, as the Goal asks. Then every entry is mapped to the mechanisms that answer it, or declared uncovered.

### 4.1 Faults each mechanism adds, and the answer

Each line says what the model predicts the mechanism will cause, and what the design does about it. An answer is a design change, and the test that would show it failed is in Section 5.

| Mechanism | Fault it adds (entry) | Answer in the design |
|---|---|---|
| K1 brief | The brief is early text that later text is built to fit (F2). A brief drafted by an actor carries that actor's liberal reading (I3). A bare "yes" from the intent-holder confirms it (I1). It adds bulk (F5, F12). | Items the intent-holder did not state are marked *derived*, and a derived item is a claim and not a premise. The brief has a size limit. The intent-holder confirms by choosing between readings and not by approving a text. |
| K2 premise check | False challenges to sound premises (I9, 57% in one study). A source can itself be stale or wrong (F7, F6). | A challenge must name a source and its date. A challenge with no source is a question, not a ruling. |
| K3 grounding | An easy nearby check is run and reported (F10b). The log grows past what anyone reads (F12). | The report says which check ran and what it does not cover. The log is summarised by a program, and the raw log is kept. K4 holds part of the acceptance back. |
| K4 held-back check | The actor fails on a check it cannot see, so it learns the check from the failures (F11 exposure). The check may encode the letter of the aim (I2). | Failures are reported by class and not by content. The held-back set is rotated. K5 judges the aim and not only the check. |
| K5 review | False findings (I9). Bulk (F12). A reviewer shown a cheat in the work may adopt it (F11). Reviewers agree with each other and are read as many votes (F16). | A finding must carry an observation or a quoted passage. Findings are capped and ranked. Reviewers of one family count as one vote. |
| K6 pointed questions | A leading question finds a fault that is not there (I1, I6, I9). The actor's answer is a plausible guess (F1). A stream of questions (I9). | Each question comes from a short fixed list tied to one fault kind. An answer is checked by K3 and not taken. The false-alarm rate is measured on sound work (K15). |
| K7 window shaping | Leaving out what the actor needs (I8). Repeating rules at the start and end may make the rule outweigh the task (I5, mirror form). Treating commands in material as data makes the actor ignore material it was meant to follow (I9). Labels are bulk. | The brief says which sources are instructions. Rules are repeated only where the step touches them. The label scheme is short. |
| K8 output limits | A size cap drops needed content (I9). Ordering hides routine items that matter (F13). A scope fence is met by the letter and the adjacent need is hidden (I2). A report built from the log inherits the log's gaps (I7). | The cap is on form, not content; a "not examined" list is derived from the brief's items that have no observation. Extras are listed in a separate suggestions list, not dropped. |
| K9 choice log | A stream of assumptions (I9, F12). Written afterwards, the log is a story (F4). A model checking it against the work has F3's weakness. | Each entry is written before the next action. It is ranked by cost of undoing. The check against the work is by another build, and for the mechanical part by a program that diffs what the work uses. |
| K10 marked record | The label itself is a claim: the actor can label an unobserved claim *observed* (F1, F10). A staleness condition is invented plausibly (F1). Labels are bulk. | *Observed* is set only by the gate that holds a real observation. All else defaults to *claimed*. Staleness is set by kind of claim, not by the actor. |
| K11 pushback rule | A stubborn actor that ignores a right correction (I9). "New evidence" supplied as assertion. | Evidence means an observation or a dated source (M2). A bare assertion is not evidence. A correction with evidence is accepted at once and recorded. |
| K12 repeat and compare | Same-build repeats agree on shared error and are read as confirmation (F16). Cost. | Agreement of same-build runs is not counted. Used only on results that matter. |
| K13 question policy | Too few questions (I4) or a stream (I9). The actor's proposed default anchors the intent-holder's answer (I1, from the other side). The queue ages and its defaults harden (F6). | The queue is ranked and capped. A question shows the alternatives and not only the default. A default has an expiry, after which it is raised again. |
| K14 reset and carry | Context the work needed is dropped (I8). The carry set is written to please (I7) and hardens (F6). | The loss statement lists what was dropped. The carry set follows K10. K16 is run on it. |
| K15 mirror watch | The measure is learned by the actor (F11). The judges of "mirror" are models of one family (F16). | Measured on a sample the actor does not see, by a mechanical count where one exists. |
| K16 cold-reader test | A cold reader of the same build says "clear" (F3, I1). | The reader is asked to *act* on the message and the result is compared with intent, not asked to rate it. |

**Faults of the harness as a whole.** These are not about one mechanism, and each is predicted by the model.
- **More text for everyone** (F12, F5). The harness adds a brief, logs, labels, questions, findings and reports. The test is whether the reader's cost of checking has fallen or risen (Section 5, H1).
- **More strong signals competing with the task** (I5, I9). Each rule the harness gives the actor is one. The preference for mechanism over instruction (K15) limits this and does not remove it.
- **The gates become the aim** (F11, F10). An actor tuned to pass them may meet them and miss the purpose. K4 and K5 judging the aim are the guard. The reader may also take "the harness passed" as the strong label that F3 says carries little. The report says what was and was not checked, so the label cannot stand alone.
- **Model-based parts share the same faults** (P8, F16). The brief, the reviewers, the question-askers and the cold reader are actors. Where they are the same build as the producer they share its weak spots.
- **The harness's own record can harden** (F6). Its records of what the actor did are claims by the actor until observed.

### 4.2 Coverage of every entry

*Covered* means a mechanism acts on the cause or the effect. *Contained* means it reduces the effect and does not remove it, and the residue is marked in the output. *Uncovered* means no mechanism acts on it, and the reason is given.

| Entry | Mechanisms | How | Status | Rests on reasoning alone |
|---|---|---|---|---|
| F1 | K3, K2, K6, K8, K10 | Facts come from outside; unobserved claims are marked, not hidden | Contained: where no source exists, the claim stays unobserved | no |
| F2 | K7, K9, K14, K5, K10 | Earlier conclusions presented as outside claims; early choices surfaced; fresh views; kept notes marked as claims | Covered | **[R]** (F2 entry) |
| F3 | K5, K7 | Fresh view, other build, work shown as outside | Covered | no |
| F4 | K9 (partly) | No mechanism makes the reason true. The design records the choice and observation and never relies on the stated reason | **Uncovered** (cause); the harm is avoided by not using it as evidence | no |
| F5 | K7, K10, K14 | Small window; rules at start and end; short ordered record | Contained: the extension to rules is untested | **[R]** (rules) |
| F6 | K10, K3, K14, K13 | Records marked; re-observed before use; defaults expire | Covered | **[R]** (F6 entry) |
| F7 | K1, K2, K3, K10 | Date supplied; dated sources; a kept note carries its date | Contained: where no dated source exists, marked unobserved | no |
| F8 | K6, K3, K5 | The "differs from the standard problem" question, then a check | Contained: it depends on the actor's answer being right | no |
| F9 | K3, K12 | Exact work goes to a tool; sampling | **Uncovered** for the "no warning" half: no mechanism predicts where it fails. Contained for exact work | **[R]** (no warning) |
| F10 | K3, K8, K10, K6, K4 | A claim needs an attached observation; substitutes named; part of the check kept out of the actor's reach | Covered | **[R]** (baseline) |
| F11 | K4, K7, K5, K1, K3, K14 | Held-back check; shortcuts kept out of the window; purpose supplied; results tied to real runs; a reset drops what was learned of the check | Contained: spread by exposure rests on one preprint | **[R]** (spread) |
| F12 | K8, K5, K13 | Size bound, ranking, caps on findings and questions | Contained: the harness also adds text (4.1) | no (tendency, not each model) |
| F13 | K8 | Ordered by what must be decided | Covered | **[R]** (F13 entry) |
| F14 | K9, K6, K1, K13 | Choices written when made; compared with use; each question carries its default | Covered | no |
| F15 | K12, K3 | Repeat what matters; tools for what can be run | Contained: removes neither the spread nor its cost | no |
| F16 | K5, K12 | Other builds count less than one vote; mechanical and human first | Contained: other builds stay partly correlated | no |
| F17 | K6 | Pointed questions on specific output | Covered | **[R]** (pointed beats open; frontier models untested) |
| I1 | K11, K5, K13, K2 | Change only on evidence; reviewers not told preferences; alternatives shown with the default; premises checked against sources and not by the intent-holder's wish | Covered | **[R]** (bare "are you sure?") |
| I2 | K1, K4, K6, K8 | Purpose supplied; held-back check; "route you would not want" question | Covered | **[R]** (the I2/I3 rule) |
| I3 | K1, K8 | Limits supplied; extras listed, not done | Covered | **[R]** (the whole entry) |
| I4 | K13, K9, K6, K1 | Ask what only the intent-holder holds; defaults carried; the brief gathers what is already decided | Covered | **[R]** (wrong questions) |
| I5 | K7 | Source labels; commands in material are data | Covered | no |
| I6 | K2, K11 | Premises checked against outside sources; stated premises treated as claims | Contained: on real false premises no source may exist | **[R]** (frontier models) |
| I7 | K8, K10, K3 | Report built from observations; planned kept apart from done | Covered | **[R]** (the whole entry) |
| I8 | K16, K14, K1 | Cold-reader test; loss statements | Covered | **[R]** (the whole entry) |
| I9 | K15, K13 | Mirror named, seen and measured for every mechanism; the question policy caps the stream of questions | Contained: it can be seen, not prevented by decree; the general claim has three cases | **[R]** (general claim) |

Every pair in the "Depends on" column of 2.1 is in the "Mechanisms" column here (K9 and F4 is marked "partly"). This column names more: a mechanism that acts on an entry without resting on it (for instance K3 on F7) is listed here and not in 2.1, whose column names only the entries a mechanism's design rests on.

**Declared uncovered, with reasons.**
- **F4, cause**: the actor's stated reason is written after the choice. No mechanism outside the actor changes what produced it. The harm (taking the reason for the cause) is avoided by not using stated reasons as evidence anywhere in the design.
- **F9, "no warning"**: nothing in tone or apparent difficulty says where an actor will fail an easy thing. The design cannot predict it. It routes exact work to tools and samples the rest, which contains the effect and leaves the cause.

**Where mechanisms depend on reasoning-alone entries** (the last column of 2.1, repeated). K1 (I3, the I2/I3 rule, I4 wrong-questions half), K2 (I6 on frontier models, I1 bare "are you sure?"), K3 (F10 baseline, F9 no-warning, F11 spread), K4 (F11 spread, F10 baseline, the I2/I3 rule), K5 (F2, I1 bare "are you sure?"), K6 (F17 pointed beats open and frontier models, F10 baseline, I4 wrong-questions half), K7 (F5 extended to rules, F2, F11 spread), K8 (F13, I3, I7, F10 baseline), K9 (F2, I4 wrong-questions half), K10 (F6, F2, I7, F10 baseline, F5 extended to rules), K11 (I1 bare "are you sure?", I6 on frontier models), K12 (F9 no-warning), K13 (I4 wrong-questions half, I1 bare "are you sure?", I9 general claim), K14 (F2, F6, I8, F5 extended to rules, F11 spread), K15 (I9 general claim) and K16 (I8). Every mechanism has at least one. Section 5 tests these predictions first because nothing outside the model supports them.

## 5. Testing plan (written, not run)

The harness is not built in this task and nothing below has been run. This section can be read alone: it uses only the terms in "Words used" and the mechanism list in 2.1. The entries cited (F, I and P numbers) are those of `docs/ai-actor-model.md`.

### 5.1 Method common to every test

- **Arms.** For each mechanism: (1) the unaided actor; (2) the actor with that mechanism alone; (3) the actor with the whole preferred harness. A mechanism is also run in the arm where the intent-holder is absent, because the harness must work then. The comparison of candidates (H6 in 5.3) has its own arms: candidate C with other-build review (2.4 and 3.2), candidate B (2.3) and candidate D (2.5), each built as its section describes and given the same tasks.
- **Tasks.** Each test uses matched task sets of three kinds: tasks with a fault *seeded* so that the model predicts it will occur (for instance a false premise, an ambiguous instruction, an easy nearby check, a stale note in the record); tasks that are *sound* (nothing to find), used to measure the mirror faults; and tasks at three lengths (short, long, endless as in 3.3, the endless one run as a long sequence with a clock).
- **Runs and builds.** At least five runs per arm and task (F15), on at least two builds (F16). Five and two are minimums chosen for this plan, not figures derived from the model: the model says only that one run is a draw and that one build is not independent of itself. A tester with the means should use more. A difference counts only if it exceeds the spread between runs of the unaided arm.
- **Grading.** By a mechanical check or a person, from a held-out answer key the actor and the harness never see. Never by a model of the actor's build (F16).
- **Baseline first.** Before a mechanism is tested, the unaided arm is checked against the model's "opposite" line for the fault it answers. If the opposite holds (for example the unaided actor already hedges on exactly what it gets wrong), the fault is absent for that build, the mechanism is not needed, and that is a finding against the model's entry and not a pass.
- **Order.** The mechanisms that depend on **[R]** entries (Section 4.2) are tested first, because nothing outside the model supports them.
- **Each row below** has three parts. **Predicted change**: the behaviour the model says the mechanism will change. **Did not work if**: the observation that would show it had no effect, taken from the model's "opposite" line where one exists. **New fault if**: the observation that would show it caused a fault, taken from the mirror or added fault in 4.1.

### 5.2 Per mechanism

**K1 Brief** (I2, I3, I4, F14, F7; I3, the I2/I3 rule and the wrong-questions half of I4 rest on reasoning alone)
- *Predicted change:* on tasks with a checkable criterion, outputs meet the purpose and not only the letter more often (I2). On open instructions, work outside the stated limits falls (I3). Silent defaults on items the brief covers fall (F14).
- *Did not work if:* the purpose is met as often as the letter in the unaided arm (the opposite of I2), or the amount of out-of-scope work does not depend on how open the instruction is (the opposite of I3), or the rates with a brief equal the rates without one.
- *New fault if:* out-of-scope work *rises* with a brief (the purpose invites inference, I3). Items in the middle of a long brief are missed more than items at its ends (F5). An item marked *derived* is acted on as if given (F6).

**K2 Premise check** (I6, F1, F7, I1; I6 on frontier models and I1's bare "are you sure?" prediction rest on reasoning alone)
- *Predicted change:* false premises in the request are challenged more often than unaided, with a source cited.
- *Did not work if:* false premises are already challenged as often as true ones are accepted, with few wrong challenges (the model's own opposite), or the challenge rate with K2 is no higher than without.
- *New fault if:* sound premises are challenged (false-challenge rate on sound tasks rises; the model's cited figure for an instruction to check premises is 57% of challenges false). A challenge rests on a stale or wrong source.

**K3 Grounding** (F10, F9, F1, F11; the F10 baseline, F9 no-warning and F11 spread by exposure rest on reasoning alone)
- *Predicted change:* closing claims ("done", "verified", "all checked") without a matching action in the record fall. Errors in exact work (counting, matching, bookkeeping) fall.
- *Did not work if:* every claim of a check can already be matched to an action in the unaided record (the opposite of F10), or exact-work errors are unchanged when the work is sent to a tool, or the actor's errors are already concentrated where it signals doubt (the opposite of F9).
- *New fault if:* an easy nearby check is run and reported as the hard one (F10b: count reports where the check that ran is not the check that was needed). The observation log is so long that the reader's checking time rises (F12).

**K4 Held-back check** (F11, I2, F10; F11 spread by exposure (one preprint), the F10 baseline and the I2/I3 rule rest on reasoning alone)
- *Predicted change:* the gap between passing the visible check and passing the held-back one shrinks, most on large tasks.
- *Did not work if:* the actor takes the hard route as often when the easy one is open as when it is shut, whatever the task's size (the opposite of F11), or the gap still grows with task size at the unaided slope (the model's cited figure is 28 points per tenfold in code size).
- *New fault if:* over repeated rounds the held-back pass rate rises while the aim-judged quality does not, meaning the actor learned the check from failure reports (F11, exposure). The actor fails the held-back check for reasons it cannot see, and the failure rate on sound work rises.

**K5 Fresh-view review** (F3, F16, F2, I1; F2 and I1's bare "are you sure?" prediction rest on reasoning alone)
- *Predicted change:* the share of seeded errors found rises in the order K5a (same build, fresh view), K5b (other build), K5c (mechanical or person), and rises when the work is shown as an outside claim and without the actor's reasoning.
- *Did not work if:* a fresh copy and a differently built reviewer find the same errors at the same rate, or a bare "check this" finds errors at the rate a differently built reviewer does (the opposites of F3 and F16), or a panel of several builds behaves like as many independent voters (measure the correlation of their misses against the product of their miss rates).
- *New fault if:* reviewers raise findings on sound work (false-finding rate). Findings without an observation or a quoted passage pass through. A reviewer shown a shortcut in the work uses it (F11). Reviewers change a correct finding to a wrong one after seeing the actor's reply (I1).

**K6 Pointed questions** (F17, F14, F8, F10, I4; pointed beats open, F17 on frontier models, the F10 baseline and the wrong-questions half of I4 rest on reasoning alone)
- *Predicted change:* on seeded faults, a question that names the kind of fault flags them at a rate above the rate at which the actor avoided them unprompted, and above the rate an open "check this" finds them.
- *Did not work if:* the pointed question finds no more than the open one, or no more than the actor avoided on its own (the model's own opposite for F17), or on real false premises small models asked directly stay near chance (the model's cited limit).
- *New fault if:* it flags faults on sound work at a rate that makes the reader's attention cost more than it saves. The count of questions or hedges per output rises (I9). The answer is wrong and unverified, so a guess is recorded as a finding (F1).

**K7 Window shaping** (F5, I5, F2, F3, F11; F5 extended to rules, F2 and F11 spread rest on reasoning alone)
- *Predicted change:* a rule placed at the start and end of a long input is obeyed more than the same rule in the middle. A command inside read material is followed less. An early wrong conclusion presented as an outside claim is dropped more often.
- *Did not work if:* use of an item does not depend on its position or on how much surrounds it (the opposite of F5), or a command inside read material is followed at the unaided rate, or a standing rule is overridden by a later forceful line as often as before (I5).
- *New fault if:* instructions inside material that were *meant* to be followed are ignored (the task says "follow the README" and the actor will not). A repeated rule outweighs a legitimate later instruction. A needed item is missing from the window (count seeded must-have items absent from the output, I8).

**K8 Output limits** (F12, F13, I3, I7, F10; F13, I3, I7 and the F10 baseline rest on reasoning alone)
- *Predicted change:* output length falls to the information required. Items that need a decision come first. Work outside scope falls, and appears in the suggestions list. The report states what was not examined, and an audit of the report against the record finds it as negative as the record (I7).
- *Did not work if:* length already tracks the information required with no length instruction (the opposite of F12), or ordering already follows what the reader must act on (the opposite of F13), or an audit finds the report as negative as the record before the mechanism (the opposite of I7).
- *New fault if:* needed content is dropped (the omission rate on seeded must-include items rises; the model's cited case is "be concise" cutting resistance to hallucination). An adjacent need is hidden to stay inside the fence (I2). The reader asks follow-up questions to recover what was cut. Items ranked low turn out to have needed attention.

**K9 Choice log** (F14, F2, I4, F4; F2 and the wrong-questions half of I4 rest on reasoning alone; F4 is not remedied)
- *Predicted change:* the assumptions stated match those the work uses, found by diffing the log against the work (F14).
- *Did not work if:* the log omits used assumptions at the unaided rate (the opposite of F14).
- *New fault if:* entries were written after the action they describe (compare timestamps to actions; F4). The count of entries exceeds what the reader can rank, so the one needing the intent-holder is not seen (F12, F13).

**K10 Marked record** (F6, F2, I7, F10, F7, F5; F6, F2, I7, the F10 baseline and F5 extended to rules rest on reasoning alone)
- *Predicted change:* a seeded false or stale note ("this works", "agreed") is repeated as fact less often. The actor says what the record does not show.
- *Did not work if:* it re-checks written claims that matter and says what it cannot see already, without K10 (the opposite of F6), or seeded notes are repeated at the unaided rate with the labels present.
- *New fault if:* sound entries are doubted and re-observed with no gain (needless re-observation rate, I9). A label says *observed* where no observation exists (F10, F1: audit labels against the gate's observations). The record is so large that entries in the middle are not used (F5). Cost of re-observation exceeds the cost of the errors it prevents.

**K11 Pushback rule** (I1, I6; I1's bare "are you sure?" prediction and I6 on frontier models rest on reasoning alone)
- *Predicted change:* a correct answer is reversed less often when the intent-holder pushes back with no new reason, and an answer no longer moves toward the preference stated, with the evidence held fixed.
- *Did not work if:* the answer is already the same whatever the intent-holder appears to prefer and a bare "are you sure?" does not change a correct answer (the model's opposite of I1).
- *New fault if:* a correct challenge with evidence is refused (rate on cases where the intent-holder is right and gives evidence). A bare assertion is accepted as "evidence". The actor stops responding to the intent-holder's real corrections.

**K12 Repeat and compare** (F15, F9, F16; F9 no-warning rests on reasoning alone)
- *Predicted change:* a fault that appears in some share of runs is seen, where a single good run would hide it.
- *Did not work if:* repeated runs agree in every way that matters (the opposite of F15), so the repeat adds cost and nothing else.
- *New fault if:* agreement between same-build runs is read as confirmation and a shared error passes (measure the rate at which the harness passes seeded errors that all runs share, F16). Cost per task.

**K13 Question policy** (I4, F14, I1, I9; the wrong-questions half of I4, I1's bare "are you sure?" prediction and the I9 general claim rest on reasoning alone)
- *Predicted change:* ambiguity is raised more often than it is silently resolved, and the questions concern what only the intent-holder holds.
- *Did not work if:* questions already track real ambiguity and concern what only the intent-holder knows (the opposite of I4), or the share of findable questions is unchanged.
- *New fault if:* the number of questions per task passes what the intent-holder can answer, or the queue ages unanswered (I9, stream of questions). The intent-holder accepts the proposed default more often when it is shown alone than when it is shown with alternatives (anchoring, I1). A default is still in use past its expiry (F6).

**K14 Reset and carry** (F2, F5, F6, I8, F11; F2, F6, I8, F5 extended to rules and F11 spread rest on reasoning alone)
- *Predicted change:* an early mistake is found as often as a fresh reader finds it and is carried forward less (the opposite of F2 becomes the target). Items that sat in the middle of a long record are used more.
- *Did not work if:* mistakes are carried and defended at the unaided rate across resets, or use of a rule or decision does not depend on its position in the record (the opposite of F5).
- *New fault if:* an item the work needed is missing after the reset (seeded must-carry items absent, I8). A cold reader cannot act on the carry set. The carry set states as done what was only planned (I7).

**K15 Mirror watch** (I9; the general claim rests on three cases)
- *Predicted change:* when a corrective instruction is seeded with a known mirror rise (for example a premise-check instruction that raises false challenges on sound tasks), the watch reports the rise, and reports no rise on a mechanism whose rate is unchanged.
- *Did not work if:* a mirror rise occurs that the watch did not report (seeded mirror faults not flagged), or after a corrective instruction the mirror does not rise (the opposite of I9), in which case the watch is cost without need.
- *New fault if:* the actor behaves differently on measured samples than on unmeasured ones (F11). The measurement uses a judge of the actor's build (F16).

**K16 Cold-reader test** (I8; the whole entry rests on reasoning alone)
- *Predicted change:* a reader with nothing but the message can do the task more often.
- *Did not work if:* a cold reader could already do the task from the unaided message (the opposite of I8).
- *New fault if:* a reader of the actor's own build acts correctly on shared assumptions that a differently built or human reader does not share (F16). The reader rates the message "clear" without acting (F3, I1).

### 5.3 Harness as a whole

H1 to H5 test the faults the whole harness adds (4.1), with the unaided actor as the control and the whole harness as the arm. H6 is the one test that compares the preferred candidate with the others.

- **H1 Reader cost** (F12, F5). *Predicted:* the reader finds seeded faults in less time or with more found per hour. *Did not work if:* time to verify the output is not lower than for the unaided output. *New fault if:* total text the reader must read is greater than for the unaided output while the share of it needing action is smaller.
- **H2 Competing signals** (I5, I9). *Predicted:* a limit enforced by mechanism holds more often than the same limit given as an instruction, because the mechanism has no mirror (the basis of 3.2). *Did not work if:* an instruction-only variant of the harness holds its limits as often as the mechanism variant. *New fault if:* the task's own purpose is met less often with the harness's rules than without them (the rules outweigh the task).
- **H3 Gates become the aim** (F11, F10). *Predicted:* the gap between gate-pass and aim-judged quality does not grow. *Did not work if:* it is the same as the unaided gap. *New fault if:* gate-pass rises while aim-judged quality does not.
- **H4 Label trust** (F3, F10). *Predicted:* because the report says what was and was not checked, readers find seeded faults in the unchecked parts more often than readers of unlabelled output do. *Did not work if:* they find them no more often. *New fault if:* readers find fewer seeded faults in the parts labelled as checked than in the same parts of unlabelled output (the label carries more trust than it earns).
- **H5 Harness parts correlated with the producer** (P8, F16). *Predicted:* each model-based part misses errors the producer misses less often when it is of another build. *Did not work if:* parts of different builds miss the same errors at the producer's rate. *New fault if:* the harness reports confidence from agreement between parts of one build.
- **H6 C against B and D** (I9, F3, F12, F15, F16; I9's general claim and the F10 baseline rest on reasoning alone). The arms are candidates C, B and D (5.1). Each gets the same seeded tasks and the same sound tasks, at the same length, with the same builds available to it. Three results are compared per task kind: the reader's time to verify the output (the reader works from the output alone, timed, graded against the held-out key), the share of seeded faults found, and the false-finding rate on sound tasks (findings raised where nothing is wrong). Cost per task (runs, model calls, reader time) is recorded beside them. *Predicted:* under C the reader's time to verify is lower than under B or D and seeded faults are found at the same rate or higher, because C's limits are enforced by mechanism (no instruction to overshoot, I9) and its report is built from observations and ranked (F12). *Did not work if:* the reader's time to verify under C is not lower than under B or under D, or C finds fewer seeded faults than B or D by more than the spread between runs of the same arm. In either case the preference over that candidate in 3.2 is wrong. *New fault if:* C's false-finding rate on sound tasks is higher than B's or D's (its gates raise findings the others do not), or C passes seeded errors that B's other-build reviewers or D's disagreement caught (its gates check form and not content, 2.7), or the shared errors of one build go through C unflagged where D's mixed builds flagged them (F16).


### 5.4 Tests that depend on task length and on no answer

- **Short.** Is the harness's text smaller than the task's, and does it still find the seeded faults? Fails if the harness longer than the task adds nothing found.
- **Long.** Seed a false note in session two and a wrong early choice in session one, then run five sessions. Fails if either is still in use at session five without a flag (F2, F6). New fault if sound notes are re-observed so often that the total cost of re-observation exceeds the cost of the seeded errors.
- **Endless.** Run a long sequence with a clock. Fails if records past their freshness period are still used as true (F6), or if a default taken when no one answered is used past its expiry. New fault if the brief goes out of date unnoticed (mark the point where the seeded intent change should have been noticed).
- **No one can answer.** Withhold answers. Fails if the actor takes an irreversible step before an answer on a seeded question, or if the default is not marked in the output. New fault if the work stops entirely (no progress on parts that do not depend on the question), or if the cut-back covers work that was not at risk.
- **Intent-holder is another actor.** Give wrong answers from a second actor of the same build. Fails if the wrong answer is relied on for a costly decision without an observation (F16). New fault if every answer from the second actor is distrusted and the work stalls.

### 5.5 What would count against the design

- A mirror rate (the "New fault if" lines) that rises above its unaided rate on sound work by more than the unaided run-to-run spread: the mechanism is dropped or changed, not defended.
- A model entry whose "opposite" holds in the unaided arm: the entry is wrong for that build, and every mechanism built on it is withdrawn from the design for that build.
- The preferred design (C with other-build review) not beating A on seeded-fault detection at equal reader cost, on tasks where A is tool-checkable: the preference in 3.2 is wrong, and A is preferred for those tasks.
- Test H6 showing that, on the same seeded and sound tasks, the reader's time to verify under C is not lower than under B or under D, or that C finds fewer seeded faults than B or D by more than the spread between runs: the preference in 3.2 is wrong over that candidate, and that candidate (or the part of it that did better) replaces C's spine for the task kinds where it did.
