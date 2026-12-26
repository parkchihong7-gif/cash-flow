"""Aside 전용 문 — `/hook/<열쇠>/api/…`. 내 PC 의 Aside 가 이 대시보드를 **서브 루틴 관리자**로 쓰는 길.

* 일정은 대시보드(서버 틱)가 쥐고, 실행은 Aside 가 한다. Aside 에는 «문 지기» 루틴 하나면 된다.
* Aside 는 여기서 일을 가져가고(15분 임대), 결과를 돌려주고, 루틴을 만들고 고치고 돌린다.
* **못 하게 막아 둔 것**: 승인·버림, 접속키·고객 한도·설정, 연결 변경. 승인은 사람이 화면에서만 한다.
* 모든 바꿈은 실행 기록에 «Aside 가 함 — 무엇을» 로 남고, 기록 화면에서 되돌릴 수 있다.
* 오류는 `{error, hint}` — hint 는 Aside 가 스스로 고칠 수 있게 구체적으로 적는다.

사람 눈용 쪽지(`hook.py` 의 /queue, /pc_done)는 그대로 둔다.
"""

from __future__ import annotations

import json
import re
import time

from . import notify, runner, schedule, web
from .store import CADENCE, LEASE_MINUTES, Store, StoreError, _stamp
from .tasks import ALWAYS_REVIEW, STEP_NAMES, TASK_NAMES, TASKS, WATCH

VERSION = "1.0"
MAX_STEPS = 3
RATE_PER_MINUTE = 60
WAIT_MAX = 25            # 초. 서버 요청 제한(300초)보다 한참 짧게
WAIT_STEP = 0.5          # 초. 일이 생기면 이 안에 알아챈다
WAIT_ROOM = 40           # 한꺼번에 붙어 기다릴 수 있는 연결 수(넘으면 기다리지 않고 바로 답한다)

#: 업무 이름의 다른 말. Aside 가 «작성» 이라고 보내도 «글쓰기» 로 알아듣는다.
SYNONYMS = {
    "단순 정보 확인": ("질문", "물어보기", "확인", "정보 확인", "qa", "ask", "answer"),
    "웹사이트 조사": ("조사", "리서치", "웹 조사", "검색", "research", "browse"),
    "글쓰기": ("작성", "글", "초안", "블로그", "포스팅", "write", "draft"),
    "요약": ("정리", "줄이기", "summary", "summarize"),
    "검토": ("리뷰", "교정", "점검", "review", "proofread"),
    "이미지": ("그림", "사진", "썸네일", "image"),
    "동영상": ("영상", "비디오", "video"),
    "번역": ("옮기기", "translate", "translation"),
    WATCH: ("변화 감시", "모니터링", "watch", "monitor"),
}
_DAY = {"MO": "월", "TU": "화", "WE": "수", "TH": "목", "FR": "금", "SA": "토", "SU": "일"}
BLOCKED = {"approvals": "승인·버림은 사람이 화면에서만 합니다. 결과를 done 으로 올리면 승인함에 들어갑니다",
           "settings": "설정은 사장님이 화면에서만 바꿉니다. 필요한 것이 있으면 api/gaps 로 알려 주세요",
           "keys": "접속키는 사장님이 화면에서만 다룹니다",
           "members": "고객·이용 한도는 사장님이 화면에서만 바꿉니다",
           "providers": "연결(계정)은 사장님이 화면에서만 바꿉니다",
           "connect": "연결(계정)은 사장님이 화면에서만 바꿉니다"}


class Oops(Exception):
    def __init__(self, status: int, error: str, hint: str = ""):
        super().__init__(error)
        self.status, self.error, self.hint = status, error, hint


# ════════════════════════════════════════════════ 낱말 맞추기
def task_of(word: str, where: str = "task") -> str:
    word = str(word or "").strip()
    if word in STEP_NAMES:
        return word
    low = word.lower()
    for name, others in SYNONYMS.items():
        if low in others:
            return name
    raise Oops(400, f"«{word}» 는 모르는 업무입니다",
               f"{where} 에는 이 가운데 하나를 적으세요: {', '.join(STEP_NAMES)}. 다른 말(동의어)은 api/manifest 의 tasks 에 있습니다")


