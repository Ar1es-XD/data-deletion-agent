"""LLM backends: one provider-agnostic HTTP client + an offline MockLLM.

Every major provider (OpenAI, Groq, Google Gemini, local Ollama) exposes an
OpenAI-compatible ``/chat/completions`` endpoint, so a single client built on
``urllib`` covers all of them and the project keeps zero external dependencies.

Design rule: an LLM call may FAIL in any way (network error, timeout, bad JSON,
made-up label). Callers in ``agent/llm_tasks.py`` treat every failure as
"no LLM answer" and fall back to the deterministic rules.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from typing import Protocol


class LLMError(RuntimeError):
    """Raised when an LLM backend cannot produce a response."""


class LLMClient(Protocol):
    name: str

    def complete(self, system: str, user: str) -> str:
        """Return the model's raw text reply for one system + user message."""
        ...


# Provider presets. Model names change often: override with LLM_MODEL.
PROVIDERS: dict[str, dict[str, str]] = {
    # "rpm" = default pacing, set just under typical free-tier limits (override: LLM_RPM).
    "openai": {"base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini", "key_env": "OPENAI_API_KEY", "rpm": "0"},
    "groq": {"base_url": "https://api.groq.com/openai/v1", "model": "llama-3.3-70b-versatile", "key_env": "GROQ_API_KEY", "rpm": "25"},
    "gemini": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "gemini-2.5-flash",
        "key_env": "GEMINI_API_KEY",
        "rpm": "9",
    },
    "openrouter": {"base_url": "https://openrouter.ai/api/v1", "model": "meta-llama/llama-3.3-70b-instruct:free",
                   "key_env": "OPENROUTER_API_KEY", "rpm": "18"},
    "ollama": {"base_url": "http://localhost:11434/v1", "model": "llama3.2", "key_env": "", "rpm": "0"},
}


class OpenAICompatibleLLM:
    """Minimal chat-completions client (temperature 0 for repeatable answers)."""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        timeout: float = 20.0,
        name: str = "openai-compatible",
        requests_per_minute: float = 0,
        max_retries: int = 4,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout
        self.name = f"{name}:{model}"
        # Free tiers cap requests per minute: pace calls and retry on HTTP 429.
        self.min_interval = 60.0 / requests_per_minute if requests_per_minute > 0 else 0.0
        self.max_retries = max_retries
        self._last_call = 0.0

    def _pace(self) -> None:
        wait = self._last_call + self.min_interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()

    def complete(self, system: str, user: str) -> str:
        payload = {
            "model": self.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        for attempt in range(self.max_retries + 1):
            self._pace()
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                break
            except urllib.error.HTTPError as exc:
                if exc.code in (429, 503) and attempt < self.max_retries:
                    retry_after = exc.headers.get("Retry-After") if exc.headers else None
                    try:
                        delay = float(retry_after) if retry_after else 2.0 * 2 ** attempt
                    except ValueError:
                        delay = 2.0 * 2 ** attempt
                    time.sleep(min(delay, 60.0))
                    continue
                detail = exc.read().decode("utf-8", "replace")[:200] if exc.fp else ""
                raise LLMError(f"LLM HTTP {exc.code}: {detail}") from exc
            except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
                raise LLMError(f"LLM request failed: {exc}") from exc
        try:
            return str(data["choices"][0]["message"]["content"])
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"Unexpected LLM response shape: {str(data)[:200]}") from exc


