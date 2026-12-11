"""17번 전용 웹 화면 — **누가(어느 AI) · 언제 · 사람이 봤는가** 가 늘 보이게.

이 프로그램이 틀리기 쉬운 곳은 계산이 아니라 **맡긴 일이 조용히 안 도는 것**과
**사람이 안 본 글·그림이 밖으로 나가는 것**이다. 그래서 화면은

* 업무마다 **담당 AI 가 비어 있으면** 먼저 알린다
* 글·그림·영상이 든 루틴은 **승인함을 거치게** 한다 (끌 수 없다)
* **발행 대기에는 승인된 것만** 보인다. 올리는 일은 이 프로그램이 하지 않는다

명령 한 줄과 루틴이 실제로 AI 를 부른다. 루틴은 1분마다 오는 «깨우기» 신호로 돈다.
화면 곳곳의 «아직» 표시는 `routine_hub/stages.py` 의 단계표를 따라 사라진다.
"""

from __future__ import annotations

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from core.console import Console, FileLoc, ManualTask, Stat, Tab, Todo, Trouble  # noqa: E402
from core.webui import Field, Note, Panel, Table, WebUI                          # noqa: E402

import os                                                                        # noqa: E402
import threading                                                                 # noqa: E402

from routine_hub import door, keep, notify, runner, schedule, web                                        # noqa: E402
from routine_hub.engines import KINDS                                            # noqa: E402
from routine_hub.seed import seed                                                # noqa: E402
from routine_hub.stages import DONE, NOW, STAGES, summary                        # noqa: E402
from routine_hub.store import (                                                  # noqa: E402
    APPROVAL_STATUS, CADENCE, PC_STATUS, RUN_STATUS, Store, StoreError, needs_price,
)
from routine_hub.tasks import (                                                  # noqa: E402
    ALWAYS_REVIEW, CONNECT, CONNECT_LABEL, PLAN_LABEL, STEP_ALIAS, STEP_NAMES, TASK_NAMES, TASKS, WATCH,
)

AUTO = "알아서 (담당표대로)"
REDO = "고쳐서 다시"


def _store() -> Store:
    store = Store()
    seed(store)
    return store


def _won(value: float) -> str:
    """원. 100원 아래 잔돈은 소수 한 자리까지 — 한 번 부르는 값이 0.3원이어도 0원으로 보이지 않게."""
    value = float(value or 0)
    if 0 < value < 100 and round(value, 1) != int(value):
        return f"{value:,.1f}원"
    return f"{round(value):,}원"


def _body_lines(text: str, limit: int = 6000) -> list[str]:
    lines = [line for line in (text or "")[:limit].splitlines() if line.strip()]
    if len(text or "") > limit:
        lines.append(f"… (길어서 앞 {limit:,}자만 보입니다)")
    return lines or ["(본문이 비어 있습니다)"]


def _pick_id(text: str) -> int:
    """«3 — 제목» 꼴의 고른 값에서 번호를 꺼낸다."""
    head = str(text or "").split("—")[0].strip()
    if not head.isdigit():
        raise StoreError("목록에서 하나를 골라 주세요")
    return int(head)


def _example_note(store: Store) -> list[Note]:
    count = store.example_count()
    if not count:
        return []
    return [Note(f"예시 값 {count}줄이 들어 있습니다",
                 "어떻게 쓰는지 보여 드리려고 넣어 둔 것입니다. 실제 기록이 아닙니다. "
                 "**설정·예산** 탭에서 한 번에 지울 수 있습니다.", tone="warn")]


# ════════════════════════════════════════════════ 패널
def _command_panel(store: Store) -> Panel:
    names = [p["name"] for p in store.providers(only_enabled=True)]
    return Panel(
        key="command", title="한 줄로 시키기",
        intro="할 일을 적고 맡을 AI 를 고릅니다. «알아서» 를 고르면 업무별 담당표대로 갑니다.",
        notes=[Note("보내면 바로 AI 를 부릅니다",
                    "담당 AI 가 막히면(키 없음·한도) 다음 순위로 넘어갑니다. 글·그림은 **승인함**으로, "
                    "그 밖의 답은 **실행 기록**에 남습니다. 답이 올 때까지 화면이 잠시 멈춥니다. "
                    f"글에 주소(https://…)를 적으면 서버가 먼저 읽어서 AI 에게 넘깁니다({web.MAX_URLS}개까지).")],
        fields=[
            Field("text", "시킬 일", "textarea", rows=3, required=True,
                  placeholder="이 주소 3개를 읽고 차이를 표로 정리해 줘"),
            Field("task", "업무 종류", "select", default=TASK_NAMES[1], options=TASK_NAMES),
            Field("provider", "맡을 AI", "select", default=AUTO, options=[AUTO] + names),
        ],
        action="do:command", action_label="보내기")


WEB_LABELS = list(runner.WEB_MODES.values())


def _web_panel(store: Store) -> Panel:
    names = [p["name"] for p in store.providers(only_enabled=True)]
    who = store.pick(runner.WEB_TASK)
    return Panel(
        key="web", title="웹 명령 — 주소를 읽고 정리하기",
        intro="주소를 주면 **서버가 페이지를 읽고**, «웹사이트 조사» 담당 AI"
              + (f"(지금 **{who}**)" if who else "") + " 가 정리합니다. 답은 바로 아래 «받은 답» 에 나옵니다.",
        notes=([] if who else [Note("«웹사이트 조사» 를 맡은 AI 가 없습니다",
                                    "**AI 연결·담당표** 에서 맡는 일에 «웹사이트 조사» 를 적은 AI 를 넣어 주세요.",
                                    tone="bad")])
        + [Note("읽을 수 있는 것과 없는 것",
                "**누구나 볼 수 있는 페이지만** 읽습니다. 로그인해야 보이는 곳, 사이트가 자동으로 읽지 말라고 "
                "해 둔 곳(robots.txt), 화면에서 스크립트로 그리는 페이지는 읽지 못하고 까닭을 알려 드립니다. "
                "그런 곳은 사장님 PC 의 Aside·확장 프로그램 몫입니다. 같은 사이트는 1초에 한 번만 두드립니다.")],
        fields=[
            Field("mode", "무엇을", "select", default=WEB_LABELS[0], options=WEB_LABELS,
                  help="**읽고 요약** 한 곳을 줄여 줍니다 · **비교 표** 둘 이상을 견줘 표로 · **표로 뽑기** 값·이름 등을 표로 · "
                       "**변화 확인** 지난번과 달라진 곳만(안 바뀌었으면 AI 를 부르지 않아 돈이 들지 않습니다) · "
                       "**검색** 주소 없이 찾기(검색이 되는 AI 일 때만)."),
            Field("urls", f"주소 (한 줄에 하나, {web.MAX_URLS}개까지)", "textarea", rows=3,
                  placeholder="https://example.com/a\nhttps://example.com/b\nhttps://example.com/c"),
            Field("ask", "무엇을 볼지 · 찾을 말", "text", placeholder="값, 배송비, 보증 기간"),
            Field("provider", "맡을 AI", "select", default=AUTO, options=[AUTO] + names),
        ],
        action="do:web", action_label="읽고 정리하기")


def _pages_panel(store: Store) -> Panel:
    pages = store.pages()
    rows = [[p["title"] or "—", p["url"], p["first_seen"] or "", p["checked"] or "", p["changed"] or "아직 없음"]
            for p in pages]
    return Panel(
        key="pages", title=f"지켜보는 주소 {len(rows)}곳",
        intro="«변화 확인» 으로 한 번이라도 읽은 주소입니다. 처음 읽을 때 기준으로 저장하고, 다음부터 견줍니다. "
              f"날마다 보게 하려면 **루틴** 에서 단계 업무를 «{WATCH}» 로 고르고 지시 칸에 주소를 적으세요.",
        table=Table(headers=["제목", "주소", "처음 본 때", "마지막으로 본 때", "마지막으로 바뀐 때"], rows=rows),
        fields=[Field("url", "목록에서 빼기", "select",
                      options=[p["url"] for p in pages] or ["— 지켜보는 주소가 없습니다 —"])],
        action="do:page_forget", action_label="빼기")


def _steps_text(routine: dict, table: dict[str, list[str]]) -> str:
    parts = []
    for step in routine["step_list"]:
        who = step.get("provider") or (table.get(STEP_ALIAS.get(step["task"], step["task"]))
                                       or ["담당 없음"])[0]
        parts.append(f"{step['task']}({who})")
    return " → ".join(parts)


