"""Runs on SQLite by default, on PostgreSQL when TEST_DATABASE_URL points to a disposable database."""

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from collectivemind.config import Settings
from collectivemind.storage.models import Base


def alembic_config(url: str) -> Config:
    cfg = Config(Path(__file__).parent.parent / "alembic.ini")
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


@pytest.fixture(scope="session")
def migrated_url(tmp_path_factory):
    """Migrate once: replaying migrations for every test is slow on PostgreSQL."""
    raw = os.environ.get("TEST_DATABASE_URL")
    raw = raw or f"sqlite:///{(tmp_path_factory.mktemp('db') / 'test.db').as_posix()}"
    url = Settings(_env_file=None, database_url=raw).database_url.get_secret_value()
    command.upgrade(alembic_config(url), "head")
    yield url
    command.downgrade(alembic_config(url), "base")


@pytest.fixture
def db_url(migrated_url):
    engine = create_engine(migrated_url)
    with engine.begin() as c:
        for table in reversed(Base.metadata.sorted_tables):
            c.execute(table.delete())
    engine.dispose()
    return migrated_url


@pytest.fixture
def query(db_url):
    engine = create_engine(db_url)

    def run(sql):
        with engine.connect() as c:
            return [tuple(r) for r in c.execute(text(sql))]

    yield run
    engine.dispose()
