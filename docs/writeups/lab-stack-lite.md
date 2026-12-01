---
doc_id: lab-stack-lite
title: 'Lab Stack Lite — a plain-English tour of the lab'
zone: lab
kind: writeup
status: active
owner: m
created: '2026-07-14'
last_updated: '2026-07-14'
tags: [lab, writeup, overview, plain-english]
depends_on:
- kind: doc
  target: lab-charter
---

# Lab Stack Lite

**A plain-English tour of the lab** · What it is, why it's built this way, and how the pieces fit together — without the acronyms.

---

## 1. Executive summary

The lab is a one-person, one-computer AI research setup. What makes it unusual is not the hardware or the models it runs, but the discipline wrapped around them: **no result counts as real until it has earned the right to.** Every experiment is planned in advance, every result has to prove it measures what it claims and repeats when you run it again, and every claim is scored on more than one axis — including a safety check that can veto everything else — before anyone is allowed to rely on it.

It started with one goal: build small AI agents that run on local hardware and can be trusted to do real work. Over time it broadened into a general research lab studying several different topics — the agents themselves, how models work internally, new model designs, and more. The important part of that expansion is that the *subject* got wider while the *method* stayed exactly the same. The same rulebook that governs the agent work now governs everything else, and it has held up.

The core idea worth taking away: **when a machine can run experiments in hours instead of weeks, the hard part is no longer producing results — it's trusting them.** Almost every rule in the lab exists because a specific mistake actually happened once, and the rule is there to make sure it can't happen again quietly. The whole system is best understood as hard-won lessons turned into guardrails.

---

## 2. Motivation and significance

### 2.1 The problem

Three pressures shaped the design.

**Speed makes wrong answers dangerous.** When a person — or an AI assistant helping that person — can propose, run, and write up an experiment in an afternoon, a confidently wrong result spreads faster than anyone can catch it by hand. The lab learned this the hard way: a testing setup once scored a capable model at near-zero, and the score was *perfectly repeatable* — every re-run agreed. Repeating a measurement tells you it's consistent; it tells you nothing about whether it's correct. That lesson became the lab's most important principle: **consistency is not the same as correctness, and the two have to be checked separately.**

**Powerful tools can do real damage.** An AI agent with access to a computer can take actions that can't be undone — one once published something to a public place under a wrong assumption. No amount of "the result looks trustworthy" prevents an unsafe action, so safety is treated as its own separate concern, never bundled in with whether a result is believable.

**The hardware is deliberately modest.** The whole lab runs on a single desktop with one consumer gaming graphics card and a normal amount of memory. That isn't a limitation to apologize for — it's the point. It forces the central question the lab exists to answer: *what can you actually trust a small, locally-run model to do, and how would you know?*

### 2.2 Why this matters

Most small-scale AI experimentation is casual: results scribbled in notebooks, prompts that were never saved, a single run treated as gospel, findings that live in a chat window and vanish. The trouble is that AI results are noisy — run the "same" test twice and the numbers wobble — so a casual result is often barely distinguishable from luck.

The lab's answer is to borrow the habits of careful science — write the plan down before you run it, correct for the fact that testing many things at once produces false positives, guard against the model having secretly seen the answers already, and always report a margin of error — and then do something most people don't: **make the computer enforce those habits.** The tools simply refuse to run an experiment that skips the planning step or the safety checks. Discipline you have to remember is discipline that collapses under deadline pressure. Here it's built into the machinery, so it holds even when nobody's watching.

The second big bet is that **one rulebook can govern very different kinds of research.** Studying how a model behaves, taking it apart to see how it works inside, and reproducing a new model design are very different activities — but the lab runs all of them through the same planning, trust, and scoring machinery. So far that bet is paying off: brand-new lines of research have passed through the existing system without needing it rebuilt.

---

## 3. How the lab decides what to trust

This is the heart of the whole thing. Everything else is plumbing in service of it.

### 3.1 Plan the experiment before running it

Every experiment starts as a written plan, saved and time-stamped *before* any results exist. That plan has to spell out, up front:

- **How many times each thing will be tested.** Never once. A single run is noise; the lab runs each test many times so the wobble averages out and real differences become visible.
- **A strict bar for success.** Not just "did it work on average," but "did it work *every single time* across a run of attempts" — a much harder and more honest standard for anything you plan to depend on.
- **A correction for testing lots of things at once.** Test enough combinations and some will look good by pure chance; the plan accounts for that so you don't celebrate a fluke.
- **A cheating check.** If there's any risk the model was trained on the very answers it's being tested on, the plan has to include a way to detect that — otherwise a high score means nothing.

Locking the plan in advance is the whole point: you can't quietly move the goalposts after seeing the results, because the goalposts were nailed down first. The cost is real — doing everything many times over is far more work than doing it once — and the lab accepts that cost on purpose.

