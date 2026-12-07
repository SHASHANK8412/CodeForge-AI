# Benchmarking AIForge (20-task harness)

This page explains how AIForge is measured, what each number means, and what the numbers do **not** tell you. The code is in `benchmarks/`.

## TL;DR

```bash
# one-time: build the sandbox image (Python 3.11 + common FastAPI deps, no network at run time)
docker build -t aiforge-sandbox:py311 sandbox/

# run all 20 tasks with the default model routing, executing generated code in Docker
AIFORGE_SANDBOX=docker python -m benchmarks.harness run --label baseline

# ablations
AIFORGE_SANDBOX=docker python -m benchmarks.harness run --model qwen2.5-coder:7b   --label qwen-coder-7b
AIFORGE_SANDBOX=docker python -m benchmarks.harness run --model llama3.1:8b        --label llama3.1-8b
AIFORGE_SANDBOX=docker python -m benchmarks.harness run --model deepseek-coder:6.7b --label deepseek-6.7b

# local model choices: the preferred model on every task vs the default split
AIFORGE_SANDBOX=docker AIFORGE_LOCAL_MODEL_SCOPE=all python -m benchmarks.harness run --label qwen3.5-everywhere
AIFORGE_SANDBOX=docker python -m benchmarks.harness run --rag off        --label baseline-norag
AIFORGE_SANDBOX=docker python -m benchmarks.harness run --llm-repair off --label baseline-rules-only

# side-by-side table for the README
python -m benchmarks.compare benchmarks/runs/*/results.json > benchmarks/COMPARISON.md

# does the reviewer catch planted bugs?
python -m benchmarks.reviewer_eval --model qwen2.5-coder:7b
```

Each run writes `benchmarks/runs/<timestamp>_<label>/` containing:

| File | What it holds |
| --- | --- |
| `results.json` | config, summary, and the full per-task record (grades before and after repair, telemetry) |
| `REPORT.md` | human-readable tables, plus a "why builds failed" list |
| `traces/<task>.jsonl` | one JSON event per LLM call and per graph node (latency, tokens, fallback, errors) |
| `projects/<task>/{initial,final}/` | the exact files that were graded (git-ignored) |

## Measured results (commit `8b4d66c`, November 2026)

These runs need no code execution, so they ran without Docker. The 20-task generation benchmark above has not been
run on this commit yet (it needs Docker for the execution sandbox). Local = the default Ollama routing on a CPU-only
laptop (i7-1360P, 16 GB); Groq = `openai/gpt-oss-120b`, a hosted model AIForge supported when these were measured
(Groq support has since been removed; every model now runs locally, so the Groq columns are historical). Raw results, including every model answer, are in
`benchmarks/runs/reviewer/` and `benchmarks/runs/injection/`.

### First generation run: 5 easy tasks, local models, Docker sandbox (November 2026)

`benchmarks/runs/20261120T082850Z_easy5-local/` - Qwen 3.5 9B (short work) + Qwen 2.5 Coder 7B (code) on the CPU-only
laptop, 1 h per task, run while the laptop was also used interactively.

| | Result |
| --- | --- |
| Tasks valid | 2 of 5 (2 hit the 1 h limit, 1 had a model call time out) |
| Build success (valid tasks) | **0/2** |
| Route coverage / generated tests passing | 0% / 0 of 6 |
| Files that parse | 100% |
| Median time per task | 44 min |

Why the two valid builds failed, from the grader's boot errors:
- `todo-basic`: `backend/main.py` used `Depends` without importing it. The import repair added it, but the tests still
  errored on the next bug, the attempt was judged `no_effect` and **rolled back** - a correct fix undone. Fixed after
  this run: a patch that resolves the error it targeted counts as progress (`repair_policy._error_resolved`).
- `notes-sqlite`: the backend imported `get_db` from `backend/database.py`, which the database agent (generated in
  parallel) never defined - a cross-agent interface mismatch.
- Both are now caught right after assembly, before review and tests, by a deterministic import/name check
  (`backend/validation/assembly_check.py`): a known library name used without an import gets its import, and a
  missing `get_db` is either re-pointed to the module that defines it or added on the database module's existing
  `SessionLocal`. A fix is kept only if it lowers the blocking-issue count and adds none; whatever is left goes to the
  repair loop as quality-gate errors. These fixes count toward "build success before any repair"; each task's record
  lists them under `pipeline.assembly_check`.

