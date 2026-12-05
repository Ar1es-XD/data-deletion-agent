"""Stage 4: Request templates and transport (email + HTTP form submission)."""

from __future__ import annotations

import json
import urllib.request
from typing import Any

from agent.llm_tasks import LLMAssistant
from agent.models import CompanyCase, DeletionRoute, Policy
from demo.mock_portals import MockPortalState


def build_deletion_request_body(
    case: CompanyCase,
    policy: Policy,
    is_followup: bool = False,
    is_escalation: bool = False,
    is_info_reply: bool = False,
) -> tuple[str, str]:
    """Build subject and body for a deletion request, follow-up, escalation, or info reply."""
    accounts_str = ", ".join(case.account_emails)
    if is_info_reply:
        subject = f"Re: Data Deletion Request - {case.company_name}"
        body = (
            f"Hello {case.company_name} Privacy Team,\n\n"
            f"Here are the pre-approved account details to verify my request:\n"
            f"- Name: {policy.approved_details.get('name', policy.user_name)}\n"
            f"- Registered email(s): {accounts_str}\n\n"
            f"Please proceed with deleting my account and personal data."
        )
        return subject, body

    if is_escalation:
        subject = f"ESCALATION: Unresolved Data Deletion Request ({case.company_name})"
        body = (
            f"Dear {case.company_name} Grievance Officer,\n\n"
            f"I previously requested deletion of my personal data for account(s): {accounts_str}. "
            f"This request has not been resolved. Please confirm erasure of all personal data."
        )
        return subject, body

    if is_followup:
        subject = f"Follow-up: Data Deletion Request ({case.company_name})"
        body = (
            f"Hello {case.company_name} Team,\n\n"
            f"Following up on my data deletion request for account(s): {accounts_str}. "
            f"Please confirm once the data has been erased."
        )
        return subject, body

    subject = f"Data Deletion Request - {case.company_name}"
    body = (
        f"Hello {case.company_name} Privacy Team,\n\n"
        f"Please delete my account(s) ({accounts_str}) and all associated personal data "
        f"under applicable data protection rights.\n\n"
        f"Requester: {policy.user_name}"
    )
    return subject, body


class Transport:
    """Dispatches deletion requests over email (mock responder) or HTTP web forms."""

    def __init__(
        self,
        portal_state: MockPortalState | None = None,
        max_emails_per_day: int = 50,
        llm: LLMAssistant | None = None,
    ) -> None:
        self.portal_state = portal_state
        self.max_emails_per_day = max_emails_per_day
        self.emails_sent_today = 0
        self.llm = llm
        self._draft_cache: dict[tuple[str, str], tuple[str, str] | None] = {}

    def _compose(
        self, case: CompanyCase, policy: Policy, is_followup: bool, is_escalation: bool, is_info_reply: bool
    ) -> tuple[str, str]:
        """Use an LLM draft when available and safe; otherwise the fixed template.

        The info reply (which shares identity details) is always the fixed template.
        """
        if self.llm is not None and not is_info_reply:
            kind = "escalation" if is_escalation else "followup" if is_followup else "request"
            key = (case.company_id, kind)
            if key not in self._draft_cache:
                self._draft_cache[key] = self.llm.draft_request(case, policy, kind)
            if self._draft_cache[key] is not None:
                return self._draft_cache[key]  # type: ignore[return-value]
        return build_deletion_request_body(
            case, policy, is_followup=is_followup, is_escalation=is_escalation, is_info_reply=is_info_reply
        )

    def send(
        self,
        case: CompanyCase,
        route: DeletionRoute,
        policy: Policy,
        is_followup: bool = False,
        is_escalation: bool = False,
        is_info_reply: bool = False,
    ) -> dict[str, Any]:
        """Send a request via the given verified route and return the response payload."""
        if not route.verified_domain:
            return {"type": "blocked", "reason": "unverified_domain"}

        if route.channel in ("email", "grievance"):
            if self.emails_sent_today >= self.max_emails_per_day:
                return {"type": "rate_limited", "reason": "max_emails_per_day reached"}
            self.emails_sent_today += 1

        subject, body = self._compose(case, policy, is_followup, is_escalation, is_info_reply)

        if route.channel == "form":
            payload = json.dumps(
                {
                    "company_id": case.company_id,
                    "accounts": case.account_emails,
                    "name": policy.user_name,
                    "subject": subject,
                    "body": body,
                }
            ).encode("utf-8")
            req = urllib.request.Request(
                route.target,
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                return json.loads(resp.read().decode("utf-8"))

        # Email / grievance channel via local mock responder
        if self.portal_state is None:
            return {"type": "silent", "sender": "", "subject": "", "body": ""}

        return self.portal_state.handle_request(
            company_id=case.company_id,
            channel=route.channel,
            target=route.target,
            body=body,
            is_followup=is_followup,
            is_escalation=is_escalation,
            is_info_reply=is_info_reply,
        )
