"""새 화면의 본문. 글자는 모두 `e()`(html.escape)를 거쳐 나간다 — AI 가 쓴 글·고객이 적은 글이 그대로 박히지 않게.

기본 화면에는 환경변수·토큰·MCP 같은 말을 쓰지 않는다. 필요한 곳은 «?» 설명이나 접힌 «고급» 안에만 둔다.
고객에게는 AI 키·한도 숫자의 출처·서버 이야기를 보여 주지 않는다.
"""

from __future__ import annotations

import html
from urllib.parse import quote
import re
import json
from dataclasses import dataclass, field

from . import aside, keep, runner, schedule, vault
from .catalog import BRANDS, SAY_TO_CLAUDE, TASK_ICON, TEMPLATES, WHEN, brand_of, task_chip
from .space import CLIENT, OWNER, Who
from .store import APPROVAL_STATUS, MEMBER_PRESETS, RUN_STATUS, USAGE_PRESETS, Store
from .tasks import ALWAYS_REVIEW, STEP_NAMES, TASK_NAMES

VERSION = "3.2"
NEWS = "PC 의 «다리» 가 붙어 있으면 명령을 채팅하듯 바로 처리합니다 — 일이 없을 때 AI 호출은 0."


@dataclass
class Ctx:
    who: Who
    store: Store
    base: str
    door: bool = False
    ok: str = ""
    err: str = ""
    warn: str = ""                                    # 저장은 됐는데 따로 알릴 것(연결 확인 실패 등)
    q: dict = field(default_factory=dict)             # 주소 뒤의 고르기 값: try(방금 연결한 AI 의 일) · task(미리 고를 일)
    customers: list = field(default_factory=list)     # [(1차키 번호, 이름)] — 내가 키를 준 사람들
    doors: dict = field(default_factory=dict)         # 사장님만: {"mcp": 주소, "hook": 주소}
    keys_url: str = ""                                # 고객에게 키 주는 화면
    advanced: list = field(default_factory=list)      # 사장님 전용 «고급» 링크 [(이름, 주소)]


def e(text) -> str:
    return html.escape(str(text if text is not None else ""), quote=True)


EXAMPLE_TAG = '<span class="badge warn">예시</span>'


def tip(text: str) -> str:
    return f'<button type="button" class="q" data-tip="{e(text)}" aria-label="설명">?</button>'


def form(ctx: Ctx, action: str, back: str, inner: str, attrs: str = "") -> str:
    return (f'<form method="post" action="{ctx.base}/do/{action}" {attrs}>'
            f'<input type="hidden" name="_back" value="{e(back)}">{inner}</form>')


def render_text(text: str, short: bool = False) -> str:
    """AI 의 답. 마크다운 표는 진짜 표로, 나머지는 줄바꿈을 살려 그대로."""
    out, table = [], []

    def flush():
        if table:
            rows = [[c.strip() for c in line.strip().strip("|").split("|")] for line in table]
            rows = [r for r in rows if not all(set(c) <= set("-: ") for c in r)]
            if rows:
                head = "".join(f"<th>{e(c)}</th>" for c in rows[0])
                body = "".join("<tr>" + "".join(f"<td>{e(c)}</td>" for c in r) + "</tr>" for r in rows[1:])
                out.append(f"<table><tr>{head}</tr>{body}</table>")
            table.clear()

    for line in str(text or "").splitlines():
        if line.strip().startswith("|") and line.strip().endswith("|") and line.count("|") >= 2:
            table.append(line)
        else:
            flush()
            out.append(e(line))
    flush()
    return f'<div class="body{" short" if short else ""}">' + "\n".join(out) + "</div>"


def bar(used: int, limit: int) -> str:
    if not limit:
        return ""
    pct = min(100, round(used * 100 / limit))
    tone = "bad" if pct >= 100 else ("warn" if pct >= 80 else "")
    return f'<div class="bar {tone}" title="{pct}%"><i style="width:{pct}%"></i></div>'


def logo(provider_or_brand, small: bool = False) -> str:
    brand = provider_or_brand if hasattr(provider_or_brand, "logo") else brand_of(provider_or_brand)
    return f'<span class="logo{" sm" if small else ""}" style="background:{brand.color}">{e(brand.logo)}</span>'


def steps_chain(step_list: list[dict]) -> str:
    parts = [f'<span class="chip static">{e(task_chip(s["task"]))}</span>' for s in step_list]
    return '<div class="steps">' + '<span class="arrow">→</span>'.join(parts) + "</div>"


# ════════════════════════════════════════════════ 틀
def menu_for(ctx: Ctx) -> list[tuple[str, str, str]]:
    items = [("home", "🏠", "홈"), ("command", "💬", "명령"), ("routines", "⏰", "루틴"),
             ("review", "✅", "승인·발행"), ("records", "📜", "기록")]
    if ctx.who.can_manage:
        return items + [("connect", "🔌", "연결"), ("settings", "⚙️", "설정")]
    return items + [("help", "❔", "도움말")]


TITLES = {"home": "홈", "command": "명령", "routines": "루틴", "review": "승인·발행", "records": "기록",
          "connect": "연결", "settings": "설정", "help": "도움말", "members": "고객"}


def layout(ctx: Ctx, page: str, inner: str) -> str:
    counts = ctx.store.counts()
    todo = counts["waiting"] + counts["queue"]
    links = []
    for key, icon, label in menu_for(ctx):
        n = f'<span class="n">{todo}</span>' if key == "review" and todo else ""
        links.append(f'<a class="{"on" if key == page else ""}" href="{ctx.base}/{key}">'
                     f'<span class="ic">{icon}</span><span>{label}</span>{n}</a>')
    who = ctx.who
    right = [f'<span class="badge {"warn" if who.preview else "blue"}">{e(who.label)}</span>']
    if who.can_manage:
        right.append(f'<a class="btn sm" href="{ctx.base}/help">❔<span class="wide"> 도움말</span></a>')
    if who.role == OWNER and not ctx.door:
        label = "미리보기 끝내기" if who.preview else "고객 화면 미리보기"
        right.append(f'<form method="post" action="{ctx.base}/preview" class="inline">'
                     f'<button class="btn sm">{"↩ " if who.preview else "👁 "}<span class="wide">{label}</span>'
                     f'{"" if not who.preview else ""}</button></form>')
        right.append('<a class="btn sm wide" href="/programs/routine-hub">통합 대시보드</a>')
    if ctx.door:
        right.append('<form method="post" action="/c/routine-hub/out" class="inline"><button class="btn sm">나가기</button></form>')
    banners = []
    if who.preview:
        banners.append('<div class="banner warn">👁 <b>고객에게 보이는 화면입니다.</b> AI 키·한도 설정·고객 관리는 '
                       '고객에게 보이지 않습니다. 위의 «미리보기 끝내기» 로 돌아갑니다.</div>')
    examples = ctx.store.example_count()
    if examples:
        clear = ""
        if who.can_manage:
            clear = form(ctx, "clear_examples", page, '<button class="btn sm" data-twice="정말 지울까요?">예시 지우기</button>',
                         'class="inline"')
        banners.append(f'<div class="banner warn">💡 <span class="grow">어떻게 쓰는지 보여 드리려고 <b>예시 {examples}개</b>를 '
                       f'넣어 두었습니다. 실제 기록이 아닙니다.</span>{clear}</div>')
    if ctx.err:
        banners.append(f'<div class="banner bad" role="alert">⚠ {e(ctx.err)}</div>')
    if page in ("command", "routines") and not who.preview and not ctx.store.has_ready_ai():
        if who.can_manage:
            what = "먼저 AI 를 연결해 주세요." if Store.server_ai() else "먼저 내 PC 의 Aside 를 연결해 주세요."
            banners.append(f'<div class="banner info">🔌 <span class="grow"><b>{what}</b> '
                           f'연결하면 바로 쓸 수 있습니다.</span><a class="btn sm primary" href="{ctx.base}/connect">연결하기</a></div>')
        else:
            banners.append('<div class="banner info">🔌 아직 쓸 수 있는 AI 가 없어요. 이용 권한을 주신 분께 알려 주세요.</div>')
    if (page in ("command", "routines", "home") and not who.preview and not Store.server_ai()
            and ctx.store.has_ready_ai() and runner.pc_state(ctx.store)[0] == "bad"):
        where = f'<a class="btn sm" href="{ctx.base}/connect">다리 켜는 법</a>' if who.can_manage else \
            f'<a class="btn sm" href="{ctx.base}/home#mypc">다리 켜는 법</a>'
        banners.append(f'<div class="banner warn">🖥 <span class="grow"><b>{e(runner.pc_state(ctx.store)[1])}</b> '
                       f'기다리는 일은 사라지지 않습니다.</span>{where}</div>')
    if ctx.ok:
        go = ""
        if page == "connect" and ctx.q.get("try") in TASK_NAMES:
            go = (f'<span class="grow"></span><a class="btn sm primary" '
                  f'href="{ctx.base}/command?task={quote(ctx.q["try"])}">명령 해 보기</a>')
        banners.append(f'<div class="banner ok" role="status">✓ {e(ctx.ok)}{go}</div>')
    if ctx.warn:
        banners.append(f'<div class="banner warn" role="status">! {e(ctx.warn)}</div>')
    return (
        '<!doctype html><html lang="ko"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex">'
        f'<title>{e(TITLES.get(page, ""))} — AI 루틴 대시보드</title>'
        f'<link rel="stylesheet" href="{ctx.base}/_/app.css?v={VERSION}"></head>'
        f'<body class="role-{who.role}"><div class="shell">'
        f'<nav class="menu" aria-label="메뉴"><div class="brand">⏰ AI 루틴</div>{"".join(links)}</nav>'
        f'<div class="main"><header class="top"><h1>{e(TITLES.get(page, ""))}</h1><span class="grow"></span>'
        f'{"".join(right)}</header><main class="page">{"".join(banners)}{inner}</main>'
        f'<footer class="foot">AI 루틴 대시보드 v{VERSION} · {e(NEWS)}</footer></div></div>'
        f'<script src="{ctx.base}/_/app.js?v={VERSION}"></script></body></html>')


# ════════════════════════════════════════════════ 홈
def usable_ai(store: Store) -> int:
    return int(store.has_ready_ai())


def auto_state() -> tuple[str, str]:
    """자동 실행(1분 깨우기)이 살아 있는가. (색, 글)"""
    last = Store().settings().get("last_tick") or ""
    try:
        gap = (schedule.now() - schedule.datetime.strptime(last, "%Y-%m-%d %H:%M")).total_seconds() / 60
    except ValueError:
        return "warn", "자동 실행이 아직 한 번도 돌지 않았어요"
    if gap > 5:
        return "bad", f"자동 실행이 {gap:.0f}분째 멈춰 있어요"
    return "ok", "자동 실행 켜짐"


