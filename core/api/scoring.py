from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from core.inference import (
    FraudScore,
    InferenceError,
    ModelArtifactError,
    ModelMetadata,
)
from core.inference.registry import ModelRegistry, ModelRegistryError

router = APIRouter(prefix="/v1")


class ScoreRequest(BaseModel):
    pack: str = Field(min_length=1)
    model: str = "fraud"
    features: dict[str, Any] = Field(min_length=1)


class ScoreResponse(FraudScore):
    request_id: str


class ModelInfo(BaseModel):
    pack: str
    model: ModelMetadata
    request_id: str


@router.post("/score", response_model=ScoreResponse)
def score(payload: ScoreRequest, request: Request) -> ScoreResponse:
    registry: ModelRegistry = request.app.state.model_registry
    try:
        model = registry.get(payload.pack, payload.model)
    except ModelRegistryError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ModelArtifactError as exc:
        raise HTTPException(
            status_code=503, detail=f"model '{payload.pack}/{payload.model}' unavailable"
        ) from exc

    try:
        result = model.score(payload.features)
    except InferenceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return ScoreResponse(request_id=getattr(request.state, "request_id", ""), **result.model_dump())


@router.get("/models/{pack}/{model}", response_model=ModelInfo)
def model_info(pack: str, model: str, request: Request) -> ModelInfo:
    registry: ModelRegistry = request.app.state.model_registry
    try:
        loaded = registry.get(pack, model)
    except ModelRegistryError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ModelArtifactError as exc:
        raise HTTPException(status_code=503, detail=f"model '{pack}/{model}' unavailable") from exc

    metadata = loaded.metadata
    return ModelInfo(
        pack=pack,
        model=metadata,
        request_id=getattr(request.state, "request_id", ""),
    )
