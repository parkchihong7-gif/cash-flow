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
"""

CADENCE = {"daily": "매일", "weekly": "매주", "hourly": "매시간", "manual": "손으로"}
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
]
API_KINDS = ("anthropic", "gemini", "openai")

DEFAULT_SETTINGS = {"monthly_budget_won": "50000", "ai_label": "1", "notify": "", "last_tick": "",
                    # 7단계 — 텔레그램 대화방 번호(비밀 아님. 봇 토큰은 환경변수에만), 읽은 데까지, 하루 발행 편수
                    "telegram_chat": "", "telegram_offset": "0", "publish_per_day": "3", "budget_told": ""}
PC_STATUS = {"todo": "기다림", "done": "끝남", "failed": "못 함"}


class StoreError(ValueError):
    """사람이 고칠 수 있는 잘못. 화면에 그대로 보인다."""


def _now() -> str:
    return schedule.now().strftime("%Y-%m-%d %H:%M")      # 한국 시각


class Store:
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path else default_path()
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
                     won_in: float = 0, won_out: float = 0, won_image: float = 0) -> int:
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
                "won_in,won_out,won_image) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (name, vendor, connect, plan if plan in ("free", "paid") else "paid", model,
                 env_key.strip(), ", ".join(words), instructions.strip(),
                 max(0, int(daily_limit or 0)), max(0, int(monthly_won or 0)), fallback.strip(),
                 int(example), _now(), api_kind, base_url,
                 _price(won_in), _price(won_out), _price(won_image)))
            return cur.lastrowid

    def provider(self, provider_id: int) -> dict:
        for row in self.providers():
            if row["id"] == provider_id:
                return row
        raise StoreError("그 번호의 AI 가 없습니다")

    def update_provider(self, provider_id: int, **changes) -> None:
        """업무 지시서 고치기. 넘긴 칸만 바꾼다."""
        self.provider(provider_id)
        allowed = {"model", "env_key", "tasks", "instructions", "daily_limit", "monthly_won",
                   "fallback", "api_kind", "base_url", "won_in", "won_out", "won_image"}
        prices = {"won_in", "won_out", "won_image"}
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
            if key in ("daily_limit", "monthly_won"):
                value = max(0, int(value or 0))
            if key in prices:
                value = _price(value)
            clean[key] = value.strip() if isinstance(value, str) else value
        if not clean:
            return
        # 단가·한도만 고쳤으면 연결 상태는 그대로 둔다. 키·모델·주소를 고쳤을 때만 다시 확인하게 한다.
        recheck = bool(set(clean) & {"model", "env_key", "api_kind", "base_url"})
        with self._db() as db:
            db.execute(f"UPDATE providers SET {', '.join(k + '=?' for k in clean)}"
                       + (", status='unchecked'" if recheck else "") + " WHERE id=?",
                       (*clean.values(), provider_id))

    def set_provider_status(self, provider_id: int, status: str, note: str = "") -> None:
        with self._db() as db:
            db.execute("UPDATE providers SET status=?, status_note=?, checked=? WHERE id=?",
                       (status, note[:300], _now(), provider_id))

    def calls_today(self, name: str) -> int:
        """오늘 이 AI 를 부른 횟수(성공한 것). 하루 한도를 지키는 데 쓴다."""
        today = schedule.now().strftime("%Y-%m-%d")
        return self._rows("SELECT COALESCE(SUM(n),0) AS n FROM calls WHERE name=? AND day=?",
                          name, today)[0]["n"]

    def count_call(self, name: str) -> None:
        today = schedule.now().strftime("%Y-%m-%d")
        with self._db() as db:
            db.execute("INSERT INTO calls(name,day,n) VALUES(?,?,1) "
                       "ON CONFLICT(name,day) DO UPDATE SET n=n+1", (name, today))

    # ───────────────────────────────────────────── 쓴 돈
    def add_cost(self, name: str, won: float) -> None:
        """이 AI 가 이번 달 쓴 돈에 더한다. 실패한 호출은 부르지 않는다(돈이 나가지 않았으므로)."""
        if won <= 0:
            return
        with self._db() as db:
            db.execute("INSERT INTO costs(name,month,won) VALUES(?,?,?) "
                       "ON CONFLICT(name,month) DO UPDATE SET won=won+excluded.won",
                       (name, _month(), float(won)))

    def spent_month(self, name: str | None = None) -> float:
        """이번 달(한국 시각) 쓴 돈. 이름을 주면 그 AI 것만. 예시 기록은 세지 않는다."""
        if name is None:
            return self._rows("SELECT COALESCE(SUM(won),0) AS s FROM costs WHERE month=?", _month())[0]["s"]
        return self._rows("SELECT COALESCE(SUM(won),0) AS s FROM costs WHERE month=? AND name=?",
                          _month(), name)[0]["s"]

    def calls_month(self, name: str) -> int:
        return self._rows("SELECT COALESCE(SUM(n),0) AS n FROM calls WHERE name=? AND day LIKE ?",
                          name, _month() + "%")[0]["n"]

    def budget(self) -> int:
        try:
            return max(0, int(self.settings()["monthly_budget_won"] or 0))
        except ValueError:
            return 0

    def blocked_by_money(self, provider: dict) -> str:
        """돈 때문에 이 AI 를 부르면 안 되는 까닭. 불러도 되면 빈 문자열.

        **무료 등급은 막지 않는다.** 돈이 드는(유료 · API 키) AI 만 본다.
        """
        if provider["plan"] != "paid" or provider["connect"] != "api":
            return ""
        budget = self.budget()
        if budget and self.spent_month() >= budget:
            return f"월 예산 {budget:,}원 한도"
        own = provider.get("monthly_won") or 0
        if own and self.spent_month(provider["name"]) >= own:
            return f"이 AI 의 월 {own:,}원 한도"
        return ""

    def providers(self, only_enabled: bool = False) -> list[dict]:
        rows = self._rows("SELECT * FROM providers ORDER BY id")
        for row in rows:
            row["task_list"] = split_tasks(row["tasks"])
        return [r for r in rows if r["enabled"]] if only_enabled else rows

    def toggle_provider(self, provider_id: int) -> bool:
        return self._toggle("providers", provider_id)

    def assignments(self) -> dict[str, list[str]]:
        """업무별 담당표 — 업무 낱말 → 맡은 AI 이름들(등록 순서 = 1순위부터)."""
        table: dict[str, list[str]] = {}
        for row in self.providers(only_enabled=True):
            for task in row["task_list"]:
                table.setdefault(task, []).append(row["name"])
        return table

    def pick(self, task: str) -> str:
        """이 업무를 맡을 AI 이름. 없으면 빈 문자열 — 화면이 «담당 없음» 으로 알린다."""
        return (self.assignments().get(task) or [""])[0]

    # ───────────────────────────────────────────── 루틴
    def add_routine(self, name: str, *, cadence: str = "daily", at: str = "",
                    steps: list[dict] | None = None, deliver: str = "",
                    needs_approval: bool = True, example: bool = False) -> int:
        name = (name or "").strip()
        if not name:
            raise StoreError("루틴 이름을 적어 주세요")
        if cadence not in CADENCE:
            raise StoreError("언제 돌릴지는 매일·매주·매시간·손으로 중에서 고릅니다")
        steps = [s for s in (steps or []) if (s.get("task") or "").strip()]
        if not steps:
            raise StoreError("무엇을 할지 한 단계 이상 적어 주세요")
        try:
            schedule.parse(cadence, at)
        except schedule.ScheduleError as exc:
            raise StoreError(str(exc)) from None
        # 글·그림·영상이 든 루틴은 사람 확인을 끌 수 없다.
        if any(s["task"] in ALWAYS_REVIEW for s in steps):
            needs_approval = True
        with self._db() as db:
            cur = db.execute(
                "INSERT INTO routines(name,cadence,at,steps,deliver,needs_approval,example,created)"
                " VALUES(?,?,?,?,?,?,?,?)",
                (name, cadence, at.strip(), json.dumps(steps, ensure_ascii=False), deliver.strip(),
                 int(needs_approval), int(example), _now()))
            return cur.lastrowid

    def routines(self) -> list[dict]:
        rows = self._rows("SELECT * FROM routines ORDER BY id")
        for row in rows:
            row["step_list"] = json.loads(row["steps"] or "[]")
        return rows

    def toggle_routine(self, routine_id: int) -> bool:
        return self._toggle("routines", routine_id)

    def routine(self, routine_id: int) -> dict:
        for row in self.routines():
            if row["id"] == routine_id:
                return row
        raise StoreError("그 번호의 루틴이 없습니다")

    def delete_routine(self, routine_id: int) -> str:
        """루틴만 지운다. 지난 실행 기록과 승인함은 남긴다."""
        name = self.routine(routine_id)["name"]
        with self._db() as db:
            db.execute("DELETE FROM routines WHERE id=?", (routine_id,))
            db.execute("DELETE FROM slots WHERE routine_id=?", (routine_id,))
        return name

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
                   routine_id: int | None = None) -> int:
        with self._db() as db:
            return db.execute(
                "INSERT INTO pc_jobs(title,body,task,provider,routine_id,created) VALUES(?,?,?,?,?,?)",
                ((title or "PC 할 일").strip()[:200], body, task, provider, routine_id, _now())).lastrowid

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
            for table in ("providers", "routines", "runs", "approvals"):
                db.execute(f"DELETE FROM {table} WHERE example=1")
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
            "spent": self.spent_month(),
            "budget": self.budget(),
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


def _price(value) -> float:
    """단가 칸. 비우면 0. 쉼표는 봐준다."""
    text = str(value if value is not None else "").replace(",", "").strip()
    if not text:
        return 0.0
    try:
        number = float(text)
    except ValueError:
        raise StoreError("단가는 숫자로 적어 주세요 (예: 4200)") from None
    if number < 0:
        raise StoreError("단가는 0 이상이어야 합니다")
    return number


def cost_of(provider: dict, tokens_in: int = 0, tokens_out: int = 0, images: int = 0) -> float:
    """쓴 돈(원) = 토큰 × 사장님이 적은 단가. 단가를 안 적었으면 0 — 값을 짐작하지 않는다."""
    return ((tokens_in or 0) * (provider.get("won_in") or 0)
            + (tokens_out or 0) * (provider.get("won_out") or 0)) / 1_000_000 \
        + (images or 0) * (provider.get("won_image") or 0)


def needs_price(provider: dict) -> bool:
    """유료 · API 키 계정인데 단가가 비어 있다 — 예산 한도가 이 AI 를 지켜 주지 못한다."""
    return (provider["plan"] == "paid" and provider["connect"] == "api"
            and not (provider.get("won_in") or provider.get("won_out") or provider.get("won_image")))


def _clean_url(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    if url and not url.startswith(("https://", "http://localhost", "http://127.0.0.1")):
        raise StoreError("주소는 https:// 로 시작해야 합니다 (내 PC 의 Ollama 는 http://localhost 가능)")
    return url


def _looks_like_secret(text: str) -> bool:
    """환경변수 이름 칸에 키 값을 붙여 넣은 것 같으면 막는다."""
    text = (text or "").strip()
    if not text:
        return False
    if text.startswith(("sk-", "AIza", "xai-", "gsk_")) or len(text) > 40:
        return True
    return not all(ch.isalnum() or ch == "_" for ch in text)
