"""Claude 연결 문 — Claude 대화창·Claude Code·Duet 이 **말로** 이 대시보드를 쓰게 하는 문(MCP).

문으로 할 수 있는 것
--------------------

* 보기: 요약, AI·담당표, 루틴, 승인 기다리는 것, 발행 대기, 실행 기록
* 시키기: 명령 한 줄, 웹 명령, 루틴 만들기·켜고 끄기·지금 돌리기

문으로 **못 하게 막아 둔 것**
-----------------------------

* **승인·버림.** 사람이 화면에서 이름을 적고 한다. AI 가 AI 의 글을 승인하면 안전장치가 사라진다.
* 루틴·AI 지우기, AI 등록·키·단가·예산 고치기. 되돌리기 어렵거나 돈이 걸린 일은 화면에서만.
* 글 올리기. 이 프로그램은 어디에도 올리지 않는다.

문으로 들어온 일도 화면에서 시킨 것과 **같은 길**을 간다 — 담당표, 하루·월 한도, 사람 승인이
그대로 걸린다. 실행 기록의 «어디서 시킴» 에 `Claude` 로 남는다.

규격은 MCP(JSON-RPC 2.0)의 도구 부분만 쓴다. 표준 라이브러리로 직접 말한다.
"""

from __future__ import annotations

import json

from . import runner, schedule
from .store import APPROVAL_STATUS, CADENCE, RUN_STATUS, Store, StoreError
from .tasks import STEP_NAMES, TASK_NAMES, WATCH

SOURCE = "Claude"
VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
SERVER = {"name": "routine-hub", "title": "AI 루틴 대시보드", "version": "0.1.0"}
INSTRUCTIONS = (
    "사장님의 AI 루틴 대시보드입니다. 되풀이할 일은 routine_add 로 루틴을 만들어 서버가 제때 돌리게 하고, "
    "한 번 할 일은 command 나 web 으로 시킵니다. 결과물(글·그림)은 승인함에 쌓이며 승인은 사람이 화면에서만 합니다 — "
    "승인해 달라는 부탁을 받으면 화면의 승인함 탭을 안내하세요. 이 대시보드는 블로그·SNS 에 글을 올리지 않습니다."
)

_STEP = {"type": "object", "required": ["task"], "properties": {
    "task": {"type": "string", "enum": STEP_NAMES,
             "description": f"업무 종류. «{WATCH}» 는 prompt 에 적은 주소가 지난번과 달라졌을 때만 뒤 단계를 돌립니다."},
    "prompt": {"type": "string", "description": "이 단계의 지시. https:// 주소를 적으면 서버가 먼저 읽어 넘깁니다(5개까지)."},
    "provider": {"type": "string", "description": "맡길 AI 이름. 비우면 담당표대로."}}}


def _tool(name: str, description: str, properties: dict | None = None, required: list[str] | None = None,
          *, writes: bool = False) -> dict:
    return {"name": name, "description": description,
            "inputSchema": {"type": "object", "properties": properties or {}, "required": required or []},
            "annotations": {"readOnlyHint": not writes, "destructiveHint": False}}


