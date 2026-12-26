"""새 화면의 주소·들어오는 사람 확인·버튼 동작.

두 길
-----
* `/routine/…`               사장님. 통합 대시보드의 접속 코드가 이미 지키는 길이다(열린 길이 아니다).
* `/c/routine-hub/app/…`     운영자·고객. 문(`/c/routine-hub`)에서 키로 들어온 사람만. 여기서 세션을 다시 본다.

누가 들어왔는지에 따라 **여는 장부가 다르다**(space.open_store). 화면에서 숨기는 것과 별개로,
동작마다 여기서 권한을 다시 본다 — 고객이 주소를 손으로 쳐도 AI 연결·한도는 못 건드린다.
"""

from __future__ import annotations

import os
import re
import sqlite3
import threading
from urllib.parse import quote

from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from . import aside, assets, keep, notify, runner, space, views, web
from .catalog import BRANDS, WHEN, task_chip
from .space import CLIENT, OPERATOR, OWNER, Who
from .store import MEMBER_PRESETS, USAGE_PRESETS, Store, StoreError
from .tasks import STEP_NAMES, TASK_NAMES, WATCH

PROGRAM = "routine-hub"
OWNER_BASE = "/routine"
DOOR_BASE = f"/c/{PROGRAM}/app"
DOOR_COOKIE = "ckey_routine_hub"
PREVIEW_COOKIE = "hub_preview"
NO_STORE = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex"}

#: 고객도 할 수 있는 동작. 나머지는 사장님·운영자만.
CLIENT_ACTIONS = {"command", "fav_delete", "page_forget", "routine_new", "routine_toggle", "routine_run", "routine_pc",
                  "routine_delete", "decide", "published", "onboard_done",
                  "aside_answer", "aside_undo", "routine_restore", "door_new"}
OWNER_ACTIONS = {"telegram", "tick", "call_hook"}


class Denied(Exception):
    """들어올 수 없음. 문으로 돌려보낸다."""


# ════════════════════════════════════════════════ 누구인가
def door_who(db_path: str, token: str) -> Who:
    """문 쿠키의 세션이 살아 있는지 보고, 그 사람(1차키)의 역할을 돌려준다."""
    from core.keyauth import KeyAuth
    if not token:
        raise Denied("로그인이 필요합니다")
    alive, why = KeyAuth(db_path).check_session(token)
    if not alive:
        raise Denied(why)
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute("SELECT k.id AS id, k.parent_id AS parent_id, k.program_id AS program_id "
                           "FROM auth_sessions s JOIN auth_keys k ON k.id = s.key_id WHERE s.token=?",
                           (token,)).fetchone()
    finally:
        conn.close()
    if row is None or row["program_id"] not in ("", PROGRAM):
        raise Denied("이 프로그램의 키가 아닙니다")
    try:
        return space.who_from_key(db_path, row["parent_id"] or row["id"])
    except LookupError as exc:
        raise Denied(str(exc)) from None


def customers_of(db_path: str, who: Who) -> list[tuple[int, str]]:
    """내가 키를 준 고객들 [(1차키 번호, 이름)]. 사장님은 직접 준 고객, 운영자는 자기가 준 고객."""
    if not who.can_manage:
        return []
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        sql = ("SELECT id, holder_name FROM auth_keys WHERE kind='primary' AND role='client' "
               "AND program_id IN ('', ?) AND ")
        if who.role == OWNER:
            rows = conn.execute(sql + "(issued_by IS NULL OR issued_by NOT IN "
                                "(SELECT id FROM auth_keys WHERE role='admin')) ORDER BY id", (PROGRAM,))
        else:
            rows = conn.execute(sql + "issued_by=? ORDER BY id", (PROGRAM, who.key_id))
        return [(r["id"], r["holder_name"] or "") for r in rows]
    except sqlite3.Error:
        return []
    finally:
        conn.close()


# ════════════════════════════════════════════════ 동작
def _on(value) -> bool:
    return str(value or "").lower() in ("1", "true", "on", "yes")


