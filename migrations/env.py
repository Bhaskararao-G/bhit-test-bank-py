from alembic import context
from app.database import Base, engine
from app import assessment, assignment, catalog, partner, question, section, series, student

with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