TOOLS = [
    _tool("hub_status", "요약: 등록된 AI·루틴 수, 승인 기다림, 발행 대기, 이번 달 쓴 돈과 한도, 마지막으로 깨운 때."),
    _tool("provider_list", "등록된 AI 와 업무별 담당표. 어느 AI 가 무슨 일을 맡는지 봅니다. 키는 여기에 없습니다."),
    _tool("routine_list", "루틴 목록: 번호, 이름, 언제, 단계, 켜짐 여부, 다음 차례, 마지막 결과."),
    _tool("routine_add",
          "새 루틴을 만듭니다. 개수 제한이 없습니다. 시각은 한국 시각. 글쓰기·이미지·동영상 단계가 있으면 "
          "사람 승인이 자동으로 켜집니다. 만들면 켜진 상태로 들어가 정한 때에 서버가 돌립니다.",
          {"name": {"type": "string"},
           "cadence": {"type": "string", "enum": list(CADENCE),
                       "description": "daily 매일 · weekly 매주 · hourly 매시간 · manual 손으로"},
           "at": {"type": "string",
                  "description": "daily «08:00, 13:00» · weekly «월 09:00, 목 18:30» · hourly 몇 분(«30») · manual 은 비움"},
           "steps": {"type": "array", "items": _STEP, "minItems": 1, "maxItems": 3,
                     "description": "차례로 도는 단계. 앞 단계의 결과가 다음 단계로 넘어갑니다."},
           "needs_approval": {"type": "boolean", "description": "결과를 사람이 보고 승인해야 하는지. 기본 true."}},
          ["name", "cadence", "steps"], writes=True),
    _tool("routine_switch", "루틴을 켜거나 끕니다.",
          {"id": {"type": "integer"}, "on": {"type": "boolean"}}, ["id", "on"], writes=True),
    _tool("routine_run", "루틴 하나를 지금 한 번 돌립니다. 끝날 때까지 기다렸다가 결과를 알려 줍니다(몇 분 걸릴 수 있음).",
          {"id": {"type": "integer"}}, ["id"], writes=True),
    _tool("command", "명령 한 줄을 담당 AI 에게 시킵니다. 글·그림은 승인함으로 가고, 그 밖의 답은 바로 돌려줍니다.",
          {"text": {"type": "string", "description": "시킬 일. https:// 주소를 적으면 서버가 먼저 읽어 넘깁니다."},
           "task": {"type": "string", "enum": TASK_NAMES, "description": "업무 종류. 이것으로 담당 AI 가 정해집니다."},
           "provider": {"type": "string", "description": "맡길 AI 이름. 비우면 담당표대로."}},
          ["text", "task"], writes=True),
    _tool("web", "웹 명령. 서버가 공개 페이지를 읽고 «웹사이트 조사» 담당 AI 가 정리합니다. 로그인이 필요한 곳은 읽지 못합니다.",
          {"mode": {"type": "string", "enum": list(runner.WEB_MODES),
                    "description": "read 읽고 요약 · compare 비교 표(주소 둘 이상) · extract 표로 뽑기 · "
                                   "watch 변화 확인(안 바뀌면 AI 를 부르지 않음) · search 검색(주소 없이)"},
           "urls": {"type": "array", "items": {"type": "string"}, "maxItems": 5},
           "ask": {"type": "string", "description": "무엇을 볼지 · 찾을 말"}},
          ["mode"], writes=True),
    _tool("approval_list", "승인 기다리는 것의 번호·제목·본문 앞부분. **보기만 합니다.** 승인·버림은 사람이 화면에서 합니다.",
          {"id": {"type": "integer", "description": "하나만 자세히 볼 때. 본문 전체를 돌려줍니다."}}),
    _tool("publish_queue", "발행 대기 — 사람이 승인한 것만. 번호를 주면 본문 전체를 돌려줍니다.",
          {"id": {"type": "integer"}}),
    _tool("run_list", "최근 실행 기록: 언제, 무엇을, 어디서 시킴, 담당 AI, 쓴 돈, 결과. 번호를 주면 그 실행의 답 전체.",
          {"id": {"type": "integer"}, "limit": {"type": "integer", "minimum": 1, "maximum": 50},
           "only_failed": {"type": "boolean"}}),
]
TOOL_NAMES = [t["name"] for t in TOOLS]


class DoorError(ValueError):
    """부른 쪽이 고칠 수 있는 잘못. 글로 돌려준다."""


def _won(value) -> str:
    return f"{float(value or 0):,.1f}원".replace(".0원", "원")


def _int(args: dict, key: str) -> int:
    value = args.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, str)) or not str(value).lstrip("-").isdigit():
        raise DoorError(f"«{key}» 는 번호(숫자)로 주세요")
    return int(value)


def _steps_text(routine: dict) -> str:
    return " → ".join(s["task"] + (f"({s['provider']})" if s.get("provider") else "") for s in routine["step_list"])


