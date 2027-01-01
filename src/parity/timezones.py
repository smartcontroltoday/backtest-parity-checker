"""Wall-clock time of a platform to UTC."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from parity.model import ParityError

_NEW_YORK = ZoneInfo("America/New_York")
_BERLIN = ZoneInfo("Europe/Berlin")


@dataclass(frozen=True, slots=True)
class Zone:
    """An IANA zone plus a fixed shift.

    ``America/New_York+07:00`` is the usual clock of MetaTrader brokers: New York time + 7 hours, so that
    the daily bar starts at the New York close all year.
    """

    name: str
    zone: ZoneInfo
    shift: timedelta

    @classmethod
    def parse(cls, text: str) -> Zone:
        found = re.fullmatch(r"([A-Za-z]+(?:[/_-][A-Za-z]+)*)(?:([+-])(\d{2}):(\d{2}))?", text)
        if not found or int(found[4] or 0) > 59:
            raise ParityError(f"time zone {text!r}: expected an IANA name, optionally with a shift such as +07:00")
        try:
            zone = ZoneInfo(found[1])
        except (ZoneInfoNotFoundError, ValueError, OSError):
            raise ParityError(f"time zone {text!r}: unknown IANA name {found[1]!r}") from None
        shift = timedelta(hours=int(found[3] or 0), minutes=int(found[4] or 0))
        return cls(text, zone, -shift if found[2] == "-" else shift)

    def to_utc(self, wall: datetime) -> datetime:
        """Refuse wall-clock times that a clock change skips or repeats instead of choosing one."""
        local = wall - self.shift
        first, second = local.replace(tzinfo=self.zone, fold=0), local.replace(tzinfo=self.zone, fold=1)
        if first.utcoffset() != second.utcoffset():
            exists = first.astimezone(UTC).astimezone(self.zone).replace(tzinfo=None) == local
            problem = "happens twice" if exists else "does not exist"
            raise ParityError(f"{wall} {problem} in {self.name} (clock change); export the list in UTC")
        return first.astimezone(UTC)


def season(day: date) -> str:
    """Which of the two regions is on summer time. Their clock changes are one to three weeks apart."""
    noon = datetime(day.year, day.month, day.day, 12, tzinfo=UTC)
    us, eu = bool(noon.astimezone(_NEW_YORK).dst()), bool(noon.astimezone(_BERLIN).dst())
    return f"US {'summer' if us else 'winter'}, EU {'summer' if eu else 'winter'}"
