import json
from pathlib import Path

import httpx

from core.pack_loader import PackLoader
from core.policies import HashingEmbedder
from core.policies.qdrant import QdrantPolicyRetriever

PACKS_ROOT = Path(__file__).resolve().parents[2] / "packs"


def test_qdrant_adapter_indexes_and_queries() -> None:
    pack = PackLoader(PACKS_ROOT).load(PACKS_ROOT / "payments")
    calls = []
    stored_points = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.method == "GET":
            return httpx.Response(404)
        if request.method == "DELETE":
            return httpx.Response(200)
        if request.url.path.endswith("/points"):
            stored_points.extend(json.loads(request.content)["points"])
            return httpx.Response(200, json={"result": {"status": "completed"}})
        if request.url.path.endswith("/points/query"):
            point = stored_points[0] if stored_points else None
            return httpx.Response(
                200,
                json={
                    "result": {
                        "points": [
                            {
                                "id": point["id"],
                                "payload": {
                                    "document_id": "PAY-FRD-002",
                                    "section": "Review triggers",
                                    "text": "Policy ID: PAY-FRD-002",
                                },
                            }
                        ]
                    }
                },
            )
        return httpx.Response(200, json={"result": {}})

    client = httpx.Client(base_url="http://qdrant:6333", transport=httpx.MockTransport(handler))
    retriever = QdrantPolicyRetriever.from_pack(pack, client)
    chunks = retriever.search("rooted device payment review freeze approval", limit=3)

    assert ("PUT", "/collections/policy_payments") in calls
    assert stored_points
    assert all(len(point["vector"]) == 128 for point in stored_points)
    assert chunks[0].document_id == "PAY-FRD-002"


def test_empty_query_does_not_call_qdrant() -> None:
    pack = PackLoader(PACKS_ROOT).load(PACKS_ROOT / "payments")
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        if request.method == "GET":
            return httpx.Response(404)
        return httpx.Response(200, json={"result": {}})

    client = httpx.Client(base_url="http://qdrant:6333", transport=httpx.MockTransport(handler))
    retriever = QdrantPolicyRetriever.from_pack(pack, client)
    calls.clear()

    assert retriever.search("", limit=3) == []
    assert calls == []


def test_hashing_embedder_is_normalised() -> None:
    embedder = HashingEmbedder(dimensions=32)

    vector = embedder.embed("rooted device payment")

    assert len(vector) == 32
    assert abs(sum(value * value for value in vector) - 1.0) < 1e-9
