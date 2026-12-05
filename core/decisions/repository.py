from collections.abc import Iterable

from core.decisions.models import Case, CaseStatus


class CaseRepository:
    def add(self, case: Case) -> None:
        raise NotImplementedError

    def update(self, case: Case) -> None:
        raise NotImplementedError

    def get(self, tenant_id: str, case_id: str) -> Case | None:
        raise NotImplementedError

    def list(
        self,
        tenant_id: str,
        status: CaseStatus | None = None,
        pack: str | None = None,
    ) -> list[Case]:
        raise NotImplementedError


class InMemoryCaseRepository(CaseRepository):
    def __init__(self, cases: Iterable[Case] = ()) -> None:
        self._cases: dict[tuple[str, str], Case] = {}
        for case in cases:
            self.add(case)

    def add(self, case: Case) -> None:
        key = (case.tenant_id, case.id)
        if key in self._cases:
            raise ValueError(f"case '{case.id}' already exists for tenant")
        self._cases[key] = case

    def update(self, case: Case) -> None:
        key = (case.tenant_id, case.id)
        if key not in self._cases:
            raise ValueError(f"case '{case.id}' does not exist for tenant")
        self._cases[key] = case

    def get(self, tenant_id: str, case_id: str) -> Case | None:
        return self._cases.get((tenant_id, case_id))

    def list(
        self,
        tenant_id: str,
        status: CaseStatus | None = None,
        pack: str | None = None,
    ) -> list[Case]:
        cases = [
            case
            for (case_tenant, _), case in self._cases.items()
            if case_tenant == tenant_id
            and (status is None or case.status is status)
            and (pack is None or case.pack == pack)
        ]
        return sorted(cases, key=lambda case: (case.created_at, case.id), reverse=True)