def home(ctx: Ctx) -> str:
    store, who = ctx.store, ctx.who
    c = store.counts()
    real_routines = [r for r in store.routines() if not r["example"]]
    decided = [a for a in store.approvals() if not a["example"] and a["status"] != "draft"]
    if who.role == CLIENT or who.preview:
        used, limit = store.my_usage() if who.role == CLIENT else (c["calls_today"], 0)
        usage = (f'<a class="stat" href="{ctx.base}/records"><b>{used}{"" if not limit else f" / {limit}"}</b>'
                 f'<span>{"이번 달 쓴 횟수" if who.role == CLIENT else "오늘 쓴 횟수"}</span>{bar(used, limit)}</a>')
    else:
        usage = (f'<a class="stat" href="{ctx.base}/connect"><b>{c["calls_today"]}회</b><span>오늘 AI 사용량</span></a>')
    stats = (
        f'<a class="stat {"warn" if c["waiting"] else ""}" href="{ctx.base}/review"><b>{c["waiting"]}</b><span>승인 대기</span></a>'
        f'<a class="stat" href="{ctx.base}/review#queue"><b>{c["queue"]}</b><span>발행 대기</span></a>'
        f'<a class="stat {"bad" if c["failed"] else ""}" href="{ctx.base}/records"><b>{c["failed"]}</b><span>실패</span></a>'
        + usage)

    todo: list[tuple[str, str]] = []
    if who.can_manage and not usable_ai(store):
        todo.append(("🔌 AI 연결하기", "connect"))
    if c["waiting"]:
        todo.append((f"✅ 승인할 것 {c['waiting']}건 보기", "review"))
    if c["queue"]:
        todo.append((f"📤 올릴 글 {c['queue']}건 보기", "review#queue"))
    if c["failed"]:
        todo.append((f"⚠ 실패한 실행 {c['failed']}건 보기", "records"))
    if not real_routines:
        todo.append(("⏰ 첫 루틴 만들기", "routines#new"))
    if not todo:
        todo.append(("💬 명령 한 줄 시키기", "command"))
    buttons = "".join(f'<a class="btn big {"primary" if i == 0 else ""}" href="{ctx.base}/{to}">{e(text)}</a>'
                      for i, (text, to) in enumerate(todo[:3]))
    tone, text = auto_state()
    out = [f'<div class="grid">{stats}</div>',
           f'<div class="card" style="margin-top:14px"><div class="row"><h2 class="grow" style="margin:0">지금 할 일</h2>'
           f'<span class="badge {tone}"><span class="dot {tone}"></span> {e(text)}</span></div>'
           f'<div class="todo" style="margin-top:12px">{buttons}</div></div>']

    if store.settings()["onboard_done"] != "1":
        if who.can_manage:
            first = ("AI 를 하나 연결합니다 — [연결] 한 번이면 됩니다", usable_ai(store) > 0, "connect", "연결하러 가기")
        else:
            first = ("명령을 한 번 시켜 봅니다", any(not r["example"] for r in store.runs(20)), "command", "명령하러 가기")
        steps = [first,
                 ("템플릿으로 첫 루틴을 만듭니다", bool(real_routines), "routines#new", "루틴 만들러 가기"),
                 ("AI 가 만든 것을 보고 승인해 봅니다", bool(decided), "review", "승인함 가기")]
        rows = ""
        for n, (label, done, to, go) in enumerate(steps, 1):
            link = "" if done else f' <a class="btn sm" href="{ctx.base}/{to}">{go}</a>'
            rows += (f'<div class="check {"done" if done else ""}"><span class="mark"></span>'
                     f'<div class="grow"><b>{n}. {label}</b>{link}</div></div>')
        close = form(ctx, "onboard_done", "home", '<button class="btn sm">이 안내 닫기</button>', 'class="inline"')
        out.append(f'<div class="card"><div class="row"><h2 class="grow" style="margin:0">처음이신가요? 세 걸음이면 됩니다</h2>'
                   f'{close}</div>{rows}</div>')

    if not who.preview and not Store.server_ai():
        seen = " · ".join(f"{e(w['name'])} {ago_word(w['ago'])}" for w in store.workers()[:4] if w["ago"] < 24 * 60)
        tone, text = runner.pc_state(store)
        out.insert(0, f'<p class="small" id="workers" style="margin:0 2px 10px"><span class="dot {tone}"></span> {e(text)}'
                      + (f' <span class="muted">· 마지막 확인: {seen}</span>' if seen else "") + '</p>' + usage_line(ctx))
        out.insert(0, ask_cards(ctx, "home"))
    if not who.can_manage and not who.preview and not Store.server_ai():
        out.append(my_pc_card(ctx))
    if who.can_manage:
        people = len(ctx.customers)
        lend = "정해 둔 이용 한도 안에서 내 AI 를 씁니다" if Store.server_ai() else \
            "일은 고객 자기 PC 의 Aside 가 고객 자기 구독으로 합니다(정해 둔 이용 한도 안에서)"
        out.append(f'<div class="card"><div class="row"><div class="grow"><h2 style="margin:0">고객 {people}명</h2>'
                   f'<p class="help">고객마다 작업 공간이 따로이고, {lend}.</p></div>'
                   f'<a class="btn" href="{ctx.base}/members">고객·한도 보기</a></div></div>')
    return "".join(out)


# ════════════════════════════════════════════════ 명령
def command(ctx: Ctx) -> str:
    store, who = ctx.store, ctx.who
    first = ctx.q.get("task") if ctx.q.get("task") in TASK_NAMES else "단순 정보 확인"
    tasks = "".join(
        f'<label><input class="pick" type="radio" name="task" value="{e(t)}" {"checked" if t == first else ""}>'
        f'<span class="chip">{e(task_chip(t))}</span></label>' for t in TASK_NAMES)
    ai = ""
    if who.can_manage:
        chips = ('<label><input class="pick" type="radio" name="provider" value="" checked>'
                 '<span class="chip">🤖 알아서</span></label>')
        for p in (store.providers(only_enabled=True) if Store.server_ai() else store.candidates()):
            chips += (f'<label><input class="pick" type="radio" name="provider" value="{e(p["name"])}">'
                      f'<span class="chip">{e(p["name"])}</span></label>')
        ai = (f'<label class="f">누구에게 시킬까요 {tip("«알아서» 는 연결된 AI 가운데 그 일을 잘하는 쪽에 맡깁니다. 막히면 다음 AI 로 넘어갑니다.")}</label>'
              f'<div class="chips">{chips}</div>')
    favs = ""
    for f in store.favorites():
        favs += (f'<span class="chip" data-fill="#cmdtext" data-text="{e(f["text"])}">⭐ {e(f["text"][:28])}</span>'
                 + form(ctx, "fav_delete", "command",
                        f'<input type="hidden" name="id" value="{f["id"]}"><button class="btn sm" aria-label="지우기">×</button>',
                        'class="inline"'))
    favs = f'<label class="f">자주 쓰는 명령</label><div class="chips">{favs}</div>' if favs else ""
    thread = "" if Store.server_ai() or ctx.q.get("new") else store.latest_thread()
    keep_on = (f'<input type="hidden" name="thread" value="{e(thread)}"><p class="small muted" style="margin:0 0 6px">'
               f'💬 아래 대화에 이어서 씁니다 · <a href="{ctx.base}/command?new=1">새 대화 시작</a></p>') if thread else ""
    inner = (
        f'{keep_on}{favs}<label class="f" for="cmdtext">무엇을 시킬까요</label>'
        '<textarea class="big" id="cmdtext" name="text" placeholder="예: 이번 주 할 일을 세 줄로 정리해 줘 · '
        '주소(https://…)를 붙이면 그 페이지를 읽고 답합니다" required></textarea>'
        f'<label class="f">어떤 일인가요</label><div class="chips">{tasks}</div>{ai}'
        '<div id="webrow" class="hide"><label class="f">붙인 주소로 할 일</label><div class="chips">'
        '<button class="btn" name="web" value="read">📄 요약</button>'
        '<button class="btn" name="web" value="compare">⚖️ 비교</button>'
        '<button class="btn" name="web" value="extract">📋 표로 뽑기</button>'
        '<button class="btn" name="web" value="watch">👀 변화 확인</button></div>'
        '<p class="help">로그인이 필요한 페이지는 읽지 못합니다.</p></div>'
        f'<div class="row" style="margin-top:14px"><button class="btn primary big grow">{"시키기" if Store.server_ai() else "보내기"}</button>'
        '<button class="btn" name="web" value="search">🔍 검색해서 답하기</button>'
        '<button class="btn" name="fav" value="1">⭐ 저장</button></div>')
    out = [f'<div class="card">{form(ctx, "command", "command", inner)}</div>']
    latest = next((r for r in store.runs(20) if r["result"]), None)
    if latest:
        tag = '<span class="badge warn">예시</span>' if latest["example"] else ""
        out.append(f'<div class="card"><div class="row"><h2 class="grow" style="margin:0">가장 최근 답</h2>{tag}'
                   f'<span class="badge">{e(latest["provider"] or "—")}</span></div>'
                   f'<p class="help">{e(latest["title"][:120])}</p>{render_text(latest["result"])}'
                   f'<a class="btn sm" href="{ctx.base}/records">기록 전체 보기</a></div>')
    out.insert(1, waiting_card(ctx))
    pages = store.pages()
    if pages:
        rows = ""
        for p in pages:
            rows += ('<div class="row" style="padding:6px 0"><span class="grow small" style="overflow-wrap:anywhere">'
                     f'{e(p["title"] or p["url"])}<br><span class="muted">{e(p["url"])} · 마지막 확인 {e(p["checked"])}</span></span>'
                     + form(ctx, "page_forget", "command",
                            f'<input type="hidden" name="url" value="{e(p["url"])}"><button class="btn sm">그만 보기</button>',
                            'class="inline"') + "</div>")
        out.append(f'<div class="card"><details><summary>지켜보는 주소 {len(pages)}곳</summary>{rows}</details></div>')
    return "".join(out)