### 3.2 The trust ladder

A result doesn't go straight from "we ran it" to "we believe it." It climbs a ladder, one rung at a time, and it's only allowed to be cited once it's high enough.

![The trust ladder](d1.png)

The rungs deliberately separate different questions: *Is the test even measuring the right thing?* is a different question from *Does it give the same answer when repeated?*, which is different again from *Has someone re-checked it independently?* A result has to satisfy each in turn.

Crucially, **the ladder goes down as well as up.** Claims that turn out to be overstated get demoted, and findings that were later shown to be wrong get formally retracted. A trust system that only ever promotes things is just decoration — this one visibly takes things back, which is what makes the rest of it credible.

### 3.3 The scoreboard

The scoreboard is what the lab is trying to win at, and getting its shape right is treated as the single most important design decision — because whatever you measure is what you'll unconsciously optimize for, and a badly-shaped target quietly corrupts everything.

So the scoreboard has a few firm properties:

- It scores several things at once — how capable, how reliable, how safe, and how cheap — never a single number, because a single number always hides something.
- **Safety is a veto, not a trade-off.** A result can't buy its way past a safety problem by being impressive on the other axes.
- Only fully-verified results appear on it at all. Work that hasn't climbed the trust ladder simply isn't shown.
- Different kinds of research get different finish lines — what counts as success for an agent is not the same as what counts as success for a model-internals study — but each finish line is set in advance.

And "ready to actually deploy" is a deliberately higher bar than merely scoring well: it also requires the thing to have been driven through a *real* task, doing real work, at close to the quality of whatever it's replacing, within budget. A good score is necessary but not sufficient.

### 3.4 Testing the tools that do the testing

There's a subtle trap here: if you keep improving your measuring equipment, the measurements taken with different versions of it aren't comparable, and bugs can creep into the equipment unnoticed. The lab closes that trap by applying the same discipline to its own testing tools — any new piece of measurement machinery has to prove itself in a controlled experiment before it's trusted, just like any other result.

### 3.5 The lab measures itself

Most reflectively, the lab runs an ongoing experiment on *its own working habits* — checking whether the AI assistant that helps run the day-to-day work states things accurately, by recording each important claim before acting on it and having an independent, walled-off checker verify it afterward. The rigor is pointed inward at the operator's own process, not just outward at the models being studied.

---

## 4. How the system is put together

### 4.1 The big picture

Physically it's one machine. Logically it's a stack of layers, each with a clear job. Results flow down through execution and come back up as trusted records; the written rulebook at the top decides what's even allowed to run.

![How the layers fit together](d2.png)

From top to bottom: a set of **live dashboards** the operator watches; the **written record** of every plan, finding, and decision, all version-controlled and cross-linked so nothing silently goes out of date; a **gatekeeper** that refuses any job skipping the rules and queues the rest; a **sealed execution layer** where every agent runs locked in a sandbox and every step is saved the instant it finishes; a **toolkit** of reusable software building blocks; a **routing layer** that decides which model handles a given job; and at the bottom, the single machine everything runs on.

### 4.2 The toolkit

Under the hood the software is organized into about a dozen tidy building-block packages, each with one responsibility — one handles evaluation and scoring, one handles looking things up in a knowledge base, one is the agents themselves, one is the sandboxing and safety plumbing, one is the command-line control panel, and so on. Keeping them separate means a change in one place doesn't ripple unpredictably through the rest.

On top of that sit around a dozen small dashboards — for watching running jobs, GPU usage, results, costs, and agent transcripts. Each one is self-contained, so a problem in one never takes down the others, and an automated check confirms they all still start up.

### 4.3 Two rules that are never broken

