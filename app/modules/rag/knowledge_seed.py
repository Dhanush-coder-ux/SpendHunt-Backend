"""Curated India-first verified financial knowledge seed documents."""

from datetime import date
from typing import TypedDict


class SeedKnowledgeEntry(TypedDict):
    """Typed definition for a default India-first financial knowledge guide."""

    source_name: str
    source_type: str
    authority: str
    jurisdiction: str
    base_url: str
    title: str
    category: str
    version: str
    effective_from: date
    raw_text: str


DEFAULT_INDIA_KNOWLEDGE_CORPUS: tuple[SeedKnowledgeEntry, ...] = (
    {
        "source_name": "Income Tax Department India",
        "source_type": "income_tax",
        "authority": "Central Board of Direct Taxes (CBDT)",
        "jurisdiction": "IN",
        "base_url": "https://www.incometax.gov.in",
        "title": (
            "Income Tax Regimes FY 2025-26: New vs Old Regime, Standard Deduction & Section 87A"
        ),
        "category": "taxation",
        "version": "2025-26.1",
        "effective_from": date(2025, 4, 1),
        "raw_text": (
            "# Income Tax Regimes for Resident Individuals (FY 2025-26 / AY 2026-27)\n\n"
            "## Default New Tax Regime Overview\n"
            "Under Section 115BAC of the Income Tax Act, the New Tax Regime is the default "
            "regime for salaried and individual taxpayers. Salaried individuals and pensioners "
            "under the New Tax Regime are eligible for a Standard Deduction of INR 75,000, "
            "compared with INR 50,000 under the Old Tax Regime. Employer contributions to NPS "
            "under Section 80CCD(2) remain eligible for deduction even under the New Tax Regime "
            "(up to 14% of salary under Finance Act updates for employer NPS contributions).\n\n"
            "## Old Tax Regime Key Deductions (80C, 80D, 80CCD(1B))\n"
            "Taxpayers explicitly opting into the Old Tax Regime can claim deductions:\n"
            "- Section 80C: Up to INR 1,50,000 combined limit across EPF, PPF, ELSS mutual "
            "funds, NSC, 5-year tax-saver FDs, life insurance premiums, and home loan principal.\n"
            "- Section 80CCD(1B): Additional deduction up to INR 50,000 exclusively for "
            "self-contribution to NPS Tier I, over and above the INR 1,50,000 limit under 80C.\n"
            "- Section 80D: Health insurance premium deduction up to INR 25,000 for self/family "
            "(INR 50,000 if senior citizen), plus an additional INR 25,000 for parents "
            "(INR 50,000 if senior citizens), including INR 5,000 for preventive check-ups.\n"
            "- Section 24(b): Home loan interest deduction up to INR 2,00,000 per financial "
            "year for self-occupied residential property.\n\n"
            "## Choosing Between Regimes\n"
            "Compare total eligible exemptions (HRA, LTA, 80C, 80D, 24b, 80CCD(1B)) against "
            "lower slab rates and Section 87A rebate under the New Tax Regime before filing."
        ),
    },
    {
        "source_name": "Income Tax Capital Gains Guide",
        "source_type": "income_tax",
        "authority": "Central Board of Direct Taxes (CBDT)",
        "jurisdiction": "IN",
        "base_url": "https://www.incometax.gov.in",
        "title": "Capital Gains Taxation on Equity, Mutual Funds & Debt Assets in India",
        "category": "taxation",
        "version": "2025-26.1",
        "effective_from": date(2024, 7, 23),
        "raw_text": (
            "# Capital Gains Taxation Rules for Listed Equities and Mutual Funds\n\n"
            "## Short-Term Capital Gains (STCG) — Section 111A\n"
            "Gains on listed equity shares and equity-oriented mutual funds (at least 65% "
            "domestic equity) held for 12 months or less are classified as Short-Term Capital "
            "Gains (STCG) and taxed at 20% (plus applicable surcharge and 4% Health Cess).\n\n"
            "## Long-Term Capital Gains (LTCG) — Section 112A\n"
            "Gains on listed equity shares and equity-oriented mutual funds held for more than "
            "12 months are classified as Long-Term Capital Gains (LTCG). The annual exemption "
            "limit is INR 1,25,000 per financial year across equity LTCG, and gains above "
            "INR 1,25,000 are taxed at 12.5% without indexation (plus surcharge and 4% cess).\n\n"
            "## Debt Mutual Funds\n"
            "Specified mutual funds investing less than 35% in domestic equity purchased on or "
            "after April 1, 2023 are taxed at the investor's slab rate under Section 50AA "
            "regardless of holding period."
        ),
    },
    {
        "source_name": "Reserve Bank of India (RBI)",
        "source_type": "rbi",
        "authority": "Reserve Bank of India",
        "jurisdiction": "IN",
        "base_url": "https://www.rbi.org.in",
        "title": "RBI Master Direction: Credit Card Billing, Interest-Free Period & Lending",
        "category": "banking_regulation",
        "version": "2024.1",
        "effective_from": date(2024, 3, 7),
        "raw_text": (
            "# RBI Credit Card and Digital Lending Consumer Protections\n\n"
            "## Credit Card Minimum Amount Due vs Full Payment\n"
            "Paying only the Minimum Amount Due (MAD) avoids late-payment reporting, but revokes "
            "the interest-free grace period on existing and new purchases until the full statement "
            "balance is cleared. Revolving balances typically attract annualized finance charges "
            "between 30% and 45% APR plus 18% GST on interest and fees.\n\n"
            "## Billing Cycle Flexibility & Unauthorized Transactions\n"
            "Under RBI Master Directions, cardholders must receive at least a one-time option to "
            "modify their billing cycle. Card issuers cannot grant unsolicited credit limit "
            "enhancements without explicit consent. Zero-liability or limited-liability rules "
            "apply when unauthorized transactions are reported within 3 working days.\n\n"
            "## Digital Lending Key Fact Statement (KFS)\n"
            "Regulated entities must issue a standardized Key Fact Statement before loan closure "
            "disclosing Annual Percentage Rate (APR), processing fees, recovery mechanism, and an "
            "explicit cooling-off period during which borrowers may exit digital loans by "
            "repaying principal and proportionate APR without penalty."
        ),
    },
    {
        "source_name": "SEBI Mutual Fund Guidelines",
        "source_type": "sebi",
        "authority": "Securities and Exchange Board of India (SEBI)",
        "jurisdiction": "IN",
        "base_url": "https://www.sebi.gov.in",
        "title": "SEBI Mutual Fund Categorization, Direct vs Regular Plans & Expense Ratio Rules",
        "category": "investments",
        "version": "2024.1",
        "effective_from": date(2023, 1, 1),
        "raw_text": (
            "# SEBI Mutual Fund Structural Rules for Retail Investors\n\n"
            "## Equity Categorization Mandates\n"
            "- Large Cap Funds: Minimum 80% total assets in top 100 companies by market cap.\n"
            "- Mid Cap Funds: Minimum 65% total assets in 101st to 250th ranked companies.\n"
            "- Small Cap Funds: Minimum 65% total assets in 251st company onwards.\n"
            "- ELSS (Equity Linked Savings Scheme): Minimum 80% in equity with a mandatory "
            "3-year lock-in per investment installment (including each SIP installment).\n\n"
            "## Direct vs Regular Plans & Total Expense Ratio (TER)\n"
            "Every mutual fund scheme offers Direct and Regular plans with identical underlying "
            "portfolios. Direct plans exclude distributor commissions, resulting in a lower TER "
            "and higher NAV compounding over time. Mutual fund investments are subject to market "
            "risks; historical returns do not guarantee future performance."
        ),
    },
    {
        "source_name": "FinPilot Debt & Cashflow Guide",
        "source_type": "curated_guide",
        "authority": "FinPilot Financial Advisory Reference",
        "jurisdiction": "IN",
        "base_url": "https://finpilot.local/guides/debt-emi",
        "title": (
            "Personal Finance Playbook: Emergency Fund, Debt-to-Income & EMI Prepayment Strategy"
        ),
        "category": "personal_finance",
        "version": "1.0",
        "effective_from": date(2025, 1, 1),
        "raw_text": (
            "# FinPilot Core Financial Health & Debt Prepayment Principles\n\n"
            "## Emergency Fund & Budget Rule\n"
            "Maintain a liquid emergency reserve equal to 3 to 6 months of essential living "
            "expenses plus mandatory EMI obligations in savings accounts, sweep-in FDs, or "
            "liquid mutual funds before locking money in illiquid assets.\n\n"
            "## Debt Avalanche vs Debt Snowball & Prepayment Impact\n"
            "When holding multiple loans, prioritizing extra principal prepayments toward the "
            "highest interest-rate debt (Debt Avalanche) minimizes total cumulative interest paid "
            "(for example, clearing 36% APR credit card debt before 8.5% housing loans). Making "
            "one extra EMI prepayment per year on a long-tenure floating-rate loan typically trims "
            "several years of interest accumulation. Confirm zero foreclosure penalties apply "
            "for floating-rate individual loans under RBI guidelines."
        ),
    },
)