# ════════════════════════════════════════════════ 루틴
def routines(ctx: Ctx) -> str:
    store = ctx.store
    cards = ""
    for r in store.routines():
        nxt = schedule.next_time(r["cadence"], r["at"]) if r["enabled"] else None
        when = schedule.label(nxt) if nxt else ("꺼져 있음" if not r["enabled"] else "내가 누를 때만")
        lost = [s["task"] for s in r["step_list"] if not (s.get("provider") or store.pick(
            {"변화 확인": "웹사이트 조사"}.get(s["task"], s["task"])))]
        tags = ('<span class="badge warn">예시</span>' if r["example"] else "") + \
               ('<span class="badge blue">🤖 Aside 가 만듦</span>' if r["made_by"] == "Aside" else "") + \
               (f'<span class="badge" title="{e(r["rules_text"][:300])}">규칙: {e(r["rules_ref"])}</span>' if r["rules_ref"] else "") + \
               ('<span class="badge" title="글·그림·영상은 사람이 봐야 다음으로 넘어갑니다">🔒 사람 확인</span>'
                if r["needs_approval"] else "") + \
               ('<span class="badge blue" title="그 PC 의 Aside 가 실제 작업을 하고 보고만 남깁니다. 승인함을 거치지 않습니다">'
                '🖥 PC 실행형</span>' if r["mode"] == "pc" else "") + \
               (f'<span class="badge">실행 PC: {e(r["worker"])}</span>' if r["worker"] else "") + \
               (f'<span class="badge">제한 {r["timeout_min"]}분</span>' if r["timeout_min"] else "") + \
               (f'<span class="badge bad">맡을 AI 없음: {e(", ".join(lost))}</span>' if lost else "") + wake_badge(store, r)
        hid = f'<input type="hidden" name="id" value="{r["id"]}">'
        switch = form(ctx, "routine_toggle", "routines",
                      f'{hid}<button aria-label="{"끄기" if r["enabled"] else "켜기"}"></button>',
                      f'class="switch {"on" if r["enabled"] else ""}"')
        run = form(ctx, "routine_run", "routines", f'{hid}<button class="btn icon" title="지금 돌리기">▶</button>', 'class="inline"')
        delete = form(ctx, "routine_delete", "routines",
                      f'{hid}<button class="btn icon danger" title="지우기" data-twice="정말 지울까요?">🗑</button>', 'class="inline"')
        names = [w["name"] for w in store.workers() if w["name"]]
        if r["worker"] and r["worker"] not in names:
            names.append(r["worker"])
        picks = '<option value="">아무 PC</option>' + "".join(
            f'<option value="{e(n)}"{" selected" if n == r["worker"] else ""}>{e(n)}</option>' for n in names)
        where = "" if Store.server_ai() or r["example"] else (
            '<details style="margin-top:8px"><summary class="muted">실행 PC · 제한 시간</summary>'
            + form(ctx, "routine_pc", "routines",
                   f'{hid}<div class="row" style="margin-top:8px"><select name="worker" style="max-width:200px" aria-label="실행 PC">{picks}</select>'
                   f'<input type="number" name="timeout_min" min="5" max="180" style="max-width:150px" aria-label="제한 시간(분)" '
                   f'placeholder="제한(분) 5~180" value="{r["timeout_min"] or ""}"><button class="btn sm">저장</button></div>'
                   '<p class="muted" style="margin:6px 0 0">실행 PC 를 고르면 그 다리만 이 루틴을 받습니다. 제한 시간을 비우면 다리 설정값을 씁니다.</p>')
            + '</details>')
        cards += (f'<div class="item"><div class="head"><span class="title">{e(r["name"])}</span>{switch}{run}{delete}</div>'
                  f'<div class="row" style="margin:8px 0">{tags}<span class="badge blue">다음 실행: {e(when)}</span></div>'
                  f'{steps_chain(r["step_list"])}{where}</div>')
    if not cards:
        cards = '<p class="muted center">아직 루틴이 없습니다. 아래에서 템플릿을 골라 만들어 보세요.</p>'
    gone = ""
    for r in store.trash():
        gone += (f'<div class="row" style="padding:6px 0"><span class="grow small"><b>{e(r["name"])}</b> '
                 f'<span class="muted">· {e(r["made_by"])} · {e(r["deleted"][5:])} 에 넣음</span></span>'
                 + form(ctx, "routine_restore", "routines", f'<input type="hidden" name="id" value="{r["id"]}">'
                        '<button class="btn sm">되살리기</button>', 'class="inline"') + '</div>')
    if gone:
        cards += (f'<details class="item"><summary>휴지통 {len(store.trash())}개 <span class="small muted">7일 뒤에 아주 지워집니다</span>'
                  f'</summary>{gone}</details>')

    tiles = ""
    for t in TEMPLATES.values():
        tiles += (f'<label><input class="pick" type="radio" name="tmpl" value="{t.key}" data-name="{e(t.name)}" '
                  f'data-when="{t.when}" data-steps="{e(json.dumps(t.steps, ensure_ascii=False))}">'
                  f'<span class="tile"><span style="font-size:26px">{t.icon}</span>{e(t.name)}'
                  f'<span class="small muted" style="font-weight:500">{e(t.about)}</span></span></label>')
    whens = "".join(f'<label><input class="pick" type="radio" name="when" value="{k}" {"checked" if k == "morning" else ""}>'
                    f'<span class="chip">{e(v[0])}</span></label>' for k, v in WHEN.items())
    options = '<option value="">(없음)</option>' + "".join(
        f'<option value="{e(t)}">{e(task_chip(t))}</option>' for t in STEP_NAMES)
    stepboxes = ""
    for i in range(3):
        stepboxes += (f'<div id="stepbox{i}" class="item {"hide" if i else ""}"><div class="row"><b>{i + 1}단계</b>'
                      f'<select id="st{i}" name="step{i}" style="max-width:220px" aria-label="{i + 1}단계 일">{options}</select></div>'
                      f'<textarea id="sp{i}" name="prompt{i}" placeholder="이 단계에서 시킬 말 (앞 단계의 결과가 자동으로 넘어옵니다)"></textarea></div>')
    new = (
        '<label class="f">① 어떤 루틴인가요</label>'
        f'<div class="grid" data-need="템플릿을 하나 골라 주세요">{tiles}</div>'
        '<label class="f" for="rname">이름</label><input type="text" id="rname" name="name" placeholder="예: 아침 블로그 준비" required>'
        f'<label class="f">② 언제 돌릴까요 <span class="muted small">(한국 시각)</span></label><div class="chips">{whens}</div>'
        '<div id="customwhen" class="hide row" style="margin-top:8px"><select name="cadence" style="max-width:150px" aria-label="되풀이">'
        '<option value="daily">매일</option><option value="weekly">매주</option><option value="hourly">매시간</option><option value="interval">시간대 반복</option></select>'
        '<input type="text" name="at" style="max-width:260px" placeholder="매일: 08:00, 13:00 · 매주: 월 09:00 · 매시간: 30 · 시간대 반복: 09:00~22:30 매 30분" aria-label="때"></div>'
        f'<label class="f">③ 무엇을 차례로 할까요 {tip("앞 단계의 결과가 다음 단계로 넘어갑니다. 최대 3단계.")}</label>{stepboxes}'
        '<button type="button" class="btn sm" id="addstep">＋ 단계 더하기</button>'
        '<p class="help">🔒 글쓰기·이미지·동영상 단계가 있으면 결과를 <b>사람이 보고 승인해야</b> 다음으로 넘어갑니다. 끌 수 없습니다.</p>'
        '<div class="row end" style="margin-top:12px"><button class="btn primary big">루틴 만들기</button></div>')
    return (f'<div class="row" style="margin-bottom:12px"><span class="muted grow">정한 때에 되풀이하는 일입니다. '
            f'<b>몇 개든</b> 만들 수 있습니다.</span><a class="btn primary" href="#new">＋ 새 루틴</a></div>{cards}'
            f'<div class="card" id="new"><h2>새 루틴 만들기</h2>{form(ctx, "routine_new", "routines", new, "id=newroutine")}</div>')


# ════════════════════════════════════════════════ 승인·발행
def review(ctx: Ctx) -> str:
    store, who = ctx.store, ctx.who
    name = store.settings()["approver"]
    drafts = store.approvals("draft")
    if name:
        who_row = (f'<div class="row"><span class="grow">확인하는 사람: <b>{e(name)}</b> '
                   f'{tip("누가 보고 승인했는지 기록에 남습니다. 이름 없는 승인은 받지 않습니다.")}</span>'
                   '<button type="button" class="btn sm" data-show="#byrow" data-focus="#by">바꾸기</button></div>'
                   f'<div id="byrow" class="hide"><input type="text" id="by" name="by" value="{e(name)}" aria-label="확인하는 사람 이름"></div>')
    else:
        who_row = ('<label class="f" for="by">확인하는 사람 이름 <span class="muted small">(처음 한 번만 적으면 기억합니다)</span></label>'
                   '<input type="text" id="by" name="by" placeholder="예: 홍길동" required>')
    cards = ""
    for a in drafts:
        tag = '<span class="badge warn">예시</span>' if a["example"] else ""
        cards += (
            f'<div class="item"><div class="head"><label class="row" style="flex:1;min-width:140px">'
            f'<input type="checkbox" data-pick name="pick_{a["id"]}" value="1" aria-label="고르기" style="width:20px;height:20px">'
            f'<span class="title">{e(a["title"])}</span></label>{tag}<span class="badge">{e(a["provider"] or "AI")}</span></div>'
            f'{render_text(a["body"], short=True)}'
            f'<details><summary>전체 보기</summary>{render_text(a["body"])}</details>'
            f'<div class="row"><button class="btn good big grow" name="one" value="approve:{a["id"]}">승인</button>'
            f'<button type="button" class="btn big" data-show="#redo{a["id"]}" data-focus="#note{a["id"]}">고쳐서 다시</button>'
            f'<button class="btn big danger" name="one" value="reject:{a["id"]}" data-twice="정말 버릴까요?">버림</button></div>'
            f'<div id="redo{a["id"]}" class="hide"><label class="f" for="note{a["id"]}">무엇을 고칠까요</label>'
            f'<textarea id="note{a["id"]}" name="note_{a["id"]}" placeholder="예: 더 짧게, 존댓말로, 가격 이야기는 빼고"></textarea>'
            f'<button class="btn primary" name="one" value="redo:{a["id"]}">이대로 다시 만들기</button></div></div>')
    if cards:
        many = ('<div id="many" class="banner info hide"><span class="grow"><b id="manyn">0</b>건을 골랐습니다</span>'
                '<button class="btn good" name="many" value="approve">고른 것 모두 승인</button></div>')
        waiting = form(ctx, "decide", "review", f'<div class="card">{who_row}</div>{many}{cards}', 'id="review"')
    else:
        waiting = '<div class="card center muted">승인을 기다리는 것이 없습니다 👍</div>'

    left = store.publish_left_today()
    queue = ""
    for a in store.publish_queue():
        queue += (
            f'<div class="item"><div class="head"><span class="title">{e(a["title"])}</span>'
            f'<span class="badge ok">{e(a["approved_by"])} 승인</span></div>{render_text(a["body"], short=True)}'
            f'<textarea class="hide" id="t{a["id"]}">{e(a["title"])}</textarea><textarea class="hide" id="b{a["id"]}">{e(a["body"])}</textarea>'
            f'<div class="row"><button type="button" class="btn" data-copy="#t{a["id"]}">제목 복사</button>'
            f'<button type="button" class="btn" data-copy="#b{a["id"]}">본문 복사</button><span class="grow"></span>'
            + form(ctx, "published", "review",
                   f'<input type="hidden" name="id" value="{a["id"]}"><button class="btn good">올렸어요</button>', 'class="inline"')
            + "</div></div>")
    if not queue:
        queue = '<div class="card center muted">올릴 글이 없습니다.</div>'
    out = [f'<h2 style="font-size:17px">승인 대기 {len(drafts)}건</h2>{waiting}',
           f'<div class="row" id="queue" style="margin:22px 0 10px"><h2 class="grow" style="font-size:17px;margin:0">발행 대기</h2>'
           f'<span class="badge blue">오늘 남은 편수 {left}편</span>'
           '<span class="badge warn">⚠ 한꺼번에 많이 올리면 계정이 위험해요</span></div>'
           '<p class="help">이 프로그램은 글을 올리지 않습니다. 복사해서 직접 올린 뒤 «올렸어요» 를 눌러 주세요.</p>', queue]
    jobs = store.pc_jobs() if who.can_manage else []
    if jobs:
        rows = ""
        for j in jobs:
            hid = f'<input type="hidden" name="id" value="{j["id"]}">'
            rows += (f'<div class="item"><div class="head"><span class="title">{e(j["title"])}</span>'
                     f'<span class="badge">{e(j["provider"])}</span></div>'
                     f'<textarea class="hide" id="j{j["id"]}">{e(j["body"])}</textarea>'
                     f'<button type="button" class="btn sm" data-copy="#j{j["id"]}">시킬 말 복사</button>'
                     + form(ctx, "pc_job", "review",
                            f'{hid}<label class="f">결과 붙여넣기</label><textarea name="result"></textarea>'
                            '<div class="row"><button class="btn primary" name="what" value="done">결과 보내기</button>'
                            '<button class="btn" name="what" value="failed">못 했어요</button></div>') + "</div>")
        out.append(f'<div class="card" style="margin-top:22px"><details><summary>내 구독 계정으로 할 일 {len(jobs)}건 '
                   f'</summary><p class="help">구독 계정으로 연결한 AI 에게 간 일입니다. 그 AI 를 열어 시키고 결과를 붙여 주세요.</p>'
                   f'{rows}</details></div>')
    return "".join(out)


# ════════════════════════════════════════════════ 기록
STATUS_ICON = {"ok": "✅", "failed": "❌", "running": "⏳", "waiting": "⏳", "pc": "🖥", "missed": "⏭"}


def usage_cards(ctx: Ctx) -> str:
    store, who = ctx.store, ctx.who
    if who.role == CLIENT:
        used, limit = store.my_usage()
        text = f"이번 달 {used}회 썼습니다" + (f" · 한도 {limit}회" if limit else "")
        full = '<p class="banner bad" style="margin-top:8px">한도를 다 썼어요. 다음 달에 다시 쓸 수 있습니다.</p>' \
            if limit and used >= limit else ""
        return f'<div class="card"><h2>내 사용량</h2><b>{e(text)}</b>{bar(used, limit)}{full}</div>'
    if not who.can_manage:
        return ""
    rows = ""
    for p in store.providers():
        day, month = store.limits_of(p)
        today, this_month = store.calls_today(p["name"]), store.calls_month(p["name"])
        rows += (f'<div class="row" style="padding:6px 0">{logo(p, small=True)}<div class="grow"><b>{e(p["name"])}</b> '
                 f'<span class="small muted">오늘 {today}{f" / {day}" if day else ""}회 · 이번 달 {this_month}'
                 f'{f" / {month}" if month else ""}회</span>{bar(this_month, month)}</div></div>')
    return f'<div class="card"><details><summary>AI 별 사용량</summary>{rows or "<p class=muted>연결한 AI 가 없습니다.</p>"}</details></div>'


