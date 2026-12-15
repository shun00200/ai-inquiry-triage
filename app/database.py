from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import Settings


def session_factory(settings: Settings):
    engine = create_engine(
        settings.database_url.get_secret_value(),
        pool_pre_ping=True,
        hide_parameters=True,
        connect_args={"connect_timeout": 3, "options": "-c statement_timeout=5000"},
    )
    return engine, sessionmaker(engine, expire_on_commit=False)
