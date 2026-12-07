"""Default Indian personal finance system categories with deterministic UUIDs."""

import uuid
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DefaultCategorySpec:
    """Specification for a global system-seeded category."""

    id: uuid.UUID
    name: str
    category_type: str
    icon: str
    color: str


def _cat_uuid(category_type: str, name: str) -> uuid.UUID:
    return uuid.uuid5(
        uuid.NAMESPACE_DNS, f"finpilot.system.category.{category_type}.{name.lower()}"
    )


DEFAULT_SYSTEM_CATEGORIES: tuple[DefaultCategorySpec, ...] = (
    # Expense categories
    DefaultCategorySpec(_cat_uuid("expense", "Food"), "Food", "expense", "utensils", "#80775C"),
    DefaultCategorySpec(
        _cat_uuid("expense", "Shopping"), "Shopping", "expense", "shoppingBag", "#A67A50"
    ),
    DefaultCategorySpec(
        _cat_uuid("expense", "Transportation"), "Transportation", "expense", "car", "#574A24"
    ),
    DefaultCategorySpec(_cat_uuid("expense", "Housing"), "Housing", "expense", "home", "#6B664F"),
    DefaultCategorySpec(
        _cat_uuid("expense", "Utilities"), "Utilities", "expense", "zap", "#6B664F"
    ),
    DefaultCategorySpec(
        _cat_uuid("expense", "Healthcare"), "Healthcare", "expense", "heartPulse", "#5B8A68"
    ),
    DefaultCategorySpec(
        _cat_uuid("expense", "Education"), "Education", "expense", "graduationCap", "#7D7355"
    ),
    DefaultCategorySpec(
        _cat_uuid("expense", "Entertainment"), "Entertainment", "expense", "film", "#8C765C"
    ),
    DefaultCategorySpec(_cat_uuid("expense", "Travel"), "Travel", "expense", "plane", "#5B7B88"),
    DefaultCategorySpec(
        _cat_uuid("expense", "Personal care"), "Personal care", "expense", "sparkles", "#CBBD93"
    ),
    DefaultCategorySpec(
        _cat_uuid("expense", "Insurance"), "Insurance", "expense", "shieldCheck", "#574A24"
    ),
    DefaultCategorySpec(
        _cat_uuid("expense", "Other"), "Other", "expense", "moreHorizontal", "#80775C"
    ),
    # Income categories
    DefaultCategorySpec(_cat_uuid("income", "Salary"), "Salary", "income", "briefcase", "#5B8A68"),
    DefaultCategorySpec(
        _cat_uuid("income", "Freelance"), "Freelance", "income", "laptop", "#574A24"
    ),
    DefaultCategorySpec(
        _cat_uuid("income", "Business"), "Business", "income", "building2", "#80775C"
    ),
    DefaultCategorySpec(
        _cat_uuid("income", "Interest"), "Interest", "income", "percent", "#D49A38"
    ),
    DefaultCategorySpec(
        _cat_uuid("income", "Dividends"), "Dividends", "income", "trendingUp", "#5B8A68"
    ),
    DefaultCategorySpec(
        _cat_uuid("income", "Other income"), "Other income", "income", "plusCircle", "#80775C"
    ),
)
