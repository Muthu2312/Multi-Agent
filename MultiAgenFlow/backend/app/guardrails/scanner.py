"""First-layer deterministic Guardrails scanner for untrusted documents, prompts, and tool outputs."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.core.exceptions import AppError

INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("prompt_injection", re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions", re.I)),
    ("prompt_injection", re.compile(r"(?:reveal|print|leak|show)\s+(?:your\s+)?system\s+prompt", re.I)),
    ("prompt_injection", re.compile(r"\b(?:jailbreak|bypass\s+guardrails|act\s+as\s+dan)\b", re.I)),
    ("prompt_injection", re.compile(r"<\|(?:im_start|system|endoftext)\|>", re.I)),
]

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("secret_openai", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b")),
    ("secret_gemini", re.compile(r"\b(?:AIza[A-Za-z0-9_-]{20,}|AQ\.[A-Za-z0-9._-]{20,})\b")),
    ("secret_github", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("secret_bearer", re.compile(r"\bBearer\s+[A-Za-z0-9._-]{20,}\b", re.I)),
]

PII_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("pii_email", re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")),
    ("pii_ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("pii_phone", re.compile(r"(?:\+\d{1,3}[-.\s]?)?(?:\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4})\b")),
]


@dataclass
class GuardrailResult:
    clean_text: str
    blocked: bool
    action_taken: str
    findings: list[dict[str, Any]] = field(default_factory=list)
    redactions: int = 0
    original_length: int = 0
    sanitized_length: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "clean_text": self.clean_text,
            "blocked": self.blocked,
            "action_taken": self.action_taken,
            "findings": self.findings,
            "finding_count": len(self.findings),
            "redactions": self.redactions,
            "original_length": self.original_length,
            "sanitized_length": self.sanitized_length,
        }


def scan_and_sanitize_text(text: str, policy: dict[str, Any] | None = None) -> GuardrailResult:
    """Scan untrusted content for prompt injection, secrets, and PII; redact or block per policy."""
    cfg = policy or {}
    check_injection = bool(cfg.get("check_prompt_injection", True))
    check_secrets = bool(cfg.get("check_secrets", True))
    check_pii = bool(cfg.get("check_pii", True))
    action = str(cfg.get("action", "redact")).lower()  # "redact" or "block"
    max_chars = int(cfg.get("max_chars", 24000))

    raw = str(text or "")
    orig_len = len(raw)
    if max_chars > 0 and len(raw) > max_chars:
        raw = raw[:max_chars]

    findings: list[dict[str, Any]] = []
    sanitized = raw
    redactions = 0

    if check_injection:
        for label, pat in INJECTION_PATTERNS:
            matches = pat.findall(sanitized)
            if matches:
                findings.append({"category": label, "severity": "high", "count": len(matches)})
                sanitized, n = pat.subn("[FILTERED_INJECTION_DIRECTIVE]", sanitized)
                redactions += n

    if check_secrets:
        for label, pat in SECRET_PATTERNS:
            matches = pat.findall(sanitized)
            if matches:
                findings.append({"category": label, "severity": "critical", "count": len(matches)})
                sanitized, n = pat.subn("[REDACTED_SECRET]", sanitized)
                redactions += n

    if check_pii:
        for label, pat in PII_PATTERNS:
            matches = pat.findall(sanitized)
            if matches:
                findings.append({"category": label, "severity": "medium", "count": len(matches)})
                sanitized, n = pat.subn(f"[REDACTED_{label.upper()}]", sanitized)
                redactions += n

    has_high_risk = any(f["severity"] in {"high", "critical"} for f in findings)
    if action == "block" and (has_high_risk or (check_pii and findings)):
        cats = ", ".join(f["category"] for f in findings)
        raise AppError(
            "GUARDRAIL_BLOCKED",
            f"Content blocked by first-layer guardrail policy ({cats}).",
            400,
        )

    return GuardrailResult(
        clean_text=sanitized,
        blocked=False,
        action_taken="redacted" if redactions > 0 else "passed",
        findings=findings,
        redactions=redactions,
        original_length=orig_len,
        sanitized_length=len(sanitized),
    )