def _id(form: dict, key: str = "id") -> int:
    raw = str(form.get(key) or "").strip()
    if not raw.isdigit():
        raise StoreError("무엇을 고를지 알 수 없습니다. 화면을 새로 열어 다시 해 주세요")
    return int(raw)


def _num(form: dict, key: str, label: str, low: int = 0, high: int = 1_000_000) -> int:
    raw = str(form.get(key) or "0").strip()
    if not raw.isdigit() or not low <= int(raw) <= high:
        raise StoreError(f"{label} 은(는) {low}~{high} 사이 숫자로 적어 주세요")
    return int(raw)


def _result(out: dict) -> str:
    return ("error=" if out.get("status") == "failed" else "saved=") + str(out.get("message") or "")


def _tasks(form: dict) -> list[str]:
    return [t for t in TASK_NAMES if _on(form.get(f"task_{t}"))]


def _fresh(store: Store) -> Store:
    """뒤에서 돌릴 때 쓸 같은 장부(연결을 새로 연다)."""
    return Store(store.path, pool=store.pool, member=store.member)


def act(who: Who, store: Store, action: str, form: dict, customers: list | None = None) -> str:
    """버튼 하나. 'saved=…' 이나 'error=…' 를 돌려준다."""
    if action not in CLIENT_ACTIONS and not who.can_manage:
        return "error=이 작업은 할 수 없습니다"
    if action in OWNER_ACTIONS and who.role != OWNER:
        return "error=이 작업은 할 수 없습니다"
    try:
        return _act(who, store, action, form, customers or [])
    except StoreError as exc:
        return f"error={exc}"
    finally:
        keep.save(store.path)
        if store.pool:
            keep.save(store.pool.path)


