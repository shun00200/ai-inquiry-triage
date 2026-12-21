from alembic import context
from sqlalchemy import create_engine, pool

from app.config import Settings
from app.models import Base

if context.is_offline_mode():
    raise RuntimeError("Offline SQL export is disabled; use a dedicated local database")


def migrate(connection):
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()


connection = context.config.attributes.get("connection")
if connection is not None:
    migrate(connection)
else:
    engine = create_engine(
        Settings().database_url.get_secret_value(), poolclass=pool.NullPool, hide_parameters=True
    )
    with engine.connect() as connection:
        migrate(connection)
    engine.dispose()
