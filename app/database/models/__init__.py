"""Central ORM model registry imported by Alembic env.py for autogeneration."""

from app.database.base import Base
from app.modules.accounts.models import FinancialAccount
from app.modules.ai.models import AIConversation, AIMessage, AIProposedAction, AIUsageLog
from app.modules.audit.models import AuditLog
from app.modules.authentication.models import (
    EmailVerificationToken,
    PasswordResetToken,
    RefreshToken,
    UserSession,
)
from app.modules.budgets.models import Budget, BudgetCategory
from app.modules.categories.models import TransactionCategory
from app.modules.financial_health.models import FinancialHealthSnapshot
from app.modules.insights.models import FinancialInsight
from app.modules.investments.models import (
    Investment,
    InvestmentTransaction,
    InvestmentValuation,
)
from app.modules.loans.models import Loan, LoanInstallment, LoanPayment
from app.modules.notifications.models import Notification
from app.modules.rag.models import (
    DocumentChunk,
    DocumentExtraction,
    IngestionJob,
    KnowledgeDocument,
    KnowledgeSource,
    RetrievalAudit,
    UserDocument,
    UserDocumentChunk,
)
from app.modules.recommendations.models import (
    FinancialActionItem,
    FinancialActionPlan,
    FinancialRecommendation,
    FinancialScenario,
    RecommendationFeedback,
    RecommendationPreference,
)
from app.modules.reports.models import FinancialReport
from app.modules.savings.models import GoalContribution, SavingsGoal
from app.modules.subscriptions.models import RecurringPayment, Subscription
from app.modules.transactions.models import (
    IdempotencyRecord,
    JournalEntry,
    JournalEntryLine,
    LedgerAccount,
    Transaction,
    Transfer,
)
from app.modules.users.models import User, UserPreferences, UserProfile

__all__ = [
    "AIConversation",
    "AIMessage",
    "AIProposedAction",
    "AIUsageLog",
    "AuditLog",
    "Base",
    "Budget",
    "BudgetCategory",
    "DocumentChunk",
    "DocumentExtraction",
    "EmailVerificationToken",
    "FinancialAccount",
    "FinancialActionItem",
    "FinancialActionPlan",
    "FinancialHealthSnapshot",
    "FinancialInsight",
    "FinancialRecommendation",
    "FinancialReport",
    "FinancialScenario",
    "GoalContribution",
    "IdempotencyRecord",
    "IngestionJob",
    "Investment",
    "InvestmentTransaction",
    "InvestmentValuation",
    "JournalEntry",
    "JournalEntryLine",
    "KnowledgeDocument",
    "KnowledgeSource",
    "LedgerAccount",
    "Loan",
    "LoanInstallment",
    "LoanPayment",
    "Notification",
    "PasswordResetToken",
    "RecommendationFeedback",
    "RecommendationPreference",
    "RecurringPayment",
    "RefreshToken",
    "RetrievalAudit",
    "SavingsGoal",
    "Subscription",
    "Transaction",
    "TransactionCategory",
    "Transfer",
    "User",
    "UserDocument",
    "UserDocumentChunk",
    "UserPreferences",
    "UserProfile",
    "UserSession",
]