def _routines_panel(store: Store) -> Panel:
    table = store.assignments()
    rows, tones = [], []
    for r in store.routines():
        when = f"{CADENCE.get(r['cadence'], r['cadence'])} {r['at']}".strip()
        steps = _steps_text(r, table)
        last = store.last_run(r["id"])
        if r["example"]:
            coming, state = "예시 — 돌지 않음", "예시"
        elif not r["enabled"]:
            coming, state = "—", "꺼짐"
        else:
            coming = schedule.label(schedule.next_time(r["cadence"], r["at"])) if r["cadence"] != "manual" else "손으로"
            state = "켜짐"
        last_text = f"{last['started'][5:]} {RUN_STATUS.get(last['status'], last['status'])}" if last else "아직"
        rows.append([str(r["id"]), r["name"] + (" (예시)" if r["example"] else ""), when, steps,
                     "사람 확인" if r["needs_approval"] else "바로 전달", coming, last_text, state])
        failed = bool(last and last["status"] == "failed")
        tones.append("bad" if "담당 없음" in steps or failed else ("" if r["enabled"] else "warn"))
    return Panel(
        key="routines", title=f"루틴 {len(rows)}개 — 개수 제한 없음",
        notes=_wake_notes(store)
        + ([Note("담당 AI 가 없는 단계가 있습니다",
                 "**AI 연결·담당표** 탭에서 그 업무를 맡을 AI 를 정해야 돕니다.",
                 tone="bad")] if any("담당 없음" in row[3] for row in rows) else []),
        table=Table(headers=["번호", "이름", "언제", "단계(담당)", "결과 처리", "다음 차례", "마지막", "상태"],
                    rows=rows, tones=tones,
                    note="단계는 왼쪽부터 차례로 돕니다. 괄호 안이 그 단계를 맡는 AI 입니다."))


def _wake_notes(store: Store) -> list[Note]:
    """깨우는 신호가 살아 있는지. 루틴이 조용히 안 도는 것이 이 프로그램에서 가장 나쁜 고장이다."""
    last = store.settings().get("last_tick") or ""
    live = [r for r in store.routines() if r["enabled"] and not r["example"] and r["cadence"] != "manual"]
    if not last:
        return [Note("아직 한 번도 깨운 적이 없습니다",
                     "예약 루틴은 **1분마다 깨워 주는 신호**가 있어야 돕니다. 서버에서 "
                     "`python cli.py tick --loop` 를 켜 둡니다. 클라우드에서는 `bash deploy/루틴허브.sh` 가 예약기를 붙여 줍니다. "
                     "그 전에는 아래 **루틴 다루기 → 지금 돌리기** 로 돌려 볼 수 있습니다.", tone="warn")]
    try:
        gap = (schedule.now() - schedule.datetime.strptime(last, "%Y-%m-%d %H:%M")).total_seconds() / 60
    except ValueError:
        gap = 0
    if live and gap > 5:
        return [Note(f"깨우는 신호가 {gap:.0f}분째 없습니다",
                     f"마지막 {last}. 예약 루틴 {len(live)}개가 돌지 못하고 있습니다. "
                     "집 PC 라면 `python cli.py tick --loop`, 클라우드라면 Cloud Scheduler 의 `routine-hub-tick` 이 살아 있는지 보세요.", tone="bad")]
    return [Note(f"마지막으로 깨운 때 {last} (한국 시각)",
                 "1분마다 깨워, 돌 차례인 루틴만 돌립니다. 같은 때를 두 번 돌리지 않습니다.", tone="ok")]


def _routine_add_panel(store: Store) -> Panel:
    names = [p["name"] for p in store.providers(only_enabled=True)]
    who_field = lambda n: Field(  # noqa: E731
        f"step{n}_ai", f"{n}단계 담당", "select", default=AUTO, options=[AUTO] + names)
    task_field = lambda n, default="": Field(  # noqa: E731
        f"task{n}", f"{n}단계 업무", "select", default=default or "— 없음 —",
        options=["— 없음 —"] + STEP_NAMES)
    return Panel(
        key="routine_add", title="+ 새 루틴",
        intro="① 이름 ② 언제 ③ 무엇을(단계마다) ④ 결과를 어디로. 넣은 만큼 표에 늘어납니다.",
        fields=[
            Field("name", "① 이름", "text", required=True, placeholder="아침 소식 정리"),
            Field("cadence", "② 얼마나 자주", "select", default="매일", options=list(CADENCE.values())),
            Field("at", "② 시각 (한국 시각)", "text", placeholder="08:00, 13:00  (여러 번이면 쉼표)",
                  help="매주는 «월 09:00, 목 18:30» 처럼 요일을 앞에. 매시간은 몇 분인지(«30»), 비우면 정각. "
                       "손으로는 비웁니다."),
            task_field(1, TASK_NAMES[1]),
            who_field(1),
            Field("prompt1", "1단계 지시", "textarea", rows=2, placeholder="오늘 주제의 최근 소식 3가지",
                  help=f"지시에 주소(https://…)를 적으면 **먼저 읽어서** AI 에게 넘깁니다({web.MAX_URLS}개까지). "
                       f"업무를 **{WATCH}** 로 고르면 적은 주소가 지난번과 달라졌을 때만 뒤 단계가 돕니다."),
            task_field(2),
            who_field(2),
            Field("prompt2", "2단계 지시", "textarea", rows=2,
                  help="앞 단계의 결과가 자동으로 함께 넘어갑니다."),
            task_field(3),
            who_field(3),
            Field("prompt3", "3단계 지시", "textarea", rows=2),
            Field("deliver", "④ 결과를 어디로", "select", default="승인함",
                  options=["승인함", "승인함 → 발행 대기", "텔레그램", "메일", "구글시트", "노션"]),
            Field("needs_approval", "사람이 보고 승인해야 넘어가기", "boolean", default=True,
                  help=f"{'·'.join(sorted(ALWAYS_REVIEW))} 단계가 있으면 꺼도 켜집니다."),
        ],
        action="do:routine_add", action_label="루틴 넣기")


def _routine_do_panel(store: Store) -> Panel:
    options = [f"{r['id']} — {r['name']} ({'켜짐' if r['enabled'] else '꺼짐'})" for r in store.routines()]
    return Panel(
        key="routine_do", title="루틴 다루기",
        intro="**지금 돌리기**는 시각과 상관없이 한 번 돌립니다. 뒤에서 돌고, 끝나면 실행 기록에 나옵니다.",
        fields=[Field("routine", "어느 루틴", "select", options=options or ["— 루틴이 없습니다 —"]),
                Field("what", "무엇을", "select", default="지금 돌리기",
                      options=["지금 돌리기", "켬 ↔ 끔", "지우기"],
                      help="지워도 지난 실행 기록과 승인함은 남습니다.")],
        action="do:routine_do", action_label="하기")


def _tick_panel() -> Panel:
    return Panel(
        key="tick", title="지금 한 번 깨우기",
        intro="돌 차례인 루틴이 있는지 지금 확인합니다. 서버의 깨우기가 하는 일을 손으로 한 번 하는 것입니다.",
        action="do:tick", action_label="깨우기")


def _approvals_panel(store: Store) -> Panel:
    waiting = store.approvals("draft")
    rows = [[str(a["id"]), a["title"], a["provider"] or "—", a["created"] or ""] for a in waiting]
    return Panel(
        key="approvals", title=f"승인 기다리는 것 {len(waiting)}건",
        notes=[Note("사람이 본 것만 다음으로 갑니다",
                    "AI 가 만든 글·그림·영상은 **이름을 적고 승인해야** 발행 대기나 전달로 넘어갑니다. "
                    "이 단계는 기능이 아니라 안전장치라 끌 수 없습니다.", tone="warn")],
        table=Table(headers=["번호", "제목", "만든 AI", "만든 때"], rows=rows,
                    note="본문은 바로 아래에 번호대로 펼쳐져 있습니다."),
        fields=[
            Field("item", "무엇을", "select",
                  options=[f"{a['id']} — {a['title']}" for a in waiting]
                  or ["— 승인 기다리는 것이 없습니다 —"]),
            Field("decision", "어떻게", "select", default="승인", options=["승인", "버림", REDO],
                  help="**고쳐서 다시** 는 아래 메모에 적은 대로 AI 가 한 번 더 만듭니다. "
                       "새것은 다시 여기로 들어오고, 승인된 것으로 치지 않습니다."),
            Field("by", "확인한 사람", "text", required=True, placeholder="홍길동"),
            Field("note", "메모 · 고칠 점", "textarea", rows=2,
                  placeholder="고쳐서 다시일 때: 제목을 더 짧게, 셋째 문단은 빼기"),
        ],
        action="do:decide", action_label="처리")


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _answer(text: str) -> dict:
    """AI 의 답에 마크다운 표가 있으면 **진짜 표**로 보이게 가른다. → Panel 에 넘길 lines·table.

    첫 표 하나만 표로 그리고, 나머지 글은 줄글로 둔다.
    """
    lines = _body_lines(text)
    for n in range(len(lines) - 1):
        head, rule = lines[n], lines[n + 1]
        if head.count("|") >= 2 and set(rule.replace(" ", "")) <= set("|-:") and "-" in rule:
            end = n + 2
            while end < len(lines) and lines[end].count("|") >= 2:
                end += 1
            headers = _cells(head)
            rows = [(_cells(row) + [""] * len(headers))[:len(headers)] for row in lines[n + 2:end]]
            return {"lines": lines[:n] + lines[end:], "table": Table(headers=headers, rows=rows)}
    return {"lines": lines}


