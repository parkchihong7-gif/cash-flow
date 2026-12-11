"""텔레그램 — 알림을 보내고, 휴대폰에서 온 한 줄 명령을 받는다. 공식 Bot API 만 쓴다.

* 봇 토큰은 **환경변수 `TELEGRAM_BOT_TOKEN`** 에서만 읽는다. 저장소·기록·오류 문구에 남기지 않는다.
* **정해 둔 대화방 하나**하고만 말한다. 다른 사람이 봇에게 말을 걸어도 아무 일도 하지 않는다.
* 승인은 텔레그램으로 받지 않는다. 본문을 보고 이름을 적는 일은 화면에서 한다.
* 알림이 안 가도 루틴은 멈추지 않는다. `send` 는 실패해도 조용히 False 만 돌려준다.
* 받는 쪽은 webhook 이 아니라 **물어보기(getUpdates)** 다 — 서버 주소를 텔레그램에 알릴 필요가 없다.
  깨우기(1분)마다 한 번 물어보므로 답이 1분쯤 늦을 수 있다.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

API = "https://api.telegram.org"
ENV = "TELEGRAM_BOT_TOKEN"
MAX_TEXT = 3500

HELP = ("쓸 수 있는 말\n"
        "/상태 — 요약\n/루틴 — 루틴 목록\n/돌려 3 — 3번 루틴을 지금\n/켜 3 · /꺼 3 — 루틴 켜고 끄기\n"
        "/승인함 — 승인 기다리는 것(보기만)\n/할일 — PC 할 일·발행 대기 건수\n"
        "그 밖의 글 — 담당 AI 에게 한 줄 명령으로 보냅니다\n"
        "승인은 화면의 승인함에서만 합니다.")


def _http(method: str, url: str, headers: dict, body: bytes | None) -> tuple[int, str]:
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, OSError):
        return 0, ""


def _call(method: str, payload: dict, transport=None) -> dict | None:
    token = os.environ.get(ENV, "").strip()
    if not token:
        return None
    status, text = (transport or _http)("POST", f"{API}/bot{token}/{method}",
                                        {"content-type": "application/json"},
                                        json.dumps(payload).encode("utf-8"))
    if status != 200:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if data.get("ok") else None


def ready(store) -> str:
    """보낼 수 있는가. 못 보내면 까닭, 되면 빈 문자열."""
    if not os.environ.get(ENV, "").strip():
        return f"서버에 `{ENV}` 이 없습니다. 봇 토큰을 서버 비밀 저장소에 넣어 주세요"
    if not store.settings().get("telegram_chat"):
        return "대화방 번호가 비어 있습니다. 봇에게 /start 를 보낸 뒤 [깨우기] 를 누르면 번호를 알려 줍니다"
    return ""


def send(store, text: str, transport=None) -> bool:
    """정해 둔 대화방으로 한 줄. 실패해도 예외를 내지 않는다."""
    try:
        chat = store.settings().get("telegram_chat") or ""
        if not chat or not text:
            return False
        return _call("sendMessage", {"chat_id": chat, "text": text[:MAX_TEXT],
                                     "disable_web_page_preview": True}, transport) is not None
    except Exception:
        return False


def poll(store, transport=None, *, ai_transport=None, fetcher=None) -> int:
    """새로 온 말을 읽고 답한다. 처리한 말의 수를 돌려준다."""
    if not os.environ.get(ENV, "").strip():
        return 0
    try:
        offset = int(store.settings().get("telegram_offset") or 0)
    except ValueError:
        offset = 0
    data = _call("getUpdates", {"offset": offset, "timeout": 0, "allowed_updates": ["message"]}, transport)
    if not data:
        return 0
    chat = str(store.settings().get("telegram_chat") or "")
    handled = 0
    for update in data.get("result", []):
        store.set_setting("telegram_offset", str(int(update.get("update_id", 0)) + 1))   # 먼저 넘긴다 — 같은 말을 두 번 하지 않게
        message = update.get("message") or {}
        sender = str((message.get("chat") or {}).get("id") or "")
        text = (message.get("text") or "").strip()
        if not sender or not text:
            continue
        if not chat:
            if text.startswith("/start"):        # 아직 주인이 없을 때만: 자기 방 번호를 알려 준다. 일은 하지 않는다
                _call("sendMessage", {"chat_id": sender, "text":
                                      f"이 대화방 번호는 {sender} 입니다. 대시보드의 Claude·Duet·Aside 탭 → "
                                      "텔레그램에 이 번호를 적으면 연결됩니다."}, transport)
            continue
        if sender != chat:
            continue                             # 모르는 사람. 답도 하지 않는다
        try:
            reply = _answer(store, text, ai_transport=ai_transport, fetcher=fetcher)
        except Exception as exc:
            reply = f"하지 못했습니다 — {exc}" if isinstance(exc, ValueError) else \
                f"하지 못했습니다 ({type(exc).__name__})"
        send(store, reply, transport)
        handled += 1
    return handled


def _answer(store, text: str, *, ai_transport=None, fetcher=None) -> str:
    from . import door, runner                   # 서로 부르는 사이라 여기서 들인다

    word, _, rest = text.partition(" ")
    word, rest = word.split("@")[0].lower(), rest.strip()
    if word in ("/start", "/help", "/도움", "/도움말"):
        return HELP
    if word in ("/상태", "/status"):
        return door.call(store, "hub_status")
    if word in ("/루틴", "/routines"):
        return door.call(store, "routine_list")
    if word in ("/승인함", "/approvals"):
        return door.call(store, "approval_list")
    if word in ("/할일", "/todo"):
        c = store.counts()
        return f"PC 할 일 {c['pc']}건 · 발행 대기 {c['queue']}건 · 승인 기다림 {c['waiting']}건"
    if word in ("/돌려", "/run", "/켜", "/on", "/꺼", "/off"):
        if not rest.isdigit():
            return "루틴 번호를 함께 적어 주세요. 예: /돌려 3"
        if word in ("/돌려", "/run"):
            return runner.run_routine(store, int(rest), source="텔레그램", transport=ai_transport,
                                      fetcher=fetcher)["message"]
        return door.call(store, "routine_switch", {"id": int(rest), "on": word in ("/켜", "/on")})
    if word.startswith("/"):
        return "모르는 말입니다.\n\n" + HELP
    out = runner.run_command(store, text, "단순 정보 확인", source="텔레그램", transport=ai_transport,
                             fetcher=fetcher)
    return door._with_result(store, out)