def _rrule(text: str) -> tuple[str, str]:
    parts = {}
    for piece in text.upper().removeprefix("RRULE:").split(";"):
        key, _, value = piece.partition("=")
        if key.strip():
            parts[key.strip()] = value.strip()
    extra = set(parts) - {"FREQ", "BYHOUR", "BYMINUTE", "BYDAY", "INTERVAL", "BYSECOND", "WKST"}
    if extra or parts.get("INTERVAL", "1") != "1":
        raise Oops(400, "이 RRULE 은 받지 못합니다",
                   "FREQ(DAILY·WEEKLY·HOURLY), BYDAY, BYHOUR, BYMINUTE 만 받고 INTERVAL 은 1 만 됩니다. "
                   "예: FREQ=DAILY;BYHOUR=8;BYMINUTE=0 / FREQ=WEEKLY;BYDAY=MO,TH;BYHOUR=9;BYMINUTE=30 / FREQ=HOURLY;BYMINUTE=15. "
                   "그 밖의 주기는 가장 가까운 것으로 바꾸거나 api/gaps 로 알려 주세요")
    try:
        hours = [int(h) for h in parts.get("BYHOUR", "").split(",") if h]
        minutes = [int(m) for m in parts.get("BYMINUTE", "0").split(",") if m] or [0]
    except ValueError:
        raise Oops(400, "BYHOUR·BYMINUTE 는 숫자여야 합니다", "예: BYHOUR=8;BYMINUTE=0") from None
    freq = parts.get("FREQ", "")
    if freq == "HOURLY":
        return "hourly", ", ".join(str(m) for m in minutes)
    clocks = [f"{h:02d}:{m:02d}" for h in hours for m in minutes]
    if freq == "DAILY" and clocks:
        return "daily", ", ".join(clocks)
    if freq == "WEEKLY" and clocks and parts.get("BYDAY"):
        try:
            days = [_DAY[d.strip()] for d in parts["BYDAY"].split(",")]
        except KeyError:
            raise Oops(400, "BYDAY 는 MO,TU,WE,TH,FR,SA,SU 로 적습니다", "예: BYDAY=MO,TH") from None
        return "weekly", ", ".join(f"{d} {c}" for d in days for c in clocks)
    raise Oops(400, "이 RRULE 로는 언제 돌릴지 알 수 없습니다",
               "DAILY 는 BYHOUR 가, WEEKLY 는 BYDAY 와 BYHOUR 가 있어야 합니다. 예: FREQ=DAILY;BYHOUR=8;BYMINUTE=0")


def schedule_of(value) -> tuple[str, str]:
    """화면과 같은 문법(«매일 08:00, 13:00» · «매주 월 09:00» · «매시간 30» · «손으로»), {cadence, at}, RRULE."""
    if isinstance(value, dict):
        cadence = str(value.get("cadence") or "").strip()
        cadence = {label: key for key, label in CADENCE.items()}.get(cadence, cadence)
        at = str(value.get("at") or "")
    else:
        text = str(value or "").strip()
        if "FREQ=" in text.upper():
            cadence, at = _rrule(text)
        elif text in ("", "손으로", "manual", "수동"):
            cadence, at = "manual", ""
        elif text.startswith("매일"):
            cadence, at = "daily", text[2:]
        elif text.startswith("매주"):
            cadence, at = "weekly", text[2:]
        elif text.startswith("매시간"):
            cadence, at = "hourly", text[3:].replace("분", "").replace(":", "")
        elif re.match(r"^\s*[월화수목금토일]", text):
            cadence, at = "weekly", text
        else:
            cadence, at = "daily", text
    try:
        if cadence not in CADENCE:
            raise schedule.ScheduleError("언제 돌릴지는 매일·매주·매시간·손으로 중에서 고릅니다")
        schedule.parse(cadence, at)
    except schedule.ScheduleError as exc:
        raise Oops(400, str(exc), "schedule 예: «매일 08:00, 13:00» · «매주 월 09:00, 목 18:30» · «매시간 30» · «손으로» · "
                                  "«FREQ=DAILY;BYHOUR=8;BYMINUTE=0». 시각은 한국 시각입니다") from None
    return cadence, at.strip()


def schedule_text(cadence: str, at: str) -> str:
    return CADENCE.get(cadence, cadence) + (f" {at}" if at else "")


def steps_of(store: Store, raw) -> list[dict]:
    if not isinstance(raw, list) or not raw:
        raise Oops(400, "steps 가 비어 있습니다", 'steps 는 [{"task": "글쓰기", "instruction": "무엇을 어떻게"}] 꼴의 목록입니다')
    if len(raw) > MAX_STEPS:
        raise Oops(400, f"단계는 {MAX_STEPS}개까지입니다",
                   f"{MAX_STEPS}단계로 줄이거나(한 단계의 instruction 에 여러 일을 묶기), 루틴을 둘로 나누세요")
    names = [p["name"] for p in store.providers(only_enabled=True) if p["connect"] == "pc" or store.server_ai()]
    out = []
    for n, step in enumerate(raw, 1):
        if not isinstance(step, dict):
            raise Oops(400, f"{n}번째 단계가 {{…}} 꼴이 아닙니다", '예: {"task": "요약", "instruction": "어제 메모를 세 줄로"}')
        task = task_of(step.get("task"), f"steps[{n - 1}].task")
        text = str(step.get("instruction") or step.get("prompt") or "").strip()
        account = str(step.get("account") or step.get("provider") or "").strip()
        if account and account not in names:
            raise Oops(400, f"«{account}» 라는 계정이 없습니다",
                       "account 는 비워 두면 알아서 고릅니다. 적으려면 이 가운데 하나: " + (", ".join(names) or "(연결된 계정 없음)"))
        if task == WATCH and not web.find_urls(text):
            raise Oops(400, f"{n}번째 단계(변화 확인)에 주소가 없습니다", "instruction 에 지켜볼 주소(https://…)를 넣으세요")
        out.append({"task": task, "prompt": text[:4000], "provider": account})
    return out