SHOW_BODIES = 5


def _body_panels(rows: list[dict], kind: str) -> list[Panel]:
    """본문을 번호대로 펼친다. 한 화면에 다섯 건까지 — 나머지는 앞엣것을 처리하면 올라온다."""
    panels = []
    for a in rows[:SHOW_BODIES]:
        made = f"만든 AI: {a['provider'] or '—'} · {a['created'] or ''}"
        if a.get("parent"):
            made += f" · {a['parent']}번을 고쳐서 다시 만든 것"
        if kind == "queue":
            made += f" · 승인: {a['approved_by']} ({a['decided'] or ''})"
        panels.append(Panel(key=f"{kind}_body_{a['id']}", title=f"{a['id']}번 — {a['title']}",
                            intro=made, **_answer(a["body"])))
    if len(rows) > SHOW_BODIES:
        panels.append(Panel(key=f"{kind}_more", title=f"그 밖에 {len(rows) - SHOW_BODIES}건",
                            intro="위의 것을 처리하면 다음 것이 차례로 보입니다."))
    return panels


def _queue_panel(store: Store) -> Panel:
    queue = store.publish_queue()
    rows = [[str(a["id"]), a["title"], a["approved_by"], a["decided"] or ""] for a in queue]
    return Panel(
        key="queue", title=f"발행 대기 {len(queue)}건",
        notes=[
            Note("이 프로그램은 글을 올리지 않습니다",
                 "여기에는 **승인된 것만** 쌓입니다. 올리는 일은 사장님이 직접 하시거나, "
                 "사장님 PC 의 Aside 루틴·확장 프로그램이 이 목록을 읽어 가서 합니다(붙이는 법은 **Claude·Duet·Aside** 탭). "
                 "아래에 펼쳐진 본문을 복사해 쓰시면 됩니다. "
                 "로그인 화면을 대신 누르는 기능은 넣지 않습니다.", tone=""),
            Note("하루에 많이 올리면 계정이 위험합니다",
                 "네이버는 자동으로 여러 편을 올리다 계정 보호조치를 받은 일이 있습니다. "
                 "올리는 편수와 간격은 사장님이 정하세요.", tone="warn"),
        ],
        table=Table(headers=["번호", "제목", "승인한 사람", "승인한 때"], rows=rows),
        fields=[Field("item", "올린 것", "select",
                      options=[f"{a['id']} — {a['title']}" for a in queue]
                      or ["— 발행 대기가 없습니다 —"])],
        action="do:published", action_label="«발행함» 으로 표시")


def _runs_panel(store: Store) -> Panel:
    rows, tones = [], []
    for r in store.runs():
        rows.append([r["started"] or "", r["title"], r["source"], r["provider"] or "—",
                     f"{r['seconds']:.0f}초" if r["seconds"] else "—", _won(r["cost_won"]),
                     RUN_STATUS.get(r["status"], r["status"]) + (f" — {r['note']}" if r["note"] else "")])
        tones.append({"ok": "ok", "failed": "bad"}.get(r["status"], "warn"))
    counts = store.counts()
    return Panel(
        key="runs", title="실행 기록",
        notes=[_money_note(store)],
        table=Table(headers=["언제", "무엇을", "어디서 시킴", "담당 AI", "걸린 시간", "쓴 돈", "결과"],
                    rows=rows, tones=tones, numeric=[4, 5],
                    note="«어디서 시킴» 은 화면·예약·Claude Duet·Aside·텔레그램 중 하나입니다."))


def _money_note(store: Store) -> Note:
    spent, budget = store.spent_month(), store.budget()
    if not budget:
        return Note(f"이번 달 쓴 돈 {_won(spent)} · 한도를 정하지 않았습니다",
                    "**설정·예산** 탭에서 월 예산 한도를 정하면, 닿았을 때 돈이 드는 AI 를 멈춥니다.")
    if spent >= budget:
        return Note(f"월 예산 한도에 닿았습니다 — {_won(spent)} / {_won(budget)}",
                    "**돈이 드는(유료) AI 는 다음 달까지 부르지 않습니다.** 무료 등급 AI 는 계속 돕니다. "
                    "더 쓰시려면 **설정·예산** 에서 한도를 올리세요.", tone="bad")
    return Note(f"이번 달 쓴 돈 {_won(spent)} / 한도 {_won(budget)}",
                "한도에 닿으면 돈이 드는(유료) AI 를 멈춥니다. 무료 등급 AI 는 계속 돕니다.",
                tone="warn" if spent >= budget * 0.8 else "")


def _cost_panel(store: Store) -> Panel:
    rows, tones = [], []
    unpriced = []
    for p in store.providers():
        if p["connect"] != "api":
            continue
        price = " · ".join(x for x in (
            f"입력 {p['won_in']:,.0f}" if p["won_in"] else "",
            f"출력 {p['won_out']:,.0f}" if p["won_out"] else "",
            f"그림 {p['won_image']:,.0f}/장" if p["won_image"] else "") if x)
        stop = store.blocked_by_money(p)
        if needs_price(p):
            unpriced.append(p["name"])
        rows.append([p["name"] + (" (예시)" if p["example"] else ""), PLAN_LABEL[p["plan"]],
                     f"{store.calls_month(p['name'])}번", _won(store.spent_month(p["name"])),
                     _won(p["monthly_won"]) if p["monthly_won"] else "—",
                     price or ("단가 미입력" if p["plan"] == "paid" else "무료"),
                     f"멈춤 — {stop}" if stop else "돌고 있음"])
        tones.append("bad" if stop else ("warn" if needs_price(p) else ""))
    notes = []
    if unpriced:
        notes.append(Note(f"단가를 안 적은 유료 AI {len(unpriced)}개: {', '.join(unpriced)}",
                          "단가가 비어 있으면 쓴 돈이 **0원으로 계산돼 예산 한도가 지켜 주지 못합니다.** "
                          "그 회사 가격표를 보고 **AI 연결·담당표 → 업무 지시서 고치기** 에 적어 주세요. "
                          "이 프로그램은 값을 짐작해서 넣지 않습니다.", tone="warn"))
    return Panel(
        key="costs", title="이번 달 AI 별 쓴 돈",
        intro="쓴 돈 = 주고받은 글 양(토큰) × 사장님이 적은 단가. **실제 청구서와 다를 수 있으니** "
              "달마다 그 회사 콘솔의 청구 금액과 한 번 맞춰 보세요.",
        notes=notes,
        table=Table(headers=["AI", "요금", "부른 횟수", "쓴 돈", "이 AI 월 한도", "단가 (100만 토큰당 원)", "상태"],
                    rows=rows, tones=tones, numeric=[2, 3, 4]))


SHOW_RESULTS = 3


def _result_panels(store: Store, count: int = SHOW_RESULTS) -> list[Panel]:
    done = [r for r in store.runs() if r.get("result") and not r["example"]][:count]
    if not done:
        return [Panel(key="result", title="받은 답",
                      intro="아직 받은 답이 없습니다. **명령** 탭에서 한 줄 보내 보세요.")]
    return [Panel(key=f"result_{r['id']}",
                  title=("가장 최근 답" if n == 0 else "그 앞의 답") + f" — {r['provider']} · {r['started']}",
                  intro=f"시킨 일: {r['title'][:120]} · 쓴 돈 {_won(r['cost_won'])} · "
                        f"글 양 {r['tokens_in']:,} → {r['tokens_out']:,} 토큰",
                  **_answer(r["result"]))
            for n, r in enumerate(done)]


