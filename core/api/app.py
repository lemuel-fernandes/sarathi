from fastapi import FastAPI

from core import __version__
from core.api.cases import router as cases_router
from core.api.health import router as health_router
from core.api.middleware import RequestIdMiddleware
from core.api.packs import router as packs_router
from core.api.scoring import router as scoring_router
from core.config import Settings, get_settings
from core.decisions import DecisionService, InMemoryCaseRepository
from core.inference.registry import ModelRegistry
from core.logging import configure_logging
from core.pack_loader import PackLoader


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="Sarathi API",
        version=__version__,
        description="Decision intelligence platform API.",
    )
    app.state.settings = settings
    app.state.model_registry = ModelRegistry(PackLoader(settings.packs_root), settings.model_dir)
    app.state.case_repository = InMemoryCaseRepository()
    app.state.decision_service = DecisionService(
        app.state.model_registry, app.state.case_repository
    )
    app.add_middleware(RequestIdMiddleware)
    app.include_router(health_router)
    app.include_router(packs_router)
    app.include_router(scoring_router)
    app.include_router(cases_router)
    return app


app = create_app()
