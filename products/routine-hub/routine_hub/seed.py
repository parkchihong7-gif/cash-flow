"""예시 값 — 처음 열었을 때 빈 화면 대신 «이렇게 쓰는구나» 를 보여 준다.

전부 `example=1` 이라 [예시 지우기] 한 번에 사라진다. 실제로 돈 기록이 아니다.
"""

from __future__ import annotations

from .store import Store

PROVIDERS = [
    dict(name="Claude", vendor="Anthropic", connect="api", plan="paid", env_key="ANTHROPIC_API_KEY",
         tasks="글쓰기, 검토", instructions="존댓말로. 자료에 없는 숫자는 지어내지 않기.",
         monthly_won=20000),
    dict(name="Gemini", vendor="Google", connect="api", plan="free", env_key="GEMINI_API_KEY",
         tasks="단순 정보 확인, 웹사이트 조사, 요약", instructions="표로 답하기. 출처 주소를 꼭 달기.",
         daily_limit=50, fallback="Claude"),
    dict(name="나노바나나", vendor="Google", connect="api", plan="paid", env_key="GEMINI_API_KEY",
         tasks="이미지", instructions="가로 16:9, 글자 없는 그림.", daily_limit=20),
    dict(name="Grok", vendor="xAI", connect="api", plan="paid", env_key="XAI_API_KEY",
         base_url="https://api.x.ai/v1",
         tasks="동영상", instructions="6초 안, 세로 9:16.", daily_limit=5),
    dict(name="ChatGPT", vendor="OpenAI", connect="pc", plan="paid",
         tasks="번역", instructions="구독 계정이라 PC 의 Aside 가 대신 합니다."),
]

ROUTINES = [
    dict(name="블로그 글 준비 3편", cadence="daily", at="08:00",
         steps=[{"task": "웹사이트 조사", "prompt": "오늘 주제의 최근 소식 3가지"},
                {"task": "글쓰기", "prompt": "조사한 것으로 초안 3편"},
                {"task": "이미지", "prompt": "글마다 대표 그림 1장"}],
         deliver="승인함 → 발행 대기"),
    dict(name="경쟁 상품 값 변동 살피기", cadence="daily", at="10:00",
         steps=[{"task": "변화 확인", "prompt": "https://example.com/product-a\nhttps://example.com/product-b"}],
         deliver="텔레그램", needs_approval=False),
    dict(name="주간 보고서 초안", cadence="weekly", at="월 09:00",
         steps=[{"task": "요약", "prompt": "지난주 구글시트 숫자 요약"},
                {"task": "글쓰기", "prompt": "보고서 초안"}],
         deliver="메일"),
]


def seed(store: Store) -> int:
    """비어 있을 때만 넣는다. 사장님이 예시를 지운 뒤에는 다시 넣지 않는다."""
    if not store.is_empty() or store.was_seeded():
        return 0
    for row in PROVIDERS:
        store.add_provider(example=True, **row)
    ids = [store.add_routine(example=True, **row) for row in ROUTINES]
    store.add_run("블로그 글 준비 3편", routine_id=ids[0], source="예약", provider="Gemini → Claude",
                  status="ok", seconds=212, cost_won=380, started="예시 08:00", example=True)
    store.add_run("경쟁 상품 값 변동 살피기", routine_id=ids[1], source="예약", provider="Gemini",
                  status="ok", seconds=41, cost_won=0, note="바뀐 곳 1곳", started="예시 10:00", example=True)
    store.add_run("이 주소 3개를 읽고 차이를 표로", source="Claude Duet", provider="Gemini",
                  status="failed", seconds=75, note="주소 1곳이 로그인 필요 — PC 로 넘겨야 함",
                  started="예시 11:20", example=True)
    for n in (1, 2, 3):
        store.add_approval(f"[예시] 블로그 초안 {n}", "본문은 3단계부터 실제로 채워집니다.",
                           routine_id=ids[0], provider="Claude", example=True)
    store.set_setting("monthly_budget_won", "50000")
    with store._db() as db:
        db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('seeded','1')")
    return store.example_count()
