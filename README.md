# InfraMind

Given a failed pipeline run and a known-good run of the same pipeline, find the first
stage that diverged, explain why with citations, and say "insufficient evidence" instead
of guessing when the logs do not explain the cause.

Deterministic code decides *where* the run broke (stage table, first failed/stalled stage,
baseline diff, fault-rule evaluation, and performance regressions). Gemini explains the
evidence within those rules and picks citations from shown evidence — and in **v2**, you can
also inspect runs visually in a local Web Workbench and ask follow-up questions through a
grounded RAG chatbot. No Docker, no external database.

## How it works

### Decision & baseline resolution flow

```mermaid
flowchart LR
    Start["Load Run"] --> Base{"Baseline source"}
    Base -->|"--baseline passed"| Exp["Use explicit baseline"]
    Base -->|"run_id == pipeline__good"| Self["Self-baseline<br/>(no diff vs self)"]
    Base -->|"pipeline__good exists"| Der["Use pipeline__good"]
    Base -->|"not found"| Miss["'no baseline found'<br/>(lists what was checked)"]

    Exp --> Fail{"First failed /<br/>stalled stage?"}
    Self --> Fail
    Der --> Fail
    Miss --> Fail

    Fail -->|"No (all success)"| Slow{"duration_s &gt;= 2x<br/>baseline?"}
    Slow -->|"Yes"| SlowRep["Deterministic slowdown<br/>Confidence: Medium<br/>source: deterministic"]
    Slow -->|"No"| CleanRep["Clean / baseline report<br/>source: deterministic"]

    Fail -->|"Yes"| LLM["Gemini explains evidence<br/>(rules + retrieved chunks)"]
    LLM --> Gate{"Cause-grade<br/>evidence cited?"}
    Gate -->|"No"| Abs["Forced Abstention<br/>insufficient_evidence = true<br/>Confidence: Low / insufficient"]
    Gate -->|"Yes"| Rep["Cited Verdict<br/>High / Medium rubric<br/>source: llm"]
```

Key design decisions:

- **Deterministic backbone.** `failure_point` and `failure_status` come from the stage table.
  A model answer that disagrees is rejected and retried.
- **No silent unrelated baseline fallback.** `DEFAULT_BASELINE_RUN` is `None`. Baseline is
  derived from `<pipeline>__good` (or overridden with `--baseline`). Clean baseline runs report
  *"this run is the baseline; no failure detected."* Missing baselines report
  *"no baseline found (checked: ...)"*.
- **Closed-world citations with exact 1-based lines.** Only IDs shown in the prompt are
  accepted. Log citations point to the **actual matched line** (clue / `ERROR` / `WARN`), not
  the start of the chunk.
- **Explicit fault rules (`app/hypotheses.py`).** Every rule returns `fired`, `not_fired`
  (with reason → `## Ruled out`), or `not_checkable` (with missing data → `## Missing data`).
  `Schema drift` also inspects upstream ancestor stages (e.g., an upstream column rename).
- **Rubric confidence labels (no free float).**
  - `High`: direct error mechanism named in cited logs/error (for stall/lock claims, requires
    a baseline `duration_s` outlier ≥ 2× as corroboration; otherwise capped at `Medium`).
  - `Medium`: correlated change (`tool_version`, `config.*`, `mem_mb`, `cpu_pct`, `duration_s`
    slowdown) without direct error proof.
  - `Low / insufficient`: timing overlap only, key logs missing, or abstained.
- **Clear LLM vs deterministic boundary.** Every report header prints `Explanation source:`
  (`deterministic (no LLM called)` for `good` runs, `slow` duration-regression runs, and
  empty-evidence pre-gate abstentions; `llm (explains evidence within deterministic rules and
  gate)` otherwise).
- **Always-on `## Diff` section.** Empty diffs explicitly print
  `no differences found (checked: tool versions, config keys, env var names, resource limits, row counts, stage durations)`.
- **Persistent local embedding cache.** `CachingEmbedder` atomically saves new embeddings to
  `runs/_index/embed_cache.json` on every cache miss — persisting automatically across CLI
  runs and server restarts.
- **Secret redaction & prompt-injection hardening.** Log lines, config values, diff payloads,
  and chat responses pass through `app/redact.py` (`[REDACTED]`). Log text is treated as
  untrusted data.

## What's new in v2

- **Local Web Workbench (`app/api.py` + `web/`)**: React, Vite, TypeScript, Tailwind CSS v4,
  Framer Motion, and Phosphor Icons.
  - Scroll-animated **Homepage** (`#/`) introducing InfraMind, how it works, trust guarantees,
    and verified evaluation metrics.
  - **Diagnostic Workbench** (`#/workbench`): run rail (demo + uploaded runs), asymmetric
    verdict hero with real baseline metric delta bars, interactive pipeline timeline, full-width
    searchable log viewer, diffs, stage table, redacted config viewer, and slide-over
    **Evidence Drawer** that jumps straight to the cited 1-based log line or diff.
