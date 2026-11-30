from datetime import UTC, datetime

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    Dialect,
    String,
    TypeDecorator,
    event,
)
from sqlmodel import Field, SQLModel

from app.encryption import decrypt, encrypt


class EncryptedString(TypeDecorator[str]):
    impl = String
    cache_ok = True

    def process_bind_param(self, value: str | None, dialect: Dialect) -> str | None:
        return None if value is None else encrypt(value)

    def process_result_value(self, value: str | None, dialect: Dialect) -> str | None:
        return None if value is None else decrypt(value)


class User(SQLModel, table=True):
    telegram_id: int = Field(primary_key=True, sa_type=BigInteger)

    spotify_access_token: str = Field(sa_type=EncryptedString, nullable=False)
    spotify_refresh_token: str = Field(sa_type=EncryptedString, nullable=False)
    spotify_expires_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False)
    )

    created_at: datetime | None = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True)),
    )
    updated_at: datetime | None = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), onupdate=lambda: datetime.now(UTC)),
    )


@event.listens_for(User, "load")
def fix_timezone(target: User, context: object) -> None:
    # Ensure all datetime fields are treated as UTC (SQLite doesn't preserve timezone)
    if target.spotify_expires_at and target.spotify_expires_at.tzinfo is None:
        target.spotify_expires_at = target.spotify_expires_at.replace(tzinfo=UTC)

    if target.created_at and target.created_at.tzinfo is None:
        target.created_at = target.created_at.replace(tzinfo=UTC)

    if target.updated_at and target.updated_at.tzinfo is None:
        target.updated_at = target.updated_at.replace(tzinfo=UTC)
