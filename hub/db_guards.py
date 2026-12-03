"""Database rules that Django's model layer can't express: the append-only tables.

SQLite triggers are dropped when Django rebuilds a table, so they are (re)created after every migrate.
PostgreSQL gets the same rule from a trigger function created here too (CREATE OR REPLACE is idempotent).
"""

APPEND_ONLY = ["hub_auditlog", "payments_ledgerentry"]


def ensure_append_only(connection):
    tables = set(connection.introspection.table_names())
    with connection.cursor() as cursor:
        if connection.vendor == "postgresql":
            cursor.execute(
                """CREATE OR REPLACE FUNCTION hub_append_only() RETURNS trigger AS $$
                BEGIN RAISE EXCEPTION 'append_only: % rows are never changed or removed', TG_TABLE_NAME; END;
                $$ LANGUAGE plpgsql"""
            )
        for t in APPEND_ONLY:
            if t not in tables:
                continue
            if connection.vendor == "sqlite":
                for op in ("UPDATE", "DELETE"):
                    cursor.execute(
                        f"CREATE TRIGGER IF NOT EXISTS {t}_no_{op.lower()} BEFORE {op} ON {t} "
                        f"BEGIN SELECT RAISE(ABORT, 'append_only'); END"
                    )
            elif connection.vendor == "postgresql":
                cursor.execute(f"DROP TRIGGER IF EXISTS {t}_append_only ON {t}")
                cursor.execute(
                    f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} "
                    f"FOR EACH ROW EXECUTE FUNCTION hub_append_only()"
                )


def on_post_migrate(using, **kwargs):
    from django.db import connections

    ensure_append_only(connections[using])
