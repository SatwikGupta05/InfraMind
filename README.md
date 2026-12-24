# InfraMind

Given a failed pipeline run and a known-good run of the same pipeline, find the first
stage that diverged, explain why with citations, and say "insufficient evidence" instead
of guessing when the logs do not explain the cause.

Deterministic code decides *where* the run broke (stage table, first failed/stalled stage,
diff against the baseline). Gemini only *explains* what the evidence shows, and every claim
it makes must cite a log line or a diff item that was shown to it. No Docker, no database.

## How it works

```
run bundle (run.json + metrics.csv + logs/)      baseline bundle
                 |                                     |
            app/parser.py  --->  ParsedRun       ParsedRun
                 |                                     |
            app/stages.py  -->  ordered stage table, first failed/stalled stage
                 |                                     |
            app/differ.py  -->  redacted DiffItems vs baseline
                 |                                     |
            app/chunker.py -->  redacted log chunks (id, stage, line span, level counts)
                 |                                     |
            app/embed.py + app/store.py                |
            (content-hash cache, local vector index)   |
                 |                                     |
            app/retrieve.py --> hybrid BM25 + dense search, fused with RRF
                 |                                     |
            app/prompts.py  --> versioned prompt (explain-v1), evidence ids in brackets
                 |                                     |
            app/agent.py    --> Gemini JSON answer -> strict validation -> retry/raise
                 |               + abstention gate (a cause needs cause-grade evidence)
            app/report.py / app/cli.py --> fixed report (markdown / text / json)
```

Key decisions:

- **The LLM never decides the failure point.** `failure_point` and `failure_status` come
  from the stage table; a model answer that disagrees is rejected and retried.
- **Citations are closed-world.** Only ids shown in the prompt are accepted; ids are
  resolved from the shown diffs/chunks, so the report cannot cite anything else.
- **Abstention gate.** A claimed cause must rest on cause-grade evidence: a clue-level diff
  (tool version, config change, memory/CPU, duration) or a log chunk with a concrete error
  signal (MemoryError, exit 137, lock wait, 401, ValueError, ...). Otherwise the report is
  forced to `insufficient_evidence` with `suspected_cause = null`.
- **Secrets are redacted** from log lines, config values and diff payloads before anything
  is embedded, prompted or printed (`app/redact.py`; URLs keep user + host, password is
  replaced by `[REDACTED]`).
- **Prompt injection defence.** Log text is labelled untrusted data in the system prompt;
  injected instructions cannot change the deterministic failure point and are not
  cause-grade evidence (`tests/test_injection.py`).

## Run bundle format

A bundle is a directory `runs/<run_id>/`:

- `run.json` — `run_id`, `pipeline`, `created_at`, `config`, `stages[]` with
  `name`, `deps`, `status` (`success | failed | stalled | skipped`), `start`, `duration_s`,
  `tool_version`, `error`, `config`. Optional `fault_label` (ground truth for evals only,
  never sent to the model) and optional `log_file` per stage.
- `metrics.csv` — one row per stage: `stage,cpu_pct,mem_mb,rows` (blank cell = missing
  value). Real CI bundles add a `log_lines` column.
- `logs/<stage>.log` — lines as `<ISO timestamp> <LEVEL> <message>` (INFO/WARN/ERROR).
  The stage's `log_file` field overrides the default `logs/<stage>.log` name.

Bundles in the repo:

- Seven deterministic synthetic scenarios from `python -m lab.gen_runs`:
  `good_run` (baseline), `schema_drift_run`, `oom_run`, `stall_run`, `auth_run`,
  `version_run`, `missing_evidence_run`.
- Two bundles built from a real GitHub Actions job by `python -m lab.real_adapter`
  (raw data committed in `lab/real/raw/`, provenance in `lab/real/manifest.json`):
  `real_fail_run` (psf/requests, job "urllib3 1.x", step "Run tests" fails with
  `ValueError: general_names must be a non-empty list`) and `real_good_run` (baseline,
  same workflow and job: 619 passed).

## Quick start (no Docker)

1. `pip install -r requirements.txt` (Python 3.11+; a virtualenv is fine)
2. `cp .env.example .env` and set `GEMINI_API_KEY` (defaults: `gemini-3.5-flash-lite`,
   `gemini-embedding-001`)
3. `python -m lab.gen_runs` — writes the 7 synthetic bundles into `runs/`
4. `python -m lab.real_adapter` — (optional) writes `runs/real_good_run`, `runs/real_fail_run`
5. Analyze a run:

