
from .practice_booking_service import PracticeError


EXTENDED_PRACTICE_ACCESS_LIT = False


class ExtendedPracticeAccessClosed(PracticeError):
    def __init__(self):
        self.code = "practice_extended_access_not_lit"
        self.status_code = 410
        Exception.__init__(self, self.code)


def is_open():
    return EXTENDED_PRACTICE_ACCESS_LIT is True


def require_open():
    if not is_open():
        raise ExtendedPracticeAccessClosed()
