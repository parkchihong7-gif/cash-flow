"""명령 한 건을 끝까지 — 담당 고르기 → 부르기 → 막히면 넘기기 → 기록.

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
from .store import Store, StoreError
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


def run_command(store: Store, text: str, task: str, chosen: str = "", *, source: str = "화면",
                routine_id: int | None = None, transport=None, outputs: Path | None = None) -> dict:
    """돌리고 결과를 돌려준다: {status, provider, message, run_id}."""
    text = (text or "").strip()
    if not text:
        raise StoreError("시킬 일을 적어 주세요")
    queue = lineup(store, task, chosen)
    if not queue:
        raise StoreError(f"«{task}» 을 맡을 AI 가 없습니다. AI 연결·담당표에서 정해 주세요")
    if task == "동영상" and all(p["connect"] == "api" for p in queue):
        raise StoreError("동영상은 아직 서버에서 만들지 않습니다. «PC 에서 실행» AI 에 맡기거나 다음 단계를 기다려 주세요")

    skipped: list[str] = []
    started = time.monotonic()
    for provider in queue:
        name = provider["name"]
        if provider["connect"] == "pc":
            run_id = store.add_run(text, routine_id=routine_id, source=source, provider=name,
                                   status="pc", note="; ".join(skipped + ["PC 에서 할 일로 남김"]))
            return {"status": "pc", "provider": name, "run_id": run_id,
                    "message": f"{name} 은 PC 에서 실행하는 계정이라 «PC 할 일» 로 남겼습니다"}
        limit = provider["daily_limit"]
        if limit and store.calls_today(name) >= limit:
            skipped.append(f"{name}: 하루 {limit}번 한도")
            continue
        try:
            answer = engines.ask(provider, system_prompt(provider, task), text,
                                 want_image=(task == "이미지"), transport=transport)
        except engines.EngineError as exc:
            skipped.append(f"{name}: {exc}")
            store.set_provider_status(provider["id"], "failed" if exc.kind == "setup" else provider["status"],
                                      str(exc))
            continue

        seconds = time.monotonic() - started
        result = answer.text.strip()
        files = _save_images(answer, outputs, store)
        if files:
            result = (result + "\n" if result else "") + "\n".join(f"그림 파일: {f}" for f in files)
        if store.settings()["ai_label"] != "0":
            result = f"{result}\n\n{AI_MARK}"
        note = "; ".join(skipped)
        run_id = store.add_run(text, routine_id=routine_id, source=source, provider=name, status="ok",
                               seconds=seconds, note=note, result=result,
                               tokens_in=answer.tokens_in, tokens_out=answer.tokens_out)
        store.set_provider_status(provider["id"], "ok", "")
        if task in ALWAYS_REVIEW:
            store.add_approval(text[:60], result, routine_id=routine_id, provider=name)
            where = "승인함에 넣었습니다"
        else:
            where = "실행 기록에서 결과를 보세요"
        return {"status": "ok", "provider": name, "run_id": run_id,
                "message": f"{name} 이 {seconds:.0f}초에 끝냈습니다 · {where}"
                           + (f" · 건너뛴 곳: {note}" if note else "")}

    run_id = store.add_run(text, routine_id=routine_id, source=source, provider=queue[0]["name"],
                           status="failed", seconds=time.monotonic() - started, note="; ".join(skipped))
    return {"status": "failed", "provider": "", "run_id": run_id,
            "message": "맡을 수 있는 AI 가 없었습니다 — " + "; ".join(skipped)}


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