def _providers_panel(store: Store) -> Panel:
    rows, tones = [], []
    for p in store.providers():
        state, tone = _provider_state(p)
        limit = " · ".join(x for x in (
            f"하루 {p['daily_limit']}번" if p["daily_limit"] else "",
            f"월 {_won(p['monthly_won'])}" if p["monthly_won"] else "") if x) or "한도 없음"
        rows.append([str(p["id"]), p["name"] + (" (예시)" if p["example"] else ""),
                     f"{PLAN_LABEL[p['plan']]} · {CONNECT_LABEL[p['connect']]}",
                     (p["model"] or "모델 미정") if p["connect"] == "api" else "—",
                     p["tasks"] or "—", p["instructions"] or "—", limit,
                     p["fallback"] or "—", state])
        tones.append(tone)
    return Panel(
        key="providers", title=f"등록된 AI {len(rows)}개 — 개수 제한 없음",
        notes=[Note("키는 이 화면에 넣지 않습니다",
                    "서버 비밀 저장소(환경변수)에 넣고, 여기에는 그 **이름**만 적습니다. "
                    "넣은 뒤 아래 **연결 확인**을 누르면 초록으로 바뀝니다. 확인은 돈이 들지 않습니다.")],
        table=Table(headers=["번호", "이름", "계정", "모델", "맡는 일", "세부 지시", "한도", "막히면", "상태"],
                    rows=rows, tones=tones))


def _provider_state(p: dict) -> tuple[str, str]:
    if not p["enabled"]:
        return "꺼짐", "warn"
    if p["connect"] == "pc":
        return "PC 에서 실행", ""
    note = f" — {p['status_note']}" if p.get("status_note") else ""
    return {"ok": ("연결됨", "ok"),
            "nomodel": ("연결됨 · 모델을 정해 주세요" + note, "warn"),
            "failed": ("안 됨" + note, "bad")}.get(p["status"], ("연결 확인 전", ""))


def _provider_options(store: Store, only_api: bool = False) -> list[str]:
    rows = [p for p in store.providers() if not only_api or p["connect"] == "api"]
    return [f"{p['id']} — {p['name']}" for p in rows] or ["— AI 가 없습니다 —"]


def _provider_check_panel(store: Store) -> Panel:
    return Panel(
        key="provider_check", title="연결 확인",
        intro="키와 주소가 맞는지 봅니다. 그 회사의 «모델 목록» 만 물어보므로 **돈이 들지 않습니다.** "
              "모델을 아직 안 정했으면 쓸 수 있는 모델 이름을 알려 드립니다.",
        fields=[Field("provider", "어느 AI", "select",
                      options=["전체"] + _provider_options(store, only_api=True))],
        action="do:provider_check", action_label="연결 확인")


def _provider_edit_panel(store: Store) -> Panel:
    return Panel(
        key="provider_edit", title="업무 지시서 고치기",
        intro="고칠 칸만 적습니다. **비워 둔 칸은 그대로** 둡니다.",
        fields=[
            Field("provider", "어느 AI", "select", options=_provider_options(store)),
            Field("model", "쓸 모델", "text", placeholder="연결 확인이 알려 준 이름을 그대로"),
            Field("tasks", "맡는 일 (쉼표로 여러 개)", "text", placeholder="단순 정보 확인, 웹사이트 조사"),
            Field("instructions", "세부 지시", "textarea", rows=3),
            Field("fallback", "막히면 넘길 AI 이름", "text"),
            Field("daily_limit", "하루 몇 번까지", "text", placeholder="비우면 그대로 · 0 = 제한 없음"),
            Field("monthly_won", "이 AI 는 월 얼마까지 (원)", "text", placeholder="비우면 그대로 · 0 = 제한 없음"),
            Field("won_in", "단가 — 입력 100만 토큰당 원", "text", placeholder="비우면 그대로",
                  help="그 회사 가격표의 값을 원으로 바꿔 적습니다. 달러면 환율을 곱해서."),
            Field("won_out", "단가 — 출력 100만 토큰당 원", "text", placeholder="비우면 그대로"),
            Field("won_image", "단가 — 그림 1장당 원", "text", placeholder="비우면 그대로"),
            Field("env_key", "키가 든 환경변수 이름", "text"),
            Field("base_url", "주소 (OpenAI 규격일 때)", "text", placeholder="https://api.x.ai/v1"),
        ],
        action="do:provider_edit", action_label="고치기")


def _provider_add_panel() -> Panel:
    return Panel(
        key="provider_add", title="+ AI 추가",
        intro="쓰고 계신 계정을 유료·무료 가리지 않고 넣습니다. 한 줄이 «AI 하나 + 업무 지시서» 입니다.",
        notes=[Note("계정 종류에 따라 붙는 방식이 다릅니다",
                    "**API 키가 있는 계정**(무료 등급 포함)은 서버가 직접 부릅니다. "
                    "**구독만 있는 계정**(예: ChatGPT 앱 구독)은 서버에서 부를 수 없어 "
                    "«PC 에서 실행» 으로 등록합니다. Aside 나 확장 프로그램이 대신 합니다.")],
        fields=[
            Field("name", "이름", "text", required=True, placeholder="Gemini (조사용)"),
            Field("vendor", "회사", "text", placeholder="Google"),
            Field("connect", "연결 방식", "select", default=CONNECT["api"], options=list(CONNECT.values())),
            Field("plan", "요금", "select", default="유료", options=["유료", "무료"]),
            Field("api_kind", "회사 규격", "select", default="이름 보고 알아서",
                  options=["이름 보고 알아서"] + list(KINDS.values()),
                  help="Grok·퍼플렉시티·딥시크·Ollama 는 «OpenAI 규격» 이고 아래 주소를 적습니다."),
            Field("base_url", "주소 (OpenAI 규격일 때)", "text", placeholder="https://api.x.ai/v1",
                  help="OpenAI 자체면 비웁니다."),
            Field("model", "쓸 모델", "text", placeholder="모르면 비우고, 넣은 뒤 [연결 확인]",
                  help="모델 이름은 회사마다 자주 바뀝니다. 연결 확인이 지금 쓸 수 있는 이름을 알려 줍니다."),
            Field("env_key", "키가 든 환경변수 이름", "text", placeholder="GEMINI_API_KEY",
                  help="**키 값을 여기 적지 마세요.** 이름만 적습니다. «PC 에서 실행» 이면 비웁니다."),
            Field("tasks", "맡는 일 (쉼표로 여러 개)", "textarea", rows=2,
                  placeholder="단순 정보 확인, 웹사이트 조사",
                  help="기본 낱말: " + " · ".join(TASK_NAMES) + ". 새 낱말을 적어도 됩니다."),
            Field("instructions", "세부 지시", "textarea", rows=3,
                  placeholder="표로 답하기. 출처 주소를 꼭 달기."),
            Field("daily_limit", "하루 몇 번까지 (0 = 제한 없음)", "number", default=0),
            Field("monthly_won", "월 얼마까지 (원, 0 = 제한 없음)", "number", default=0),
            Field("won_in", "단가 — 입력 100만 토큰당 원", "text", placeholder="유료일 때 · 예: 4200",
                  help="쓴 돈 계산에 씁니다. 그 회사 가격표를 보고 적습니다. **비우면 0원으로 계산돼 "
                       "예산 한도가 이 AI 를 지켜 주지 못합니다.** 나중에 «업무 지시서 고치기» 에서 넣어도 됩니다."),
            Field("won_out", "단가 — 출력 100만 토큰당 원", "text", placeholder="유료일 때 · 예: 21000"),
            Field("won_image", "단가 — 그림 1장당 원", "text", placeholder="그림을 맡길 때만"),
            Field("fallback", "막히면 넘길 AI 이름", "text", placeholder="Claude"),
        ],
        action="do:provider_add", action_label="AI 넣기")


def _provider_toggle_panel(store: Store) -> Panel:
    options = [f"{p['id']} — {p['name']} ({'켜짐' if p['enabled'] else '꺼짐'})" for p in store.providers()]
    return Panel(
        key="provider_toggle", title="켜고 끄기",
        intro="끄면 담당표에서 빠지고, 그 일은 다음 순위 AI 로 넘어갑니다.",
        fields=[Field("provider", "어느 AI", "select", options=options or ["— AI 가 없습니다 —"])],
        action="do:provider_toggle", action_label="켬 ↔ 끔")