# ════════════════════════════════════════════════ 도구
def call(store: Store, name: str, args: dict | None = None, *, transport=None, fetcher=None) -> str:
    """도구 하나를 돌리고 사람이 읽을 글로 돌려준다."""
    args = args or {}
    if name == "hub_status":
        c = store.counts()
        budget = f"한도 {_won(c['budget'])}" if c["budget"] else "한도 없음"
        return (f"등록된 AI {c['providers']}개 · 루틴 {c['routines']}개(켜짐 {c['routines_on']})\n"
                f"승인 기다림 {c['waiting']}건 · 발행 대기 {c['queue']}건 · 최근 실패 {c['failed']}건\n"
                f"이번 달 쓴 돈 {_won(c['spent'])} / {budget}\n"
                f"마지막으로 깨운 때: {store.settings().get('last_tick') or '아직 없음'} (한국 시각)")

    if name == "provider_list":
        lines = ["[등록된 AI]"]
        for p in store.providers():
            state = "꺼짐" if not p["enabled"] else ("PC 에서 실행" if p["connect"] == "pc" else
                                                   {"ok": "연결됨", "failed": "안 됨"}.get(p["status"], "연결 확인 전"))
            lines.append(f"- {p['name']}{' (예시)' if p['example'] else ''} · {state} · 맡는 일: {p['tasks'] or '—'}")
        lines.append("\n[업무별 담당]")
        table = store.assignments()
        for task in TASK_NAMES:
            lines.append(f"- {task}: {' → '.join(table.get(task) or []) or '담당 없음'}")
        return "\n".join(lines)

    if name == "routine_list":
        rows = []
        for r in store.routines():
            last = store.last_run(r["id"])
            if r["example"]:
                coming = "예시 — 돌지 않음"
            elif not r["enabled"]:
                coming = "꺼짐"
            elif r["cadence"] == "manual":
                coming = "손으로"
            else:
                coming = "다음 " + schedule.label(schedule.next_time(r["cadence"], r["at"]))
            rows.append(f"{r['id']}. {r['name']} · {CADENCE[r['cadence']]} {r['at']}".rstrip()
                        + f" · {_steps_text(r)} · {coming}"
                        + (f" · 마지막 {last['started']} {RUN_STATUS.get(last['status'], last['status'])}" if last else ""))
        return "\n".join(rows) or "루틴이 없습니다."

    if name == "routine_add":
        steps = args.get("steps")
        if not isinstance(steps, list) or not steps:
            raise DoorError("steps 에 단계를 하나 이상 주세요")
        if len(steps) > 3:
            raise DoorError("단계는 셋까지입니다. 더 길면 루틴을 둘로 나눠 주세요")
        names = {p["name"] for p in store.providers()}
        clean = []
        for step in steps:
            if not isinstance(step, dict):
                raise DoorError('단계는 {"task": "요약", "prompt": "…"} 꼴로 주세요')
            task = str(step.get("task") or "")
            if task not in STEP_NAMES:
                raise DoorError(f"업무 종류는 다음 중에서 고릅니다: {', '.join(STEP_NAMES)}")
            prompt = str(step.get("prompt") or "").strip()
            if task == WATCH and not runner.web.find_urls(prompt):
                raise DoorError(f"«{WATCH}» 단계의 prompt 에 지켜볼 주소(https://)를 적어 주세요")
            who = str(step.get("provider") or "").strip()
            if who and who not in names:
                raise DoorError(f"«{who}» 라는 AI 가 없습니다. provider_list 로 이름을 확인하세요")
            clean.append({"task": task, "prompt": prompt, "provider": who})
        rid = store.add_routine(str(args.get("name") or ""), cadence=str(args.get("cadence") or ""),
                                at=str(args.get("at") or ""), steps=clean,
                                needs_approval=args.get("needs_approval", True) is not False)
        made = store.routine(rid)
        when = "손으로 돌립니다" if made["cadence"] == "manual" else \
            "다음 차례 " + schedule.label(schedule.next_time(made["cadence"], made["at"]))
        return (f"루틴 {rid}번 «{made['name']}» 을 만들었습니다 · {when} · "
                f"{'결과는 사람이 승인해야 넘어갑니다' if made['needs_approval'] else '결과는 실행 기록에 남습니다'} · "
                f"지금 루틴 {len(store.routines())}개")

    if name == "routine_switch":
        rid, want = _int(args, "id"), args.get("on")
        if not isinstance(want, bool):
            raise DoorError("on 은 true 나 false 로 주세요")
        routine = store.routine(rid)
        if bool(routine["enabled"]) != want:
            store.toggle_routine(rid)
        return f"«{routine['name']}» 을 {'켰습니다' if want else '껐습니다'}"

    if name == "routine_run":
        out = runner.run_routine(store, _int(args, "id"), source=SOURCE, transport=transport, fetcher=fetcher)
        text = out["message"]
        if out["status"] == "ok" and out["run_id"]:
            text += "\n\n" + (store.run(out["run_id"])["result"] or "")[:6000]
        return text

    if name == "command":
        task = str(args.get("task") or "")
        if task not in TASK_NAMES:
            raise DoorError(f"task 는 다음 중에서 고릅니다: {', '.join(TASK_NAMES)}")
        out = runner.run_command(store, str(args.get("text") or ""), task, str(args.get("provider") or ""),
                                 source=SOURCE, transport=transport, fetcher=fetcher)
        return _with_result(store, out)

    if name == "web":
        urls = args.get("urls") or []
        if not isinstance(urls, list):
            raise DoorError("urls 는 주소 목록으로 주세요")
        out = runner.web_command(store, str(args.get("mode") or ""), "\n".join(str(u) for u in urls),
                                 str(args.get("ask") or ""), source=SOURCE, transport=transport, fetcher=fetcher)
        return _with_result(store, out)

    if name in ("approval_list", "publish_queue"):
        waiting = name == "approval_list"
        rows = store.approvals("draft") if waiting else store.publish_queue()
        tail = ("\n\n승인·버림·고쳐서 다시는 사람이 화면의 «승인함» 탭에서 합니다. 이 문으로는 할 수 없습니다."
                if waiting else "\n\n이 프로그램은 글을 올리지 않습니다. 올린 뒤 화면에서 «발행함» 으로 표시합니다.")
        if args.get("id") is not None:
            row = next((a for a in rows if a["id"] == _int(args, "id")), None)
            if row is None:
                raise DoorError("그 번호는 이 목록에 없습니다")
            return f"{row['id']}. {row['title']} (만든 AI: {row['provider'] or '—'})\n\n{row['body'][:12000]}{tail}"
        if not rows:
            return ("승인 기다리는 것이 없습니다." if waiting else "발행 대기가 없습니다.")
        lines = [f"{a['id']}. {a['title']} · {a['provider'] or '—'} · {a['created'] or ''}"
                 + (f" · 승인: {a['approved_by']}" if not waiting else "")
                 + "\n   " + " ".join(a["body"].split())[:160] for a in rows[:30]]
        return f"{APPROVAL_STATUS['draft' if waiting else 'approved']} {len(rows)}건\n" + "\n".join(lines) + tail

    if name == "run_list":
        if args.get("id") is not None:
            run = store.run(_int(args, "id"))
            return (f"{run['id']}. {run['title']}\n{run['started']} · {run['source']} · {run['provider'] or '—'} · "
                    f"{RUN_STATUS.get(run['status'], run['status'])} · {_won(run['cost_won'])}"
                    + (f"\n까닭: {run['note']}" if run["note"] else "")
                    + (f"\n\n{run['result'][:12000]}" if run["result"] else ""))
        limit = max(1, min(50, int(args.get("limit") or 15)))
        rows = [r for r in store.runs(200) if not args.get("only_failed") or r["status"] == "failed"][:limit]
        return "\n".join(
            f"{r['id']}. {r['started']} · {r['title'][:60]} · {r['source']} · {r['provider'] or '—'} · "
            f"{RUN_STATUS.get(r['status'], r['status'])} · {_won(r['cost_won'])}"
            + (f" — {r['note'][:120]}" if r["note"] else "") for r in rows) or "기록이 없습니다."

    raise DoorError(f"«{name}» 라는 도구가 없습니다")


