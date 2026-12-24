"""Tests for secret redaction (app/redact.py)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app import differ, parser, redact
from app.models import DiffItem
from lab import gen_runs, real_adapter

GITHUB_TOKEN = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
OPENAI_KEY = "sk-" + "proj-abcdefghijklmnop1234567890"
GOOGLE_KEY = "AIza" + "SyAbCdEfGhIjKlMnOpQrStUvWxYz0123456"
AWS_KEY = "AKIA" + "ABCDEFGHIJKLMNOP"
SLACK_TOKEN = "xoxb-" + "123456789012-abcdefghijklmnop"
JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV"


@pytest.fixture(scope="module")
def runs_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    target = tmp_path_factory.mktemp("runs")
    gen_runs.generate_all(target)
    real_adapter.generate_all(real_adapter.DEFAULT_RAW_DIR, target)
    return target


@pytest.mark.parametrize(
    "secret",
    [GITHUB_TOKEN, OPENAI_KEY, GOOGLE_KEY, AWS_KEY, SLACK_TOKEN, JWT],
)
def test_token_shapes_are_redacted(secret: str) -> None:
    out = redact.redact_text(f"using credential {secret} for request")
    assert secret not in out
    assert redact.REDACTED in out
    assert out.startswith("using credential ") and out.endswith(" for request")


def test_url_credentials_are_redacted() -> None:
    line = "connecting to postgresql://loader:hunter2@db.internal:5432/orders"
    out = redact.redact_text(line)
    assert out == "connecting to postgresql://loader:[REDACTED]@db.internal:5432/orders"


def test_key_value_forms_are_redacted() -> None:
    assert redact.redact_text("password=supersecret") == "password=[REDACTED]"
    assert redact.redact_text("token: abc.def.ghi") == "token: [REDACTED]"
    assert redact.redact_text('api_key="xyz123"') == 'api_key="[REDACTED]"'
    assert redact.redact_text('{"client_secret": "s3cr3t", "host": "db"}') == (
        '{"client_secret": "[REDACTED]", "host": "db"}'
    )
    out = redact.redact_text("DB_PASSWORD=hunter2 host=db")
    assert "hunter2" not in out and "host=db" in out


def test_authorization_headers_are_redacted() -> None:
    assert redact.redact_text("Authorization: Bearer abcdef1234567890") == (
        "Authorization: Bearer [REDACTED]"
    )
    assert redact.redact_text("Authorization: Basic dXNlcjpwYXNzd29yZA==") == (
        "Authorization: Basic [REDACTED]"
    )


def test_query_parameters_are_redacted() -> None:
    out = redact.redact_text("GET https://api.example.com/v1?access_token=abc123&page=2")
    assert out == "GET https://api.example.com/v1?access_token=[REDACTED]&page=2"


def test_pem_private_key_block_is_redacted() -> None:
    pem = (
        "-----BEGIN RSA PRIVATE KEY-----\n"
        "MIIEowIBAAKCAQEA1234567890abcdef\n"
        "-----END RSA PRIVATE KEY-----"
    )
    out = redact.redact_text(f"key is:\n{pem}\ndone")
    assert "MIIEowIBAAKCAQEA" not in out
    assert out == "key is:\n[REDACTED]\ndone"


def test_ordinary_log_lines_are_untouched() -> None:
    lines = [
        "FATAL: password authentication failed for user \"loader\"",
        "HTTP 401 Unauthorized from db.internal:5432",
        "read 50000 rows from orders.csv",
        "process killed by the kernel OOM killer: exit code 137",
        "still waiting for lock on table orders after 900s, no progress",
        "ValueError: general_names must be a non-empty list",
    ]
    for line in lines:
        assert redact.redact_text(line) == line


def test_redaction_is_idempotent() -> None:
    messy = f"password=hunter2 url=postgresql://u:p@h/db token {GITHUB_TOKEN} key={OPENAI_KEY}"
    once = redact.redact_text(messy)
    assert redact.redact_text(once) == once


def test_redact_value_walks_dicts_and_lists() -> None:
    config = {
        "host": "db.internal",
        "password": "hunter2",
        "nested": {"api_key": "abc", "rows": 10},
        "dsn": "postgresql://loader:hunter2@db.internal:5432/orders",
        "list": ["ok", "token=abc123", 5, None],
        "password_ref": None,
    }
    out = redact.redact_value(config)
    assert out["host"] == "db.internal"
    assert out["password"] == redact.REDACTED
    assert out["nested"] == {"api_key": redact.REDACTED, "rows": 10}
    assert out["dsn"] == "postgresql://loader:[REDACTED]@db.internal:5432/orders"
    assert out["list"] == ["ok", "token=[REDACTED]", 5, None]
    assert out["password_ref"] is None
    assert "hunter2" not in str(out)


def test_is_secret_key() -> None:
    for key in ["password", "db_password", "api_key", "apiKey", "access_token", "client_secret",
                "Authorization", "credentials"]:
        assert redact.is_secret_key(key), key
    for key in ["host", "table", "rows", "pipeline", "pythonLocation"]:
        assert not redact.is_secret_key(key), key


def test_diff_item_payload_is_redacted(runs_dir: Path) -> None:
    current = parser.load_run(runs_dir / "auth_run")
    base = parser.load_run(runs_dir / "good_run")
    items = differ.diff_runs(current, base)
    dsn_item = next(i for i in items if i.field == "config.dsn")
    assert "hunter2" in str(dsn_item.current)  # raw diff still carries it
    redacted = redact.redact_diff_item(dsn_item)
    assert "hunter2" not in str(redacted.current)
    assert "hunter2" not in str(redacted.baseline)
    assert redacted.field == dsn_item.field and redacted.stage == dsn_item.stage
    assert redacted.severity == dsn_item.severity
    # other fields are untouched
    status = next(i for i in items if i.field == "status")
    assert redact.redact_diff_item(status) == status


def test_redact_diff_items_cleans_whole_list(runs_dir: Path) -> None:
    items = differ.diff_runs(parser.load_run(runs_dir / "auth_run"),
                             parser.load_run(runs_dir / "good_run"))
    cleaned = redact.redact_diff_items(items)
    assert len(cleaned) == len(items)
    assert all("hunter2" not in str(i.baseline) + str(i.current) + str(i.note) for i in cleaned)


def test_auth_run_logs_are_scrubbed_and_other_runs_untouched(runs_dir: Path) -> None:
    # good_run and the real bundles contain no secrets: redaction must be a no-op
    for run_id in ("good_run", "real_good_run", "real_fail_run", "oom_run", "stall_run"):
        parsed = parser.load_run(runs_dir / run_id)
        for stage in parsed.stage_names:
            for line in parsed.lines(stage):
                assert redact.redact_text(line.raw) == line.raw, (run_id, stage, line.raw)
    # auth_run: only the planted secret lines change
    parsed = parser.load_run(runs_dir / "auth_run")
    changed = []
    for line in parsed.lines("load"):
        new = redact.redact_text(line.raw)
        if new != line.raw:
            changed.append((line.raw, new))
    assert len(changed) == 1
    raw, new = changed[0]
    assert "hunter2" in raw and "hunter2" not in new
    assert new == (
        "2026-01-15T02:02:51.100Z INFO  connecting to "
        "postgresql://loader:[REDACTED]@db.internal:5432/orders"
    )


def test_redact_config_and_lines_helpers() -> None:
    assert redact.redact_config({"password": "x", "host": "h"}) == {
        "password": redact.REDACTED,
        "host": "h",
    }
    assert redact.redact_config(None) == {}
    assert redact.redact_lines(["token=abc", "ok"]) == ["token=[REDACTED]", "ok"]


def test_diff_item_model_copy_does_not_mutate_original() -> None:
    item = DiffItem(stage="load", field="config.dsn", baseline=None,
                    current={"dsn": "postgresql://u:p@h/db"}, severity="warning")
    redacted = redact.redact_diff_item(item)
    assert item.current == {"dsn": "postgresql://u:p@h/db"}
    assert redacted.current == {"dsn": "postgresql://u:[REDACTED]@h/db"}