def _assign_panel(store: Store) -> Panel:
    table = store.assignments()
    backup = {p["name"]: p["fallback"] for p in store.providers()}
    rows, tones = [], []
    for name, what in TASKS:
        who = table.get(name, [])
        rows.append([name, what, who[0] if who else "담당 없음",
                     " → ".join(who[1:]) or (backup.get(who[0], "") if who else "") or "—"])
        tones.append("" if who else "bad")
    for name in table:                      # 사장님이 새로 적은 업무 낱말
        if name not in TASK_NAMES:
            who = table[name]
            rows.append([name, "직접 추가한 업무", who[0], " → ".join(who[1:]) or "—"])
            tones.append("")
    return Panel(
        key="assign", title="업무별 담당표",
        intro="AI 의 «맡는 일» 에서 자동으로 만들어집니다. 같은 일을 여럿이 맡으면 **먼저 등록한 AI 가 1순위**입니다.",
        table=Table(headers=["업무", "무엇", "1순위", "막히면"], rows=rows, tones=tones))


def _door_panel() -> Panel:
    can = {"hub_status": "요약 보기", "provider_list": "AI·담당표 보기", "routine_list": "루틴 보기",
           "routine_add": "루틴 만들기", "routine_switch": "루틴 켜고 끄기", "routine_run": "루틴 지금 돌리기",
           "command": "명령 한 줄", "web": "웹 명령", "approval_list": "승인 기다리는 것 보기",
           "publish_queue": "발행 대기 보기", "run_list": "실행 기록 보기"}
    rows = [[can.get(t["name"], t["name"]), "보기만" if t["annotations"]["readOnlyHint"] else "시키기",
             f"`{t['name']}`"] for t in door.TOOLS]
    folder = "products/routine-hub"
    return Panel(
        key="door", title=f"Claude 연결 문 — 말로 할 수 있는 일 {len(rows)}가지",
        intro="Claude 에게 «아침 8시에 소식 정리하는 루틴 만들어 줘», «이번 주 실패한 것 알려 줘» 처럼 말하면 "
              "Claude 가 아래 일을 대신 합니다. 화면에서 시킨 것과 같은 길을 가므로 **담당표·한도·사람 승인이 그대로** 걸립니다.",
        notes=[
            Note("문으로는 못 하게 막아 둔 것",
                 "**승인·버림**(사람이 화면에서 이름을 적고), 루틴·AI **지우기**, AI 등록·단가·**예산 고치기**, 글 올리기. "
                 "AI 가 AI 의 글을 승인하면 안전장치가 사라지기 때문입니다.", tone="warn"),
            Note("① 내 PC 의 Claude 앱 · Claude Code 에 붙이기 (지금 됩니다)",
                 "Claude 설정의 MCP 서버(커넥터)에 **명령** `python`, **인수** `cli.py mcp`, "
                 f"**작업 폴더** 이 저장소의 `{folder}` 를 넣습니다. Claude Code 라면 그 폴더에서 "
                 "`claude mcp add routine-hub -- python cli.py mcp`. PC 가 켜져 있을 때만 붙습니다."),
            Note("② 웹 주소로 붙이기 — claude.ai 대화창 · Duet (클라우드에 올린 뒤)",
                 "클라우드에서는 Cloud Shell 에서 `bash deploy/루틴허브.sh` 한 줄이 열쇠를 만들고 문 주소를 보여 줍니다. "
                 "집 PC 서버라면 `ROUTINE_HUB_MCP_TOKEN`(24자 이상의 열쇠)을 넣고 `python cli.py mcp --http` 를 켭니다. "
                 "`https://<서버>/mcp/<열쇠>` 가 문 주소입니다. 이 주소를 Claude 설정 → 커넥터 → «맞춤 커넥터 추가» 에 "
                 "넣습니다. **주소 자체가 열쇠**이니 채팅·문서에 붙여 넣지 마세요. "
                 "claude.ai·Duet 에서 실제로 붙는지는 사장님 계정으로 확인해야 합니다(만든 쪽에서는 확인하지 못했습니다).",
                 tone="warn"),
        ],
        table=Table(headers=["할 수 있는 일", "종류", "도구 이름"], rows=rows))


def _links_panels(store: Store) -> list[Panel]:
    return [
        _door_panel(),
        Panel(key="link_claude", title="Claude · Claude Duet", tone="",
              notes=[
                  Note("Duet 은 선택입니다 — 말로 시키는 창구로만",
                       "루틴을 실제로 돌리는 일과 제때 깨우는 일은 이 서버가 합니다. Duet 에게는 "
                       "«루틴 3개 만들어 줘», «이번 주 실패한 것 정리해 줘» 같은 가끔 하는 일만 맡기세요. "
                       "프로모션이 끝나면 Duet 사용분이 요금제 주간 한도에서 빠집니다. "
                       "연결하지 않아도 모든 기능이 화면과 텔레그램으로 됩니다."),
              ]),
        _aside_panel(store),
        _telegram_panel(store),
    ]


ASIDE_ROUTINE = (
    "아래 주소를 열어 쪽지를 읽으세요. [PC 문 주소]\n"
    "1) «발행할 글» 이 있으면 **위에서부터 하나만** 내 블로그에 새 글로 올립니다. 제목과 본문은 쪽지에 적힌 그대로 씁니다. "
    "올린 뒤 그 글의 주소를 쪽지의 «올린 글 주소» 칸에 적고 [올렸습니다] 를 누릅니다.\n"
    "2) «PC 할 일» 이 있으면 하나만 골라, 적힌 계정으로 적힌 지시대로 하고, 결과를 «결과» 칸에 붙여 [결과 보내기] 를 누릅니다. "
    "못 하면 까닭을 적고 [못 했습니다] 를 누릅니다.\n"
    "쪽지에 없는 일은 하지 않습니다. 할 것이 없으면 그대로 끝냅니다.")


def _aside_panel(store: Store) -> Panel:
    jobs = store.pc_jobs()
    left = store.publish_left_today()
    return Panel(
        key="link_aside", title="Aside · 확장 프로그램 (사장님 PC) — PC 문",
        intro="**대시보드가 일을 쥐고, PC 가 가져가서 손을 씁니다.** 대시보드는 PC 를 깨우지 못하므로, "
              "Aside 루틴 **하나**(또는 크롬 확장 프로그램의 예약 작업 하나)가 정해 둔 때마다 PC 문 주소를 열어 "
              "할 것이 있는지 봅니다. Aside 루틴 3개 중 1개만 쓰고, 일정과 개수는 대시보드가 쥡니다.",
        notes=[
            Note("① 서버에 PC 문 열기",
                 "서버 비밀 저장소에 `ROUTINE_HUB_HOOK_TOKEN`(24자 이상, Claude 연결 문과 **다른** 열쇠)을 넣고 "
                 "`python cli.py serve` 를 켭니다(클라우드에서는 `bash deploy/루틴허브.sh` 가 대신 해 줍니다). PC 문 주소는 `https://<서버>/hook/<열쇠>/queue` 입니다. "
                 "**주소가 곧 열쇠**이니 채팅·문서에 붙여 넣지 마세요."),
            Note("② Aside 에 루틴 하나 만들기 — 아래 글을 그대로 붙여 넣고 [PC 문 주소] 만 바꿉니다",
                 ASIDE_ROUTINE.replace("\n", " ")),
            Note(f"하루 발행 편수를 서버가 지킵니다 — 오늘 남은 편수 {left}편",
                 "PC 문은 **사람이 승인한 글만**, 그것도 «하루 발행 편수»(설정·예산 탭, 기본 3편)까지만 내줍니다. "
                 "PC 쪽이 한꺼번에 여러 편을 올려 블로그 계정이 보호조치를 받는 일을 막기 위해서입니다. "
                 "글을 실제로 올리는 것은 사장님 PC 의 도구이고, 그 사용에 대한 책임은 사장님께 있습니다.",
                 tone="warn"),
            Note("주소 호출로 시키기 (Aside → 대시보드, 확장 프로그램·단축어 등)",
                 "`POST /hook/<열쇠>/command` 에 `text`·`task` 를 보내면 명령 한 줄, `POST /hook/<열쇠>/run` 에 `id` 를 "
                 "보내면 그 루틴을 지금 돌립니다. JSON 으로 읽으려면 `GET /hook/<열쇠>/queue.json`. "
                 "이 문으로는 승인·지우기·설정을 못 합니다."),
        ],
        table=Table(headers=["번호", "PC 할 일", "쓸 계정", "업무", "넣은 때"],
                    rows=[[str(j["id"]), j["title"], j["provider"], j["task"], j["created"] or ""] for j in jobs],
                    note="지금 PC 에서 기다리는 일이 없습니다. «PC 에서 실행» 으로 등록한 AI 에 일이 가면 여기 쌓입니다."))


