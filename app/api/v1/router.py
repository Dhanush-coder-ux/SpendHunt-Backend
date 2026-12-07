"""Master API v1 router aggregating domain routers."""

from fastapi import APIRouter

from app.api.v1.endpoints import health
from app.modules.accounts.router import router as accounts_router
from app.modules.ai.router import router as ai_router
from app.modules.analytics.router import router as analytics_router
from app.modules.authentication.router import router as auth_router
from app.modules.budgets.router import router as budgets_router
from app.modules.categories.router import router as categories_router
from app.modules.financial_health.router import router as financial_health_router
from app.modules.forecasting.router import router as forecasting_router
from app.modules.insights.router import router as insights_router
from app.modules.investments.router import router as investments_router
from app.modules.loans.router import router as loans_router
from app.modules.notifications.router import router as notifications_router
from app.modules.rag.router import documents_router, rag_router
from app.modules.recommendations.router import (
    action_plans_router,
    recommendations_router,
    simulations_router,
)
from app.modules.reports.router import router as reports_router
from app.modules.savings.router import router as savings_router
from app.modules.subscriptions.router import router as subscriptions_router
from app.modules.transactions.router import router as transactions_router
from app.modules.users.router import router as users_router

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth_router)
api_router.include_router(users_router)
api_router.include_router(accounts_router)
api_router.include_router(categories_router)
api_router.include_router(transactions_router)
api_router.include_router(analytics_router)
api_router.include_router(financial_health_router)
api_router.include_router(forecasting_router)
api_router.include_router(budgets_router)
api_router.include_router(savings_router)
api_router.include_router(investments_router)
api_router.include_router(loans_router)
api_router.include_router(subscriptions_router)
api_router.include_router(notifications_router)
api_router.include_router(insights_router)
api_router.include_router(reports_router)
api_router.include_router(ai_router)
api_router.include_router(documents_router)
api_router.include_router(rag_router)
api_router.include_router(recommendations_router)
api_router.include_router(simulations_router)
api_router.include_router(action_plans_router)
