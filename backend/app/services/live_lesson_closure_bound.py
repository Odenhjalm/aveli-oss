
from __future__ import annotations

from datetime import timedelta
from typing import Final


# §2.1 — how long the closure act waits for the teacher to begin.
CLOSURE_PATIENCE_BOUND: Final[timedelta] = timedelta(minutes=10)

# §2.3 — the absolute maximum, measured from closure, whatever the teacher does.
CLOSURE_CEILING: Final[timedelta] = timedelta(hours=1)

# The amendment this module carries, named so a reader can check the values
# against the clause without leaving the file.
BOUND_AUTHORITY_ID: Final[str] = (
    "LLCA-CLOSURE-WINDOW-BOUND-AMENDMENT-2026-08-07-v1"
)
