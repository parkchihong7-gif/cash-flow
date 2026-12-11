"""제작 현황 — 단계표. 한 단계가 끝날 때마다 **여기 한 줄만** 고친다.

화면(제작 현황 탭)·명령줄(`cli.py stages`)·시험이 이 목록 하나를 본다.
"""

from __future__ import annotations

from dataclasses import dataclass

DONE, NOW, WAIT = "완료", "진행 중", "대기"


@dataclass(frozen=True)
class Stage:
    number: int
    title: str
    hours: float
    check: str          # 사장님이 눈으로 확인할 것
    state: str = WAIT


STAGES: list[Stage] = [
    Stage(0, "기획안, 정할 것", 0, "17번·Cloud Run·AI 계정 추가·Duet 방향 확정", DONE),
    Stage(1, "17번 뼈대와 화면 틀 (예시 값)", 3, "화면이 2번·4번과 같은 모양으로 뜬다", DONE),
    Stage(2, "AI 연결: [+ 추가], 업무 지시서, 연결 확인, 명령 실행", 4,
          "키를 넣은 AI 의 [연결 확인] 이 초록, 명령 한 줄에 답이 온다", DONE),
    Stage(3, "루틴 (개수 제한 없음, 예약, 여러 단계)", 4, "루틴 10개를 넣어도 제때 돈다", DONE),
    Stage(4, "승인함, 발행 대기, 실행 기록, 비용 한도", 3, "승인한 글만 발행 대기에 남는다", DONE),
    Stage(5, "웹 명령 (검색·읽기·비교·변화 알림·표로 뽑기)", 3, "주소 3개를 주고 «비교해 줘» 하면 표가 나온다", DONE),
    Stage(6, "Claude 연결 문 — Claude 대화창과 Duet", 3, "말로 시키면 루틴이 만들어진다", DONE),
    Stage(7, "Aside·확장 프로그램·텔레그램·주소 호출 연결", 3, "Aside 루틴이 발행 대기 목록을 읽어 간다", DONE),
    Stage(8, "클라우드에 올리기, 휴대폰 화면, 시험, 사용법", 3, "휴대폰에서 접속해 루틴을 켜고 끈다", DONE),
]


def summary() -> dict:
    done = [s for s in STAGES if s.state == DONE]
    left = [s for s in STAGES if s.state != DONE]
    return {
        "done": len(done), "total": len(STAGES),
        "hours_left": sum(s.hours for s in left),
        "next": left[0] if left else None,
    }
