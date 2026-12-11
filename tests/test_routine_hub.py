"""17번 AI 루틴 대시보드 테스트 (1단계 — 화면 틀과 저장소).

핵심 검사 넷:
1. **개수 제한이 없는가** (AI 계정도 루틴도)
2. **승인 없이 발행 대기로 가는 길이 없는가** (이름 없는 승인도 거절)
3. **키 값이 저장소에 들어가지 않는가**
4. 담당 없는 업무를 화면이 먼저 알리는가
"""

from __future__ import annotations

from pathlib import Path

import pytest

from conftest import load_product_cli
from core.registry import Registry
from core.webui import load_handler
from routine_hub.seed import seed
from routine_hub.stages import DONE, STAGES, summary
from routine_hub.store import Store, StoreError
from routine_hub.tasks import ALWAYS_REVIEW, TASK_NAMES, split_tasks

PRODUCT = Path(__file__).resolve().parents[1] / "products" / "routine-hub"


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "hub.db")


@pytest.fixture
def program(tmp_path, monkeypatch):
    monkeypatch.setenv("ROUTINE_HUB_DB", str(tmp_path / "ui.db"))
    return Registry().require("routine-hub")


def test_등록부에_17번으로_있다(program):
    assert program.number == 17
    assert program.runnable and program.run.dry_run_command


# ───────────────────────────────────────────── 개수 제한 없음
def test_AI_계정을_몇_개든_넣는다(store):
    for n in range(40):
        store.add_provider(f"AI {n}", tasks="요약")
    assert len(store.providers()) == 40


def test_루틴을_몇_개든_넣는다(store):
    for n in range(60):                      # Aside 무료는 3개에서 막힌다
        store.add_routine(f"루틴 {n}", steps=[{"task": "요약"}], needs_approval=False)
    assert store.counts()["routines_on"] == 60


def test_같은_이름의_AI_는_받지_않는다(store):
    store.add_provider("Gemini")
    with pytest.raises(StoreError):
        store.add_provider("Gemini")


# ───────────────────────────────────────────── 담당표
def test_먼저_등록한_AI_가_1순위(store):
    store.add_provider("Gemini", tasks="웹사이트 조사, 요약")
    store.add_provider("Claude", tasks="글쓰기 / 요약")
    assert store.assignments()["요약"] == ["Gemini", "Claude"]
    assert store.pick("글쓰기") == "Claude"
    assert store.pick("동영상") == ""


def test_끄면_담당표에서_빠진다(store):
    first = store.add_provider("Gemini", tasks="요약")
    store.add_provider("Claude", tasks="요약")
    assert store.toggle_provider(first) is False
    assert store.pick("요약") == "Claude"


def test_새_업무_낱말도_받는다(store):
    store.add_provider("Grok", tasks="동영상, 자막 달기")
    assert store.pick("자막 달기") == "Grok"
    assert split_tasks("a, b / a\n c") == ["a", "b", "c"]


# ───────────────────────────────────────────── 키 값
@pytest.mark.parametrize("pasted", ["sk-ant-abc123", "AIzaSyD-xxxx", "xai-12345", "x" * 50, "has space"])
def test_환경변수_칸에_키_값을_넣으면_막는다(store, pasted):
    with pytest.raises(StoreError):
        store.add_provider("X", env_key=pasted)


def test_환경변수_이름은_받는다(store):
    store.add_provider("Gemini", env_key="GEMINI_API_KEY")
    assert store.providers()[0]["env_key"] == "GEMINI_API_KEY"


# ───────────────────────────────────────────── 승인 → 발행 대기
def test_승인_없이_발행_대기로_못_간다(store):
    item = store.add_approval("글 1")
    assert store.publish_queue() == []
    with pytest.raises(StoreError):
        store.mark_published(item)           # 승인 전에는 «발행함» 도 안 된다
    with pytest.raises(StoreError):
        store.decide(item, approve=True, by="  ")
    assert store.publish_queue() == []
    store.decide(item, approve=True, by="홍길동")
    assert [a["title"] for a in store.publish_queue()] == ["글 1"]
    assert store.publish_queue()[0]["approved_by"] == "홍길동"


def test_버린_것과_두_번_처리(store):
    item = store.add_approval("글 2")
    assert store.decide(item, approve=False, by="홍길동") == "rejected"
    assert store.publish_queue() == []
    with pytest.raises(StoreError):
        store.decide(item, approve=True, by="홍길동")


