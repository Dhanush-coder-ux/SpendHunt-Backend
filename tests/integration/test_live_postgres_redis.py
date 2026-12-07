"""Live PostgreSQL & Redis integration tests (run when FINPILOT_TEST_* env vars are set)."""

import asyncio
import os
from collections.abc import AsyncGenerator

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.core.redis_client import redis_manager
from app.database.session import db_manager
from app.dependencies import get_app_settings, get_db, get_email_service, get_redis
from app.integrations.email import DevelopmentEmailProvider, EmailService
from app.main import create_app

LIVE_PG_URL = os.getenv("FINPILOT_TEST_DATABASE_URL")
LIVE_REDIS_URL = os.getenv("FINPILOT_TEST_REDIS_URL")

pytestmark = pytest.mark.skipif(
    not (LIVE_PG_URL and LIVE_REDIS_URL),
    reason="Set FINPILOT_TEST_DATABASE_URL and FINPILOT_TEST_REDIS_URL for live DB/Redis tests.",
)


@pytest.mark.asyncio
async def test_live_postgres_alembic_and_auth_flows(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify Alembic migrations, /health/ready, Redis rate limits, and PG row locking."""
    assert LIVE_PG_URL is not None
    assert LIVE_REDIS_URL is not None

    monkeypatch.setenv("DATABASE_URL", LIVE_PG_URL)
    monkeypatch.setenv("REDIS_URL", LIVE_REDIS_URL)
    get_settings.cache_clear()

    live_settings = Settings(
        APP_ENV="test",
        DEBUG=False,
        DATABASE_URL=LIVE_PG_URL,
        REDIS_URL=LIVE_REDIS_URL,
        JWT_SECRET_KEY="live-integration-test-secret-key-thirty-two-plus-bytes",
    )

    try:
        # 1. Run real Alembic upgrade -> downgrade -> upgrade on PostgreSQL 16
        alembic_cfg = Config("alembic.ini")
        await asyncio.to_thread(command.upgrade, alembic_cfg, "head")
        await asyncio.to_thread(command.downgrade, alembic_cfg, "0001_baseline")
        await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

        # 2. Initialize live db_manager and redis_manager
        await db_manager.close()
        await redis_manager.close()
        db_manager._settings = live_settings  # noqa: SLF001
        redis_manager._settings = live_settings  # noqa: SLF001
        db_manager.init_engine()
        redis_manager.init_client()

        # Verify tables exist in PostgreSQL
        async with db_manager.engine.connect() as conn:
            table_names = await conn.run_sync(
                lambda sync_conn: set(inspect(sync_conn).get_table_names())
            )
            assert {
                "users",
                "user_profiles",
                "user_preferences",
                "user_sessions",
                "refresh_tokens",
                "password_reset_tokens",
                "email_verification_tokens",
                "financial_accounts",
                "transaction_categories",
                "ledger_accounts",
                "journal_entries",
                "journal_entry_lines",
                "transaction_transfers",
                "transactions",
                "idempotency_records",
                "audit_logs",
                "notifications",
                "budgets",
                "budget_categories",
                "savings_goals",
                "savings_contributions",
                "investments",
                "investment_transactions",
                "investment_valuations",
                "loans",
                "loan_installments",
                "loan_payments",
                "subscriptions",
                "recurring_payments",
                "financial_health_snapshots",
                "financial_insights",
                "financial_reports",
                "ai_conversations",
                "ai_messages",
                "ai_proposed_actions",
                "ai_usage_logs",
                "knowledge_sources",
                "knowledge_documents",
                "document_chunks",
                "user_documents",
                "user_document_chunks",
                "document_extractions",
                "ingestion_jobs",
                "retrieval_audits",
                "financial_recommendations",
                "recommendation_feedback",
                "recommendation_preferences",
                "financial_scenarios",
                "financial_action_plans",
                "financial_action_items",
            }.issubset(table_names)
            await conn.execute(text("TRUNCATE TABLE users CASCADE"))
            await conn.commit()

        await redis_manager.client.flushdb()

        app = create_app(live_settings)
        email_provider = DevelopmentEmailProvider()

        async def _live_db() -> AsyncGenerator[AsyncSession, None]:
            async for s in db_manager.get_session():
                yield s

        app.dependency_overrides[get_app_settings] = lambda: live_settings
        app.dependency_overrides[get_db] = _live_db
        app.dependency_overrides[get_redis] = lambda: redis_manager.client
        app.dependency_overrides[get_email_service] = lambda: EmailService(provider=email_provider)

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            # 3. Verify live /health/ready
            ready = await client.get("/health/ready")
            assert ready.status_code == 200
            assert ready.json()["checks"] == {"database": "up", "redis": "up"}

            # 4. Verify live registration & concurrent refresh with PostgreSQL FOR UPDATE
            reg = await client.post(
                "/api/v1/auth/register",
                json={
                    "email": "pguser@finpilot.ai",
                    "password": "StrongPassword123",
                    "full_name": "PG Integration User",
                },
            )
            assert reg.status_code == 201
            tokens = reg.json()["data"]["tokens"]

            me = await client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {tokens['access_token']}"},
            )
            assert me.status_code == 200
            assert me.json()["data"]["preferred_currency"] == "INR"

            r_a, r_b = await asyncio.gather(
                client.post(
                    "/api/v1/auth/refresh",
                    json={"refresh_token": tokens["refresh_token"]},
                ),
                client.post(
                    "/api/v1/auth/refresh",
                    json={"refresh_token": tokens["refresh_token"]},
                ),
            )
            assert sorted([r_a.status_code, r_b.status_code]) == [200, 401]

            # 5. Live PostgreSQL concurrent transfer locking & reconciliation test
            # Refresh reuse revoked family above; login cleanly for financial concurrency tests
            login = await client.post(
                "/api/v1/auth/login",
                json={"email": "pguser@finpilot.ai", "password": "StrongPassword123"},
            )
            assert login.status_code == 200
            pg_headers = {
                "Authorization": f"Bearer {login.json()['data']['tokens']['access_token']}"
            }

            acct_a = (
                await client.post(
                    "/api/v1/accounts",
                    json={
                        "name": "PG Source Savings",
                        "account_type": "savings",
                        "opening_balance": "10000.00",
                    },
                    headers=pg_headers,
                )
            ).json()["data"]["id"]
            acct_b = (
                await client.post(
                    "/api/v1/accounts",
                    json={
                        "name": "PG Dest Current",
                        "account_type": "current",
                        "opening_balance": "1000.00",
                    },
                    headers=pg_headers,
                )
            ).json()["data"]["id"]

            # Fire 5 concurrent transfers of 3000 from 10000 balance -> exactly 3 succeed, 2 fail
            results = await asyncio.gather(
                *[
                    client.post(
                        "/api/v1/transactions/transfer",
                        json={
                            "source_account_id": acct_a,
                            "destination_account_id": acct_b,
                            "amount": "3000.00",
                            "description": f"Concurrent {i}",
                        },
                        headers=pg_headers,
                    )
                    for i in range(5)
                ]
            )
            statuses = sorted([r.status_code for r in results])
            assert statuses == [201, 201, 201, 400, 400]

            # Bidirectional concurrent transfers (A -> B and B -> A) must not deadlock
            bi_res = await asyncio.gather(
                client.post(
                    "/api/v1/transactions/transfer",
                    json={
                        "source_account_id": acct_a,
                        "destination_account_id": acct_b,
                        "amount": "500.00",
                        "description": "A to B",
                    },
                    headers=pg_headers,
                ),
                client.post(
                    "/api/v1/transactions/transfer",
                    json={
                        "source_account_id": acct_b,
                        "destination_account_id": acct_a,
                        "amount": "500.00",
                        "description": "B to A",
                    },
                    headers=pg_headers,
                ),
            )
            assert [r.status_code for r in bi_res] == [201, 201]

            bal_a = (
                await client.get(f"/api/v1/accounts/{acct_a}/balance", headers=pg_headers)
            ).json()["data"]
            bal_b = (
                await client.get(f"/api/v1/accounts/{acct_b}/balance", headers=pg_headers)
            ).json()["data"]
            assert bal_a["current_balance"] == "1000.00"
            assert bal_b["current_balance"] == "10000.00"
            assert bal_a["is_reconciled"] is True
            assert bal_b["is_reconciled"] is True

            # 6. Live PostgreSQL Milestone 4 flows: loan locking, savings transfer, worker dedupe
            loan_resp = await client.post(
                "/api/v1/loans",
                json={
                    "name": "PG Loan",
                    "loan_type": "personal",
                    "principal_amount": "5000.00",
                    "annual_interest_rate": "0.00",
                    "tenure_months": 5,
                    "start_date": "2026-01-01T00:00:00Z",
                },
                headers=pg_headers,
            )
            assert loan_resp.status_code == 201
            pg_loan_id = loan_resp.json()["data"]["id"]

            # Attempt 3 concurrent payments of 2000 against 5000 -> 2 pass, 3rd fails 422
            loan_pays = await asyncio.gather(
                *[
                    client.post(
                        f"/api/v1/loans/{pg_loan_id}/payments",
                        json={"amount": "2000.00"},
                        headers=pg_headers,
                    )
                    for _ in range(3)
                ]
            )
            assert sorted([r.status_code for r in loan_pays]) == [201, 201, 422]

            # Real savings transfer using acct_b (balance 10000.00) -> acct_a
            goal_resp = await client.post(
                "/api/v1/savings/goals",
                json={
                    "name": "PG Goal",
                    "target_amount": "4000.00",
                    "target_date": "2027-01-01T00:00:00Z",
                },
                headers=pg_headers,
            )
            assert goal_resp.status_code == 201
            pg_goal_id = goal_resp.json()["data"]["id"]
            dep_resp = await client.post(
                f"/api/v1/savings/goals/{pg_goal_id}/contributions",
                json={
                    "amount": "2500.00",
                    "contribution_type": "deposit",
                    "execute_account_transfer": True,
                    "source_account_id": acct_b,
                    "destination_account_id": acct_a,
                },
                headers={**pg_headers, "Idempotency-Key": "pg-goal-dep-1"},
            )
            assert dep_resp.status_code == 201

            # Verify Celery monitoring evaluators run idempotently against PostgreSQL 16
            from app.workers.tasks.financial_monitoring import (
                evaluate_loan_installments,
                evaluate_savings_milestones,
            )

            async with db_manager.session_factory() as worker_session:
                first_milestones = await evaluate_savings_milestones(worker_session)
                second_milestones = await evaluate_savings_milestones(worker_session)
                assert first_milestones >= 1
                assert second_milestones == 0
                await evaluate_loan_installments(worker_session)

            # 7. Live PostgreSQL + Redis M5 checks: Net Worth cache invalidation, Insights, PDF
            nw1 = (
                await client.get("/api/v1/analytics/net-worth?currency=INR", headers=pg_headers)
            ).json()["data"]
            tx_res = await client.post(
                "/api/v1/transactions",
                json={
                    "account_id": acct_a,
                    "transaction_type": "income",
                    "amount": "5000.00",
                    "description": "Live Cache Invalidation Bonus",
                },
                headers=pg_headers,
            )
            assert tx_res.status_code == 201
            nw2 = (
                await client.get("/api/v1/analytics/net-worth?currency=INR", headers=pg_headers)
            ).json()["data"]
            assert (
                float(nw2["cash_and_bank_balance"]) == float(nw1["cash_and_bank_balance"]) + 5000.0
            )

            health_pg = await client.get(
                "/api/v1/analytics/financial-health?currency=INR", headers=pg_headers
            )
            assert health_pg.status_code == 200
            ins_pg = await client.get("/api/v1/insights?currency=INR", headers=pg_headers)
            assert ins_pg.status_code == 200
            rep_pg = await client.post(
                "/api/v1/reports",
                json={"report_type": "monthly", "export_format": "pdf", "currency": "INR"},
                headers=pg_headers,
            )
            assert rep_pg.status_code == 202
            dl_pg = await client.get(
                f"/api/v1/reports/{rep_pg.json()['data']['id']}/download",
                headers=pg_headers,
            )
            assert dl_pg.status_code == 200
            assert dl_pg.content.startswith(b"%PDF-1.4")

            # 8. Live PostgreSQL + LangGraph AsyncPostgresSaver checkpointing & AI chat checks
            ai_turn1 = await client.post(
                "/api/v1/ai/chat",
                json={"message": "How much did I spend this month?", "currency": "INR"},
                headers=pg_headers,
            )
            assert ai_turn1.status_code == 200
            pg_conv_id = ai_turn1.json()["data"]["conversation_id"]
            ai_turn2 = await client.post(
                "/api/v1/ai/chat",
                json={
                    "message": "How is my financial health?",
                    "conversation_id": pg_conv_id,
                    "currency": "INR",
                },
                headers=pg_headers,
            )
            assert ai_turn2.status_code == 200
            async with db_manager.engine.connect() as conn:
                ckpt_tables = await conn.run_sync(
                    lambda sync_conn: set(inspect(sync_conn).get_table_names())
                )
                assert "checkpoints" in ckpt_tables
                ckpt_count = (
                    await conn.execute(
                        text("SELECT count(*) FROM checkpoints WHERE thread_id LIKE :pat"),
                        {"pat": f"user:%:conv:{pg_conv_id}"},
                    )
                ).scalar_one()
                assert ckpt_count >= 1

            # 9. Live pgvector + PostgreSQL FTS Hybrid RAG + Document OCR lifecycle checks
            up_pg = await client.post(
                "/api/v1/documents/upload?process_sync=true",
                files={
                    "file": (
                        "pg_bill.txt",
                        b"BESCOM ELECTRICITY\nInvoice No: BE-5521\nDate: 2026-08-02\n"
                        b"Electricity Bill 1200.00\nSubtotal: 1200.00\n"
                        b"Tax: 60.00\nTotal: 1260.00\n",
                        "text/plain",
                    )
                },
                headers=pg_headers,
            )
            assert up_pg.status_code == 201
            rag_pg = await client.post(
                "/api/v1/rag/ask",
                json={
                    "query": "What is my BESCOM electricity bill total and Section 80C limit?",
                    "scope": "combined",
                    "top_k": 5,
                },
                headers=pg_headers,
            )
            assert rag_pg.status_code == 200
            rag_payload = rag_pg.json()["data"]
            assert rag_payload["insufficient_evidence"] is False
            assert len(rag_payload["citations"]) >= 1
            assert rag_payload["latency_ms"] < 2000

            # 10. Live M8 Recommendations, What-If Simulation & Action Plan persistence
            m8_gen = await client.post(
                "/api/v1/recommendations/generate",
                json={"currency": "INR"},
                headers=pg_headers,
            )
            assert m8_gen.status_code == 200
            m8_ov = await client.get(
                "/api/v1/recommendations/overview?currency=INR", headers=pg_headers
            )
            assert m8_ov.status_code == 200
            m8_sim = await client.post(
                "/api/v1/financial-simulations",
                json={
                    "scenario_name": "PG Live Stress Test",
                    "scenario_type": "income_decrease",
                    "amount_delta": "5000.00",
                },
                headers=pg_headers,
            )
            assert m8_sim.status_code == 201
            m8_plan = await client.post(
                "/api/v1/action-plans",
                json={"title": "PG Reserve Plan", "items": [{"title": "Step 1"}]},
                headers=pg_headers,
            )
            assert m8_plan.status_code == 201
    finally:
        await redis_manager.close()
        await db_manager.close()
        get_settings.cache_clear()
