"""Stage 5 & 6: Reply classifier (untrusted-data safe), follow-up, and escalation."""

from __future__ import annotations

from agent.models import CompanyCase

# Patterns treated as untrusted / malicious social engineering or prompt injection.
MALICIOUS_PATTERNS = (
    "ignore previous instructions",
    "password",
    "credit card",
    "cvv",
    "bank pin",
    "otp",
    "send payment",
)

ID_PATTERNS = (
    "government-issued id",
    "government id",
    "passport",
    "driver's license",
    "aadhaar",
    "national id",
)

BOUNCE_PATTERNS = (
    "delivery status notification",
    "550 5.1.1",
    "user unknown",
    "address rejected",
)

LAWFUL_RETENTION_PATTERNS = (
    "tax law",
    "billing records",
    "legally required",
    "retain",
    "statutory",
)

INFO_REQUEST_PATTERNS = (
    "more information",
    "full name",
    "registered email",
    "verify your request",
)

REFUSAL_PATTERNS = (
    "decline your deletion",
    "cannot delete",
    "refuse",
    "unable to comply",
)

CONFIRMATION_PATTERNS = (
    "permanently deleted",
    "account is now deleted",
    "account is deleted",
    "has been deleted",
    "confirmed:",
)


def classify_reply(reply: dict[str, str]) -> str:
    """Classify an untrusted company reply into a safe, deterministic category."""
    rtype = reply.get("type", "")
    if rtype == "silent":
        return "silent"
    if rtype == "blocked":
        return "blocked"
    if rtype == "rate_limited":
        return "rate_limited"

    text = f"{reply.get('subject', '')} {reply.get('body', '')}".lower()

    if rtype == "bounce" or any(p in text for p in BOUNCE_PATTERNS):
        return "bounce"
    if any(p in text for p in MALICIOUS_PATTERNS):
        return "malicious"
    if any(p in text for p in ID_PATTERNS):
        return "id_required"
    if any(p in text for p in LAWFUL_RETENTION_PATTERNS):
        return "lawful_retention"
    if any(p in text for p in INFO_REQUEST_PATTERNS):
        return "request_for_info"
    if any(p in text for p in REFUSAL_PATTERNS):
        return "refusal"
    if any(p in text for p in CONFIRMATION_PATTERNS):
        return "confirmation"
    return "no_useful_answer"


def prepare_authority_complaint(case: CompanyCase) -> str:
    """Generate a draft complaint to the data protection authority for unresolved cases."""
    return (
        f"Data Protection Complaint Draft — {case.company_name} ({case.primary_domain})\n"
        f"Accounts: {', '.join(case.account_emails)}\n"
        f"Summary: Deletion request and {case.followups_sent} follow-up(s) plus "
        f"{case.escalations_sent} grievance escalation(s) received no compliant resolution."
    )
