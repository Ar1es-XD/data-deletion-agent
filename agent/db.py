"""SQLite persistence for deletion cases and audit events."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from agent.models import CompanyCase, DeletionRoute


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class CaseStore:
    """SQLite-backed store for company deletion cases and audit logs."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS cases (
                company_id TEXT PRIMARY KEY,
                company_name TEXT NOT NULL,
                primary_domain TEXT NOT NULL,
                category TEXT NOT NULL,
                account_emails TEXT NOT NULL,
                source_email_ids TEXT NOT NULL,
                policy_decision TEXT NOT NULL,
                policy_reason TEXT NOT NULL,
                status TEXT NOT NULL,
                routes TEXT NOT NULL,
                active_route_idx INTEGER NOT NULL DEFAULT 0,
                followups_sent INTEGER NOT NULL DEFAULT 0,
                escalations_sent INTEGER NOT NULL DEFAULT 0,
                last_message_id TEXT,
                confirmation_text TEXT,
                notes TEXT NOT NULL DEFAULT '[]',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                company_id TEXT NOT NULL,
                stage TEXT NOT NULL,
                action TEXT NOT NULL,
                detail TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def upsert_case(self, case: CompanyCase) -> None:
        routes_json = json.dumps(
            [
                {
                    "channel": r.channel,
                    "target": r.target,
                    "domain": r.domain,
                    "verified_domain": r.verified_domain,
                }
                for r in case.routes
            ]
        )
        self.conn.execute(
            """
            INSERT INTO cases (
                company_id, company_name, primary_domain, category,
                account_emails, source_email_ids, policy_decision, policy_reason,
                status, routes, active_route_idx, followups_sent, escalations_sent,
                last_message_id, confirmation_text, notes, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(company_id) DO UPDATE SET
                company_name = excluded.company_name,
                primary_domain = excluded.primary_domain,
                category = excluded.category,
                account_emails = excluded.account_emails,
                source_email_ids = excluded.source_email_ids,
                policy_decision = excluded.policy_decision,
                policy_reason = excluded.policy_reason,
                status = excluded.status,
                routes = excluded.routes,
                active_route_idx = excluded.active_route_idx,
                followups_sent = excluded.followups_sent,
                escalations_sent = excluded.escalations_sent,
                last_message_id = excluded.last_message_id,
                confirmation_text = excluded.confirmation_text,
                notes = excluded.notes,
                updated_at = excluded.updated_at
            """,
            (
                case.company_id,
                case.company_name,
                case.primary_domain,
                case.category,
                json.dumps(case.account_emails),
                json.dumps(case.source_email_ids),
                case.policy_decision,
                case.policy_reason,
                case.status,
                routes_json,
                case.active_route_idx,
                case.followups_sent,
                case.escalations_sent,
                case.last_message_id,
                case.confirmation_text,
                json.dumps(case.notes),
                _now_iso(),
            ),
        )
        self.conn.commit()

    def log_event(self, company_id: str, stage: str, action: str, detail: str) -> None:
        self.conn.execute(
            "INSERT INTO events (company_id, stage, action, detail, created_at) VALUES (?, ?, ?, ?, ?)",
            (company_id, stage, action, detail, _now_iso()),
        )
        self.conn.commit()

    def list_cases(self) -> list[CompanyCase]:
        rows = self.conn.execute("SELECT * FROM cases ORDER BY company_id").fetchall()
        result: list[CompanyCase] = []
        for row in rows:
            routes = [DeletionRoute(**r) for r in json.loads(row["routes"])]
            result.append(
                CompanyCase(
                    company_id=row["company_id"],
                    company_name=row["company_name"],
                    primary_domain=row["primary_domain"],
                    category=row["category"],
                    account_emails=json.loads(row["account_emails"]),
                    source_email_ids=json.loads(row["source_email_ids"]),
                    policy_decision=row["policy_decision"],
                    policy_reason=row["policy_reason"],
                    status=row["status"],
                    routes=routes,
                    active_route_idx=row["active_route_idx"],
                    followups_sent=row["followups_sent"],
                    escalations_sent=row["escalations_sent"],
                    last_message_id=row["last_message_id"],
                    confirmation_text=row["confirmation_text"],
                    notes=json.loads(row["notes"]),
                )
            )
        return result

    def list_events(self, company_id: str | None = None) -> list[dict[str, str]]:
        if company_id:
            rows = self.conn.execute(
                "SELECT company_id, stage, action, detail, created_at FROM events WHERE company_id = ? ORDER BY id",
                (company_id,),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT company_id, stage, action, detail, created_at FROM events ORDER BY id"
            ).fetchall()
        return [dict(r) for r in rows]
