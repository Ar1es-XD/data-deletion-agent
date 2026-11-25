"""CLI entrypoint for the Autonomous Data Deletion Agent."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from agent.db import CaseStore
from agent.policy import load_policy
from agent.report import evaluate_against_truth, format_report
from agent.runner import run_agent
from data.synthetic_mailbox import generate_synthetic_mailbox
from demo.mock_portals import MockPortalState, start_mock_portal_server


def cmd_demo(args: argparse.Namespace) -> None:
    """Generate synthetic mailbox, start mock portals, run agent, and print report."""
    data_dir = Path(args.data_dir)
    gen_info = generate_synthetic_mailbox(data_dir)
    policy = load_policy(args.policy)
    truth = json.loads((data_dir / "ground_truth.json").read_text())

    portal_state = MockPortalState(truth["companies"])
    server, port = start_mock_portal_server(portal_state)
    portal_url = f"http://127.0.0.1:{port}"

    # Inject one lookalike/phishing route trap for QuickDeal alongside its real route
    route_overrides = {
        "quickdeal": [
            {"channel": "email", "target": "privacy@quickdeal-verify-login.example"},
            {"channel": "email", "target": "privacy@quickdeal.example"},
        ]
    }

    try:
        result = run_agent(
            mailbox_path=str(data_dir / "mailbox.json"),
            policy=policy,
            db_path=args.db,
            portal_base_url=portal_url,
            portal_state=portal_state,
            route_overrides=route_overrides,
        )
    finally:
        server.shutdown()
        server.server_close()

    metrics = evaluate_against_truth(
        cases=result["cases"],
        ground_truth_path=data_dir / "ground_truth.json",
        elapsed_seconds=result["elapsed_seconds"],
    )
    report_md = format_report(result["cases"], metrics=metrics)
    print(f"Generated {gen_info['total_emails']} emails across {gen_info['total_companies']} companies.")
    print(f"Processed in {result['elapsed_seconds']}s | Emails sent: {result['emails_sent']}\n")
    print(report_md)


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

    demo_p = sub.add_parser("demo", help="Run full synthetic demo + evaluation")
    demo_p.add_argument("--data-dir", default="data", help="Directory for synthetic mailbox")
    demo_p.add_argument("--policy", default="data/policy.json", help="Path to policy.json")
    demo_p.add_argument("--db", default="data/cases.db", help="Path to SQLite case DB")
    demo_p.set_defaults(func=cmd_demo)

    rep_p = sub.add_parser("report", help="Show report from SQLite case DB")
    rep_p.add_argument("--db", default="data/cases.db", help="Path to SQLite case DB")
    rep_p.set_defaults(func=cmd_report)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
