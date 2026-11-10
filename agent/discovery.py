"""Stage 1: Mailbox discovery, company identification, and deduplication."""

from __future__ import annotations

import json
import re
from pathlib import Path

from agent.models import CompanyCase, EmailMessage

ACCOUNT_KEYWORDS = (
    "welcome",
    "signing up",
    "account",
    "registration",
    "registered",
    "receipt",
    "invoice",
    "order #",
    "subscription",
    "profile",
    "verified",
    "trial",
    "new login",
)

CATEGORY_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("banking", ("bank", "netbanking", "statement", "onlinesbi", "hdfc")),
    ("government", ("gov", "citizen", "uidai", "passport", "tax")),
    ("college", ("university", "campus", "semester", "student portal")),
    ("shopping", ("shop", "order", "cart", "mart", "wear", "deal", "booknest")),
    ("entertainment", ("flix", "ticket", "stream", "shady", "event")),
    ("fitness", ("fit", "workout", "clean")),
    ("food", ("food", "delivered")),
    ("productivity", ("notes", "vault", "cloud", "workspace", "invoice")),
    ("travel", ("ride", "trip", "cab")),
    ("social", ("gram", "ghost", "photo")),
    ("gaming", ("gamer", "player")),
]


def load_mailbox(mailbox_path: str | Path) -> list[EmailMessage]:
    """Load emails from a local JSON mailbox file."""
    data = json.loads(Path(mailbox_path).read_text())
    return [EmailMessage(**item) for item in data.get("emails", [])]


def is_account_email(msg: EmailMessage) -> bool:
    """Return True if the email looks like a signup, welcome, or receipt email."""
    sender_local = msg.sender.split("@")[0].lower()
    text = f"{msg.subject} {msg.body}".lower()
    if any(kw in text for kw in ACCOUNT_KEYWORDS):
        # Exclude obvious non-account personal/course emails unless automated sender
        if sender_local in ("noreply", "no-reply", "support", "accounts", "billing"):
            return True
        if "account" in text or "welcome" in text or "receipt" in text or "registration" in text:
            return True
    return False


def _extract_domain(sender: str) -> str:
    return sender.split("@")[-1].strip().lower()


def _company_id_from_domain(domain: str) -> str:
    base = domain.split(".")[0]
    return re.sub(r"[^a-z0-9_]+", "_", base.lower()).strip("_")


def _infer_company_name(msg: EmailMessage, domain: str) -> str:
    # Try "Welcome to <Name>" or "at <Name>"
    m = re.search(r"(?:welcome to|joining|at|on)\s+([A-Z][A-Za-z0-9]+(?:\s+[A-Z][A-Za-z0-9]+)?)", msg.subject)
    if m:
        return m.group(1).strip()
    return domain.split(".")[0].capitalize()


def _infer_category(domain: str, text: str) -> str:
    if ".edu" in domain.lower():
        return "college"
    combined = f"{domain} {text}".lower()
    # Explicit ambiguous / unclear check: e.g., mentions both wallet/credits and rewards
    if "mystery" in combined or ("wallet" in combined and "credit" in combined):
        return "unclear"
    for category, keywords in CATEGORY_RULES:
        if any(kw in combined for kw in keywords):
            return category
    return "unclear"


def discover_companies(emails: list[EmailMessage]) -> list[CompanyCase]:
    """Scan mailbox emails, identify companies, and merge duplicate accounts."""
    grouped: dict[str, dict[str, object]] = {}

    for msg in emails:
        if not is_account_email(msg):
            continue
        domain = _extract_domain(msg.sender)
        if domain not in grouped:
            grouped[domain] = {
                "domain": domain,
                "name": _infer_company_name(msg, domain),
                "texts": [],
                "account_emails": set(),
                "email_ids": [],
            }
        entry = grouped[domain]
        entry["texts"].append(f"{msg.subject} {msg.body}")  # type: ignore[attr-defined]
        entry["account_emails"].add(msg.recipient.lower())  # type: ignore[attr-defined]
        entry["email_ids"].append(msg.id)  # type: ignore[attr-defined]

    cases: list[CompanyCase] = []
    for domain, entry in sorted(grouped.items()):
        combined_text = " ".join(entry["texts"])  # type: ignore[arg-type]
        category = _infer_category(domain, combined_text)
        cid = _company_id_from_domain(domain)
        cases.append(
            CompanyCase(
                company_id=cid,
                company_name=str(entry["name"]),
                primary_domain=domain,
                category=category,
                account_emails=sorted(entry["account_emails"]),  # type: ignore[arg-type]
                source_email_ids=list(entry["email_ids"]),  # type: ignore[arg-type]
                policy_decision="pending",
                policy_reason="",
                status="discovered",
            )
        )
    return cases
