"""PC 문 — 사장님 PC 의 Aside·크롬 확장 프로그램이 일을 가져가고 결과를 돌려주는 주소.

주종 관계: **대시보드가 일을 쥐고, PC 가 가져가서 손을 쓴다.** 대시보드는 PC 를 깨우지 못한다.
PC 쪽이 정해 둔 때마다(예: Aside 루틴 하나) 이 주소를 열어 «할 것이 있나» 를 본다.

주소 (모두 `/hook/<열쇠>/…`, 열쇠는 환경변수 `ROUTINE_HUB_HOOK_TOKEN`)
----------------------------------------------------------------------

* `GET  queue`        사람·브라우저 AI 가 읽는 쪽지 한 장(HTML). 발행 대기 글과 PC 할 일, 끝낸 뒤 누를 칸
* `GET  queue.json`   같은 내용을 JSON 으로 (확장 프로그램·스크립트용)
* `POST published`    `id`, `url` — 올렸다고 알림
* `POST pc_done`      `id`, `result` — PC 할 일의 결과
* `POST pc_failed`    `id`, `reason` — 못 했다고 알림
* `POST command`      `text`, `task` — 주소 호출로 명령 한 줄
* `POST run`          `id` — 루틴 하나를 지금 돌림
* `POST tick`         깨우기 — 클라우드 예약기가 1분마다 부른다. 돌 차례인 루틴을 돌리고 텔레그램을 확인한다

지키는 것
---------

* 여기서 내주는 글은 **사람이 승인한 것뿐**이다. 승인 기다리는 글은 이 문으로 나가지 않는다.
* **하루에 내주는 발행 편수를 넘기지 않는다**(설정의 «하루 발행 편수», 기본 3). PC 쪽이 한꺼번에
  여러 편을 올려 계정이 다치는 일을 서버 쪽에서 막는다.
* 이 문으로는 승인·지우기·설정을 못 한다.
"""

from __future__ import annotations

import html
import json
from urllib.parse import parse_qs

from . import runner, schedule
from .store import Store, StoreError
from .tasks import TASK_NAMES

SOURCE = "주소 호출"


def queue(store: Store) -> dict:
    left = store.publish_left_today()
    waiting = store.publish_queue()
    return {
        "publish": [{"id": a["id"], "title": a["title"], "body": a["body"], "approved_by": a["approved_by"]}
                    for a in waiting[:left]],
        "publish_held": max(0, len(waiting) - left),
        "publish_left_today": left,
        "pc_jobs": [{"id": j["id"], "title": j["title"], "task": j["task"], "account": j["provider"],
                     "instructions": j["body"]} for j in store.pc_jobs()],
    }


def _page(store: Store, base: str) -> str:
    data = queue(store)
    esc = html.escape
    out = ["<!doctype html><html lang=ko><meta charset=utf-8><meta name=robots content=noindex>",
           "<title>AI 루틴 대시보드 — PC 에서 할 일</title>",
           "<style>body{font:16px/1.6 system-ui,sans-serif;max-width:860px;margin:24px auto;padding:0 16px}"
           "article{border:1px solid #ccc;border-radius:8px;padding:16px;margin:16px 0}"
           "pre{white-space:pre-wrap;background:#f6f6f6;padding:12px;border-radius:6px}"
           "input,textarea{width:100%;box-sizing:border-box;font:inherit;padding:8px;margin:4px 0}"
           "button{font:inherit;padding:8px 16px}</style>",
           "<h1>PC 에서 할 일</h1>",
           f"<p>발행할 글 {len(data['publish'])}건 · PC 할 일 {len(data['pc_jobs'])}건. "
           f"오늘 더 올려도 되는 글은 {data['publish_left_today']}편입니다."
           + (f" (오늘 편수를 채워 {data['publish_held']}건은 내일 보입니다.)" if data["publish_held"] else "")
           + "</p><p><strong>한 번에 하나씩</strong> 하고, 끝낼 때마다 그 칸의 단추를 누릅니다. "
             "이 쪽지에 없는 일은 하지 않습니다.</p>"]
    out.append("<h2>발행할 글 (사람이 승인한 것)</h2>")
    for a in data["publish"]:
        out.append(f"<article id=publish-{a['id']}><h3>{a['id']}번 — {esc(a['title'])}</h3>"
                   f"<p>승인한 사람: {esc(a['approved_by'])}</p><pre>{esc(a['body'])}</pre>"
                   f"<form method=post action='{base}/published'><input type=hidden name=id value={a['id']}>"
                   "<label>올린 글 주소 <input name=url placeholder='https://…'></label>"
                   "<button>올렸습니다</button></form></article>")
    if not data["publish"]:
        out.append("<p>지금 올릴 글이 없습니다.</p>")
    out.append("<h2>PC 할 일 (구독 계정으로 하는 일)</h2>")
    for j in data["pc_jobs"]:
        out.append(f"<article id=job-{j['id']}><h3>{j['id']}번 — {esc(j['title'])}</h3>"
                   f"<p>쓸 계정: {esc(j['account'])} · 업무: {esc(j['task'])}</p><pre>{esc(j['instructions'])}</pre>"
                   f"<form method=post action='{base}/pc_done'><input type=hidden name=id value={j['id']}>"
                   "<label>결과 <textarea name=result rows=6></textarea></label><button>결과 보내기</button></form>"
                   f"<form method=post action='{base}/pc_failed'><input type=hidden name=id value={j['id']}>"
                   "<label>못 한 까닭 <input name=reason></label><button>못 했습니다</button></form></article>")
    if not data["pc_jobs"]:
        out.append("<p>지금 PC 에서 할 일이 없습니다.</p>")
    return "".join(out)