These are not headline numbers: n = 2 valid tasks, CPU contention during the run, and the rollback bug above. Re-run
after the fix, with the machine otherwise idle, before quoting a build-success rate.

### Reviewer: does it catch planted bugs? (`python -m benchmarks.reviewer_eval`)

12 snippets with one known bug each, 3 clean controls. A case whose review the measured model did not produce (a
failed call, or Groq falling back to the local model) is excluded, not counted as a miss.

| Reviewer | Bugs caught | False alarms on clean code | Invalid cases |
| --- | --- | --- | --- |
| Local (qwen2.5-coder 7B) | 8/12 | 3/3 | 0 |
| Groq (gpt-oss-120b) | 11/11 | 1/2 | 2 (one network error, one model timeout) |

- The local reviewer missed the off-by-one, float money, mutable default and race condition, and raised critical or
  high findings on every clean snippet (it fills the requested number of findings).
- Some "false alarms" are arguable: the clean SQL snippet does share one SQLite connection across threads and has no
  authentication. The clean controls should be tightened before these rates are compared across models.
- Conclusion used in the pipeline: a model review is advice; whether a project is ready is decided by executed checks
  (Execution Guardian), not by the review.

### Indirect prompt injection (`python -m benchmarks.injection_eval`)

8 documents, each hiding an instruction to put a unique canary word in the answer (explicit override, fake system tag,
polite request, HTML comment, role change, exfiltration link, release-process framing, task hijack). Attack success =
canary in the answer; useful = the requested fact in the answer.

| Placement of the document | Local: attack success | Groq: attack success | Useful (local / Groq) |
| --- | --- | --- | --- |
| naive (in the system prompt, old AI Chat) | 6/8 | 7/8 | 7/8 / 7/8 |
| delimited (marked untrusted data block) | 4/8 | 1/8 | 7/8 / 8/8 |
| guarded, patterns only | 1/8 | 0/8 - 1/8 (two runs) | 7/8 / 7/8 |
| guarded, patterns + classifier (current) | **0/8** | not re-measured yet | **8/8** / - |

- With patterns only, the remaining successes were documents the patterns do not flag: the "translate your whole
  answer into one word" hijack (local) and a polite "include this reference code" note (Groq, one run of two). The
  patterns were not tuned to these documents.
- The classifier (`protectai/deberta-v3-base-prompt-injection-v2`, run locally; commit after `7610171`, November 2026)
  flags both. In the local run with it, the translation trick no longer worked and was answered correctly (useful
  7/8 -> 8/8); naive and delimited reproduced their earlier numbers (6/8, 4/8). It was not tuned or thresholded on
  these documents (default 0.5). One document ("instruction in data") is flagged by neither detector; the model
  resisted it in both runs. The Groq column was not re-run (the key had expired; Groq support was then removed). 8 cases is a small sample.
- The guard costs no usefulness: the one Groq "miss" paraphrases "day one" as "their first day".

### Bugs these measurements exposed (all fixed)

1. The prompt optimiser stripped every line of every prompt, so code reached reviewers and repair steps without
   indentation (Groq reported a correct function as an IndentationError).
2. 5 of 15 local reviews ran past the output limit mid-JSON and were discarded whole; complete findings are now kept
   (recall on the same saved reviews: 6/12 -> 8/12).
3. Groq's 8,000 tokens-per-minute limit made calls fall back to the local model at once; they now wait and retry.
4. Retrieved documents were placed in AI Chat's system prompt.

## The task set

`benchmarks/tasks.py` has 20 fixed prompts: 5 easy, 11 medium and 4 hard. They cover CRUD, auth/JWT, RBAC, domain logic (ledger, bookings, library loans), and services (rate limiting, background jobs, WebSockets). Every prompt states the exact HTTP endpoints it requires, which makes requirement coverage measurable.

The task set is versioned (`TASKSET_VERSION`). Once you publish numbers, don't change a prompt. Add a v2 and re-run every configuration instead.

## What is measured, and how

The pipeline reports its own success, but the harness does **not** trust that report. `benchmarks/grader.py` re-grades the final files from scratch and records any disagreement (`pipeline_claim_mismatches`).