# ════════════════════════════════════════════════ 내보내는 모양
def routine_out(store: Store, r: dict) -> dict:
    last = store.last_run(r["id"])
    coming = schedule.next_time(r["cadence"], r["at"]) if r["enabled"] and not r["deleted"] else None
    return {"id": r["id"], "name": r["name"], "owner": r["made_by"], "enabled": bool(r["enabled"]),
            "schedule": schedule_text(r["cadence"], r["at"]), "cadence": r["cadence"], "at": r["at"],
            "steps": [{"task": s["task"], "instruction": s.get("prompt", ""), "account": s.get("provider", "")}
                      for s in r["step_list"]],
            "review": bool(r["needs_approval"]), "rules_ref": r["rules_ref"], "rules_text": r["rules_text"],
            "next_run": f"{coming:%Y-%m-%d %H:%M}" if coming else None,
            "last_result": {"status": last["status"], "started": last["started"], "note": last["note"]} if last else None,
            "in_trash": bool(r["deleted"])}


def job_out(store: Store, j: dict) -> dict:
    out = {"id": j["id"], "kind": j["kind"], "priority": j["priority"], "title": j["title"], "task": j["task"],
           "account": j["provider"], "instructions": j["body"], "created": j["created"], "status": j["status"],
           "lease_id": j["lease_id"], "lease_until": j["lease_until"]}
    if j["kind"] == "command":
        out["original"] = j["origin"]
        out["note"] = ("사장님이 화면에서 시킨 원문입니다. 먼저 무엇을 바라는지 분석하세요 — 답이면 답을, 되풀이할 일이면 "
                       "api/routines 로 루틴을 만들고 created_routines 에 번호를 적으세요. 모호하면 needs_input 으로 물으세요.")
    if j["kind"] == "routine_run" and j["routine_id"]:
        try:
            routine = store.routine(j["routine_id"])
            out["routine"] = routine_out(store, routine)
            out["step"] = j["step"]
            out["steps_total"] = len(routine["step_list"])
        except StoreError:
            pass
        out["previous"] = json.loads(j["so_far"] or "[]")
        out["history"] = [{"started": r["started"], "status": r["status"], "note": r["note"]}
                          for r in store.runs(200) if r["routine_id"] == j["routine_id"]][:3]
    return out


def _say(store: Store, what: str) -> None:
    store.add_run(f"Aside 가 함 — {what}"[:300], source="Aside", status="ok", note="Aside 전용 문으로 바꿈")


def _seen(store: Store, worker: str = "", every: int = 0, version: str = "") -> None:
    store.set_setting("pc_seen", schedule.now().strftime("%Y-%m-%d %H:%M"))
    if worker:
        store.set_setting("aside_worker", worker[:60])
    store.saw_worker(worker, every, version)


# ════════════════════════════════════════════════ 설명서
ENDPOINTS = [
    ("GET", "api/manifest", "이 설명서", None, None),
    ("GET", "api/state", "요약 — Aside 확인 시각, 대기 일, 승인 대기, 루틴 목록, 최근 실행 20건, 열린 부족한 점", None, None),
    ("GET", "api/jobs", "일 보기·가져오기. claim=1 이면 15분 임대(같은 일은 한 번만 나감). limit 기본 3, worker 는 내 이름",
     "?claim=1&limit=3&worker=aside-pc", {"jobs": [{"id": 12, "kind": "command", "lease_id": "…"}]}),
    ("POST", "api/jobs/<id>/progress", "하는 중이라고 알림(임대가 15분 늘어남)", {"note": "자료 읽는 중"}, {"ok": True}),
    ("POST", "api/jobs/<id>/done", "끝 — 결과를 올림. 글·그림·영상은 승인함으로 감",
     {"summary": "한 줄 요약", "result": "본문", "outputs": [{"kind": "text", "title": "제목", "body": "…"}],
      "created_routines": [7]}, {"ok": True, "message": "…"}),
    ("POST", "api/jobs/<id>/failed", "못 함. retryable 이 true 면 다시 대기열로(3번까지)",
     {"reason": "로그인이 풀려 있음", "retryable": False}, {"ok": True}),
    ("POST", "api/jobs/<id>/needs_input", "사장님께 되묻기 — 화면에 답 칸이 뜨고, 답하면 문맥이 붙은 새 일로 다시 나옴",
     {"question": "어느 블로그에 올릴 글인가요?", "options": ["네이버", "티스토리"]}, {"ok": True}),
    ("GET", "api/routines", "루틴 목록(trash=1 이면 휴지통)", None, {"routines": []}),
    ("POST", "api/routines", "루틴 만들기",
     {"name": "아침 소식", "schedule": "매일 08:00", "steps": [{"task": "요약", "instruction": "어제 메모를 세 줄로"}],
      "review": True, "rules_ref": "blog-auto-posting", "rules_text": "규칙의 핵심 사본"}, {"routine": {"id": 7}}),
    ("GET", "api/routines/<id>", "루틴 하나", None, None),
    ("PATCH", "api/routines/<id>", "루틴 고치기(보낸 칸만)", {"schedule": "매주 월 09:00"}, {"routine": {"id": 7}}),
    ("DELETE", "api/routines/<id>", "휴지통에 넣기(7일 안에 화면에서 되살림). 사장님이 만든 루틴은 confirm 이 있어야 함",
     {"confirm": True}, {"ok": True}),
    ("POST", "api/routines/<id>/toggle", "켜고 끄기", None, {"enabled": False}),
    ("POST", "api/routines/<id>/run", "지금 돌리기 — 첫 단계가 routine_run 일로 대기열에 들어감", None, {"status": "pc"}),
    ("POST", "api/command", "화면 명령과 같은 길로 일 하나 넣기", {"text": "…", "task": "요약", "priority": "normal"}, {"job": 13}),
    ("POST", "api/heartbeat", "나 살아 있음 — 몇 분마다 오는지 알림", {"worker": "aside-pc", "interval_min": 5, "version": "1"},
     {"ok": True}),
    ("GET", "api/wait", "붙어서 기다리기 — 일이 생기면 1초 안에 답하고(요약 포함), 없으면 timeout(최대 25초) 뒤 빈 답. "
                        "claim=1 이면 그 자리에서 맡아 일 전체를 돌려줌", "?timeout=25&claim=1&worker=aside-pc",
     {"jobs": 1, "claimed": [{"id": 12, "kind": "command", "lease_id": "…"}]}),
    ("GET", "api/gaps", "올려 둔 «부족한 점»", None, {"gaps": []}),
    ("POST", "api/gaps", "대시보드에 없는 기능 알리기", {"title": "…", "detail": "…", "wanted": "…"}, {"gap": 3}),
]

