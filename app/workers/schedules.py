"""Celery Beat periodic schedules for financial monitoring tasks."""

from celery.schedules import crontab

CELERY_BEAT_SCHEDULE = {
    "check-budget-thresholds-hourly": {
        "task": "finpilot.check_budget_thresholds",
        "schedule": crontab(minute=0),
    },
    "check-savings-milestones-daily": {
        "task": "finpilot.check_savings_milestones",
        "schedule": crontab(hour=7, minute=0),
    },
    "process-loan-installments-daily": {
        "task": "finpilot.process_loan_installments",
        "schedule": crontab(hour=6, minute=30),
    },
    "process-subscription-renewals-daily": {
        "task": "finpilot.process_subscription_renewals",
        "schedule": crontab(hour=6, minute=45),
    },
    "sync-investment-valuations-daily": {
        "task": "finpilot.sync_investment_valuations",
        "schedule": crontab(hour=18, minute=15),
    },
    "generate-financial-insights-daily": {
        "task": "finpilot.generate_financial_insights",
        "schedule": crontab(hour=7, minute=30),
    },
    "generate-recommendations-daily": {
        "task": "finpilot.generate_scheduled_recommendations",
        "schedule": crontab(hour=8, minute=0),
    },
    "expire-stale-recommendations-daily": {
        "task": "finpilot.expire_stale_recommendations",
        "schedule": crontab(hour=1, minute=15),
    },
    "weekly-spending-review-monday": {
        "task": "finpilot.weekly_spending_review",
        "schedule": crontab(hour=8, minute=30, day_of_week=1),
    },
}
