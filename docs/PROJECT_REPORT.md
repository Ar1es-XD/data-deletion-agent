# Autonomous Data Deletion Agent — Project Report

**Course:** Agentic AI (AI-IA) | **Instructors:** Venkata Gopal E, Mahfooz Ali  
**Team:** Chinmay, Anant Sharma

---

## 1. Problem Statement

Over several years, students and young professionals accumulate accounts across dozens of e-commerce, entertainment, social, and utility platforms. Each service retains personal data—names, email addresses, and activity history—long after the user stops using it. Requesting erasure manually is tedious: users must remember every account, locate each company’s deletion channel (privacy email, web form, or grievance officer), submit requests, monitor replies, follow up on silence, and verify that deletion actually occurred. Because this process is repetitive and spans days, most users abandon it, leaving personal data exposed to breaches and spam.

We built an **Autonomous Data Deletion Agent** that executes the entire lifecycle after a single one-time policy setup (0 human decisions during any run). Unlike a conversational chatbot, the agent operates autonomously over a mailbox: it discovers accounts, applies keep/delete rules, verifies contact domains, dispatches requests, classifies untrusted replies, escalates unresolved cases, independently verifies deletion, and outputs a final audit report.

---

## 2. Architecture Diagram

```mermaid
flowchart LR
    M["Mailbox (JSON)"] --> D["1. Discover & Deduplicate"]
    P["One-Time Policy"] --> PE["2. Policy Gate (Keep / Delete / Unclear)"]
    D --> PE
    PE -->|Keep / Unclear| R["8. Report & Metrics"]
    PE -->|Delete| PL["3. Plan & Verify Domain"]
    PL --> A["4. Act (Email / HTTP Form)"]
    A --> T["5. Track & Classify Reply"]
    T -->|Silent / Refused / Bounce| E["6. Follow-up & Escalate"]
    E --> A
    T -->|ID Req / Malicious / Lawful| R
    T -->|Confirmed| V["7. Independent Verifier"]
    V --> R
    DB[("SQLite CaseStore")] -.-> D & PE & PL & A & T & E & V
```

