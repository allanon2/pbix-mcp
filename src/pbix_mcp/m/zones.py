"""Windows' zone rules as .NET Framework 4.8 applies them (pivot-studio #380).

Desktop's engine reads a zone's offset through ``TimeZoneInfo``, built from the registry: a zone's earliest adjustment
rule starts at DateTime.MinValue, so it applies to every earlier date (1950-01-01 in AUS Eastern is +11:00, measured
2026-12-02, HL53), where the tz database has the zone's real history. ``GetUtcOffset`` of a wall time and of a UTC
instant are ported from microsoft/referencesource (``mscorlib/system/timezoneinfo.cs``; MIT License, Copyright (c)
Microsoft Corporation; see THIRD_PARTY_NOTICES.md) over the rules .NET Framework holds on the NUC
(``_zone_rules_data``: GetAdjustmentRules and the internal BaseUtcOffsetDelta). Ticks throughout (100 ns from
0001-01-01), as DateTime's, so ``AddTicks(-1)`` and AddYears' clamping hold exactly.
"""
from __future__ import annotations

import calendar
import datetime as dt
from typing import NamedTuple, Optional

from ._zone_rules_data import IANA_TO_WINDOWS, WINDOWS_ZONES
from .values import Refusal

TICKS_PER_DAY = 864_000_000_000
_TICKS_PER_MS = 10_000
_MAX_TICKS = 3_155_378_975_999_999_999              # DateTime.MaxValue
_MIN_DATE_ONLY = TICKS_PER_DAY                       # s_minDateOnly: new DateTime(1, 1, 2)
_MAX_DATE_ONLY = (dt.date(9999, 12, 31).toordinal() - 1) * TICKS_PER_DAY    # s_maxDateOnly


class _Transition(NamedTuple):
    fixed: bool
    month: int
    week: int
    day: int
    day_of_week: int
    time_of_day: int                                 # a DateTime's ticks (0001-01-01 and the time)


class _Rule(NamedTuple):
    start: int
    end: int
    delta: int
    base_delta: int
    ts: _Transition
    te: _Transition

    @property
    def has_daylight_saving(self) -> bool:
        return self.delta != 0 or self.ts.time_of_day != 0 or self.te.time_of_day != _TICKS_PER_MS

    def _marker(self, t: _Transition) -> bool:
        tod = t.time_of_day % TICKS_PER_DAY
        return t.month == 1 and t.day == 1 and tod // 10_000_000 == 0 and _year(self.start) == _year(self.end)

    def start_marker(self) -> bool:                  # IsStartDateMarkerForBeginningOfYear
        return self._marker(self.ts)

    def end_marker(self) -> bool:                    # IsEndDateMarkerForEndOfYear
        return self._marker(self.te)


def _out_of_range() -> Refusal:
    # DateTime arithmetic past its range throws ArgumentOutOfRangeException in .NET: not an M error, and unmeasured
    return Refusal("Expression.Error", "A time zone offset this close to DateTime's range isn't supported yet.")


def _checked(t: int) -> int:
    if not 0 <= t <= _MAX_TICKS:
        raise _out_of_range()
    return t


