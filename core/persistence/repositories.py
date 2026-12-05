from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Engine, String, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column

from core.approvals.models import Approval, ApprovalStatus
from core.approvals.repository import ApprovalRepository
from core.decisions.models import Case, CaseStatus
from core.decisions.repository import CaseRepository
from core.persistence.database import Base


class CaseRow(Base):
    __tablename__ = "cases"

    tenant_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    pack: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(32), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)


class ApprovalRow(Base):
    __tablename__ = "approvals"

    tenant_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    case_id: Mapped[str] = mapped_column(String(128), index=True)
    status: Mapped[str] = mapped_column(String(32), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)


class PostgresCaseRepository(CaseRepository):
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, case: Case) -> None:
        row = CaseRow(
            tenant_id=case.tenant_id,
            id=case.id,
            pack=case.pack,
            status=case.status.value,
            created_at=case.created_at,
            updated_at=case.updated_at,
            payload=case.model_dump(mode="json"),
        )
        try:
            with Session(self._engine) as session:
                session.add(row)
                session.commit()
        except IntegrityError as exc:
            raise ValueError(f"case '{case.id}' already exists") from exc

    def update(self, case: Case) -> None:
        with Session(self._engine) as session:
            row = session.get(CaseRow, (case.tenant_id, case.id))
            if row is None:
                raise ValueError(f"case '{case.id}' does not exist")
            row.pack = case.pack
            row.status = case.status.value
            row.updated_at = case.updated_at
            row.payload = case.model_dump(mode="json")
            session.commit()

    def get(self, tenant_id: str, case_id: str) -> Case | None:
        with Session(self._engine) as session:
            row = session.get(CaseRow, (tenant_id, case_id))
            return Case.model_validate(row.payload) if row else None

    def list(
        self,
        tenant_id: str,
        status: CaseStatus | None = None,
        pack: str | None = None,
    ) -> list[Case]:
        query = select(CaseRow).where(CaseRow.tenant_id == tenant_id)
        if status is not None:
            query = query.where(CaseRow.status == status.value)
        if pack is not None:
            query = query.where(CaseRow.pack == pack)
        query = query.order_by(CaseRow.created_at.desc(), CaseRow.id.desc())
        with Session(self._engine) as session:
            return [Case.model_validate(row.payload) for row in session.scalars(query)]


class PostgresApprovalRepository(ApprovalRepository):
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, approval: Approval) -> None:
        row = ApprovalRow(
            tenant_id=approval.tenant_id,
            id=approval.id,
            case_id=approval.case_id,
            status=approval.status.value,
            created_at=approval.created_at,
            payload=approval.model_dump(mode="json"),
        )
        try:
            with Session(self._engine) as session:
                session.add(row)
                session.commit()
        except IntegrityError as exc:
            raise ValueError(f"approval '{approval.id}' already exists") from exc

    def update(self, approval: Approval) -> None:
        with Session(self._engine) as session:
            row = session.get(ApprovalRow, (approval.tenant_id, approval.id))
            if row is None:
                raise ValueError(f"approval '{approval.id}' does not exist")
            row.status = approval.status.value
            row.case_id = approval.case_id
            row.payload = approval.model_dump(mode="json")
            session.commit()

    def get(self, tenant_id: str, approval_id: str) -> Approval | None:
        with Session(self._engine) as session:
            row = session.get(ApprovalRow, (tenant_id, approval_id))
            return Approval.model_validate(row.payload) if row else None

    def list(self, tenant_id: str, status: ApprovalStatus | None = None) -> list[Approval]:
        query = select(ApprovalRow).where(ApprovalRow.tenant_id == tenant_id)
        if status is not None:
            query = query.where(ApprovalRow.status == status.value)
        query = query.order_by(ApprovalRow.created_at.desc(), ApprovalRow.id.desc())
        with Session(self._engine) as session:
            return [Approval.model_validate(row.payload) for row in session.scalars(query)]
