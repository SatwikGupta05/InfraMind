"""Secret redaction for logs, config values and diff payloads.

Everything that leaves the process (search index, LLM prompt, report) must pass
through here first. The replacement text is always ``[REDACTED]`` (URL
passwords keep the URL shape: ``scheme://user:[REDACTED]@host``).

Covered patterns
- PEM private key blocks
- credentials in URLs (``scheme://user:pass@host``)
- ``Authorization: Bearer/Basic/Token <value>`` headers
- ``key=value`` / ``key: value`` where the key is secret-ish (password, token,
  secret, api key, access key, private key, client secret, credential, ...)
  and JSON-style quoted keys/values
- secret-looking query parameters (``?access_token=...``, ``&key=...``)
- well-known token shapes: GitHub (ghp_/gho_/ghs_/ghu_/ghr_/github_pat_),
  OpenAI-style ``sk-...``, Google API ``AIza...``, AWS ``AKIA.../ASIA...``,
  Slack ``xox?-...``, JWTs ``eyJ....*.*``
- values under secret-named dict keys are replaced wholesale

Not covered (on purpose): bare high-entropy strings with no marker, because
redacting those turns ordinary logs into noise. Binaries are not handled.
"""

from __future__ import annotations

import re
from typing import Any

from app.models import DiffItem

REDACTED = "[REDACTED]"

_SECRET_KEY_WORDS = (
    "password",
    "passwd",
    "pwd",
    "secret",
    "token",
    "apikey",
    "api_key",
    "accesskey",
    "access_key",
    "privatekey",
    "private_key",
    "client_secret",
    "clientsecret",
    "credential",
    "credentials",
    "authorization",
    "auth_key",
    "authkey",
)

_SECRET_KEY_RE = re.compile(
    r"(?i)^(?:.*[_.\-])?(?:" + "|".join(_SECRET_KEY_WORDS) + r")(?:[_.\-].*)?$"
)

_PEM_RE = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----",
    re.DOTALL,
)
_URL_CRED_RE = re.compile(r"([a-zA-Z][a-zA-Z0-9+.\-]*://)([^\s/:@]+):([^\s/@]+)@")
_AUTH_HEADER_RE = re.compile(
    r"(?i)\b(Bearer|Basic|Token)(\s+)[A-Za-z0-9._~+/=\-]{8,}"
)
_KV_RE = re.compile(
    r"(?i)(['\"]?)([A-Za-z0-9_.\-]*(?:" + "|".join(_SECRET_KEY_WORDS) + r")[A-Za-z0-9_.\-]*)"
    r"\1(\s*[:=]\s*)(['\"]?)([^\s'\",;}\]&?]+)\4"
)
_QUERY_RE = re.compile(
    r"(?i)([?&](?:access_token|token|api_key|apikey|key|password|passwd|secret|sig|signature)=)"
    r"([^&\s#]+)"
)
_TOKEN_RES = [
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\b"),
]


_NON_SECRET_VALUES = {
    "true", "false", "null", "none", "yes", "no", "bearer", "basic", "token", "***"
}


def _kv_replace(match: re.Match[str]) -> str:
    key_quote, key, sep, val_quote, value = match.groups()
    if value.startswith("[REDACTED"):
        return match.group(0)
    if value.strip().lower() in _NON_SECRET_VALUES:
        # booleans ("persist-credentials: false") and auth-scheme words are not secrets
        return match.group(0)
    return f"{key_quote}{key}{key_quote}{sep}{val_quote}{REDACTED}{val_quote}"


def redact_text(text: str) -> str:
    """Return ``text`` with secrets replaced by ``[REDACTED]`` (idempotent)."""
    if not text:
        return text
    out = _PEM_RE.sub(REDACTED, text)
    out = _URL_CRED_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}:{REDACTED}@", out)
    out = _AUTH_HEADER_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}{REDACTED}", out)
    out = _KV_RE.sub(_kv_replace, out)
    out = _QUERY_RE.sub(lambda m: f"{m.group(1)}{REDACTED}", out)
    for pattern in _TOKEN_RES:
        out = pattern.sub(REDACTED, out)
    return out


def is_secret_key(key: Any) -> bool:
    """True when a dict key names a secret (password, token, api_key, ...)."""
    if not isinstance(key, str):
        return False
    return bool(_SECRET_KEY_RE.match(key))


def redact_value(value: Any) -> Any:
    """Recursively redact strings, dicts and lists."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        result: dict[Any, Any] = {}
        for key, item in value.items():
            if is_secret_key(key):
                if isinstance(item, str) and "://" in item:
                    result[key] = redact_text(item)
                elif item is None:
                    result[key] = None
                elif isinstance(item, (dict, list)):
                    result[key] = redact_value(item)
                else:
                    result[key] = REDACTED
            else:
                result[key] = redact_value(item)
        return result
    if isinstance(value, (list, tuple)):
        return [redact_value(item) for item in value]
    return value


def redact_config(config: dict[str, Any] | None) -> dict[str, Any]:
    """Redact a stage or run config dict."""
    if not config:
        return {}
    return redact_value(dict(config))


def redact_diff_item(item: DiffItem) -> DiffItem:
    """Return a copy of a DiffItem with secret values scrubbed."""
    return item.model_copy(
        update={
            "baseline": redact_value(item.baseline),
            "current": redact_value(item.current),
            "note": redact_text(item.note) if item.note else item.note,
        }
    )


def redact_diff_items(items: list[DiffItem]) -> list[DiffItem]:
    """Redact a list of DiffItems, preserving order."""
    return [redact_diff_item(item) for item in items]


def redact_lines(lines: list[str]) -> list[str]:
    """Redact a list of log lines."""
    return [redact_text(line) for line in lines]
