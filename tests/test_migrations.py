from alembic import command
from conftest import alembic_config


def test_migrations_are_reversible_and_match_the_models(migrated_url):
    cfg = alembic_config(migrated_url)
    command.check(cfg)
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    command.check(cfg)
