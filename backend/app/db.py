"""Async PostgreSQL access. Every query is explicit SQL; the schema lives in deploy/init.sql."""

from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine


def create_engine(url: str) -> AsyncEngine:
    return create_async_engine(url, pool_size=10, max_overflow=5, pool_pre_ping=True)


def schema_path() -> Path:
    """deploy/init.sql sits beside backend/ in the repository and beside app/ in the image."""
    here = Path(__file__).resolve()
    for candidate in (
        here.parents[2] / "deploy" / "init.sql",
        here.parents[1] / "deploy" / "init.sql",
    ):
        if candidate.exists():
            return candidate
    raise FileNotFoundError("deploy/init.sql not found")


def schema_statements() -> list[str]:
    text = schema_path().read_text(encoding="utf-8")
    return [part.strip() for part in text.split(";") if part.strip()]