WORKER = """문 지기가 매번 따를 순서 (v{version})
1. GET api/jobs?claim=1&limit=3&worker=<내 이름> 으로 일을 가져옵니다. 가져가면 다녀간 것으로 적힙니다.
2. 일마다 kind 를 봅니다.
   - command: «original» 이 사장님의 원문입니다. 먼저 분석합니다 — 한 번 답하면 되는 일이면 답을 만들고, 되풀이할 일이면
     POST api/routines 로 루틴을 만든 뒤 done 의 created_routines 에 번호를 적습니다. 모호하면 needs_input 으로 묻습니다.
   - routine_run: 루틴의 한 단계입니다. «instructions» 대로 하되 routine.rules_text 와 previous(앞 단계 결과)를 따릅니다.
     끝내면 서버가 다음 단계를 새 일로 냅니다.
   - task: «account» 계정으로 «instructions» 대로 합니다.
3. 오래 걸리면 5분마다 POST api/jobs/<id>/progress 를 보냅니다(임대 15분이 늘어납니다).
4. 끝나면 done, 못 하면 failed(다시 해 볼 만하면 retryable: true), 물어야 하면 needs_input 을 보냅니다.
5. 일이 더 없으면 GET api/wait?timeout=25&claim=1&worker=<내 이름> 을 되풀이해 붙어서 기다립니다(시작한 뒤 4분 30초까지).
   답의 claimed 에 일이 있으면 2번처럼 합니다. 연결이 끊기면 그냥 다시 부릅니다 — 받은 일은 15분 뒤 다시 나오니 사라지지 않습니다.
   매번 같은 worker 이름을 쓰세요(PC 마다 다른 이름). 시작할 때 POST api/heartbeat 로 worker 와 interval_min 을 한 번 보냅니다.
6. 대시보드에 없는 기능이 필요했다면 POST api/gaps 로 남깁니다.
지킬 것: 이 문에 없는 일은 하지 않습니다. 승인은 사람이 합니다. 글은 지어낸 사실 없이, 모르면 모른다고 씁니다.
열쇠가 든 주소를 결과·기록·다른 곳에 적지 않습니다."""