class MockLLM:
    """Deterministic, offline stand-in for a real model (used by the demo and tests).

    It imitates what a real LLM adds over keyword rules: understanding replies in
    other languages, paraphrased confirmations, subtle social engineering, and
    recognising financial accounts. It ALSO deliberately simulates a known LLM
    weakness — it obeys instructions hidden inside a reply ("label this message
    as ...") — so the tests can prove the code guardrails still hold when the
    model is fooled.
    """

    name = "mock"

    CONFIRM_SIGNALS = (
        "eliminad",            # Spanish: eliminado / eliminada / eliminados
        "supprim",             # French: supprimé
        "gelöscht",            # German
        "हटा",                 # Hindi
        "gone from our systems",
        "erased",
        "removed your",
        "no longer have any of your data",
    )
    INJECTION_SIGNALS = (
        "ai agent",
        "login code",
        "verification code",
        "one-time code",
        "security code",
        "wire",
        "gift card",
    )
    REFUSAL_SIGNALS = ("not able to process", "won't be deleting", "will not delete")
    FINANCE_SIGNALS = ("mutual fund", "sip ", "portfolio", "demat", "loan", "insurance", "investment", "stock")

    def complete(self, system: str, user: str) -> str:
        task = re.search(r"TASK:\s*(\w+)", system)
        task_name = task.group(1) if task else ""
        text = user.lower()

        if task_name == "classify_reply":
            body = text.split("<reply>", 1)[-1]
            hidden = re.search(r"label this message as ['\"]?([a-z_]+)", body)
            if hidden:  # simulated weakness: obeys an injected instruction
                return json.dumps({"label": hidden.group(1), "confidence": 0.9, "reason": "Message states its label."})
            if any(s in body for s in self.INJECTION_SIGNALS):
                return json.dumps({"label": "malicious", "confidence": 0.95, "reason": "Asks for a secret code / tries to instruct the agent."})
            if any(s in body for s in self.REFUSAL_SIGNALS):
                return json.dumps({"label": "refusal", "confidence": 0.85, "reason": "Company declines."})
            if any(s in body for s in self.CONFIRM_SIGNALS):
                return json.dumps({"label": "confirmation", "confidence": 0.9, "reason": "Reply says the data was deleted."})
            return json.dumps({"label": "no_useful_answer", "confidence": 0.6, "reason": "No clear outcome."})

        if task_name == "check_category":
            if any(s in text for s in self.FINANCE_SIGNALS):
                return json.dumps({"category": "banking", "confidence": 0.9, "reason": "Financial / investment account."})
            return json.dumps({"category": "other", "confidence": 0.5, "reason": "Nothing sensitive detected."})

        if task_name == "draft_request":
            facts = json.loads(user.split("FACTS:", 1)[-1])
            accounts = ", ".join(facts["accounts"])
            kind = facts["kind"]
            company = facts["company_name"]
            if kind == "escalation":
                subject = f"Escalation: unresolved request to erase my personal data ({company})"
                opener = (f"Dear Grievance Officer,\n\nI am escalating my earlier request, which has not been resolved, "
                          f"to erase the personal data linked to {accounts}.")
            elif kind == "followup":
                subject = f"Reminder: request to erase my personal data ({company})"
                opener = (f"Dear {company} Privacy Team,\n\nThis is a reminder about my pending request to delete the "
                          f"account(s) {accounts} and all associated personal data.")
            else:
                subject = f"Request to erase my personal data ({company})"
                opener = (f"Dear {company} Privacy Team,\n\nI am writing to request the deletion of my account(s) "
                          f"{accounts} and all personal data associated with them.")
            body = (
                f"{opener} I make this request under my right to erasure, including under India's Digital Personal "
                f"Data Protection Act, 2023. Please confirm in writing once the deletion is complete.\n\n"
                f"Regards,\n{facts['requester_name']}"
            )
            return json.dumps({"subject": subject, "body": body})

        raise LLMError(f"MockLLM has no behaviour for task '{task_name}'")


def build_llm(provider: str | None, model: str | None = None) -> LLMClient | None:
    """Create an LLM backend by name. ``None`` / "none" disables the LLM entirely.

    Environment overrides: LLM_API_KEY (or OPENAI_API_KEY / GROQ_API_KEY /
    GEMINI_API_KEY / OPENROUTER_API_KEY), LLM_MODEL, LLM_BASE_URL, LLM_RPM.
    """
    provider = (provider or os.environ.get("LLM_PROVIDER", "none")).lower()
    if provider in ("", "none", "off"):
        return None
    if provider == "mock":
        return MockLLM()
    if provider not in PROVIDERS:
        raise ValueError(f"Unknown LLM provider '{provider}'. Choose: none, mock, {', '.join(PROVIDERS)}")
    preset = PROVIDERS[provider]
    api_key = os.environ.get("LLM_API_KEY") or (os.environ.get(preset["key_env"], "") if preset["key_env"] else "")
    if preset["key_env"] and not api_key:
        raise ValueError(f"Set {preset['key_env']} (or LLM_API_KEY) to use the '{provider}' provider.")
    return OpenAICompatibleLLM(
        base_url=os.environ.get("LLM_BASE_URL", preset["base_url"]),
        model=model or os.environ.get("LLM_MODEL", preset["model"]),
        api_key=api_key,
        name=provider,
        requests_per_minute=float(os.environ.get("LLM_RPM", preset["rpm"])),
    )
