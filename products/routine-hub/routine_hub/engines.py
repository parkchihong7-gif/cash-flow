"""AI 를 실제로 부르는 곳 — 회사마다 다른 말을 한 가지 모양으로 맞춘다.

세 가지 말투만 안다
-------------------

* `anthropic`  — Claude (Messages API)
* `gemini`     — Google (generateContent). 글과 그림(나노바나나)
* `openai`     — OpenAI 규격을 따르는 곳 전부. OpenAI·xAI(Grok)·퍼플렉시티·딥시크·
                 내 PC 의 Ollama 등. **주소만 바꾸면 붙는다** — AI 를 몇 개든 넣을 수 있는 까닭

지키는 것
---------

* 키는 **환경변수에서만** 읽는다. 저장소에도 기록에도 오류 문구에도 남기지 않는다.
* 한도 초과(429)는 **재시도하지 않는다.** 기다리거나 다음 AI 로 넘긴다(CLAUDE.md 7장).
* 모델 이름을 짐작하지 않는다. 비어 있으면 [연결 확인] 이 보여 주는 목록에서 고르게 한다.
* 바깥 호출은 `transport` 하나로 모은다. 시험은 이것만 바꿔 끼운다.
"""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable

KINDS = {
    "anthropic": "Claude (Anthropic)",
    "gemini": "Gemini · 나노바나나 (Google)",
    "openai": "OpenAI 규격 (OpenAI · Grok · 퍼플렉시티 · 딥시크 · Ollama 등)",
}
DEFAULT_BASE = {
    "anthropic": "https://api.anthropic.com",
    "gemini": "https://generativelanguage.googleapis.com",
    "openai": "https://api.openai.com/v1",
}
TIMEOUT = 90

#: (method, url, headers, body|None) -> (status, text)
Transport = Callable[[str, str, dict, bytes | None], tuple[int, str]]


class EngineError(RuntimeError):
    """부르지 못했다. `kind` 로 무엇을 할지 갈린다.

    * setup  — 사람이 고쳐야 한다 (키 없음, 모델 없음, 주소 틀림). 다른 AI 로 넘기지 않는다
    * quota  — 한도. 재시도하지 않고 다음 AI 로 넘긴다
    * failed — 그 밖. 다음 AI 로 넘긴다
    """

    def __init__(self, message: str, kind: str = "failed"):
        super().__init__(message)
        self.kind = kind


@dataclass
class Answer:
    text: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    model: str = ""
    #: 그림이면 (파일 확장자, 바이트)
    images: list[tuple[str, bytes]] = field(default_factory=list)
    #: 공급사가 응답 머리에 실어 준 남은 한도(있을 때만). 예: «남은 요청 48 / 50»
    quota: str = ""


def _http(method: str, url: str, headers: dict, body: bytes | None) -> tuple:
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return response.status, response.read().decode("utf-8", "replace"), dict(response.headers.items())
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace"), {}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise EngineError(f"연결하지 못했습니다 ({type(exc).__name__})") from None


def _key(provider: dict) -> str:
    """부를 때 쓸 키. 화면에서 넣어 잠가 둔 키(`_key`)가 먼저, 없으면 고급 설정의 환경변수."""
    value = (provider.get("_key") or "").strip()
    if value:
        return value
    name = (provider.get("env_key") or "").strip()
    value = os.environ.get(name, "").strip() if name else ""
    if not value:
        raise EngineError("키가 아직 없습니다. 연결 화면의 이 AI 카드에서 [키 넣기] 를 눌러 주세요", "setup")
    return value


#: (남은 값, 전체 값) 머리 이름. 회사가 실어 줄 때만 있다 — **분 단위 요청 한도**이지 요금제 잔량이 아니다.
_QUOTA_HEADERS = (
    ("anthropic-ratelimit-requests-remaining", "anthropic-ratelimit-requests-limit"),
    ("x-ratelimit-remaining-requests", "x-ratelimit-limit-requests"),
)


def read_quota(headers: dict | None) -> str:
    low = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    for left, total in _QUOTA_HEADERS:
        if low.get(left, "").isdigit():
            whole = f" / {low[total]}" if low.get(total, "").isdigit() else ""
            return f"남은 요청 {low[left]}{whole}"
    return ""


def _base(provider: dict) -> str:
    return (provider.get("base_url") or DEFAULT_BASE[provider["api_kind"]]).rstrip("/")