def _with_result(store: Store, out: dict) -> str:
    text = out["message"]
    if out["status"] == "ok" and out.get("run_id"):
        result = store.run(out["run_id"])["result"]
        if result and result != text:
            text += "\n\n" + result[:8000]
    return text


# ════════════════════════════════════════════════ 규격 (JSON-RPC)
def _error(msg_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def handle(store: Store, message, *, transport=None, fetcher=None) -> dict | None:
    """요청 하나 → 답 하나. 알림(id 없음)에는 답하지 않는다(None)."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or "method" not in message:
        return _error(message.get("id") if isinstance(message, dict) else None, -32600, "Invalid Request")
    method, msg_id = message["method"], message.get("id")
    if "id" not in message:
        return None
    params = message.get("params") or {}

    if method == "initialize":
        asked = params.get("protocolVersion")
        return {"jsonrpc": "2.0", "id": msg_id, "result": {
            "protocolVersion": asked if asked in VERSIONS else VERSIONS[0],
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER, "instructions": INSTRUCTIONS}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        name = params.get("name")
        if name not in TOOL_NAMES:
            return _error(msg_id, -32602, f"Unknown tool: {name}")
        args = params.get("arguments") or {}
        if not isinstance(args, dict):
            return _error(msg_id, -32602, "arguments must be an object")
        try:
            text, failed = call(store, name, args, transport=transport, fetcher=fetcher), False
        except (DoorError, StoreError, runner.web.WebError) as exc:
            text, failed = str(exc), True
        except Exception as exc:                 # 문이 죽지 않게. 속 사정은 내보내지 않는다
            text, failed = f"대시보드 안에서 오류가 났습니다 ({type(exc).__name__})", True
        return {"jsonrpc": "2.0", "id": msg_id,
                "result": {"content": [{"type": "text", "text": text}], "isError": failed}}
    return _error(msg_id, -32601, f"Method not found: {method}")


def handle_text(store: Store, raw: str, **kw) -> str | None:
    """글 한 덩이(요청 하나나 묶음) → 답 글. 답할 것이 없으면 None."""
    try:
        data = json.loads(raw)
    except ValueError:
        return json.dumps(_error(None, -32700, "Parse error"))
    if isinstance(data, list):
        answers = [a for a in (handle(store, item, **kw) for item in data) if a is not None]
        return json.dumps(answers, ensure_ascii=False) if answers else None
    answer = handle(store, data, **kw)
    return json.dumps(answer, ensure_ascii=False) if answer is not None else None


# ════════════════════════════════════════════════ 두 가지 길
def serve_stdio(store: Store, stdin=None, stdout=None) -> int:
    """내 PC 의 Claude 앱·Claude Code 용. 한 줄에 요청 하나."""
    import sys
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    for line in stdin:
        if not line.strip():
            continue
        answer = handle_text(store, line)
        if answer is not None:
            stdout.write(answer + "\n")
            stdout.flush()
    return 0


MIN_TOKEN = 24


def check_token(token: str) -> str:
    token = (token or "").strip()
    if len(token) < MIN_TOKEN:
        raise DoorError(f"`ROUTINE_HUB_MCP_TOKEN` 이 없거나 너무 짧습니다({MIN_TOKEN}자 이상). "
                        "주소를 아는 사람은 누구나 루틴을 만들 수 있으므로 열쇠 없이는 문을 열지 않습니다")
    return token


def make_http_handler(store_path, token: str = "", hook_token: str = ""):
    """웹으로 여는 문 둘.

    * Claude 연결 문 — `/mcp/<열쇠>` 나 `Authorization: Bearer <열쇠>`
    * PC 문(Aside·확장 프로그램) — `/hook/<다른 열쇠>/…`

    열쇠가 든 문만 열린다. 둘은 **다른 열쇠**여야 한다 — PC 문 열쇠로 루틴을 만들 수 없게.
    """
    import hmac
    import html as _html
    from http.server import BaseHTTPRequestHandler

    from . import hook

    token = check_token(token) if token or not hook_token else ""
    hook_token = check_token(hook_token) if hook_token else ""
    if token and hook_token and token == hook_token:
        raise DoorError("Claude 연결 문과 PC 문의 열쇠는 서로 달라야 합니다")

    class Handler(BaseHTTPRequestHandler):
        server_version = "routine-hub"

        def log_message(self, *args):            # 주소에 열쇠가 들어 있어 접속 기록을 남기지 않는다
            pass

        def _allowed(self) -> bool:
            if not token:
                return False
            path = self.path.split("?")[0].rstrip("/")
            given = path.removeprefix("/mcp/") if path.startswith("/mcp/") else ""
            bearer = self.headers.get("Authorization", "").removeprefix("Bearer ").strip()
            return any(g and hmac.compare_digest(g.encode(), token.encode()) for g in (given, bearer)) \
                and (path == "/mcp" or path.startswith("/mcp/"))

        def _hook(self) -> str | None:
            """PC 문이면 열쇠 뒤의 낱말(queue, published …). 아니거나 열쇠가 틀리면 None."""
            parts = self.path.split("?")[0].strip("/").split("/")
            if not hook_token or len(parts) != 3 or parts[0] != "hook":
                return None
            return parts[2] if hmac.compare_digest(parts[1].encode(), hook_token.encode()) else None

        def _send(self, status: int, body: str = "", kind: str = "application/json; charset=utf-8") -> None:
            data = body.encode("utf-8")
            self.send_response(status)
            if data:
                self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")     # 주소에 열쇠가 있어 밖으로 새지 않게
            self.end_headers()
            self.wfile.write(data)

        def _read(self) -> bytes | None:
            length = int(self.headers.get("Content-Length") or 0)
            if length > 1_000_000:
                self._send(413)
                return None
            return self.rfile.read(length)

        def do_POST(self):
            what = self._hook()
            if what is not None:
                raw = self._read()
                if raw is None:
                    return None
                kind = self.headers.get("Content-Type", "")
                try:
                    data = hook.read_body(raw, kind)
                except StoreError as exc:
                    return self._send(400, str(exc), "text/plain; charset=utf-8")
                status, out_kind, body = hook.handle(Store(store_path), "POST", what, data)
                if status == 200 and "json" not in kind:           # 폼으로 온 것(사람·브라우저 AI)은 쪽지로 돌려보낸다
                    page = (f"<!doctype html><meta charset=utf-8><p>{_html.escape(body.splitlines()[0])}</p>"
                            f"<p><a href='/hook/{hook_token}/queue'>남은 할 일 보기</a></p>")
                    return self._send(200, page, "text/html; charset=utf-8")
                return self._send(status, body, out_kind)
            if not self._allowed():
                return self._send(404)             # 문이 있는지조차 알려 주지 않는다
            raw = self._read()
            if raw is None:
                return None
            answer = handle_text(Store(store_path), raw.decode("utf-8", "replace"))
            return self._send(200, answer) if answer is not None else self._send(202)

        def do_GET(self):
            what = self._hook()
            if what is not None:
                status, kind, body = hook.handle(Store(store_path), "GET", what, base=f"/hook/{hook_token}")
                return self._send(status, body, kind)
            self._send(405 if self._allowed() else 404)

        do_DELETE = do_GET

    return Handler


def serve_http(store: Store, token: str, host: str = "127.0.0.1", port: int = 8765, hook_token: str = "") -> int:
    from http.server import ThreadingHTTPServer
    server = ThreadingHTTPServer((host, port), make_http_handler(store.path, token, hook_token))
    if token:
        print(f"Claude 연결 문이 열렸습니다 — http://{host}:{port}/mcp/<열쇠>", flush=True)
    if hook_token:
        print(f"PC 문이 열렸습니다 — http://{host}:{port}/hook/<열쇠>/queue", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0
