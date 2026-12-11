"""17번 AI 루틴 대시보드.

    python cli.py status           지금 등록된 AI·루틴·승인함 요약
    python cli.py status --demo    예시 값으로 (저장소를 건드리지 않습니다)
    python cli.py stages           제작 단계표

1단계에서는 실행기가 없습니다. 루틴을 돌리는 명령은 3단계에서 붙습니다.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

from routine_hub.seed import seed            # noqa: E402
from routine_hub.stages import STAGES, summary  # noqa: E402
from routine_hub.store import CADENCE, Store    # noqa: E402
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
    print("\n아직 실제로 돌지는 않습니다 — 1단계는 저장까지입니다.")
    # 담당 없는 업무가 있으면 «주의»(2). 결과는 나왔고 볼 것이 있다는 뜻이다.
    return 2 if missing else 0


def cmd_stages(_args) -> int:
    info = summary()
    for st in STAGES:
        hours = f"{st.hours:g}시간" if st.hours else "—"
        print(f"  {st.number}. [{st.state}] {st.title} ({hours}) — {st.check}")
    print(f"\n{info['done']} / {info['total']} 단계 완료 · 남은 예상 약 {info['hours_left']:g}시간")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AI 루틴 대시보드")
    sub = parser.add_subparsers(dest="cmd")
    status = sub.add_parser("status", help="요약")
    status.add_argument("--demo", action="store_true", help="예시 값으로 봅니다")
    status.set_defaults(func=cmd_status)
    sub.add_parser("stages", help="제작 단계표").set_defaults(func=cmd_stages)
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 1
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
