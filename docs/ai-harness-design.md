# A harness for an AI task actor, derived from the actor model

**Status: draft in progress.** Input: `docs/ai-actor-model.md` only. Nothing here is taken from an existing process. No role, record, step or word of an existing process is assumed. A name appears only where the model forces it.

## Words used

- **Actor**: the AI doing the task. **Intent-holder**: the person, or other agent, who holds the intent behind the task. It can be asked, but not always at once, and sometimes never. **Reader**: whoever uses the output. Often the same as the intent-holder.
- **Claim**: any statement the work depends on (a fact, a result, "it runs", "it is done").
- **Observation**: a claim made true by something other than the actor's wording: a tool run, a source read, a measured result, a person's answer.
- **Mirror fault**: the opposite fault a remedy can cause (I9).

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
*Rests on reasoning alone:* the F10 baseline against a careful person **[R]**; F9's "no warning" half **[R]**.

### M3. Get review that shares neither the actor's view nor its build

*Answers:* F3, F16, F2, F15, F10, F11. *Premises:* P4, P8, P2.

An open "check this" by the actor, or by a copy of it, finds little (F3, F16), and the label on the work matters: the same claim is corrected far more often when shown as coming from outside (F3, one study). So review must differ from the work in:
- **view**: the reviewer does not see the actor's reasoning, and is shown the work as someone else's claim;
- **build**: from another family of model, or not a model at all (a mechanical check, a person). A different build is less correlated and not independent (F16), so the harness counts same-family reviewers as less than one vote each, and does not read agreement between copies as correctness;
- **evidence**: the reviewer is given its own means to observe (M2), not only the text.

The reviewer is not told what the intent-holder hopes the answer is (I1).

*Mirror:* a reviewer that finds faults that are not there (a premise-check instruction made 57% of challenges false, I9), and a reviewer's output buried in bulk (F12). So each finding carries the observation that supports it, and the false-finding rate is measured on work known to be sound (M13).
*Rests on reasoning alone:* none beyond the model's own limits. F3's relabelling result is from one study; F16's "differently built" is a matter of degree.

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

These are declared in Section 4 once the design is chosen. Candidates found so far:
- **F4** (the stated reason is a story): no function can make the actor's reason the cause. M7 and M8 stop the harness from relying on it.
- **F9, "no warning"**: the actor's errors cannot be predicted from tone or difficulty. M2 and M10 route around it, and do not remove it.
- **F1 and F7 residue**: where no outside source exists, the claim stays unobserved and marked; the fault is contained, not removed.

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
