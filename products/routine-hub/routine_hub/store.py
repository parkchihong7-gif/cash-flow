"""저장소 — AI 계정·루틴·실행 기록·승인함을 SQLite 한 파일에 둔다.

지키는 것
---------

* **개수 제한이 없다.** AI 계정도 루틴도 표에 줄을 더할 뿐이다. 세는 곳도 막는 곳도 없다.
* **승인에는 이름이 든다.** 이름 없는 승인은 자동 승인과 다르지 않다(2번과 같은 규칙).
* **발행 대기 = 승인된 것뿐.** 승인 없이 발행 대기로 가는 길이 코드에 없다.
* **키·비밀번호를 여기 적지 않는다.** AI 계정 줄에는 «어느 환경변수에 키가 있는지»
  이름만 둔다. 값은 서버 비밀 저장소에만 있다.
* 예시 줄은 `example=1` 로 표시해 한 번에 지울 수 있다.
"""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from . import schedule
from .tasks import ALWAYS_REVIEW, CONNECT, split_tasks

BASE_DIR = Path(__file__).resolve().parents[1]


def default_path() -> Path:
    """`ROUTINE_HUB_DB` 가 있으면 그곳, 없으면 상품 폴더의 data/hub.db (git 에 안 올라감)."""
    return Path(os.environ.get("ROUTINE_HUB_DB") or BASE_DIR / "data" / "hub.db")


SCHEMA = """
CREATE TABLE IF NOT EXISTS providers(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, vendor TEXT DEFAULT '',
  connect TEXT NOT NULL DEFAULT 'api', plan TEXT NOT NULL DEFAULT 'paid',
  model TEXT DEFAULT '', env_key TEXT DEFAULT '',
  tasks TEXT DEFAULT '', instructions TEXT DEFAULT '',
  daily_limit INTEGER DEFAULT 0, monthly_won INTEGER DEFAULT 0,
  fallback TEXT DEFAULT '', enabled INTEGER DEFAULT 1,
  status TEXT DEFAULT 'unchecked', example INTEGER DEFAULT 0, created TEXT);
CREATE TABLE IF NOT EXISTS routines(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, cadence TEXT DEFAULT 'daily',
  at TEXT DEFAULT '', steps TEXT DEFAULT '[]', deliver TEXT DEFAULT '',
  needs_approval INTEGER DEFAULT 1, enabled INTEGER DEFAULT 1,
  example INTEGER DEFAULT 0, created TEXT);
CREATE TABLE IF NOT EXISTS runs(
  id INTEGER PRIMARY KEY, routine_id INTEGER, title TEXT, source TEXT DEFAULT '화면',
  started TEXT, seconds REAL DEFAULT 0, provider TEXT DEFAULT '',
  cost_won INTEGER DEFAULT 0, status TEXT DEFAULT 'waiting', note TEXT DEFAULT '',
  example INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS approvals(
  id INTEGER PRIMARY KEY, routine_id INTEGER, title TEXT NOT NULL, body TEXT DEFAULT '',
  provider TEXT DEFAULT '', status TEXT DEFAULT 'draft', approved_by TEXT DEFAULT '',
  note TEXT DEFAULT '', example INTEGER DEFAULT 0, created TEXT, decided TEXT);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS calls(name TEXT, day TEXT, n INTEGER DEFAULT 0, PRIMARY KEY(name, day));
CREATE TABLE IF NOT EXISTS slots(routine_id INTEGER, slot TEXT, PRIMARY KEY(routine_id, slot));
CREATE TABLE IF NOT EXISTS pages(
  url TEXT PRIMARY KEY, title TEXT DEFAULT '', digest TEXT DEFAULT '', body TEXT DEFAULT '',
  first_seen TEXT, checked TEXT, changed TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS pc_jobs(
  id INTEGER PRIMARY KEY, title TEXT NOT NULL, body TEXT DEFAULT '', task TEXT DEFAULT '',
  provider TEXT DEFAULT '', routine_id INTEGER, status TEXT DEFAULT 'todo', result TEXT DEFAULT '',
  created TEXT, finished TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS costs(name TEXT, month TEXT, won REAL DEFAULT 0, PRIMARY KEY(name, month));
CREATE TABLE IF NOT EXISTS members(key_id INTEGER PRIMARY KEY, name TEXT DEFAULT '', monthly_limit INTEGER DEFAULT -1);
CREATE TABLE IF NOT EXISTS member_calls(key_id INTEGER, month TEXT, n INTEGER DEFAULT 0, PRIMARY KEY(key_id, month));
CREATE TABLE IF NOT EXISTS secrets(provider_id INTEGER PRIMARY KEY, blob TEXT NOT NULL, saved TEXT);
CREATE TABLE IF NOT EXISTS duty(task TEXT PRIMARY KEY, main TEXT DEFAULT '', backup TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS favorites(id INTEGER PRIMARY KEY, text TEXT NOT NULL, task TEXT DEFAULT '', created TEXT);
CREATE TABLE IF NOT EXISTS workers(
  name TEXT PRIMARY KEY, seen TEXT DEFAULT '', every INTEGER DEFAULT 0, version TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS gaps(
  id INTEGER PRIMARY KEY, title TEXT NOT NULL, detail TEXT DEFAULT '', wanted TEXT DEFAULT '',
  status TEXT DEFAULT 'open', created TEXT, closed TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS changes(
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL, what TEXT DEFAULT '', routine_id INTEGER,
  before TEXT DEFAULT '', created TEXT, undone INTEGER DEFAULT 0);
"""

CADENCE = {"daily": "매일", "weekly": "매주", "hourly": "매시간", "interval": "시간대 반복", "manual": "손으로"}
ROUTINE_MODES = ("", "pc")          # "" = AI 결과물 → 승인함 · "pc" = PC 실행형(그 PC 의 Aside 가 실제 작업을 하고 보고만 남김)
RUN_STATUS = {"ok": "성공", "failed": "실패", "waiting": "기다림", "running": "도는 중",
              "pc": "PC 할 일", "missed": "놓침"}
APPROVAL_STATUS = {"draft": "승인 기다림", "approved": "발행 대기",
                   "rejected": "버림", "published": "발행함", "revised": "고쳐서 다시 만듦"}
