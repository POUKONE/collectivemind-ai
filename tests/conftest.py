"""Runs on SQLite by default, on PostgreSQL when TEST_DATABASE_URL points to a disposable database."""

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from collectivemind.config import Settings


@pytest.fixture
def db_url(tmp_path):
    raw = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{(tmp_path / 'test.db').as_posix()}"
    url = Settings(_env_file=None, database_url=raw).database_url.get_secret_value()
    cfg = Config(Path(__file__).parent.parent / "alembic.ini")
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(cfg, "head")
    command.check(cfg)  # models and migrations agree
    yield url
    command.downgrade(cfg, "base")


@pytest.fixture
def query(db_url):
    engine = create_engine(db_url)

    def run(sql):
        with engine.connect() as c:
            return [tuple(r) for r in c.execute(text(sql))]

    yield run
    engine.dispose()
