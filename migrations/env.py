# MODULE: storage
# PURPOSE: Подключает Alembic к проектной базе и выполняет миграции.
# DEPENDENCIES: alembic.ini, DATABASE_URL, SQLAlchemy.

import os

from alembic import context
from sqlalchemy import create_engine, pool
from sqlalchemy.engine import make_url


raw_url = os.environ.get("DATABASE_URL")
if not raw_url:
    raise RuntimeError("DATABASE_URL must point to a PostgreSQL database")

url = make_url(raw_url)
if url.get_backend_name() != "postgresql":
    raise RuntimeError("DATABASE_URL must use PostgreSQL")
if url.drivername == "postgresql":
    url = url.set(drivername="postgresql+psycopg")

if context.is_offline_mode():
    context.configure(dialect_name="postgresql", literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(url, poolclass=pool.NullPool)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()
