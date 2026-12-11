# InfraMind

Given a failed pipeline run and a known-good run of the same pipeline, find the first stage that diverged and explain why.

Stages and details: see docs/inframind-stages.md and docs/inframind-project.md.

## Quick start
1. cp .env.example .env and fill in the values
2. docker compose up -d
3. pip install -r requirements.txt
4. python -m lab.inject_failures   (records the good run and 4 failed runs)
