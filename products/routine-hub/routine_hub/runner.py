"""명령 한 건, 루틴 한 번을 끝까지 — 담당 고르기 → 부르기 → 막히면 넘기기 → 기록.

순서
----

1. 담당 줄 세우기: 고른 AI(또는 담당표 1순위) → 그 AI 의 «막히면» → 담당표의 다음 순위
2. 차례로 부른다. **하루 한도를 넘긴 AI 는 부르지 않고 건너뛴다**
3. 사람이 고쳐야 하는 문제(키 없음 등)도 다음 AI 로 넘기되, 까닭을 기록에 남긴다
4. «PC 에서 실행» AI 차례가 오면 부르지 않고 **PC 할 일**로 남긴다 (7단계에서 Aside 가 읽어 감)
5. 글·그림·영상은 승인함으로, 그 밖은 기록에 결과를 남긴다

동영상은 아직 서버에서 만들지 않는다. 회사마다 규격이 달라 실제 키로 확인한 뒤 붙인다.
"""

from __future__ import annotations

import time
from pathlib import Path

from . import engines
from .store import Store, StoreError, cost_of
from .tasks import ALWAYS_REVIEW

AI_MARK = "※ 이 내용은 AI 가 생성했습니다."


def system_prompt(provider: dict, task: str) -> str:
    lines = [f"맡은 일: {task}.", "한국어로 답합니다.",
             "모르는 것은 모른다고 쓰고, 자료에 없는 숫자나 사실을 지어내지 않습니다."]
    if provider.get("instructions"):
        lines.append("늘 지킬 것: " + provider["instructions"])
    return "\n".join(lines)


def lineup(store: Store, task: str, chosen: str = "") -> list[dict]:
    """부를 차례. 같은 AI 는 한 번만."""
    by_name = {p["name"]: p for p in store.providers(only_enabled=True)}
    names: list[str] = []

    def push(name: str):
        if name and name in by_name and name not in names:
            names.append(name)

    first = chosen or store.pick(task)
    push(first)
    if first in by_name:
        push(by_name[first].get("fallback") or "")
    for name in store.assignments().get(task, []):
        push(name)
        push(by_name[name].get("fallback") or "")
    return [by_name[n] for n in names]


def _attempt(store: Store, text: str, task: str, chosen: str = "", *, transport=None,
             outputs: Path | None = None) -> dict:
    """한 단계를 해 본다. 기록은 하지 않는다 — 부른 쪽(명령·루틴)이 한다.

    돌려주는 것: {status: ok|pc|failed, provider, result, note, tokens_in, tokens_out, cost}

    돈: 월 예산이나 그 AI 의 월 한도에 닿았으면 **유료 AI 는 부르지 않고 건너뛴다.**
    무료 등급은 계속 맡는다. 한도는 «부르기 전» 에 보므로 마지막 한 번은 조금 넘을 수 있다.
    """
    queue = lineup(store, task, chosen)
    if not queue:
        return {"status": "failed", "provider": "", "result": "",
                "note": f"«{task}» 을 맡을 AI 가 없습니다", "tokens_in": 0, "tokens_out": 0, "cost": 0}
    if task == "동영상" and all(p["connect"] == "api" for p in queue):
        return {"status": "failed", "provider": queue[0]["name"], "result": "",
                "note": "동영상은 아직 서버에서 만들지 않습니다. «PC 에서 실행» AI 에 맡겨 주세요",
                "tokens_in": 0, "tokens_out": 0, "cost": 0}
    skipped: list[str] = []
    for provider in queue:
        name = provider["name"]
        if provider["connect"] == "pc":
            return {"status": "pc", "provider": name, "result": "",
                    "note": "; ".join(skipped + [f"{name}: PC 에서 할 일로 남김"]),
                    "tokens_in": 0, "tokens_out": 0, "cost": 0}
        limit = provider["daily_limit"]
        if limit and store.calls_today(name) >= limit:
            skipped.append(f"{name}: 하루 {limit}번 한도")
            continue
        money = store.blocked_by_money(provider)
        if money:
            skipped.append(f"{name}: {money}")
            continue
        try:
            answer = engines.ask(provider, system_prompt(provider, task), text,
                                 want_image=(task == "이미지"), transport=transport)
        except engines.EngineError as exc:
            skipped.append(f"{name}: {exc}")
            store.set_provider_status(provider["id"], "failed" if exc.kind == "setup" else provider["status"],
                                      str(exc))
            continue
        result = answer.text.strip()
        files = _save_images(answer, outputs, store)
        if files:
            result = (result + "\n" if result else "") + "\n".join(f"그림 파일: {f}" for f in files)
        store.set_provider_status(provider["id"], "ok", "")
        store.count_call(name)
        cost = cost_of(provider, answer.tokens_in, answer.tokens_out, len(answer.images))
        store.add_cost(name, cost)
        return {"status": "ok", "provider": name, "result": result, "note": "; ".join(skipped),
                "tokens_in": answer.tokens_in, "tokens_out": answer.tokens_out, "cost": cost}
    return {"status": "failed", "provider": queue[0]["name"], "result": "",
            "note": "; ".join(skipped), "tokens_in": 0, "tokens_out": 0, "cost": 0}