- **Safe custom bundle uploads (`POST /api/uploads`, `DELETE /api/uploads/{run_id}`)**:
  - Accepts `.zip` archives (with zip-slip, symlink, and 25 MB guards) or multi-file uploads.
  - Finds `run.json` even when nested multiple folders deep, validates strictly against
    `RunBundle`, and normalizes `"not_run"` downstream statuses to `"skipped"`.
  - If a `.zip` contains raw `*.log` / `*.txt` files with no `run.json`, automatically
    synthesizes a chained stage bundle so users can inspect logs immediately.
  - Stored locally under `runs/_uploads/` (gitignored).
- **Conversational RAG Chatbot (`POST /api/chat` + `Chat` tab)**:
  - Runs the full RAG loop on every follow-up question: redact → chunk → hybrid BM25 + dense
    retrieval (`RRF`) or `BM25-only` → grounded prompt with stage table, diffs, rule checks,
    retrieved chunks, and recent conversation history (last 8 turns).

```mermaid
sequenceDiagram
    actor U as User
    participant UI as ChatView (web/)
    participant API as POST /api/chat
    participant RAG as HybridIndex (BM25 + Dense RRF)
    participant LLM as Gemini
    participant Pool as EvidencePool

    U->>UI: Ask follow-up question
    UI->>API: run_id, baseline_id, message, history, mode
    API->>RAG: Chunk, redact & retrieve top-k chunks
    RAG-->>API: Relevant redacted chunks
    API->>LLM: Prompt (stage table, diffs, rules, chunks, history)
    LLM-->>API: JSON (answer, recommendation, unconfirmed, citation_ids)
    API->>Pool: Drop unknown IDs & resolve exact 1-based lines
    Pool-->>API: Verified citations
    API-->>UI: Redacted structured response
    UI-->>U: Answer + Advice + Clickable Citation Chips
```
  - **Separated prompt & schema from `explain-v1`**: returns `{ answer, recommendation,
    unconfirmed, citation_ids, citations, insufficient_evidence, retrieved_chunks, mode,
    latency_ms }`.
    - `answer`: facts about this run only (closed-world cited IDs).
    - `recommendation`: engineering advice / fix options (no citation required, never stated
      as a fact about the run).
    - `unconfirmed`: what the logs don't show and which artifact would confirm it.
    - `insufficient_evidence`: `true` only when a factual question about the run cannot be
      answered from evidence (advice questions are not refused).
  - Clickable citation chips inside assistant replies open the `EvidenceDrawer` scrolled to
    the exact cited line or diff.
- **Performance regression detection (`*_slow`)**: Clean runs marked `success` are still
  diffed against their baseline; `duration_s` regressions (≥ 2× baseline) surface in
  `## Verdict` and `## Diff` with `Confidence: Medium` and `explanation_source: deterministic`.

## Run bundle format

A bundle is a directory `runs/<run_id>/`:

- `run.json` — `run_id`, `pipeline`, `created_at` (or `started`), `config`, `stages[]` with
  `name`, `deps`, `status` (`success | failed | stalled | skipped`; `"not_run"` normalized to
  `"skipped"`), `start`, `duration_s`, `tool_version`, `error`, `config`, plus optional
  `exit_code`, `retries`, `log_file`, and eval-only `fault_label`.
- `metrics.csv` — one row per stage: `stage,cpu_pct,mem_mb,rows` (blank cell = missing
  value). Real CI bundles add a `log_lines` column.
- `logs/<stage>.log` — lines as `<timestamp> <LEVEL> <message>` (INFO/WARN/ERROR). The
  stage's `log_file` field overrides the default `logs/<stage>.log` name.

Built-in generators:

- `python -m lab.gen_runs` — 7 synthetic scenarios: `good_run`, `schema_drift_run`,
  `oom_run`, `stall_run`, `auth_run`, `version_run`, `missing_evidence_run`.
- `python -m lab.real_adapter` — real GitHub Actions fixture (`lab/real/raw/`):
  `real_fail_run` (`psf/requests`, job "urllib3 1.x", `ValueError: general_names must be a
  non-empty list`) and `real_good_run` (619 passed).

## Quick start (no Docker)

1. `pip install -r requirements.txt` (Python 3.11+; a virtualenv is fine)
2. `cp .env.example .env` and set `GEMINI_API_KEY` (defaults: `gemini-3.5-flash-lite`,
   `gemini-embedding-001`)
3. `python -m lab.gen_runs` — writes the 7 synthetic bundles into `runs/`
4. `python -m lab.real_adapter` — (optional) writes `runs/real_good_run`, `runs/real_fail_run`

### CLI

```
python -m app.cli --run oom_run --baseline good_run
python -m app.cli --run real_fail_run --baseline real_good_run
python -m app.cli --run oom_run --baseline good_run --json --out report.json
python -m app.cli --run oom_run --baseline good_run --html --out report.html
python -m app.cli --run oom_run --baseline good_run --no-dense   # BM25-only, no embeddings
```