#: 나중 단계에서 붙인 칸. 예전 파일을 열어도 깨지지 않게 없으면 더한다.
MIGRATIONS = [
    ("providers", "api_kind", "TEXT DEFAULT ''"),
    ("providers", "base_url", "TEXT DEFAULT ''"),
    ("providers", "status_note", "TEXT DEFAULT ''"),
    ("providers", "checked", "TEXT DEFAULT ''"),
    ("runs", "result", "TEXT DEFAULT ''"),
    ("runs", "tokens_in", "INTEGER DEFAULT 0"),
    ("runs", "tokens_out", "INTEGER DEFAULT 0"),
    # 4단계 — 값은 짐작하지 않는다. 사장님이 그 회사 가격표를 보고 적은 단가로만 계산한다.
    ("providers", "won_in", "REAL DEFAULT 0"),       # 입력 100만 토큰당 원
    ("providers", "won_out", "REAL DEFAULT 0"),      # 출력 100만 토큰당 원
    ("providers", "won_image", "REAL DEFAULT 0"),    # 그림 1장당 원
    ("approvals", "task", "TEXT DEFAULT ''"),
    ("approvals", "prompt", "TEXT DEFAULT ''"),
    ("approvals", "parent", "INTEGER DEFAULT 0"),    # 고쳐서 다시 만든 것이면 앞엣것 번호
    ("approvals", "published_url", "TEXT DEFAULT ''"),
    # 개편 — 돈(원) 대신 횟수로 센다. 접속 링크·로고·공급사가 알려 준 남은 한도
    ("providers", "monthly_limit", "INTEGER DEFAULT 0"),
    ("providers", "brand", "TEXT DEFAULT ''"),
    ("providers", "link", "TEXT DEFAULT ''"),
    ("providers", "quota_seen", "TEXT DEFAULT ''"),
    ("providers", "task_models", "TEXT DEFAULT ''"),   # 일 → 모델(JSON). 연결할 때 그 회사 목록에서 자동으로 고른다
    # PC 전용 — 루틴의 몇 번째 단계인지, 어느 실행에 딸렸는지, 앞 단계까지의 결과(JSON)
    ("pc_jobs", "run_id", "INTEGER"),
    ("pc_jobs", "step", "INTEGER DEFAULT 0"),
    ("pc_jobs", "so_far", "TEXT DEFAULT ''"),
    # Aside 전용 문 — 일의 종류·급함·임대(누가 언제까지 맡았나)·진행 쪽지·되묻기·결과 묶음
    ("pc_jobs", "kind", "TEXT DEFAULT 'task'"),
    ("pc_jobs", "priority", "TEXT DEFAULT 'normal'"),
    ("pc_jobs", "lease_id", "TEXT DEFAULT ''"),
    ("pc_jobs", "lease_until", "TEXT DEFAULT ''"),
    ("pc_jobs", "worker", "TEXT DEFAULT ''"),
    ("pc_jobs", "progress", "TEXT DEFAULT ''"),
    ("pc_jobs", "question", "TEXT DEFAULT ''"),
    ("pc_jobs", "options", "TEXT DEFAULT ''"),
    ("pc_jobs", "origin", "TEXT DEFAULT ''"),
    ("pc_jobs", "parent_id", "INTEGER"),
    ("pc_jobs", "summary", "TEXT DEFAULT ''"),
    ("pc_jobs", "outputs", "TEXT DEFAULT ''"),
    ("pc_jobs", "made", "TEXT DEFAULT ''"),
    ("pc_jobs", "tries", "INTEGER DEFAULT 0"),
    ("pc_jobs", "target", "TEXT DEFAULT ''"),        # 이 일을 받을 PC(다리 이름). 비면 아무 PC
    ("routines", "worker", "TEXT DEFAULT ''"),       # 이 루틴을 돌릴 PC. 비면 아무 PC
    ("routines", "timeout_min", "INTEGER DEFAULT 0"),  # 일 하나의 제한 시간(분). 0 이면 다리 설정값
    ("routines", "mode", "TEXT DEFAULT ''"),
    ("pc_jobs", "thread_id", "TEXT DEFAULT ''"),     # 한 대화 = 한 Aside 세션
    ("pc_jobs", "aside_session", "TEXT DEFAULT ''"), # 이 일을 처리한 Aside 세션 — 같은 대화의 다음 말이 이어받는다
    ("pc_jobs", "notes", "TEXT DEFAULT '[]'"),       # 다리가 올린 진행 메모
    ("routines", "aside_id", "TEXT DEFAULT ''"),     # 이 루틴을 깨우는 Aside 쪽 루틴의 번호(이름)
    ("routines", "aside_sig", "TEXT DEFAULT ''"),    # 연결했을 때의 깨우기 일정 지문 — 달라지면 «고칠 것»
    ("routines", "last_woken", "TEXT DEFAULT ''"),   # Aside 가 이 루틴 때문에 마지막으로 깨어 온 때
    ("pc_jobs", "made_at", "TEXT DEFAULT ''"),       # 초까지 — 만든 때와 가져간 때(몇 초 만에 가져갔나)
    ("pc_jobs", "took_at", "TEXT DEFAULT ''"),
    # 루틴을 누가 만들었나(사장님/Aside), 어떤 Aside 규칙을 따르나, 휴지통에 든 때
    ("routines", "owner", "TEXT DEFAULT '사장님'"),
    ("routines", "rules_ref", "TEXT DEFAULT ''"),
    ("routines", "rules_text", "TEXT DEFAULT ''"),
    ("routines", "deleted", "TEXT DEFAULT ''"),
    ("providers", "quota_at", "TEXT DEFAULT ''"),
]

#: 사용량 프리셋 — AI 하나를 (하루, 한 달) 몇 번까지 부를지. 돈이 아니라 **횟수**로 지킨다.
USAGE_PRESETS = {"아껴 쓰기": (20, 300), "보통": (50, 1000), "넉넉": (200, 4000)}
#: 고객 한 사람이 한 달에 쓸 수 있는 횟수.
MEMBER_PRESETS = {"아껴 쓰기": 50, "보통": 200, "넉넉": 1000}
DEFAULT_PRESET = "보통"
API_KINDS = ("anthropic", "gemini", "openai")

DEFAULT_SETTINGS = {"ai_label": "1", "notify": "", "last_tick": "",
                    # 개편 — 사용량 프리셋, 승인하는 사람 이름(한 번 받아 기억), 시작 도우미, 작업 공간 꼬리표
                    "usage_preset": DEFAULT_PRESET, "member_preset": DEFAULT_PRESET, "approver": "",
                    "onboard_done": "", "ws_role": "", "ws_key": "", "ws_tenant": "", "ws_name": "",
                    # 7단계 — 텔레그램 대화방 번호(비밀 아님. 봇 토큰은 환경변수에만), 읽은 데까지, 하루 발행 편수
                    "telegram_chat": "", "telegram_offset": "0", "publish_per_day": "3",
                    # 연결 개편 — 담당을 자동으로 나눌지("0" 이면 고급의 담당표대로), PC 가 마지막으로 일을 가져간 때
                    "duty_auto": "1", "pc_seen": "",
                    # Aside 문 지기 — 권하는 간격(분), Aside 가 알려 온 간격·이름·판, 열쇠를 새로 만든 횟수
                    "aside_interval": "5", "aside_told": "", "aside_worker": "", "aside_version": "",
                    "door_gen": "0",
                    "aside_fast": "0",               # 빠른 모드(붙어서 기다리기) — 서버가 잠들지 않아 비용이 큼. 기본 꺼짐
                    "aside_sync": "09:00, 18:00",    # Aside 의 «동기화» 루틴이 도는 시각(권장값)
                    "aside_synced": "",              # 마지막 동기화
                    "call_hook": "",
                    "aside_wake": "0",               # (선택) Aside 쪽 깨우기 일정 — 다리를 못 쓸 때만. 기본 꺼짐
                    "bridge_max": "1",               # 다리가 동시에 맡는 일 수
                    "bridge_timeout": "10",          # 일 하나의 제한 시간(분)
                    "bridge_quiet": "",              # 조용한 시간 «02-07» — 이때는 예약 루틴만 준다
                    "aside_usage": "", "aside_usage_at": "", "aside_usage_by": ""}                 # Aside 호출 알림 주소(웹훅). 비어 있으면 아무것도 보내지 않는다
PC_STATUS = {"todo": "기다림", "done": "끝남", "failed": "못 함"}


class StoreError(ValueError):
    """사람이 고칠 수 있는 잘못. 화면에 그대로 보인다."""


def _same_pc(a: str, b: str) -> bool:
    """PC 이름이 같은가 — 띄어쓰기·대소문자는 가리지 않는다(«집PC» = «집 PC»)."""
    return "".join(str(a).split()).lower() == "".join(str(b).split()).lower() != ""


def _minutes(value) -> int:
    """루틴의 제한 시간(분). 비우면 0(다리 설정값), 아니면 5~180."""
    if value in (None, "", 0, "0"):
        return 0
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise StoreError("제한 시간은 숫자(분)로 적어 주세요") from None
    if not 5 <= number <= 180:
        raise StoreError("제한 시간은 5분에서 180분 사이로 적어 주세요 (비우면 다리 설정값)")
    return number


def _now() -> str:
    return schedule.now().strftime("%Y-%m-%d %H:%M")      # 한국 시각


def _stamp(plus_minutes: float = 0) -> str:
    """초까지 적은 때 — 임대처럼 분 단위로는 모자란 곳에 쓴다."""
    return (schedule.now() + schedule.timedelta(minutes=plus_minutes)).strftime("%Y-%m-%d %H:%M:%S")


ROUTINE_OWNERS = ("사장님", "Aside")
TRASH_DAYS = 7
LEASE_MINUTES = 15