def records(ctx: Ctx) -> str:
    store = ctx.store
    today = schedule.now().strftime("%Y-%m-%d")
    runs = store.runs(100)
    names = sorted({r["provider"] for r in runs if r["provider"]})
    chips = ('<span class="chip on" data-filter="all">전체</span><span class="chip" data-filter="today">오늘</span>'
             '<span class="chip" data-filter="failed">실패만</span>'
             + "".join(f'<span class="chip" data-filter="ai" data-value="{e(n)}">{e(n)}</span>' for n in names))
    items = ""
    for r in runs:
        label = RUN_STATUS.get(r["status"], r["status"])
        tone = {"ok": "ok", "failed": "bad"}.get(r["status"], "")
        took = " · %.0f초" % r["seconds"] if r["seconds"] else ""
        detail = (f'<p class="small muted">까닭: {e(r["note"])}</p>' if r["note"] else "") + \
                 (render_text(r["result"]) if r["result"] else "")
        inner = (f'<div class="head"><span style="font-size:20px">{STATUS_ICON.get(r["status"], "•")}</span>'
                 f'<span class="title">{e(r["title"][:90])}</span>'
                 f'{EXAMPLE_TAG if r["example"] else ""}<span class="badge {tone}">{e(label)}</span></div>'
                 f'<div class="small muted">{e(r["started"])} · {e(r["source"])} · {e(r["provider"] or "—")}'
                 f'{took}</div>')
        body = f'<details><summary>자세히</summary>{detail}</details>' if detail else ""
        items += (f'<div class="item" data-status="{e(r["status"])}" data-ai="{e(r["provider"])}" '
                  f'data-today="{"1" if str(r["started"]).startswith(today) else "0"}">{inner}{body}</div>')
    if not items:
        items = '<div class="card center muted">아직 기록이 없습니다.</div>'
    moved = ""
    for c in store.changes(15):
        undo = '<span class="badge">되돌림</span>' if c["undone"] else form(
            ctx, "aside_undo", "records", f'<input type="hidden" name="id" value="{c["id"]}">'
            '<button class="btn sm" data-twice="정말 되돌릴까요?">되돌리기</button>', 'class="inline"')
        moved += (f'<div class="row" style="padding:6px 0"><span class="grow small">🤖 {e(c["what"])} '
                  f'<span class="muted">· {e(c["created"][5:])}</span></span>{undo}</div>')
    if moved:
        moved = f'<div class="card"><details><summary><b>Aside 가 바꾼 것</b> <span class="small muted">되돌릴 수 있습니다</span></summary>{moved}</details></div>'
    return (f'{usage_cards(ctx)}{moved}<div id="records"><div class="chips" style="margin:0 0 12px">{chips}</div>{items}'
            '<div id="noresult" class="card center muted hide">여기에 맞는 기록이 없습니다.</div></div>')


# ════════════════════════════════════════════════ 연결
def provider_state(p: dict) -> tuple[str, str]:
    if not p["enabled"]:
        return "", "꺼둠"
    if p["connect"] == "pc":
        return "", "내 PC 에서 대신 함"
    if p["status"] == "ok":
        return "ok", "연결됨"
    if not p["has_key"] and not p["env_key"]:
        return "bad", "키 없음"
    if p["status"] == "failed":
        return "bad", fail_word(p["status_note"])
    if p["status"] == "nomodel":
        return "warn", "모델을 골라야 합니다"
    return "warn", "확인 필요 — [연결 확인] 을 눌러 주세요"


def fail_word(note: str) -> str:
    """연결이 왜 안 됐는지 상태 줄에 쓸 짧은 말. 예: «키 오류(400)»."""
    found = re.search(r"\((\d{3})\)", note or "")
    code = f"({found.group(1)})" if found else ""
    if "키가 맞지" in note:
        return f"키 오류{code}"
    if "모델 이름" in note:
        return f"모델·주소 오류{code}"
    if "한도" in note:
        return f"한도 초과{code}"
    return f"연결 실패{code}"


def key_form(ctx: Ctx, p: dict) -> str:
    """키가 없거나 틀린 카드에 바로 보이는 칸. 붙여 넣고 누르면 저장하고 곧바로 연결을 확인한다."""
    if p["connect"] != "api" or not p["enabled"]:
        return ""
    no_key = not p["has_key"] and not p["env_key"]
    wrong = p["status"] == "failed" and "키가 맞지" in (p["status_note"] or "")
    if not (no_key or wrong):
        return ""
    if not vault.ready():
        return f'<p class="banner warn">{e(vault.why_not())}</p>'
    label = "키 넣기" if no_key else "키 다시 넣기"
    guide = brand_of(p).key_help
    inner = (f'<input type="hidden" name="id" value="{p["id"]}">'
             f'<input type="password" name="key" required autocomplete="off" class="grow" style="min-width:180px" '
             f'placeholder="{e(p["name"])} 의 키를 여기에 붙여 넣으세요" aria-label="{e(p["name"])} 키">'
             f'<button class="btn primary">{label}</button>')
    return (form(ctx, "provider_key", "connect", f'<div class="row">{inner}</div>')
            + (f'<p class="help">{e(guide)}</p>' if guide else ""))


def provider_card(ctx: Ctx, p: dict) -> str:
    store = ctx.store
    brand = brand_of(p)
    tone, text = provider_state(p)
    day, month = store.limits_of(p)
    today, this_month = store.calls_today(p["name"]), store.calls_month(p["name"])
    chips = "".join(f'<span class="chip static">{e(task_chip(t))}</span>' for t in p["task_list"]) or \
        '<span class="small muted">맡은 일이 없습니다</span>'
    link = p["link"] or brand.link
    hid = f'<input type="hidden" name="id" value="{p["id"]}">'
    buttons = f'<a class="btn" href="{e(link)}" target="_blank" rel="noopener noreferrer">열기 ↗</a>' if link else ""
    if p["connect"] != "pc":                              # 구독 계정은 서버가 확인할 길이 없다 — 누를 것을 두지 않는다
        buttons += form(ctx, "provider_check", "connect", f'{hid}<button class="btn">연결 확인</button>', 'class="inline"')
    if p["connect"] == "pc":
        honest = ('<p class="help"><b>이 AI 는 내 PC 의 Aside 가 대신 합니다.</b> 구독 계정은 이 화면에서 연결을 확인할 수 없습니다. '
                  '확인하려면 Aside 에서 루틴을 한 번 돌려 보세요 — 결과가 실행 기록에 남으면 된 것입니다. '
                  '아래 숫자는 <b>이 프로그램이 센 횟수</b>입니다.</p>')
    elif p["quota_seen"]:
        honest = (f'<p class="help">공급사가 알려 준 값: <b>{e(p["quota_seen"])}</b> ({e(p["quota_at"])}) '
                  f'{tip("그 회사가 응답에 실어 준 «분 단위 요청 한도» 입니다. 요금제 잔량과는 다를 수 있습니다.")}</p>')
    else:
        honest = '<p class="help">공급사가 남은 한도를 알려 주지 않아 <b>이 프로그램이 센 횟수</b>를 보여 줍니다.</p>'
    usage_link = (f'<a class="btn sm" href="{e(brand.usage)}" target="_blank" rel="noopener noreferrer">공식 사용량 보기 ↗</a>'
                  if brand.usage else "")
    others = [o["name"] for o in store.providers() if o["id"] != p["id"]]
    fall = '<option value="">(없음)</option>' + "".join(
        f'<option {"selected" if o == p["fallback"] else ""}>{e(o)}</option>' for o in others)
    task_boxes = "".join(
        f'<label><input class="pick" type="checkbox" name="task_{e(t)}" value="1" {"checked" if t in p["task_list"] else ""}>'
        f'<span class="chip">{e(task_chip(t))}</span></label>' for t in TASK_NAMES)
    keyrow = ""
    if p["connect"] == "api":
        state = "넣어 두었습니다 (다시 보여 주지 않습니다)" if p["has_key"] else "아직 없습니다"
        keyrow = (f'<label class="f">키 <span class="small muted">— {state}</span></label>'
                  '<input type="password" name="key" autocomplete="off" placeholder="새 키로 바꿀 때만 붙여 넣으세요">')
    advanced = (
        f'{hid}<label class="f">시킬 일</label><div class="chips">{task_boxes}</div>{keyrow}'
        f'<label class="f">세부 지시 {tip("이 AI 에게 늘 지키게 할 말. 예: 존댓말로, 300자 안으로")}</label>'
        f'<textarea name="instructions">{e(p["instructions"])}</textarea>'
        f'<label class="f">막히면 넘길 AI</label><select name="fallback">{fall}</select>'
        f'<label class="f">모델 이름 {tip("비워 두면 [연결 확인] 때 그 회사 목록에서 자동으로 고릅니다.")}</label>'
        f'<input type="text" name="model" value="{e(p["model"])}" placeholder="자동 추천">'
        f'<label class="f">한도 — 하루 / 한 달 (회) {tip("0 이면 설정의 사용량 프리셋을 따릅니다.")}</label>'
        f'<div class="row"><input type="number" min="0" name="daily_limit" value="{p["daily_limit"]}" style="max-width:120px" aria-label="하루 한도">'
        f'<input type="number" min="0" name="monthly_limit" value="{p["monthly_limit"]}" style="max-width:120px" aria-label="한 달 한도"></div>'
        f'<label class="f">접속 링크</label><input type="url" name="link" value="{e(p["link"])}" placeholder="{e(brand.link) or "https://"}">'
        f'<details><summary>서버 관리자용</summary><label class="f">키가 든 환경변수 이름 '
        f'{tip("화면에 키를 넣지 않고 서버 환경변수로 넣어 둔 경우에만 적습니다.")}</label>'
        f'<input type="text" name="env_key" value="{e(p["env_key"])}">'
        f'<label class="f">API 주소</label><input type="text" name="base_url" value="{e(p["base_url"])}"></details>'
        '<div class="row end" style="margin-top:12px"><button class="btn primary">저장</button></div>')
    extra = (form(ctx, "provider_toggle", "connect", f'{hid}<button class="btn sm">{"끄기" if p["enabled"] else "켜기"}</button>', 'class="inline"')
             + form(ctx, "provider_delete", "connect",
                    f'{hid}<button class="btn sm danger" data-twice="정말 지울까요?">지우기</button>', 'class="inline"'))
    trouble = '<p class="help">%s</p>' % e(p["status_note"]) if p["status_note"] and tone != "ok" else ""
    trouble += key_form(ctx, p)
    return (
        f'<div class="card"><div class="row">{logo(p)}<div class="grow"><b style="font-size:17px">{e(p["name"])}</b> '
        f'{EXAMPLE_TAG if p["example"] else ""}<br>'
        f'<span class="small"><span class="dot {tone}"></span> {text}'
        f'{" · 내 구독 계정" if p["connect"] == "pc" else ""}</span></div></div>'
        f'{trouble}'
        f'<div class="chips" style="margin:10px 0">{chips}</div>'
        f'<div class="small">오늘 {today}{f" / {day}" if day else ""}회 · 이번 달 {this_month}{f" / {month}" if month else ""}회</div>'
        f'{bar(this_month, month)}{honest}<div class="row" style="margin-top:8px">{buttons}{usage_link}</div>'
        f'<details style="margin-top:8px"><summary>고급 설정</summary>{form(ctx, "provider_edit", "connect", advanced)}'
        f'<div class="row" style="margin-top:8px">{extra}</div></details></div>')