Exit code `0` on success, `2` on user errors (unknown run, missing explicit baseline, model
output rejected after retries). `--k N` sets how many log chunks are retrieved.

### Web UI (Workbench + RAG Chatbot)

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
`GEMINI_API_KEY`. Live **Diagnose** and **Chat** require `GEMINI_API_KEY` in `.env`.

## Evaluation

`python -m evals.run_evals --delay 6` runs all 8 cases in `evals/cases.yaml` (7 synthetic
+ 1 real) under four configurations and writes `evals/results/summary.{md,json}`.
`--delay` paces live Gemini calls (free tier allows ~15 requests/min).

Results from a live Gemini run (8 cases × 4 configurations):

| mode | gate | stage acc | cause acc | abstention | false conf. | citation precision | mean latency s | approx tokens in/out |
|---|---|---|---|---|---|---|---|---|
| hybrid | on | 100% | 100% | 100% | 0% | 100% | 3.99 | 11726 / 1628 |
| bm25_only | on | 100% | 100% | 100% | 0% | 100% | 3.64 | 10685 / 1456 |
| hybrid | off | 100% | 100% | 100% | 0% | 100% | 2.62 | 11726 / 1582 |
| bm25_only | off | 100% | 100% | 100% | 0% | 100% | 2.12 | 10685 / 1479 |

```mermaid
xychart-beta
    title "Mean Analysis Latency by Configuration (seconds, live Gemini run)"
    x-axis ["hybrid / gate on", "bm25 / gate on", "hybrid / gate off", "bm25 / gate off"]
    y-axis "Latency (s)" 0 --> 5
    bar [3.99, 3.64, 2.62, 2.12]
```

Reading these honestly:

- Stage accuracy is 100% by construction — it is deterministic.
- On the live model, `missing_evidence_run` abstained on its own even with the gate off; the
  gate's effect is demonstrated with a guessing stub in tests (gate on → 0% false confidence,
  gate off → 100% false confidence).
- These scenarios are author-written, so the harness measures consistency, citation
  discipline, and abstention behavior — not general intelligence on arbitrary pipelines.

## Tests

```
python -m pytest -q          # 278 passed, 1 skipped (offline)
npm --prefix web run build   # tsc -b && vite build
```

- All Gemini / embedding / GitHub calls are mocked or injected; the single live smoke test
  runs only with `INFRAMIND_LIVE_GEMINI=1`.
- Coverage: models/config, generator, real fixture + adapter, parser/first-failure, baseline
  resolution (`<pipeline>__good` + explicit override + no-baseline message), differ,
  fault rules (`fired` / `not_fired` / `not_checkable`, upstream schema drift, paraphrased
  stall logs), redaction, chunker, auto-persisting embed cache & local vector store, hybrid
  retrieval, citation validation & exact 1-based line checks, stall duration corroboration,
  rubric confidence labels, prompt injection, reports + CLI + HTML, FastAPI API + uploads +
  RAG chat endpoint, and eval harness.

## Limits and caveats

- Input is a finished run bundle; there is no streaming or live log tailing.
- Rule-based clue patterns (`CLUE_PATTERN`, `_STALL_LOG_RE`, `_SCHEMA_LOG_RE`, `_RETRY_LOG_RE`)
  handle common phrasing (including several paraphrased stall patterns), but arbitrary
  unseen real-world log phrasing can still trigger abstention until new fixtures/patterns are
  added.
- Retrieval is per-run (the vector index is built in memory for the loaded run; only the
  content-hash embedding cache `runs/_index/embed_cache.json` persists across sessions).
- Redaction is pattern-based; bare high-entropy strings without a marker are not redacted.
- No multi-user auth, cloud deployment, or persistent cross-run vector DB yet.

## Roadmap (next / v3)

- **Cross-run incremental vector index.** Persist chunks across historical runs so new
  failures can retrieve similar past incidents.
- **Streaming / OpenObserve backend.** Tail logs from OpenObserve / Loki / OpenSearch and
  trigger analysis on alert.
- **More adapters.** Airflow / Dagster task logs, GitLab CI jobs, Kubernetes pod logs.
- **Reranking & feedback loop.** Cross-encoder/listwise reranker (`app/rerank.py`) and
  recording whether the suggested next check resolved the incident.

## Repository layout

```
app/         config, models, parser, stages, differ, hypotheses, redact, chunker, embed,
             store, retrieve, prompts, agent, report, report_html, cli, api
web/         React + Vite + TypeScript + Tailwind v4 UI (Homepage + Workbench + RAG Chat)
lab/         gen_runs.py (7 synthetic bundles), fetch_real.py + real_adapter.py + real/
evals/       cases.yaml, run_evals.py, results/summary.{md,json}
tests/       offline pytest suite (278 tests + 1 optional live smoke test)
runs/        generated bundles (runs/_uploads/ and runs/_index/ are gitignored)
docs/        local notes/plans/specs (gitignored)
```