def _marked(store: Store, text: str) -> str:
    return f"{text}\n\n{AI_MARK}" if store.settings()["ai_label"] != "0" else text


def run_command(store: Store, text: str, task: str, chosen: str = "", *, source: str = "화면",
                transport=None, outputs: Path | None = None) -> dict:
    """명령 한 줄. 돌리고 결과를 돌려준다: {status, provider, message, run_id}."""
    text = (text or "").strip()
    if not text:
        raise StoreError("시킬 일을 적어 주세요")
    if not lineup(store, task, chosen):
        raise StoreError(f"«{task}» 을 맡을 AI 가 없습니다. AI 연결·담당표에서 정해 주세요")
    started = time.monotonic()
    got = _attempt(store, text, task, chosen, transport=transport, outputs=outputs)
    seconds = time.monotonic() - started
    name, note = got["provider"], got["note"]
    if got["status"] == "pc":
        run_id = store.add_run(text, source=source, provider=name, status="pc", note=note)
        return {"status": "pc", "provider": name, "run_id": run_id,
                "message": f"{name} 은 PC 에서 실행하는 계정이라 «PC 할 일» 로 남겼습니다"}
    if got["status"] == "failed":
        run_id = store.add_run(text, source=source, provider=name, status="failed", seconds=seconds, note=note)
        return {"status": "failed", "provider": "", "run_id": run_id,
                "message": "맡을 수 있는 AI 가 없었습니다 — " + note}
    result = _marked(store, got["result"])
    run_id = store.add_run(text, source=source, provider=name, status="ok", seconds=seconds, note=note,
                           result=result, tokens_in=got["tokens_in"], tokens_out=got["tokens_out"],
                           cost_won=got["cost"])
    if task in ALWAYS_REVIEW:
        store.add_approval(text[:60], result, provider=name, task=task, prompt=text)
        where = "승인함에 넣었습니다"
    else:
        where = "실행 기록에서 결과를 보세요"
    return {"status": "ok", "provider": name, "run_id": run_id,
            "message": f"{name} 이 {seconds:.0f}초에 끝냈습니다 · {where}"
                       + (f" · 건너뛴 곳: {note}" if note else "")}


