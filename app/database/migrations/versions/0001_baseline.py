"""Initial empty baseline migration establishing Alembic revision tracking."""

from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = "0001_baseline"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Baseline revision before domain tables are added in Milestones 2-6."""


def downgrade() -> None:
    """Revert baseline revision."""
