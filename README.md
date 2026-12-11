# ERP Command Center (`erp-command-center`)

**Live Interactive Demo:** [https://azkafazapranajaya2007-cell.github.io/erp-command-center/](https://azkafazapranajaya2007-cell.github.io/erp-command-center/)

[![CI Pipeline](https://github.com/azkafazapranajaya2007-cell/erp-command-center/actions/workflows/ci.yml/badge.svg)](https://github.com/azkafazapranajaya2007-cell/erp-command-center/actions/workflows/ci.yml)
[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/azkafazapranajaya2007-cell/erp-command-center)
[![Architecture diagram of azkafazapranajaya2007-cell/erp-command-center](https://gitdiagram.com/azkafazapranajaya2007-cell/erp-command-center/diagram.png)](https://gitdiagram.com/azkafazapranajaya2007-cell/erp-command-center?utm_source=readme&utm_medium=picture)

**Event-Driven Distributed Control Plane & Operational Governance Tower (`v1.1.0`)** bridging `procure-match`, `margin-pulse`, and `finflow-ledger` via Redis Streams, FastAPI, WebSockets, SQLite WAL mode, and Role-Based Access Control (RBAC).

## Architecture Overview

```text
+-------------------+      erp:procurement       +------------------------+
|   procure-match   | -------------------------> |                        |
| (3-Way PO Audit)  |                            |   ERP Control Plane    |
+-------------------+                            |  (FastAPI + Workers)   |
                                                 |                        |
+-------------------+      erp:risk_engine       |  - Volatility Calib.   |
|   margin-pulse    | <------------------------> |  - 5,000-Run MC PaR    |
| (Stochastic PaR)  |                            |  - RBAC & RED Gate     |
+-------------------+                            +-----------+------------+
                                                             |
+-------------------+      erp:ledger                        | WebSocket
|  finflow-ledger   | <--------------------------------------+ (/ws/events)
| (Cash & Buckets)  |                                        v
+-------------------+                            +------------------------+
                                                 |  Control Tower Web UI  |
                                                 | (Real-Time Telemetry)  |
                                                 +------------------------+
```

## Core Engineering & Enterprise Capabilities (`v1.1.0`)

1. **Redis Streams Event Bus with Cloud Fallback (`app/event_bus.py` & `app/config.py`)**:
    - Consumer-group orchestration (`XGROUP` / `XREADGROUP` / `XACK`) across `erp:procurement`, `erp:risk_engine`, and `erp:ledger`, with Dead-Letter Queue routing (`erp:dlq`).
    - Zero-config self-contained runtime fallback (`/tmp/erp_cloud_runtime` + `InMemoryStreamBackend`) for single-container cloud deployment and isolated CI execution.
2. **Thread-Safe SQLite WAL & Atomic Ledger Persistence (`app/adapters/`)**:
    - Eliminates `database is locked` and JSON race conditions under concurrent load via `threading.RLock()`, WAL journaling, `busy_timeout`, and atomic `os.replace` writes.
3. **Role-Based Access Control (`X-API-Key` Governance)**:
    - Separates operational telemetry injection from high-impact financial approvals:
        - `OPERATOR` (`op-demo-2026`): Trigger pipeline sync, inject upstream invoices, and download executive audit reports.
        - `CONTROLLER` (`ctrl-exec-2026`): Full clearance to `APPROVE` / `REJECT` `RED`-zone pricing guardrails and reset the live demo sandbox.
4. **Executive Audit Report Export & Sandbox Reset (`app/api/routes.py`)**:
    - One-click export of Monte Carlo PaR matrices, VaR 95% bounds, and open governance tickets in Markdown (`.md`) or CSV (`.csv`), plus `/api/v1/system/reset-demo` for public sandbox demonstrations.

## Concurrency & Throughput Benchmark

Verified via `python3 scripts/benchmark_concurrency.py` (8 concurrent worker threads dispatching 40 end-to-end closed-loop pipelines):

| Metric | Measured Result |
| :--- | :--- |
| **Total Concurrent Requests** | `40` (8 parallel workers) |
| **Success / Error Rate** | `40 / 0` (**100.0% success**, zero lock errors) |
| **Sustained Throughput** | **`31.66 pipelines/sec`** (full 4-tier roundtrip) |
| **Mean End-to-End Latency** | `230.5 ms` |
| **P95 End-to-End Latency** | `276.6 ms` |

## Quickstart

### 1. Local Python Execution (Zero External Dependencies Required)
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8080
```
Open **`http://localhost:8080`** in your browser. Use the top-right **RBAC** switcher (`CONTROLLER` vs `OPERATOR`) to test authorization guardrails live.

### 2. Full Stack with Redis 7 Streams (Docker Compose)
```bash
docker compose up --build -d
```

### 3. Automated Verification & Load Testing
```bash
python3 -m unittest discover -s tests -v
python3 scripts/benchmark_concurrency.py
```