def duty_card(ctx: Ctx) -> str:
    store = ctx.store
    names = [p["name"] for p in store.candidates()]        # 진짜 AI 가 있으면 예시는 후보에 없다
    saved = store.duty()
    rows = ""
    for task in TASK_NAMES:
        main, backup = saved.get(task, ("", ""))
        if store.auto_on():                                # 자동일 때는 지금 실제로 가는 차례를 보여 준다
            order = store.ranked(task)
            main, backup = (order + ["", ""])[0], (order + ["", ""])[1]
        main = main if main in names else store.pick(task)

        def opts(current: str) -> str:
            return '<option value="">(없음)</option>' + "".join(
                f'<option {"selected" if n == current else ""}>{e(n)}</option>' for n in names)
        rows += (f'<div class="row" style="padding:5px 0"><b style="min-width:92px">{e(task_chip(task))}</b>'
                 f'<select name="main_{e(task)}" style="max-width:170px" aria-label="{e(task)} 담당">{opts(main)}</select>'
                 f'<span class="small muted">막히면</span>'
                 f'<select name="backup_{e(task)}" style="max-width:170px" aria-label="{e(task)} 막히면">{opts(backup)}</select></div>')
    auto = store.auto_on()
    head = (f'<label class="row" style="gap:8px;margin-bottom:8px"><input type="checkbox" name="auto" value="1" {"checked" if auto else ""}>'
            '<span><b>자동으로 나누기 (추천)</b> <span class="small muted">연결된 AI 가운데 그 일을 잘하는 쪽에 맡기고, '
            '막히면 다음 AI 로 넘깁니다. 직접 정하려면 체크를 풀고 아래에서 고른 뒤 저장하세요.</span></span></label>')
    return (f'<div class="card"><h2>누가 무엇을 맡나요</h2>'
            + form(ctx, "duty", "connect", head + rows + '<div class="row end" style="margin-top:10px"><button class="btn primary">저장</button></div>')
            + "</div>")


def claude_card(ctx: Ctx) -> str:
    """Claude·Duet·Aside. 사장님에게만 — 이 문들은 사장님 작업 공간에만 닿는다."""
    store, doors = ctx.store, ctx.doors
    says = "".join(f'<span class="row" style="gap:6px"><span class="chip static" style="font-size:14px">“{e(s)}”</span>'
                   f'<button type="button" class="btn sm" data-copy="{e(s)}">복사</button></span>' for s in SAY_TO_CLAUDE)
    used = any(r["source"] == "Claude" for r in store.runs(200))
    mcp, hook = doors.get("mcp", ""), doors.get("hook", "")

    def step(done: bool, text: str) -> str:
        return f'<div class="check {"done" if done else ""}"><span class="mark"></span><div class="grow">{text}</div></div>'
    copy_mcp = (f'<button type="button" class="btn sm" data-copy="{e(mcp)}">연결 주소 복사</button>' if mcp else
                '<span class="small muted">서버에 연결 열쇠가 아직 없습니다 — 아래 «자세히» 를 보세요</span>')
    no_hook = "" if hook else ' <span class="small muted">서버에 PC 문 열쇠가 아직 없어 주소 자리가 비어 있습니다</span>'
    return (
        '<div class="card"><h2>Claude 에게 말로 시키기</h2>'
        + step(bool(mcp), f'<b>1. 연결 주소를 복사합니다</b> {copy_mcp}')
        + step(used, '<b>2. Claude 설정 → 커넥터 → «맞춤 커넥터 추가» 에 붙여 넣습니다</b>')
        + step(used, '<b>3. Claude 대화창에서 아래처럼 말해 봅니다</b>')
        + f'<div class="todo" style="margin:8px 0">{says}</div>'
        '<p class="help">Claude 로는 승인·지우기·설정 변경을 못 합니다. 승인은 이 화면에서 사람이 합니다. '
        '연결 주소는 비밀번호와 같으니 다른 곳에 붙이지 마세요.</p>'
        + ("" if not Store.server_ai() else
           '<h2 style="margin-top:18px">Aside 가 내 PC 에서 일을 가져가게 하기</h2>'
           '<p class="help">Aside 루틴을 <b>하나만</b> 만들고 아래 문구를 붙여 넣으면, 승인한 글과 구독 계정 일을 가져가서 해 줍니다.</p>'
           f'<textarea class="hide" id="asidetext">{e(aside_text(hook))}</textarea>'
           '<button type="button" class="btn" data-copy="#asidetext">Aside 루틴 문구 복사</button>'
           f'{no_hook}')
        + '<details style="margin-top:12px"><summary>자세히 (서버 관리자용)</summary>'
        '<p class="small">연결 주소는 서버의 문 열쇠 두 개로 만들어집니다(클라우드: <code>bash deploy/루틴허브.sh</code>, '
        '다시 보기 <code>bash deploy/루틴허브.sh 주소</code>). Claude 연결 문은 MCP 규격이고 도구는 11개입니다: '
        '상태 보기, AI 목록, 루틴 목록·만들기·켜고 끄기·지금 돌리기, 명령, 웹 명령, 승인함 보기, 발행 대기 보기, 실행 기록. '
        '내 PC 의 Claude 앱에는 <code>python cli.py mcp</code> 로도 붙습니다. 텔레그램 알림은 설정의 «고급» 에 있습니다.</p>'
        '</details></div>')


def aside_text(hook: str) -> str:
    """다리 설정에 넣을 주소(설명서 주소). 다리는 여기서 순서와 지시 틀을 읽는다. 비밀번호와 같다."""
    return hook.replace("/queue", "/api/manifest") if hook else "[PC 문 주소]"


def brand_rows(store: Store, brand) -> list[dict]:
    """이 회사로 연결해 둔 진짜 AI 들(예시 제외)."""
    return [p for p in store.providers() if not p["example"] and brand_of(p).key == brand.key]


def row_state(store: Store, rows: list[dict]) -> tuple[str, str, bool]:
    """목록 한 줄의 상태: (색, 글, 연결됐나)."""
    api = [p for p in rows if p["connect"] == "api" and p["enabled"]]
    pc = [p for p in rows if p["connect"] == "pc" and p["enabled"]]
    if api:
        p = api[0]
        if p["status"] == "failed":
            return "bad", runner.why(p["status_note"]), False
        if store.ready(p):
            jobs = "·".join(task_chip(t).split(" ", 1)[1] for t in runner.serving(store, p["name"]))
            return "ok", "✓ 연결됨" + (f" · {jobs} 담당" if jobs else " · 다른 AI 가 막히면 대신합니다"), True
    if pc:
        tone, text = runner.pc_state(store)
        return tone, text, True
    if rows:
        return "", "꺼 두었습니다", False
    return "", "연결 안 됨", False


def connect_dialog(ctx: Ctx, brand, rows: list[dict]) -> str:
    """[연결] 을 누르면 뜨는 작은 창 하나. 단계가 없다 — 붙여 넣고 [연결]."""
    owner = ctx.who.role == OWNER and not ctx.door
    parts = [f'<div class="row" style="margin-bottom:14px"><span class="logo" style="background:{brand.color}">{e(brand.logo)}</span>'
             f'<h2 class="grow" style="margin:0">{e(brand.name)} 연결</h2>'
             '<button type="button" class="btn sm" data-close aria-label="닫기">✕</button></div>']
    if brand.can_key:
        other = ""
        if brand.key == "other":
            kinds = "".join(f'<option value="{k}">{label}</option>' for k, label in
                            (("openai", "ChatGPT 와 같은 방식(대부분)"), ("anthropic", "Claude 와 같은 방식"), ("gemini", "Gemini 와 같은 방식")))
            other = ('<label class="f">이름</label><input type="text" name="name" required placeholder="예: 우리 회사 AI">'
                     '<label class="f">그 서비스가 알려 준 접속 주소</label><input type="url" name="base_url" required placeholder="https://">'
                     f'<label class="f">방식</label><select name="api_kind">{kinds}</select>')
        opener = (f'<a class="btn" href="{e(brand.key_url)}" target="_blank" rel="noopener noreferrer">'
                  f'{e(brand.maker)} 에서 연결 코드 만들기 ↗</a>'
                  '<p class="help">그 화면에서는 «API key» 라고 부릅니다. 비밀번호 같은 것이니, 만들어서 복사해 와 아래에 붙여 넣으세요.</p>'
                  if brand.key_url else '<p class="help">그 서비스에서 받은 연결 코드(비밀번호 같은 것)를 붙여 넣으세요.</p>')
        lock = "" if vault.ready() else f'<p class="banner warn">{e(vault.why_not())}</p>'
        inner = (f'<input type="hidden" name="brand" value="{brand.key}">{other}'
                 f'<label class="f" for="code-{brand.key}">여기에 붙여 넣기</label>'
                 f'<input type="password" id="code-{brand.key}" name="code" required autocomplete="off" data-code="{brand.key}" '
                 'placeholder="연결 코드를 붙여 넣으세요">'
                 '<div class="banner info hide" data-guess style="margin-top:8px"></div>'
                 '<div class="row end" style="margin-top:12px"><button class="btn primary big">연결</button></div>'
                 '<p class="help">누르면 저장하고, 알맞은 모델을 고르고, 짧은 시험 질문을 한 번 보내 봅니다(몇 초 걸립니다). '
                 '붙여 넣은 값은 암호로 보관하고 화면에 다시 보여 주지 않습니다.</p>')
        parts.append(opener + lock + form(ctx, "connect", "connect", inner, 'data-busy="연결하는 중…"'))
    if owner and brand.key not in ("other", "nanobanana"):
        has_pc = any(p["connect"] == "pc" for p in rows)
        hook = ctx.doors.get("hook", "")
        no_hook = "" if hook else ('<p class="small muted">서버에 PC 문이 아직 없어 문구의 주소 자리가 비어 있습니다 — '
                                   '아래 «Claude·Aside 도우미» 의 «자세히» 를 보세요.</p>')
        body = ('<p class="help"><b>이 PC 의 Aside 로 연결</b> — 구독 계정은 서버가 직접 쓰지 않고, 내 PC 의 Aside 가 일을 가져가서 '
                f'{e(brand.name)} 에 대신 시킵니다.</p>'
                f'<textarea class="hide" id="aside-{brand.key}">{e(aside_text(hook))}</textarea>'
                f'<div class="row"><button type="button" class="btn" data-copy="#aside-{brand.key}">① Aside 루틴 문구 복사</button>'
                '<span class="small muted">② Aside 에서 루틴을 하나 만들어 붙여 넣기</span></div>' + no_hook
                + (f'<p class="small"><span class="dot {runner.pc_state(ctx.store)[0]}"></span> {e(runner.pc_state(ctx.store)[1])}</p>'
                   if has_pc else form(ctx, "connect_pc", "connect",
                                       f'<input type="hidden" name="brand" value="{brand.key}">'
                                       '<div class="row end" style="margin-top:10px"><button class="btn">③ 구독으로 연결</button></div>'))
                + '<p class="help">구독 로그인을 서버에서 대신 쓰는 것은 그 회사 약관이 허용하지 않을 수 있어 만들지 않았습니다. '
                  '그래서 서버는 «연결 코드», 구독은 «내 PC 의 Aside» 방식입니다.</p>')
        parts.append(f'<details style="margin-top:14px"><summary>연결 코드 없이 구독만 쓰고 있어요</summary>{body}</details>'
                     if brand.can_key else body)
    return f'<dialog class="dlg" id="dlg-{brand.key}">{"".join(parts)}</dialog>'


