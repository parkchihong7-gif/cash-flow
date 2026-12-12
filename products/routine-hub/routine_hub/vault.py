"""AI 키 금고 — 화면에서 받은 키를 **잠가서** 장부에 둔다.

* 잠그는 열쇠(주 열쇠)는 장부와 **다른 곳**에 있다: 클라우드에서는 비밀 저장소의 `ROUTINE_HUB_SECRET_KEY`,
  집 PC 에서는 `data/.hub_secret`(git 에 안 올라가는 파일, 처음 쓸 때 만든다).
* 클라우드(버킷을 쓰는 곳)에서 주 열쇠가 없으면 **저장을 거절한다.** 디스크가 지워지는 곳이라 파일로 만든
  열쇠는 잠들면 사라지고, 그러면 넣어 둔 키를 다시 못 연다.
* 잠근 글은 다시 화면에 내보내지 않는다. 푸는 곳은 AI 를 부르는 순간뿐이다.
"""

from __future__ import annotations

import base64
import hashlib
import os
import secrets
from pathlib import Path

from .store import StoreError, default_path

ENV = "ROUTINE_HUB_SECRET_KEY"
MIN = 24


def _file() -> Path:
    return default_path().parent / ".hub_secret"


def _master() -> str:
    value = (os.environ.get(ENV) or "").strip()
    if len(value) >= MIN:
        return value
    if (os.environ.get("GCS_BUCKET") or "").strip():
        return ""                                   # 클라우드: 파일 열쇠를 만들지 않는다
    path = _file()
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_hex(32), encoding="utf-8")
        try:
            path.chmod(0o600)
        except OSError:
            pass
    return path.read_text(encoding="utf-8").strip()


def ready() -> bool:
    return bool(_master())


def why_not() -> str:
    if ready():
        return ""
    return ("키를 잠가 둘 열쇠가 서버에 아직 없습니다. 사장님이 Cloud Shell 에서 "
            "`bash products/routine-hub/cloud.sh` 를 한 번 돌리면 됩니다")


def _fernet():
    from cryptography.fernet import Fernet
    master = _master()
    if not master:
        raise StoreError(why_not())
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(master.encode("utf-8")).digest()))


def seal(text: str) -> str:
    return _fernet().encrypt(text.encode("utf-8")).decode("ascii")


def open_(blob: str) -> str:
    """풀지 못하면(주 열쇠가 바뀜) 빈 글자 — 부르는 쪽이 «키를 다시 넣어 주세요» 로 알린다."""
    from cryptography.fernet import InvalidToken
    try:
        return _fernet().decrypt(blob.encode("ascii")).decode("utf-8")
    except (InvalidToken, StoreError, ValueError):
        return ""
