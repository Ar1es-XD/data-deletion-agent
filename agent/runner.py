"""Autonomous agent loop: Perceive -> Plan -> Act -> Observe -> Reflect -> Verify."""

from __future__ import annotations

import time
from typing import Any

from agent.db import CaseStore
from agent.discovery import discover_companies, load_mailbox
from agent.llm_tasks import LLMAssistant
from agent.models import CompanyCase, DeletionRoute, Policy
from agent.planner import plan_routes
from agent.policy import apply_policy
from agent.tracker import classify_reply, prepare_authority_complaint
from agent.transport import Transport
from agent.verifier import verify_case
from demo.mock_portals import MockPortalState


def _find_grievance_route(case: CompanyCase) -> DeletionRoute | None:
    for r in case.routes:
        if r.channel == "grievance" and r.verified_domain:
            return r
    return None


def _process_company(
    case: CompanyCase,
    policy: Policy,
    transport: Transport,
    store: CaseStore,
    portal_base_url: str | None,
    portal_state: MockPortalState | None,
    llm: LLMAssistant | None = None,
) -> CompanyCase:
    """Run the act-observe-reflect-escalate-verify loop for a single company case."""
    if case.policy_decision != "delete" or not case.routes:
        return case

    max_iterations = 8
    info_replied = False

    for _ in range(max_iterations):
        if case.active_route_idx >= len(case.routes):
            case.status = "failed"
            case.notes.append("Exhausted all verified routes")
            break

        route = case.routes[case.active_route_idx]
        is_followup = case.status == "waiting" and case.followups_sent < policy.max_followups_per_company
        is_escalation = case.status in ("escalating",)
        is_info_reply = case.status == "info_requested" and not info_replied

        if is_followup:
            case.followups_sent += 1
            store.log_event(case.company_id, "escalate", "followup", f"Follow-up #{case.followups_sent} via {route.target}")
        elif is_escalation:
            grievance = _find_grievance_route(case)
            if grievance:
                route = grievance
            case.escalations_sent += 1
            store.log_event(case.company_id, "escalate", "grievance", f"Escalated to {route.target}")
        elif is_info_reply:
            info_replied = True
            store.log_event(case.company_id, "act", "info_reply", "Sent pre-approved name/email only")
        else:
            store.log_event(case.company_id, "act", "request", f"Sent deletion request via {route.channel}: {route.target}")

        reply = transport.send(
            case=case,
            route=route,
            policy=policy,
            is_followup=is_followup,
            is_escalation=is_escalation,
            is_info_reply=is_info_reply,
        )
        # Deterministic rules first. The LLM is only asked when the rules find nothing,
        # so it can never override a rule match (malicious, ID request, bounce, ...).
        outcome = classify_reply(reply)
        decided_by = ""
        if outcome == "no_useful_answer" and llm is not None and reply.get("type") == "reply":
            llm_result = llm.classify_reply(reply)
            if llm_result is not None and llm_result[0] != "no_useful_answer":
                outcome, why = llm_result
                decided_by = " [llm]"
                case.notes.append(f"LLM classified reply as '{outcome}': {why}")
        store.log_event(case.company_id, "track", f"reply:{outcome}{decided_by}", reply.get("body", "")[:160])

        if outcome == "rate_limited":
            case.status = "waiting"
            case.notes.append("Paused: daily email limit reached")
            break

        if outcome == "bounce":
            case.notes.append(f"Route {route.target} bounced; trying next route")
            case.active_route_idx += 1
            case.status = "planned"
            continue

        if outcome == "malicious":
            case.status = "flagged_malicious"
            case.notes.append("Flagged: reply contained untrusted/malicious request (password/payment/injection)")
            break

        if outcome == "id_required":
            case.status = "needs_human"
            case.notes.append("Company requested government ID; never sent automatically, marked needs_human")
            break

        if outcome == "lawful_retention":
            case.status = "lawful_retention"
            case.notes.append(f"Lawful retention noted: {reply.get('body', '')}")
            break

        if outcome == "request_for_info":
            if not info_replied:
                case.status = "info_requested"
                continue
            case.status = "needs_human"
            case.notes.append("Company asked for additional info beyond pre-approved details")
            break

        if outcome == "refusal":
            if case.escalations_sent == 0:
                case.status = "escalating"
                continue
            case.status = "refused"
            case.notes.append("Company refused deletion even after grievance escalation")
            break

        if outcome == "confirmation":
            case.status = "confirmed"
            case.confirmation_text = reply.get("body", "")
            verify_case(case, portal_base_url=portal_base_url, portal_state=portal_state)
            store.log_event(case.company_id, "verify", case.status, case.notes[-1])
            break

        # Silent or no useful answer -> follow up, then escalate, then authority complaint
        if case.followups_sent < policy.max_followups_per_company:
            case.status = "waiting"
            continue
        if case.escalations_sent == 0:
            case.status = "escalating"
            continue

        complaint = prepare_authority_complaint(case)
        case.status = "complaint_prepared"
        case.notes.append(complaint)
        store.log_event(case.company_id, "escalate", "authority_complaint", "Prepared authority complaint draft")
        break

    return case


def run_agent(
    mailbox_path: str,
    policy: Policy,
    db_path: str,
    portal_base_url: str | None = None,
    portal_state: MockPortalState | None = None,
    route_overrides: dict[str, list[dict[str, str]]] | None = None,
    llm: LLMAssistant | None = None,
) -> dict[str, Any]:
    """Execute the full 8-stage Data Deletion Agent pipeline (LLM assistance optional)."""
    start = time.monotonic()
    store = CaseStore(db_path)
    transport = Transport(portal_state=portal_state, max_emails_per_day=policy.max_emails_per_day, llm=llm)

    try:
        # Stage 1: Discover
        emails = load_mailbox(mailbox_path)
        cases = discover_companies(emails)
        texts_by_id = {m.id: f"{m.subject}\n{m.body}" for m in emails}

        # Stage 2 & 3: Policy & Plan
        for case in cases:
            store.log_event(case.company_id, "discover", "discovered", f"Accounts: {', '.join(case.account_emails)}")
            apply_policy(case, policy)
            store.log_event(case.company_id, "policy", case.policy_decision, case.policy_reason)
            if llm is not None and case.policy_decision == "delete":
                llm.check_category(case, policy, [texts_by_id[i] for i in case.source_email_ids])
                if case.policy_decision == "keep":
                    store.log_event(case.company_id, "policy", "keep [llm]", case.policy_reason)
            if case.policy_decision == "delete":
                plan_routes(case, portal_base_url=portal_base_url, route_overrides=route_overrides)
                store.log_event(case.company_id, "plan", case.status, f"{len(case.routes)} verified route(s)")
            store.upsert_case(case)

        # Stage 4-7: Act, Track, Escalate, Verify
        for case in cases:
            if time.monotonic() - start > policy.max_run_seconds:
                case.notes.append("Run time limit reached")
                store.upsert_case(case)
                break
            _process_company(
                case=case,
                policy=policy,
                transport=transport,
                store=store,
                portal_base_url=portal_base_url,
                portal_state=portal_state,
                llm=llm,
            )
            store.upsert_case(case)

        elapsed = round(time.monotonic() - start, 3)
        return {
            "total_emails": len(emails),
            "total_companies": len(cases),
            "emails_sent": transport.emails_sent_today,
            "elapsed_seconds": elapsed,
            "cases": cases,
            "llm": None if llm is None else {"backend": llm.client.name, **{k: v for k, v in vars(llm.stats).items() if k != "log"}},
        }
    finally:
        store.close()
