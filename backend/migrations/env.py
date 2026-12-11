from alembic import context

import sellerpilot.schema
from sellerpilot.config import Settings
from sellerpilot.db import Base, open_engine


url = Settings().database_url


def render_type(kind, value, _context):
    if kind == "type" and isinstance(value, sellerpilot.schema.Money):
        return repr(value)
    return False


if context.is_offline_mode():
    context.configure(url=url, target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = open_engine(url)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata, render_item=render_type)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()
