"""User profile, preferences, and session management REST endpoints (/api/v1/users/*)."""

from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.responses import APIResponse
from app.dependencies import AuthContext, get_current_auth_context, get_db
from app.modules.authentication.schemas import MessageResponse
from app.modules.users.schemas import (
    UserPreferencesResponse,
    UserPreferencesUpdate,
    UserProfileResponse,
    UserProfileUpdate,
    UserSessionResponse,
)
from app.modules.users.service import UserService

router = APIRouter(prefix="/users", tags=["Users"])


def _get_user_service(db: AsyncSession = Depends(get_db)) -> UserService:
    return UserService(session=db)


@router.get(
    "/profile",
    response_model=APIResponse[UserProfileResponse],
    summary="Get authenticated user profile",
)
async def get_profile(
    auth: AuthContext = Depends(get_current_auth_context),
    service: UserService = Depends(_get_user_service),
) -> APIResponse[UserProfileResponse]:
    """Fetch profile belonging strictly to the authenticated user."""
    profile = await service.get_profile(user_id=auth.user.id)
    return APIResponse(data=profile)


@router.patch(
    "/profile",
    response_model=APIResponse[UserProfileResponse],
    summary="Update authenticated user profile",
)
async def update_profile(
    payload: UserProfileUpdate,
    auth: AuthContext = Depends(get_current_auth_context),
    service: UserService = Depends(_get_user_service),
) -> APIResponse[UserProfileResponse]:
    """Update profile fields for the authenticated user."""
    profile = await service.update_profile(user_id=auth.user.id, payload=payload)
    return APIResponse(data=profile)


@router.get(
    "/preferences",
    response_model=APIResponse[UserPreferencesResponse],
    summary="Get authenticated user preferences",
)
async def get_preferences(
    auth: AuthContext = Depends(get_current_auth_context),
    service: UserService = Depends(_get_user_service),
) -> APIResponse[UserPreferencesResponse]:
    """Fetch currency, timezone, notification, and appearance preferences."""
    prefs = await service.get_preferences(user_id=auth.user.id)
    return APIResponse(data=prefs)


@router.patch(
    "/preferences",
    response_model=APIResponse[UserPreferencesResponse],
    summary="Update authenticated user preferences",
)
async def update_preferences(
    payload: UserPreferencesUpdate,
    auth: AuthContext = Depends(get_current_auth_context),
    service: UserService = Depends(_get_user_service),
) -> APIResponse[UserPreferencesResponse]:
    """Update currency, timezone, notification, or appearance preferences."""
    prefs = await service.update_preferences(user_id=auth.user.id, payload=payload)
    return APIResponse(data=prefs)


@router.get(
    "/sessions",
    response_model=APIResponse[list[UserSessionResponse]],
    summary="List authenticated user sessions",
)
async def list_sessions(
    auth: AuthContext = Depends(get_current_auth_context),
    service: UserService = Depends(_get_user_service),
) -> APIResponse[list[UserSessionResponse]]:
    """List active and historical sessions for the authenticated user."""
    sessions = await service.list_sessions(
        user_id=auth.user.id,
        current_session_id=auth.session_id,
    )
    return APIResponse(data=sessions)


@router.delete(
    "/sessions/{session_id}",
    response_model=APIResponse[MessageResponse],
    summary="Revoke a user session",
)
async def revoke_session(
    session_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: UserService = Depends(_get_user_service),
) -> APIResponse[MessageResponse]:
    """Revoke a target session belonging strictly to the authenticated user."""
    await service.revoke_session(user_id=auth.user.id, session_id=session_id)
    return APIResponse(data=MessageResponse(message="Session revoked successfully."))