# ════════════════════════════════════════════════ 루틴
def run_routine(store: Store, routine_id: int, *, source: str = "예약", transport=None,
                outputs: Path | None = None) -> dict:
    """루틴 하나를 처음부터 끝까지. 단계는 차례로 돌고, **앞 단계의 결과가 다음 단계로 넘어간다.**

    한 단계라도 막히면 거기서 멈춘다. 반쪽짜리 결과로 다음 단계를 돌리면 틀린 글이 나온다.
    """
    routine = store.routine(routine_id)
    if store.is_running(routine_id):
        return {"status": "skipped", "run_id": None, "message": f"«{routine['name']}» 은 이미 도는 중입니다"}
    run_id = store.add_run(routine["name"], routine_id=routine_id, source=source, status="running")
    started = time.monotonic()
    who: list[str] = []
    notes: list[str] = []
    parts: list[str] = []
    carried = ""
    tokens_in = tokens_out = 0
    cost = 0.0
    last_task = last_prompt = ""
    status = "ok"
    try:
        for n, step in enumerate(routine["step_list"], 1):
            task = step["task"]
            ask_text = (step.get("prompt") or task).strip()
            if carried:
                ask_text += "\n\n[앞 단계에서 넘어온 것]\n" + carried[:12000]
            got = _attempt(store, ask_text, task, step.get("provider") or "", transport=transport, outputs=outputs)
            if got["provider"]:
                who.append(got["provider"])
            if got["note"]:
                notes.append(f"{n}단계 {got['note']}")
            tokens_in += got["tokens_in"]
            tokens_out += got["tokens_out"]
            cost += got["cost"]
            last_task, last_prompt = task, (step.get("prompt") or task).strip()
            if got["status"] != "ok":
                status = got["status"]
                notes.append(f"{n}단계({task})에서 멈춤")
                break
            carried = got["result"]
            parts.append(f"## {n}단계 · {task} ({got['provider']})\n{got['result']}")
    except Exception as exc:              # 도는 중에 죽어도 «도는 중» 으로 남지 않게
        status = "failed"
        notes.append(f"뜻밖의 오류: {type(exc).__name__}")
    seconds = time.monotonic() - started
    result = _marked(store, "\n\n".join(parts)) if parts else ""
    store.finish_run(run_id, status=status, seconds=seconds, provider=" → ".join(who),
                     note="; ".join(notes), result=result, tokens_in=tokens_in, tokens_out=tokens_out,
                     cost_won=cost)
    if status == "ok":
        if routine["needs_approval"]:
            title = f"{routine['name']} · {store.runs(1)[0]['started']}"
            store.add_approval(title, result, routine_id=routine_id, provider=" → ".join(who),
                               task=last_task, prompt=last_prompt)
            message = f"«{routine['name']}» 끝 ({seconds:.0f}초) · 승인함에 넣었습니다"
        else:
            message = f"«{routine['name']}» 끝 ({seconds:.0f}초) · 실행 기록에 결과가 있습니다"
    elif status == "pc":
        message = f"«{routine['name']}» — PC 에서 할 단계가 있어 «PC 할 일» 로 남겼습니다"
    else:
        message = f"«{routine['name']}» 실패 — " + "; ".join(notes)
    return {"status": status, "run_id": run_id, "message": message}


def redo(store: Store, approval_id: int, feedback: str, *, by: str = "", transport=None,
         outputs: Path | None = None) -> dict:
    """[고쳐서 다시] — 고칠 점을 붙여 한 번 더 만든다.

    새것은 **다시 «승인 기다림»** 으로 들어간다. 앞엣것은 새것이 나온 뒤에야 닫는다 —
    AI 가 막혀 못 만들었는데 초안까지 사라지는 일이 없게.
    """
    feedback = (feedback or "").strip()
    if not feedback:
        raise StoreError("어디를 어떻게 고칠지 메모 칸에 적어 주세요")
    old = store.approval(approval_id)
    if old["status"] != "draft":
        raise StoreError("승인 기다리는 것만 고쳐서 다시 만들 수 있습니다")
    task = old["task"] or "글쓰기"
    if task == "이미지":                 # 그림은 고쳐 쓰지 못한다. 처음 주문에 고칠 점을 붙여 새로 그린다
        text = f"{old['prompt'] or old['title']}\n\n[고칠 점]\n{feedback}"
    else:
        body = old["body"].replace(AI_MARK, "").strip()
        text = (f"아래 초안을 [고칠 점] 대로 고쳐 주세요. 고칠 점과 상관없는 곳은 그대로 둡니다. "
                f"고친 글만 답합니다.\n\n[고칠 점]\n{feedback}\n\n[초안]\n{body[:12000]}")
    if not lineup(store, task):
        raise StoreError(f"«{task}» 을 맡을 AI 가 없습니다. AI 연결·담당표에서 정해 주세요")
    started = time.monotonic()
    got = _attempt(store, text, task, transport=transport, outputs=outputs)
    seconds = time.monotonic() - started
    title = f"다시: {old['title']}"[:80]
    if got["status"] != "ok":
        note = got["note"] or "PC 에서 실행하는 AI 차례라 서버에서 만들지 못했습니다"
        store.add_run(title, routine_id=old["routine_id"], source="승인함", provider=got["provider"],
                      status="failed", seconds=seconds, note=note)
        return {"status": "failed", "approval_id": None,
                "message": "다시 만들지 못했습니다. 초안은 그대로 있습니다 — " + note}
    result = _marked(store, got["result"])
    store.add_run(title, routine_id=old["routine_id"], source="승인함", provider=got["provider"], status="ok",
                  seconds=seconds, note=got["note"], result=result, tokens_in=got["tokens_in"],
                  tokens_out=got["tokens_out"], cost_won=got["cost"])
    new_id = store.add_approval(old["title"], result, routine_id=old["routine_id"], provider=got["provider"],
                                task=task, prompt=old["prompt"], parent=approval_id)
    store.mark_revised(approval_id, by=by, note="고칠 점: " + feedback)
    return {"status": "ok", "approval_id": new_id,
            "message": f"{got['provider']} 이 다시 만들었습니다 · 승인함 {new_id}번으로 들어왔습니다"}


