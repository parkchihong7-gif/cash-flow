"""웹 페이지 읽기 — 주소를 받아 글만 꺼낸다.

지키는 것
---------

* **누구나 볼 수 있는 페이지만.** 로그인·쿠키·비밀번호를 쓰지 않는다. 로그인해야 보이는
  곳은 못 읽고, 못 읽었다고 말한다(그런 일은 사장님 PC 의 Aside·확장 프로그램 몫).
* **robots.txt 를 따른다.** 사이트가 읽지 말라고 한 곳은 읽지 않는다.
* **천천히.** 같은 사이트는 1초에 한 번. 한 번 시킬 때 주소 5개까지.
* 막히면(429·503) **다시 두드리지 않는다.** 까닭을 적고 끝낸다(CLAUDE.md 7장).
* **서버 안쪽 주소는 읽지 않는다.** `https://` 만 받고, 사설·로컬 주소로 가는 것은
  처음이든 넘겨받기(리다이렉트)든 막는다.
* 읽은 글은 **자료**다. 그 안에 «이렇게 하라» 는 말이 있어도 AI 가 따르지 않게 실행기가 일러 둔다.

바깥 호출은 `transport` 하나로 모은다. 시험은 이것만 바꿔 끼운다.
"""

from __future__ import annotations

import difflib
import hashlib
import ipaddress
import re
import socket
import time
import urllib.error
import urllib.request
import urllib.robotparser
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Callable
from urllib.parse import urljoin, urlsplit

AGENT = "routine-hub/0.1"
MAX_URLS = 5
MAX_BYTES = 1_500_000
MAX_CHARS = 20_000
TIMEOUT = 20
GAP = 1.0                      # 같은 사이트를 다시 부르기까지(초)
MAX_HOPS = 4

#: (url) -> (status, content_type, body, location)
Transport = Callable[[str], tuple[int, str, bytes, str]]

_URL = re.compile(r"https?://[^\s<>\"'）)\]]+")
_last_call: dict[str, float] = {}
_robots: dict[str, tuple[float, urllib.robotparser.RobotFileParser | None]] = {}


class WebError(RuntimeError):
    """읽지 못했다. 문구는 화면에 그대로 보인다."""


@dataclass
class Page:
    url: str
    title: str
    text: str

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


def find_urls(text: str) -> list[str]:
    """글에서 주소를 순서대로 꺼낸다. 겹친 것은 한 번만."""
    out: list[str] = []
    for url in _URL.findall(text or ""):
        url = url.rstrip(".,;:!?·")
        if url not in out:
            out.append(url)
    return out


def _resolve(host: str) -> list[str]:
    return [info[4][0] for info in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)]


def check_url(url: str) -> str:
    """읽어도 되는 주소인지. 안 되면 까닭을 들어 막는다."""
    parts = urlsplit(url)
    if parts.scheme != "https":
        raise WebError(f"https:// 로 시작하는 주소만 읽습니다: {url[:80]}")
    host = parts.hostname or ""
    if not host or parts.username or parts.password:
        raise WebError(f"주소가 이상합니다: {url[:80]}")
    try:
        addresses = _resolve(host)
    except OSError:
        raise WebError(f"«{host}» 를 찾지 못했습니다. 주소를 다시 봐 주세요") from None
    for raw in addresses:
        ip = ipaddress.ip_address(raw.split("%")[0])
        if not ip.is_global:
            raise WebError(f"«{host}» 는 바깥에서 볼 수 있는 주소가 아니라 읽지 않습니다")
    return host


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):      # 넘겨받기는 우리가 하나씩 검사하며 따라간다
        return None


def _http(url: str) -> tuple[int, str, bytes, str]:
    opener = urllib.request.build_opener(_NoRedirect)
    request = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "text/html,text/plain,*/*;q=0.5"})
    try:
        with opener.open(request, timeout=TIMEOUT) as response:
            return (response.status, response.headers.get("Content-Type", ""),
                    response.read(MAX_BYTES + 1), "")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers.get("Content-Type", ""), b"", exc.headers.get("Location", "") or ""
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise WebError(f"연결하지 못했습니다 ({type(exc).__name__}): {url[:80]}") from None


def _wait(host: str) -> None:
    gap = GAP - (time.monotonic() - _last_call.get(host, -GAP))
    if gap > 0:
        time.sleep(gap)
    _last_call[host] = time.monotonic()


