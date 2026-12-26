"""언제 돌릴지 — 사람이 적은 «08:00, 13:00» 을 읽고, 지금 돌 차례인 것을 고른다.

적는 법
-------

* 매일     `08:00, 13:00`           하루에 몇 번이든 쉼표로
* 매주     `월 09:00, 목 18:30`     요일을 앞에
* 매시간   `30`                     매시 몇 분 (비우면 정각)
* 시간대 반복 `09:00~22:30 매 30분`  매일 그 시간대 안에서 몇 분마다
* 손으로   (비움)                   [지금 돌리기] 로만

지키는 것
---------

* **한국 시각**으로 읽는다. 서버가 어느 나라에 있든 사장님이 적은 «8시» 는 한국 8시다.
* 한 번의 때(slot)는 **한 번만** 돈다. 깨우는 신호가 겹쳐 와도 두 번 돌지 않는다(store.claim_slot).
* 서버가 꺼져 있다 켜졌을 때 **밀린 것을 몰아서 돌리지 않는다.** 가장 최근 것 하나만,
  그것도 6시간 안의 것만 돌린다. 아침 8시 글을 밤 11시에 한꺼번에 만드는 것은 아무도 바라지 않는다.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
DAYS = "월화수목금토일"
GRACE = timedelta(hours=6)
_CLOCK = re.compile(r"^(\d{1,2}):(\d{2})$")


class ScheduleError(ValueError):
    pass


def now() -> datetime:
    return datetime.now(KST).replace(tzinfo=None)


def _clock(text: str) -> tuple[int, int]:
    match = _CLOCK.match(text.strip())
    if not match or int(match[1]) > 23 or int(match[2]) > 59:
        raise ScheduleError(f"«{text.strip()}» 는 시각이 아닙니다. 08:00 처럼 적어 주세요")
    return int(match[1]), int(match[2])


_SPAN = re.compile(r"^(\d{1,2}:\d{2})\s*[~\-–]\s*(\d{1,2}:\d{2})\s*[,/]?\s*매?\s*(\d{1,3})\s*분?(?:마다)?$")


def interval(at: str) -> tuple[tuple[int, int], tuple[int, int], int]:
    """«09:00~22:30 매 30분» → ((9, 0), (22, 30), 30)."""
    match = _SPAN.match(str(at or "").strip())
    if not match:
        raise ScheduleError("시간대 반복은 «09:00~22:30 매 30분» 처럼 적어 주세요")
    start, end, every = _clock(match[1]), _clock(match[2]), int(match[3])
    if start >= end:
        raise ScheduleError("시간대의 시작이 끝보다 앞이어야 합니다 (자정을 넘기는 시간대는 둘로 나눠 주세요)")
    if not 5 <= every <= 720:
        raise ScheduleError("간격은 5분에서 720분 사이로 적어 주세요")
    return start, end, every


def interval_text(at: str) -> str:
    (h1, m1), (h2, m2), every = interval(at)
    return f"{h1:02d}:{m1:02d}~{h2:02d}:{m2:02d} 매 {every}분"


def parse(cadence: str, at: str) -> list[tuple]:
    """적은 것을 (요일 또는 None, 시, 분) 목록으로. 틀리면 무엇이 틀렸는지 말한다."""
    parts = [p.strip() for p in str(at or "").replace("，", ",").split(",") if p.strip()]
    if cadence == "manual":
        return []
    if cadence == "interval":
        (h1, m1), (h2, m2), every = interval(at)
        return [(None, t // 60, t % 60) for t in range(h1 * 60 + m1, h2 * 60 + m2 + 1, every)]
    if cadence == "hourly":
        if not parts:
            return [(None, None, 0)]
        out = []
        for part in parts:
            if not part.isdigit() or int(part) > 59:
                raise ScheduleError("매시간은 몇 분에 돌릴지 0~59 숫자로 적습니다 (비우면 정각)")
            out.append((None, None, int(part)))
        return out
    if not parts:
        raise ScheduleError("몇 시에 돌릴지 적어 주세요 (예: 08:00)")
    if cadence == "daily":
        return [(None, *_clock(part)) for part in parts]
    if cadence == "weekly":
        out = []
        for part in parts:
            day, _, clock = part.partition(" ")
            day = day.rstrip("요일")
            if len(day) != 1 or day not in DAYS:
                raise ScheduleError(f"«{part}» — 매주는 «월 09:00» 처럼 요일을 앞에 적어 주세요")
            out.append((DAYS.index(day), *_clock(clock)))
        return out
    raise ScheduleError("언제 돌릴지는 매일·매주·매시간·손으로 중에서 고릅니다")


def _slots_on(day: datetime, cadence: str, spec: list[tuple]) -> list[datetime]:
    base = day.replace(hour=0, minute=0, second=0, microsecond=0)
    if cadence == "hourly":
        return [base.replace(hour=h, minute=m) for h in range(24) for (_, _, m) in spec]
    return [base.replace(hour=h, minute=m) for (weekday, h, m) in spec
            if weekday is None or weekday == day.weekday()]


def due(cadence: str, at: str, since: datetime, until: datetime) -> list[datetime]:
    """(since, until] 사이에 돌았어야 하는 때. 오래된 것부터."""
    spec = parse(cadence, at)
    if not spec or until <= since:
        return []
    out: list[datetime] = []
    day = since
    while day.date() <= until.date():
        out += [s for s in _slots_on(day, cadence, spec) if since < s <= until]
        day += timedelta(days=1)
    return sorted(set(out))


def next_time(cadence: str, at: str, after: datetime | None = None) -> datetime | None:
    after = after or now()
    try:
        coming = due(cadence, at, after, after + timedelta(days=8))
    except ScheduleError:
        return None
    return coming[0] if coming else None


def label(when: datetime | None, ref: datetime | None = None) -> str:
    if when is None:
        return "—"
    ref = ref or now()
    if when.date() == ref.date():
        return f"오늘 {when:%H:%M}"
    if when.date() == (ref + timedelta(days=1)).date():
        return f"내일 {when:%H:%M}"
    return f"{when:%m/%d}({DAYS[when.weekday()]}) {when:%H:%M}"
