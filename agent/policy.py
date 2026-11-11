"""Stage 2: Policy engine (keep / delete / unclear gate)."""

from __future__ import annotations

import json
from pathlib import Path

from agent.models import CompanyCase, Policy


def load_policy(policy_path: str | Path) -> Policy:
    """Load the user's one-time deletion policy."""
    data = json.loads(Path(policy_path).read_text())
    return Policy(**data)


def apply_policy(case: CompanyCase, policy: Policy) -> CompanyCase:
    """Decide whether to delete or keep an account. Unclear cases are kept and logged."""
    domain = case.primary_domain.lower()
    category = case.category.lower()

    if any(domain == kd.lower() or domain.endswith("." + kd.lower()) for kd in policy.keep_domains):
        case.policy_decision = "keep"
        case.policy_reason = f"Domain {domain} matches protected keep_domains"
        case.status = "kept"
        return case

    if category in {c.lower() for c in policy.keep_categories}:
        case.policy_decision = "keep"
        case.policy_reason = f"Category '{category}' is protected by keep_categories"
        case.status = "kept"
        return case

    if category == "unclear":
        case.policy_decision = "unclear"
        case.policy_reason = "Unclear account category; kept and logged per safety policy"
        case.status = "kept"
        return case

    case.policy_decision = "delete"
    case.policy_reason = f"Category '{category}' is eligible for deletion"
    return case
