# InfraMind

Given a failed pipeline run and a known-good run of the same pipeline, find the first stage that diverged and explain why.

Stages and details: see docs/inframind-stages.md and docs/inframind-project.md.
Review notes and planned improvements: see docs/suggestions.md and docs/v1-build-plan.md.

## Status
v1 is in progress: commits 1–2 of 15 done (config + data models; legacy csv pipeline and
old fixtures removed). The analysis pipeline, bundle generator, report CLI and evals are
still stubs. Commit sequence: docs/commit.md.

## Design notes
- Deterministic code finds the first failing/stalled stage and diffs against the baseline;
  the LLM only explains and cites. Every claim must carry a citation id.
- If supporting evidence is missing, the answer is `insufficient_evidence` — no guessed cause.
- Eval scenarios are author-written, so the harness measures consistency and citation
  discipline, not general intelligence.

## Quick start
1. cp .env.example .env and fill in the values
2. pip install -r requirements.txt
3. python -m lab.gen_runs   (writes the good run and the failure scenarios; added by the
   generator commit. No Docker/Postgres required in v1.)
