from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Concatenate

from app.logger import get_logger
from app.spotify.api import SpotifyClient
from app.spotify.auth import refresh_token
from app.spotify.errors import (
    SpotifyInvalidRefreshTokenError,
    SpotifyTokenExpiredError,
)
from app.spotify.models import Contextable, Track

from .db import get_session
from .models import User

logger = get_logger(__name__)


class UserNotLoggedInError(Exception):
    """Raised when a user is not logged in with Spotify."""


def with_token_refresh[**P, T](
    func: Callable[Concatenate[int, P], Awaitable[T]],
) -> Callable[Concatenate[int, P], Awaitable[T]]:
    async def wrapper(user_id: int, *args: P.args, **kwargs: P.kwargs) -> T:
        try:
            return await func(user_id, *args, **kwargs)
        except SpotifyTokenExpiredError:
            logger.info("Spotify token expired for user %d, refreshing", user_id)
            await refresh_user_spotify_token(user_id)
            return await func(user_id, *args, **kwargs)

    return wrapper


async def get_user_spotify_client(telegram_id: int) -> SpotifyClient | None:
    async with get_session() as session:
        user = await session.get(User, telegram_id)
        # Tokens are cleared (set to "") when a refresh fails; treat that as
        # logged out instead of retrying a refresh that can never succeed.
        if not user or not user.spotify_refresh_token:
            return None
        return SpotifyClient(
            access_token=user.spotify_access_token,
            refresh_token=user.spotify_refresh_token,
            expires_at=user.spotify_expires_at,
        )


async def refresh_user_spotify_token(telegram_id: int) -> None:
    async with get_session() as session:
        user = await session.get(User, telegram_id)
        if not user:
            return

        try:
            if not user.spotify_refresh_token:
                # Already cleared by a previous failed refresh; don't ask
                # Spotify to refresh an empty token.
                raise SpotifyInvalidRefreshTokenError()
            response = await refresh_token(user.spotify_refresh_token)
        except SpotifyInvalidRefreshTokenError:
            # Expected when the user revoked access, the token expired, or it
            # was already cleared; the caller prompts them to log in again.
            logger.warning(
                "Failed to refresh token for user %d. Clearing tokens.",
                telegram_id,
            )
            # Clear the user's Spotify tokens as they need to re-authenticate
            user.spotify_access_token = ""
            user.spotify_refresh_token = ""
            user.spotify_expires_at = datetime.now(UTC)
            session.add(user)
            await session.commit()
            raise

        user.spotify_access_token = response.access_token
        if response.refresh_token:
            user.spotify_refresh_token = response.refresh_token
        user.spotify_expires_at = datetime.now(UTC) + timedelta(
            seconds=response.expires_in
        )
        session.add(user)
        await session.commit()


@with_token_refresh
async def get_playback_data(user_id: int) -> tuple[Track | None, Contextable | None]:
    spotify_client = await get_user_spotify_client(user_id)
    if not spotify_client:
        logger.warning("No Spotify client for user %d", user_id)
        raise UserNotLoggedInError()

    async with spotify_client:
        status = await spotify_client.get_currently_playing()

        if not status or not status.track:
            logger.debug(
                "No track currently playing for user %d, using recently played", user_id
            )
            recently_played = await spotify_client.get_recently_played(limit=1)
            if not recently_played or not recently_played.items:
                logger.info("No recently played tracks for user %d", user_id)
                return None, None

            status = recently_played.items[0]

        context = None
        if status.context:
            context = await spotify_client.get_context_details(status.context)

        return status.track, context


@with_token_refresh
async def add_track_to_queue(user_id: int, track_id: str) -> bool:
    spotify_client = await get_user_spotify_client(user_id)
    if not spotify_client:
        logger.warning("No Spotify client for user %d", user_id)
        raise UserNotLoggedInError()

    async with spotify_client:
        await spotify_client.add_to_queue(track_id)
    logger.info("Added track %s to queue for user %d", track_id, user_id)
    return True


async def logout_user(telegram_id: int) -> bool:
    """Log out a user by deleting their Spotify tokens.

    Args:
        telegram_id: The Telegram user ID

    Returns:
        True if user was logged out, False if user was not found
    """
    async with get_session() as session:
        user = await session.get(User, telegram_id)
        if not user:
            logger.info("User %d not found, cannot logout", telegram_id)
            return False

        # Delete the user record entirely
        await session.delete(user)
        await session.commit()
        logger.info("User %d logged out successfully", telegram_id)
        return True
