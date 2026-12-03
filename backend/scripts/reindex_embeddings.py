"""Rebuild the embedding index from generated content and orchestration runs."""

from __future__ import annotations

import argparse
import asyncio

from fastapi.encoders import jsonable_encoder
from sqlalchemy import select

from app.auth.models import User
from app.core.config import get_settings
from app.data_layer.models.generation import Copywriting, ResearchReport
from app.data_layer.models.orchestration import OrchestrationRun
from app.data_layer.registry import serialize_model
from app.db.session import create_engine, create_session_factory
from app.embeddings.factory import build_embedding_provider
from app.retrieval.index import VectorIndexService


async def _main(username: str | None) -> None:
    settings = get_settings()
    provider = build_embedding_provider(settings)
    if provider is None:
        print("embedding provider is disabled; nothing to do")
        return

    engine = create_engine(settings)
    session_factory = create_session_factory(engine)
    indexer = VectorIndexService(session_factory, provider)
    try:
        user_id = None
        if username:
            async with session_factory() as session:
                user = (
                    await session.execute(select(User).where(User.username == username))
                ).scalar_one_or_none()
                if user is None:
                    raise SystemExit(f"user not found: {username}")
                user_id = user.id

        async with session_factory() as session:
            report_stmt = select(ResearchReport)
            copy_stmt = select(Copywriting)
            run_stmt = select(OrchestrationRun)
            if user_id is not None:
                report_stmt = report_stmt.where(ResearchReport.user_id == user_id)
                copy_stmt = copy_stmt.where(Copywriting.user_id == user_id)
                run_stmt = run_stmt.where(OrchestrationRun.user_id == user_id)
            reports = (await session.execute(report_stmt)).scalars().all()
            copies = (await session.execute(copy_stmt)).scalars().all()
            runs = (await session.execute(run_stmt)).scalars().all()

        for report in reports:
            await indexer.index_record(
                "research_report",
                report.tenant_id,
                report.user_id,
                jsonable_encoder(serialize_model(report)),
            )
        for copy in copies:
            await indexer.index_record(
                "copywriting",
                copy.tenant_id,
                copy.user_id,
                jsonable_encoder(serialize_model(copy)),
            )
        for run in runs:
            await indexer.index_record(
                "orchestration_run",
                run.tenant_id,
                run.user_id,
                jsonable_encoder(serialize_model(run)),
            )
        print(
            f"indexed research_report={len(reports)} copywriting={len(copies)} "
            f"orchestration_run={len(runs)}"
        )
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Rebuild embeddings for generated content")
    parser.add_argument("--user", help="only reindex this username")
    args = parser.parse_args()
    asyncio.run(_main(args.user))


if __name__ == "__main__":
    main()
