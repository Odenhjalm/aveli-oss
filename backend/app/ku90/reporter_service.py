"""Opt-in GET endpoints using Aveli sessions and a dedicated private PostgreSQL service."""

from pathlib import Path

import psycopg
from fastapi import HTTPException

from .accounting import downloads
from .booking_source import live_entries, test_entries, has_test_access
from .register import Register
from .views import private_app, reporter_reads


def reporter_application(key_file: Path | None, *, accounting_source=live_entries):
    from ..auth import require_app_entry

    if key_file is None:
        raise ValueError("KU90 reporter reads require a mounted register key")
    key = key_file.read_bytes()
    if len(key) != 32:
        raise ValueError("KU90 requires a 32-byte register key")

    def register():
        try:
            db = psycopg.connect(
                "service=ku90_reporter_read", connect_timeout=5, autocommit=True
            )
        except psycopg.OperationalError:
            raise HTTPException(503, "KU90 register unavailable") from None
        with db:
            if db.info.user != "ku90_reporter_read":
                raise HTTPException(503, "KU90 register unavailable")
            yield Register(db, key, schema=None)

    app = private_app()
    app.include_router(reporter_reads(register, require_app_entry))
    production_source = accounting_source is live_entries
    app.include_router(
        downloads(
            register,
            require_app_entry,
            source=accounting_source,
            test_source=test_entries if production_source else None,
            test_access=has_test_access if production_source else None,
        )
    )
    return app