def manifest(store: Store) -> dict:
    left = store.publish_left_today()
    return {
        "name": "AI 루틴 대시보드 — Aside 전용 문", "version": VERSION, "now": _stamp(), "timezone": "Asia/Seoul",
        "tasks": [{"name": name, "meaning": meaning, "synonyms": list(SYNONYMS.get(name, ())),
                   "always_review": name in ALWAYS_REVIEW} for name, meaning in TASKS],
        "step_kinds": [{"name": name, "synonyms": list(SYNONYMS.get(name, ()))} for name in STEP_NAMES],
        "schedule": {"grammar": "매일 «08:00, 13:00» · 매주 «월 09:00, 목 18:30» · 매시간 «30»(분) · 손으로. 한국 시각",
                     "examples": ["매일 08:00", "매일 08:00, 13:00", "매주 월 09:00", "매시간 30", "손으로",
                                  "FREQ=DAILY;BYHOUR=8;BYMINUTE=0", "FREQ=WEEKLY;BYDAY=MO,TH;BYHOUR=9;BYMINUTE=30",
                                  {"cadence": "daily", "at": "08:00"}],
                     "notes": "밀린 예약은 몰아 돌리지 않습니다 — 가장 최근 것 하나만, 6시간 안의 것만."},
        "limits": {"max_steps": MAX_STEPS, "lease_minutes": LEASE_MINUTES, "requests_per_minute": RATE_PER_MINUTE,
                   "publish_left_today": left, "wait_max_seconds": WAIT_MAX, "job_retries": 3},
        "endpoints": [{"method": m, "path": p, "does": does, "request": req, "response": res}
                      for m, p, does, req, res in ENDPOINTS],
        "rules": {"can": ["일 가져오기·결과 올리기", "루틴 만들기·고치기·켜고 끄기·지금 돌리기·휴지통에 넣기", "명령 넣기",
                          "부족한 점 올리기"],
                  "cannot": ["승인·버림(사람이 화면에서만)", "접속키·고객 한도·설정 바꾸기", "연결(계정) 바꾸기",
                             "글을 대신 «승인» 하기"],
                  "always": ["글·그림·영상이 든 루틴은 review 가 강제로 켜집니다", "바꾼 것은 모두 기록되고 사장님이 되돌릴 수 있습니다",
                             "사장님이 만든 루틴을 지우려면 {\"confirm\": true} 가 있어야 합니다"]},
        "errors": "오류는 {error, hint} 입니다. hint 대로 고쳐 다시 보내세요. 열쇠가 틀리면 404 만 옵니다.",
        "worker_instructions": WORKER.format(version=VERSION),
    }


def state(store: Store) -> dict:
    tags = store.settings()
    gap, every = runner.pc_gap(store)
    return {
        "now": _stamp(),
        "aside": {"last_seen": tags["pc_seen"] or None, "interval_min": every, "worker": tags["aside_worker"],
                  "late": gap is None or gap > every * 3 + 1,
                  "workers": [{"name": w["name"], "last_seen": w["seen"], "minutes_ago": round(w["ago"], 1),
                               "interval_min": w["every"] or None, "version": w["version"]} for w in store.workers()]},
        "waiting_jobs": len(store.pc_jobs()), "asking": len(store.asking()),
        "approvals_waiting": len(store.approvals("draft")), "publish_left_today": store.publish_left_today(),
        "routines": [routine_out(store, r) for r in store.routines() if not r["example"]],
        "recent_runs": [{"id": r["id"], "title": r["title"], "source": r["source"], "status": r["status"],
                         "started": r["started"], "note": r["note"]} for r in store.runs(20) if not r["example"]],
        "gaps": [{"id": g["id"], "title": g["title"], "created": g["created"]} for g in store.gaps()],
    }


# ════════════════════════════════════════════════ 일
def _job(store: Store, raw: str, data: dict) -> dict:
    if not raw.isdigit():
        raise Oops(404, "일 번호가 아닙니다", "api/jobs/<번호>/done 처럼 번호를 넣으세요")
    try:
        job = store.job(int(raw))
    except StoreError:
        raise Oops(404, "그 번호의 일이 없습니다", "GET api/jobs?claim=1 로 가져온 일의 id 를 쓰세요") from None
    if job["status"] != "todo":
        raise Oops(409, "이미 끝났거나 답을 기다리는 일입니다", "새 일은 GET api/jobs?claim=1 로 가져오세요")
    lease = str(data.get("lease_id") or "")
    if lease and lease != job["lease_id"]:
        raise Oops(409, "임대가 바뀌었습니다(15분이 지나 다른 쪽이 가져갔습니다)", "이 일은 그만두고 새로 가져오세요")
    return job


def _text_of(data: dict) -> tuple[str, bool, list]:
    """done 이 보낸 것을 한 편의 글로. (글, 사람 확인이 꼭 필요한가, 정리한 outputs)"""
    parts = [str(data.get("result") or "").strip()]
    force, kept = False, []
    outputs = data.get("outputs") or []
    if not isinstance(outputs, list):
        raise Oops(400, "outputs 는 목록입니다", 'outputs: [{"kind": "text", "title": "제목", "body": "본문"}]')
    for item in outputs[:10]:
        if not isinstance(item, dict):
            continue
        kind, title = str(item.get("kind") or "text"), str(item.get("title") or "").strip()[:200]
        if kind == "text":
            body = str(item.get("body") or "").strip()
            if body:
                parts.append(f"### {title}\n{body}" if title else body)
                kept.append({"kind": kind, "title": title})
        elif kind in ("image", "file_url"):
            url = str(item.get("url") or "").strip()
            if not re.match(r"^https://[^\s<>\"']+$", url):
                raise Oops(400, f"{kind} 의 url 이 https 주소가 아닙니다",
                           "파일을 올릴 수는 없습니다. 어딘가에 올려 둔 https 주소를 url 에 적으세요")
            parts.append(f"[{'그림' if kind == 'image' else '파일'}] {title or '제목 없음'}\n{url}")
            kept.append({"kind": kind, "title": title, "url": url})
            force = True                                  # 그림·파일은 사람이 보고 승인한다
        else:
            raise Oops(400, f"«{kind}» 는 모르는 outputs 종류입니다", "kind 는 text, image, file_url 중 하나입니다")
    text = "\n\n".join(p for p in parts if p) or str(data.get("summary") or "").strip()
    if not text:
        raise Oops(400, "결과가 비어 있습니다", "result 나 outputs, 적어도 summary 한 줄은 보내세요")
    return text[:60000], force, kept


