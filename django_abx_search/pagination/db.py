import time
from contextlib import contextmanager


def preview_timed_out(error):
    """Check whether a database error came from an interrupted SQLite statement or a cancelled PostgreSQL query."""
    cause = error.__cause__
    return getattr(cause, "sqlite_errorcode", None) == 9 or getattr(cause, "sqlstate", None) == "57014"


@contextmanager
def preview_query_budget(using, milliseconds=200):
    """Use a `with` block to limit how long a preview query may run on the database alias `using`."""
    from django.db import connections, transaction

    connection = connections[using]
    if connection.vendor == "sqlite":
        connection.ensure_connection()
        raw = connection.connection
        deadline = time.monotonic() + milliseconds / 1000
        raw.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1_000)
        try:
            yield
        finally:
            raw.set_progress_handler(None, 0)
    else:
        previous = None
        nested = connection.in_atomic_block
        with transaction.atomic(using=using), connection.cursor() as cursor:
            # SET LOCAL lasts until the outer transaction commits. Restore
            # its deadline on success; PostgreSQL restores it on rollback.
            if nested:
                cursor.execute("SHOW statement_timeout")
                previous = cursor.fetchone()[0]
            cursor.execute("SELECT set_config('statement_timeout', %s, true)", [f"{milliseconds}ms"])
            yield
            if previous is not None:
                cursor.execute("SELECT set_config('statement_timeout', %s, true)", [previous])