```
python -m app.cli --run oom_run --baseline good_run
python -m app.cli --run real_fail_run --baseline real_good_run
python -m app.cli --run oom_run --json --out report.json
python -m app.cli --run oom_run --html --out report.html   # single self-contained file
python -m app.cli --run oom_run --no-dense      # keyword-only retrieval, no embeddings
```

Exit code 0 on success, 2 on user errors (unknown run, missing explicit baseline, model
output rejected after retries). `--k N` sets how many log chunks are retrieved.

## Web UI (optional local workbench)

A local FastAPI backend (`app/api.py`) + React/Vite/TypeScript/Tailwind frontend (`web/`) lets
you pick demo runs or upload your own pipeline bundles (`.zip` or multi-file `run.json`,
`metrics.csv`, `*.log`), inspect the stage flow, redacted logs, and baseline diffs, run live
analysis (`hybrid` or `bm25_only`), and jump from any citation directly to the cited log line
or diff.

Single-process build & run:

```
npm --prefix web install
npm --prefix web run build
uvicorn app.api:app --host 127.0.0.1 --port 8000
```

Development mode (hot reload):

```
uvicorn app.api:app --reload --port 8000
npm --prefix web run dev
```

Deterministic inspection (stages, diffs, logs, uploads) works offline even without
`GEMINI_API_KEY`. Uploaded bundles are validated against `RunBundle` and stored under
`runs/_uploads/`.

## Sample report (live Gemini run, `oom_run` vs `good_run`)

```
# InfraMind report — oom_run

- Baseline: good_run
- Failure point: transform
- Failure status: failed

## Verdict
- Suspected cause: The transform stage ran out of memory and was killed by the kernel
  OOM killer due to attempting an excessively large array allocation of 2.10 GiB.
- Confidence: 0.99
- Failure point: transform (failed)

## Evidence for
- The transform stage process was killed with exit code 137 due to an out of memory error.
    [diff:transform:error] diff @ transform: error: None -> 'transform failed: process
      killed, exit code 137 (out of memory)' (critical)
    [oom_run:transform:1-5] logs/transform.log:1 — "… ERROR MemoryError: unable to allocate
      2.10 GiB … / ERROR process killed by the kernel OOM killer: exit code 137"
- Memory usage significantly increased compared to the baseline, reaching 8012.4 MB.
    [diff:transform:metrics.mem_mb] diff @ transform: metrics.mem_mb: 2150.6 -> 8012.4 (critical)
…
## Missing data
- (none)
## Next check
- Inspect the transform script code to identify why an unusually large array allocation
  (30,000,000 elements) was attempted during chunk processing.
```

And for the scenario whose logs do not explain the failure (`missing_evidence_run`), the
live model produced:

```
## Verdict
- Insufficient evidence — no cause asserted.
- Failure point (deterministic): transform (failed)

## Missing data
- stderr output or traceback from the transform stage explaining why it exited with status 1
```

(Regenerate with `python -m app.cli --run oom_run --out report.md`; `--html` renders the same
report as one self-contained HTML file with clickable citations — no external assets or
scripts. The local-only `docs/` folder also holds the full live-run reports.)

## Evaluation

`python -m evals.run_evals --delay 6` runs all 8 cases in `evals/cases.yaml` (7 synthetic
+ 1 real) under four configurations and writes `evals/results/summary.{md,json}`.
`--delay` paces live Gemini calls (free tier allows ~15 requests/min).

Metrics: stage accuracy, cause accuracy (keyword match against expected cause, separate
from the stage), correct abstention, false-confidence rate on weak-evidence cases,
citation precision (cited ids resolving to a real log line / real diff), claims with valid
citation, latency, prompt/response characters and rough tokens.

Results from a live Gemini run (8 cases x 4 configurations):

| mode | gate | stage acc | cause acc | abstention | false conf. | citation precision | mean latency s | approx tokens in/out |
|---|---|---|---|---|---|---|---|---|
| hybrid | on | 100% | 100% | 100% | 0% | 100% | 3.99 | 11726 / 1628 |
| bm25_only | on | 100% | 100% | 100% | 0% | 100% | 3.64 | 10685 / 1456 |
| hybrid | off | 100% | 100% | 100% | 0% | 100% | 2.62 | 11726 / 1582 |
| bm25_only | off | 100% | 100% | 100% | 0% | 100% | 2.12 | 10685 / 1479 |

Reading these honestly:

- Stage accuracy is 100% by construction — it is deterministic.
- On the live model, `missing_evidence_run` abstained on its own even with the gate off,
  so that ablation does not separate here. The gate's effect is shown with a guessing stub
  in the tests: gate on -> 0% false confidence, gate off -> 100% false confidence.
- These scenarios were written by the author, so the harness measures consistency,
  citation discipline and abstention behaviour — not general intelligence on arbitrary
  pipelines.

## Tests

```
python -m pytest -q          # 243 tests + 1 optional live test, offline (~40 s)
```

- Every Gemini / embedding / GitHub call is mocked or injected; one optional live smoke
  test runs only with `INFRAMIND_LIVE_GEMINI=1`.
- Coverage: models/config, generator, real fixture + adapter, parser/first-failure,
  differ, redaction, chunker, embedder/cache/store, hybrid retrieval (identifier queries),
  agent (citation validation, retries, abstention gate, prompt injection), report + CLI,
  eval harness, prompt-injection suite.

## Limits and caveats (v1)

- Input is a *finished* run bundle; there is no streaming or live log tailing.
- A bundle is one process's view of one pipeline: stages are expected to be a DAG listed in
  execution order, with logs in `<ts> <LEVEL> <message>` form. Stages are only recognised as
  failed/stalled from `run.json` statuses (`failed`, `stalled`); there is no heuristic
  stall detector for stages marked `success`.
- Findings are only as good as the logs: if the cause is not in the logs or the baseline
  diff, the correct output is `insufficient_evidence` (by design).
- The abstention gate's "cause-grade evidence" test is a pattern list
  (`app/agent.py: CLUE_PATTERN`) plus a set of diff fields; new failure families may need
  new patterns.
- One real CI log is included; real logs vary a lot (multi-line output, ANSI, missing
  timestamps) and the parser is tolerant but not exhaustive.
- Retrieval is per-run (the chunk index holds the analysed run only); embeddings come from
  Gemini unless `--no-dense` or a fake embedder is used; the free tier is ~15 requests/min.
- Redaction is pattern-based (tokens, URLs with credentials, key=value, PEM, ...); bare
  high-entropy strings without a marker are not redacted.
- No dashboard or web UI; CLI with markdown, plain-text, JSON and self-contained HTML
  reports (`--html`).

## v2 design note (not built)

- **Streaming / OpenObserve backend.** Instead of reading finished bundles from disk, tail
  logs from an observability backend (OpenObserve / Loki / OpenSearch), keep the same
  chunk + diff + citation contracts, and trigger analysis on a failed alert. The current
  `ParsedRun`, `Chunk`, `DiffItem` and `Report` models are already the interface that would
  be filled from an API instead of files.
- **More adapters.** Airflow / Dagster task logs, GitLab CI jobs, Kubernetes pod logs.
- **Reranking.** A reranker (cross-encoder or Gemini listwise) over the hybrid top-k;
  `app/rerank.py` is reserved for it.
- **Feedback loop.** Record whether the suggested next check resolved the incident and use
  that to tune retrieval weights, clue patterns and prompt examples.
- **Incremental index.** Persist chunks per run so a new failure can retrieve from similar
  past runs as well as its baseline.

## Repository layout

```
app/         config, models, parser, stages, differ, redact, chunker, embed, store,
             retrieve, prompts, agent, report, report_html, cli
lab/         gen_runs.py (7 synthetic bundles), fetch_real.py + real_adapter.py + real/
             (real GitHub Actions fixture)
evals/       cases.yaml, run_evals.py, results/summary.{md,json}
tests/       pytest suite (offline)
runs/        generated bundles (from lab.gen_runs / lab.real_adapter)
docs/        local notes only (gitignored): build plan, progress log, suggestions, samples
```

## Resume-claim check

Claims that are verified by code and tests in this repo:

- deterministic first-failing-stage detection and baseline diff (parser/stages/differ tests);
- hybrid retrieval over redacted logs: BM25 + Gemini embeddings, RRF, exact-identifier
  queries (`401`, `exit 137`, `missing columns ['price']`, `lock`) hitting the right chunk;
- per-claim citation enforcement with retry on invalid ids, and a refusal path
  (`insufficient_evidence`) when evidence is missing;
- evaluation on 7 controlled scenarios + 1 real GitHub Actions failure: 100% stage
  accuracy, 100% citation precision, 0% false confidence on the live run, with an
  abstention-gate ablation;
- prompt-injection hardening and secret redaction, both covered by tests.
