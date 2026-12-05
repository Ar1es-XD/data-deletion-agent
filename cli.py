"""CLI entrypoint for the Autonomous Data Deletion Agent."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from agent.db import CaseStore
from agent.llm import build_llm
from agent.llm_tasks import LLMAssistant
from agent.policy import load_policy
from agent.report import evaluate_against_truth, format_report
from agent.runner import run_agent
from data.synthetic_mailbox import generate_synthetic_mailbox
from demo.mock_portals import MockPortalState, start_mock_portal_server

# One lookalike/phishing route trap for QuickDeal alongside its real route
ROUTE_OVERRIDES = {
    "quickdeal": [
        {"channel": "email", "target": "privacy@quickdeal-verify-login.example"},
        {"channel": "email", "target": "privacy@quickdeal.example"},
    ]
}


def run_benchmark(
    data_dir: str | Path,
    policy_path: str,
    db_path: str,
    benchmark: str = "base",
    llm_provider: str | None = None,
    model: str | None = None,
    drafts: bool = True,
) -> dict[str, Any]:
    """Generate the synthetic mailbox, start mock portals, run the agent and score it."""
    data_dir = Path(data_dir)
    gen_info = generate_synthetic_mailbox(data_dir, extended=(benchmark == "extended"))
    policy = load_policy(policy_path)
    truth = json.loads((data_dir / "ground_truth.json").read_text())

    client = build_llm(llm_provider, model)
    llm = LLMAssistant(client, max_calls=policy.max_llm_calls_per_run, drafts=drafts) if client else None

    Path(db_path).unlink(missing_ok=True)  # fresh audit log per run
    portal_state = MockPortalState(truth["companies"])
    server, port = start_mock_portal_server(portal_state)
    try:
        result = run_agent(
            mailbox_path=str(data_dir / "mailbox.json"),
            policy=policy,
            db_path=db_path,
            portal_base_url=f"http://127.0.0.1:{port}",
            portal_state=portal_state,
            route_overrides=ROUTE_OVERRIDES,
            llm=llm,
        )
    finally:
        server.shutdown()
        server.server_close()

    metrics = evaluate_against_truth(
        cases=result["cases"],
        ground_truth_path=data_dir / "ground_truth.json",
        elapsed_seconds=result["elapsed_seconds"],
    )
    return {"gen": gen_info, "result": result, "metrics": metrics}


def cmd_demo(args: argparse.Namespace) -> None:
    """Run the full synthetic demo and print the report."""
    run = run_benchmark(args.data_dir, args.policy, args.db, args.benchmark, args.llm, args.model, not args.no_drafts)
    gen, result, metrics = run["gen"], run["result"], run["metrics"]
    mode = f"LLM: {result['llm']['backend']}" if result["llm"] else "LLM: off (rules only)"
    print(f"Generated {gen['total_emails']} emails across {gen['total_companies']} companies "
          f"({args.benchmark} benchmark) | {mode}")
    print(f"Processed in {result['elapsed_seconds']}s | Emails sent: {result['emails_sent']}\n")
    print(format_report(result["cases"], metrics=metrics, llm_info=result["llm"]))


def cmd_compare(args: argparse.Namespace) -> None:
    """Run the same benchmark rules-only and with the LLM, and print both side by side."""
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for label, provider in (("Rules only", None), (f"Rules + LLM ({args.llm})", args.llm)):
            run = run_benchmark(Path(tmp) / label[:5], args.policy, str(Path(tmp) / f"{label[:5]}.db"),
                                args.benchmark, provider or "none", args.model, not args.no_drafts)
            rows.append((label, run["metrics"], run["result"]["llm"]))

    keys = [
        ("Expected-outcome accuracy", lambda m: f"{m['outcome_accuracy_pct']}% ({m['outcome_correct']}/{m['expected_companies']})"),
        ("False deletions", lambda m: str(m["false_deletions"])),
        ("Verified deletion rate", lambda m: f"{m['verified_deletion_rate_pct']}% ({m['verified_deletions']}/{m['delete_eligible_companies']})"),
        ("Discovery accuracy", lambda m: f"{m['discovery_accuracy_pct']}%"),
        ("Escalation accuracy", lambda m: f"{m['followup_escalation_accuracy_pct']}%"),
    ]
    print(f"# Rules-only vs LLM-assisted ({args.benchmark} benchmark)\n")
    print(f"| Metric | {rows[0][0]} | {rows[1][0]} |")
    print("|---|---|---|")
    for name, fn in keys:
        print(f"| {name} | {fn(rows[0][1])} | {fn(rows[1][1])} |")
    for label, metrics, llm_info in rows:
        print(f"\n## {label}: wrong outcomes")
        print("\n".join(f"- {w}" for w in metrics["wrong_outcomes"]) or "- none")
        if llm_info:
            print(f"\nLLM calls: {llm_info['calls']} | replies classified: {llm_info['reply_labels_used']} | "
                  f"delete->keep overrides: {llm_info['policy_overrides']} | drafts used/rejected: "
                  f"{llm_info['drafts_used']}/{llm_info['drafts_rejected']} | errors: {llm_info['errors']}")


def cmd_report(args: argparse.Namespace) -> None:
    """Print report from an existing SQLite case database."""
    store = CaseStore(args.db)
    try:
        cases = store.list_cases()
    finally:
        store.close()
    print(format_report(cases))


def main() -> None:
    parser = argparse.ArgumentParser(description="Autonomous Data Deletion Agent CLI")
    sub = parser.add_subparsers(dest="command", required=True)
    llm_choices = ["none", "mock", "openai", "groq", "gemini", "openrouter", "ollama"]

    demo_p = sub.add_parser("demo", help="Run full synthetic demo + evaluation")
    demo_p.add_argument("--data-dir", default="data", help="Directory for synthetic mailbox")
    demo_p.add_argument("--policy", default="data/policy.json", help="Path to policy.json")
    demo_p.add_argument("--db", default="data/cases.db", help="Path to SQLite case DB")
    demo_p.add_argument("--benchmark", choices=["base", "extended"], default="base",
                        help="base = 26 companies; extended = +5 cases where keyword rules fail")
    demo_p.add_argument("--llm", choices=llm_choices, default="none", help="LLM backend (default: none)")
    demo_p.add_argument("--model", default=None, help="Override the provider's default model name")
    demo_p.add_argument("--no-drafts", action="store_true",
                        help="Use fixed email templates (about half the LLM calls; useful on free tiers)")
    demo_p.set_defaults(func=cmd_demo)

    cmp_p = sub.add_parser("compare", help="Rules-only vs LLM-assisted on the same benchmark")
    cmp_p.add_argument("--policy", default="data/policy.json")
    cmp_p.add_argument("--benchmark", choices=["base", "extended"], default="extended")
    cmp_p.add_argument("--llm", choices=llm_choices[1:], default="mock")
    cmp_p.add_argument("--model", default=None)
    cmp_p.add_argument("--no-drafts", action="store_true",
                        help="Use fixed email templates (about half the LLM calls; useful on free tiers)")
    cmp_p.set_defaults(func=cmd_compare)

    rep_p = sub.add_parser("report", help="Show report from SQLite case DB")
    rep_p.add_argument("--db", default="data/cases.db", help="Path to SQLite case DB")
    rep_p.set_defaults(func=cmd_report)

    args = parser.parse_args()
    try:
        args.func(args)
    except ValueError as exc:  # e.g. missing API key
        sys.exit(f"Error: {exc}")


if __name__ == "__main__":
    main()
