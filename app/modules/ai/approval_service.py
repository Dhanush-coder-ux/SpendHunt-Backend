"""Human-in-the-loop approval service executing validated mutations only on user confirmation."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from pydantic import ValidationError as PydanticValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ai.exceptions import (
    ActionProposalNotFoundError,
    ActionProposalStateError,
    ActionProposalValidationError,
)
from app.modules.ai.models import AIProposedAction
from app.modules.ai.repository import AIRepository
from app.modules.ai.schemas import ActionTypeLiteral, AIProposedActionResponse
from app.modules.audit.service import AuditService
from app.modules.budgets.schemas import BudgetCreate
from app.modules.budgets.service import BudgetService
from app.modules.savings.schemas import SavingsGoalCreate, SavingsGoalUpdate
from app.modules.savings.service import SavingsService
from app.modules.transactions.schemas import TransactionCreate
from app.modules.transactions.service import TransactionService
from app.modules.users.schemas import UserPreferencesUpdate
from app.modules.users.service import UserService

_ALLOWED_PROPOSAL_TYPES: frozenset[str] = frozenset(
    {
        "create_budget",
        "create_savings_goal",
        "update_savings_goal",
        "create_transaction",
        "update_preferences",
    }
)


class AIApprovalService:
    """Validates AI-proposed actions, requires explicit approval, and delegates execution safely."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repo = AIRepository(session)
        self._audit = AuditService(session)

    @staticmethod
    def validate_proposal_payload(action_type: str, payload: dict[str, Any]) -> None:
        """Strictly validate proposed mutation parameters before persisting proposal."""
        if action_type not in _ALLOWED_PROPOSAL_TYPES:
            raise ActionProposalValidationError(
                message=f"Action type '{action_type}' is not permitted for AI proposals."
            )
        try:
            if action_type == "create_budget":
                BudgetCreate.model_validate(payload)
            elif action_type == "create_savings_goal":
                SavingsGoalCreate.model_validate(payload)
            elif action_type == "update_savings_goal":
                if "goal_id" not in payload:
                    raise ValueError("goal_id is required for update_savings_goal.")
                UUID(str(payload["goal_id"]))
                SavingsGoalUpdate.model_validate(
                    {k: v for k, v in payload.items() if k != "goal_id"}
                )
            elif action_type == "create_transaction":
                TransactionCreate.model_validate(payload)
            elif action_type == "update_preferences":
                UserPreferencesUpdate.model_validate(payload)
        except (PydanticValidationError, ValueError) as exc:
            raise ActionProposalValidationError(
                message=f"Invalid proposed action payload: {exc}"
            ) from exc

    async def create_proposal(
        self,
        *,
        user_id: UUID,
        conversation_id: UUID,
        message_id: UUID | None,
        action_type: ActionTypeLiteral,
        title: str,
        description: str,
        payload_json: dict[str, Any],
    ) -> AIProposedAction:
        self.validate_proposal_payload(action_type, payload_json)
        action = AIProposedAction(
            conversation_id=conversation_id,
            message_id=message_id,
            user_id=user_id,
            action_type=action_type,
            title=title,
            description=description,
            payload_json=payload_json,
            status="pending",
        )
        await self._repo.create_proposed_action(action)
        await self._audit.record(
            user_id=user_id,
            action="ai_action.proposed",
            entity_type="ai_proposed_action",
            entity_id=action.id,
            metadata={"action_type": action_type, "conversation_id": str(conversation_id)},
        )
        return action

    async def approve_action(
        self,
        *,
        user_id: UUID,
        action_id: UUID,
        reason: str | None = None,
    ) -> AIProposedActionResponse:
        """Execute a pending user-owned proposal via authoritative domain services."""
        action = await self._repo.get_action_for_user(
            action_id=action_id, user_id=user_id, with_for_update=True
        )
        if action is None:
            raise ActionProposalNotFoundError(message="Proposed AI action not found.")
        if action.status != "pending":
            raise ActionProposalStateError(
                message=f"Proposed action is already '{action.status}' and cannot be approved."
            )

        self.validate_proposal_payload(action.action_type, action.payload_json)
        action.status = "approved"
        action.reviewed_at = datetime.now(UTC)

        try:
            entity_id, result_summary = await self._execute_domain_action(
                user_id=user_id,
                action_type=action.action_type,
                payload=action.payload_json,
            )
            action.status = "executed"
            action.executed_entity_id = entity_id
            action.execution_result_json = result_summary
        except Exception as exc:
            action.status = "failed"
            action.error_message = str(exc)[:500]
            await self._audit.record(
                user_id=user_id,
                action="ai_action.execution_failed",
                entity_type="ai_proposed_action",
                entity_id=action.id,
                metadata={"action_type": action.action_type, "error": str(exc)[:200]},
            )
            await self._session.commit()
            raise

        await self._audit.record(
            user_id=user_id,
            action="ai_action.approved_and_executed",
            entity_type="ai_proposed_action",
            entity_id=action.id,
            metadata={
                "action_type": action.action_type,
                "executed_entity_id": str(entity_id) if entity_id else None,
                "reason": reason,
            },
        )
        await self._session.commit()
        await self._session.refresh(action)
        return AIProposedActionResponse.model_validate(action)

    async def reject_action(
        self,
        *,
        user_id: UUID,
        action_id: UUID,
        reason: str | None = None,
    ) -> AIProposedActionResponse:
        action = await self._repo.get_action_for_user(
            action_id=action_id, user_id=user_id, with_for_update=True
        )
        if action is None:
            raise ActionProposalNotFoundError(message="Proposed AI action not found.")
        if action.status != "pending":
            raise ActionProposalStateError(
                message=f"Proposed action is already '{action.status}' and cannot be rejected."
            )

        action.status = "rejected"
        action.reviewed_at = datetime.now(UTC)
        await self._audit.record(
            user_id=user_id,
            action="ai_action.rejected",
            entity_type="ai_proposed_action",
            entity_id=action.id,
            metadata={"action_type": action.action_type, "reason": reason},
        )
        await self._session.commit()
        await self._session.refresh(action)
        return AIProposedActionResponse.model_validate(action)

    async def _execute_domain_action(
        self,
        *,
        user_id: UUID,
        action_type: str,
        payload: dict[str, Any],
    ) -> tuple[UUID | None, dict[str, Any]]:
        if action_type == "create_budget":
            res_b = await BudgetService(self._session).create_budget(
                user_id=user_id, payload=BudgetCreate.model_validate(payload)
            )
            return res_b.id, res_b.model_dump(mode="json")

        if action_type == "create_savings_goal":
            res_g = await SavingsService(self._session).create_goal(
                user_id=user_id, payload=SavingsGoalCreate.model_validate(payload)
            )
            return res_g.id, res_g.model_dump(mode="json")

        if action_type == "update_savings_goal":
            gid = UUID(str(payload["goal_id"]))
            upd = SavingsGoalUpdate.model_validate(
                {k: v for k, v in payload.items() if k != "goal_id"}
            )
            res_u = await SavingsService(self._session).update_goal(
                user_id=user_id, goal_id=gid, payload=upd
            )
            return res_u.id, res_u.model_dump(mode="json")

        if action_type == "create_transaction":
            res_t, _ = await TransactionService(self._session).create_transaction(
                user_id=user_id, payload=TransactionCreate.model_validate(payload)
            )
            return res_t.id, res_t.model_dump(mode="json")

        if action_type == "update_preferences":
            res_p = await UserService(self._session).update_preferences(
                user_id=user_id, payload=UserPreferencesUpdate.model_validate(payload)
            )
            return user_id, res_p.model_dump(mode="json")

        raise ActionProposalValidationError(message=f"Unsupported action_type '{action_type}'.")