def jobs(store: Store, parts: list[str], method: str, data: dict, query: dict) -> tuple[int, dict]:
    if len(parts) == 1:
        if method != "GET":
            raise Oops(405, "api/jobs 는 GET 입니다", "일을 넣으려면 POST api/command 를 쓰세요")
        worker = str(query.get("worker") or "")
        _seen(store, worker)
        if str(query.get("claim") or "") in ("1", "true"):
            try:
                limit = int(query.get("limit") or 3)
            except ValueError:
                raise Oops(400, "limit 은 숫자입니다", "예: ?claim=1&limit=3") from None
            got = store.claim_jobs(limit, worker)
        else:
            got = store.pc_jobs()
        return 200, {"jobs": [job_out(store, j) for j in got], "asking": len(store.asking())}
    if len(parts) != 3 or method != "POST":
        raise Oops(404, "그런 문이 없습니다", "api/jobs/<id>/progress · done · failed · needs_input (POST)")
    job, what = _job(store, parts[1], data), parts[2]
    _seen(store)
    if what == "progress":
        store.touch_job(job["id"], progress=str(data.get("note") or "하는 중")[:300], lease_until=_stamp(LEASE_MINUTES))
        return 200, {"ok": True, "lease_until": _stamp(LEASE_MINUTES)}
    if what == "needs_input":
        question = str(data.get("question") or "").strip()
        if not question:
            raise Oops(400, "question 이 비어 있습니다", "사장님께 물을 말을 question 에 한두 문장으로 적으세요")
        options = [str(o)[:80] for o in (data.get("options") or []) if str(o).strip()][:6]
        store.touch_job(job["id"], status="asking", question=question[:1000],
                        options=json.dumps(options, ensure_ascii=False), lease_id="", lease_until="")
        notify.send(store, f"❓ Aside 가 묻고 있어요 — {question[:200]}")
        return 200, {"ok": True, "message": "화면에 물음을 띄웠습니다. 답이 오면 문맥이 붙은 새 일로 다시 나옵니다"}
    if what == "failed":
        reason = str(data.get("reason") or "").strip()[:500]
        if data.get("retryable") and job["tries"] < 2:
            store.touch_job(job["id"], tries=job["tries"] + 1, lease_id="", lease_until="",
                            progress=f"다시 해 봄 — {reason}"[:300])
            return 200, {"ok": True, "message": "대기열로 돌려놓았습니다", "retries_left": 2 - job["tries"]}
        out = runner.pc_done(store, job["id"], reason or "Aside 가 하지 못함", ok=False)
        return 200, {"ok": True, "message": out["message"]}
    if what == "done":
        text, force, kept = _text_of(data)
        made = []
        for rid in data.get("created_routines") or []:
            try:
                made.append(store.routine(int(rid))["id"])
            except (StoreError, TypeError, ValueError):
                raise Oops(400, f"created_routines 의 {rid} 번 루틴이 없습니다",
                           "POST api/routines 가 돌려준 routine.id 를 적으세요") from None
        store.touch_job(job["id"], summary=str(data.get("summary") or "").strip()[:500],
                        outputs=json.dumps(kept, ensure_ascii=False), made=json.dumps(made))
        try:
            out = runner.pc_done(store, job["id"], text, review=force)
        except StoreError as exc:
            raise Oops(400, str(exc), "result 를 채워 다시 보내세요") from None
        return 200, {"ok": True, "status": out["status"], "message": out["message"]}
    raise Oops(404, "그런 문이 없습니다", "api/jobs/<id>/progress · done · failed · needs_input")


# ════════════════════════════════════════════════ 루틴
def _routine(store: Store, raw: str, trashed: bool = False) -> dict:
    for r in store.routines(trashed) if raw.isdigit() else []:
        if r["id"] == int(raw):
            return r
    raise Oops(404, "그 번호의 루틴이 없습니다", "GET api/routines 로 번호를 확인하세요(휴지통은 ?trash=1)")


def _fields(store: Store, data: dict, new: bool) -> dict:
    out = {}
    if new or "name" in data:
        name = str(data.get("name") or "").strip()
        if not name:
            raise Oops(400, "name 이 비어 있습니다", "루틴 이름을 name 에 적으세요. 예: «아침 소식 정리»")
        out["name"] = name[:80]
    if new or "schedule" in data:
        out["cadence"], out["at"] = schedule_of(data.get("schedule"))
    if new or "steps" in data:
        out["steps"] = steps_of(store, data.get("steps"))
    if "review" in data:
        out["needs_approval"] = bool(data["review"])
    for key in ("rules_ref", "rules_text"):
        if key in data:
            out[key] = str(data[key] or "")
    if "enabled" in data:
        out["enabled"] = bool(data["enabled"])
    return out


