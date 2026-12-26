"""통합 대시보드(클라우드) 위에 17번의 문 둘을 얹는다.

Cloud Run 은 포트가 하나라 `python cli.py serve` 를 따로 띄울 수 없다. 그래서 대시보드가 켜질 때
이 `mount(app)` 을 불러 같은 주소 아래에 문을 단다.

* `POST /mcp/<열쇠>` · `POST /mcp`(Bearer)   Claude 연결 문 (`ROUTINE_HUB_MCP_TOKEN`)
* `GET·POST /hook/<열쇠>/<무엇>`             PC 문과 깨우기 (`ROUTINE_HUB_HOOK_TOKEN`)

이 길은 대시보드 접속 코드를 묻지 않는다 — 대신 **여기서 열쇠를 본다.** 열쇠가 없거나 짧거나,
두 열쇠가 같으면 문은 닫혀 있다(404). 열쇠가 든 주소라 접속 기록·캐시에 남지 않게 한다.
"""

from __future__ import annotations

import hashlib
import asyncio
import hmac
import html
import json
import os
import re
import time
from collections import deque

from fastapi import Request                      # 이 모듈은 통합 대시보드만 부른다(그쪽에 fastapi 가 있다)
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from . import aside, door, hook, keep, space
from .store import Store, StoreError

OPEN_PREFIXES = ("/mcp", "/hook/")
MAX_BODY = 1_000_000
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex"}


def tokens() -> tuple[str, str]:
    """(Claude 문 열쇠, PC 문 열쇠). 쓸 수 없는 열쇠는 빈 글자 — 그 문은 안 열린다."""
    mcp = (os.environ.get("ROUTINE_HUB_MCP_TOKEN") or "").strip()
    pc = (os.environ.get("ROUTINE_HUB_HOOK_TOKEN") or "").strip()
    mcp = mcp if len(mcp) >= door.MIN_TOKEN else ""
    pc = pc if len(pc) >= door.MIN_TOKEN else ""
    if mcp and pc and mcp == pc:
        return "", ""                     # 같은 열쇠면 둘 다 닫는다
    return mcp, pc


def door_for(key_id: int) -> str:
    """운영자·고객 작업 공간의 PC 문 열쇠. 서버의 PC 문 열쇠에서 만들어 낸다 — 장부에는 적어 두지 않는다.

    사람마다 다르고, 한 사람의 열쇠로 남의 것을 알아낼 수 없다. 서버의 열쇠를 바꾸면 모두 함께 바뀐다.
    """
    pc = tokens()[1]
    if not pc or not key_id:
        return ""
    store = space.store_by_key(int(key_id))
    return _made(pc, int(key_id), _gen(store) if store else 0)


def _gen(store: Store) -> int:
    try:
        return int(store.settings()["door_gen"] or 0)
    except ValueError:
        return 0


def _made(pc: str, key_id: int, gen: int) -> str:
    made = hmac.new(pc.encode(), f"routine-hub pc door {key_id} {gen}".encode(), hashlib.sha256).hexdigest()[:40]
    return f"w{key_id}-{made}"


def owner_door() -> str:
    """사장님 작업 공간의 PC 문 열쇠. 한 번도 새로 만들지 않았으면 서버의 열쇠 그대로, 새로 만들었으면 만들어 낸 것."""
    pc = tokens()[1]
    if not pc:
        return ""
    gen = _gen(Store())
    return _made(pc, 0, gen) if gen else pc


def new_door(store: Store) -> None:
    """열쇠를 새로 만든다 — 지금까지의 주소는 그 순간부터 열리지 않는다."""
    store.set_setting("door_gen", str(_gen(store) + 1))


_hits: dict[str, deque] = {}


