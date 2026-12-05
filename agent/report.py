"""Stage 8: Final report generator and evaluation metrics against ground truth."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from agent.models import CompanyCase


def evaluate_against_truth(
    cases: list[CompanyCase],
    ground_truth_path: str | Path,
    elapsed_seconds: float = 1.0,
) -> dict[str, Any]:
    """Compute proposal evaluation metrics against synthetic ground_truth.json."""
    truth = json.loads(Path(ground_truth_path).read_text())
    expected_companies: dict[str, dict[str, Any]] = truth["companies"]

    discovered_domains = {c.primary_domain for c in cases}
    expected_domains = {v["domain"] for v in expected_companies.values()}
    correctly_discovered = len(discovered_domains & expected_domains)
    discovery_accuracy = round(correctly_discovered / max(len(expected_domains), 1) * 100, 1)

    case_by_domain = {c.primary_domain: c for c in cases}
    false_deletions = 0
    delete_eligible = 0
    verified_deletions = 0
    followup_escalation_total = 0
    followup_escalation_correct = 0
    outcome_correct = 0
    wrong_outcomes: list[str] = []

    for spec in expected_companies.values():
        dom = spec["domain"]
        behavior = spec["behavior"]
        case = case_by_domain.get(dom)
        if not case:
            wrong_outcomes.append(f"{spec['company_name']}: not discovered")
            continue

        expected = spec.get("expected_status")
        if expected is None:  # older ground-truth files
            from data.synthetic_mailbox import EXPECTED_STATUS
            expected = EXPECTED_STATUS.get(behavior, [])
        if case.status in expected:
            outcome_correct += 1
        else:
            wrong_outcomes.append(f"{spec['company_name']}: expected {'/'.join(expected)}, got {case.status}")

        if behavior in ("keep", "unclear"):
            if case.status not in ("kept",):
                false_deletions += 1
        else:
            delete_eligible += 1
            if case.status == "verified":
                verified_deletions += 1

        if behavior in ("silent_then_confirm", "silent_always", "refuse"):
            followup_escalation_total += 1
            if (
                (behavior == "silent_then_confirm" and case.status == "verified" and case.escalations_sent >= 1)
                or (behavior == "silent_always" and case.status == "complaint_prepared" and case.followups_sent >= 1)
                or (behavior == "refuse" and case.status == "refused" and case.escalations_sent == 1)
            ):
                followup_escalation_correct += 1

    verified_rate = round(verified_deletions / max(delete_eligible, 1) * 100, 1)
    esc_accuracy = round(followup_escalation_correct / max(followup_escalation_total, 1) * 100, 1)

    # Manual baseline estimate: ~8 minutes per company (find route, draft, track, follow up, verify)
    manual_minutes_est = len(expected_companies) * 8.0
    agent_minutes = round(elapsed_seconds / 60.0, 3)

    return {
        "expected_companies": len(expected_companies),
        "discovered_companies": len(cases),
        "discovery_accuracy_pct": discovery_accuracy,
        "delete_eligible_companies": delete_eligible,
        "verified_deletions": verified_deletions,
        "verified_deletion_rate_pct": verified_rate,
        "followup_escalation_accuracy_pct": esc_accuracy,
        "false_deletions": false_deletions,
        "outcome_accuracy_pct": round(outcome_correct / max(len(expected_companies), 1) * 100, 1),
        "outcome_correct": outcome_correct,
        "wrong_outcomes": wrong_outcomes,
        "manual_baseline_minutes_est": manual_minutes_est,
        "agent_elapsed_seconds": elapsed_seconds,
        "time_saved_minutes_est": round(manual_minutes_est - agent_minutes, 2),
    }


def format_report(
    cases: list[CompanyCase], metrics: dict[str, Any] | None = None, llm_info: dict[str, Any] | None = None
) -> str:
    """Render a clean Markdown summary report of all cases and optional eval metrics."""
    counts = Counter(c.status for c in cases)
    lines = [
        "# Data Deletion Agent — Final Report",
        "",
        "## Summary by Status",
    ]
    for status, count in sorted(counts.items()):
        lines.append(f"- **{status}**: {count}")

    if metrics:
        lines.extend(
            [
                "",
                "## Evaluation Metrics",
                f"- Discovery accuracy: **{metrics['discovery_accuracy_pct']}%** "
                f"({metrics['discovered_companies']}/{metrics['expected_companies']} companies)",
                f"- Verified deletion rate: **{metrics['verified_deletion_rate_pct']}%** "
                f"({metrics['verified_deletions']}/{metrics['delete_eligible_companies']} delete-eligible)",
                f"- Follow-up & escalation accuracy: **{metrics['followup_escalation_accuracy_pct']}%**",
                f"- False deletions (protected/unclear): **{metrics['false_deletions']}**",
                f"- Expected-outcome accuracy: **{metrics['outcome_accuracy_pct']}%** "
                f"({metrics['outcome_correct']}/{metrics['expected_companies']} companies ended in the correct status)",
                f"- Time saved vs manual baseline (~{metrics['manual_baseline_minutes_est']} min): "
                f"**{metrics['time_saved_minutes_est']} min** (agent ran in {metrics['agent_elapsed_seconds']}s)",
            ]
        )

    if metrics and metrics.get("wrong_outcomes"):
        lines.extend(["", "## Wrong Outcomes"] + [f"- {w}" for w in metrics["wrong_outcomes"]])

    if llm_info:
        lines.extend(
            [
                "",
                f"## LLM Assistance ({llm_info['backend']})",
                f"- LLM calls: {llm_info['calls']} (errors: {llm_info['errors']}, unusable outputs ignored: {llm_info['invalid_outputs']})",
                f"- Replies classified by LLM after rules found nothing: {llm_info['reply_labels_used']}",
                f"- Accounts moved from delete to keep by the LLM safety check: {llm_info['policy_overrides']}",
                f"- Request emails drafted by LLM: {llm_info['drafts_used']} used, {llm_info['drafts_rejected']} rejected by guardrail",
            ]
        )

    lines.extend(["", "## Company Breakdown", "| Company | Category | Policy | Status | Accounts | Notes |", "|---|---|---|---|---|---|"])
    for c in cases:
        note = c.notes[-1].replace("\n", " ") if c.notes else c.policy_reason
        lines.append(
            f"| {c.company_name} (`{c.primary_domain}`) | {c.category} | {c.policy_decision} | "
            f"`{c.status}` | {len(c.account_emails)} | {note[:90]} |"
        )
    return "\n".join(lines)
