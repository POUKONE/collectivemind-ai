from alembic import context
from sqlalchemy import create_engine

from collectivemind.config import Settings
from collectivemind.storage.models import Base

url = context.config.get_main_option("sqlalchemy.url") or Settings().database_url.get_secret_value()
if not url:
    raise SystemExit("DATABASE_URL is not set")

engine = create_engine(url)
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
engine.dispose()
