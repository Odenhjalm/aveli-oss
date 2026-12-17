"""Swedish calendar dates for membership and education receipts."""
from datetime import datetime
from zoneinfo import ZoneInfo

_MONTHS = ('januari', 'februari', 'mars', 'april', 'maj', 'juni',
           'juli', 'augusti', 'september', 'oktober', 'november', 'december')


def stockholm_date(value: datetime | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ValueError('Aware date required')
    date = value.astimezone(ZoneInfo('Europe/Stockholm'))
    return f'{date.day} {_MONTHS[date.month - 1]} {date.year}'