def provider_list(ctx: Ctx) -> str:
    """맨 위 — 회사 목록. 줄마다 [연결] 버튼 하나."""
    store = ctx.store
    lines, dialogs = "", ""
    for brand in BRANDS.values():
        rows = brand_rows(store, brand)
        tone, text, linked = row_state(store, rows)
        failed = tone == "bad" and any(p["connect"] == "api" for p in rows)
        label = "다시 붙여 넣기" if failed else ("다시 연결" if linked else "연결")
        off = ""
        if rows and brand.key != "other":
            off = "".join(form(ctx, "provider_delete", "connect",
                               f'<input type="hidden" name="id" value="{p["id"]}">'
                               f'<button class="btn sm" data-twice="정말 끊을까요?">끊기</button>', 'class="inline"') for p in rows[:1])
        lines += (f'<div class="prow"><span class="logo" style="background:{brand.color}">{e(brand.logo)}</span>'
                  f'<div class="grow"><b>{e(brand.name)}</b><br>'
                  f'<span class="small {"" if tone else "muted"}"><span class="dot {tone}"></span> {e(text)}</span></div>'
                  f'{off}<button type="button" class="btn {"" if linked else "primary"}" data-open="#dlg-{brand.key}">{label}</button></div>')
        dialogs += connect_dialog(ctx, brand, rows)
    extra = [p for p in store.providers() if not p["example"] and brand_of(p).key == "other"]
    for p in extra:                                       # «기타» 로 붙인 것들은 줄을 따로
        tone, text, _ = row_state(store, [p])
        lines += (f'<div class="prow"><span class="logo" style="background:#6b7280">+</span><div class="grow"><b>{e(p["name"])}</b><br>'
                  f'<span class="small"><span class="dot {tone}"></span> {e(text)}</span></div>'
                  + form(ctx, "provider_delete", "connect", f'<input type="hidden" name="id" value="{p["id"]}">'
                         '<button class="btn sm" data-twice="정말 끊을까요?">끊기</button>', 'class="inline"') + '</div>')
    prefixes = json.dumps([[pre, b.key, b.name] for b in BRANDS.values() for pre in b.prefixes], ensure_ascii=False)
    return (f'<div class="card" id="providers" data-prefixes="{e(prefixes)}">'
            '<p class="muted" style="margin:0 0 6px">쓰는 AI 의 <b>[연결]</b> 을 누르고 한 번 붙여 넣으면 끝입니다. '
            '연결하는 순간부터 «명령» 과 «루틴» 에 쓰입니다.</p>'
            f'{lines}</div>{dialogs}')


ASIDE_EVERY = ("1", "2", "5", "10", "30")
BRIDGE_MAX = ("1", "2", "3")
BRIDGE_MINUTES = ("5", "10", "20", "30")


def ago_word(minutes: float) -> str:
    if minutes < 1.5:
        return "방금"
    return f"{minutes:.0f}분 전" if minutes < 90 else f"{minutes / 60:.0f}시간 전"


def took_word(j: dict) -> str:
    """시킨 뒤 Aside 가 가져갈 때까지 걸린 시간."""
    try:
        gap = (schedule.datetime.strptime(j["took_at"], "%Y-%m-%d %H:%M:%S")
               - schedule.datetime.strptime(j["made_at"], "%Y-%m-%d %H:%M:%S")).total_seconds()
    except (ValueError, TypeError):
        return ""
    who = f"{j['worker']} 가 " if j["worker"] else ""
    return f" · {who}{gap:.0f}초 만에 가져감" if gap < 120 else f" · {who}{gap / 60:.0f}분 만에 가져감"


def job_word(j: dict) -> tuple[str, str]:
    """맡긴 일 한 줄의 상태: (색, 글)."""
    if j["status"] == "done":
        return "ok", "완료"
    if j["status"] == "failed":
        return "bad", "실패"
    if j["status"] == "asking":
        return "warn", "Aside 가 묻고 있어요"
    if j["status"] == "answered":
        return "", "답함"
    held = j["lease_until"] and j["lease_until"] >= schedule.now().strftime("%Y-%m-%d %H:%M:%S")
    if held and j["progress"]:
        note = j["progress"][:60]
        return "blue", note if note.startswith("Aside 처리 중") else "Aside 처리 중 — " + note
    if held:
        return "blue", "PC 가 받음"
    return "warn", "보냄 — PC 를 기다리는 중"


def wake_badge(store: Store, r: dict) -> str:
    """(선택 기능) Aside 쪽 깨우기 일정과 이어졌는지. 기본(다리)에서는 아무것도 안 보인다."""
    if Store.server_ai() or r["example"] or store.settings()["aside_wake"] != "1" or store.bridges():
        return ""                                    # 다리가 붙어 있으면 Aside 쪽 깨우기 일정은 필요 없다
    state = aside.wake_of(store, r)["state"]
    return {"needs_link": '<span class="badge warn">Aside 일정 연결 필요 — 다음 동기화 때 자동 연결</span>',
            "stale": '<span class="badge warn">일정이 바뀜 — 다음 동기화 때 Aside 일정도 맞춰집니다</span>',
            "linked": '<span class="badge ok">Aside 일정 연결됨</span>'}.get(state, "")


def usage_line(ctx: Ctx, big: bool = True) -> str:
    """다리가 올린 Aside 사용량 — 크게. 돈 표기는 없다."""
    view = aside.usage_view(ctx.store)
    if not view:
        return ""
    text = f"Aside {view['text']}" if view["readable"] else "Aside 사용량을 받았지만 읽을 수 없는 모양입니다"
    size = "font-size:17px;font-weight:700" if big else ""
    return (f'<div class="card" id="usage" style="padding:12px 16px"><div style="{size}">📊 {e(text)}</div>'
            f'<span class="small muted">{e(view["by"] or "다리")} 가 {e(view["at"][5:])} 에 알려 줌</span></div>')


def ask_cards(ctx: Ctx, back: str) -> str:
    """«Aside 가 묻고 있어요» — 답하면 문맥이 붙은 새 일로 다시 나간다."""
    out = ""
    for j in ctx.store.asking():
        try:
            options = json.loads(j["options"] or "[]")
        except ValueError:
            options = []
        hid = f'<input type="hidden" name="id" value="{j["id"]}">'
        picks = "".join(f'<button class="btn" name="pick" value="{e(o)}">{e(o)}</button>' for o in options)
        out += ('<div class="card" style="border-color:#e0a800"><h2 style="margin:0 0 4px">❓ Aside 가 묻고 있어요</h2>'
                f'<p class="small muted">{e(j["title"][:80])}</p><p><b>{e(j["question"])}</b></p>'
                + form(ctx, "aside_answer", back,
                       f'{hid}<div class="chips">{picks}</div>'
                       '<div class="row" style="margin-top:8px"><input type="text" name="answer" class="grow" '
                       'placeholder="직접 답 적기" aria-label="답"><button class="btn primary">답 보내기</button></div>') + '</div>')
    return out


def _answer_of(ctx: Ctx, j: dict) -> str:
    """Aside 쪽 말풍선의 속."""
    tone, word = job_word(j)
    meta = f'<span class="badge {tone}">{e(word)}</span> <span class="small muted">{e(j["provider"])}{e(took_word(j))}</span>'
    body = ""
    if j["status"] == "done":
        result = (j["result"] or "").strip()
        if j["summary"] and j["summary"].strip() != result:
            body += f'<div style="margin-top:6px"><b>{e(j["summary"])}</b></div>'
        if result:
            body += f'<div style="margin-top:6px;white-space:pre-wrap">{e(result[:4000])}{"…" if len(result) > 4000 else ""}</div>'
        try:
            made = json.loads(j["made"] or "[]")
        except ValueError:
            made = []
        if made:
            body += f'<div style="margin-top:6px"><a class="btn sm" href="{ctx.base}/routines">루틴 보기 ({len(made)}개 만듦)</a></div>'
    elif j["status"] == "failed":
        body = f'<div class="small" style="margin-top:6px">까닭: {e((j["result"] or "알 수 없음")[:300])}</div>'
    elif j["status"] in ("asking", "answered"):
        body = f'<div style="margin-top:6px">❓ {e(j["question"])}</div>'
    else:
        body = '<div class="small muted" style="margin-top:6px">Aside 가 처리 중…</div>' if j["lease_id"] else ""
    return f'<div class="say ai">{meta}{body}</div>'


def live(ctx: Ctx) -> str:
    """명령 화면의 대화 — 5초마다 이 조각을 받아 바꿔 끼운다. 내 글 → (보냄 · PC 가 받음 · Aside 처리 중) → 답."""
    store = ctx.store
    if Store.server_ai():
        return ""
    asks = ask_cards(ctx, "command")
    thread = store.latest_thread()
    turns = store.thread_jobs(thread)
    others = [j for j in store.recent_pc_jobs(8) if j["thread_id"] != thread or not thread][:5]
    if not turns and not others:
        return asks
    tone, text = runner.pc_state(store)
    waiting = len(store.free_jobs())
    how = f'{ctx.base}/connect' if ctx.who.can_manage else f'{ctx.base}/home#mypc'
    if tone == "bad":
        status = (f'<p class="banner warn" role="status" style="margin:8px 0">🖥 <span class="grow">{e(text)}</span>'
                  f'<a class="btn sm" href="{how}">다리 켜는 법</a></p>')
    else:
        status = f'<p class="small"><span class="dot {tone}"></span> {e(text)}</p>'
    chat = ""
    for j in turns:
        mine = j["origin"] or j["title"]
        if j["parent_id"]:                                   # 물음에 답해 이어진 차례 — 내 말은 그 답이다
            try:
                mine = store.job(j["parent_id"])["result"] or mine
            except Exception:                                # noqa: BLE001
                pass
        chat += f'<div class="say me">{e(mine[:2000])}</div>{_answer_of(ctx, j)}'
    rows = ""
    for j in others:
        jt, word = job_word(j)
        brief = (j["summary"] or (j["result"] or "").strip().splitlines()[0][:160]) if j["status"] == "done" and (j["summary"] or j["result"]) else ""
        if j["status"] == "failed" and j["result"]:
            brief = "까닭: " + j["result"][:160]
        rows += (f'<div class="row" style="padding:6px 0;align-items:flex-start"><span class="grow small" style="overflow-wrap:anywhere">'
                 f'<b>{e(j["title"][:80])}</b><br><span class="muted">{e(j["provider"])} · {e(j["created"][5:])}{e(took_word(j))}</span>'
                 + (f'<br><span class="small">{e(brief)}</span>' if brief else "")
                 + f'</span><span class="badge {jt}">{e(word)}</span></div>')
    head = f'Aside 와의 대화 — 기다리는 일 {waiting}건' if waiting else "Aside 와의 대화"
    more = f'<h3 style="margin:14px 0 2px">그 밖에 맡긴 일</h3>{rows}' if rows and chat else rows
    return f'{asks}<div class="card" id="waiting"><h2 style="margin:0 0 4px">{head}</h2>{status}{chat}{more}</div>'


def waiting_card(ctx: Ctx) -> str:
    if Store.server_ai():
        return ""
    return f'<div id="live" data-live="{ctx.base}/part/live">{live(ctx)}</div>'


def aside_steps(ctx: Ctx, box: str) -> str:
    """«다리» 설치 안내와 상태 한 줄. 다리는 PC 에 떠 있는 AI 없는 작은 프로그램이다."""
    hook = ctx.doors.get("hook", "")
    tone, text = runner.pc_state(ctx.store)
    on = bool(ctx.store.bridges())
    no_hook = "" if hook else ('<p class="banner warn">서버에 PC 문이 아직 없어 주소 자리가 비어 있습니다. '
                               '서버를 맡은 분께 알려 주세요(<code>bash deploy/루틴허브.sh</code>).</p>')

    def step(done: bool, body: str) -> str:
        return f'<div class="check {"done" if done else ""}"><span class="mark"></span><div class="grow">{body}</div></div>'
    return (f'<textarea class="hide" id="{box}">{e(aside_text(hook))}</textarea>'
            f'<p style="margin:6px 0 10px;font-size:16px"><span class="dot {tone}"></span> <b>{e(text)}</b></p>'
            + step(on, '<b>1. Aside CLI 를 켭니다</b><br><span class="small muted">Aside 설정 → Developers 에서 CLI 설치 → 터미널에서 '
                       '<code>aside login</code> → Aside 설정 → Devices 에서 코드 승인.</span>')
            + step(on, '<b>2. PC 에 «다리» 파일을 두고 실행합니다</b> '
                       f'<button type="button" class="btn sm primary" data-copy="#{box}">다리에 넣을 주소 복사</button>'
                       '<br><span class="small muted">파일(<code>routine-hub-bridge.ps1</code>)은 Aside 가 PC 에 만들어 줍니다. '
                       '복사한 주소는 다리의 설정 파일(또는 환경변수)에만 넣습니다.</span>')
            + step(on, '<b>3. 로그인할 때 자동으로 켜지게 해 둡니다</b><br><span class="small muted">다리 파일의 안내에 있는 한 줄입니다. '
                       '위 점이 초록(«다리 연결됨»)이면 끝입니다.</span>')
            + no_hook
            + '<p class="help">다리는 AI 가 아닙니다 — 붙어서 기다리는 동안 AI 사용량은 들지 않고, 일이 올 때만 Aside 를 깨웁니다. '
              '주소는 비밀번호와 같으니 다리 설정 말고 다른 곳(채팅·메일)에는 붙이지 마세요.</p>')


