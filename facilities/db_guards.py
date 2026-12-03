"""No two confirmed bookings may overlap in a space. PostgreSQL: exclusion constraint. SQLite: triggers."""

CLASH = """SELECT RAISE(ABORT, 'booking_no_overlap_in_space') WHERE EXISTS (
    SELECT 1 FROM facilities_booking b WHERE b.space_id = NEW.space_id AND b.status = 'confirmed' AND b.id IS NOT NEW.id
      AND julianday(b."start") < julianday(NEW."end") AND julianday(b."end") > julianday(NEW."start"));"""


def ensure(connection):
    if "facilities_booking" not in connection.introspection.table_names():
        return
    with connection.cursor() as c:
        if connection.vendor == "sqlite":
            for op in ("INSERT", "UPDATE"):
                c.execute(
                    f"CREATE TRIGGER IF NOT EXISTS booking_no_overlap_{op.lower()} BEFORE {op} ON facilities_booking "
                    f"WHEN NEW.status = 'confirmed' BEGIN {CLASH} END"
                )
        elif connection.vendor == "postgresql":
            c.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
            c.execute("SELECT 1 FROM pg_constraint WHERE conname = 'booking_no_overlap_in_space'")
            if not c.fetchone():
                c.execute("""ALTER TABLE facilities_booking ADD CONSTRAINT booking_no_overlap_in_space
                    EXCLUDE USING gist (space_id WITH =, tstzrange("start", "end") WITH &&) WHERE (status = 'confirmed')""")


def on_post_migrate(using, **kwargs):
    from django.db import connections

    ensure(connections[using])
