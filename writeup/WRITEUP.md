<!-- Kaggle write-up draft. Hard limit 2,000 words. [TBD] = to fill from the dev runs.
Rubric weights: failure analysis 25, engineering reasoning 25, >=2 models 15, score vs cost 20, clarity 15.
Word budget per section in brackets. -->

# clausecheck: checking engineering work clause by clause

**Model:** google-cloud/claude-opus-5-5 · **Dev score:** [TBD] · **Mean cost per task:** ~$[TBD] ·
**Code:** github.com/LeDenti/[TBD]

## 1. Idea in one paragraph [~150]

An engineering deliverable is not judged on whether it reads well but on whether every item of the brief is
there, every number is right, every unit is right, every limit holds, and the file is where and what the client
asked for. A checking engineer works through the brief line by line, recomputes the key numbers independently, and
sends back a marked-up list. clausecheck makes that the harness: the task text is split into numbered clauses
before the model sees it, a planner maps every clause to a requirement and a check, the worker produces, and an
independent verifier, in a fresh conversation without the worker's reasoning, signs the package off or returns
blocking findings. Plain code does what code does better than a model: inventory the files, open every
deliverable in its format, list every file created, and keep the run inside its time and cost budget.

## 2. Design and the engineering reasoning behind it [~450]

Figure: pipeline (recon → plan → work → check → fix), with which steps use the model.

- **Clause split before the model (no tokens).** [why: long briefs, items lost in the middle; the clause ids
  give planner and verifier a shared checklist; measured: share of clauses the verifier flagged as missing]
- **Recon by code.** [file inventory, libraries present (python-docx, openpyxl, ifcopenshell...), which named
  paths exist (inputs) and which do not (outputs); saves the first [TBD] exploratory turns, ~$[TBD] per task]
- **Contract, not prose.** [JSON plan: deliverables with exact path and format; requirements with `hard` flag;
  inputs with source and unit. Reused by the deterministic file check as the list of paths to open]
- **Independent verifier.** [fresh context = no anchoring on the worker's reasoning; read-only tools; must
  recompute at least three key results and check units and constraints; JSON verdict with `blocking` flags.
  Analogy: the checker's sign-off on a calculation package]
- **Deterministic file check.** [zip/docx/xlsx/pdf/ifc open, empty files, CSV column counts, scratch files left
  in graded folders; graders see every changed file under a deliverable folder, so stray helper scripts cost
  rubric points]
- **Controlled stop.** [time shares per step, turn limits, cost budget; the summary call is reserved; cancel →
  `done` with the latest summary (tested)]
- **Cost.** [effort per role; prompt caching on Claude; compaction; verifier context is small]

What we deliberately did not do: task-specific branches, reading graders, web access (blocked anyway).

## 3. Results on the 29 dev tasks [~250]

Figure 2: score per task, coloured by grading type.

| Configuration | Model | Dev score | $/task | Time/task |
|---|---|---|---|---|
| clausecheck, effort high | Opus 5.5 | [TBD] | [TBD] | [TBD] |
| no verifier (USE_VERIFY=0) | Opus 5.5 | [TBD] | [TBD] | [TBD] |
| no planner (USE_PLAN=0) | Opus 5.5 | [TBD] | [TBD] | [TBD] |
| effort max | Opus 5.5 | [TBD] | [TBD] | [TBD] |
| clausecheck, effort high | [second model: Gemini 4 Argon or gpt-oss-120b] | [TBD] | [TBD] | [TBD] |

[By grading type: checks vs rubric vs checks-judge. Variance: judge noise of a few points, re-grade with
`eval/run.py --artifacts`.]

## 4. Failure analysis [~500]

Figure 3: main failure per task, with and without the verifier.

Method: for every task below [TBD] we read the trajectory, the deliverables and the grade, and labelled the main
cause: missing part · wrong number · unit error · format or path · violated constraint · misread input ·
time or cost cut · tool/MCP misuse.

- **What the verifier caught.** [counts: blocking findings per task, share confirmed by the grade; examples]
- **What it did not catch.** [false PASS: e.g. both roles share a misreading of an input; same-model blind spots]
- **What it broke.** [false FIX: verifier wrong, worker "fixes" a correct value; the FIX prompt allows the worker
  to keep a result it is sure of and say why; count how often]
- **Hard tasks.** [MEP routing, site model IFC: optimisation tasks scored s = 0.4p + 0.6·G·O'; any broken hard
  constraint caps at 0.4; what the harness did about it]
- **Rubric tasks.** [final message and MCP records (emails, trackers) are graded; misses there]

## 5. Two models, score against cost [~400]

Figure 1: dev score against estimated cost per task, with the score/cost frontier and the 0.138 floor.

- [Opus 5.5 vs second model under the same harness: where the gap comes from (by grading type)]
- [Effort high vs max: score gain against cost]
- [Which configuration we submit and why it sits on the frontier]
- Cost is estimated from the token counts the harness reports (`usage` messages) at list prices
  ($4 / $20 / $0.20 per million input / output / cached tokens for Opus 5.5).

## 6. Limits and next steps [~150]

- [same-model verifier; judge noise; dev set is small (29); cost estimate vs the organisers' metering]
- [ideas: unit-aware recomputation library in the container, second-opinion verifier on a cheaper model]

<!-- Word count check: wc -w writeup/WRITEUP.md, minus comments and the table syntax. -->
