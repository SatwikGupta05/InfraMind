"""Refresh the real-log fixture in ``lab/real/raw/`` from the GitHub API.

This is the only network-touching part of the real-log fixture. It shells out to
``gh api`` (the GitHub CLI must be authenticated) and downloads:

    raw/fail_job.json      job metadata for the failed job
    raw/fail_urllib3.log   its log
    raw/good_job.json      job metadata for the successful baseline job
    raw/good_urllib3.log   its log

The committed raw files mean tests, evals and ``lab.real_adapter`` never need
the network.

Fixture chosen (psf/requests, workflow "Tests", job "urllib3 1.x"):
- failed job 146814255161 in run 47872166971   (2026-12-07): "Run tests" fails
  with ValueError: general_names must be a non-empty list (trustme issuing an
  empty SAN against a newer cryptography) -> exit code 2.
- good job   125416920668 in run 41486150925   (2026-11-02): same workflow, same
  job, same branch -> 619 passed.

Usage::

    python -m lab.fetch_real [--check]   # --check verifies files exist, no network
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = PROJECT_ROOT / "lab" / "real" / "raw"
MANIFEST_PATH = PROJECT_ROOT / "lab" / "real" / "manifest.json"

REPO = "psf/requests"
WORKFLOW_ID = 3526169
WORKFLOW_NAME = "Tests"
JOB_NAME = "urllib3 1.x"
FAIL_JOB_ID = 146814255161
FAIL_RUN_ID = 47872166971
GOOD_JOB_ID = 125416920668
GOOD_RUN_ID = 41486150925


def _gh_api(path: str) -> bytes:
    result = subprocess.run(
        ["gh", "api", path], capture_output=True, check=False
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"gh api {path} failed: {result.stderr.decode('utf-8', 'replace').strip()}"
        )
    return result.stdout


def fetch() -> dict[str, Any]:
    """Download the two job logs + metadata and rewrite manifest.json."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    (RAW_DIR / "fail_job.json").write_bytes(
        _gh_api(f"repos/{REPO}/actions/jobs/{FAIL_JOB_ID}")
    )
    (RAW_DIR / "fail_urllib3.log").write_bytes(
        _gh_api(f"repos/{REPO}/actions/jobs/{FAIL_JOB_ID}/logs")
    )
    (RAW_DIR / "good_job.json").write_bytes(
        _gh_api(f"repos/{REPO}/actions/jobs/{GOOD_JOB_ID}")
    )
    (RAW_DIR / "good_urllib3.log").write_bytes(
        _gh_api(f"repos/{REPO}/actions/jobs/{GOOD_JOB_ID}/logs")
    )
    manifest = {
        "source": "GitHub Actions REST API via `gh api`",
        "repo": REPO,
        "workflow": {"id": WORKFLOW_ID, "name": WORKFLOW_NAME},
        "job_name": JOB_NAME,
        "failed": {
            "job_id": FAIL_JOB_ID,
            "run_id": FAIL_RUN_ID,
            "files": ["raw/fail_job.json", "raw/fail_urllib3.log"],
            "observed_cause": (
                "Run tests fails with ValueError: general_names must be a non-empty "
                "list (trustme issuing a cert with no SAN); process exit code 2"
            ),
        },
        "baseline": {
            "job_id": GOOD_JOB_ID,
            "run_id": GOOD_RUN_ID,
            "files": ["raw/good_job.json", "raw/good_urllib3.log"],
            "observed": "same job on same branch: 619 passed, 15 skipped",
        },
        "fault_label": "real_dependency_error",
        "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def check() -> list[str]:
    """Return a list of problems with the committed fixture (empty = OK)."""
    problems: list[str] = []
    for rel in ["raw/fail_job.json", "raw/fail_urllib3.log", "raw/good_job.json",
                "raw/good_urllib3.log", "manifest.json"]:
        path = PROJECT_ROOT / "lab" / "real" / rel
        if not path.is_file() or path.stat().st_size == 0:
            problems.append(f"missing or empty: {path}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch or verify the real-log fixture")
    parser.add_argument("--check", action="store_true", help="verify files exist (no network)")
    args = parser.parse_args(argv)
    if args.check:
        problems = check()
        if problems:
            for problem in problems:
                print(problem, file=sys.stderr)
            return 1
        print("real-log fixture OK")
        return 0
    manifest = fetch()
    print(f"wrote {RAW_DIR} and {MANIFEST_PATH} (fetched_at={manifest['fetched_at']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