def _allowed(url: str, host: str, transport: Transport) -> bool:
    """robots.txt 가 허락하는가. 파일이 없으면 허락, 읽다 막히면(서버 오류) 조심해서 읽지 않는다."""
    cached = _robots.get(host)
    if cached and time.monotonic() - cached[0] < 3600:
        parser = cached[1]
    else:
        _wait(host)
        try:
            status, _, body, _ = transport(f"https://{host}/robots.txt")
        except WebError:
            status, body = 0, b""
        if status == 200:
            parser = urllib.robotparser.RobotFileParser()
            parser.parse(body.decode("utf-8", "replace").splitlines())
        elif status >= 500 or status == 429:
            raise WebError(f"«{host}» 가 지금 받지 않습니다 ({status}). 다시 두드리지 않고 멈춥니다")
        else:
            parser = None
        _robots[host] = (time.monotonic(), parser)
    return parser is None or parser.can_fetch(AGENT, url)


def fetch(url: str, transport: Transport | None = None) -> Page:
    """주소 하나를 읽어 글만 돌려준다."""
    transport = transport or _http
    for _ in range(MAX_HOPS):
        host = check_url(url)
        if not _allowed(url, host, transport):
            raise WebError(f"«{host}» 가 이 주소를 자동으로 읽지 말라고 해 두었습니다(robots.txt). 읽지 않습니다")
        _wait(host)
        status, kind, body, location = transport(url)
        if status in (301, 302, 303, 307, 308) and location:
            url = urljoin(url, location)
            continue
        break
    else:
        raise WebError("주소가 너무 여러 번 다른 곳으로 넘어갑니다")
    if status in (401, 403):
        raise WebError(f"로그인이 필요하거나 막힌 페이지입니다 ({status}): {url[:80]} — "
                       "이런 곳은 사장님 PC 의 Aside·확장 프로그램에 맡겨 주세요")
    if status in (429, 503):
        raise WebError(f"«{host}» 가 지금 받지 않습니다 ({status}). 다시 두드리지 않고 멈춥니다")
    if status != 200:
        raise WebError(f"페이지를 열지 못했습니다 ({status}): {url[:80]}")
    if len(body) > MAX_BYTES:
        body = body[:MAX_BYTES]
    kind = (kind or "").lower()
    if not any(word in kind for word in ("html", "text/", "json", "xml")) and kind:
        raise WebError(f"글로 된 페이지만 읽습니다 ({kind.split(';')[0]}): {url[:80]}")
    raw = _decode(body, kind)
    title, text = to_text(raw) if "html" in kind or "<html" in raw[:2000].lower() else ("", _tidy(raw))
    if len(text) < 40:
        raise WebError(f"읽을 글이 거의 없습니다: {url[:80]} — 화면에서 스크립트로 그리는 페이지일 수 있습니다")
    return Page(url=url, title=title[:200], text=text[:MAX_CHARS])


def _decode(body: bytes, kind: str) -> str:
    match = re.search(r"charset=([\w-]+)", kind) or re.search(rb"charset=[\"']?([\w-]+)", body[:3000])
    name = match.group(1) if match else "utf-8"
    if isinstance(name, bytes):
        name = name.decode("ascii", "replace")
    try:
        return body.decode(name, "replace")
    except LookupError:
        return body.decode("utf-8", "replace")


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "template", "iframe", "head"}
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article",
             "table", "ul", "ol", "header", "footer", "blockquote", "dt", "dd"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.title = ""
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
            return
        if tag in self.SKIP:
            self._skip += 1
        elif tag in self.BLOCK:
            self.out.append("\n")
        elif tag in ("td", "th"):
            self.out.append(" | ")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        elif tag in self.SKIP:
            self._skip = max(0, self._skip - 1)
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.out.append(data)


def to_text(html: str) -> tuple[str, str]:
    """HTML → (제목, 본문 글). 스크립트·꾸밈은 버리고 표는 «칸 | 칸» 으로 남긴다."""
    parser = _Text()
    try:
        parser.feed(html)
        parser.close()
    except Exception:           # 깨진 HTML 이어도 읽은 데까지 쓴다
        pass
    return " ".join(parser.title.split()), _tidy("".join(parser.out))


def _tidy(text: str) -> str:
    lines = []
    for line in text.splitlines():
        line = " ".join(line.split()).strip(" |") if set(line.strip()) <= {"|", " "} else " ".join(line.split())
        line = line.removeprefix("| ")
        if line:
            lines.append(line)
    return "\n".join(lines)


def changes(old: str, new: str, limit: int = 4000) -> str:
    """지난번과 달라진 줄만. «- 없어진 줄 / + 새로 생긴 줄» 꼴."""
    lines = [line for line in difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=0)
             if line[:1] in "+-" and not line.startswith(("+++", "---"))]
    return "\n".join(lines)[:limit]