def _act(who: Who, store: Store, action: str, form: dict, customers: list) -> str:  # noqa: C901
    # ── 명령
    if action == "command":
        text = str(form.get("text") or "").strip()
        task = str(form.get("task") or "")
        task = task if task in TASK_NAMES else "단순 정보 확인"
        chosen = str(form.get("provider") or "") if who.can_manage else ""
        if _on(form.get("fav")):
            store.add_favorite(text, task)
            return "saved=자주 쓰는 명령에 넣었습니다"
        if not store.has_ready_ai():                     # 예시 AI 로 헛되이 실패하지 않게
            raise StoreError("먼저 AI 를 연결해 주세요. «연결» 에서 [연결] 한 번이면 됩니다" if who.can_manage
                             else "아직 쓸 수 있는 AI 가 없어요. 이용 권한을 주신 분께 알려 주세요")
        mode = str(form.get("web") or "")
        if mode in runner.WEB_MODES:
            ask = text
            for url in web.find_urls(text):
                ask = ask.replace(url, " ")
            return _result(runner.web_command(store, mode, text, " ".join(ask.split()), chosen))
        thread = str(form.get("thread") or "")
        if thread and not store.thread_jobs(thread, 1):
            thread = ""                                       # 모르는 대화 번호는 새 대화로
        return _result(runner.run_command(store, text, task, chosen, thread=thread))
    if action == "fav_delete":
        store.delete_favorite(_id(form))
        return "saved=지웠습니다"
    if action == "page_forget":
        store.forget_page(str(form.get("url") or ""))
        return "saved=지켜보는 목록에서 뺐습니다"

    # ── 루틴
    if action == "routine_new":
        when = str(form.get("when") or "morning")
        if when == "custom":
            cadence, at = str(form.get("cadence") or "daily"), str(form.get("at") or "")
        else:
            _, cadence, at = WHEN.get(when, WHEN["morning"])
        steps = [{"task": str(form.get(f"step{n}") or ""), "prompt": str(form.get(f"prompt{n}") or "").strip(),
                  "provider": ""} for n in range(3)]
        steps = [s for s in steps if s["task"] in STEP_NAMES]
        for s in steps:
            if s["task"] == WATCH and not web.find_urls(s["prompt"]):
                raise StoreError(f"«{WATCH}» 단계에 지켜볼 주소를 적어 주세요 (https:// 로 시작)")
        store.add_routine(str(form.get("name") or ""), cadence=cadence, at=at, steps=steps, needs_approval=True)
        return "saved=루틴을 만들었습니다. ▶ 를 누르면 지금 한 번 돌려 볼 수 있습니다"
    if action == "routine_pc":
        store.update_routine(_id(form), worker=str(form.get("worker") or ""), timeout_min=str(form.get("timeout_min") or "0"))
        return "saved=실행 PC 와 제한 시간을 저장했습니다"
    if action == "routine_toggle":
        return "saved=" + ("루틴을 켰습니다" if store.toggle_routine(_id(form)) else "루틴을 껐습니다")
    if action == "routine_delete":
        return f"saved=«{store.delete_routine(_id(form))}» 을 지웠습니다. 지난 기록은 남습니다"
    if action == "routine_run":
        rid = _id(form)
        routine = store.routine(rid)
        if store.is_running(rid):
            raise StoreError(f"«{routine['name']}» 은 이미 도는 중입니다")
        blocked = store.member_blocked()
        if blocked:
            raise StoreError(blocked)
        if os.environ.get("ROUTINE_HUB_SYNC"):
            return _result(runner.run_routine(store, rid, source="화면"))

        def later():
            mine = _fresh(store)
            runner.run_routine(mine, rid, source="화면")
            keep.save(mine.path)
            if mine.pool:
                keep.save(mine.pool.path)
        threading.Thread(target=later, daemon=True).start()
        return f"saved=«{routine['name']}» 을 돌리기 시작했습니다. 끝나면 기록에 나옵니다"

    # ── 승인·발행
    if action == "decide":
        by = str(form.get("by") or "").strip() or store.settings()["approver"]
        if not by:
            raise StoreError("확인하는 사람 이름을 적어 주세요. 처음 한 번만 적으면 기억합니다")
        store.set_setting("approver", by[:40])
        if str(form.get("many") or "") == "approve":
            ids = [int(k[5:]) for k, v in form.items() if k.startswith("pick_") and k[5:].isdigit() and _on(v)]
            if not ids:
                raise StoreError("승인할 것을 골라 주세요")
            for approval_id in ids:
                store.decide(approval_id, approve=True, by=by)
            return f"saved={len(ids)}건을 승인했습니다. «발행 대기» 로 옮겼습니다"
        what, _, raw = str(form.get("one") or "").partition(":")
        if not raw.isdigit() or what not in ("approve", "reject", "redo"):
            raise StoreError("무엇을 할지 알 수 없습니다. 다시 눌러 주세요")
        approval_id = int(raw)
        if what == "redo":
            note = str(form.get(f"note_{approval_id}") or "").strip()
            if not note:
                raise StoreError("무엇을 고칠지 한 줄 적어 주세요")
            out = runner.redo(store, approval_id, note, by=by)
            return ("saved=" if out["status"] == "ok" else "error=") + out["message"]
        store.decide(approval_id, approve=what == "approve", by=by)
        return "saved=" + ("승인했습니다. «발행 대기» 로 옮겼습니다" if what == "approve" else "버렸습니다")
    if action == "published":
        store.mark_published(_id(form))
        return "saved=«올렸어요» 로 표시했습니다"
    if action == "aside_answer":
        store.answer_job(_id(form), str(form.get("answer") or form.get("pick") or ""))
        return "saved=답을 보냈어요. Aside 가 이어서 합니다"
    if action == "aside_undo":
        return f"saved=되돌렸습니다 — {store.undo_change(_id(form))}"
    if action == "routine_restore":
        return f"saved=«{store.restore_routine(_id(form))}» 을 되살렸습니다"
    if action == "door_new":
        from . import mount
        mount.new_door(store)
        return ("saved=열쇠를 새로 만들었습니다. 지금까지의 주소는 더 열리지 않습니다 — "
                "연결 화면에서 새 주소를 복사해 다리 설정에 다시 넣어 주세요")
    if action == "bridge_set":
        many, minutes = str(form.get("max") or "1"), str(form.get("timeout") or "10")
        quiet = str(form.get("quiet") or "").strip().replace(" ", "").replace("~", "-").replace("시", "")
        if many not in views.BRIDGE_MAX or minutes not in views.BRIDGE_MINUTES:
            raise StoreError("동시에 몇 건·제한 시간은 보기 중에서 골라 주세요")
        if quiet and not aside.quiet_hours(quiet):
            raise StoreError("조용한 시간은 «02-07» 처럼 시작-끝 시(0~23)로 적어 주세요. 비우면 쓰지 않습니다")
        for key, value in (("bridge_max", many), ("bridge_timeout", minutes), ("bridge_quiet", quiet)):
            store.set_setting(key, value)
        return "saved=다리 설정을 저장했습니다. 다리가 다음에 붙을 때부터 따릅니다"
    if action == "aside_wake":
        on = store.settings()["aside_wake"] != "1"
        store.set_setting("aside_wake", "1" if on else "0")
        return "saved=Aside 깨우기 일정(선택 기능)을 " + ("켰습니다" if on else "껐습니다")
    if action == "call_hook":
        url = str(form.get("url") or "").strip()
        if url and not re.match(r"^https://[A-Za-z0-9.-]+\.[A-Za-z]{2,}(/[^\s]*)?$", url):
            raise StoreError("알림 주소는 https:// 로 시작하는 바깥 주소여야 합니다. 비우면 보내지 않습니다")
        store.set_setting("call_hook", url)
        return "saved=" + ("호출 알림 주소를 저장했습니다" if url else "호출 알림을 껐습니다(주소 비움)")
    if action == "aside_interval":
        minutes = str(form.get("minutes") or "")
        if minutes not in views.ASIDE_EVERY:
            raise StoreError("1·2·5·10·30분 중에서 골라 주세요")
        store.set_setting("aside_interval", minutes)
        return f"saved=Aside 가 {minutes}분마다 오는 것으로 맞췄습니다. Aside 의 문 지기 루틴도 {minutes}분마다로 맞춰 주세요"
    if action == "gap_done":
        store.close_gap(_id(form))
        return "saved=«처리됨» 으로 표시했습니다"
    if action == "onboard_done":
        store.set_setting("onboard_done", "1")
        return "saved=안내를 닫았습니다"
    if action == "pc_job":
        out = runner.pc_done(store, _id(form), str(form.get("result") or ""), ok=str(form.get("what")) != "failed")
        return "saved=" + out["message"]

    # ── 연결 (사장님·운영자)
    if action == "connect":
        if not store.server_ai():
            raise StoreError("서버는 AI 회사를 직접 부르지 않게 해 두었습니다. 내 PC 의 Aside 로 연결해 주세요")
        if _on(form.get("clear_examples")):
            store.clear_examples()
        out = runner.connect(store, str(form.get("brand") or ""), str(form.get("code") or ""),
                             name=str(form.get("name") or ""), base_url=str(form.get("base_url") or ""),
                             api_kind=str(form.get("api_kind") or ""))
        if not out["ok"]:
            return (f"saved={out['name']} 의 연결 코드는 보관했어요\n"
                    f"warn={out['name']} 연결이 아직 안 됐어요 — {out['message']}")
        tasks = out["tasks"]
        if tasks:
            words = "·".join(task_chip(t).split(" ", 1)[1] for t in tasks)
            best = [t for t in BRANDS[str(form.get("brand"))].tasks if t in tasks]      # 그 회사가 잘하는 일을 먼저 권한다
            return f"saved={out['name']} 연결됐어요. 지금부터 {words}에 쓰입니다\ntry={(best or tasks)[0]}"
        return f"saved={out['name']} 연결됐어요. 다른 AI 가 막히면 대신 일합니다\ntry=단순 정보 확인"
    if action == "connect_pc":
        if store.server_ai() and who.role != OWNER:
            raise StoreError("구독 계정 연결은 사장님 작업 공간에서만 됩니다")
        out = runner.connect_pc(store, str(form.get("brand") or ""))
        if str(form.get("brand")) == "aside":
            return "saved=연결했어요. 이제 아래 문구를 복사해 Aside 에 루틴으로 붙여 넣으면 끝입니다"
        return (f"saved={out['name']} 을(를) 내 PC 의 Aside 로 연결했어요. Aside 가 한 번 다녀가면 «연결됨» 으로 바뀝니다")
    if action == "provider_check":
        out = runner.check_provider(store, _id(form))
        return ("saved=" if out["ok"] else "error=") + out["message"]
    if action == "provider_toggle":
        return "saved=" + ("켰습니다" if store.toggle_provider(_id(form)) else "껐습니다. 이 AI 에게는 일이 가지 않습니다")
    if action == "provider_delete":
        return f"saved=«{store.delete_provider(_id(form))}» 연결을 지웠습니다"
    if action == "provider_edit":
        pid = _id(form)
        changes = {k: str(form.get(k) or "").strip() for k in
                   ("model", "instructions", "fallback", "env_key", "base_url", "link") if k in form}
        changes["tasks"] = ", ".join(_tasks(form))
        changes["daily_limit"] = _num(form, "daily_limit", "하루 한도")
        changes["monthly_limit"] = _num(form, "monthly_limit", "한 달 한도")
        before = store.provider(pid)["model"]
        store.update_provider(pid, **changes)
        if changes.get("model") and changes["model"] != before:
            store.set_models(pid, changes["model"], {})      # 사람이 모델을 정했으면 일마다 그 모델을 쓴다
        key = str(form.get("key") or "").strip()
        if key:
            store.set_provider_key(pid, key)
            out = runner.check_provider(store, pid)
            if out["ok"]:
                return "saved=저장했습니다. " + out["message"]
            return "saved=저장했습니다\nwarn=연결 확인 실패 — " + out["message"]
        return "saved=저장했습니다"
    if action == "duty":
        if _on(form.get("auto")):
            store.set_setting("duty_auto", "1")
            return "saved=담당을 자동으로 나눕니다"
        names = {p["name"] for p in store.providers()}
        for task in TASK_NAMES:
            main, backup = str(form.get(f"main_{task}") or ""), str(form.get(f"backup_{task}") or "")
            store.set_duty(task, main if main in names else "", backup if backup in names and backup != main else "")
        return "saved=담당을 저장했습니다. 이제 여기서 정한 대로 갑니다"

    # ── 설정
    if action == "usage_preset":
        preset = str(form.get("preset") or "")
        if preset not in USAGE_PRESETS:
            raise StoreError("프리셋을 골라 주세요")
        store.set_setting("usage_preset", preset)
        return f"saved=사용량을 «{preset}» 로 정했습니다"
    if action == "ai_label":
        now = "0" if store.settings()["ai_label"] != "0" else "1"
        store.set_setting("ai_label", now)
        return "saved=«AI 생성» 표시를 " + ("켰습니다" if now == "1" else "껐습니다. AI 가 만든 것임을 직접 밝혀 주세요")
    if action == "publish_per_day":
        store.set_setting("publish_per_day", str(_num(form, "value", "하루 발행 편수", 1, 20)))
        return "saved=하루 발행 편수를 바꿨습니다"
    if action == "clear_examples":
        return f"saved=예시 {store.clear_examples()}개를 지웠습니다"
    if action == "member_preset":
        preset = str(form.get("preset") or "")
        if preset not in MEMBER_PRESETS:
            raise StoreError("프리셋을 골라 주세요")
        store.set_setting("member_preset", preset)
        return f"saved=고객 기본 한도를 «{preset}» (월 {MEMBER_PRESETS[preset]}회) 로 정했습니다"
    if action == "member_limit":
        key_id = _id(form, "key_id")
        names = dict(customers)
        if key_id not in names:
            raise StoreError("내 고객이 아닙니다")
        custom = str(form.get("custom") or "").strip()
        raw = custom or str(form.get("limit") or "-1").strip()
        if not raw.lstrip("-").isdigit() or int(raw) < -1:
            raise StoreError("한도는 숫자로 적어 주세요")
        store.set_member(key_id, name=names[key_id], monthly_limit=int(raw))
        return "saved=이용 한도를 저장했습니다"

    # ── 사장님 전용
    if action == "telegram":
        chat = str(form.get("chat") or "").strip()
        if chat and not chat.lstrip("-").isdigit():
            raise StoreError("대화방 번호는 숫자입니다")
        store.set_setting("telegram_chat", chat)
        why = notify.ready(store)
        if why:
            return "error=저장은 했습니다. 다만 " + why
        if notify.send(store, "AI 루틴 대시보드와 연결됐습니다. /도움 을 보내 보세요."):
            return "saved=저장했고 시험 알림을 보냈습니다"
        return "error=저장은 했지만 알림을 보내지 못했습니다"
    if action == "tick":
        notify.poll(store)
        done = space.tick_all()
        return "saved=" + (" / ".join(d["message"] for d in done) if done else "지금 돌 차례인 루틴이 없습니다")
    return "error=모르는 동작입니다"