def _date(t: int) -> dt.date:
    return dt.date.fromordinal(t // TICKS_PER_DAY + 1)


def _year(t: int) -> int:
    return _date(t).year


def ticks(y: int, mo: int, d: int, h: int = 0, mi: int = 0, s: int = 0, ms: int = 0) -> int:
    return (dt.date(y, mo, d).toordinal() - 1) * TICKS_PER_DAY + ((h * 60 + mi) * 60 + s) * 10_000_000 + ms * _TICKS_PER_MS


def _add_years(t: int, n: int) -> int:
    d = _date(t)
    y = d.year + n
    if not 1 <= y <= 9999:
        raise _out_of_range()
    return ticks(y, d.month, min(d.day, calendar.monthrange(y, d.month)[1])) + t % TICKS_PER_DAY


def _transition_to_datetime(year: int, tt: _Transition) -> int:
    """TransitionTimeToDateTime: the time of day to the millisecond, on the rule's day of that year."""
    tod = tt.time_of_day % TICKS_PER_DAY
    h, rest = divmod(tod, 36_000_000_000)
    mi, rest = divmod(rest, 600_000_000)
    s, rest = divmod(rest, 10_000_000)
    ms = rest // _TICKS_PER_MS
    if tt.fixed:
        days = calendar.monthrange(year, tt.month)[1]
        return ticks(year, tt.month, days if days < tt.day else tt.day, h, mi, s, ms)
    if tt.week <= 4:
        value = ticks(year, tt.month, 1, h, mi, s, ms)
        delta = tt.day_of_week - _day_of_week(value)
        if delta < 0:
            delta += 7
        delta += 7 * (tt.week - 1)
        return value + delta * TICKS_PER_DAY
    days = calendar.monthrange(year, tt.month)[1]
    value = ticks(year, tt.month, days, h, mi, s, ms)
    delta = _day_of_week(value) - tt.day_of_week
    if delta < 0:
        delta += 7
    return value - delta * TICKS_PER_DAY


def _day_of_week(t: int) -> int:
    return (t // TICKS_PER_DAY + 1) % 7              # 0001-01-01 is a Monday (DayOfWeek 1)


def _check_is_dst(start: int, time: int, end: int, ignore_year_adjustment: bool) -> bool:
    if not ignore_year_adjustment:
        sy, ey = _year(start), _year(end)
        if sy != ey:
            end = _add_years(end, sy - ey)
        ty = _year(time)
        if sy != ty:
            time = _add_years(time, sy - ty)
    if start > end:
        return time < end or time >= start
    return start <= time < end


class WindowsZone(dt.tzinfo):
    """A Windows zone as an engine zone: ``utcoffset`` is GetUtcOffset of an unspecified wall time (NoThrowOnInvalid-
    Time: the standard offset in a repeated or a skipped hour), ``fromutc`` GetUtcOffsetFromUtc."""

    def __init__(self, windows_id: str):
        base, rules = WINDOWS_ZONES[windows_id]
        self.windows_id = windows_id
        self._base = base
        self._rules = tuple(_Rule(r[0], r[1], r[2], r[3], _Transition(bool(r[4][0]), *r[4][1:]),
                                  _Transition(bool(r[5][0]), *r[5][1:])) for r in rules)

    def __repr__(self) -> str:
        return f"WindowsZone({self.windows_id!r})"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, WindowsZone) and other.windows_id == self.windows_id

    def __hash__(self) -> int:
        return hash(("WindowsZone", self.windows_id))

    # --- TimeZoneInfo ---------------------------------------------------------------------------------------------

    def _rule_for(self, t: int) -> Optional[_Rule]:   # GetAdjustmentRuleForTime: by the date
        date = t - t % TICKS_PER_DAY
        return next((r for r in self._rules if r.start <= date <= r.end), None)

    def _daylight(self, year: int, rule: _Rule) -> tuple[int, int, int]:
        return _transition_to_datetime(year, rule.ts), _transition_to_datetime(year, rule.te), rule.delta

    def _is_daylight_savings(self, time: int, rule: _Rule) -> bool:
        """GetIsDaylightSavings for a time of kind Unspecified."""
        start, end, delta = self._daylight(_year(time), rule)
        invalid_at_start = rule.delta > 0
        s = ticks(_year(start), 1, 1) if rule.start_marker() else _checked(start + (rule.delta if invalid_at_start else 0))
        e = ticks(_year(end) + 1, 1, 1) - 1 if rule.end_marker() and _year(end) < 9999 else \
            (_MAX_TICKS if rule.end_marker() else _checked(end + (-rule.delta if invalid_at_start else 0)))
        return _check_is_dst(s, time, e, False)

    def offset_of_wall(self, time: int) -> int:
        """GetUtcOffset(time, zone, flags), ticks."""
        offset = self._base
        rule = self._rule_for(time)
        if rule is not None:
            offset += rule.base_delta
            if rule.has_daylight_saving and self._is_daylight_savings(time, rule):
                offset += rule.delta
        return offset

    def offset_of_utc(self, time: int) -> int:
        """GetUtcOffsetFromUtc(time, zone), ticks."""
        offset = self._base
        if time > _MAX_DATE_ONLY:
            rule, year = self._rule_for(_MAX_TICKS), 9999
        elif time < _MIN_DATE_ONLY:
            rule, year = self._rule_for(0), 1
        else:
            target = time + offset
            year, rule = _year(target), self._rule_for(target)
        if rule is not None:
            offset += rule.base_delta
            if rule.has_daylight_saving and self._is_daylight_savings_from_utc(time, year, self._base, rule):
                offset += rule.delta
        return offset

    def _is_daylight_savings_from_utc(self, time: int, year: int, utc: int, rule: _Rule) -> bool:
        offset = utc + rule.base_delta
        start, end, delta = self._daylight(year, rule)
        ignore = False
        sy, ey = _year(start), _year(end)
        if rule.start_marker() and sy > 1:
            prev = self._rule_for(ticks(sy - 1, 12, 31))
            if prev is not None and prev.end_marker():
                pstart, _, _ = self._daylight(sy - 1, prev)
                s = _checked(pstart - utc - prev.base_delta)
                ignore = True
            else:
                s = _checked(ticks(sy, 1, 1) - offset)
        else:
            s = _checked(start - offset)
        if rule.end_marker() and ey < 9999:
            nxt = self._rule_for(ticks(ey + 1, 1, 1))
            if nxt is not None and nxt.start_marker():
                if nxt.end_marker():
                    e = _checked(ticks(ey + 1, 12, 31) - utc - nxt.base_delta - nxt.delta)
                else:
                    _, nend, _ = self._daylight(ey + 1, nxt)
                    e = _checked(nend - utc - nxt.base_delta - nxt.delta)
                ignore = True
            else:
                e = _checked(ticks(ey + 1, 1, 1) - 1 - offset - rule.delta)
        else:
            e = _checked(end - offset - rule.delta)
        return _check_is_dst(s, time, e, ignore)

    # --- tzinfo ---------------------------------------------------------------------------------------------------

    def _offset(self, d: dt.datetime) -> int:
        """GetUtcOffset of the wall time; with fold=1 (set by ``fromutc`` only) the instant's own offset, the other of
        the two in a repeated hour (HL81: ToLocal keeps the true offset there)."""
        t = _ticks_of(d)
        wall = self.offset_of_wall(t)
        if not d.fold:
            return wall
        near = {r for r in self._rules if r.start - TICKS_PER_DAY <= t - t % TICKS_PER_DAY <= r.end + TICKS_PER_DAY}
        offs = sorted({self._base + r.base_delta + d for r in near for d in (0, r.delta)} - {wall})
        for off in offs:                         # a daylight delta, or a base change at a rule's edge
            if 0 <= t - off <= _MAX_TICKS and self.offset_of_utc(t - off) == off:
                return off
        return wall

    def utcoffset(self, d: Optional[dt.datetime]) -> Optional[dt.timedelta]:
        if d is None:
            return None
        return dt.timedelta(microseconds=self._offset(d) // 10)

    def dst(self, d: Optional[dt.datetime]) -> Optional[dt.timedelta]:
        if d is None:
            return None
        rule = self._rule_for(_ticks_of(d))
        standard = self._base + (rule.base_delta if rule is not None else 0)
        return dt.timedelta(microseconds=(self._offset(d) - standard) // 10)

    @staticmethod
    def ticks_of(d: dt.datetime) -> int:
        return _ticks_of(d)

    def tzname(self, d: Optional[dt.datetime]) -> str:
        return self.windows_id

    def fromutc(self, d: dt.datetime) -> dt.datetime:
        """GetUtcOffsetFromUtc: the wall time, with fold=1 where its own offset isn't the wall time's GetUtcOffset."""
        naive = d.replace(tzinfo=None)
        off = self.offset_of_utc(_ticks_of(naive))
        wall = naive + dt.timedelta(microseconds=off // 10)
        return wall.replace(tzinfo=self, fold=int(self.offset_of_wall(_ticks_of(wall)) != off))


def _ticks_of(d: dt.datetime) -> int:
    return (d.toordinal() - 1) * TICKS_PER_DAY + ((d.hour * 60 + d.minute) * 60 + d.second) * 10_000_000 \
        + d.microsecond * 10


_CACHE: dict[str, WindowsZone] = {}


def windows_zone(zone: dt.tzinfo) -> dt.tzinfo:
    """The engine zone as Desktop reads it: a zone named by a tz database key whose Windows zone is held becomes that
    Windows zone (Windows' timezoneMapping.xml), a zone read from a file under such a key too; any other zone (a fixed
    offset, a zone with no key or one Windows doesn't map) is kept as it is."""
    key = getattr(zone, "key", None)
    win = IANA_TO_WINDOWS.get(key) if isinstance(key, str) else None
    if win is None:
        return zone
    if win not in _CACHE:
        _CACHE[win] = WindowsZone(win)
    return _CACHE[win]