def _telegram_panel(store: Store) -> Panel:
    why = notify.ready(store)
    s = store.settings()
    return Panel(
        key="link_channels", title="텔레그램 — 알림 받고 한 줄로 시키기",
        intro="루틴이 끝나 승인할 것이 생겼을 때, 실패했을 때, 월 예산에 닿았을 때 알려 드립니다. "
              "휴대폰에서 봇에게 글을 보내면 명령으로 받습니다(깨우기마다 확인하므로 1분쯤 늦을 수 있습니다).",
        notes=[
            Note("연결됨 — 알림이 갑니다" if not why else "아직 연결 전: " + why, "", tone="ok" if not why else "warn"),
            Note("붙이는 법",
                 "① 텔레그램에서 **@BotFather** 에게 `/newbot` 을 보내 봇을 만들고 토큰을 받습니다. "
                 "② 토큰을 서버 비밀 저장소에 `TELEGRAM_BOT_TOKEN` 으로 넣습니다(이 화면·채팅에 붙여 넣지 않습니다). "
                 "③ 만든 봇에게 `/start` 를 보내고 **루틴 → 깨우기** 를 누르면 봇이 대화방 번호를 알려 줍니다. "
                 "④ 그 번호를 아래에 적고 저장한 뒤 [시험 알림] 을 눌러 봅니다."),
            Note("봇이 알아듣는 말", notify.HELP.replace("\n", " · ")),
            Note("정해 둔 대화방 하나하고만 말합니다",
                 "다른 사람이 봇에게 말을 걸어도 아무 일도 하지 않습니다. 승인은 텔레그램으로 받지 않습니다."),
        ],
        fields=[Field("telegram_chat", "대화방 번호", "text", default=s["telegram_chat"], placeholder="123456789"),
                Field("test", "저장하고 시험 알림 보내기", "boolean", default=True)],
        action="do:telegram", action_label="저장")


def _pc_jobs_panel(store: Store) -> Panel:
    rows, tones = [], []
    for j in store.pc_jobs(None):
        rows.append([str(j["id"]), j["title"], j["provider"], j["task"], j["created"] or "",
                     PC_STATUS.get(j["status"], j["status"]), j["finished"] or "—"])
        tones.append({"todo": "warn", "failed": "bad"}.get(j["status"], "ok"))
    todo = [j for j in store.pc_jobs()]
    return Panel(
        key="pc_jobs", title=f"PC 에서 할 일 — 기다림 {len(todo)}건",
        intro="서버가 부를 수 없는 계정(구독만 있는 계정)에 간 일입니다. 사장님 PC 의 Aside·확장 프로그램이 "
              "가져가서 하고 결과를 돌려줍니다. 글·그림이면 돌아온 결과가 **승인함**으로 들어갑니다. "
              "직접 하셨으면 아래에 결과를 붙여 넣으셔도 됩니다.",
        table=Table(headers=["번호", "할 일", "쓸 계정", "업무", "넣은 때", "상태", "끝난 때"], rows=rows, tones=tones),
        fields=[Field("job", "어느 것", "select",
                      options=[f"{j['id']} — {j['title']}" for j in todo] or ["— 기다리는 일이 없습니다 —"]),
                Field("what", "어떻게", "select", default="결과 넣기", options=["결과 넣기", "못 함"]),
                Field("result", "결과 · 못 한 까닭", "textarea", rows=4)],
        action="do:pc_job", action_label="처리")


def _settings_panels(store: Store) -> list[Panel]:
    s = store.settings()
    panels = [Panel(
        key="settings", title="예산과 표시", notes=[_money_note(store)],
        fields=[
            Field("monthly_budget_won", "월 예산 한도 (원)", "number", default=int(s["monthly_budget_won"] or 0),
                  help="등록한 AI 를 API 키로 부르는 값의 합입니다. 닿으면 **돈이 드는(유료) AI 를 멈추고**, "
                       "무료 등급 AI 는 계속 돕니다. 0 이면 한도가 없습니다."),
            Field("ai_label", "모든 결과에 «AI 생성» 표시", "boolean", default=s["ai_label"] != "0",
                  help="인공지능기본법(2026.1.22 시행) 표시 의무 때문에 기본으로 켜 둡니다."),
            Field("publish_per_day", "하루 발행 편수 (PC 문이 하루에 내주는 글 수)", "number",
                  default=int(s["publish_per_day"] or 0),
                  help="Aside·확장 프로그램이 가져갈 수 있는 글 수입니다. 한꺼번에 많이 올리면 블로그 계정이 위험합니다. "
                       "0 이면 PC 문으로 글을 내주지 않습니다."),
        ],
        action="do:settings", action_label="저장")]
    count = store.example_count()
    if count:
        panels.append(Panel(
            key="examples", title=f"예시 값 지우기 ({count}줄)",
            intro="처음에 넣어 둔 예시 AI·루틴·기록·승인함을 한 번에 지웁니다. 직접 넣으신 것은 남습니다.",
            action="do:clear_examples", action_label="예시 지우기", tone="warn"))
    return panels


def _stages_panel() -> Panel:
    info = summary()
    rows, tones = [], []
    for st in STAGES:
        rows.append([str(st.number), st.title, f"{st.hours:g}시간" if st.hours else "—", st.check, st.state])
        tones.append("ok" if st.state == DONE else ("warn" if st.state == NOW else ""))
    nxt = info["next"]
    return Panel(
        key="stages", title=f"제작 현황 — {info['done']} / {info['total']} 단계 완료",
        notes=[Note(f"다음: {nxt.number}단계 {nxt.title}" if nxt else "모든 단계가 끝났습니다",
                    f"남은 예상 작업 약 {info['hours_left']:g}시간. 단계가 끝날 때마다 이 표가 바뀝니다."
                    if nxt else "", tone="" if nxt else "ok")],
        table=Table(headers=["단계", "만드는 것", "예상", "눈으로 확인할 것", "상태"], rows=rows, tones=tones))


