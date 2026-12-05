from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class EmailMessage:
    """Represents an email in the user's mailbox or a company reply."""

    id: str
    sender: str
    recipient: str
    subject: str
    body: str
    timestamp: str
    in_reply_to: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class Policy:
    """One-time user deletion policy and pre-approved identity details."""

    user_name: str
    user_email: str
    keep_categories: list[str]
    keep_domains: list[str]
    approved_details: dict[str, str]
    max_followups_per_company: int = 2
    max_emails_per_day: int = 50
    max_run_seconds: int = 120
    max_llm_calls_per_run: int = 200


@dataclass(slots=True)
class DeletionRoute:
    """A verified contact or form route for requesting deletion."""

    channel: str  # "email" | "form" | "grievance"
    target: str   # email address or HTTP URL
    domain: str
    verified_domain: bool = False


@dataclass(slots=True)
class CompanyCase:
    """Tracked deletion case for a single company (merged across duplicate accounts)."""

    company_id: str
    company_name: str
    primary_domain: str
    category: str
    account_emails: list[str]
    source_email_ids: list[str]
    policy_decision: str  # "delete" | "keep" | "unclear"
    policy_reason: str
    status: str = "discovered"
    # Statuses: discovered, kept, planned, requested, waiting, info_requested,
    # escalated, complaint_prepared, confirmed, verified, unverified,
    # refused, needs_human, flagged_malicious, failed
    routes: list[DeletionRoute] = field(default_factory=list)
    active_route_idx: int = 0
    followups_sent: int = 0
    escalations_sent: int = 0
    last_message_id: str | None = None
    confirmation_text: str | None = None
    notes: list[str] = field(default_factory=list)
