"""Application service for user profiles, preferences, and session management."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.authentication.exceptions import SessionNotFoundError
from app.modules.users.exceptions import UserNotFoundError
from app.modules.users.repository import UserRepository
from app.modules.users.schemas import (
    UserPreferencesResponse,
    UserPreferencesUpdate,
    UserProfileResponse,
    UserProfileUpdate,
    UserSessionResponse,
)


class UserService:
    """Encapsulates user profile, preferences, and active session use cases."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repo = UserRepository(session)

    async def get_profile(self, *, user_id: UUID) -> UserProfileResponse:
        """Return authenticated user's profile."""
        user = await self._repo.get_by_id(user_id, with_relations=True)
        if user is None or user.profile is None:
            raise UserNotFoundError()

        return UserProfileResponse(
            id=user.profile.id,
            user_id=user.id,
            email=user.email,
            full_name=user.profile.full_name,
            profile_image_url=user.profile.profile_image_url,
            phone_number=user.profile.phone_number,
            primary_goal=user.profile.primary_goal,
            budgeting_style=user.profile.budgeting_style,
            monthly_income=user.profile.monthly_income,
            is_verified=user.is_verified,
            created_at=user.profile.created_at,
            updated_at=user.profile.updated_at,
        )

    async def update_profile(
        self, *, user_id: UUID, payload: UserProfileUpdate
    ) -> UserProfileResponse:
        """Update authenticated user's profile fields."""
        user = await self._repo.get_by_id(user_id, with_relations=True)
        if user is None or user.profile is None:
            raise UserNotFoundError()

        updates = payload.model_dump(exclude_unset=True)
        if updates:
            await self._repo.update_profile(user.profile, updates)
            await self._session.commit()
            await self._session.refresh(user.profile)

        return UserProfileResponse(
            id=user.profile.id,
            user_id=user.id,
            email=user.email,
            full_name=user.profile.full_name,
            profile_image_url=user.profile.profile_image_url,
            phone_number=user.profile.phone_number,
            primary_goal=user.profile.primary_goal,
            budgeting_style=user.profile.budgeting_style,
            monthly_income=user.profile.monthly_income,
            is_verified=user.is_verified,
            created_at=user.profile.created_at,
            updated_at=user.profile.updated_at,
        )

    async def get_preferences(self, *, user_id: UUID) -> UserPreferencesResponse:
        """Return authenticated user's preferences."""
        prefs = await self._repo.get_preferences_by_user_id(user_id)
        if prefs is None:
            raise UserNotFoundError("User preferences were not found.")
        return UserPreferencesResponse.model_validate(prefs)

    async def update_preferences(
        self, *, user_id: UUID, payload: UserPreferencesUpdate
    ) -> UserPreferencesResponse:
        """Update authenticated user's preferences."""
        prefs = await self._repo.get_preferences_by_user_id(user_id)
        if prefs is None:
            raise UserNotFoundError("User preferences were not found.")

        updates = payload.model_dump(exclude_unset=True)
        if "appearance" in updates and "is_dark_mode" not in updates:
            if updates["appearance"] == "dark":
                updates["is_dark_mode"] = True
            elif updates["appearance"] == "light":
                updates["is_dark_mode"] = False
        elif "is_dark_mode" in updates and "appearance" not in updates:
            updates["appearance"] = "dark" if updates["is_dark_mode"] else "light"

        if updates:
            await self._repo.update_preferences(prefs, updates)
            await self._session.commit()
            await self._session.refresh(prefs)

        return UserPreferencesResponse.model_validate(prefs)

    async def list_sessions(
        self, *, user_id: UUID, current_session_id: UUID | None = None
    ) -> list[UserSessionResponse]:
        """List all sessions owned by the authenticated user."""
        sessions = await self._repo.list_sessions_for_user(user_id)
        items: list[UserSessionResponse] = []
        for s in sessions:
            dto = UserSessionResponse.model_validate(s)
            dto.is_current = current_session_id is not None and s.id == current_session_id
            items.append(dto)
        return items

    async def revoke_session(self, *, user_id: UUID, session_id: UUID) -> None:
        """Revoke a specific session only if owned by the authenticated user."""
        existing = await self._repo.get_session_for_user(session_id=session_id, user_id=user_id)
        if existing is None:
            raise SessionNotFoundError()

        await self._repo.revoke_session_for_user(
            session_id=session_id,
            user_id=user_id,
            revoked_at=datetime.now(UTC),
            reason="user_revoked_session",
        )
        await self._session.commit()
