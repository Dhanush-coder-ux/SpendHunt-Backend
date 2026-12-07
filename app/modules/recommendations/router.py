"""FastAPI routers for /recommendations, /financial-simulations, and /action-plans."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE
from app.core.responses import APIResponse, PaginatedResponse, PaginationMeta
from app.dependencies import (
    AuthContext,
    get_current_auth_context,
    get_db,
    get_redis,
    rate_limit,
)
from app.modules.authentication.schemas import MessageResponse
from app.modules.recommendations.schemas import (
    ActionItemCreateRequest,
    ActionItemUpdateRequest,
    ActionPlanCreateRequest,
    ActionPlanResponse,
    ActionPlanStatusLiteral,
    ActionPlanUpdateRequest,
    FinancialScenarioCreateRequest,
    FinancialScenarioResponse,
    RecommendationAcceptRequest,
    RecommendationCategoryLiteral,
    RecommendationDismissRequest,
    RecommendationFeedbackCreate,
    RecommendationFeedbackResponse,
    RecommendationGenerateRequest,
    RecommendationOverviewResponse,
    RecommendationPreferenceResponse,
    RecommendationPreferenceUpdate,
    RecommendationResponse,
    RecommendationStatusLiteral,
)
from app.modules.recommendations.service import RecommendationService

recommendations_router = APIRouter(prefix="/recommendations", tags=["Recommendations"])
simulations_router = APIRouter(prefix="/financial-simulations", tags=["Financial Simulations"])
action_plans_router = APIRouter(prefix="/action-plans", tags=["Financial Action Plans"])


def _get_service(
    db: AsyncSession = Depends(get_db),
    redis_client: Redis = Depends(get_redis),
) -> RecommendationService:
    return RecommendationService(session=db, redis_client=redis_client)


# ------------------------------------------------------------------
# Recommendations (/api/v1/recommendations/*)
# ------------------------------------------------------------------


@recommendations_router.get(
    "/overview",
    response_model=APIResponse[RecommendationOverviewResponse],
    summary="Get active recommendation summary and deterministic M8 intelligence bundle",
)
async def get_recommendation_overview(
    currency: str = Query(default="INR", min_length=3, max_length=3),
    auth: AuthContext = Depends(get_current_auth_context),
    service: RecommendationService = Depends(_get_service),
) -> APIResponse[RecommendationOverviewResponse]:
    res = await service.get_overview(user_id=auth.user.id, currency=currency.upper())
    return APIResponse(data=res)


@recommendations_router.get(
    "/active",
    response_model=APIResponse[list[RecommendationResponse]],
    summary="List active prioritized recommendations for authenticated user",
)
async def list_active_recommendations(
    currency: str | None = Query(default=None, min_length=3, max_length=3),
    auth: AuthContext = Depends(get_current_auth_context),
    service: RecommendationService = Depends(_get_service),
) -> APIResponse[list[RecommendationResponse]]:
    rows = await service.list_active(
        user_id=auth.user.id, currency=currency.upper() if currency else None
    )
    return APIResponse(data=[RecommendationResponse.model_validate(r) for r in rows])


@recommendations_router.get(
    "/history",
    response_model=PaginatedResponse[RecommendationResponse],
    summary="List historical recommendations with status and category filters",
)
async def list_recommendation_history(
    status_filter: RecommendationStatusLiteral | None = Query(default=None, alias="status"),
    category: RecommendationCategoryLiteral | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    auth: AuthContext = Depends(get_current_auth_context),
    service: RecommendationService = Depends(_get_service),
) -> PaginatedResponse[RecommendationResponse]:
    items, total = await service.list_history(
        user_id=auth.user.id,
        status=status_filter,
        category=category,
        page=page,
        page_size=page_size,
    )
    total_pages = max(1, (total + page_size - 1) // page_size)
    return PaginatedResponse(
        data=[RecommendationResponse.model_validate(i) for i in items],
        meta=PaginationMeta(
            page=page, page_size=page_size, total_items=total, total_pages=total_pages
        ),
    )


@recommendations_router.post(
    "/generate",
    response_model=APIResponse[list[RecommendationResponse]],
    dependencies=[Depends(rate_limit(scope="rec_generate", limit=15, window_seconds=60))],
    summary="Run deterministic M8 intelligence rules and generate prioritized recommendations",
)
async def generate_recommendations(
    payload: RecommendationGenerateRequest,
    auth: AuthContext = Depends(get_current_auth_context),
    service: RecommendationService = Depends(_get_service),
) -> APIResponse[list[RecommendationResponse]]:
    rows = await service.generate_recommendations(user_id=auth.user.id, payload=payload)
    return APIResponse(data=[RecommendationResponse.model_validate(r) for r in rows])


@recommendations_router.get(
    "/preferences",
    response_model=APIResponse[RecommendationPreferenceResponse],
    summary="Get user recommendation preferences, targets, and category controls",
)
async def get_recommendation_preferences(
    auth: AuthContext = Depends(get_current_auth_context),
    service: RecommendationService = Depends(_get_service),
) -> APIResponse[RecommendationPreferenceResponse]:
    pref = await service.get_preferences(user_id=auth.user.id)
    return APIResponse(data=RecommendationPreferenceResponse.model_validate(pref))


@recommendations_router.patch(
    "/preferences",
    response_model=APIResponse[RecommendationPreferenceResponse],
    summary="Update disabled categories, explanation style, targets, and frequency",
)
async def update_recommendation_preferences(
    payload: RecommendationPreferenceUpdate,
    auth: AuthContext = Depends(get_current_auth_context),
    service: RecommendationService = Depends(_get_service),
) -> APIResponse[RecommendationPreferenceResponse]:
    pref = await service.update_preferences(user_id=auth.user.id, payload=payload)
    return APIResponse(data=RecommendationPreferenceResponse.model_validate(pref))


@recommendations_router.get(
    "/{recommendation_id}",
    response_model=APIResponse[RecommendationResponse],
    summary="Get recommendation detail & evidence (marks recommendation viewed)",
)
async def get_recommendation_detail(
    recommendation_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: RecommendationService = Depends(_get_service),
) -> APIResponse[RecommendationResponse]:
    rec = await service.get_recommendation_detail(
        user_id=auth.user.id, recommendation_id=recommendation_id
    )
    return APIResponse(data=RecommendationResponse.model_validate(rec))


@recommendations_router.post(
    "/{recommendation_id}/feedback",
    response_model=APIResponse[RecommendationFeedbackResponse],
    summary="Submit feedback on recommendation helpfulness or status",
)
async def submit_recommendation_feedback(
    recommendation_id: UUID,
    payload: RecommendationFeedbackCreate,
    auth: AuthContext = Depends(get_current_auth_context),
    service: RecommendationService = Depends(_get_service),
) -> APIResponse[RecommendationFeedbackResponse]:
    fb = await service.submit_feedback(
        user_id=auth.user.id, recommendation_id=recommendation_id, payload=payload
    )
    return APIResponse(data=RecommendationFeedbackResponse.model_validate(fb))


@recommendations_router.post(
    "/{recommendation_id}/accept",
    response_model=APIResponse[dict[str, Any]],
    summary="Accept recommendation and optionally convert into a trackable Action Plan",
)
async def accept_recommendation(
    recommendation_id: UUID,
    payload: RecommendationAcceptRequest,
    auth: AuthContext = Depends(get_current_auth_context),
    service: RecommendationService = Depends(_get_service),
) -> APIResponse[dict[str, Any]]:
    rec, plan = await service.accept_recommendation(
        user_id=auth.user.id, recommendation_id=recommendation_id, payload=payload
    )
    return APIResponse(
        data={
            "recommendation": RecommendationResponse.model_validate(rec).model_dump(mode="json"),
            "action_plan": (
                ActionPlanResponse.model_validate(plan).model_dump(mode="json") if plan else None
            ),
        }
    )


@recommendations_router.post(
    "/{recommendation_id}/dismiss",
    response_model=APIResponse[RecommendationResponse],
    summary="Dismiss or reject a recommendation with optional reason",
)
async def dismiss_recommendation(
    recommendation_id: UUID,
    payload: RecommendationDismissRequest,
    auth: AuthContext = Depends(get_current_auth_context),
    service: RecommendationService = Depends(_get_service),
) -> APIResponse[RecommendationResponse]:
    rec = await service.dismiss_recommendation(
        user_id=auth.user.id, recommendation_id=recommendation_id, payload=payload
    )
    return APIResponse(data=RecommendationResponse.model_validate(rec))


# ------------------------------------------------------------------
# Financial What-If Simulations (/api/v1/financial-simulations/*)
# ------------------------------------------------------------------


@simulations_router.post(
    "",
    response_model=APIResponse[FinancialScenarioResponse],
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit(scope="fin_sim", limit=30, window_seconds=60))],
    summary="Run and save a deterministic what-if financial simulation",
)
async def create_financial_simulation(
    payload: FinancialScenarioCreateRequest,
    auth: AuthContext = Depends(get_current_auth_context),
    service: RecommendationService = Depends(_get_service),
) -> APIResponse[FinancialScenarioResponse]:
    row = await service.create_and_run_simulation(user_id=auth.user.id, payload=payload)
    return APIResponse(data=FinancialScenarioResponse.model_validate(row))


@simulations_router.get(
    "",
    response_model=PaginatedResponse[FinancialScenarioResponse],
    summary="List saved financial simulations for authenticated user",
)
async def list_financial_simulations(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    auth: AuthContext = Depends(get_current_auth_context),
    service: RecommendationService = Depends(_get_service),
) -> PaginatedResponse[FinancialScenarioResponse]:
    items, total = await service.list_scenarios(
        user_id=auth.user.id, page=page, page_size=page_size
    )
    total_pages = max(1, (total + page_size - 1) // page_size)
    return PaginatedResponse(
        data=[FinancialScenarioResponse.model_validate(i) for i in items],
        meta=PaginationMeta(
            page=page, page_size=page_size, total_items=total, total_pages=total_pages
        ),
    )


@simulations_router.get(
    "/{scenario_id}",
    response_model=APIResponse[FinancialScenarioResponse],
    summary="Retrieve a saved financial scenario simulation by ID",
)
async def get_financial_simulation(
    scenario_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: RecommendationService = Depends(_get_service),
) -> APIResponse[FinancialScenarioResponse]:
    row = await service.get_scenario(user_id=auth.user.id, scenario_id=scenario_id)
    return APIResponse(data=FinancialScenarioResponse.model_validate(row))


@simulations_router.delete(
    "/{scenario_id}",
    response_model=APIResponse[MessageResponse],
    summary="Delete a saved financial simulation scenario",
)
async def delete_financial_simulation(
    scenario_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: RecommendationService = Depends(_get_service),
) -> APIResponse[MessageResponse]:
    await service.delete_scenario(user_id=auth.user.id, scenario_id=scenario_id)
    return APIResponse(data=MessageResponse(message="Simulation scenario deleted."))


# ------------------------------------------------------------------
# Financial Action Plans (/api/v1/action-plans/*)
# ------------------------------------------------------------------


@action_plans_router.post(
    "",
    response_model=APIResponse[ActionPlanResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Create a multi-step personal finance action plan",
)
async def create_action_plan(
    payload: ActionPlanCreateRequest,
    auth: AuthContext = Depends(get_current_auth_context),
    service: RecommendationService = Depends(_get_service),
) -> APIResponse[ActionPlanResponse]:
    plan = await service.create_action_plan(user_id=auth.user.id, payload=payload)
    return APIResponse(data=ActionPlanResponse.model_validate(plan))


@action_plans_router.get(
    "",
    response_model=PaginatedResponse[ActionPlanResponse],
    summary="List user action plans and item completion progress",
)
async def list_action_plans(
    status_filter: ActionPlanStatusLiteral | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    auth: AuthContext = Depends(get_current_auth_context),
    service: RecommendationService = Depends(_get_service),
) -> PaginatedResponse[ActionPlanResponse]:
    items, total = await service.list_action_plans(
        user_id=auth.user.id, status=status_filter, page=page, page_size=page_size
    )
    total_pages = max(1, (total + page_size - 1) // page_size)
    return PaginatedResponse(
        data=[ActionPlanResponse.model_validate(p) for p in items],
        meta=PaginationMeta(
            page=page, page_size=page_size, total_items=total, total_pages=total_pages
        ),
    )


@action_plans_router.get(
    "/{plan_id}",
    response_model=APIResponse[ActionPlanResponse],
    summary="Get an action plan with checklist items and progress percentage",
)
async def get_action_plan(
    plan_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: RecommendationService = Depends(_get_service),
) -> APIResponse[ActionPlanResponse]:
    plan = await service.get_action_plan(user_id=auth.user.id, plan_id=plan_id)
    return APIResponse(data=ActionPlanResponse.model_validate(plan))


@action_plans_router.patch(
    "/{plan_id}",
    response_model=APIResponse[ActionPlanResponse],
    summary="Update action plan title, description, target period, or status",
)
async def update_action_plan(
    plan_id: UUID,
    payload: ActionPlanUpdateRequest,
    auth: AuthContext = Depends(get_current_auth_context),
    service: RecommendationService = Depends(_get_service),
) -> APIResponse[ActionPlanResponse]:
    plan = await service.update_action_plan(user_id=auth.user.id, plan_id=plan_id, payload=payload)
    return APIResponse(data=ActionPlanResponse.model_validate(plan))


@action_plans_router.post(
    "/{plan_id}/items",
    response_model=APIResponse[ActionPlanResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Add a checklist item to a financial action plan",
)
async def add_action_item(
    plan_id: UUID,
    payload: ActionItemCreateRequest,
    auth: AuthContext = Depends(get_current_auth_context),
    service: RecommendationService = Depends(_get_service),
) -> APIResponse[ActionPlanResponse]:
    plan = await service.add_action_item(user_id=auth.user.id, plan_id=plan_id, payload=payload)
    return APIResponse(data=ActionPlanResponse.model_validate(plan))


@action_plans_router.patch(
    "/{plan_id}/items/{item_id}",
    response_model=APIResponse[ActionPlanResponse],
    summary="Update checklist item status/metadata and recalculate plan progress",
)
async def update_action_item(
    plan_id: UUID,
    item_id: UUID,
    payload: ActionItemUpdateRequest,
    auth: AuthContext = Depends(get_current_auth_context),
    service: RecommendationService = Depends(_get_service),
) -> APIResponse[ActionPlanResponse]:
    plan = await service.update_action_item(
        user_id=auth.user.id, plan_id=plan_id, item_id=item_id, payload=payload
    )
    return APIResponse(data=ActionPlanResponse.model_validate(plan))


@action_plans_router.delete(
    "/{plan_id}/items/{item_id}",
    response_model=APIResponse[ActionPlanResponse],
    summary="Delete a checklist item and recalculate plan progress",
)
async def delete_action_item(
    plan_id: UUID,
    item_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: RecommendationService = Depends(_get_service),
) -> APIResponse[ActionPlanResponse]:
    plan = await service.delete_action_item(user_id=auth.user.id, plan_id=plan_id, item_id=item_id)
    return APIResponse(data=ActionPlanResponse.model_validate(plan))
