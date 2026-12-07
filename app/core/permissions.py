"""Authorization and tenant-ownership verification guards."""

from uuid import UUID

from app.core.exceptions import AuthorizationError


def assert_tenant_ownership(resource_user_id: UUID, authenticated_user_id: UUID) -> None:
    """Ensure a resource belongs strictly to the authenticated user (IDOR defense)."""
    if resource_user_id != authenticated_user_id:
        raise AuthorizationError("Access denied for the requested resource.")
