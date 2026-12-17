from __future__ import annotations


_HAS_BEGUN_TEMPLATE = """
    exists (
        select 1
          from app.classroom_sessions as derivation_session
         where derivation_session.schedule_id = {gathering}.id
           and derivation_session.started_at is not null
    )
"""


_IS_LIVE_TEMPLATE = """
    exists (
        select 1
          from app.classroom_sessions as derivation_session
         where derivation_session.schedule_id = {gathering}.id
           and derivation_session.lifecycle_status = 'live'
    )
"""


def is_live_now_sql(gathering: str = "gathering") -> str:
    alias = gathering.strip()
    if not alias:
        raise ValueError("gathering_lifecycle_derivation_alias_missing")
    return _IS_LIVE_TEMPLATE.format(gathering=alias)


def has_begun_sql(gathering: str = "gathering") -> str:
    """The SQL fragment, bound to the caller's alias for `app.gatherings`.

    Interpolated into a larger query, so it is deliberately parameter-free:
    there is nothing here a caller could pass a value for, and therefore nothing
    to bind. `gathering` is an identifier the calling module writes itself, not
    input from a request.
    """
    alias = gathering.strip()
    if not alias:
        raise ValueError("gathering_lifecycle_derivation_alias_missing")
    return _HAS_BEGUN_TEMPLATE.format(gathering=alias)
