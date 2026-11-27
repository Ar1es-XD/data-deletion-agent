# Autonomous Data Deletion Agent

Course: **Agentic AI (AI-IA)** | Team: **Chinmay (65%), Anant Sharma (35%)**

See [docs/PROJECT_REPORT.md](docs/PROJECT_REPORT.md) for the full 2–3 page project report and [docs/workflow_export.json](docs/workflow_export.json) for the exported 8-stage workflow definition.

An autonomous agent that scans a user's mailbox for old accounts, applies a one-time deletion policy, discovers verified deletion routes, sends requests, tracks and interprets replies safely, follows up and escalates unresolved cases, independently verifies deletion, and generates a final report.

## Architecture

```mermaid
flowchart LR
    M["Mailbox (JSON)"] --> D["1. Discover & Deduplicate"]
    P["One-Time Policy"] --> PE["2. Policy Gate (Keep/Delete/Unclear)"]
    D --> PE
    PE --> PL["3. Plan & Verify Domain"]
    PL --> A["4. Act (Email / Web Form)"]
    A --> T["5. Track & Classify Reply"]
    T -->|Silent / Refused| E["6. Follow-up & Escalate"]
    E --> A
    T -->|Confirmed| V["7. Independent Verifier"]
    V --> R["8. Final Report & Metrics"]
    PE -->|Keep / Unclear| R
    T -->|ID Req / Malicious| R
```

## Quick Start

Run the full synthetic demo (~60 emails across 26 companies + local HTTP mock portals + evaluation):

```bash
python3 cli.py demo
```

Run the test suite:

```bash
python3 -m unittest discover -s tests -v
```
