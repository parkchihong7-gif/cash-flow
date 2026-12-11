"""업무 종류와 연결 방식 — 화면·저장소·(다음 단계의) 실행기가 함께 쓰는 낱말.

업무 종류는 **고정 목록이 아니다.** 아래는 기본으로 내놓는 것이고, 사장님이
업무 지시서에 새 낱말을 적으면 그대로 받는다. 목록을 닫아 두면 "동영상 자막"
같은 새 일이 생길 때마다 코드를 고쳐야 한다.
"""

from __future__ import annotations

#: 기본 업무 종류. (낱말, 한 줄 설명)
TASKS: list[tuple[str, str]] = [
    ("단순 정보 확인", "날짜·값·사실 한 줄을 확인합니다"),
    ("웹사이트 조사", "주소를 읽고 정리합니다"),
    ("글쓰기", "초안을 씁니다. 사람이 고쳐서 씁니다"),
    ("요약", "긴 글을 줄입니다"),
    ("검토", "다른 AI 가 쓴 것을 다시 봅니다"),
    ("이미지", "그림을 만듭니다"),
    ("동영상", "짧은 영상을 만듭니다"),
    ("번역", "말을 옮깁니다"),
]
TASK_NAMES = [name for name, _ in TASKS]

#: 루틴 단계에서만 고르는 일. 담당표에 따로 줄을 두지 않고 오른쪽 업무의 담당 AI 가 맡는다.
WATCH = "변화 확인"
STEP_ALIAS = {WATCH: "웹사이트 조사"}
STEP_NAMES = TASK_NAMES + list(STEP_ALIAS)

#: 사람이 보기 전에는 다음 단계로 넘기지 않는 업무. 끌 수 없다(양산형 콘텐츠 정책).
ALWAYS_REVIEW = {"이미지", "동영상", "글쓰기"}

#: 연결 방식. 무엇이 서버에서 되고 무엇이 PC 가 있어야 하는지가 여기서 갈린다.
CONNECT = {
    "api": "API 키 — 서버가 직접 부릅니다 (PC 를 꺼도 됨)",
    "pc": "PC 에서 실행 — 구독만 있는 계정. Aside·확장 프로그램이 대신 합니다",
}
CONNECT_LABEL = {"api": "API 키", "pc": "PC 에서 실행"}
PLAN_LABEL = {"free": "무료", "paid": "유료"}


def split_tasks(text: str) -> list[str]:
    """«조사, 글쓰기 / 요약» 처럼 적은 것을 낱말 목록으로. 순서를 지키고 겹친 것은 뺀다."""
    out: list[str] = []
    for part in str(text or "").replace("/", ",").replace("\n", ",").replace("·", ",").split(","):
        word = part.strip()
        if word and word not in out:
            out.append(word)
    return out