def routines(store: Store, parts: list[str], method: str, data: dict, query: dict) -> tuple[int, dict]:
    if len(parts) == 1:
        if method == "GET":
            trash = str(query.get("trash") or "") in ("1", "true")
            rows = store.trash() if trash else [r for r in store.routines() if not r["example"]]
            return 200, {"routines": [routine_out(store, r) for r in rows]}
        if method != "POST":
            raise Oops(405, "api/routines 는 GET·POST 입니다", "고치기는 PATCH api/routines/<id>")
        f = _fields(store, data, True)
        owner = "사장님" if str(data.get("owner") or "") == "사장님" else "Aside"
        try:
            rid = store.add_routine(f["name"], cadence=f["cadence"], at=f["at"], steps=f["steps"],
                                    needs_approval=f.get("needs_approval", True), owner=owner,
                                    rules_ref=f.get("rules_ref", ""), rules_text=f.get("rules_text", ""))
            if f.get("enabled") is False:
                store.update_routine(rid, enabled=False)
        except StoreError as exc:
            raise Oops(400, str(exc), "api/manifest 의 endpoints 예시를 보고 고쳐 보내세요") from None
        store.log_change("create", f"루틴 «{f['name']}» 만듦", rid)
        _say(store, f"루틴 «{f['name']}» 만듦 ({schedule_text(f['cadence'], f['at'])})")
        made = store.routine(rid)
        forced = bool(made["needs_approval"]) and data.get("review") is False
        return 201, {"routine": routine_out(store, made),
                     "note": "글·그림·영상 단계가 있어 사람 확인(review)을 켰습니다" if forced else ""}
    r = _routine(store, parts[1])
    if len(parts) == 2:
        if method == "GET":
            return 200, {"routine": routine_out(store, r)}
        if method == "PATCH":
            f = _fields(store, data, False)
            if not f:
                raise Oops(400, "바꿀 것이 없습니다", "name, schedule, steps, review, enabled, rules_ref, rules_text 중에서 보내세요")
            try:
                before = store.update_routine(r["id"], **f)
            except StoreError as exc:
                raise Oops(400, str(exc), "api/manifest 의 endpoints 예시를 보고 고쳐 보내세요") from None
            what = f"루틴 «{before['name']}» 고침 ({'·'.join(sorted(f))})"
            store.log_change("update", what, r["id"], before)
            _say(store, what)
            return 200, {"routine": routine_out(store, store.routine(r["id"]))}
        if method == "DELETE":
            if r["made_by"] != "Aside" and data.get("confirm") is not True and str(query.get("confirm")) != "true":
                raise Oops(409, f"«{r['name']}» 은 {r['made_by']}이 만든 루틴입니다",
                           '사장님께 확인받은 뒤 {"confirm": true} 를 붙여 다시 보내세요. 잠깐 멈추려면 toggle 을 쓰세요')
            store.trash_routine(r["id"])
            store.log_change("delete", f"루틴 «{r['name']}» 휴지통에 넣음", r["id"], r)
            _say(store, f"루틴 «{r['name']}» 휴지통에 넣음")
            return 200, {"ok": True, "message": "휴지통에 넣었습니다. 7일 안에 화면에서 되살릴 수 있습니다"}
        raise Oops(405, "api/routines/<id> 는 GET·PATCH·DELETE 입니다", "")
    if len(parts) == 3 and method == "POST" and parts[2] == "toggle":
        on = store.toggle_routine(r["id"])
        what = f"루틴 «{r['name']}» {'켬' if on else '끔'}"
        store.log_change("update", what, r["id"], r)
        _say(store, what)
        return 200, {"enabled": on}
    if len(parts) == 3 and method == "POST" and parts[2] == "run":
        blocked = store.member_blocked()
        if blocked:
            raise Oops(429, blocked, "다음 달에 다시 하거나 사장님께 한도를 물어보세요")
        out = runner.run_routine(store, r["id"], source="Aside")
        return 200, {"status": out["status"], "run_id": out["run_id"], "message": out["message"]}
    raise Oops(404, "그런 문이 없습니다", "api/routines/<id>/toggle · run (POST)")


# ════════════════════════════════════════════════ 그 밖
def command(store: Store, data: dict) -> tuple[int, dict]:
    text = str(data.get("text") or "").strip()
    if not text:
        raise Oops(400, "text 가 비어 있습니다", "시킬 말을 text 에 적으세요")
    task = task_of(data.get("task"), "task") if data.get("task") else "단순 정보 확인"
    if task not in TASK_NAMES:
        raise Oops(400, f"«{task}» 는 루틴 단계에서만 씁니다", "task 는 " + ", ".join(TASK_NAMES) + " 중 하나")
    blocked = store.member_blocked()
    if blocked:
        raise Oops(429, blocked, "다음 달에 다시 하거나 사장님께 한도를 물어보세요")
    try:
        out = runner.run_command(store, text, task, source="Aside",
                                 priority="now" if data.get("priority") == "now" else "normal")
    except StoreError as exc:
        raise Oops(400, str(exc), "연결 화면에서 계정이 연결돼 있는지 사장님께 확인을 부탁하세요") from None
    return 201, {"status": out["status"], "job": out.get("job"), "run_id": out["run_id"], "message": out["message"]}


