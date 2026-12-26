"""작업 공간 — 누가 들어왔는지에 따라 **어느 장부를 여는지** 정한다.

세 역할
-------
* 사장님(owner)   통합 대시보드 접속 코드로 들어온 사람. 장부는 `hub.db`
* 운영자(operator) 관리자키를 받은 사람(학원·강사). 자기 장부, 자기 AI, 자기 고객
* 고객(client)    쓰는 키를 받은 사람. 자기 장부. AI 는 **키를 준 사람**(사장님이나 운영자)의 것을 한도 안에서 빌려 쓴다

장부는 사람마다 파일이 따로다(`ws/k<1차키 번호>.db`). 한 파일에 꼬리표로 섞어 두면 조건 하나를 빠뜨리는
순간 남의 글이 보인다. 파일을 가르면 그럴 길이 없다.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from .store import Store, default_path

OWNER, OPERATOR, CLIENT = "owner", "operator", "client"
ROLE_LABEL = {OWNER: "사장님", OPERATOR: "운영자", CLIENT: "고객"}


@dataclass(frozen=True)
class Who:
    role: str = OWNER
    key_id: int = 0          # 그 사람의 1차키 번호. 사장님은 0
    name: str = ""
    tenant: int = 0          # 이 사람이 쓰는 AI 의 주인. 0 = 사장님, 아니면 운영자의 1차키 번호
    preview: bool = False    # 사장님이 «고객 화면 미리보기» 로 보는 중

    @property
    def can_manage(self) -> bool:
        """AI 연결·담당·한도·고객 관리를 할 수 있는가."""
        return self.role in (OWNER, OPERATOR) and not self.preview

    @property
    def label(self) -> str:
        return "고객 화면 미리보기" if self.preview else ROLE_LABEL[self.role]


def ws_dir() -> Path:
    return default_path().parent / "ws"


def ws_path(key_id: int) -> Path:
    return ws_dir() / f"k{int(key_id)}.db"


def who_from_key(db_path, key_id: int) -> Who:
    """대시보드의 접속키 표에서 이 1차키의 역할과 발급자를 읽는다(읽기만 한다)."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute("SELECT id, role, issued_by, holder_name FROM auth_keys WHERE id=?", (key_id,)).fetchone()
        if row is None:
            raise LookupError("키를 찾지 못했습니다")
        if row["role"] == "admin":
            return Who(OPERATOR, row["id"], row["holder_name"], row["id"])
        tenant = 0
        if row["issued_by"]:
            issuer = conn.execute("SELECT role FROM auth_keys WHERE id=?", (row["issued_by"],)).fetchone()
            if issuer is not None and issuer["role"] == "admin":
                tenant = row["issued_by"]
        return Who(CLIENT, row["id"], row["holder_name"], tenant)
    finally:
        conn.close()


def tenant_store(tenant: int) -> Store:
    return Store(ws_path(tenant)) if tenant else Store()


def open_store(who: Who) -> Store:
    """이 사람의 장부. 고객이면 AI 를 빌려 쓸 장부(pool)를 물려 준다. 꼬리표도 적어 둔다(깨우기가 읽는다)."""
    if who.role == OWNER:
        return Store()
    if who.role == OPERATOR:
        store = Store(ws_path(who.key_id))
    else:
        pool = tenant_store(who.tenant)
        pool.set_member(who.key_id, name=who.name)
        store = Store(ws_path(who.key_id), pool=pool, member=who.key_id)
    tags = store.settings()
    want = {"ws_role": who.role, "ws_key": str(who.key_id), "ws_tenant": str(who.tenant), "ws_name": who.name}
    for key, value in want.items():
        if tags.get(key) != value:
            store.set_setting(key, value)
    return store


def all_stores() -> list[Store]:
    """깨우기가 돌 장부 전부 — 사장님 것, 그리고 한 번이라도 들어온 운영자·고객 것."""
    stores = [Store()]
    folder = ws_dir()
    if folder.is_dir():
        stores += [_from_file(path) for path in sorted(folder.glob("k*.db"))]
    return stores


def _from_file(path: Path) -> Store:
    """장부 파일에 적어 둔 꼬리표로 그 사람의 장부를 연다(고객이면 빌려 쓸 장부를 물려서)."""
    tags = Store(path).settings()
    if tags.get("ws_role") == CLIENT:
        tenant = int(tags.get("ws_tenant") or 0)
        return Store(path, pool=tenant_store(tenant), member=int(tags.get("ws_key") or 0))
    return Store(path)


def store_by_key(key_id: int) -> Store | None:
    """1차키 번호로 그 작업 공간의 장부. 한 번도 들어온 적이 없으면 없다."""
    path = ws_path(key_id)
    return _from_file(path) if path.is_file() else None


def tick_all(**kw) -> list[dict]:
    """모든 작업 공간의 돌 차례인 루틴을 돌린다. 한 곳이 깨져도 나머지는 돈다."""
    from . import keep, runner
    done: list[dict] = []
    for store in all_stores():
        try:
            done += runner.tick(store, **kw)
        except Exception as exc:                      # 한 장부의 고장이 남의 루틴을 세우지 않게
            print(f"[routine-hub] {store.path.name} 깨우기 실패: {exc}")
        keep.save(store.path)
        if store.pool:
            keep.save(store.pool.path)
    return done