class Store:
    """장부 한 권 = 작업 공간 하나.

    접속키 주인마다 파일이 따로다(루틴·승인함·기록이 섞일 길이 없다). 고객의 장부에는 AI 계정이 없고,
    `pool`(그 고객을 맡은 사장님·운영자의 장부)의 AI 를 빌려 쓴다. `member` 는 그 고객의 1차키 번호다.
    """

    def __init__(self, path: Path | str | None = None, pool: "Store | None" = None, member: int = 0):
        self.path = Path(path) if path else default_path()
        self.pool = pool
        self.member = int(member or 0)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript(SCHEMA)
            for table, column, spec in MIGRATIONS:
                have = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
                if column not in have:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {spec}")

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        try:
            yield db
            db.commit()
        finally:
            db.close()

    def _rows(self, sql: str, *args) -> list[dict]:
        with self._db() as db:
            return [dict(row) for row in db.execute(sql, args)]

    def is_empty(self) -> bool:
        return not self._rows("SELECT 1 FROM providers LIMIT 1") and \
            not self._rows("SELECT 1 FROM routines LIMIT 1")

    # ───────────────────────────────────────────── AI 계정
    def add_provider(self, name: str, *, connect: str = "api", plan: str = "paid",
                     vendor: str = "", model: str = "", env_key: str = "",
                     tasks: str | list[str] = "", instructions: str = "",
                     daily_limit: int = 0, monthly_won: int = 0, fallback: str = "",
                     api_kind: str = "", base_url: str = "", example: bool = False,
                     monthly_limit: int = 0, brand: str = "", link: str = "") -> int:
        if self.pool:
            raise StoreError("AI 연결은 이 작업 공간에서 바꿀 수 없습니다")
        name = (name or "").strip()
        if not name:
            raise StoreError("AI 이름을 적어 주세요")
        if connect not in CONNECT:
            raise StoreError("연결 방식은 «API 키» 나 «PC 에서 실행» 중에서 고릅니다")
        if any(p["name"] == name for p in self.providers()):
            raise StoreError(f"«{name}» 은 이미 등록돼 있습니다. 다른 이름을 붙여 주세요")
        if _looks_like_secret(env_key):
            raise StoreError("키 값이 아니라 **키가 들어 있는 환경변수 이름**을 적어 주세요 (예: GEMINI_API_KEY)")
        words = tasks if isinstance(tasks, list) else split_tasks(tasks)
        api_kind = api_kind if api_kind in API_KINDS else guess_kind(name, vendor)
        base_url = _clean_url(base_url)
        with self._db() as db:
            cur = db.execute(
                "INSERT INTO providers(name,vendor,connect,plan,model,env_key,tasks,instructions,"
                "daily_limit,monthly_won,fallback,example,created,api_kind,base_url,"
                "monthly_limit,brand,link) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (name, vendor, connect, plan if plan in ("free", "paid") else "paid", model,
                 env_key.strip(), ", ".join(words), instructions.strip(),
                 max(0, int(daily_limit or 0)), max(0, int(monthly_won or 0)), fallback.strip(),
                 int(example), _now(), api_kind, base_url,
                 max(0, int(monthly_limit or 0)), brand.strip(), _clean_link(link)))
            return cur.lastrowid

    def provider(self, provider_id: int) -> dict:
        for row in self.providers():
            if row["id"] == provider_id:
                return row
        raise StoreError("그 번호의 AI 가 없습니다")

    def update_provider(self, provider_id: int, **changes) -> None:
        if self.pool:
            raise StoreError("AI 연결은 이 작업 공간에서 바꿀 수 없습니다")
        """업무 지시서 고치기. 넘긴 칸만 바꾼다."""
        self.provider(provider_id)
        allowed = {"model", "env_key", "tasks", "instructions", "daily_limit", "monthly_limit",
                   "fallback", "api_kind", "base_url", "link", "name"}
        clean = {}
        for key, value in changes.items():
            if key not in allowed:
                raise StoreError("고칠 수 없는 칸입니다")
            if key == "env_key" and _looks_like_secret(value):
                raise StoreError("키 값이 아니라 **키가 들어 있는 환경변수 이름**을 적어 주세요 (예: GEMINI_API_KEY)")
            if key == "tasks":
                value = ", ".join(split_tasks(value))
            if key == "api_kind" and value not in API_KINDS:
                raise StoreError("회사 규격은 Claude · Gemini · OpenAI 규격 중에서 고릅니다")
            if key == "base_url":
                value = _clean_url(value)
            if key in ("daily_limit", "monthly_limit"):
                value = max(0, int(value or 0))
            if key == "link":
                value = _clean_link(value)
            if key == "name":
                value = str(value or "").strip()
                if not value or any(p["name"] == value and p["id"] != provider_id for p in self.providers()):
                    raise StoreError("그 이름은 쓸 수 없습니다(비었거나 이미 있음)")
            clean[key] = value.strip() if isinstance(value, str) else value
        if not clean:
            return
        # 한도·지시만 고쳤으면 연결 상태는 그대로 둔다. 키·모델·주소를 고쳤을 때만 다시 확인하게 한다.
        recheck = bool(set(clean) & {"model", "env_key", "api_kind", "base_url"})
        with self._db() as db:
            db.execute(f"UPDATE providers SET {', '.join(k + '=?' for k in clean)}"
                       + (", status='unchecked'" if recheck else "") + " WHERE id=?",
                       (*clean.values(), provider_id))

    def set_provider_status(self, provider_id: int, status: str, note: str = "") -> None:
        if self.pool:
            return self.pool.set_provider_status(provider_id, status, note)
        with self._db() as db:
            db.execute("UPDATE providers SET status=?, status_note=?, checked=? WHERE id=?",
                       (status, note[:300], _now(), provider_id))

    def calls_today(self, name: str) -> int:
        if self.pool:
            return self.pool.calls_today(name)
        """오늘 이 AI 를 부른 횟수(성공한 것). 하루 한도를 지키는 데 쓴다."""
        today = schedule.now().strftime("%Y-%m-%d")
        return self._rows("SELECT COALESCE(SUM(n),0) AS n FROM calls WHERE name=? AND day=?",
                          name, today)[0]["n"]

    def count_call(self, name: str) -> None:
        if self.pool:
            self.pool.count_call(name)
            self.pool.count_member(self.member)
            return
        today = schedule.now().strftime("%Y-%m-%d")
        with self._db() as db:
            db.execute("INSERT INTO calls(name,day,n) VALUES(?,?,1) "
                       "ON CONFLICT(name,day) DO UPDATE SET n=n+1", (name, today))

    def calls_month(self, name: str) -> int:
        if self.pool:
            return self.pool.calls_month(name)
        return self._rows("SELECT COALESCE(SUM(n),0) AS n FROM calls WHERE name=? AND day LIKE ?",
                          name, _month() + "%")[0]["n"]

    # ───────────────────────────────────────────── 사용량 한도 (횟수)
    def limits_of(self, provider: dict) -> tuple[int, int]:
        """이 AI 의 (하루, 한 달) 한도. 따로 적지 않았으면 프리셋. 0 은 «제한 없음»."""
        if self.pool:
            return self.pool.limits_of(provider)
        day, month = USAGE_PRESETS.get(self.settings()["usage_preset"], USAGE_PRESETS[DEFAULT_PRESET])
        return provider.get("daily_limit") or day, provider.get("monthly_limit") or month

    def blocked_by_limit(self, provider: dict) -> str:
        """한도 때문에 이 AI 를 부르면 안 되는 까닭. 불러도 되면 빈 문자열."""
        day, month = self.limits_of(provider)
        name = provider["name"]
        if day and self.calls_today(name) >= day:
            return f"오늘 한도 {day}회를 다 썼습니다"
        if month and self.calls_month(name) >= month:
            return f"이번 달 한도 {month}회를 다 썼습니다"
        return ""

    def set_quota(self, provider_id: int, text: str) -> None:
        """공급사가 응답에 실어 준 남은 한도. 우리가 센 값이 아니라 **그 회사가 말한 값**이다."""
        if self.pool:
            return self.pool.set_quota(provider_id, text)
        with self._db() as db:
            db.execute("UPDATE providers SET quota_seen=?, quota_at=? WHERE id=?", (text[:120], _now(), provider_id))

    # ───────────────────────────────────────────── 고객(내가 키를 준 사람)의 이용 한도
    def member_limit(self, key_id: int) -> int:
        """고객 한 사람의 월 한도(회). 0 은 제한 없음."""
        row = self._rows("SELECT monthly_limit FROM members WHERE key_id=?", key_id)
        if row and row[0]["monthly_limit"] >= 0:
            return row[0]["monthly_limit"]
        return MEMBER_PRESETS.get(self.settings()["member_preset"], MEMBER_PRESETS[DEFAULT_PRESET])

    def set_member(self, key_id: int, *, name: str = "", monthly_limit: int | None = None) -> None:
        with self._db() as db:
            db.execute("INSERT INTO members(key_id,name) VALUES(?,?) ON CONFLICT(key_id) DO UPDATE SET "
                       "name=CASE WHEN excluded.name='' THEN name ELSE excluded.name END", (key_id, name.strip()))
            if monthly_limit is not None:
                db.execute("UPDATE members SET monthly_limit=? WHERE key_id=?", (max(-1, int(monthly_limit)), key_id))

    def member_used(self, key_id: int) -> int:
        return self._rows("SELECT COALESCE(SUM(n),0) AS n FROM member_calls WHERE key_id=? AND month=?",
                          key_id, _month())[0]["n"]

    def count_member(self, key_id: int) -> None:
        if not key_id:
            return
        with self._db() as db:
            db.execute("INSERT INTO member_calls(key_id,month,n) VALUES(?,?,1) "
                       "ON CONFLICT(key_id,month) DO UPDATE SET n=n+1", (key_id, _month()))

    def members(self) -> list[dict]:
        rows = self._rows("SELECT * FROM members ORDER BY key_id")
        for row in rows:
            row["limit"], row["used"] = self.member_limit(row["key_id"]), self.member_used(row["key_id"])
        return rows

    def my_usage(self) -> tuple[int, int]:
        """(이번 달 쓴 횟수, 한도). 고객 작업 공간에서만 뜻이 있다. 한도 0 은 제한 없음."""
        if not self.pool or not self.member:
            return 0, 0
        return self.pool.member_used(self.member), self.pool.member_limit(self.member)

    def member_blocked(self) -> str:
        used, limit = self.my_usage()
        if self.pool and self.member and limit and used >= limit:
            return f"이번 달 이용 한도({limit}회)를 다 썼어요. 다음 달에 다시 쓸 수 있습니다"
        return ""

    # ───────────────────────────────────────────── AI 키 보관 (암호로 잠가 둔다)
    def set_provider_key(self, provider_id: int, key: str) -> None:
        from . import vault
        if self.pool:
            raise StoreError("AI 연결은 이 작업 공간에서 바꿀 수 없습니다")
        self.provider(provider_id)
        key = (key or "").strip()
        if len(key) < 8 or any(ch.isspace() for ch in key):
            raise StoreError("키가 너무 짧거나 빈칸이 들어 있습니다. 다시 복사해 붙여 주세요")
        with self._db() as db:
            db.execute("INSERT INTO secrets(provider_id,blob,saved) VALUES(?,?,?) "
                       "ON CONFLICT(provider_id) DO UPDATE SET blob=excluded.blob, saved=excluded.saved",
                       (provider_id, vault.seal(key), _now()))
            # 키를 넣은 순간 예시가 아니다 — [예시 지우기] 에 같이 지워지면 안 된다
            db.execute("UPDATE providers SET status='unchecked', example=0 WHERE id=?", (provider_id,))

    def provider_key(self, provider_id: int) -> str:
        """잠가 둔 키를 푼다. 없으면 빈 글자. **화면·기록에 내보내지 않는다** — AI 를 부를 때만 쓴다."""
        from . import vault
        if self.pool:
            return self.pool.provider_key(provider_id)
        row = self._rows("SELECT blob FROM secrets WHERE provider_id=?", provider_id)
        return vault.open_(row[0]["blob"]) if row else ""

    def delete_provider(self, provider_id: int) -> str:
        if self.pool:
            raise StoreError("AI 연결은 이 작업 공간에서 바꿀 수 없습니다")
        name = self.provider(provider_id)["name"]
        with self._db() as db:
            db.execute("DELETE FROM providers WHERE id=?", (provider_id,))
            db.execute("DELETE FROM secrets WHERE provider_id=?", (provider_id,))
            db.execute("UPDATE duty SET main='' WHERE main=?", (name,))
            db.execute("UPDATE duty SET backup='' WHERE backup=?", (name,))
        return name

    # ───────────────────────────────────────────── 업무별 담당 (맡는 AI · 막히면 넘길 AI)
    def duty(self) -> dict[str, tuple[str, str]]:
        if self.pool:
            return self.pool.duty()
        return {r["task"]: (r["main"], r["backup"]) for r in self._rows("SELECT * FROM duty")}

    def set_duty(self, task: str, main: str, backup: str = "") -> None:
        if self.pool:
            raise StoreError("담당은 이 작업 공간에서 바꿀 수 없습니다")
        names = {p["name"] for p in self.providers()}
        for name in (main, backup):
            if name and name not in names:
                raise StoreError(f"«{name}» 이라는 AI 가 없습니다")
        self.set_setting("duty_auto", "0")               # 사람이 정했으면 그대로 따른다
        with self._db() as db:
            db.execute("INSERT INTO duty(task,main,backup) VALUES(?,?,?) ON CONFLICT(task) DO UPDATE SET "
                       "main=excluded.main, backup=excluded.backup", (task, main, "" if backup == main else backup))

    # ───────────────────────────────────────────── 자주 쓰는 명령
    def favorites(self) -> list[dict]:
        return self._rows("SELECT * FROM favorites ORDER BY id DESC")

    def add_favorite(self, text: str, task: str = "") -> None:
        text = (text or "").strip()
        if not text:
            raise StoreError("저장할 명령을 적어 주세요")
        if any(f["text"] == text for f in self.favorites()):
            return
        with self._db() as db:
            db.execute("INSERT INTO favorites(text,task,created) VALUES(?,?,?)", (text[:500], task, _now()))

    def delete_favorite(self, fav_id: int) -> None:
        with self._db() as db:
            db.execute("DELETE FROM favorites WHERE id=?", (fav_id,))

    def providers(self, only_enabled: bool = False) -> list[dict]:
        if self.pool:
            return self.pool.providers(only_enabled)
        rows = self._rows("SELECT * FROM providers ORDER BY id")
        keyed = {r["provider_id"] for r in self._rows("SELECT provider_id FROM secrets")}
        for row in rows:
            row["task_list"] = split_tasks(row["tasks"])
            row["has_key"] = row["id"] in keyed
            try:
                row["models"] = json.loads(row.get("task_models") or "{}")
            except ValueError:
                row["models"] = {}
        return [r for r in rows if r["enabled"]] if only_enabled else rows

    def toggle_provider(self, provider_id: int) -> bool:
        if self.pool:
            return self.pool.toggle_provider(provider_id)
        return self._toggle("providers", provider_id)

    @staticmethod
    def can_work(provider: dict) -> bool:
        """지금 일을 받을 수 있는가 — 구독 계정이거나, 키가 들어 있다."""
        if provider["connect"] == "pc" or provider.get("has_key"):
            return True
        return bool(provider.get("env_key") and os.environ.get(provider["env_key"]))

    @staticmethod
    def server_ai() -> bool:
        """서버가 AI 회사를 직접 부르는가. **기본은 아니다** — 일은 모두 내 PC 의 Aside 가 구독 계정으로 한다.

        서버 설정 `ROUTINE_HUB_SERVER_AI=1` 일 때만 켜진다(화면에는 스위치가 없다). 켜면 쓴 만큼 돈이 든다.
        """
        return os.environ.get("ROUTINE_HUB_SERVER_AI", "").strip() == "1"

    def candidates(self) -> list[dict]:
        """담당 후보. 진짜 AI 가 하나라도 있으면 **예시 AI 는 뺀다.** 일할 수 있는 AI 가 먼저 온다.

        먼저 등록했다는 까닭만으로 키 없는 예시가 일을 받으면, 방금 키를 넣은 진짜 AI 가 놀게 된다.
        """
        rows = self.providers(only_enabled=True)
        if not self.server_ai():
            rows = [r for r in rows if r["connect"] == "pc"]      # 서버는 부르지 않는다 — PC 가 하는 계정만
        if any(not r["example"] for r in rows):
            rows = [r for r in rows if not r["example"]]
        return sorted(rows, key=lambda r: not self.can_work(r))      # 안정 정렬 — 같은 쪽 안에서는 등록 순서

    # ── 자동 담당: 연결된 회사들끼리 일을 나눈다. 사람이 고르지 않아도 «명령» 이 바로 간다.
    def auto_on(self) -> bool:
        if self.pool:
            return self.pool.auto_on()
        return self.settings()["duty_auto"] != "0"

    @staticmethod
    def able(provider: dict, task: str) -> bool:
        """이 AI 가 이 일을 맡는가 — «시킬 일» 에 들어 있는 일만. [연결] 은 그 회사가 할 수 있는 일을 모두 넣어 둔다."""
        return task in provider["task_list"]

    def ready(self, provider: dict) -> bool:
        """서버가 지금 바로 부를 수 있는가 — 연결 코드가 있고, 연결에 실패한 상태가 아니다."""
        return (self.server_ai() and provider["connect"] == "api" and self.can_work(provider)
                and provider["status"] != "failed")

    def ranked(self, task: str) -> list[str]:
        """이 일을 맡을 차례. 바로 부를 수 있는 회사가 먼저(일마다 추천 순서), 그다음 내 PC 구독, 마지막이 막힌 회사."""
        if self.pool:
            return self.pool.ranked(task)
        from .catalog import TASK_BEST
        best = TASK_BEST.get(task, ())

        def order(p: dict) -> tuple:
            brand = p.get("brand") or ""                  # [연결] 로 붙인 것만 추천 순서를 따른다. 나머지는 등록 순서
            tier = 0 if self.ready(p) else 1 if p["connect"] == "pc" else 2
            return (tier, best.index(brand) if brand in best else 50, p["id"])
        return [p["name"] for p in sorted((p for p in self.candidates() if self.able(p, task)), key=order)]

    def has_ready_ai(self) -> bool:
        """진짜 AI 가 하나라도 쓸 수 있게 연결돼 있는가. 없으면 화면이 «먼저 연결» 을 안내한다."""
        return any(not p["example"] and (self.ready(p) or p["connect"] == "pc") for p in self.candidates())

    def set_models(self, provider_id: int, model: str, by_task: dict) -> None:
        """연결할 때 고른 모델을 적어 둔다. 연결 상태는 건드리지 않는다."""
        if self.pool:
            raise StoreError("AI 연결은 이 작업 공간에서 바꿀 수 없습니다")
        with self._db() as db:
            db.execute("UPDATE providers SET model=?, task_models=? WHERE id=?",
                       (model, json.dumps(by_task, ensure_ascii=False), provider_id))

    @staticmethod
    def model_for(provider: dict, task: str) -> str:
        return provider["models"].get(task) or provider["model"]

    def assignments(self) -> dict[str, list[str]]:
        """업무별 담당표 — 업무 낱말 → 맡은 AI 이름들(1순위부터). 후보는 `candidates()`."""
        table: dict[str, list[str]] = {}
        for row in self.candidates():
            for task in row["task_list"]:
                table.setdefault(task, []).append(row["name"])
        return table

    def pick(self, task: str) -> str:
        """이 업무를 맡을 AI 이름. 없으면 빈 문자열 — 화면이 «담당 없음» 으로 알린다.

        담당을 따로 정해 두었으면(연결 화면의 «글쓰기: [Claude]») 그 AI, 아니면 그 일을 맡겠다고 한 첫 AI.
        """
        if self.auto_on():
            return (self.ranked(task) or [""])[0]
        live = {p["name"] for p in self.candidates()}
        main, backup = self.duty().get(task, ("", ""))
        for name in (main, backup):
            if name in live:
                return name
        return (self.assignments().get(task) or [""])[0]

    # ───────────────────────────────────────────── 루틴
    def add_routine(self, name: str, *, cadence: str = "daily", at: str = "",
                    steps: list[dict] | None = None, deliver: str = "",
                    needs_approval: bool = True, example: bool = False, owner: str = "사장님",
                    rules_ref: str = "", rules_text: str = "", worker: str = "", timeout_min: int = 0,
                    mode: str = "") -> int:
        name = (name or "").strip()
        if not name:
            raise StoreError("루틴 이름을 적어 주세요")
        if cadence not in CADENCE:
            raise StoreError("언제 돌릴지는 매일·매주·매시간·시간대 반복·손으로 중에서 고릅니다")
        steps = [s for s in (steps or []) if (s.get("task") or "").strip()]
        if not steps:
            raise StoreError("무엇을 할지 한 단계 이상 적어 주세요")
        try:
            schedule.parse(cadence, at)
        except schedule.ScheduleError as exc:
            raise StoreError(str(exc)) from None
        mode = mode if mode in ROUTINE_MODES else ""
        if mode == "pc":
            needs_approval = False                    # PC 실행형은 보고만 남긴다 — 발행·검수는 그 스킬 규칙이 맡는다
        elif any(s["task"] in ALWAYS_REVIEW for s in steps):
            needs_approval = True                     # 글·그림·영상이 든 루틴은 사람 확인을 끌 수 없다
        with self._db() as db:
            cur = db.execute(
                "INSERT INTO routines(name,cadence,at,steps,deliver,needs_approval,example,created,owner,"
                "rules_ref,rules_text,worker,timeout_min,mode) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (name, cadence, at.strip(), json.dumps(steps, ensure_ascii=False), deliver.strip(),
                 int(needs_approval), int(example), _now(), owner if owner in ROUTINE_OWNERS else "사장님",
                 rules_ref.strip()[:120], rules_text.strip()[:6000], worker.strip()[:60], _minutes(timeout_min), mode))
            return cur.lastrowid

    def routines(self, trashed: bool = False) -> list[dict]:
        rows = self._rows("SELECT * FROM routines WHERE " + ("deleted<>''" if trashed else "deleted=''") + " ORDER BY id")
        for row in rows:
            row["step_list"] = json.loads(row["steps"] or "[]")
            row["made_by"] = "템플릿" if row["example"] else (row["owner"] or "사장님")
        return rows

    def update_routine(self, routine_id: int, **changes) -> dict:
        """루틴을 고친다. 만들 때와 같은 검사를 거친다. 고치기 전 모습을 돌려준다(되돌리기용)."""
        before = self.routine(routine_id)
        allowed = {"name", "cadence", "at", "steps", "deliver", "needs_approval", "enabled", "rules_ref", "rules_text",
                   "worker", "timeout_min", "mode"}
        new = {k: v for k, v in changes.items() if k in allowed and v is not None}
        name = str(new.get("name", before["name"])).strip()
        if not name:
            raise StoreError("루틴 이름을 적어 주세요")
        cadence, at = new.get("cadence", before["cadence"]), str(new.get("at", before["at"]))
        if cadence not in CADENCE:
            raise StoreError("언제 돌릴지는 매일·매주·매시간·시간대 반복·손으로 중에서 고릅니다")
        steps = [s for s in new.get("steps", before["step_list"]) if (s.get("task") or "").strip()]
        if not steps:
            raise StoreError("무엇을 할지 한 단계 이상 적어 주세요")
        try:
            schedule.parse(cadence, at)
        except schedule.ScheduleError as exc:
            raise StoreError(str(exc)) from None
        review = bool(new.get("needs_approval", before["needs_approval"]))
        mode = new.get("mode", before["mode"])
        mode = mode if mode in ROUTINE_MODES else ""
        if mode == "pc":
            review = False
        elif any(s["task"] in ALWAYS_REVIEW for s in steps):
            review = True
        with self._db() as db:
            db.execute("UPDATE routines SET worker=?, timeout_min=?, mode=? WHERE id=?",
                       (str(new.get("worker", before["worker"])).strip()[:60],
                        _minutes(new.get("timeout_min", before["timeout_min"])), mode, routine_id))
            db.execute("UPDATE routines SET name=?, cadence=?, at=?, steps=?, deliver=?, needs_approval=?, enabled=?, "
                       "rules_ref=?, rules_text=? WHERE id=?",
                       (name, cadence, at.strip(), json.dumps(steps, ensure_ascii=False),
                        str(new.get("deliver", before["deliver"])).strip(), int(review),
                        int(bool(new.get("enabled", before["enabled"]))),
                        str(new.get("rules_ref", before["rules_ref"])).strip()[:120],
                        str(new.get("rules_text", before["rules_text"])).strip()[:6000], routine_id))
        return before

    def trash_routine(self, routine_id: int) -> str:
        """휴지통에 넣는다. 7일 안에는 되살릴 수 있다. 돌지 않는다."""
        name = self.routine(routine_id)["name"]
        with self._db() as db:
            db.execute("UPDATE routines SET deleted=? WHERE id=?", (_now(), routine_id))
        return name

    def restore_routine(self, routine_id: int) -> str:
        with self._db() as db:
            row = db.execute("SELECT name FROM routines WHERE id=? AND deleted<>''", (routine_id,)).fetchone()
            if row is None:
                raise StoreError("휴지통에 그 루틴이 없습니다(7일이 지났거나 이미 되살렸습니다)")
            db.execute("UPDATE routines SET deleted='' WHERE id=?", (routine_id,))
            return row["name"]

    def trash(self) -> list[dict]:
        """휴지통. 7일이 지난 것은 이때 아주 지운다."""
        limit = (schedule.now() - schedule.timedelta(days=TRASH_DAYS)).strftime("%Y-%m-%d %H:%M")
        with self._db() as db:
            # Aside 쪽 일정이 아직 남아 있는 것은 정리될 때까지 둔다(안 그러면 Aside 에 주인 없는 일정이 남는다)
            db.execute("DELETE FROM routines WHERE deleted<>'' AND deleted<? AND aside_id=''", (limit,))
        return [r for r in self.routines(trashed=True) if r["deleted"] >= limit]

    def link_routine(self, routine_id: int, aside_id: str, sig: str) -> None:
        """Aside 쪽 깨우기 일정과 이었다(aside_id 가 비면 끊었다). 휴지통의 루틴도 된다."""
        with self._db() as db:
            db.execute("UPDATE routines SET aside_id=?, aside_sig=? WHERE id=?",
                       (str(aside_id).strip()[:120], sig if str(aside_id).strip() else "", routine_id))

    def woke(self, routine_id: int) -> None:
        with self._db() as db:
            db.execute("UPDATE routines SET last_woken=? WHERE id=?", (_now(), routine_id))

    # ───────────────────────────────────────────── Aside 가 바꾼 것(되돌리기) · 바라는 기능
    def log_change(self, kind: str, what: str, routine_id: int | None = None, before: dict | None = None) -> int:
        keep = {k: before[k] for k in ("name", "cadence", "at", "step_list", "deliver", "needs_approval", "enabled",
                                       "rules_ref", "rules_text") if before and k in before}
        with self._db() as db:
            return db.execute("INSERT INTO changes(kind,what,routine_id,before,created) VALUES(?,?,?,?,?)",
                              (kind, what[:300], routine_id, json.dumps(keep, ensure_ascii=False), _now())).lastrowid

    def changes(self, limit: int = 20) -> list[dict]:
        return self._rows("SELECT * FROM changes ORDER BY id DESC LIMIT ?", limit)

    def undo_change(self, change_id: int) -> str:
        rows = self._rows("SELECT * FROM changes WHERE id=?", change_id)
        if not rows or rows[0]["undone"]:
            raise StoreError("이미 되돌렸거나 없는 기록입니다")
        c = rows[0]
        if c["kind"] == "create":
            self.trash_routine(c["routine_id"])
        elif c["kind"] == "delete":
            self.restore_routine(c["routine_id"])
        else:
            old = json.loads(c["before"] or "{}")
            old["steps"] = old.pop("step_list", None)
            try:
                self.update_routine(c["routine_id"], **old)
            except StoreError:
                raise StoreError("그 루틴이 지금은 없어 되돌리지 못했습니다") from None
        with self._db() as db:
            db.execute("UPDATE changes SET undone=1 WHERE id=?", (change_id,))
        return c["what"]

    def add_gap(self, title: str, detail: str = "", wanted: str = "") -> int:
        title = (title or "").strip()
        if not title:
            raise StoreError("무엇이 부족한지 title 에 한 줄로 적어 주세요")
        with self._db() as db:
            return db.execute("INSERT INTO gaps(title,detail,wanted,created) VALUES(?,?,?,?)",
                              (title[:200], (detail or "")[:4000], (wanted or "")[:2000], _now())).lastrowid

    def gaps(self, only_open: bool = True) -> list[dict]:
        return self._rows("SELECT * FROM gaps " + ("WHERE status='open' " if only_open else "") + "ORDER BY id DESC LIMIT 100")

    def close_gap(self, gap_id: int) -> None:
        with self._db() as db:
            db.execute("UPDATE gaps SET status='done', closed=? WHERE id=?", (_now(), gap_id))

    def toggle_routine(self, routine_id: int) -> bool:
        return self._toggle("routines", routine_id)

    def routine(self, routine_id: int) -> dict:
        for row in self.routines():
            if row["id"] == routine_id:
                return row
        raise StoreError("그 번호의 루틴이 없습니다")

    def delete_routine(self, routine_id: int) -> str:
        """루틴만 지운다. 지난 실행 기록과 승인함은 남긴다."""
        row = self.routine(routine_id)
        with self._db() as db:
            if row["aside_id"]:                       # Aside 쪽 일정이 남아 있다 — 다음 동기화가 정리할 때까지 숨겨 둔다
                db.execute("UPDATE routines SET deleted='2000-01-01 00:00' WHERE id=?", (routine_id,))
            else:
                db.execute("DELETE FROM routines WHERE id=?", (routine_id,))
            db.execute("DELETE FROM slots WHERE routine_id=?", (routine_id,))
        return row["name"]

    def claim_slot(self, routine_id: int, slot: str) -> bool:
        """이 때(slot)를 내가 맡는다. 이미 누가 맡았으면 False — 두 번 도는 것을 막는 자물쇠."""
        with self._db() as db:
            return db.execute("INSERT OR IGNORE INTO slots(routine_id,slot) VALUES(?,?)",
                              (routine_id, slot)).rowcount == 1

    def last_run(self, routine_id: int) -> dict | None:
        rows = self._rows("SELECT * FROM runs WHERE routine_id=? AND example=0 ORDER BY id DESC LIMIT 1",
                          routine_id)
        return rows[0] if rows else None

    def is_running(self, routine_id: int, within_minutes: int = 30) -> bool:
        last = self.last_run(routine_id)
        if not last or last["status"] != "running":
            return False
        try:
            began = schedule.datetime.strptime(last["started"], "%Y-%m-%d %H:%M")
        except ValueError:
            return False
        return (schedule.now() - began).total_seconds() < within_minutes * 60

    def finish_run(self, run_id: int, **changes) -> None:
        allowed = {"status", "seconds", "provider", "note", "result", "tokens_in", "tokens_out", "cost_won"}
        clean = {k: v for k, v in changes.items() if k in allowed}
        if "note" in clean:
            clean["note"] = str(clean["note"])[:500]
        with self._db() as db:
            db.execute(f"UPDATE runs SET {', '.join(k + '=?' for k in clean)} WHERE id=?",
                       (*clean.values(), run_id))

    def _toggle(self, table: str, row_id: int) -> bool:
        with self._db() as db:
            row = db.execute(f"SELECT enabled FROM {table} WHERE id=?", (row_id,)).fetchone()
            if row is None:
                raise StoreError("그 번호가 없습니다")
            db.execute(f"UPDATE {table} SET enabled=? WHERE id=?", (0 if row["enabled"] else 1, row_id))
            return not row["enabled"]

    # ───────────────────────────────────────────── 실행 기록
    def add_run(self, title: str, *, routine_id: int | None = None, source: str = "화면",
                provider: str = "", status: str = "waiting", seconds: float = 0,
                cost_won: int = 0, note: str = "", started: str = "", example: bool = False,
                result: str = "", tokens_in: int = 0, tokens_out: int = 0) -> int:
        if not (title or "").strip():
            raise StoreError("시킬 일을 적어 주세요")
        with self._db() as db:
            cur = db.execute(
                "INSERT INTO runs(routine_id,title,source,started,seconds,provider,cost_won,status,note,"
                "example,result,tokens_in,tokens_out) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (routine_id, title.strip(), source, started or _now(), seconds, provider,
                 cost_won, status, note[:500], int(example), result, tokens_in, tokens_out))
            return cur.lastrowid

    def runs(self, limit: int = 50) -> list[dict]:
        return self._rows("SELECT * FROM runs ORDER BY id DESC LIMIT ?", limit)

    def run(self, run_id: int) -> dict:
        rows = self._rows("SELECT * FROM runs WHERE id=?", run_id)
        if not rows:
            raise StoreError("그 번호의 기록이 없습니다")
        return rows[0]

    # ───────────────────────────────────────────── 지켜보는 주소
    def page(self, url: str) -> dict | None:
        rows = self._rows("SELECT * FROM pages WHERE url=?", url)
        return rows[0] if rows else None

    def pages(self) -> list[dict]:
        return self._rows("SELECT url,title,first_seen,checked,changed FROM pages ORDER BY checked DESC")

    def save_page(self, url: str, title: str, body: str, digest: str) -> tuple[str, str]:
        """읽은 것을 지난번 것과 견주고 새것으로 바꿔 둔다. → («new»|«same»|«changed», 지난번 글)"""
        old = self.page(url)
        now = _now()
        with self._db() as db:
            if old is None:
                db.execute("INSERT INTO pages(url,title,digest,body,first_seen,checked) VALUES(?,?,?,?,?,?)",
                           (url, title, digest, body, now, now))
                return "new", ""
            if old["digest"] == digest:
                db.execute("UPDATE pages SET checked=? WHERE url=?", (now, url))
                return "same", old["body"]
            db.execute("UPDATE pages SET title=?, digest=?, body=?, checked=?, changed=? WHERE url=?",
                       (title, digest, body, now, now, url))
            return "changed", old["body"]

    def forget_page(self, url: str) -> None:
        with self._db() as db:
            if not db.execute("DELETE FROM pages WHERE url=?", (url,)).rowcount:
                raise StoreError("그 주소는 지켜보는 목록에 없습니다")

    # ───────────────────────────────────────────── 승인함 → 발행 대기
    def add_approval(self, title: str, body: str = "", *, routine_id: int | None = None,
                     provider: str = "", example: bool = False, task: str = "",
                     prompt: str = "", parent: int = 0) -> int:
        """항상 «승인 기다림» 으로 들어간다. 상태를 정해서 넣는 길이 없다."""
        if not (title or "").strip():
            raise StoreError("제목이 없습니다")
        with self._db() as db:
            cur = db.execute(
                "INSERT INTO approvals(routine_id,title,body,provider,example,created,task,prompt,parent)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (routine_id, title.strip(), body, provider, int(example), _now(), task, prompt, parent))
            return cur.lastrowid

    def approvals(self, status: str | None = None) -> list[dict]:
        if status:
            return self._rows("SELECT * FROM approvals WHERE status=? ORDER BY id", status)
        return self._rows("SELECT * FROM approvals ORDER BY id")

    def decide(self, approval_id: int, *, approve: bool, by: str, note: str = "") -> str:
        by = (by or "").strip()
        if not by:
            raise StoreError("확인한 사람 이름을 적어 주세요. 이름 없는 승인은 받지 않습니다")
        with self._db() as db:
            row = db.execute("SELECT status FROM approvals WHERE id=?", (approval_id,)).fetchone()
            if row is None:
                raise StoreError("그 번호가 없습니다")
            if row["status"] != "draft":
                raise StoreError("이미 처리한 것입니다")
            status = "approved" if approve else "rejected"
            db.execute("UPDATE approvals SET status=?, approved_by=?, note=?, decided=? WHERE id=?",
                       (status, by, note.strip(), _now(), approval_id))
            return status

    def approval(self, approval_id: int) -> dict:
        rows = self._rows("SELECT * FROM approvals WHERE id=?", approval_id)
        if not rows:
            raise StoreError("그 번호가 없습니다")
        return rows[0]

    def mark_revised(self, approval_id: int, *, by: str, note: str) -> None:
        """«고쳐서 다시» — 앞엣것은 닫는다. 승인이 아니므로 발행 대기로 가지 않는다."""
        with self._db() as db:
            done = db.execute("UPDATE approvals SET status='revised', approved_by=?, note=?, decided=? "
                              "WHERE id=? AND status='draft'",
                              (by.strip(), note.strip()[:300], _now(), approval_id)).rowcount
        if not done:
            raise StoreError("승인 기다리는 것만 고쳐서 다시 만들 수 있습니다")

    def publish_queue(self) -> list[dict]:
        """발행 대기 — 사람이 승인한 것만. Aside·확장 프로그램이 읽어 가는 목록."""
        return self.approvals("approved")

    def published_today(self) -> int:
        today = schedule.now().strftime("%Y-%m-%d")
        return self._rows("SELECT COUNT(*) AS n FROM approvals WHERE status='published' AND decided LIKE ?",
                          today + "%")[0]["n"]

    def publish_left_today(self) -> int:
        """오늘 더 올려도 되는 편수. 0 이면 PC 쪽에 더 내주지 않는다(계정 보호)."""
        try:
            per_day = max(0, int(self.settings()["publish_per_day"] or 0))
        except ValueError:
            per_day = 3
        return max(0, per_day - self.published_today())

    def mark_published(self, approval_id: int, url: str = "") -> None:
        url = (url or "").strip()[:500]
        if url and not url.startswith(("https://", "http://")):
            raise StoreError("올린 글 주소는 https:// 로 시작해야 합니다")
        with self._db() as db:
            done = db.execute("UPDATE approvals SET status='published', decided=?, published_url=? "
                              "WHERE id=? AND status='approved'", (_now(), url, approval_id)).rowcount
        if not done:
            raise StoreError("발행 대기에 있는 것만 «발행함» 으로 바꿀 수 있습니다")

    # ───────────────────────────────────────────── PC 에서 할 일
    def add_pc_job(self, title: str, body: str, *, task: str = "", provider: str = "",
                   routine_id: int | None = None, run_id: int | None = None, step: int = 0,
                   so_far: list | None = None, kind: str = "", priority: str = "normal", origin: str = "",
                   parent_id: int | None = None, thread_id: str = "", target: str = "") -> int:
        kind = kind or ("routine_run" if run_id and routine_id else "task")
        with self._db() as db:
            return db.execute(
                "INSERT INTO pc_jobs(title,body,task,provider,routine_id,created,run_id,step,so_far,kind,priority,"
                "origin,parent_id,made_at,thread_id,target) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ((title or "PC 할 일").strip()[:200], body, task, provider, routine_id, _now(), run_id, step,
                 json.dumps(so_far or [], ensure_ascii=False), kind, "now" if priority == "now" else "normal",
                 origin[:20000], parent_id, _stamp(), str(thread_id)[:40], str(target).strip()[:60])).lastrowid

    def waiting_on_pc(self, routine_id: int) -> bool:
        """이 루틴이 PC 에 맡긴 일이 아직 안 돌아왔는가(되묻는 중인 것도 포함)."""
        return bool(self._rows("SELECT 1 FROM pc_jobs WHERE routine_id=? AND status IN ('todo','asking') LIMIT 1",
                               routine_id))

    def job(self, job_id: int) -> dict:
        rows = self._rows("SELECT * FROM pc_jobs WHERE id=?", job_id)
        if not rows:
            raise StoreError("그 번호의 일이 없습니다")
        return rows[0]

    def free_jobs(self, worker: str | None = None) -> list[dict]:
        """지금 가져갈 수 있는 일 — 아직 안 끝났고, 아무도 맡지 않았거나 맡은 시간이 지난 것. 급한 것이 먼저.

        worker 를 주면 그 PC 가 받을 수 있는 것만(받을 PC 가 정해지지 않았거나 그 PC 인 일).
        """
        rows = self._rows("SELECT * FROM pc_jobs WHERE status='todo' AND (lease_until='' OR lease_until<?) "
                          "ORDER BY (priority='now') DESC, id", _stamp())
        return rows if worker is None else [j for j in rows if not j["target"] or _same_pc(j["target"], worker)]

    def release_lost(self, worker: str) -> int:
        """이 다리가 받아 놓고 잃어버린 임대를 대기열로 돌린다(다리가 다시 켜졌을 때). 돌린 수."""
        if not worker:
            return 0
        with self._db() as db:
            return db.execute("UPDATE pc_jobs SET lease_id='', lease_until='', progress='' WHERE status='todo' AND worker=? "
                              "AND lease_until>=?", (worker[:60], _stamp())).rowcount

    def unclaim(self, job_ids: list[int]) -> None:
        """방금 맡긴 일을 도로 대기열에(받을 연결이 끊겨 답을 못 보냈을 때)."""
        with self._db() as db:
            for job_id in job_ids:
                db.execute("UPDATE pc_jobs SET lease_id='', lease_until='', progress='' WHERE id=? AND status='todo'", (job_id,))

    def job_seconds(self, job: dict) -> float:
        """이 일(루틴이면 그 실행의 첫 일)을 PC 가 받은 때부터 지금까지 몇 초."""
        first = job
        if job.get("run_id") and job.get("routine_id"):
            rows = self._rows("SELECT * FROM pc_jobs WHERE run_id=? ORDER BY id LIMIT 1", job["run_id"])
            first = rows[0] if rows else job
        for text in (first.get("took_at") or "", first.get("made_at") or ""):
            try:
                return max(0.0, (schedule.now() - schedule.datetime.strptime(text, "%Y-%m-%d %H:%M:%S")).total_seconds())
            except ValueError:
                continue
        return 0.0

    def claim_jobs(self, limit: int = 3, worker: str = "", routine_id: int | None = None,
                   only_routines: bool = False) -> list[dict]:
        """일을 맡는다(15분 임대). 한 번에 한 일꾼만 — 같은 일이 두 번 나가지 않는다."""
        import secrets as _secrets
        until = _stamp(LEASE_MINUTES)
        got = []
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            only = ("AND routine_id=? " if routine_id else "") + ("AND kind='routine_run' " if only_routines else "")
            args = (_stamp(), routine_id) if routine_id else (_stamp(),)
            rows = db.execute("SELECT id, target FROM pc_jobs WHERE status='todo' AND (lease_until='' OR lease_until<?) " + only
                              + "ORDER BY (priority='now') DESC, id", args).fetchall()
            rows = [x for x in rows if not x["target"] or _same_pc(x["target"], worker)][:max(1, min(int(limit), 10))]
            for row in rows:
                lease = _secrets.token_hex(8)
                db.execute("UPDATE pc_jobs SET lease_id=?, lease_until=?, worker=?, "
                           "took_at=CASE WHEN took_at='' THEN ? ELSE took_at END WHERE id=?",
                           (lease, until, worker[:60], _stamp(), row["id"]))
                got.append(row["id"])
        return [self.job(i) for i in got]

    def touch_job(self, job_id: int, **changes) -> None:
        allowed = {"progress", "lease_until", "lease_id", "question", "options", "status", "summary", "outputs",
                   "made", "tries", "run_id", "priority", "aside_session", "notes"}
        clean = {k: v for k, v in changes.items() if k in allowed}
        if clean:
            with self._db() as db:
                db.execute(f"UPDATE pc_jobs SET {', '.join(k + '=?' for k in clean)} WHERE id=?",
                           (*clean.values(), job_id))

    def saw_worker(self, name: str, every: int = 0, version: str = "") -> None:
        """일꾼(문 지기) 하나가 다녀갔다. 일꾼마다 따로 적는다 — 노트북과 집 PC 가 서로 덮어쓰지 않는다."""
        name = (name or "").strip()[:60] or "Aside"
        with self._db() as db:
            db.execute("INSERT INTO workers(name,seen,every,version) VALUES(?,?,?,?) ON CONFLICT(name) DO UPDATE SET "
                       "seen=excluded.seen, every=CASE WHEN excluded.every>0 THEN excluded.every ELSE workers.every END, "
                       "version=CASE WHEN excluded.version<>'' THEN excluded.version ELSE workers.version END",
                       (name, _stamp(), max(0, int(every)), str(version)[:20]))
            db.execute("DELETE FROM workers WHERE seen<?", (_stamp(-7 * 24 * 60),))

    def workers(self) -> list[dict]:
        """다녀간 일꾼들, 가장 최근에 온 순서. ago 는 몇 분 전인지."""
        rows = self._rows("SELECT * FROM workers ORDER BY seen DESC")
        now = schedule.now()
        for row in rows:
            try:
                row["ago"] = max(0.0, (now - schedule.datetime.strptime(row["seen"], "%Y-%m-%d %H:%M:%S")).total_seconds() / 60)
            except ValueError:
                row["ago"] = 1e9
        return rows

    def bridges(self) -> list[dict]:
        """지금 붙어 있는 다리들 — 45초 안에 다녀간 일꾼(긴 대기는 25초마다 다시 붙는다)."""
        return [w for w in self.workers() if w["ago"] < 0.75]

    def held_by(self, worker: str) -> int:
        return len(self._rows("SELECT 1 FROM pc_jobs WHERE status='todo' AND worker=? AND lease_until>=?", worker[:60], _stamp()))

    def latest_thread(self) -> str:
        rows = self._rows("SELECT thread_id FROM pc_jobs WHERE thread_id<>'' ORDER BY id DESC LIMIT 1")
        return rows[0]["thread_id"] if rows else ""

    def thread_jobs(self, thread_id: str, limit: int = 30) -> list[dict]:
        rows = self._rows("SELECT * FROM pc_jobs WHERE thread_id=? ORDER BY id DESC LIMIT ?", thread_id, limit) if thread_id else []
        return rows[::-1]

    def thread_session(self, thread_id: str, before: int) -> str:
        """이 대화의 앞 차례가 쓴 Aside 세션. 없으면 빈 글(새 세션)."""
        rows = self._rows("SELECT aside_session FROM pc_jobs WHERE thread_id=? AND id<? AND aside_session<>'' "
                          "ORDER BY id DESC LIMIT 1", thread_id, before) if thread_id else []
        return rows[0]["aside_session"] if rows else ""

    def asking(self) -> list[dict]:
        return self._rows("SELECT * FROM pc_jobs WHERE status='asking' ORDER BY id")

    def answer_job(self, job_id: int, answer: str) -> int:
        """Aside 의 물음에 답한다. 문맥(물음과 답)을 붙인 새 일이 급한 일로 다시 나간다."""
        answer = (answer or "").strip()
        if not answer:
            raise StoreError("답을 적어 주세요")
        job = self.job(job_id)
        if job["status"] != "asking":
            raise StoreError("이미 답했거나 끝난 일입니다")
        body = f"{job['body']}\n\n[Aside 가 물은 것]\n{job['question']}\n\n[사장님의 답]\n{answer[:4000]}"
        new = self.add_pc_job(job["title"], body, task=job["task"], provider=job["provider"],
                              routine_id=job["routine_id"], run_id=job["run_id"], step=job["step"],
                              so_far=json.loads(job["so_far"] or "[]"), kind=job["kind"], priority="now",
                              origin=job["origin"], parent_id=job_id, thread_id=job["thread_id"], target=job["target"])
        with self._db() as db:
            db.execute("UPDATE pc_jobs SET status='answered', result=?, finished=? WHERE id=?",
                       (answer[:4000], _now(), job_id))
        return new

    def recent_pc_jobs(self, limit: int = 6) -> list[dict]:
        return self._rows("SELECT * FROM pc_jobs ORDER BY id DESC LIMIT ?", limit)

    def pc_jobs(self, status: str | None = "todo") -> list[dict]:
        if status:
            return self._rows("SELECT * FROM pc_jobs WHERE status=? ORDER BY id", status)
        return self._rows("SELECT * FROM pc_jobs ORDER BY id DESC LIMIT 50")

    def finish_pc_job(self, job_id: int, *, ok: bool, result: str = "") -> dict:
        with self._db() as db:
            row = db.execute("SELECT * FROM pc_jobs WHERE id=?", (job_id,)).fetchone()
            if row is None:
                raise StoreError("그 번호의 PC 할 일이 없습니다")
            if row["status"] != "todo":
                raise StoreError("이미 끝난 PC 할 일입니다")
            db.execute("UPDATE pc_jobs SET status=?, result=?, finished=? WHERE id=?",
                       ("done" if ok else "failed", result[:60000], _now(), job_id))
            return dict(row)

    # ───────────────────────────────────────────── 설정·예시
    def settings(self) -> dict[str, str]:
        saved = {r["key"]: r["value"] for r in self._rows("SELECT * FROM settings")}
        return {**DEFAULT_SETTINGS, **saved}

    def set_setting(self, key: str, value: str) -> None:
        if key not in DEFAULT_SETTINGS:
            raise StoreError("모르는 설정입니다")
        with self._db() as db:
            db.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                       "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))

    def example_count(self) -> int:
        return sum(self._rows(f"SELECT COUNT(*) AS n FROM {t} WHERE example=1")[0]["n"]
                   for t in ("providers", "routines", "runs", "approvals"))

    def clear_examples(self) -> int:
        count = self.example_count()
        with self._db() as db:
            gone = [r["id"] for r in db.execute("SELECT id FROM providers WHERE example=1")]
            for table in ("providers", "routines", "runs", "approvals"):
                db.execute(f"DELETE FROM {table} WHERE example=1")
            for pid in gone:
                db.execute("DELETE FROM secrets WHERE provider_id=?", (pid,))
            db.execute("INSERT INTO settings(key,value) VALUES('seeded','1') "
                       "ON CONFLICT(key) DO UPDATE SET value='1'")
        return count

    def was_seeded(self) -> bool:
        return bool(self._rows("SELECT 1 FROM settings WHERE key='seeded'"))

    def counts(self) -> dict:
        routines = self.routines()
        return {
            "providers": len(self.providers()),
            "routines": len(routines),
            "routines_on": sum(1 for r in routines if r["enabled"]),
            "waiting": len(self.approvals("draft")),
            "queue": len(self.publish_queue()),
            "pc": len(self.pc_jobs()),
            "failed": sum(1 for r in self.runs(200) if r["status"] == "failed"),
            "calls_today": sum(self.calls_today(p["name"]) for p in self.providers()),
        }