# ════════════════════════════════════════════════ 주소
def register(app) -> None:
    def db_path() -> str:
        return app.state.db.path

    def owner(request: Request) -> Who:
        return Who(OWNER, preview=request.cookies.get(PREVIEW_COOKIE) == "1")

    def door(request: Request) -> Who:
        return door_who(db_path(), request.cookies.get(DOOR_COOKIE, ""))

    def asked(request: Request) -> dict:
        """주소 뒤에 붙은 고르기 값(어느 일을 미리 고를지). 정해 둔 이름만 받는다."""
        return {k: request.query_params.get(k, "")[:40] for k in ("try", "task", "new")}

    def root_of(request: Request) -> str:
        host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
        proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
        return f"{proto}://{host}" if host else ""

    def context(who: Who, base: str, is_door: bool, ok: str = "", err: str = "", root: str = "",
                warn: str = "", q: dict | None = None) -> views.Ctx:
        ctx = views.Ctx(who=who, store=space.open_store(who), base=base, door=is_door, ok=ok[:600], err=err[:600],
                        warn=warn[:600], q=q or {})
        if who.can_manage:
            ctx.customers = customers_of(db_path(), who)
        if is_door:
            if who.role == OPERATOR:
                ctx.keys_url = f"/c/{PROGRAM}/t/keys"
            if not who.preview:           # 운영자·고객도 자기 PC 의 Aside 가 자기 작업 공간의 일만 가져간다
                from . import mount
                mine = mount.door_for(who.key_id)
                ctx.doors = {"hook": f"{root}/hook/{mine}/queue" if mine and root else ""}
        elif who.role == OWNER and not who.preview:
            from . import mount
            mcp, hook = mount.tokens()[0], mount.owner_door()
            ctx.doors = {"mcp": f"{root}/mcp/{mcp}" if mcp and root else "",
                         "hook": f"{root}/hook/{hook}/queue" if hook and root else ""}
            ctx.keys_url = f"/apps/{PROGRAM}/admin/t/keys?stay=1"
            ctx.advanced = [("접속키", f"/apps/{PROGRAM}/admin/t/keys?stay=1"),
                            ("기본 세팅", f"/apps/{PROGRAM}/admin/t/presets?stay=1"),
                            ("파일 위치", f"/apps/{PROGRAM}/admin/t/files?stay=1")]
        return ctx

    def page(who: Who, base: str, is_door: bool, name: str, ok: str, err: str, root: str = "",
             warn: str = "", q: dict | None = None) -> Response:
        if name not in views.PAGES or (name in views.MANAGE_ONLY and not who.can_manage):
            return RedirectResponse(f"{base}/home", status_code=303)
        ctx = context(who, base, is_door, ok, err, root, warn, q)
        return HTMLResponse(views.layout(ctx, name, views.PAGES[name](ctx)), headers=NO_STORE)

    def live(who: Who, base: str, is_door: bool) -> Response:
        """명령 화면이 5초마다 받아 가는 조각 — 내 PC 에 맡긴 일이 어디까지 갔는지."""
        return HTMLResponse(views.live(context(who, base, is_door)), headers=NO_STORE)

    def do(who: Who, base: str, action: str, form: dict) -> Response:
        store = space.open_store(who)
        message = act(who, store, action, form, customers_of(db_path(), who))
        message, _, go = message.partition("\ntry=")
        message, _, warn = message.partition("\nwarn=")
        kind, _, text = message.partition("=")
        back = str(form.get("_back") or "home").split("#")[0]
        back = back if back in views.PAGES else "home"
        where = f"{base}/{back}?{'ok' if kind == 'saved' else 'err'}={quote(text[:500])}"
        if warn:
            where += f"&warn={quote(warn[:500])}"
        if go:
            where += f"&try={quote(go)}"
        return RedirectResponse(where, status_code=303)

    def asset(name: str) -> Response:
        if name == "app.css":
            return Response(assets.CSS, media_type="text/css; charset=utf-8",
                            headers={"Cache-Control": "public, max-age=3600"})
        if name == "app.js":
            return Response(assets.JS, media_type="text/javascript; charset=utf-8",
                            headers={"Cache-Control": "public, max-age=3600"})
        return Response(status_code=404)

    # ── 사장님 (대시보드 접속 코드가 지킨다)
    @app.get(OWNER_BASE + "/_/{name}", include_in_schema=False)
    def owner_asset(name: str):
        return asset(name)

    @app.get(OWNER_BASE, include_in_schema=False)
    @app.get(OWNER_BASE + "/", include_in_schema=False)
    def owner_root():
        return RedirectResponse(f"{OWNER_BASE}/home", status_code=303)

    @app.post(OWNER_BASE + "/preview", include_in_schema=False)
    def owner_preview(request: Request):
        response = RedirectResponse(f"{OWNER_BASE}/home", status_code=303)
        if request.cookies.get(PREVIEW_COOKIE) == "1":
            response.delete_cookie(PREVIEW_COOKIE, path=OWNER_BASE)
        else:
            response.set_cookie(PREVIEW_COOKIE, "1", path=OWNER_BASE, httponly=True, samesite="lax")
        return response

    @app.post(OWNER_BASE + "/do/{action}", include_in_schema=False)
    async def owner_do(request: Request, action: str):
        form = dict(await request.form())
        return await run_in_threadpool(do, owner(request), OWNER_BASE, action, form)

    @app.get(OWNER_BASE + "/part/live", include_in_schema=False)
    def owner_live(request: Request):
        return live(owner(request), OWNER_BASE, False)

    @app.get(OWNER_BASE + "/{name}", include_in_schema=False)
    def owner_page(request: Request, name: str, ok: str = "", err: str = "", warn: str = ""):
        return page(owner(request), OWNER_BASE, False, name, ok, err, root_of(request), warn, asked(request))

    # ── 운영자·고객 (문에서 키로 들어온 사람)
    def to_door() -> Response:
        return RedirectResponse(f"/c/{PROGRAM}", status_code=303)

    @app.get(DOOR_BASE + "/_/{name}", include_in_schema=False)
    def door_asset(name: str):
        return asset(name)

    @app.get(DOOR_BASE, include_in_schema=False)
    @app.get(DOOR_BASE + "/", include_in_schema=False)
    def door_root():
        return RedirectResponse(f"{DOOR_BASE}/home", status_code=303)

    @app.post(DOOR_BASE + "/do/{action}", include_in_schema=False)
    async def door_do(request: Request, action: str):
        try:
            who = door(request)
        except Denied:
            return to_door()
        form = dict(await request.form())
        return await run_in_threadpool(do, who, DOOR_BASE, action, form)

    @app.get(DOOR_BASE + "/part/live", include_in_schema=False)
    def door_live(request: Request):
        try:
            who = door(request)
        except Denied:
            return Response(status_code=404)
        return live(who, DOOR_BASE, True)

    @app.get(DOOR_BASE + "/{name}", include_in_schema=False)
    def door_page(request: Request, name: str, ok: str = "", err: str = "", warn: str = ""):
        try:
            who = door(request)
        except Denied:
            return to_door()
        return page(who, DOOR_BASE, True, name, ok, err, root_of(request), warn, asked(request))
