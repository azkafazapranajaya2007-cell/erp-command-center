import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.adapters.finflow_adapter import FinFlowAdapter
from app.adapters.margin_adapter import MarginPulseAdapter
from app.adapters.procure_adapter import ProcureMatchAdapter
from app.api.routes import router as api_router
from app.api.websocket import ConnectionManager
from app.config import Settings, load_settings
from app.event_bus import ErpEventBus, InMemoryStreamBackend, RedisStreamBackend
from app.workers.pipeline_worker import AutonomousPipelineOrchestrator


async def _background_stream_poller(app: FastAPI) -> None:
    while True:
        try:
            app.state.orchestrator.process_pending_events()
        except Exception:
            pass
        await asyncio.sleep(0.5)


def create_app(
    custom_settings: Optional[Settings] = None,
    use_in_memory_bus: bool = False,
) -> FastAPI:
    settings = custom_settings or load_settings()
    ws_manager = ConnectionManager()

    if use_in_memory_bus:
        backend = InMemoryStreamBackend()
    else:
        try:
            real_backend = RedisStreamBackend(settings.redis_url)
            real_backend.client.ping()
            backend = real_backend
        except Exception:
            backend = InMemoryStreamBackend()

    bus = ErpEventBus(
        backend=backend,
        consumer_group=settings.consumer_group,
        dlq_stream=settings.stream_dlq,
    )
    procure_adapter = ProcureMatchAdapter(settings.procure_db_path)
    margin_adapter = MarginPulseAdapter(settings.margin_pulse_dir, settings.procure_db_path)
    finflow_adapter = FinFlowAdapter(settings.finflow_db_path, settings.margin_pulse_dir)

    orchestrator = AutonomousPipelineOrchestrator(
        settings=settings,
        bus=bus,
        procure=procure_adapter,
        margin=margin_adapter,
        finflow=finflow_adapter,
        broadcaster=ws_manager.broadcast_json,
    )

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        task = asyncio.create_task(_background_stream_poller(app_instance))
        try:
            yield
        finally:
            task.cancel()

    app = FastAPI(
        title="ERP Command Center — Distributed Autonomous Control Tower",
        version="1.1.0",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.ws_manager = ws_manager
    app.state.orchestrator = orchestrator

    app.include_router(api_router)

    frontend_dir = Path(__file__).resolve().parent.parent / "frontend"
    if frontend_dir.exists():
        app.mount("/static", StaticFiles(directory=str(frontend_dir)), name="static")
    @app.get("/app.js", include_in_schema=False)
    def serve_root_app_js():
        from fastapi.responses import FileResponse
        return FileResponse(frontend_dir / "app.js")

    @app.get("/")
    async def serve_dashboard():
        index_file = frontend_dir / "index.html"
        if index_file.exists():
            return FileResponse(str(index_file))
        return {"message": "ERP Command Center API is active. Frontend UI pending."}

    @app.websocket("/ws/events")
    async def websocket_events(websocket: WebSocket):
        await ws_manager.connect(websocket)
        try:
            await websocket.send_json(
                {"event_type": "system.connected", "snapshot": orchestrator.get_full_snapshot()}
            )
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            ws_manager.disconnect(websocket)

    return app


app = create_app()