def my_pc_card(ctx: Ctx) -> str:
    """고객 화면 — 자기 PC 의 Aside 를 붙이는 곳."""
    return ('<div class="card" id="mypc"><h2 style="margin:0 0 4px">내 PC 연결</h2>'
            '<p class="help">여기서 시킨 일은 <b>내 PC 의 Aside</b> 가 가져가서, 내가 로그인해 둔 구독 계정으로 합니다. '
            'PC 의 «다리» 가 켜져 있으면 바로 처리됩니다.</p>' + aside_steps(ctx, "aside-mine") + '</div>')


PC_PICKS = ("claude", "chatgpt", "gemini", "grok", "perplexity", "nanobanana")


def pc_connect(ctx: Ctx) -> str:
    """PC 전용 연결 화면 — 내 PC 의 Aside 하나, 그리고 (원하면) 어느 구독으로 시킬지."""
    store = ctx.store
    real_pc = [p for p in store.providers() if not p["example"] and p["connect"] == "pc" and p["enabled"]]
    if not real_pc:
        first = ('<div class="card"><div class="prow" style="border:0"><span class="logo" style="background:#6d5bd0">A</span>'
                 '<div class="grow"><b>내 PC 의 Aside</b><br><span class="small muted"><span class="dot"></span> 연결 안 됨</span></div>'
                 + form(ctx, "connect_pc", "connect", '<input type="hidden" name="brand" value="aside">'
                        '<button class="btn primary big">연결</button>', 'class="inline"') + '</div>'
                 '<p class="help">누르면 바로 다음에 Aside 에 붙일 문구가 나옵니다. 연결 코드도 결제 등록도 필요 없습니다 — '
                 '일은 내 PC 의 Aside 가 내가 로그인해 둔 구독 계정으로 합니다.</p></div>')
    else:
        first = ('<div class="card"><div class="row"><span class="logo" style="background:#6d5bd0">A</span>'
                 '<h2 class="grow" style="margin:0">내 PC 의 Aside</h2></div>' + aside_steps(ctx, "aside-main") + '</div>'
                 + usage_line(ctx))
    lines = ""
    for key in PC_PICKS:
        brand = BRANDS[key]
        rows = [p for p in brand_rows(store, brand) if p["connect"] == "pc"]
        jobs = "·".join(task_chip(t).split(" ", 1)[1] for t in brand.tasks)
        if rows:
            state = '<span class="dot ok"></span> 이 구독으로 시킵니다'
            button = form(ctx, "provider_delete", "connect", f'<input type="hidden" name="id" value="{rows[0]["id"]}">'
                          '<button class="btn sm" data-twice="정말 뺄까요?">빼기</button>', 'class="inline"')
        else:
            state = f'<span class="muted">{e(jobs)}</span>'
            button = form(ctx, "connect_pc", "connect", f'<input type="hidden" name="brand" value="{key}">'
                          '<button class="btn sm">쓰기</button>', 'class="inline"')
        lines += (f'<div class="prow"><span class="logo" style="background:{brand.color}">{e(brand.logo)}</span>'
                  f'<div class="grow"><b>{e(brand.name)}</b><br><span class="small">{state}</span></div>{button}</div>')
    picks = ('<details class="card"><summary><b>어느 구독으로 시킬까요</b> <span class="small muted">고르지 않아도 됩니다 — '
             'Aside 가 알아서 합니다</span></summary>'
             '<p class="help">구독이 있는 AI 를 [쓰기] 로 고르면, 그 AI 가 잘하는 일은 Aside 가 그 사이트에 로그인된 내 계정으로 시킵니다. '
             '여럿을 고르면 일마다 자동으로 나눕니다.</p>' + lines + '</details>')
    note = ('<p class="help" style="margin:4px 2px 14px">서버는 AI 회사를 직접 부르지 않습니다 — 추가 비용이 없습니다. '
            '대신 <b>PC 와 Aside 가 켜져 있을 때만</b> 일이 처리되고, 답은 Aside 가 다녀간 뒤에 옵니다. '
            '구독의 사용 한도에 닿으면 그만큼 늦어집니다.</p>')
    out = [first, note, picks]
    if ctx.who.role == OWNER and not ctx.door:
        out.append('<details class="card"><summary><b>Claude 에게 말로 시키기</b> <span class="small muted">Claude 대화창에 연결</span></summary>'
                   f'{claude_card(ctx)}</details>')
    cards = "".join(provider_card(ctx, p) for p in store.providers() if p["connect"] == "pc")
    if cards:
        out.append('<details class="card" id="advanced"><summary><b>고급</b> <span class="small muted">계정마다 세부 지시·한도 · 담당 직접 정하기 '
                   '(만지지 않아도 됩니다)</span></summary>'
                   f'<div class="grid two" style="margin-top:12px">{cards}</div>{duty_card(ctx)}</details>')
    return "".join(out)


def connect(ctx: Ctx) -> str:
    store = ctx.store
    if not Store.server_ai():
        return pc_connect(ctx)
    out = [provider_list(ctx)]
    if ctx.who.role == OWNER and not ctx.door:
        out.append(f'<details class="card"><summary><b>Claude·Aside 도우미</b> <span class="small muted">말로 시키기 · 내 PC 가 일을 가져가게 하기</span></summary>'
                   f'{claude_card(ctx)}</details>')
    cards = "".join(provider_card(ctx, p) for p in store.providers())
    if cards:
        out.append('<details class="card" id="advanced"><summary><b>고급</b> <span class="small muted">AI 마다 세부 설정 · 담당 직접 정하기 '
                   '(만지지 않아도 됩니다)</span></summary>'
                   f'<div class="grid two" style="margin-top:12px">{cards}</div>{duty_card(ctx)}</details>')
    return "".join(out)


def preset_buttons(ctx: Ctx, action: str, back: str, current: str, table: dict, unit) -> str:
    buttons = "".join(f'<button class="btn {"primary" if name == current else ""}" name="preset" value="{e(name)}">'
                      f'{e(name)}<span class="small" style="font-weight:500">{e(unit(value))}</span></button>'
                      for name, value in table.items())
    return form(ctx, action, back, f'<div class="row">{buttons}</div>')


def settings(ctx: Ctx) -> str:
    store, who = ctx.store, ctx.who
    s = store.settings()
    label_on = s["ai_label"] != "0"
    per_day = int(s["publish_per_day"] or 3)
    out = [
        '<div class="card"><h2>사용량 프리셋</h2><p class="help">AI 하나를 하루·한 달에 몇 번까지 부를지입니다. '
        '한도에 닿으면 «막히면 넘길 AI» 로 넘기고, 없으면 멈춥니다. AI 마다 따로 정하려면 연결 화면의 «고급 설정».</p>'
        + preset_buttons(ctx, "usage_preset", "settings", s["usage_preset"], USAGE_PRESETS,
                         lambda v: f" 하루 {v[0]} · 한 달 {v[1]}회") + "</div>",
        '<div class="card"><div class="row"><div class="grow"><h2 style="margin:0">«AI 생성» 표시</h2>'
        '<p class="help">AI 가 만든 글 끝에 «AI 가 생성했습니다» 를 붙입니다. 켜 두기를 권합니다.</p></div>'
        + form(ctx, "ai_label", "settings", f'<button aria-label="{"끄기" if label_on else "켜기"}"></button>',
               f'class="switch {"on" if label_on else ""}"') + "</div></div>",
        '<div class="card"><div class="row"><div class="grow"><h2 style="margin:0">하루 발행 편수</h2>'
        '<p class="help">하루에 이만큼만 «발행 대기» 에서 내줍니다. 한꺼번에 많이 올려 계정이 다치는 것을 막습니다.</p></div>'
        + form(ctx, "publish_per_day", "settings",
               f'<div class="pm" data-min="1" data-max="20"><button type="button" data-d="-1" aria-label="줄이기">−</button>'
               f'<b>{per_day}편</b><button type="button" data-d="1" aria-label="늘리기">＋</button>'
               f'<input type="hidden" name="value" value="{per_day}"></div>') + "</div></div>",
    ]
    if store.example_count():
        out.append('<div class="card"><div class="row"><div class="grow"><h2 style="margin:0">예시 지우기</h2>'
                   f'<p class="help">처음에 넣어 둔 예시 {store.example_count()}개를 한 번에 지웁니다. 직접 넣은 것은 남습니다.</p></div>'
                   + form(ctx, "clear_examples", "settings",
                          '<button class="btn danger" data-twice="정말 지울까요?">예시 지우기</button>') + "</div></div>")
    adv = "".join(f'<a class="btn" href="{e(url)}">{e(label)}</a>' for label, url in ctx.advanced)
    extra = ""
    if who.role == OWNER and not ctx.door:
        extra = ('<h3 style="margin-top:14px">텔레그램 알림</h3>'
                 + form(ctx, "telegram", "settings",
                        f'<div class="row"><input type="text" name="chat" value="{e(s["telegram_chat"])}" placeholder="대화방 번호" '
                        'style="max-width:220px" aria-label="대화방 번호"><button class="btn">저장하고 시험 알림</button></div>'
                        '<p class="help">봇에게 /start 를 보내고 «지금 깨우기» 를 누르면 대화방 번호를 알려 줍니다. '
                        '봇 토큰은 서버 환경변수 <code>TELEGRAM_BOT_TOKEN</code> 에 넣습니다.</p>')
                 + form(ctx, "tick", "settings", '<button class="btn">지금 깨우기</button>')
                 + f'<p class="help">AI 키 금고: {"준비됨" if vault.ready() else e(vault.why_not())}</p>'
                 + f'<p class="help"><span class="dot {keep.state()[0]}"></span> 장부·키 보관: {e(keep.state()[1])} '
                 + tip("서버는 쉬었다 깨어날 때 디스크가 비워집니다. 그래서 장부(화면에서 넣은 키 포함)를 바뀔 때마다 "
                       "버킷에 올려 두고, 켜질 때 받아 옵니다.") + '</p>')
    if not Store.server_ai():
        def picks(name: str, values: tuple, now: str, unit: str) -> str:
            return "".join(f'<label><input class="pick" type="radio" name="{name}" value="{v}" {"checked" if v == now else ""}>'
                           f'<span class="chip">{v}{unit}</span></label>' for v in values)
        gaps = ""
        for g in store.gaps():
            gaps += (f'<div class="item"><div class="head"><span class="title">{e(g["title"])}</span>'
                     + form(ctx, "gap_done", "settings", f'<input type="hidden" name="id" value="{g["id"]}">'
                            '<button class="btn sm">처리됨</button>', 'class="inline"') + '</div>'
                     f'<p class="small">{e(g["detail"])}</p>'
                     + (f'<p class="small muted">바라는 것: {e(g["wanted"])}</p>' if g["wanted"] else "")
                     + f'<p class="small muted">{e(g["created"])}</p></div>')
        tone, text = runner.pc_state(store)
        wake_on = s["aside_wake"] == "1"
        extra += ('<h3 style="margin-top:14px">다리</h3>'
                  f'<p><span class="dot {tone}"></span> {e(text)} · <a href="{ctx.base}/connect">설치 안내</a></p>'
                  + form(ctx, "bridge_set", "settings",
                         f'<label class="f">동시에 몇 건까지</label><div class="chips">{picks("max", BRIDGE_MAX, s["bridge_max"] or "1", "건")}</div>'
                         f'<label class="f">일 하나의 제한 시간</label><div class="chips">{picks("timeout", BRIDGE_MINUTES, s["bridge_timeout"] or "10", "분")}</div>'
                         '<label class="f" for="quiet">조용한 시간 — 이때는 예약 루틴만 처리합니다</label>'
                         f'<div class="row"><input type="text" id="quiet" name="quiet" value="{e(s["bridge_quiet"])}" '
                         'placeholder="예: 02-07 (비우면 쓰지 않음)" style="max-width:220px"><button class="btn">다리 설정 저장</button></div>')
                  + '<details class="item"><summary>선택 기능 <span class="small muted">다리를 못 쓸 때만</span></summary>'
                  + form(ctx, "aside_wake", "settings",
                         f'<div class="row"><span class="grow">Aside 쪽 깨우기 일정으로 돌리기 — 지금 <b>{"켜짐" if wake_on else "꺼짐"}</b></span>'
                         f'<button class="btn sm">{"끄기" if wake_on else "켜기"}</button></div>')
                  + '<p class="help">루틴마다 Aside 에 깨우기 루틴을 만들어 그 시각에만 일을 가져가게 합니다(동기화는 하루 2번 09:00·18:00 권장 — '
                    'Aside 쪽 루틴이 가집니다). 명령은 다음 깨움 때 처리되어 느립니다. 다리가 붙어 있으면 필요 없습니다.</p>'
                  + (form(ctx, "call_hook", "settings",
                          '<label class="f" for="callhook">Aside 호출 알림 주소(웹훅)</label><div class="row">'
                          f'<input type="url" id="callhook" name="url" class="grow" value="{e(s["call_hook"])}" placeholder="비어 있음 — 아무것도 보내지 않습니다">'
                          '<button class="btn">저장</button></div>')
                     + '<p class="help">명령이 쌓이면 이 주소로 짧은 알림만 보냅니다(열쇠·내용은 싣지 않습니다). Aside 쪽 메신저 연결을 쓸 수 있게 된 뒤에 씁니다.</p>'
                     if who.role == OWNER else "") + '</details>'
                  + form(ctx, "door_new", "settings",
                         '<button class="btn danger" data-twice="지금 주소가 바로 막힙니다. 새로 만들까요?">PC 문 열쇠 새로 만들기</button>')
                  + '<p class="help">주소가 새어 나갔을 때 누릅니다. 지금까지의 주소는 바로 막히고, 연결 화면에서 새 주소를 복사해 '
                    '다리 설정에 다시 넣어야 합니다.</p>'
                  + f'<h3 style="margin-top:14px">Aside 가 바라는 기능 {len(store.gaps())}건</h3>'
                  + (gaps or '<p class="help">Aside 가 대시보드에 없는 기능을 만나면 여기에 올립니다. 아직 없습니다.</p>'))
    if adv or extra:
        out.append(f'<div class="card"><details><summary>고급 {"(사장님 전용)" if who.role == OWNER else ""}</summary>'
                   f'<div class="row" style="margin-top:8px">{adv}</div>{extra}</details></div>')
    return "".join(out)


