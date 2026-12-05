from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from core.inference.registry import ModelRegistry
from core.pack_loader import PackError

router = APIRouter(prefix="/v1")


class PackSummary(BaseModel):
    name: str
    version: str
    domain: str
    description: str
    event_types: list[str]
    entity_types: list[str]


class PackList(BaseModel):
    packs: list[PackSummary]


@router.get("/packs", response_model=PackList)
def list_packs(request: Request) -> PackList:
    registry: ModelRegistry = request.app.state.model_registry
    try:
        packs = registry.packs()
    except PackError as exc:
        raise HTTPException(status_code=500, detail="pack registry unavailable") from exc

    return PackList(
        packs=[
            PackSummary(
                name=pack.name,
                version=pack.manifest.version,
                domain=pack.manifest.domain,
                description=pack.manifest.description,
                event_types=[ref.name for ref in pack.manifest.event_types],
                entity_types=[ref.name for ref in pack.manifest.entity_types],
            )
            for pack in packs
        ]
    )
