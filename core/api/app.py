from fastapi import FastAPI

from core import __version__
from core.agents import InvestigationService
from core.api.cases import router as cases_router
from core.api.health import router as health_router
from core.api.investigation import router as investigation_router
from core.api.metrics import router as metrics_router
from core.api.middleware import RequestIdMiddleware
from core.api.packs import router as packs_router
from core.api.scoring import router as scoring_router
from core.approvals import ApprovalService, InMemoryApprovalRepository
from core.config import Settings, get_settings
from core.decisions import DecisionService, InMemoryCaseRepository
from core.inference.registry import ModelRegistry
from core.logging import configure_logging
from core.observability import MetricsMiddleware, configure_tracing
from core.pack_loader import PackLoader
from core.persistence import (
    PostgresApprovalRepository,
    PostgresCaseRepository,
    build_engine,
    create_schema,
)
from core.tools import PackDataStore, ToolService


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="Sarathi API",
        version=__version__,
        description="Decision intelligence platform API.",
    )
    app.state.settings = settings
    pack_loader = PackLoader(settings.packs_root)
    packs = pack_loader.load_all()
    app.state.packs = packs
    app.state.model_registry = ModelRegistry(pack_loader, settings.model_dir)
    if settings.persistence_backend == "postgres":
        engine = build_engine(settings.database_url)
        create_schema(engine)
        app.state.case_repository = PostgresCaseRepository(engine)
        app.state.approval_repository = PostgresApprovalRepository(engine)
    else:
        app.state.case_repository = InMemoryCaseRepository()
        app.state.approval_repository = InMemoryApprovalRepository()
    app.state.decision_service = DecisionService(
        app.state.model_registry, app.state.case_repository
    )
    tool_service = ToolService(PackDataStore(settings.data_dir))
    app.state.approval_service = ApprovalService(
        app.state.approval_repository,
        app.state.case_repository,
        tool_service,
        packs,
    )
    retriever_factory = None
    if settings.policy_backend == "qdrant":
        import httpx

        from core.policies.qdrant import QdrantPolicyRetriever

        headers = {"api-key": settings.qdrant_api_key} if settings.qdrant_api_key else {}
        qdrant = httpx.Client(
            base_url=settings.qdrant_url.rstrip("/"),
            headers=headers,
            timeout=10.0,
        )

        def retriever_factory(pack):
            return QdrantPolicyRetriever.from_pack(pack, qdrant)

    app.state.investigation_service = InvestigationService(
        packs,
        app.state.case_repository,
        tool_service,
        app.state.approval_service,
        retriever_factory=retriever_factory,
    )
    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(MetricsMiddleware)
    app.include_router(health_router)
    app.include_router(metrics_router)
    app.include_router(packs_router)
    app.include_router(scoring_router)
    app.include_router(cases_router)
    app.include_router(investigation_router)

    provider = configure_tracing(settings.otel_service_name, settings.otel_endpoint)
    if provider is not None:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.instrument_app(app, tracer_provider=provider)
    return app


app = create_app()
