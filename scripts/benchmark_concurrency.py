"""Concurrent load & SQLite WAL throughput benchmark for ERP Command Center."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import shutil
import statistics
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient
from app.config import Settings
from app.main import create_app


def run_benchmark(total_requests: int = 40, workers: int = 8) -> None:
    source_margin = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "margin-pulse"
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        sandbox_margin = tmp_path / "margin-pulse"
        shutil.copytree(source_margin, sandbox_margin)

        settings = Settings(
            redis_url="redis://localhost:6379/0",
            procure_match_dir=tmp_path / "procure-match",
            margin_pulse_dir=sandbox_margin,
            finflow_ledger_dir=tmp_path / "finflow-ledger",
        )
        app = create_app(custom_settings=settings, use_in_memory_bus=True)

        latencies_ms: list[float] = []
        errors = 0

        def worker_task(idx: int) -> float:
            with TestClient(app) as client:
                t0 = time.perf_counter()
                res = client.post(
                    "/api/v1/events/inject-invoice",
                    headers={"X-API-Key": "op-demo-2026"},
                    json={
                        "invoice_number": f"INV-BENCH-{idx:04d}",
                        "po_number": f"PO-BENCH-{idx:04d}",
                        "item_code": "MAT-KOPI-01",
                        "billed_unit_price": 18500 + (idx % 5) * 200,
                        "price_variance_pct": 4.5,
                    },
                )
                if res.status_code != 200:
                    raise RuntimeError(f"HTTP {res.status_code}: {res.text}")
                return (time.perf_counter() - t0) * 1000.0

        t_start = time.perf_counter()
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(worker_task, i) for i in range(total_requests)]
            for f in as_completed(futures):
                try:
                    latencies_ms.append(f.result())
                except Exception as exc:
                    errors += 1
                    print(f"[ERROR] {exc}")

        elapsed = time.perf_counter() - t_start
        p95 = sorted(latencies_ms)[int(len(latencies_ms) * 0.95) - 1] if latencies_ms else 0.0
        print("=== ERP Command Center Concurrency Benchmark ===")
        print(f"Total Requests : {total_requests} (Concurrency: {workers} workers)")
        print(f"Success / Error: {len(latencies_ms)} / {errors}")
        print(f"Total Elapsed  : {elapsed:.2f}s ({total_requests / elapsed:.2f} pipelines/sec)")
        print(f"Mean Latency   : {statistics.mean(latencies_ms):.1f} ms")
        print(f"P95 Latency    : {p95:.1f} ms")


if __name__ == "__main__":
    run_benchmark()
