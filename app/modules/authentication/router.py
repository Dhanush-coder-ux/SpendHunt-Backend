"""Authentication REST endpoints (/api/v1/auth/*)."""

from fastapi import APIRouter, Body, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.core.responses import APIResponse
from app.dependencies import (
    AuthContext,
    get_app_settings,
    get_current_auth_context,
    get_db,
    get_email_service,
    rate_limit,
)
from app.integrations.email import EmailService
from app.modules.authentication.schemas import (
    AuthenticatedUserResponse,
    AuthSessionResponse,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    LogoutRequest,
    MessageResponse,
    RefreshTokenRequest,
    RegisterRequest,
    ResendVerificationRequest,
    ResetPasswordRequest,
    TokenPairResponse,
    VerifyEmailRequest,
)
from app.modules.authentication.service import AuthService

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _get_auth_service(
    db: AsyncSession = Depends(get_db),
    email_service: EmailService = Depends(get_email_service),
    settings: Settings = Depends(get_app_settings),
) -> AuthService:
    return AuthService(session=db, email_service=email_service, settings=settings)


def _client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


@router.post(
    "/register",
    response_model=APIResponse[AuthSessionResponse],
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit(scope="auth_register", limit=10, window_seconds=60))],
    summary="Register a new user account",
)
async def register(
    payload: RegisterRequest,
    request: Request,
    service: AuthService = Depends(_get_auth_service),
) -> APIResponse[AuthSessionResponse]:
    """Create a user account, default profile/preferences, and initial authenticated session."""
    result = await service.register(
        payload=payload,
        user_agent=request.headers.get("User-Agent"),
        ip_address=_client_ip(request),
    )
    return APIResponse(data=result, message="Account created. Please verify your email.")


@router.post(
    "/login",
    response_model=APIResponse[AuthSessionResponse],
    dependencies=[Depends(rate_limit(scope="auth_login", limit=10, window_seconds=60))],
    summary="Authenticate with email and password",
)
async def login(
    payload: LoginRequest,
    request: Request,
    service: AuthService = Depends(_get_auth_service),
) -> APIResponse[AuthSessionResponse]:
    """Verify credentials and issue JWT access + rotating refresh tokens."""
    result = await service.login(
        payload=payload,
        user_agent=request.headers.get("User-Agent"),
        ip_address=_client_ip(request),
    )
    return APIResponse(data=result)


@router.post(
    "/refresh",
    response_model=APIResponse[TokenPairResponse],
    dependencies=[Depends(rate_limit(scope="auth_refresh", limit=30, window_seconds=60))],
    summary="Rotate refresh token and obtain a new token pair",
)
async def refresh_tokens(
    payload: RefreshTokenRequest,
    service: AuthService = Depends(_get_auth_service),
) -> APIResponse[TokenPairResponse]:
    """Rotate refresh token atomically with reuse detection."""
    tokens = await service.refresh_tokens(payload=payload)
    return APIResponse(data=tokens)


@router.post(
    "/logout",
    response_model=APIResponse[MessageResponse],
    summary="Log out current session",
)
async def logout(
    payload: LogoutRequest | None = Body(default=None),
    auth: AuthContext = Depends(get_current_auth_context),
    service: AuthService = Depends(_get_auth_service),
) -> APIResponse[MessageResponse]:
    """Revoke current session and associated refresh tokens."""
    result = await service.logout(
        user_id=auth.user.id,
        current_session_id=auth.session_id,
        payload=payload,
    )
    return APIResponse(data=result)


@router.post(
    "/logout-all",
    response_model=APIResponse[MessageResponse],
    summary="Log out from all active sessions",
)
async def logout_all(
    auth: AuthContext = Depends(get_current_auth_context),
    service: AuthService = Depends(_get_auth_service),
) -> APIResponse[MessageResponse]:
    """Revoke all active sessions and refresh tokens for the authenticated user."""
    result = await service.logout_all(user_id=auth.user.id)
    return APIResponse(data=result)


@router.post(
    "/verify-email",
    response_model=APIResponse[MessageResponse],
    dependencies=[Depends(rate_limit(scope="auth_verify_email", limit=15, window_seconds=60))],
    summary="Verify email address using verification token",
)
async def verify_email(
    payload: VerifyEmailRequest,
    service: AuthService = Depends(_get_auth_service),
) -> APIResponse[MessageResponse]:
    """Confirm email verification token and mark user verified."""
    result = await service.verify_email(payload=payload)
    return APIResponse(data=result)


@router.post(
    "/resend-verification",
    response_model=APIResponse[MessageResponse],
    dependencies=[
        Depends(rate_limit(scope="auth_resend_verification", limit=5, window_seconds=60))
    ],
    summary="Resend email verification token",
)
async def resend_verification(
    payload: ResendVerificationRequest,
    service: AuthService = Depends(_get_auth_service),
) -> APIResponse[MessageResponse]:
    """Send a fresh verification email if an unverified account exists."""
    result = await service.resend_verification(payload=payload)
    return APIResponse(data=result)


@router.post(
    "/forgot-password",
    response_model=APIResponse[MessageResponse],
    dependencies=[Depends(rate_limit(scope="auth_forgot_password", limit=5, window_seconds=60))],
    summary="Initiate password reset workflow",
)
async def forgot_password(
    payload: ForgotPasswordRequest,
    service: AuthService = Depends(_get_auth_service),
) -> APIResponse[MessageResponse]:
    """Send password reset instructions without disclosing account existence."""
    result = await service.forgot_password(payload=payload)
    return APIResponse(data=result)


@router.post(
    "/reset-password",
    response_model=APIResponse[MessageResponse],
    dependencies=[Depends(rate_limit(scope="auth_reset_password", limit=10, window_seconds=60))],
    summary="Complete password reset with reset token",
)
async def reset_password(
    payload: ResetPasswordRequest,
    service: AuthService = Depends(_get_auth_service),
) -> APIResponse[MessageResponse]:
    """Update password using valid reset token and revoke active sessions."""
    result = await service.reset_password(payload=payload)
    return APIResponse(data=result)


@router.post(
    "/change-password",
    response_model=APIResponse[MessageResponse],
    dependencies=[Depends(rate_limit(scope="auth_change_password", limit=10, window_seconds=60))],
    summary="Change password while authenticated",
)
async def change_password(
    payload: ChangePasswordRequest,
    auth: AuthContext = Depends(get_current_auth_context),
    service: AuthService = Depends(_get_auth_service),
) -> APIResponse[MessageResponse]:
    """Verify current password, update password hash, and revoke sessions."""
    result = await service.change_password(user_id=auth.user.id, payload=payload)
    return APIResponse(data=result)


@router.get(
    "/me",
    response_model=APIResponse[AuthenticatedUserResponse],
    summary="Get current authenticated user",
)
async def get_me(
    auth: AuthContext = Depends(get_current_auth_context),
    service: AuthService = Depends(_get_auth_service),
) -> APIResponse[AuthenticatedUserResponse]:
    """Return authenticated user metadata derived from verified token."""
    user_dto = await service.get_me(user=auth.user)
    return APIResponse(data=user_dto)