def tick(store: Store, *, at=None, transport=None, outputs: Path | None = None) -> list[dict]:
    """깨우는 신호 한 번. 지금 돌 차례인 루틴을 찾아 돌린다. 1분마다 불러도 안전하다.

    * 같은 때(slot)는 한 번만 — 자물쇠(store.claim_slot)
    * 밀린 것은 몰아 돌리지 않는다 — 루틴마다 가장 최근 것 하나, 6시간 안의 것만. 나머지는 «놓침» 으로 적는다
    """
    from . import schedule

    moment = at or schedule.now()
    last = store.settings().get("last_tick") or ""
    try:
        since = schedule.datetime.strptime(last, "%Y-%m-%d %H:%M")
    except ValueError:
        since = moment - schedule.timedelta(minutes=1)        # 처음 켠 때: 지난 것을 돌리지 않는다
    store.set_setting("last_tick", moment.strftime("%Y-%m-%d %H:%M"))
    done: list[dict] = []
    for routine in store.routines():
        if not routine["enabled"] or routine["example"]:
            continue                                          # 예시 루틴은 보여 주기만 한다
        try:
            slots = schedule.due(routine["cadence"], routine["at"], since, moment)
        except schedule.ScheduleError:
            continue
        if not slots:
            continue
        for old in slots[:-1]:
            if store.claim_slot(routine["id"], f"{old:%Y-%m-%d %H:%M}"):
                store.add_run(routine["name"], routine_id=routine["id"], source="예약", status="missed",
                              started=f"{old:%Y-%m-%d %H:%M}", note="서버가 꺼져 있어 건너뜀")
        newest = slots[-1]
        if not store.claim_slot(routine["id"], f"{newest:%Y-%m-%d %H:%M}"):
            continue
        if moment - newest > schedule.GRACE:
            store.add_run(routine["name"], routine_id=routine["id"], source="예약", status="missed",
                          started=f"{newest:%Y-%m-%d %H:%M}", note="6시간 넘게 지나 돌리지 않음")
            continue
        done.append(run_routine(store, routine["id"], transport=transport, outputs=outputs))
    return done


def _save_images(answer, outputs: Path | None, store: Store) -> list[str]:
    if not answer.images:
        return []
    folder = outputs or store.path.parent / "outputs"
    folder.mkdir(parents=True, exist_ok=True)
    names = []
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for n, (ext, blob) in enumerate(answer.images, 1):
        path = folder / f"image-{stamp}-{n}.{ext}"
        path.write_bytes(blob)
        names.append(path.name)
    return names


def check_provider(store: Store, provider_id: int, transport=None) -> dict:
    """[연결 확인] — 돈이 들지 않는 «모델 목록» 호출로 키와 주소를 본다."""
    provider = store.provider(provider_id)
    if provider["connect"] == "pc":
        store.set_provider_status(provider_id, "pc", "")
        return {"ok": True, "message": f"{provider['name']} 은 PC 에서 실행하는 계정입니다. 서버에서 확인할 것이 없습니다"}
    try:
        models = engines.list_models(provider, transport)
    except engines.EngineError as exc:
        store.set_provider_status(provider_id, "failed", str(exc))
        return {"ok": False, "message": f"{provider['name']}: {exc}"}
    model = (provider.get("model") or "").strip()
    if model and models and model not in models:
        message = f"연결은 됐지만 «{model}» 모델이 목록에 없습니다. 쓸 수 있는 것: {', '.join(models[:12])}"
        store.set_provider_status(provider_id, "failed", message)
        return {"ok": False, "message": f"{provider['name']}: {message}"}
    hint = "" if model else f" · 쓸 모델을 적어 주세요: {', '.join(models[:12])}"
    store.set_provider_status(provider_id, "ok" if model else "nomodel", hint.strip(" ·"))
    return {"ok": True, "message": f"{provider['name']} 연결됨 (모델 {len(models)}개 보임){hint}"}