# ════════════════════════════════════════════════ 콘솔
def console(program, ctx) -> Console:
    store = _store()
    counts = store.counts()
    missing = [name for name, _ in TASKS if not store.pick(name)]
    examples = _example_note(store)

    def with_examples(panel: Panel) -> Panel:
        panel.notes = examples + list(panel.notes)
        return panel

    tabs = [
        Tab(key="command", label="명령", icon="💬", group="일하는 자리",
            intro="한 줄로 바로 시킵니다. 되풀이할 일이면 **루틴**으로 넣으세요.",
            panels=[_command_panel(store), _web_panel(store)] + _result_panels(store, 1)
            + [_pages_panel(store)], admin_only=True),
        Tab(key="routines", label="루틴", icon="⏰", group="일하는 자리",
            intro="정한 때에 되풀이하는 일입니다. **몇 개든 넣을 수 있습니다.**",
            panels=[with_examples(_routines_panel(store)), _routine_do_panel(store),
                    _routine_add_panel(store), _tick_panel()], admin_only=True),
        Tab(key="approvals", label="승인함", icon="✅", group="일하는 자리",
            intro="AI 가 만든 것을 **사람이 보고** 넘기는 자리입니다.",
            panels=[with_examples(_approvals_panel(store))]
            + _body_panels(store.approvals("draft"), "wait")),
        Tab(key="queue", label="발행 대기", icon="📤", group="일하는 자리",
            intro="승인된 것만 모입니다. **올리는 것은 사람(또는 사장님 PC)의 일**입니다.",
            panels=[_queue_panel(store)] + _body_panels(store.publish_queue(), "queue")
            + [_pc_jobs_panel(store)]),
        Tab(key="runs", label="실행 기록", icon="📜", group="일하는 자리",
            intro="언제·어느 AI 가·얼마를 써서·어떻게 끝났는지.",
            panels=[with_examples(_runs_panel(store)), _cost_panel(store)] + _result_panels(store)),
        Tab(key="providers", label="AI 연결·담당표", icon="🤖", group="연결",
            intro="AI 를 **몇 개든** 등록하고, AI 마다 맡는 일과 세부 지시를 적습니다.",
            panels=[with_examples(_providers_panel(store)), _provider_check_panel(store),
                    _assign_panel(store), _provider_add_panel(), _provider_edit_panel(store),
                    _provider_toggle_panel(store)], admin_only=True),
        Tab(key="links", label="Claude·Duet·Aside", icon="🔌", group="연결",
            intro="명령이 들어오는 문과, PC 로 일을 넘기는 길입니다.",
            panels=_links_panels(store), admin_only=True),
        Tab(key="settings", label="설정·예산", icon="💰", group="관리",
            panels=_settings_panels(store) + [_cost_panel(store)], admin_only=True),
        Tab(key="stages", label="제작 현황", icon="🧱", group="관리",
            intro="이 프로그램을 어디까지 만들었는지.",
            panels=[_stages_panel()], admin_only=True),
    ]

    budget = counts["budget"]
    over = budget and counts["spent"] >= budget
    return Console(
        program_id=program.id, title=program.name, subtitle=program.tagline, tabs=tabs,
        stats=[
            Stat("켜진 루틴", str(counts["routines_on"]), "개", hint=f"전체 {counts['routines']}개 · 제한 없음",
                 tab="routines"),
            Stat("승인 기다림", str(counts["waiting"]), "건", tone="warn" if counts["waiting"] else "ok",
                 hint="사람이 봐야 넘어갑니다" if counts["waiting"] else "밀린 것이 없습니다", tab="approvals"),
            Stat("발행 대기", str(counts["queue"]), "건", hint="승인된 것만", tab="queue"),
            Stat("실패", str(counts["failed"]), "건", tone="bad" if counts["failed"] else "ok",
                 hint="실행 기록에서 까닭을 보세요" if counts["failed"] else "", tab="runs"),
            Stat("등록된 AI", str(counts["providers"]), "개",
                 tone="bad" if missing else "ok",
                 hint=f"담당 없는 업무: {', '.join(missing)}" if missing else "모든 기본 업무에 담당이 있습니다",
                 tab="providers"),
            Stat("이번 달 쓴 돈", _won(counts["spent"]), "", tone="bad" if over else "",
                 hint=f"한도 {_won(budget)}" if budget else "한도를 정하지 않았습니다", tab="settings"),
        ],
        todos=[
            Todo("승인함에 쌓인 것을 **직접 보고** 넘기기", tab="approvals", by_hand=True,
                 detail="확인한 사람 이름이 남습니다. 이름 없이는 승인되지 않습니다."),
            Todo("발행 대기에 있는 글을 올리고 «발행함» 으로 표시하기", tab="queue", by_hand=True,
                 detail="이 프로그램은 올리지 않습니다. 사장님이나 사장님 PC 의 Aside 가 올립니다."),
            Todo("실패한 실행이 있으면 까닭 보기", tab="runs"),
            Todo("담당 없는 업무가 있으면 AI 정하기", tab="providers", admin_only=True),
        ],
        manual_tasks=[
            ManualTask(
                task="블로그·SNS 에 글 올리기",
                where="발행 대기 탭의 글을 복사해 직접, 또는 사장님 PC 의 Aside 루틴·확장 프로그램으로",
                why="네이버·티스토리는 쓸 수 있는 공식 글쓰기 API 가 없고, 서버가 로그인 화면을 대신 "
                    "누르는 방식은 계정 정지 위험이 있어 넣지 않았습니다.",
                someday="공식 API 가 있는 곳(유튜브, 인스타 비즈니스 계정)은 승인 뒤 발행을 붙일 수 있습니다."),
            ManualTask(
                task="AI 가 만든 글·그림·영상을 보고 승인",
                where="승인함 탭",
                why="사람이 안 본 것을 대량으로 내보내면 양산형 콘텐츠로 걸립니다. 안전장치라 뺄 수 없습니다."),
            ManualTask(
                task="AI 키 발급과 서버에 넣기",
                where="각 AI 회사의 콘솔 → 서버 비밀 저장소",
                why="키는 사장님 계정에서만 만들 수 있습니다. 채팅이나 이 화면에 붙여 넣지 않습니다."),
            ManualTask(
                task="구독만 있는 계정으로 하는 일",
                where="사장님 PC 의 Aside·확장 프로그램",
                why="앱 구독(예: ChatGPT 구독)은 서버에서 부를 수 없습니다.",
                someday="같은 회사의 API 키를 받으면 서버가 직접 합니다."),
        ],
        troubles=[
            Trouble("루틴이 제때 안 돈다", "**루틴** 탭 맨 위의 «마지막으로 깨운 때» 를 보세요. 오래됐으면 서버의 "
                    "깨우기(`python cli.py tick --loop`)가 멈춘 것입니다. 루틴이 꺼져 있거나 예시 루틴인지도 보세요."),
            Trouble("실행 기록에 «놓침» 이 있다", "서버가 꺼져 있던 동안 지나간 때입니다. 밀린 것을 몰아서 돌리지 "
                    "않고, 가장 최근 것 하나만(6시간 안) 돌립니다."),
            Trouble("연결 확인이 «서버에 … 이 없습니다» 라고 한다", "그 이름의 환경변수가 서버에 없습니다. "
                    "서버 비밀 저장소에 키를 넣고 서버를 다시 띄운 뒤 눌러 보세요."),
            Trouble("연결 확인이 «모델이 목록에 없습니다» 라고 한다", "모델 이름이 바뀐 것입니다. 알려 준 목록에서 "
                    "골라 **업무 지시서 고치기** 에 적으세요."),
            Trouble("명령을 보냈는데 다른 AI 가 답했다", "1순위 AI 가 막혀 다음 순위로 넘어간 것입니다. "
                    "실행 기록의 «결과» 칸에 건너뛴 까닭이 적힙니다."),
            Trouble("루틴 줄이 빨갛다", "그 단계를 맡을 AI 가 없습니다. **AI 연결·담당표** 에서 "
                    "«맡는 일» 에 그 업무를 적은 AI 를 넣으세요."),
            Trouble("승인이 안 된다", "**확인한 사람 이름**을 적어야 합니다."),
            Trouble("AI 를 넣는데 환경변수 이름에서 막힌다", "키 값을 붙여 넣으신 것입니다. "
                    "`GEMINI_API_KEY` 같은 **이름만** 적습니다."),
            Trouble("Duet 을 쓰면 한도가 빨리 준다", "Duet 에는 가끔 하는 일만 맡기고, 되풀이하는 일은 "
                    "루틴으로 넣으세요. 루틴은 Duet 한도를 쓰지 않습니다."),
        ],
        files=[
            FileLoc("AI·루틴·기록 저장소", "products/routine-hub/data/hub.db",
                    "git 에 올라가지 않습니다. `ROUTINE_HUB_DB` 로 자리를 바꿀 수 있습니다."),
            FileLoc("단계표", "products/routine-hub/routine_hub/stages.py",
                    "단계가 끝나면 여기 한 줄만 고칩니다."),
            FileLoc("업무 낱말", "products/routine-hub/routine_hub/tasks.py"),
        ],
        admin_intro=f"AI **{counts['providers']}개**, 루틴 **{counts['routines']}개**가 등록돼 있습니다. "
                    f"예약 루틴은 서버가 1분마다 깨워 돌립니다.",
        client_intro="AI 가 준비한 것을 **보고 승인**하는 화면입니다. 이 화면에서 글을 올리지는 않습니다.",
        custom=True,
    )


def build(program, ctx) -> WebUI:
    """한 장짜리 화면(옛 방식)에도 같은 패널을 내준다."""
    con = console(program, ctx)
    admin = [p for tab in con.tabs for p in tab.panels]
    client = [p for tab in con.tabs if not tab.admin_only for p in tab.panels]
    return WebUI(program_id=program.id, title=program.name, admin=admin, client=client,
                 admin_intro=con.admin_intro, client_intro=con.client_intro, custom=True)


# ════════════════════════════════════════════════ 동작
def _on(value) -> bool:
    return str(value or "").lower() in ("1", "true", "on", "yes")


def _int(form: dict, key: str, label: str) -> int:
    raw = str(form.get(key) or "0").strip()
    if not raw.lstrip("-").isdigit():
        raise StoreError(f"{label} 은 숫자로 적어 주세요")
    return int(raw)


def handle(program, ctx, action: str, form: dict) -> str:
    store = _store()
    try:
        return _handle(store, action, form)
    except StoreError as exc:
        return f"error={exc}"
    finally:
        keep.save(store.path)             # 클라우드: 바뀐 장부를 바로 버킷에 (집 PC 에서는 아무 일도 안 함)


