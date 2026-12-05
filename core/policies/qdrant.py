import httpx

from core.pack_loader import Pack
from core.policies.embeddings import HashingEmbedder
from core.policies.retriever import PolicyChunk, load_policy_chunks


class QdrantPolicyRetriever:
    def __init__(
        self,
        client: httpx.Client,
        collection: str,
        embedder: HashingEmbedder,
    ) -> None:
        self._client = client
        self._collection = collection
        self._embedder = embedder

    @classmethod
    def from_pack(
        cls,
        pack: Pack,
        client: httpx.Client,
        embedder: HashingEmbedder | None = None,
    ) -> "QdrantPolicyRetriever":
        embedder = embedder or HashingEmbedder()
        retriever = cls(client, f"policy_{pack.name}", embedder)
        retriever._index(load_policy_chunks(pack))
        return retriever

    def _index(self, chunks: list[PolicyChunk]) -> None:
        existing = self._client.get(f"/collections/{self._collection}")
        if existing.status_code == 200:
            self._client.delete(f"/collections/{self._collection}").raise_for_status()
        elif existing.status_code != 404:
            existing.raise_for_status()

        self._client.put(
            f"/collections/{self._collection}",
            json={"vectors": {"size": self._embedder.dimensions, "distance": "Cosine"}},
        ).raise_for_status()
        points = [
            {
                "id": index,
                "vector": self._embedder.embed(f"{chunk.section} {chunk.text}"),
                "payload": {
                    "document_id": chunk.document_id,
                    "section": chunk.section,
                    "text": chunk.text,
                },
            }
            for index, chunk in enumerate(chunks)
        ]
        if points:
            self._client.put(
                f"/collections/{self._collection}/points",
                params={"wait": "true"},
                json={"points": points},
            ).raise_for_status()

    def search(self, query: str, limit: int = 3) -> list[PolicyChunk]:
        vector = self._embedder.embed(query)
        if not any(vector):
            return []
        response = self._client.post(
            f"/collections/{self._collection}/points/query",
            json={"query": vector, "limit": limit, "with_payload": True},
        )
        response.raise_for_status()
        chunks = []
        for point in response.json()["result"]["points"]:
            payload = point.get("payload") or {}
            chunks.append(
                PolicyChunk(
                    document_id=str(payload["document_id"]),
                    section=str(payload["section"]),
                    text=str(payload["text"]),
                )
            )
        return chunks
