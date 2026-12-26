"""Each visitor gets a new in-memory SQLite connection."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from functools import wraps
from typing import Any

from sqlalchemy import (
    JSON,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    create_engine,
    select,
)
from sqlalchemy import update as sql_update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from sqlalchemy.pool import StaticPool


class StorageError(RuntimeError):
    """A public-safe error that never contains credentials or receipt parameters."""


def storage_operation(function):
    @wraps(function)
    def guarded(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except SQLAlchemyError:
            raise StorageError(
                "Temporary storage is unavailable. Refresh to start over."
            ) from None

    return guarded


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def next_review_version(previous: str) -> str:
    """Advance even when the clock repeats or moves backwards between edits."""
    now = utc_now()
    try:
        prior_time = datetime.fromisoformat(previous)
    except ValueError:
        # An unknown client version will not match the conditional SQL update.
        return now
    if prior_time.tzinfo is None:
        prior_time = prior_time.replace(tzinfo=UTC)
    if datetime.fromisoformat(now) <= prior_time:
        return (prior_time + timedelta(microseconds=1)).isoformat()
    return now


class Base(DeclarativeBase):
    pass


class ReceiptRow(Base):
    __tablename__ = "receipts"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    filename: Mapped[str] = mapped_column(String(255))
    image_path: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), default="needs_review")
    mode: Mapped[str] = mapped_column(String(16))
    original: Mapped[dict[str, Any]] = mapped_column(JSON)
    raw_response: Mapped[str | None] = mapped_column(Text, nullable=True)
    current: Mapped[dict[str, Any]] = mapped_column(JSON)
    warnings: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    model_id: Mapped[str] = mapped_column(String(255))
    prompt_version: Mapped[str] = mapped_column(String(64))
    latency_ms: Mapped[int] = mapped_column(Integer)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[str] = mapped_column(String(40))
    updated_at: Mapped[str] = mapped_column(String(40))


class ReceiptImageRow(Base):
    __tablename__ = "receipt_images"

    receipt_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("receipts.id", ondelete="CASCADE"), primary_key=True
    )
    mime_type: Mapped[str] = mapped_column(String(32))
    content: Mapped[bytes] = mapped_column(LargeBinary)


def row_to_dict(row: ReceiptRow) -> dict[str, Any]:
    return {
        column.name: getattr(row, column.name)
        for column in ReceiptRow.__table__.columns
    }


class ReceiptStore:
    def __init__(self):
        self.engine = create_engine(
            "sqlite://",
            poolclass=StaticPool,
            hide_parameters=True,
            connect_args={"check_same_thread": False},
        )
        self.sessions = sessionmaker(self.engine, expire_on_commit=False)
        Base.metadata.create_all(self.engine)

    def close(self) -> None:
        self.engine.dispose()

    @storage_operation
    def get(self, receipt_id: str) -> dict[str, Any] | None:
        with self.sessions() as session:
            row = session.get(ReceiptRow, receipt_id)
            return row_to_dict(row) if row else None

    @storage_operation
    def find_by_fingerprint(self, fingerprint: str) -> dict[str, Any] | None:
        with self.sessions() as session:
            row = session.scalar(
                select(ReceiptRow).where(ReceiptRow.fingerprint == fingerprint)
            )
            return row_to_dict(row) if row else None

    @storage_operation
    def list(self, *, approved_only: bool = False) -> list[dict[str, Any]]:
        statement = select(ReceiptRow).order_by(ReceiptRow.created_at.desc())
        if approved_only:
            statement = statement.where(ReceiptRow.status == "approved")
        with self.sessions() as session:
            return [row_to_dict(row) for row in session.scalars(statement)]

    @storage_operation
    def insert(
        self,
        values: dict[str, Any],
        *,
        image_content: bytes | None = None,
        mime_type: str = "image/jpeg",
    ) -> dict[str, Any]:
        with self.sessions() as session:
            row = ReceiptRow(**values)
            session.add(row)
            if image_content is not None:
                session.flush()
                session.add(
                    ReceiptImageRow(
                        receipt_id=row.id, content=image_content, mime_type=mime_type
                    )
                )
            session.commit()
            return row_to_dict(row)

    @storage_operation
    def get_image(self, receipt_id: str) -> tuple[bytes, str] | None:
        with self.sessions() as session:
            image = session.get(ReceiptImageRow, receipt_id)
            if image is not None:
                return bytes(image.content), image.mime_type
        return None

    @storage_operation
    def update(
        self,
        receipt_id: str,
        *,
        expected_updated_at: str,
        current: dict[str, Any],
        warnings: list[dict[str, Any]],
        status: str,
    ) -> dict[str, Any] | None:
        with self.sessions() as session:
            row = session.scalar(
                sql_update(ReceiptRow)
                .where(
                    ReceiptRow.id == receipt_id,
                    ReceiptRow.updated_at == expected_updated_at,
                )
                .values(
                    current=current,
                    warnings=warnings,
                    status=status,
                    updated_at=next_review_version(expected_updated_at),
                )
                .returning(ReceiptRow)
            )
            if row is None:
                return None
            session.commit()
            return row_to_dict(row)