def too_fast(key: str, now: float | None = None) -> bool:
    """열쇠 하나가 1분에 60번을 넘었는가."""
    now = time.monotonic() if now is None else now
    seen = _hits.setdefault(hashlib.sha256(key.encode()).hexdigest()[:16], deque())
    while seen and now - seen[0] > 60:
        seen.popleft()
    if len(seen) >= aside.RATE_PER_MINUTE:
        return True
    seen.append(now)
    if len(_hits) > 2000:
        _hits.clear()
    return False


def store_for(key: str) -> Store | None:
    """PC 문 열쇠 → 그 열쇠가 여는 장부. 맞는 것이 없으면 None(문이 없는 것처럼 답한다)."""
    found = re.fullmatch(r"w(\d{1,9})-[0-9a-f]{40}", key or "")
    if not found:
        return Store() if _same(key, owner_door()) else None
    if int(found.group(1)) == 0:
        return Store() if _same(key, owner_door()) else None
    if not _same(key, door_for(int(found.group(1)))):
        return None
    return space.store_by_key(int(found.group(1)))


def _saved(store: Store) -> None:
    keep.save(store.path)
    if store.pool:
        keep.save(store.pool.path)


def _same(given: str, token: str) -> bool:
    return bool(token and given) and hmac.compare_digest(given.encode(), token.encode())