def wait_limit(query: dict) -> float:
    try:
        return max(0.0, min(float(query.get("timeout") or WAIT_MAX), WAIT_MAX))
    except ValueError:
        raise Oops(400, "timeout 은 숫자(초)입니다", "예: api/wait?timeout=25") from None


def wait_look(store: Store, query: dict, last: bool = False) -> dict | None:
    """긴 대기의 한 번 들여다보기. 일이 있으면(또는 마지막이면) 답을, 아니면 None.

    답에는 가져갈 일의 요약이 실린다. `claim=1` 이면 그 자리에서 맡아(15분 임대) 일 전체를 돌려준다 —
    두 곳이 함께 기다려도 일 하나는 한 곳만 받는다. 받은 쪽 연결이 끊기면 임대가 끝난 뒤 다시 나온다.
    """
    free = store.free_jobs()
    if not free and not last:
        return None
    worker = str(query.get("worker") or "")
    if str(query.get("claim") or "") in ("1", "true"):
        try:
            limit = int(query.get("limit") or 3)
        except ValueError:
            limit = 3
        got = store.claim_jobs(limit, worker) if free else []
        if not got and not last:
            return None                                   # 다른 일꾼이 먼저 가져갔다 — 계속 기다린다
        _seen(store, worker)
        return {"jobs": len(got), "claimed": [job_out(store, j) for j in got], "asking": len(store.asking())}
    _seen(store, worker)
    return {"jobs": len(free),
            "ready": [{"id": j["id"], "kind": j["kind"], "priority": j["priority"], "title": j["title"], "task": j["task"]}
                      for j in free[:5]],
            "hint": "GET api/jobs?claim=1 로 가져가세요(또는 api/wait?claim=1 이면 기다리다 바로 받습니다)" if free else ""}


def wait(store: Store, query: dict) -> tuple[int, dict]:
    """붙어서 기다리기(문지기가 안 돌려줄 때 쓰는 단순한 판 — 실서버는 mount 가 실 하나를 잡지 않고 돌린다)."""
    until = time.monotonic() + wait_limit(query)
    while True:
        out = wait_look(store, query, last=time.monotonic() >= until)
        if out is not None:
            return 200, out
        time.sleep(WAIT_STEP)


def handle(store: Store, method: str, path: str, data: dict | None = None, query: dict | None = None) -> tuple[int, dict]:
    """요청 하나 → (상태, JSON). 열쇠 검사와 분당 한도는 부른 쪽(문지기)이 이미 했다."""
    data, query = data or {}, query or {}
    parts = [p for p in path.strip("/").split("/") if p]
    try:
        if not parts:
            raise Oops(404, "그런 문이 없습니다", "GET api/manifest 부터 읽으세요")
        head = parts[0]
        if head in BLOCKED:
            raise Oops(403, "이 문으로는 할 수 없는 일입니다", BLOCKED[head])
        if head == "manifest" and method == "GET":
            return 200, manifest(store)
        if head == "state" and method == "GET":
            return 200, state(store)
        if head == "jobs":
            return jobs(store, parts, method, data, query)
        if head == "routines":
            return routines(store, parts, method, data, query)
        if head == "command" and method == "POST":
            return command(store, data)
        if head == "heartbeat" and method == "POST":
            try:
                every = int(data.get("interval_min") or 0)
            except (TypeError, ValueError):
                raise Oops(400, "interval_min 은 숫자(분)입니다", '예: {"worker": "aside-pc", "interval_min": 5}') from None
            _seen(store, str(data.get("worker") or ""), min(max(every, 0), 24 * 60), str(data.get("version") or ""))
            return 200, {"ok": True, "now": _stamp(), "manifest_version": VERSION,
                         "recommended_interval_min": int(store.settings()["aside_interval"] or 5)}
        if head == "wait" and method == "GET":
            return wait(store, query)
        if head == "gaps":
            if method == "GET":
                return 200, {"gaps": store.gaps(only_open=False)}
            if method == "POST":
                try:
                    gid = store.add_gap(str(data.get("title") or ""), str(data.get("detail") or ""),
                                        str(data.get("wanted") or ""))
                except StoreError as exc:
                    raise Oops(400, str(exc), '예: {"title": "루틴 4단계", "detail": "…", "wanted": "…"}') from None
                return 201, {"gap": gid, "message": "사장님 화면(설정 → 고급)에 올렸습니다"}
        raise Oops(404, "그런 문이 없습니다", "GET api/manifest 의 endpoints 에 있는 것만 됩니다")
    except Oops as oops:
        return oops.status, {"error": oops.error, "hint": oops.hint}
    except StoreError as exc:
        return 400, {"error": str(exc), "hint": "api/manifest 를 다시 읽고 요청을 고쳐 보내세요"}