@pytest.mark.parametrize("task", sorted(ALWAYS_REVIEW))
def test_글_그림_영상_루틴은_사람_확인을_끌_수_없다(store, task):
    store.add_routine("r", steps=[{"task": task}], needs_approval=False)
    assert store.routines()[0]["needs_approval"] == 1


def test_단순_확인_루틴은_끌_수_있다(store):
    store.add_routine("r", steps=[{"task": "단순 정보 확인"}], needs_approval=False)
    assert store.routines()[0]["needs_approval"] == 0


def test_단계_없는_루틴은_받지_않는다(store):
    with pytest.raises(StoreError):
        store.add_routine("r", steps=[{"task": ""}])


# ───────────────────────────────────────────── 예시 값
def test_예시는_한_번만_들어가고_지우면_다시_안_들어온다(store):
    assert seed(store) > 0
    assert seed(store) == 0
    store.add_provider("내 AI", tasks="요약")
    store.clear_examples()
    assert [p["name"] for p in store.providers()] == ["내 AI"]
    store.toggle_provider(store.providers()[0]["id"])
    assert seed(store) == 0 and store.example_count() == 0


def test_예시_담당표는_기본_업무를_다_채운다(store):
    seed(store)
    assert all(store.pick(name) for name in TASK_NAMES)


# ───────────────────────────────────────────── 화면
def _console(program):
    from core.webui import load_console
    return load_console(program)


def test_콘솔_자리가_다_있다(program):
    con = _console(program)
    keys = [tab.key for tab in con.tabs]
    for key in ("command", "routines", "approvals", "queue", "runs", "providers", "links", "settings", "stages"):
        assert key in keys
    client_tabs = {tab.key for tab in con.tabs if not tab.admin_only}
    assert {"approvals", "queue", "runs"} <= client_tabs
    assert "providers" not in client_tabs    # 고객은 AI 설정을 건드리지 않는다


def test_화면_동작(program):
    handle = load_handler(program)
    go = lambda action, **form: handle(program, {}, action, form)  # noqa: E731
    assert go("provider_add", name="퍼플렉시티", tasks="웹사이트 조사",
              connect="x", env_key="PPLX_API_KEY").startswith("saved=")
    assert go("provider_add", name="나쁜", env_key="sk-live-123").startswith("error=")
    assert go("routine_add", name="아침 정리", cadence="매일", at="08:00",
              task1="웹사이트 조사", prompt1="소식", task2="글쓰기",
              deliver="승인함").startswith("saved=")
    assert go("routine_add", name="빈 것", task1="— 없음 —").startswith("error=")
    assert go("decide", item="1 — x", decision="승인", by="").startswith("error=")
    assert go("decide", item="1 — x", decision="승인", by="홍길동").startswith("saved=")
    assert go("published", item="1 — x").startswith("saved=")
    assert go("settings", monthly_budget_won="abc").startswith("error=")
    assert go("settings", monthly_budget_won="30000", ai_label="on") == "saved=1"
    assert go("command", text="값 확인", task="단순 정보 확인", provider="알아서 (담당표대로)").startswith("saved=")
    assert go("clear_examples").startswith("saved=")
    assert go("nope").startswith("error=")


def test_담당_없는_업무를_먼저_알린다(program):
    handle = load_handler(program)
    handle(program, {}, "clear_examples", {})
    con = _console(program)
    stat = next(s for s in con.stats if s.label == "등록된 AI")
    assert stat.tone == "bad" and "담당 없는 업무" in stat.hint


def test_판매_문구에_금지_표현이_없다():
    from shared.banned_phrases import check as find_banned
    for name in ("README.md", "docs/admin.md", "docs/client.md", "program.yaml"):
        assert not find_banned((PRODUCT / name).read_text(encoding="utf-8")), name


# ───────────────────────────────────────────── 단계표·명령줄
def test_단계표(capsys):
    assert [s.number for s in STAGES] == list(range(len(STAGES)))
    assert STAGES[1].state == DONE
    assert summary()["done"] >= 2
    cli = load_product_cli("routine-hub")
    assert cli.main(["stages"]) == 0
    assert "단계 완료" in capsys.readouterr().out


def test_예시_요약은_저장소를_건드리지_않는다(tmp_path, monkeypatch, capsys):
    target = tmp_path / "real.db"
    monkeypatch.setenv("ROUTINE_HUB_DB", str(target))
    cli = load_product_cli("routine-hub")
    assert cli.main(["status", "--demo"]) == 0
    out = capsys.readouterr().out
    assert "예시 값" in out and "나노바나나" in out
    assert not target.exists()
