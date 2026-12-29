from alembic import context
from app.database import Base, engine
from app import assessment, catalog, partner, question, section, series  # Register application tables in Base.metadata.

with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