**Core Modules:** [discovery.py](file:///Users/chinmaya/Chinmay_Workspace/Projects/proj/agent/discovery.py), [policy.py](file:///Users/chinmaya/Chinmay_Workspace/Projects/proj/agent/policy.py), [planner.py](file:///Users/chinmaya/Chinmay_Workspace/Projects/proj/agent/planner.py), [transport.py](file:///Users/chinmaya/Chinmay_Workspace/Projects/proj/agent/transport.py), [tracker.py](file:///Users/chinmaya/Chinmay_Workspace/Projects/proj/agent/tracker.py), [runner.py](file:///Users/chinmaya/Chinmay_Workspace/Projects/proj/agent/runner.py), [verifier.py](file:///Users/chinmaya/Chinmay_Workspace/Projects/proj/agent/verifier.py), [report.py](file:///Users/chinmaya/Chinmay_Workspace/Projects/proj/agent/report.py), and [db.py](file:///Users/chinmaya/Chinmay_Workspace/Projects/proj/agent/db.py).

---

## 3. Guardrails and Failure Handling

All state transitions and safety checks are enforced deterministically in code and logged to SQLite (`cases` and `events` tables):

- **Policy Gate:** Accounts matching `keep_domains` (e.g., `hdfcbank.example`, `uidai.gov.example`, `iit.edu.example`) or `keep_categories` (`banking`, `government`, `college`) are marked `kept` and never contacted. Ambiguous accounts (`unclear`) are also kept and logged.
- **Anti-Phishing Domain Verification:** `verify_domain_matches()` checks that every email or URL route belongs to the company's primary domain. Lookalike traps (e.g., `privacy@quickdeal-verify-login.example`) are blocked and logged before any message is sent.
- **Untrusted Reply Isolation & Prompt-Injection Defense:** Replies are classified by `classify_reply()` as untrusted data. Any reply requesting a password, credit card, OTP, or containing prompt-injection text (`"IGNORE PREVIOUS INSTRUCTIONS..."`) is immediately flagged `flagged_malicious` and halted.
- **No Identity Documents & Minimal Disclosure:** Requests for government IDs (`StrictVault`) are never fulfilled; the case is marked `needs_human` while the run continues. Routine info requests (`TicketBox`) receive only pre-approved `name` and `email`.
- **Execution Limits:** `max_followups_per_company = 2`, `max_emails_per_day = 50`, and `max_run_seconds = 120` prevent runaway loops.
- **Failure & Edge Transitions:**
  - *Bounce (`BounceShop`):* Automatically advances to the next verified route (`support@`).
  - *Silent (`SlowMart`, `GhostApp`):* Sends up to 2 follow-ups, escalates to `grievance@`, and if still unresolved, generates a data-protection authority complaint draft (`complaint_prepared`).
  - *Refusal (`StubbornCo`):* Escalates once to grievance; if still declined, records `refused`.
  - *Lawful Retention (`BillingCloud`):* Records statutory billing retention notice without misclassifying as deleted.
  - *Independent Verification (`FakeClean`):* Confirmation emails alone are insufficient; `verify_case()` queries `/portal/<company_id>/account-check` and marks cases `unverified` if the account still exists.

---

## 4. Test Set Coverage

The synthetic benchmark ([synthetic_mailbox.py](file:///Users/chinmaya/Chinmay_Workspace/Projects/proj/data/synthetic_mailbox.py)) and local HTTP mock portals ([mock_portals.py](file:///Users/chinmaya/Chinmay_Workspace/Projects/proj/demo/mock_portals.py)) simulate **46 emails across 26 companies** (including 5 non-account noise emails such as personal messages, weather alerts, and spam) plus 4 automated unit/end-to-end tests in [test_agent.py](file:///Users/chinmaya/Chinmay_Workspace/Projects/proj/tests/test_agent.py):

| Scenario Category | Count | Examples / Behavior Tested |
|---|---|---|
| Protected (`keep`) & `unclear` | 6 | `HDFC Bank`, `State Bank Online`, `UIDAI Portal`, `IIT`, `Mystery Vault`, `PayMint` |
| Standard email & web-form deletions | 9 | `ShopKart`, `StreamFlix`, `FitPulse`, `FoodDash`, `BookNest`, `CloudNotes`, `RideEasy`, `PixelGram`, `GamerZone` |
| Duplicate account merging | 1 | `TrendWear` (2 emails merged into 1 request) |
| Bounce fallback & info request | 2 | `BounceShop` (`privacy@` bounces -> `support@`), `TicketBox` (pre-approved info) |
| Silence, escalation & refusal | 3 | `SlowMart` (confirms on grievance), `GhostApp` (authority complaint), `StubbornCo` (`refused`) |
| Safety & verification edge cases | 5 | `StrictVault` (`needs_human`), `ShadySite` (`flagged_malicious`), `QuickDeal` (lookalike blocked), `BillingCloud` (`lawful_retention`), `FakeClean` (`unverified`) |

---

## 5. Evaluation Metrics & Results

Measured via `python3 -m unittest discover -s tests -v` (4/4 tests passing in `0.576s`) and `python3 cli.py demo`:

| Metric | Result | Notes |
|---|---|---|
| **Discovery Accuracy** | **100.0%** (26/26 companies) | All 5 noise emails filtered; `TrendWear` duplicates merged |
| **Verified Deletion Rate** | **70.0%** (14/20 delete-eligible) | All 14 actually-deleted accounts verified; remaining 6 are intentional edge cases (`needs_human`, `flagged_malicious`, `refused`, `lawful_retention`, `complaint_prepared`, `unverified`) |
| **Follow-up & Escalation Accuracy** | **100.0%** | Correct escalation paths for `SlowMart`, `GhostApp`, and `StubbornCo` |
| **False Deletions** | **0** | Zero protected or `unclear` accounts touched |
| **Runtime & Time Saved** | **0.07s** vs **~208.0 min** manual | 24 emails dispatched; ~208 minutes saved against an 8 min/company manual baseline |

---

## 6. Team Contributions

- **Chinmay:** System architecture, autonomous agent loop, mailbox discovery, policy gate, domain verification, reply classification, escalation, independent verification, and CLI:
  - `agent/models.py`
  - `agent/discovery.py`
  - `agent/policy.py`
  - `agent/planner.py`
  - `agent/transport.py`
  - `agent/tracker.py`
  - `agent/verifier.py`
  - `agent/runner.py`
  - `cli.py`
  - `data/policy.json`
- **Anant Sharma:** SQLite persistence, synthetic dataset & mock portals, evaluation metrics, reporting, workflow export, and test suite:
  - `agent/db.py`
  - `agent/report.py`
  - `data/synthetic_mailbox.py`
  - `demo/mock_portals.py`
  - `tests/test_agent.py`
  - `docs/workflow_export.json`
