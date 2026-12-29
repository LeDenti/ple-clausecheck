# clausecheck: a PLE harness that checks its own work clause by clause

An entry for the [Physical-Engineering's Last Exam](https://github.com/google-research/ple) competition.
It runs on `google-cloud/gemini-4-neon` (the model is set by `model_api` in `submission.yaml`).

Engineering deliverables lose credit in a few predictable ways: a part of the brief is left out, a number is
wrong, a unit is wrong, a file is in the wrong place or format, or a stated limit is violated. clausecheck is
built around those failure modes rather than around a bigger prompt:

| Step | Who | What |
|---|---|---|
| 1. Recon | harness code, no model | Lists the project files, the tools and Python libraries in the container, the paths the task names (and which already exist), and splits the task text into numbered clauses `C1..Cn`. |
| 2. Plan | model, read-only | Turns the clauses into a JSON contract: deliverables (path, format, content), requirements `R1..Rn` mapped to clauses, how each is checked, inputs with their source and units, method, assumptions. |
| 3. Work | model, full tools | Produces the deliverables from the contract; computes with code, keeps units explicit, writes early and improves. Scratch files stay in `/tmp/work`. If a deliverable is still missing after `DRAFT_SHARE` of the step's budget or time, reading is blocked until a first version exists. |
| 4. Check | harness code, then a fresh model conversation | The harness opens every deliverable in its format (zip, docx, xlsx, pdf, ifc, json, csv, py) and lists every file created during the run. Then a verifier that never saw the worker's reasoning checks each clause, recomputes key numbers, checks units and constraints, and returns a JSON verdict. |
| 5. Fix | model (the worker's conversation) | Blocking findings go back to the worker, at most `MAX_FIX_ROUNDS` times. |

Every step stops on a time share, a turn limit and an estimated cost budget, so a run ends with a summary
rather than being cut off. The harness never reads graders or reference answers, and never branches on a task's
identity.

## Dev-set results in this repository

`artifacts/` holds one of the 29 dev tasks, `mv-conveyance-study`, exported by `eval/run.py` from this version of the
harness (local score 0.288). The other 28 tasks were not run with this version and count as 0.
The optional, ungraded `trajectory.json` is left out because it quotes documents from the gated dataset, whose terms
forbid reposting them. The graded files are exactly as exported.

## Files

| File | Purpose |
|---|---|
| `serve.py` | Entry point: the WebSocket server (`taskbridge.run(harness.solve)`) |
| `harness.py` | The pipeline: recon, clause split, roles, deterministic file check, verdict parsing, budgets |
| `core.py` | Streaming, retries, MCP tools and context compaction, from the kit's `custom-openai` sample (Apache-2.0) |
| `taskbridge.py` | The kit's protocol implementation, unchanged |
| `tests/mock_run.py` | End-to-end test with a fake evaluator and a scripted fake model (no Docker, no key) |
| `analysis/figures.py` | The write-up figures from `eval/run.py` results |
| `artifacts/` | Dev-set outputs exported by `eval/run.py` |
| `writeup/WRITEUP.md` | Early outline only. The finished write-up is on Kaggle; this file is left as it was so that the harness files stay identical to those of the exported run |

## Settings (`env:` in `submission.yaml`)

| Variable | Default | Meaning |
|---|---|---|
| `PLAN_EFFORT`, `WORK_EFFORT`, `VERIFY_EFFORT` | `high` | Reasoning level per role (`max` is mapped to `high` on models that stop there) |
| `USE_PLAN`, `USE_VERIFY` | `1` | Turn the planner or the verifier off (ablations) |
| `MAX_FIX_ROUNDS` | `2` | Verify-and-fix rounds |
| `COST_BUDGET_USD` | `12` (`10` in `submission.yaml`) | Estimated model spend per task at which the run wraps up |
| `DRAFT_SHARE` | `0.4` | Share of the work step after which missing deliverables must be written first |
| `MAX_OUTPUT_TOKENS`, `COMPACT_AT_TOKENS` | `32000`, `150000` | As in `custom-openai` |

## Local test

```bash
uv run --no-project --with openai==3.26.1 --with websockets==15.0.1 python tests/mock_run.py
MOCK_TIMEOUT=600 uv run --no-project --with openai==3.26.1 --with websockets==15.0.1 python tests/mock_run.py
MOCK_CANCEL=1 uv run --no-project --with openai==3.26.1 --with websockets==15.0.1 python tests/mock_run.py
```

## License

Apache-2.0. `core.py` and `taskbridge.py` come from google-research/ple (Apache-2.0); `core.py` is modified as
noted in its docstring.
