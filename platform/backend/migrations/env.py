import os
from alembic import context
from sqlalchemy import create_engine

def run(connection):
    context.configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()

provided=context.config.attributes.get('connection')
if provided is not None:
    run(provided)
else:
    with create_engine(os.environ["QUANTAI_DATABASE_URL"]).connect() as connection:
        run(connection)
