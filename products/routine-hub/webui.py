"""17번의 통합 대시보드 쪽 화면 — 이제 **새 화면으로 들어가는 문간** 구실만 한다.

진짜 화면은 `routine_hub/site.py` 가 낸다.

* 사장님          `/routine/…`
* 운영자·고객     `/c/routine-hub/app/…`  (접속키로 들어온 사람마다 작업 공간이 따로다)

이 문간에는 **장부의 내용을 하나도 싣지 않는다.** 예전에는 여기서 장부(hub.db) 하나를 모든 접속키가
같이 봤다. 지금은 누가 들어왔는지 아는 새 화면만 장부를 연다.
"""

from __future__ import annotations

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from core.console import Console, FileLoc, ManualTask, Tab, Trouble   # noqa: E402
from core.webui import Panel, WebUI                                   # noqa: E402

#: 문간에 들어오면 새 화면으로 넘긴다. 주소가 `/c/` 로 시작하면 접속키로 들어온 사람이다.
GO = ("<script>(function(){var p=location.pathname;if(location.search.indexOf('stay=1')>=0)return;"
      "location.replace(p.indexOf('/c/')===0?'/c/routine-hub/app/home':'/routine/home');})();</script>")


def console(program, ctx) -> Console:
    start = Panel(
        key="open", title="새 화면에서 엽니다",
        intro="홈·명령·루틴·승인·기록을 한 화면에서 봅니다. 자동으로 넘어가지 않으면 아래를 눌러 주세요.\n\n" + GO,
        lines=["접속키로 들어오셨다면 → <a href=\"/c/routine-hub/app/home\">**내 작업 공간 열기**</a>",
               "사장님(통합 대시보드)이라면 → <a href=\"/routine/home\">**AI 루틴 대시보드 열기**</a>"])
    about = Panel(
        key="about", title="무엇을 하는 프로그램인가요",
        lines=["되풀이하는 일을 **정한 때에, 정한 AI 에게** 맡깁니다.",
               "AI 를 몇 개든 연결하고, AI 마다 맡을 일을 정합니다.",
               "접속키를 받은 사람마다 **작업 공간이 따로**입니다. 서로의 글·루틴·기록은 보이지 않습니다.",
               "고객은 키를 준 사람의 AI 를 **이용 한도 안에서** 씁니다."])
    safety = Panel(
        key="safety", title="빼지 않은 안전장치",
        lines=["AI 가 만든 글·그림·영상은 **사람이 보고 승인해야** 다음으로 넘어갑니다.",
               "이 프로그램은 블로그·SNS 에 글을 **올리지 않습니다.** 복사해서 직접 올립니다.",
               "하루에 내주는 발행 편수를 제한합니다.",
               "AI 가 만든 결과에는 «AI 생성» 표시를 기본으로 붙입니다."])
    return Console(
        program_id=program.id, title=program.name, subtitle=program.tagline,
        tabs=[Tab(key="start", label="열기", icon="🚀", panels=[start]),
              Tab(key="about", label="소개", icon="📖", panels=[about]),
              Tab(key="safety", label="안전장치", icon="🛡", panels=[safety])],
        manual_tasks=[
            ManualTask(task="블로그·SNS 에 글 올리기", where="새 화면의 «승인·발행» 에서 복사해 직접",
                       why="서버가 로그인 화면을 대신 누르는 방식은 계정 정지 위험이 있어 넣지 않았습니다."),
            ManualTask(task="AI 가 만든 글·그림·영상을 보고 승인", where="새 화면의 «승인·발행»",
                       why="사람이 안 본 것을 대량으로 내보내면 양산형 콘텐츠로 걸립니다. 안전장치라 뺄 수 없습니다."),
            ManualTask(task="AI 키 받기", where="각 AI 회사의 내 계정 → 새 화면의 «연결»",
                       why="키는 본인 계정에서만 만들 수 있습니다. 붙여 넣으면 잠가서 보관하고 다시 보여 주지 않습니다."),
        ],
        troubles=[
            Trouble("화면이 넘어가지 않는다", "«열기» 탭의 링크를 눌러 주세요. 그래도 안 되면 브라우저를 새로 고칩니다."),
            Trouble("그 밖의 문제", "새 화면의 «도움말» 에 증상별 버튼이 있습니다."),
        ],
        files=[FileLoc("사장님 장부", "products/routine-hub/data/hub.db", "git 에 올라가지 않습니다."),
               FileLoc("운영자·고객 장부", "products/routine-hub/data/ws/", "접속키 주인마다 파일이 하나씩입니다."),
               FileLoc("업무 낱말", "products/routine-hub/routine_hub/tasks.py")],
        admin_intro="새 화면으로 옮겼습니다. **열기** 탭에서 들어갑니다.",
        client_intro="새 화면으로 옮겼습니다. **열기** 탭에서 들어갑니다.",
        custom=True,
    )


def build(program, ctx) -> WebUI:
    con = console(program, ctx)
    panels = [p for tab in con.tabs for p in tab.panels]
    return WebUI(program_id=program.id, title=program.name, admin=panels, client=panels,
                 admin_intro=con.admin_intro, client_intro=con.client_intro, custom=True)


def handle(program, ctx, action: str, form: dict) -> str:
    """예전 화면의 버튼은 더 받지 않는다 — 누가 눌렀는지 모르는 길로 장부를 건드리지 않는다."""
    return "error=새 화면에서 해 주세요 («열기» 탭)"