def members(ctx: Ctx) -> str:
    store = ctx.store
    s = store.settings()
    known = {m["key_id"]: m for m in store.members()}
    rows = ""
    for key_id, name in ctx.customers:
        used = store.member_used(key_id)
        limit = store.member_limit(key_id)
        own = known.get(key_id, {}).get("monthly_limit", -1)
        choice = ('<option value="-1"' + (" selected" if own < 0 else "") + f'>기본 따르기 ({e(s["member_preset"])})</option>'
                  + "".join(f'<option value="{v}" {"selected" if own == v else ""}>{e(n)} — 월 {v}회</option>'
                            for n, v in MEMBER_PRESETS.items())
                  + f'<option value="0" {"selected" if own == 0 else ""}>제한 없음</option>')
        custom = own if own > 0 and own not in MEMBER_PRESETS.values() else ""
        rows += (f'<div class="item"><div class="head"><span class="title">{e(name or f"고객 {key_id}")}</span>'
                 f'<span class="badge {"bad" if limit and used >= limit else ""}">이번 달 {used}{f" / {limit}" if limit else ""}회</span></div>'
                 f'{bar(used, limit)}'
                 + form(ctx, "member_limit", "members",
                        f'<input type="hidden" name="key_id" value="{key_id}"><div class="row">'
                        f'<select name="limit" style="max-width:240px" aria-label="이용 한도">{choice}</select>'
                        f'<input type="number" min="1" name="custom" value="{custom}" placeholder="직접 입력(회)" style="max-width:150px" aria-label="직접 입력">'
                        '<button class="btn">저장</button></div>') + "</div>")
    if not rows:
        rows = '<div class="card center muted">아직 키를 드린 고객이 없습니다.</div>'
    give = f'<a class="btn primary" href="{e(ctx.keys_url)}">고객에게 키 주기</a>' if ctx.keys_url else ""
    return (
        '<div class="card"><div class="row"><div class="grow"><h2 style="margin:0">고객 기본 한도</h2>'
        '<p class="help">고객 한 사람이 한 달에 내 AI 를 쓸 수 있는 횟수입니다. 닿으면 멈추고 «한도를 다 썼어요» 로 안내합니다.</p></div>'
        f'{give}</div>'
        + preset_buttons(ctx, "member_preset", "members", s["member_preset"], MEMBER_PRESETS, lambda v: f" 월 {v}회")
        + f'</div><h2 style="font-size:17px">고객 {len(ctx.customers)}명</h2>'
        '<p class="help">고객은 자기 작업 공간만 봅니다. 고객의 글·루틴·기록은 여기에도 보이지 않고, 쓴 횟수만 보입니다.</p>' + rows)


# ════════════════════════════════════════════════ 도움말
TROUBLE = [
    ("루틴이 제때 안 돌아요", "홈의 «자동 실행» 표시가 초록인지 보세요. 빨강이면 서버가 멈춘 것이니 파신 분(사장님)께 알려 주세요. "
     "루틴 카드의 스위치가 꺼져 있지 않은지도 보세요.", "client"),
    ("시켰는데 «한도를 다 썼어요» 라고 나와요", "이번 달 이용 한도에 닿은 것입니다. 다음 달 1일에 다시 쓸 수 있고, "
     "더 필요하면 키를 주신 분께 한도를 늘려 달라고 하세요.", "client"),
    ("승인이 안 돼요", "«확인하는 사람 이름» 이 비어 있으면 승인되지 않습니다. 처음 한 번만 적으면 기억합니다.", "client"),
    ("글이 블로그에 안 올라가요", "이 프로그램은 글을 올리지 않습니다. «발행 대기» 에서 [제목 복사]·[본문 복사] 로 직접 올리고 "
     "[올렸어요] 를 눌러 주세요.", "client"),
    ("기록에 «놓침» 이 있어요", "서버가 쉬던 동안 지나간 때입니다. 밀린 것을 몰아서 돌리지 않고 가장 최근 것 하나만 돌립니다.", "client"),
    ("왜 답이 바로 안 오나요", "서버는 AI 를 직접 부르지 않고 «할 일» 로 적어 둡니다. 내 PC 의 Aside 가 가져가서 "
     "내 구독 계정으로 하고 결과를 돌려주면 그때 답이 보입니다. PC 와 Aside 가 켜져 있어야 합니다.", "client"),
    ("«PC 의 다리가 꺼져 있어요» 가 떠요", "PC 가 꺼져 있거나 «다리» 프로그램이 돌고 있지 않습니다. 다리를 켜면 기다리던 일이 바로 처리됩니다 — "
     "일은 사라지지 않습니다. 열쇠를 새로 만들었다면 연결 화면(고객은 홈의 «내 PC 연결»)에서 주소를 다시 복사해 다리 설정에 넣으세요.", "client"),
    ("API 키로 서버에 바로 연결은 안 되나요", "쓴 만큼 돈이 드는 방식이라 꺼 두었습니다. 지금은 구독 계정만 씁니다. "
     "구독 로그인을 서버에서 대신 쓰는 것도 그 회사 약관이 허용하지 않을 수 있어 만들지 않았습니다.", "manager"),
    ("다른 AI 가 답했어요", "맡은 AI 가 한도에 닿았거나 막혀서 다음 연결된 AI 로 자동으로 넘어간 것입니다. 기록의 «자세히» 에 까닭이 적힙니다.", "manager"),
    ("루틴 카드에 «맡을 AI 없음» 이 떠요", "그 일을 할 수 있는 AI 가 연결돼 있지 않습니다. 연결 화면에서 AI 를 [연결] 해 주세요 "
     "(그림은 나노바나나, 동영상은 아직 서버에서 만들지 않습니다).", "manager"),
    ("연결 코드를 넣었는데 보관이 안 돼요", "서버에 키 금고 열쇠가 없을 때입니다. 사장님이 Cloud Shell 에서 "
     "`bash products/routine-hub/cloud.sh` 를 한 번 돌리면 됩니다.", "manager"),
]
BY_HAND = [
    ("블로그·SNS 에 글 올리기", "서버가 로그인 화면을 대신 누르는 방식은 계정이 정지될 수 있어 넣지 않았습니다. 복사해서 직접 올립니다."),
    ("AI 가 만든 글·그림·영상을 보고 승인하기", "사람이 안 본 것을 많이 내보내면 «양산형 콘텐츠» 로 걸립니다. 뺄 수 없는 안전장치입니다."),
]


def help_page(ctx: Ctx) -> str:
    manage = ctx.who.can_manage
    tone, text = auto_state()
    trouble = "".join(f'<details class="item"><summary>{e(q)}</summary><p>{e(a)}</p></details>'
                      for q, a, who in TROUBLE if manage or who == "client")
    hand = "".join(f'<div class="item"><b>{e(t)}</b><p class="help">{e(w)}</p></div>' for t, w in BY_HAND)
    if manage:
        hand += ('<div class="item"><b>Aside 가 루틴을 만들 수 있어요</b><p class="help">Aside 는 일을 가져가기만 하는 것이 아니라, '
                 '대시보드의 루틴을 직접 만들고 고치고 돌릴 수 있습니다(«이 규칙으로 매일 아침 돌려 줘» 라고 Aside 에게 말하면 됩니다). '
                 '일정은 대시보드가 쥐고, 때가 되면 PC 의 «다리» 가 받아 Aside 에게 시킵니다(다리는 AI 가 아니라서 기다리는 동안 '
                 'AI 사용량이 들지 않습니다). 명령 화면에서는 채팅하듯 이어서 쓸 수 있습니다. Aside 가 만든 루틴에는 «Aside 가 만듦» 표시가 붙고, '
                 '바꾼 것은 «기록» 의 «Aside 가 바꾼 것» 에서 되돌릴 수 있습니다. 지운 루틴은 7일 동안 휴지통에 있습니다. '
                 'Aside 는 승인·설정·접속키는 건드리지 못합니다 — 승인은 늘 사람이 합니다.</p></div>'
                 '<div class="item"><b>Aside 가 못 한 일</b><p class="help">일은 내 PC 의 Aside 가 구독 계정으로 합니다. '
                 'Aside 가 못 하면 «승인·발행» 아래의 «내 구독 계정으로 할 일» 에서 시킬 말을 복사해 직접 시키고 결과를 붙여도 됩니다.</p></div>')
    return (f'<div class="card"><div class="row"><h2 class="grow" style="margin:0">자동 실행</h2>'
            f'<span class="badge {tone}"><span class="dot {tone}"></span> {e(text)}</span></div>'
            '<p class="help">켜 둔 루틴은 정한 때에 알아서 돕니다. 1분마다 돌 차례인지 확인합니다.</p></div>'
            f'<h2 style="font-size:17px">무엇이 안 되나요? 눌러 보세요</h2>{trouble}'
            f'<h2 style="font-size:17px;margin-top:22px">사람이 직접 하는 일</h2>{hand}')


PAGES = {"home": home, "command": command, "routines": routines, "review": review, "records": records,
         "connect": connect, "settings": settings, "members": members, "help": help_page}
MANAGE_ONLY = {"connect", "settings", "members"}
