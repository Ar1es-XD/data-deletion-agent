"""Stage 7: Independent verifier checking written confirmation AND account existence."""

from __future__ import annotations

import json
import urllib.request

from agent.models import CompanyCase
from demo.mock_portals import MockPortalState


def verify_case(
    case: CompanyCase,
    portal_base_url: str | None = None,
    portal_state: MockPortalState | None = None,
) -> CompanyCase:
    """Independently verify that a confirmed deletion actually removed the account."""
    if case.status != "confirmed":
        return case

    has_written_confirmation = bool(case.confirmation_text and case.confirmation_text.strip())
    account_exists: bool | None = None

    if portal_base_url:
        email = case.account_emails[0] if case.account_emails else ""
        url = f"{portal_base_url.rstrip('/')}/portal/{case.company_id}/account-check?email={email}"
        with urllib.request.urlopen(url, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            account_exists = bool(data.get("account_exists", True))
    elif portal_state is not None:
        with portal_state.lock:
            account_exists = portal_state.active_accounts.get(case.company_id, True)

    if has_written_confirmation and account_exists is False:
        case.status = "verified"
        case.notes.append("Verified: written confirmation received and account no longer exists")
    else:
        case.status = "unverified"
        case.notes.append(
            "Unverified: confirmation received, but account check still shows active or unconfirmed"
        )
    return case
