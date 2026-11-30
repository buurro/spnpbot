"""Tests for database error handling."""

from datetime import UTC

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db import get_async_database_url, get_session


@pytest.mark.asyncio
async def test_get_session_success() -> None:
    """Test get_session returns a valid session."""
    async with get_session() as session:
        assert session is not None


def test_get_async_database_url_sqlite() -> None:
    """Test _get_async_database_url converts sqlite URL correctly."""
    url = "sqlite:///path/to/db.sqlite"
    expected = "sqlite+aiosqlite:///path/to/db.sqlite"
    assert get_async_database_url(url) == expected


def test_get_async_database_url_postgresql() -> None:
    """Test _get_async_database_url converts postgresql URL correctly."""
    url = "postgresql://user:pass@localhost/db"
    expected = "postgresql+psycopg://user:pass@localhost/db"
    assert get_async_database_url(url) == expected


def test_get_async_database_url_postgresql_psycopg() -> None:
    """Test _get_async_database_url handles existing psycopg driver."""
    url = "postgresql+psycopg://user:pass@localhost/db"
    expected = "postgresql+psycopg://user:pass@localhost/db"
    assert get_async_database_url(url) == expected


def test_get_async_database_url_other() -> None:
    """Test _get_async_database_url returns other URLs unchanged."""
    url = "mysql://user:pass@localhost/db"
    assert get_async_database_url(url) == url


@pytest.mark.asyncio
async def test_large_telegram_id(test_db: AsyncEngine) -> None:
    """Test that large Telegram IDs (exceeding 32-bit int) are handled correctly."""
    from datetime import datetime, timedelta

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.models import User

    # Use a real Telegram ID that exceeds 32-bit INTEGER max (2,147,483,647)
    # This is the ID from the error log that caused the overflow
    large_telegram_id = 5272036395

    async with AsyncSession(test_db, expire_on_commit=False) as session:
        # Create user with large ID
        user = User(
            telegram_id=large_telegram_id,
            spotify_access_token="test_access_token",
            spotify_refresh_token="test_refresh_token",
            spotify_expires_at=datetime.now(UTC) + timedelta(hours=1),
        )
        session.add(user)
        await session.commit()

    # Verify we can retrieve the user by large ID
    async with AsyncSession(test_db, expire_on_commit=False) as session:
        retrieved_user = await session.get(User, large_telegram_id)
        assert retrieved_user is not None
        assert retrieved_user.telegram_id == large_telegram_id
        assert retrieved_user.spotify_access_token == "test_access_token"

    # Clean up
    async with AsyncSession(test_db, expire_on_commit=False) as session:
        user = await session.get(User, large_telegram_id)
        if user:
            await session.delete(user)
            await session.commit()


@pytest.mark.asyncio
async def test_tokens_encrypted_at_rest(test_db: AsyncEngine) -> None:
    from datetime import datetime

    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.encryption import decrypt
    from app.models import User

    async with AsyncSession(test_db) as session:
        session.add(
            User(
                telegram_id=1,
                spotify_access_token="access",
                spotify_refresh_token="refresh",
                spotify_expires_at=datetime.now(UTC),
            )
        )
        await session.commit()

    async with AsyncSession(test_db) as session:
        row = (
            await session.execute(
                text("SELECT spotify_access_token, spotify_refresh_token FROM user")
            )
        ).one()
        assert [decrypt(v) for v in row] == ["access", "refresh"]

        user = await session.get(User, 1)
        assert user is not None
        assert user.spotify_access_token == "access"