def mount(app) -> None:
    keep.restore_all()
    from .seed import seed
    seed(Store())                         # 받아 온 것이 없을 때(처음)만 예시를 넣는다
    from . import site
    site.register(app)                    # 새 화면: /routine/… (사장님) · /c/routine-hub/app/… (운영자·고객)

    def reply(status: int, body: str = "", kind: str = "application/json; charset=utf-8") -> Response:
        return Response(content=body, status_code=status, media_type=kind if body else None, headers=HEADERS)

    async def body_of(request: Request) -> bytes | None:
        if int(request.headers.get("content-length") or 0) > MAX_BODY:
            return None
        raw = await request.body()
        return None if len(raw) > MAX_BODY else raw

    def mcp_answer(raw: bytes) -> Response:
        answer = door.handle_text(Store(), raw.decode("utf-8", "replace"))
        keep.save()
        return reply(200, answer) if answer is not None else reply(202)

    @app.post("/mcp/{key}", include_in_schema=False)
    async def mcp_by_path(key: str, request: Request):
        if not _same(key, tokens()[0]):
            return reply(404)
        raw = await body_of(request)
        if raw is None:
            return reply(413)
        return await run_in_threadpool(mcp_answer, raw)

    @app.post("/mcp", include_in_schema=False)
    async def mcp_by_header(request: Request):
        given = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
        if not _same(given, tokens()[0]):
            return reply(404)
        raw = await body_of(request)
        if raw is None:
            return reply(413)
        return await run_in_threadpool(mcp_answer, raw)

    def api_do(store: Store, method: str, rest: str, raw: bytes, kind: str, query: dict, base: str = "") -> Response:
        try:
            data = hook.read_body(raw, kind) if raw else {}
        except StoreError as exc:
            return reply(400, json.dumps({"error": str(exc), "hint": "본문은 JSON {…} 으로 보내세요"}, ensure_ascii=False))
        status, body = aside.handle(store, method, rest, data, query, base)
        if method != "GET" or rest.startswith(("jobs", "wait", "sync")):
            _saved(store)
        return reply(status, json.dumps(body, ensure_ascii=False))

    def _root(request: Request) -> str:
        host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
        proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
        return f"{proto}://{host}" if host else ""

    waiting = {"n": 0}

    async def aside_wait(store: Store, query: dict, request: Request | None = None) -> Response:
        """붙어서 기다리기. 기다리는 동안 일하는 실(thread)을 잡지 않는다 — 여러 곳이 붙어 있어도 화면이 느려지지 않는다."""
        def out(status: int, body: dict) -> Response:
            return reply(status, json.dumps(body, ensure_ascii=False))
        async def gone() -> bool:
            return request is not None and await request.is_disconnected()
        await run_in_threadpool(store.saw_worker, str(query.get("worker") or ""))   # 붙은 순간부터 «다리 연결됨»
        if str(query.get("fresh") or "") in ("1", "true"):     # 다리가 방금 켜졌다 — 잃어버린 임대를 대기열로 돌린다
            await run_in_threadpool(store.release_lost, str(query.get("worker") or ""))
        try:
            limit = aside.wait_limit(query)
        except aside.Oops as oops:
            return out(oops.status, {"error": oops.error, "hint": oops.hint})
        if waiting["n"] >= aside.WAIT_ROOM:
            limit = 0                                          # 자리가 찼으면 기다리지 않고 지금 것만 답한다
        waiting["n"] += 1
        try:
            until = time.monotonic() + limit
            while True:
                if await gone():
                    return reply(204)                          # 다리가 끊겼다 — 받을 곳이 없으니 일을 맡기지 않는다
                found = await run_in_threadpool(aside.wait_look, store, query, time.monotonic() >= until)
                if found is not None:
                    if found.get("claimed") and await gone():  # 맡기는 사이에 끊겼다 — 도로 대기열에
                        await run_in_threadpool(store.unclaim, [j["id"] for j in found["claimed"]])
                        return reply(204)
                    await run_in_threadpool(_saved, store)
                    return out(200, found)
                await asyncio.sleep(aside.WAIT_STEP)
        finally:
            waiting["n"] -= 1

    @app.api_route("/hook/{key}/api/{rest:path}", methods=["GET", "POST", "PATCH", "DELETE"], include_in_schema=False)
    async def aside_api(key: str, rest: str, request: Request):
        store = store_for(key)
        if store is None:
            return reply(404)                                  # 열쇠가 틀리면 문이 없는 것처럼
        if too_fast(key):
            return reply(429, json.dumps({"error": "요청이 너무 잦습니다(1분에 60번까지)",
                                          "hint": "일이 없을 때는 api/wait?timeout=25&claim=1 로 붙어서 기다리세요. 1분 뒤 다시 하세요"}, ensure_ascii=False))
        if request.method == "GET" and rest.strip("/") == "wait":
            return await aside_wait(store, dict(request.query_params), request)
        raw = await body_of(request)
        if raw is None:
            return reply(413)
        return await run_in_threadpool(api_do, store, request.method, rest, raw,
                                       request.headers.get("content-type", "application/json") or "application/json",
                                       dict(request.query_params), f"{_root(request)}/hook/{key}/api")

    @app.get("/hook/{key}/{what}", include_in_schema=False)
    def hook_get(key: str, what: str):
        store = store_for(key)
        if store is None:
            return reply(404)
        status, kind, body = hook.handle(store, "GET", what, base=f"/hook/{key}")
        if what in ("queue", "queue.json"):
            _saved(store)                 # 다녀간 때를 남긴다
        return reply(status, body, kind)

    def hook_do(store: Store, what: str, raw: bytes, kind: str, token: str) -> Response:
        try:
            data = hook.read_body(raw, kind)
        except StoreError as exc:
            return reply(400, str(exc), "text/plain; charset=utf-8")
        status, out_kind, body = hook.handle(store, "POST", what, data)
        _saved(store)
        if status == 200 and "json" not in kind and what != "tick":    # 폼(사람·브라우저 AI)에는 쪽지로 답한다
            first = html.escape((body.splitlines() or [""])[0])
            page = (f"<!doctype html><meta charset=utf-8><p>{first}</p>"
                    f"<p><a href='/hook/{token}/queue'>남은 할 일 보기</a></p>")
            return reply(200, page, "text/html; charset=utf-8")
        return reply(status, body, out_kind)

    @app.post("/hook/{key}/{what}", include_in_schema=False)
    async def hook_post(key: str, what: str, request: Request):
        store = store_for(key)
        if store is None:
            return reply(404)
        raw = await body_of(request)
        if raw is None:
            return reply(413)
        return await run_in_threadpool(hook_do, store, what, raw, request.headers.get("content-type", ""), key)