def read_body(raw: bytes, content_type: str) -> dict:
    """JSON 이든 폼이든 받아서 낱말 → 값."""
    text = raw.decode("utf-8", "replace")
    if "json" in (content_type or ""):
        try:
            data = json.loads(text or "{}")
        except ValueError:
            raise StoreError("JSON 을 읽지 못했습니다") from None
        if not isinstance(data, dict):
            raise StoreError("JSON 은 {…} 꼴로 보내 주세요")
        return data
    return {k: v[-1] for k, v in parse_qs(text, keep_blank_values=True).items()}


def _id(data: dict) -> int:
    raw = str(data.get("id") or "").strip()
    if not raw.isdigit():
        raise StoreError("id 에 번호를 적어 주세요")
    return int(raw)


def handle(store: Store, method: str, what: str, data: dict | None = None, *, base: str = "",
           transport=None, fetcher=None) -> tuple[int, str, str]:
    """요청 하나 → (상태, 종류, 본문). 열쇠 검사는 부른 쪽(문지기)이 이미 했다."""
    data = data or {}
    try:
        if method == "GET" and what in ("queue", "queue.json"):
            store.set_setting("pc_seen", schedule.now().strftime("%Y-%m-%d %H:%M"))    # 내 PC 가 다녀간 때
            store.saw_worker("Aside(쪽지)")
        if method == "GET" and what == "queue":
            return 200, "text/html; charset=utf-8", _page(store, base)
        if method == "GET" and what == "queue.json":
            return 200, "application/json; charset=utf-8", json.dumps(queue(store), ensure_ascii=False)
        if method != "POST":
            return 404, "text/plain; charset=utf-8", ""
        if what == "published":
            store.mark_published(_id(data), str(data.get("url") or ""))
            message = "«발행함» 으로 표시했습니다"
        elif what == "pc_done":
            message = runner.pc_done(store, _id(data), str(data.get("result") or ""))["message"]
        elif what == "pc_failed":
            message = runner.pc_done(store, _id(data), str(data.get("reason") or ""), ok=False)["message"]
        elif what == "command":
            task = str(data.get("task") or "단순 정보 확인")
            if task not in TASK_NAMES:
                raise StoreError(f"task 는 다음 중에서 고릅니다: {', '.join(TASK_NAMES)}")
            out = runner.run_command(store, str(data.get("text") or ""), task, source=SOURCE,
                                     transport=transport, fetcher=fetcher)
            message = out["message"]
            if out["status"] == "ok" and out.get("run_id"):
                message += "\n\n" + (store.run(out["run_id"])["result"] or "")[:8000]
        elif what == "run":
            message = runner.run_routine(store, _id(data), source=SOURCE, transport=transport,
                                         fetcher=fetcher)["message"]
        elif what == "tick":
            from . import notify
            notify.poll(store, ai_transport=transport, fetcher=fetcher)
            from . import space
            if store.path == Store().path:            # 서버의 깨우기: 모든 작업 공간을 돈다
                done = space.tick_all(transport=transport, fetcher=fetcher)
            else:
                done = runner.tick(store, transport=transport, fetcher=fetcher)
            message = " / ".join(d["message"] for d in done) or "지금 돌 차례인 루틴이 없습니다"
        else:
            return 404, "text/plain; charset=utf-8", ""
    except (StoreError, runner.web.WebError) as exc:
        return 400, "text/plain; charset=utf-8", str(exc)
    return 200, "text/plain; charset=utf-8", message
