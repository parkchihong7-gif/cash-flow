"""클라우드에서 **장부(hub.db)가 지워지지 않게** 버킷에 맞춰 둔다.

Cloud Run 은 안 쓸 때 잠들고, 깨어날 때 디스크가 비어 있다. 그대로 두면 루틴·승인함·실행 기록이
하루에도 몇 번씩 사라진다. 그래서 켜질 때 버킷에서 받아 오고, 바뀌면 올려 둔다.

* 통합 대시보드와 **같은 버킷·같은 칸**(`GCS_BUCKET`, `GCS_PREFIX`)의 `routine-hub/` 아래만 쓴다:
  사장님 장부 `hub.db` 와, 접속키 주인마다 한 권씩인 `ws/k<번호>.db`.
* `GCS_BUCKET` 이 없으면(집 PC) 아무 일도 하지 않는다.
* 파일을 그대로 올리지 않는다. SQLite `backup()` 으로 **앞뒤가 맞는 한 벌**을 떠서, 성한지 확인하고 올린다.
* 안 바뀌었으면 올리지 않는다(1분마다 깨워도 버킷에 쓰는 일은 바뀔 때뿐).
* 서버는 **한 대만** 돌아야 한다. 두 대가 따로 쓰면 나중에 올린 쪽이 앞엣것을 덮는다.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import threading
from pathlib import Path

from .store import default_path as db_path

NAME = "routine-hub/hub.db"
_PLACEHOLDERS = {"", "your_bucket", "your-bucket", "your_bucket_name"}
_lock = threading.Lock()
_last: dict[str, str] = {}          # 장부 경로 → 마지막으로 올린(받은) 판의 지문
_state = {"saved": "", "error": ""}  # 설정 화면에 보일 것: 마지막으로 올린 때, 마지막 실패 까닭


def state() -> tuple[str, str]:
    """(색, 한 줄). 화면에서 넣은 키와 장부가 서버를 다시 띄워도 남는지 사장님이 눈으로 보게."""
    if not bucket_name():
        return "", "이 PC 의 파일에 보관합니다"
    if _client() is None:
        return "bad", "버킷에 닿지 못했습니다. 서버를 다시 띄우면 장부와 키가 사라집니다"
    if _state["error"]:
        return "bad", "버킷에 올리지 못했습니다: " + _state["error"]
    if _state["saved"]:
        return "ok", f"버킷에 보관 중 (마지막으로 올린 때 {_state['saved']})"
    return "ok", "버킷에 보관 중 (켜진 뒤 바뀐 것이 아직 없습니다)"


def bucket_name() -> str:
    name = (os.environ.get("GCS_BUCKET") or "").strip()
    return "" if name.lower() in _PLACEHOLDERS or name.upper().startswith("YOUR_") else name


def _prefix() -> str:
    return (os.environ.get("GCS_PREFIX") or "").strip().strip("/") or "cash-flow"


def _key(path: Path | None = None) -> str:
    """이 장부가 버킷에서 쓰는 이름. 사장님 장부는 `routine-hub/hub.db`, 나머지는 `routine-hub/ws/<파일>`."""
    path = Path(path or db_path())
    if path.parent.name == "ws":
        return f"{_prefix()}/routine-hub/ws/{path.name}"
    return f"{_prefix()}/{NAME}"


def _client(client=None):
    if client is not None:
        return client
    try:
        from google.cloud import storage          # type: ignore
        return storage.Client()
    except Exception:                              # 라이브러리나 자격 증명이 없을 때
        return None


def _blob(client=None, path: Path | None = None):
    """버킷 속 장부 한 개. 버킷을 안 쓰거나 구글 라이브러리가 없으면 None."""
    name = bucket_name()
    client = _client(client) if name else None
    return client.bucket(name).blob(_key(path)) if client is not None else None


def restore_all(client=None) -> int:
    """켜질 때 한 번. 사장님 장부와 작업 공간 장부를 모두 받아 온다. 받은 권수를 돌려준다."""
    got = int(restore(client=client))
    name = bucket_name()
    client = _client(client) if name else None
    if client is None:
        return got
    head = f"{_prefix()}/routine-hub/ws/"
    try:
        names = [b.name for b in client.list_blobs(name, prefix=head)]
    except Exception as exc:
        print(f"[routine-hub] 작업 공간 목록을 받지 못했습니다: {exc}")
        return got
    folder = db_path().parent / "ws"
    for blob_name in names:
        file = blob_name[len(head):]
        if file.startswith("k") and file.endswith(".db") and "/" not in file:
            got += int(restore(folder / file, client=client))
    return got


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _snapshot(source: Path) -> Path | None:
    copy = source.with_suffix(source.suffix + ".snapshot")
    try:
        old, new = sqlite3.connect(source), sqlite3.connect(copy)
        try:
            old.backup(new)
            state = new.execute("PRAGMA quick_check").fetchone()[0]
        finally:
            old.close()
            new.close()
        if state != "ok":
            raise sqlite3.DatabaseError(state)
        return copy
    except Exception as exc:
        print(f"[routine-hub] 장부를 뜨지 못해 올리지 않습니다(버킷의 판을 덮지 않으려는 것): {exc}")
        copy.unlink(missing_ok=True)
        return None


def restore(path: Path | None = None, client=None) -> bool:
    """켜질 때 한 번. 버킷에 장부가 있으면 받아 온다. 받아 왔으면 True."""
    target = Path(path or db_path())
    with _lock:
        blob = _blob(client, target)
        if blob is None:
            return False
        try:
            if not blob.exists():
                return False
            target.parent.mkdir(parents=True, exist_ok=True)
            temp = target.with_suffix(target.suffix + ".download")
            blob.download_to_filename(str(temp))
            check = sqlite3.connect(temp)
            try:
                state = check.execute("PRAGMA quick_check").fetchone()[0]
            finally:
                check.close()
            if state != "ok":
                raise sqlite3.DatabaseError(state)
            for extra in ("-wal", "-shm"):
                Path(str(target) + extra).unlink(missing_ok=True)
            temp.replace(target)
            _last[str(target)] = _digest(target)
            return True
        except Exception as exc:
            print(f"[routine-hub] 버킷의 장부를 받지 못했습니다: {exc}")
            return False


def save(path: Path | None = None, client=None) -> bool:
    """바뀌었으면 버킷에 올린다. 올렸으면 True. 실패해도 일을 멈추지 않는다."""
    source = Path(path or db_path())
    if not bucket_name() or not source.is_file():
        return False
    with _lock:
        blob = _blob(client, source)
        if blob is None:
            return False
        copy = _snapshot(source)
        if copy is None:
            return False
        try:
            mark = _digest(copy)
            if _last.get(str(source)) == mark:
                return False
            blob.upload_from_filename(str(copy))
            _last[str(source)] = mark
            from .schedule import now
            _state.update(saved=now().strftime("%m-%d %H:%M"), error="")
            return True
        except Exception as exc:
            print(f"[routine-hub] 장부를 버킷에 올리지 못했습니다: {exc}")
            _state["error"] = type(exc).__name__
            return False
        finally:
            copy.unlink(missing_ok=True)