def _headers(provider: dict, key: str) -> dict:
    kind = provider["api_kind"]
    if kind == "anthropic":
        return {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
    if kind == "gemini":
        return {"x-goog-api-key": key, "content-type": "application/json"}
    return {"authorization": f"Bearer {key}", "content-type": "application/json"}


def _fail(status: int, text: str, key: str) -> EngineError:
    """오류를 사람 말로. 응답에 키가 섞여 나와도 화면에 안 보이게 지운다."""
    try:
        data = json.loads(text)
        err = data.get("error", data)
        detail = err.get("message") if isinstance(err, dict) else str(err)
    except (ValueError, AttributeError):
        detail = text[:200]
    detail = str(detail or "").replace(key, "***")[:200]
    bad_key = status == 400 and "api key" in text.lower().replace("_", " ")   # 구글은 틀린 키에 400 을 준다
    if status in (401, 403) or bad_key:
        return EngineError(f"키가 맞지 않거나 권한이 없습니다 ({status}) {detail}", "setup")
    if status == 404:
        return EngineError(f"모델 이름이나 주소가 틀렸습니다 (404) {detail}", "setup")
    if status == 429:
        return EngineError(f"한도에 닿았습니다 (429) {detail}", "quota")
    return EngineError(f"AI 쪽 오류 ({status}) {detail}")


def _call(provider: dict, method: str, url: str, payload: dict | None, transport: Transport | None) -> dict:
    key = _key(provider)
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    got = (transport or _http)(method, url, _headers(provider, key), body)
    status, text = got[0], got[1]
    if status >= 400:
        raise _fail(status, text, key)
    try:
        data = json.loads(text)
    except ValueError:
        raise EngineError("AI 의 답을 읽지 못했습니다") from None
    quota = read_quota(got[2]) if len(got) > 2 else ""
    if quota and isinstance(data, dict):
        data["__quota"] = quota
    return data


def list_models(provider: dict, transport: Transport | None = None) -> list[str]:
    """쓸 수 있는 모델 이름. 돈이 들지 않는 호출이라 [연결 확인] 에 쓴다."""
    kind = _kind(provider)
    base = _base(provider)
    if kind == "anthropic":
        data = _call(provider, "GET", f"{base}/v1/models", None, transport)
        return [m["id"] for m in data.get("data", [])]
    if kind == "gemini":
        data = _call(provider, "GET", f"{base}/v1beta/models", None, transport)
        return [m["name"].removeprefix("models/") for m in data.get("models", [])]
    data = _call(provider, "GET", f"{base}/models", None, transport)
    return [m["id"] for m in data.get("data", [])]


def _kind(provider: dict) -> str:
    kind = provider.get("api_kind") or ""
    if kind not in KINDS:
        raise EngineError("이 AI 의 말투(회사 규격)를 정해 주세요", "setup")
    return kind


def _model(provider: dict) -> str:
    model = (provider.get("model") or "").strip()
    if not model:
        raise EngineError("쓸 모델이 비어 있습니다. [연결 확인] 을 누르면 쓸 수 있는 모델 이름이 나옵니다", "setup")
    return model


def ask(provider: dict, system: str, user: str, *, want_image: bool = False, search: bool = False,
        max_tokens: int = 4000, transport: Transport | None = None) -> Answer:
    """한 번 묻고 한 번 답받는다.

    `search` — 웹 검색을 곁들여 달라는 부탁. **Gemini 규격에서만** 구글 검색 도구를 켠다.
    스스로 검색하는 AI(퍼플렉시티 등)는 그대로 답하고, 검색이 없는 AI 는 아는 만큼만 답한다.
    """
    kind, model, base = _kind(provider), _model(provider), _base(provider)

    if kind == "anthropic":
        if want_image:
            raise EngineError("Claude 는 그림을 만들지 않습니다. 이미지 업무는 다른 AI 에 맡겨 주세요", "setup")
        data = _call(provider, "POST", f"{base}/v1/messages", {
            "model": model, "max_tokens": max_tokens, "system": system,
            "messages": [{"role": "user", "content": user}]}, transport)
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        usage = data.get("usage", {})
        return Answer(text, usage.get("input_tokens", 0), usage.get("output_tokens", 0), model,
                      quota=data.get("__quota", ""))

    if kind == "gemini":
        payload: dict = {"contents": [{"role": "user", "parts": [{"text": user}]}]}
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}
        if search and not want_image:
            payload["tools"] = [{"google_search": {}}]
        data = _call(provider, "POST", f"{base}/v1beta/models/{model}:generateContent", payload, transport)
        answer = Answer(model=model)
        for cand in data.get("candidates", [])[:1]:
            for part in cand.get("content", {}).get("parts", []):
                if "text" in part:
                    answer.text += part["text"]
                blob = part.get("inlineData") or part.get("inline_data")
                if blob and blob.get("data"):
                    mime = blob.get("mimeType") or blob.get("mime_type") or "image/png"
                    answer.images.append((mime.split("/")[-1].replace("jpeg", "jpg"),
                                          base64.b64decode(blob["data"])))
        usage = data.get("usageMetadata", {})
        answer.tokens_in = usage.get("promptTokenCount", 0)
        answer.tokens_out = usage.get("candidatesTokenCount", 0)
        if want_image and not answer.images:
            raise EngineError("그림이 오지 않았습니다. 그림을 만드는 모델 이름인지 확인해 주세요", "setup")
        if not want_image and not answer.text:
            raise EngineError("빈 답이 왔습니다")
        return answer

    if want_image:
        raise EngineError("이 연결로는 아직 그림을 만들지 않습니다. 이미지는 Gemini(나노바나나) 연결에 맡겨 주세요", "setup")
    messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": user}]
    data = _call(provider, "POST", f"{base}/chat/completions",
                 {"model": model, "messages": messages}, transport)
    choices = data.get("choices") or [{}]
    text = (choices[0].get("message") or {}).get("content") or ""
    if not text:
        raise EngineError("빈 답이 왔습니다")
    usage = data.get("usage", {})
    return Answer(text, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0), model,
                  quota=data.get("__quota", ""))