def guess_kind(name: str, vendor: str = "") -> str:
    """이름·회사로 회사 규격을 짐작한다. 모르면 가장 널리 쓰는 OpenAI 규격."""
    text = f"{name} {vendor}".lower()
    if "claude" in text or "anthropic" in text:
        return "anthropic"
    if "gemini" in text or "google" in text or "나노바나나" in text:
        return "gemini"
    return "openai"


def _month() -> str:
    return schedule.now().strftime("%Y-%m")


def _clean_url(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    if url and not url.startswith(("https://", "http://localhost", "http://127.0.0.1")):
        raise StoreError("주소는 https:// 로 시작해야 합니다 (내 PC 의 Ollama 는 http://localhost 가능)")
    return url


def _clean_link(url: str) -> str:
    """그 AI 를 여는 접속 링크. 새 창으로 여는 주소라 https 만 받는다."""
    url = (url or "").strip()
    if url and not url.startswith("https://"):
        raise StoreError("접속 링크는 https:// 로 시작해야 합니다")
    return url[:300]


def _looks_like_secret(text: str) -> bool:
    """환경변수 이름 칸에 키 값을 붙여 넣은 것 같으면 막는다."""
    text = (text or "").strip()
    if not text:
        return False
    if text.startswith(("sk-", "AIza", "xai-", "gsk_")) or len(text) > 40:
        return True
    return not all(ch.isalnum() or ch == "_" for ch in text)
