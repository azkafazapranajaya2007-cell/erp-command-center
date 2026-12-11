# ERP Command Center (`erp-command-center`)

[![CI Pipeline](https://github.com/azkafazapranajaya2007-cell/erp-command-center/actions/workflows/ci.yml/badge.svg)](https://github.com/azkafazapranajaya2007-cell/erp-command-center/actions/workflows/ci.yml)
[![Architecture diagram of azkafazapranajaya2007-cell/erp-command-center](https://gitdiagram.com/azkafazapranajaya2007-cell/erp-command-center/diagram.png)](https://gitdiagram.com/azkafazapranajaya2007-cell/erp-command-center?utm_source=readme&utm_medium=picture)

**Event-Driven Distributed Control Plane & Operational Governance Tower** bridging `procure-match`, `margin-pulse`, and `finflow-ledger` via Redis Streams, FastAPI, WebSockets, and SQLite.

## Architecture Overview

```text
+-------------------+      erp:procurement       +------------------------+
|   procure-match   | -------------------------> |                        |
| (3-Way PO Audit)  |                            |   ERP Control Plane    |
+-------------------+                            |  (FastAPI + Workers)   |
                                                 |                        |
+-------------------+      erp:risk_engine       |  - Volatility Calib.   |
|   margin-pulse    | <------------------------> |  - 5,000-Run MC PaR    |
| (Stochastic PaR)  |                            |  - RED-Zone Gate       |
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

## Core Engineering Capabilities

1. **Redis Streams Event Bus (`app/event_bus.py`)**:
   - Consumer-group orchestration (`XGROUP` / `XREADGROUP` / `XACK`) across `erp:procurement`, `erp:risk_engine`, and `erp:ledger`.
   - Automatic Dead-Letter Queue routing (`erp:dlq`) on downstream handler failures and deterministic in-memory fallback for isolated unit testing.
2. **Thread-Safe SQLite Concurrency (`app/adapters/`)**:
   - Eliminates `database is locked` contention between background stream pollers and synchronous HTTP endpoints via `threading.RLock()`, WAL journaling, and `busy_timeout`.
   - Schema-aligned adapters bridging relational tables (`purchase_orders`, `vendor_invoices`, `audit_results`, `products`, `cost_components`, `autonomous_actions`) and JSON ledger buckets.
3. **Human-in-the-Loop Pricing Governance**:
   - Automatically holds `RED`-zone SKUs breaching Value-at-Risk (VaR 95%) thresholds in `PENDING_APPROVAL` status until an operator explicitly approves or rejects floor re-pricing.
4. **Live Operational Workstation (`frontend/`)**:
   - Real-time WebSocket state synchronization, Chart.js Profit-at-Risk comparison, interactive SKU unit economics table, and upstream invoice event injection drawer.

## Quickstart (Docker Compose)

```bash
docker compose up --build -d
```

Open **`http://localhost:8080`** in your browser.

## Running Automated Test Suite

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m unittest discover -s tests -v
```