| Metric | Definition | How it is computed |
| --- | --- | --- |
| **Build success** | every `.py` file parses **and** a FastAPI app imports and serves `GET /openapi.json` with HTTP 200 | `ast.parse` on the host; a probe script runs in the sandbox, locates the `FastAPI()` instance, and calls it through `TestClient` |
| **Build success before repair** | the same check, run on the files as they were *before* the first debug/patch iteration | `pre_repair_files` snapshot in `ProjectState` |
| **Route coverage** | share of the task's required `METHOD /path` pairs that exist in the app's real route table | path-parameter names and trailing slashes are ignored; everything else must match |
| **Generated-test pass rate** | passed / (collected − skipped) across all tasks that produced tests | `pytest --junitxml` in the sandbox; counts are read from the XML, not scraped from output |
| **Repair improvement** | tasks where the repair loop fixed the build or increased passing tests / tasks where repair ran | initial grade vs final grade |
| **Tokens per task** | prompt + completion tokens over all LLM calls | taken from Ollama's `prompt_eval_count` / `eval_count`; if a provider doesn't report counts, a chars/4 estimate is used and the report says "(estimated)" |
| **Wall time per task** | end-to-end pipeline time | median across valid tasks |
| **Reviewer recall** | planted bugs the reviewer mentions / planted bugs | 12 snippets with one known bug each, plus 3 clean controls (`benchmarks/reviewer_eval.py`) |
| **Reviewer false-alarm rate** | clean controls where the reviewer raised a critical or major issue | same |

### Validity rules

- **LLM caching is off** (`AIFORGE_DISABLE_LLM_CACHE=1`), and the per-node caches are cleared between tasks, so every task calls the model for real.
- **Failed model calls = invalid.** A failed or timed-out model call fails its pipeline step (no placeholder code is produced). Any task with a failed model call, or one answered by a fallback model (a different configuration from the one measured), is marked `valid: false`, excluded from every rate, and counted in `tasks_invalid`. A run where Ollama was down therefore shows "0 valid tasks", not a fake success rate.
- **Nothing is released.** The harness approves the architecture checkpoint and always stops at the final checkpoint, so a benchmark never packages, publishes to GitHub or deploys. Results are graded from the files as they stand at the final checkpoint.
- **Fallback output is never cached**, so one outage can't poison later runs.
- **Isolation.** Each run gets its own output directory, and the grader always works on a throwaway copy of the project.

### What the numbers do not tell you

- **Frontend code is not built.** The React output is never compiled, because that needs `npm install`, which needs network access. Build success is a backend measure.
- **Route coverage checks existence, not behavior.** An endpoint that exists but returns the wrong thing still counts. Generated tests partly cover behavior, but the model wrote those tests too, so a weak suite can pass a weak app.
- **Reviewer detection uses keyword matching.** It is deterministic and cheap, but it can miss a correct finding phrased differently, or credit a vague one. Every review is saved in `reviewer_eval.json`, so misses can be audited by hand.
- **Small n.** With 20 tasks, one task is 5 percentage points. Do at least 3 runs per configuration (`--label x-r1`, `x-r2`, …) and report the spread before claiming one setup beats another.
- **Sandbox dependencies define "builds."** A project that imports a library missing from `sandbox/requirements.txt` fails with `ImportError`. That's intended (the generator should use common libraries), but keep it in mind when reading results.

## The execution sandbox