**Every agent runs inside a sealed container.** Any time a model is given the ability to touch a real computer — run commands, edit files, fetch things from the web — it must do so locked inside an isolated sandbox, with no exceptions. This rule was written after an audit found supposedly-isolated tools that weren't actually isolated. The tooling flatly refuses to run an agent that hasn't declared its sandbox. (A model that's only doing pure thinking, with no ability to act, isn't an agent and doesn't need this — the rule is specifically about the power to take actions.)

**Every experiment saves its work as it goes.** Long runs write down each result the moment it's produced, rather than holding everything in memory until the end. This rule was also paid for in blood: an early run that saved nothing until it finished was interrupted partway and lost every result it had produced. Now that can't happen — an interrupted run keeps everything it completed.

### 4.4 Choosing where a model runs

The lab can call on three tiers of models, and there's a firm rule about which to use: **if a job can be done on a cheaper, more private tier, it must be.**

- **Local first** — models running right there on the desktop. Free, completely private, and the default for anything routine or sensitive.
- **Open-weight cloud next** — larger openly-available models run on rented cloud capacity, used when the local machine genuinely isn't powerful enough. Because these models are openly available, there's always an escape hatch: the lab could host them itself if it ever needed to, without rewriting anything.
- **Frontier models last** — the biggest commercial models, allowed only when there's a recorded measurement proving the cheaper tiers couldn't do the job, and kept on a tighter spending leash.

A nice side effect of this rule: because you have to prove the cheaper option failed before escalating, the lab gradually builds an honest map of exactly where the limits of local and open models actually are.

### 4.5 What running an experiment looks like

Here's the whole journey, start to finish.

![The life of an experiment](d3.png)

The researcher writes the plan and locks it in. The gatekeeper checks that every rule is satisfied and refuses the job outright if anything is missing. Approved jobs go onto a queue and then run inside a sealed sandbox, with progress visible live on the dashboards. Each trial's result is saved the instant it's done. When the run finishes, the results are collected and summarized with proper margins of error. Only if the evidence genuinely holds up does it get written into a finding — which then has to climb the trust ladder before it's posted to the scoreboard.

The clever part is that the rules are checked in *three* places — when the plan is written, when the job is launched, and deep in the machinery if anything tries to sneak around the first two. And the same rules apply equally to the human, to the AI assistants, and to any code they generate. That matters, because most of the work passing through these gates is written by machine.

---

## 5. What it's used for

A few concrete examples of the machinery in action.

**Putting a local agent to real work.** A model running entirely on the desktop was set loose on an actual recurring task that had previously been handled by an expensive cloud service — and measured on whether it could do that real job nearly as well, within budget. This is the lab's signature move: success isn't a benchmark score, it's *replacing something real and proving it held up.*

**Finding the ceiling honestly.** A local model was asked to tackle hard mathematical problems and simply couldn't. Rather than quietly lower the difficulty to get a nicer-looking number, the lab recorded the failure and re-ran the same test on bigger models to map out where the limit actually is. Facing the ceiling is treated as a result, not an embarrassment.

**Opening a whole new line of research.** A study of how a model works internally — a completely different activity from the agent work — was run through the exact same planning, trust, and scoring system, with no special treatment. The first attempt was inconclusive; instead of being buried, that was recorded, and a sharper follow-up isolated the real answer.

**Catching its own mistake.** A comparison across several models turned out to be flawed because of a subtle interaction with how those models were prompted. The lab retracted the flawed finding and turned the lesson into a permanent rule that now protects every similar comparison. An error became infrastructure.

**Adopting outside tools carefully.** When one of the lab's own testing tools proved unreliable, it switched to a well-maintained external one — but only after checking that the external tool actually worked first. The habit of "trust nothing until you've verified it" is pointed at borrowed tools too, not just home-grown results.

---

## 6. Honest assessment

### What's strong

- **The rules are enforced by the machine, not by willpower.** Because the discipline is built into the tools rather than depending on anyone remembering it, it survives deadline pressure and machine-speed work. This is the single most valuable idea here.
- **"Consistent" and "correct" are kept firmly apart.** After the near-zero-score incident, no amount of repeatability can launder a broken measurement into a believable one.
- **The evidence chain is unbroken and checkable.** Every finding traces back through the experiment that produced it to the raw records, and automated checks flag any important claim that lacks its supporting evidence.
- **It genuinely takes things back.** Claims get demoted, findings get retracted, weak experiments get rejected. That's what makes the rest trustworthy.
- **One method really does cover many topics.** New kinds of research passed through the unchanged system within days of the lab widening its scope.

### What's weak or unresolved

- **One person, one machine, no outside replication.** "Verified" here means verified *inside* the lab. There's no independent team re-checking the work, which is a real limitation however careful the internal process is.
- **The discipline has a cost, and that cost isn't fully measured.** Doing everything many times over and passing every gate adds real friction. Whether all of it pays for itself is exactly what the lab's self-measurement experiment is trying to find out.
- **The final verification step leans on the same person and tools that produced the result.** If a bug is baked into both the run and its re-check, it can pass both. The one time this kind of error was caught, it was caught by an outside number, not by the internal ladder.
- **Single-machine gremlins reach the science.** Running everything on one desktop means the occasional infrastructure hiccup can, and sometimes does, contaminate results. There are guards against it, but they don't eliminate it.
- **The written record needs weeding.** The value of all those cross-linked documents depends on the links staying current, and keeping them tidy is ongoing work that tends to fall behind.

### Verdict

As a way of *encoding careful research habits directly into tooling*, this is unusually thorough for a one-person operation — closer to the editorial process of a serious scientific journal than to a typical hobby project, with the crucial twist that the rules are enforced by the machinery itself instead of by good intentions. Its one big unproven assumption is that all this discipline pays for itself at this small scale. The lab is, characteristically, running an experiment to find out.
