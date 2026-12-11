"""17번 AI 루틴 대시보드.

    python cli.py status           지금 등록된 AI·루틴·승인함 요약
    python cli.py status --demo    예시 값으로 (저장소를 건드리지 않습니다)
    python cli.py stages           제작 단계표
    python cli.py tick             돌 차례인 루틴을 지금 한 번 확인하고 돌립니다
    python cli.py tick --loop      1분마다 깨웁니다 (서버에 켜 두는 것)
    python cli.py run 3            3번 루틴을 지금 한 번 돌립니다
    python cli.py mcp              Claude 연결 문 — 내 PC 의 Claude 앱·Claude Code 용 (stdio)
    python cli.py mcp --http       Claude 연결 문 — 웹 주소로 (ROUTINE_HUB_MCP_TOKEN 필요)
    python cli.py serve            웹 문 둘을 함께 — Claude 연결 문 + PC 문(Aside·확장 프로그램)
                                   열쇠(ROUTINE_HUB_MCP_TOKEN · ROUTINE_HUB_HOOK_TOKEN)가 든 문만 열립니다

"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

from routine_hub import door, notify, runner  # noqa: E402
from routine_hub.seed import seed            # noqa: E402
from routine_hub.stages import STAGES, summary  # noqa: E402
from routine_hub.store import CADENCE, Store, StoreError  # noqa: E402
from routine_hub.tasks import TASKS             # noqa: E402


def cmd_status(args) -> int:
    if args.demo:
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "demo.db")
            seed(store)
            return _print_status(store, demo=True)
    return _print_status(Store())


def _print_status(store: Store, demo: bool = False) -> int:
    counts = store.counts()
    table = store.assignments()
    print("AI 루틴 대시보드" + (" — 예시 값" if demo else ""))
    print(f"  등록된 AI {counts['providers']}개 · 루틴 {counts['routines']}개(켜짐 {counts['routines_on']})"
          f" · 승인 기다림 {counts['waiting']}건 · 발행 대기 {counts['queue']}건")
    print(f"  이번 달 쓴 돈 {counts['spent']:,}원 / 한도 {counts['budget']:,}원")
    print("\n업무별 담당")
    missing = 0
    for name, _ in TASKS:
        who = table.get(name) or []
        missing += not who
        print(f"  {name:<10} {' → '.join(who) if who else '⚠ 담당 없음'}")
    print("\n루틴")
    for r in store.routines():
        steps = " → ".join(s["task"] for s in r["step_list"])
        print(f"  [{'켜짐' if r['enabled'] else '꺼짐'}] {r['name']} · {CADENCE[r['cadence']]} {r['at']} · {steps}")
    if not store.routines():
        print("  (없음)")
    print(f"\n마지막으로 깨운 때: {store.settings().get('last_tick') or '아직 없음'}")
    # 담당 없는 업무가 있으면 «주의»(2). 결과는 나왔고 볼 것이 있다는 뜻이다.
    return 2 if missing else 0


def cmd_stages(_args) -> int:
    info = summary()
    for st in STAGES:
        hours = f"{st.hours:g}시간" if st.hours else "—"
        print(f"  {st.number}. [{st.state}] {st.title} ({hours}) — {st.check}")
    print(f"\n{info['done']} / {info['total']} 단계 완료 · 남은 예상 약 {info['hours_left']:g}시간")
    return 0


def cmd_tick(args) -> int:
    import time
    store = Store()
    while True:
        done = runner.tick(store)
        notify.poll(store)                       # 텔레그램으로 온 말이 있으면 답한다(토큰이 없으면 아무 일도 안 함)
        for item in done:
            print(item["message"], flush=True)
        if not args.loop:
            if not done:
                print("지금 돌 차례인 루틴이 없습니다")
            return 1 if any(d["status"] == "failed" for d in done) else 0
        time.sleep(60 - time.time() % 60)        # 다음 분의 0초에 맞춘다


def cmd_run(args) -> int:
    try:
        out = runner.run_routine(Store(), args.routine_id, source="명령줄")
    except StoreError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(out["message"])
    return 0 if out["status"] in ("ok", "pc") else 1


def cmd_mcp(args) -> int:
    import os
    store = Store()
    both = getattr(args, "both", False)
    if not args.http and not both:
        return door.serve_stdio(store)           # 이 길에서는 화면에 아무것도 찍지 않는다(글줄이 곧 규격)
    try:
        return door.serve_http(store, os.environ.get("ROUTINE_HUB_MCP_TOKEN", ""), args.host, args.port,
                               os.environ.get("ROUTINE_HUB_HOOK_TOKEN", "") if both else "")
    except door.DoorError as exc:
        print(exc, file=sys.stderr)
        return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AI 루틴 대시보드")
    sub = parser.add_subparsers(dest="cmd")
    status = sub.add_parser("status", help="요약")
    status.add_argument("--demo", action="store_true", help="예시 값으로 봅니다")
    status.set_defaults(func=cmd_status)
    sub.add_parser("stages", help="제작 단계표").set_defaults(func=cmd_stages)
    tick = sub.add_parser("tick", help="돌 차례인 루틴을 돌립니다")
    tick.add_argument("--loop", action="store_true", help="1분마다 되풀이")
    tick.set_defaults(func=cmd_tick)
    run = sub.add_parser("run", help="루틴 하나를 지금 돌립니다")
    run.add_argument("routine_id", type=int)
    run.set_defaults(func=cmd_run)
    mcp = sub.add_parser("mcp", help="Claude 연결 문")
    mcp.add_argument("--http", action="store_true", help="웹 주소로 엽니다 (기본은 stdio)")
    mcp.add_argument("--host", default="127.0.0.1")
    mcp.add_argument("--port", type=int, default=8765)
    mcp.set_defaults(func=cmd_mcp)
    serve = sub.add_parser("serve", help="웹 문 둘(Claude 연결 문 + PC 문)을 함께 엽니다")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    serve.set_defaults(func=cmd_mcp, http=True, both=True)
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 1
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