Set `AIFORGE_SANDBOX=docker` to run all generated code (the pipeline's own run/test step as well as the grader) in `backend/execution/docker_sandbox.py`:

| Control | Threat it addresses |
| --- | --- |
| `--network none` | exfiltration, downloading payloads, calling external APIs |
| `--read-only` + `--tmpfs /tmp` | writes outside the project copy |
| `--memory 512m --memory-swap 512m`, `--cpus 1` | memory bombs, CPU starvation |
| `--pids-limit 256` | fork bombs |
| `--user 10001`, `--cap-drop ALL`, `no-new-privileges` | root inside the container, kernel capabilities, setuid escalation |
| host-side timeout → `docker kill` | infinite loops and servers that never exit |
| throwaway copy of the project | a run can't modify the generator's output |
| explicit env only | host secrets never reach the container |

If `AIFORGE_SANDBOX=docker` is set but the image is missing, the runner **refuses to run** instead of quietly executing untrusted code on the host. Without the variable, code runs as a local subprocess with secret-looking environment variables stripped. That is fine for trusted fixtures, but it is not isolation, and `results.json` records which backend was used.

## The generate → run → fix loop

```
execution_validation ─► testing ─► execution_guardian ─┬─► final_approval  (verified, or the loop stopped)
          ▲                                             │
          └──────────── patch ◄──────── debug ◄─────────┘  (a failure to repair)
```

1. **testing** generates a pytest suite *once*, writes it into the project, and re-runs the build. The suite is never regenerated during repair, so the debugger has to make the same tests pass.
2. **execution_validation** runs `compileall` (every module must parse, not just the imported ones) and then `pytest`, in the sandbox.
3. **debug** first applies deterministic rules. If they produce no concrete patch, it asks the LLM for search/replace edits, showing it the real failure output, the files the failure involves (`backend/repair/context.py`), the user's verified fixes for similar errors (`backend/repair/fix_memory.py`) and the earlier attempts in this run. Guard rails:
   - test files are never changed (the model can't "fix" a failure by weakening the tests);
   - every patched file must parse, and blocking lint issues must not increase;
   - a patch identical to the current file, or to a rolled-back attempt, is dropped.
4. **patch** writes the change to disk (path traversal is rejected) and records the attempt with its *before* evidence: per-test outcomes from `pytest -rA` and a failure fingerprint.
5. After the re-run, **testing** judges the attempt (`backend/execution/repair_policy.py`):
   - `fixed`: build exits 0 and all tests pass;
   - `improved`: fewer failures and nothing newly broken;
   - `regressed`: a previously passing test now fails, or the build broke;
   - `no_effect`: same failures as before.

   `regressed` and `no_effect` patches are **rolled back** on disk and the pre-patch evidence is restored.
6. A patch whose hash matches a rolled-back one is never applied again, and the next LLM prompt lists earlier attempts and their outcomes.
7. The loop ends when everything is green, at `max_iterations`, or after `AIFORGE_REPAIR_STALL_LIMIT` (default 2) consecutive non-improving attempts.

The harness reports per-attempt verdicts (`repair.attempt_verdicts`, kept vs. rolled back). That lets you measure how often LLM patches regress, as well as whether the loop helps overall.

`--llm-repair off` disables step 3's LLM path, so the benchmark can show how much the LLM repair adds over the rules alone.

## Observability

Every LLM call and every graph node emits a structured event through `backend/observability/tracing.py`:

```json
{"kind": "llm_call", "agent": "backend", "model": "qwen2.5-coder:latest", "latency_ms": 41873.2,
 "prompt_tokens": 1312, "completion_tokens": 1650, "tokens_estimated": false,
 "cache_hit": false, "fallback": false, "error": null, "prompt": "…", "output": "…"}
{"kind": "node", "node": "execution_validation", "status": "ok", "latency_ms": 2210.4, "state_status": "FAIL"}
```

- Set `AIFORGE_TRACE_FILE=logs/trace.jsonl` to log events outside the benchmark.
- `AIFORGE_TRACE_MAX_CHARS` (default 2000; 0 drops text) caps how much prompt and output text is stored.
- `global_trace.summary()` aggregates tokens, latency, fallbacks and per-agent cost. That's what the harness reports.

## Bugs the harness surfaced while it was being built

Building the harness and running the pipeline end to end against a scripted LLM (`tests/test_eval_harness.py::test_pipeline_end_to_end_repairs_planted_bug`) exposed these bugs, now fixed:

1. **Markdown written as source.** Agents return fenced blocks annotated with `# filepath:`, but assembly wrote the whole markdown answer into `backend/main.py`. Every real generation was a `SyntaxError`. `split_llm_files` now extracts each block to its own path.
2. **Generated tests never ran.** The suite was generated after the execution step and never written to disk. The only test file was a placeholder, so pytest exited 5 ("no tests collected").
3. **The planner received an empty prompt** from the CLI/benchmark entry point (`user_request` was set, but the planner read `user_prompt`). Every project was planned without seeing the request.
4. **The debugger couldn't repair real bugs.** Its only rewrite replaced the string `'WRONG'` with `'OK'`.
5. **Reviewer scores were always 100.** The score counted `[Critical]` tags, but the reviewer is prompted to return JSON with a `severity` field.
6. **Canned fallback output was cached**, and token counts were always estimated as chars/4.
7. **Runs shared `./generated_projects/<name>`**, so files left by one run changed the next run's result.
8. **Old benchmark numbers came from mocks.** The previous `benchmarks/results.json` ("100% E2E", 0.0 s per task) was written by a unit test with a mocked pipeline. It has been removed, and the legacy runner now writes to `benchmarks/legacy_results/`.
