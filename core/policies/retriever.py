import re
from dataclasses import dataclass
from typing import Protocol

from core.pack_loader import Pack

TOKEN_PATTERN = re.compile(r"[a-z0-9]+")
STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "for",
    "from",
    "in",
    "is",
    "it",
    "of",
    "on",
    "or",
    "that",
    "the",
    "to",
    "was",
    "what",
    "when",
    "which",
    "with",
}
POLICY_ID_PATTERN = re.compile(r"^Policy ID:\s*(\S+)", re.MULTILINE)
SECTION_PATTERN = re.compile(r"^##\s+(.+)$", re.MULTILINE)


@dataclass(frozen=True)
class PolicyChunk:
    document_id: str
    section: str
    text: str


class PolicySearch(Protocol):
    def search(self, query: str, limit: int = 3) -> list[PolicyChunk]: ...


def load_policy_chunks(pack: Pack) -> list[PolicyChunk]:
    chunks: list[PolicyChunk] = []
    for path in sorted((pack.path / "policies").glob("*.md")):
        text = path.read_text(encoding="utf-8")
        match = POLICY_ID_PATTERN.search(text)
        document_id = match.group(1) if match else path.stem
        positions = list(SECTION_PATTERN.finditer(text))
        for index, position in enumerate(positions):
            end = positions[index + 1].start() if index + 1 < len(positions) else len(text)
            body = text[position.start() : end].strip()
            chunks.append(
                PolicyChunk(
                    document_id=document_id,
                    section=position.group(1).strip(),
                    text=body,
                )
            )
    return chunks


class PolicyRetriever:
    def __init__(self, chunks: list[PolicyChunk]) -> None:
        self._chunks = chunks

    @classmethod
    def from_pack(cls, pack: Pack) -> "PolicyRetriever":
        return cls(load_policy_chunks(pack))

    def search(self, query: str, limit: int = 3) -> list[PolicyChunk]:
        terms = self._terms(query)
        scored = []
        for chunk in self._chunks:
            haystack = f"{chunk.document_id} {chunk.section} {chunk.text}"
            score = len(terms & self._terms(haystack))
            if chunk.section.lower() in query.lower():
                score += 2
            if score:
                scored.append((score, chunk.document_id, chunk.section, chunk))
        scored.sort(key=lambda item: (-item[0], item[1], item[2]))
        return [item[3] for item in scored[:limit]]

    @staticmethod
    def _terms(text: str) -> set[str]:
        return {
            token
            for token in TOKEN_PATTERN.findall(text.lower())
            if len(token) > 2 and token not in STOPWORDS
        }