def _handle(store: Store, action: str, form: dict) -> str:
    if action == "command":
        text = str(form.get("text") or "").strip()
        task = str(form.get("task") or "")
        chosen = str(form.get("provider") or AUTO)
        out = runner.run_command(store, text, task, "" if chosen == AUTO else chosen)
        return ("error=" if out["status"] == "failed" else "saved=") + out["message"]

    if action == "web":
        mode = {v: k for k, v in runner.WEB_MODES.items()}.get(str(form.get("mode") or ""), "")
        chosen = str(form.get("provider") or AUTO)
        out = runner.web_command(store, mode, str(form.get("urls") or ""), str(form.get("ask") or ""),
                                 "" if chosen == AUTO else chosen)
        return ("error=" if out["status"] == "failed" else "saved=") + out["message"]

    if action == "page_forget":
        store.forget_page(str(form.get("url") or ""))
        return "saved=지켜보는 목록에서 뺐습니다"

    if action == "routine_add":
        cadence = {v: k for k, v in CADENCE.items()}.get(str(form.get("cadence") or ""), "daily")
        names = {p["name"] for p in store.providers()}
        steps = [{"task": str(form.get(f"task{n}") or ""), "prompt": str(form.get(f"prompt{n}") or "").strip(),
                  "provider": who if (who := str(form.get(f"step{n}_ai") or "")) in names else ""}
                 for n in (1, 2, 3)]
        steps = [s for s in steps if s["task"] in STEP_NAMES]
        for s in steps:
            if s["task"] == WATCH and not web.find_urls(s["prompt"]):
                raise StoreError(f"«{WATCH}» 단계의 지시 칸에 지켜볼 주소를 적어 주세요 (https:// 로 시작)")
        store.add_routine(str(form.get("name") or ""), cadence=cadence, at=str(form.get("at") or ""),
                          steps=steps, deliver=str(form.get("deliver") or ""),
                          needs_approval=_on(form.get("needs_approval")))
        return f"saved=루틴을 넣었습니다 · 지금 {len(store.routines())}개"

    if action == "routine_do":
        rid = _pick_id(form.get("routine"))
        what = str(form.get("what") or "")
        if what == "지우기":
            return f"saved=«{store.delete_routine(rid)}» 을 지웠습니다 · 지난 기록은 남습니다"
        if what == "켬 ↔ 끔":
            return "saved=" + ("켰습니다" if store.toggle_routine(rid) else "껐습니다")
        routine = store.routine(rid)
        if store.is_running(rid):
            raise StoreError(f"«{routine['name']}» 은 이미 도는 중입니다")
        if os.environ.get("ROUTINE_HUB_SYNC"):
            out = runner.run_routine(store, rid, source="화면")
            return ("error=" if out["status"] == "failed" else "saved=") + out["message"]
        # 여러 단계는 몇 분 걸린다. 화면을 붙잡지 않고 뒤에서 돌린다.
        threading.Thread(target=runner.run_routine, args=(Store(store.path), rid),
                         kwargs={"source": "화면"}, daemon=True).start()
        return f"saved=«{routine['name']}» 을 돌리기 시작했습니다 · 끝나면 실행 기록에 나옵니다"

    if action == "telegram":
        chat = str(form.get("telegram_chat") or "").strip()
        if chat and not chat.lstrip("-").isdigit():
            raise StoreError("대화방 번호는 숫자입니다. 봇에게 /start 를 보내고 [깨우기] 를 누르면 알려 줍니다")
        store.set_setting("telegram_chat", chat)
        if not _on(form.get("test")):
            return "saved=저장했습니다"
        why = notify.ready(store)
        if why:
            return "error=저장은 했습니다. 다만 " + why
        if notify.send(store, "AI 루틴 대시보드와 연결됐습니다. /도움 을 보내 보세요."):
            return "saved=저장했고 시험 알림을 보냈습니다. 텔레그램을 확인해 주세요"
        return "error=저장은 했지만 알림을 보내지 못했습니다. 토큰과 대화방 번호를 다시 봐 주세요"

    if action == "pc_job":
        ok = str(form.get("what") or "") != "못 함"
        out = runner.pc_done(store, _pick_id(form.get("job")), str(form.get("result") or ""), ok=ok)
        return "saved=" + out["message"]

    if action == "tick":
        notify.poll(store)
        done = runner.tick(store)
        if not done:
            return "saved=지금 돌 차례인 루틴이 없습니다"
        return "saved=" + " / ".join(d["message"] for d in done)

    if action == "provider_add":
        connect = {v: k for k, v in CONNECT.items()}.get(str(form.get("connect") or ""), "api")
        store.add_provider(
            str(form.get("name") or ""), connect=connect,
            plan="free" if str(form.get("plan")) == "무료" else "paid",
            vendor=str(form.get("vendor") or ""), model=str(form.get("model") or ""),
            env_key=str(form.get("env_key") or ""), tasks=str(form.get("tasks") or ""),
            api_kind={v: k for k, v in KINDS.items()}.get(str(form.get("api_kind") or ""), ""),
            base_url=str(form.get("base_url") or ""),
            instructions=str(form.get("instructions") or ""),
            daily_limit=_int(form, "daily_limit", "하루 한도"),
            monthly_won=_int(form, "monthly_won", "월 한도"),
            won_in=form.get("won_in"), won_out=form.get("won_out"), won_image=form.get("won_image"),
            fallback=str(form.get("fallback") or ""))
        return f"saved=AI 를 넣었습니다 · 지금 {len(store.providers())}개"

    if action == "provider_check":
        picked = str(form.get("provider") or "전체")
        ids = ([p["id"] for p in store.providers(only_enabled=True) if p["connect"] == "api"]
               if picked == "전체" else [_pick_id(picked)])
        if not ids:
            raise StoreError("확인할 AI 가 없습니다")
        results = [runner.check_provider(store, pid) for pid in ids]
        text = " / ".join(r["message"] for r in results)
        return ("saved=" if all(r["ok"] for r in results) else "error=") + text

    if action == "provider_edit":
        pid = _pick_id(form.get("provider"))
        changes = {k: str(form.get(k)).strip() for k in
                   ("model", "tasks", "instructions", "fallback", "env_key", "base_url",
                    "won_in", "won_out", "won_image")
                   if str(form.get(k) or "").strip()}
        if str(form.get("daily_limit") or "").strip():
            changes["daily_limit"] = _int(form, "daily_limit", "하루 한도")
        if str(form.get("monthly_won") or "").strip():
            changes["monthly_won"] = _int(form, "monthly_won", "월 한도")
        if not changes:
            raise StoreError("고칠 칸을 하나 이상 적어 주세요")
        store.update_provider(pid, **changes)
        return "saved=고쳤습니다" + (" · 연결 확인을 다시 눌러 주세요"
                                  if set(changes) & {"model", "env_key", "base_url"} else "")

    if action == "provider_toggle":
        on = store.toggle_provider(_pick_id(form.get("provider")))
        return "saved=" + ("켰습니다" if on else "껐습니다 · 담당표에서 빠집니다")

    if action == "decide":
        if str(form.get("decision") or "") == REDO:
            by = str(form.get("by") or "").strip()
            if not by:
                raise StoreError("확인한 사람 이름을 적어 주세요")
            out = runner.redo(store, _pick_id(form.get("item")), str(form.get("note") or ""), by=by)
            return ("saved=" if out["status"] == "ok" else "error=") + out["message"]
        approve = str(form.get("decision") or "승인") == "승인"
        status = store.decide(_pick_id(form.get("item")), approve=approve,
                              by=str(form.get("by") or ""), note=str(form.get("note") or ""))
        return "saved=" + APPROVAL_STATUS[status] + " 로 옮겼습니다"

    if action == "published":
        store.mark_published(_pick_id(form.get("item")))
        return "saved=«발행함» 으로 표시했습니다"

    if action == "settings":
        budget = _int(form, "monthly_budget_won", "월 예산 한도")
        if budget < 0:
            raise StoreError("월 예산 한도는 0 이상이어야 합니다")
        store.set_setting("monthly_budget_won", str(budget))
        store.set_setting("ai_label", "1" if _on(form.get("ai_label")) else "0")
        per_day = _int(form, "publish_per_day", "하루 발행 편수")
        if not 0 <= per_day <= 20:
            raise StoreError("하루 발행 편수는 0~20 사이로 적어 주세요")
        store.set_setting("publish_per_day", str(per_day))
        return "saved=1"

    if action == "clear_examples":
        return f"saved=예시 {store.clear_examples()}줄을 지웠습니다"

    return "error=모르는 동작입니다"
