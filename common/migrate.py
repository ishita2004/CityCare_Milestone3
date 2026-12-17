"""Alembic runner shared by all services.

    python -m common.migrate                 upgrade the database of the service in the current directory to head
    python -m common.migrate revision "msg"  autogenerate a revision from the models
"""
import asyncio
import pathlib
import sys

from alembic import command, context
from alembic.config import Config

APPEND_ONLY = """
CREATE OR REPLACE FUNCTION audit_is_append_only() RETURNS trigger LANGUAGE plpgsql AS
$$ BEGIN RAISE EXCEPTION 'audit_log is append-only'; END $$;
CREATE TRIGGER audit_append_only BEFORE UPDATE OR DELETE ON audit_log
FOR EACH ROW EXECUTE FUNCTION audit_is_append_only();
"""


def add_audit_trigger(op) -> None:
    for stmt in APPEND_ONLY.strip().split(";\nCREATE TRIGGER"):
        op.execute(stmt if stmt.startswith("CREATE OR") else "CREATE TRIGGER" + stmt)


def run_env() -> None:
    """Body of every service's migrations/env.py."""
    from common.db import Base, engine

    def go(conn) -> None:
        # one migrator at a time, even when several replicas start together
        conn.exec_driver_sql("SELECT pg_advisory_lock(727274)")
        context.configure(connection=conn, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()

    async def main() -> None:
        async with engine().connect() as c:
            await c.run_sync(go)
            await c.commit()
        await engine().dispose()

    asyncio.run(main())


def main() -> None:
    cfg = Config()
    cfg.set_main_option("script_location", str(pathlib.Path.cwd() / "migrations").replace("%", "%%"))
    if len(sys.argv) > 2 and sys.argv[1] == "revision":
        command.revision(cfg, sys.argv[2], autogenerate=True, rev_id=sys.argv[3] if len(sys.argv) > 3 else None)
    else:
        command.upgrade(cfg, "head")
        print("migrated")


if __name__ == "__main__":
    main()
