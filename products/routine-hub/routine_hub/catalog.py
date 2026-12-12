"""화면이 고르게 내놓는 것들 — AI 종류, 업무 아이콘, 루틴 템플릿, 시간 칩.

주소는 그 회사의 **공개 첫 화면·사용량 화면**만 적는다. 값(요금·한도·모델 이름)은 적지 않는다.
모델 이름은 [연결 확인] 때 그 회사가 알려 준 목록에서 고른다(`pick_model`).
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Brand:
    key: str
    name: str
    logo: str                 # 동그라미 안의 글자
    color: str
    link: str = ""            # [열기] — 그 AI 를 쓰는 화면
    usage: str = ""           # [공식 사용량 보기]
    api_kind: str = "openai"
    base_url: str = ""
    can_key: bool = True      # 키로 연결할 수 있는가
    tasks: tuple = ()         # 추천하는 일(미리 체크)
    prefer: tuple = ()        # 모델 목록에서 먼저 고를 낱말
    key_help: str = ""        # 키를 어디서 받는지 한 줄


BRANDS: dict[str, Brand] = {b.key: b for b in [
    Brand("claude", "Claude", "C", "#c96442", "https://claude.ai", "https://claude.ai/settings/usage",
          "anthropic", tasks=("글쓰기", "검토", "요약"), prefer=("sonnet", "haiku", "opus"),
          key_help="Anthropic 콘솔의 API Keys 에서 만듭니다"),
    Brand("chatgpt", "ChatGPT", "G", "#10a37f", "https://chatgpt.com", "https://platform.openai.com/usage",
          "openai", tasks=("글쓰기", "번역", "요약"), prefer=("gpt-4o-mini", "gpt-4o", "gpt-4", "gpt"),
          key_help="OpenAI 플랫폼의 API keys 에서 만듭니다"),
    Brand("gemini", "Gemini", "✦", "#4285f4", "https://gemini.google.com", "https://aistudio.google.com/usage",
          "gemini", tasks=("웹사이트 조사", "단순 정보 확인", "요약"), prefer=("flash", "pro"),
          key_help="Google AI Studio 의 Get API key 에서 만듭니다"),
    Brand("grok", "Grok", "X", "#111111", "https://grok.com", "https://console.x.ai",
          "openai", "https://api.x.ai/v1", tasks=("동영상", "단순 정보 확인"), prefer=("grok",),
          key_help="xAI 콘솔의 API Keys 에서 만듭니다"),
    Brand("nanobanana", "나노바나나", "🍌", "#f5b301", "https://gemini.google.com", "https://aistudio.google.com/usage",
          "gemini", tasks=("이미지",), prefer=("image",),
          key_help="Google AI Studio 의 Get API key 에서 만듭니다 (Gemini 와 같은 키)"),
    Brand("perplexity", "Perplexity", "P", "#1f8a8a", "https://www.perplexity.ai",
          "https://www.perplexity.ai/settings/api", "openai", "https://api.perplexity.ai",
          tasks=("웹사이트 조사", "단순 정보 확인"), prefer=("sonar",),
          key_help="Perplexity 설정의 API 에서 만듭니다"),
    Brand("aside", "Aside", "A", "#6b5bd2", can_key=False, tasks=("웹사이트 조사",)),
    Brand("other", "기타", "+", "#6b7280", tasks=()),
]}


def brand_of(provider: dict) -> Brand:
    """등록된 AI 의 종류. 예전에 넣은 것(종류 칸이 빈 것)은 이름으로 짐작한다."""
    key = provider.get("brand") or ""
    if key in BRANDS:
        return BRANDS[key]
    text = f"{provider.get('name', '')} {provider.get('vendor', '')}".lower()
    for word, key in (("claude", "claude"), ("gpt", "chatgpt"), ("openai", "chatgpt"), ("나노바나나", "nanobanana"),
                      ("gemini", "gemini"), ("grok", "grok"), ("perplexity", "perplexity"), ("퍼플렉시티", "perplexity"),
                      ("aside", "aside")):
        if word in text:
            return BRANDS[key]
    return BRANDS["other"]


def pick_model(brand: Brand, models: list[str]) -> str:
    """그 회사가 알려 준 모델 목록에서 하나 고른다. 목록에 없는 이름은 만들지 않는다."""
    for word in brand.prefer:
        hits = sorted(m for m in models if word in m.lower())
        if hits:
            return hits[-1] if word in ("sonnet", "haiku", "opus", "flash", "pro", "sonar", "grok") else hits[0]
    return models[0] if models else ""


#: 업무 → (아이콘, 짧은 이름). 화면의 칩과 단계 체인에 쓴다.
TASK_ICON = {
    "단순 정보 확인": ("❓", "물어보기"), "웹사이트 조사": ("🔎", "조사"), "글쓰기": ("✍️", "글쓰기"),
    "요약": ("📝", "요약"), "검토": ("🧐", "검토"), "이미지": ("🖼️", "이미지"), "동영상": ("🎬", "동영상"),
    "번역": ("🌐", "번역"), "변화 확인": ("👀", "변화 확인"),
}


def task_chip(task: str) -> str:
    icon, short = TASK_ICON.get(task, ("•", task))
    return f"{icon} {short}"


@dataclass(frozen=True)
class Template:
    key: str
    icon: str
    name: str
    about: str
    steps: tuple = field(default_factory=tuple)      # (업무, 시킬 말)
    when: str = "morning"


TEMPLATES: dict[str, Template] = {t.key: t for t in [
    Template("blog", "✍️", "블로그 글 준비", "주제를 조사하고 초안과 그림까지 준비합니다. 올리기 전에 직접 보고 승인합니다.",
             (("웹사이트 조사", "오늘 쓸 주제의 최근 자료를 찾아 핵심만 정리해 주세요. 주제: "),
              ("글쓰기", "위 자료로 블로그 글 초안을 써 주세요. 소제목 3~4개, 쉬운 말로."),
              ("이미지", "이 글의 대표 그림 1장을 만들어 주세요."))),
    Template("price", "👀", "가격·페이지 변동 살피기", "지켜볼 주소가 바뀌었을 때만 무엇이 달라졌는지 알려 줍니다.",
             (("변화 확인", "지켜볼 주소를 적어 주세요: https://"),
              ("요약", "무엇이 어떻게 바뀌었는지 세 줄로 정리해 주세요.")), "morning"),
    Template("weekly", "📊", "주간 보고서 초안", "한 주 동안의 내용을 모아 보고서 초안을 만듭니다.",
             (("요약", "이번 주에 있었던 일을 항목별로 정리해 주세요: "),
              ("글쓰기", "위 내용으로 주간 보고서 초안을 써 주세요. 한 일 · 다음 주 할 일 · 막힌 점.")), "mon"),
    Template("news", "📰", "관심 분야 소식 모으기", "관심 주제의 새 소식을 찾아 짧게 정리합니다.",
             (("웹사이트 조사", "다음 주제의 최근 소식을 찾아 주세요: "),
              ("요약", "가장 중요한 다섯 가지를 한 줄씩 정리해 주세요.")), "morning"),
    Template("blank", "➕", "빈 루틴", "단계를 직접 고릅니다.", (("요약", ""),), "morning"),
]}

#: 시간 칩 → (되풀이, 때). 한국 시각.
WHEN = {
    "morning": ("매일 아침 8시", "daily", "08:00"),
    "noon": ("매일 점심 12시 30분", "daily", "12:30"),
    "evening": ("매일 저녁 7시", "daily", "19:00"),
    "mon": ("매주 월요일 아침 9시", "weekly", "월 09:00"),
    "fri": ("매주 금요일 오후 5시", "weekly", "금 17:00"),
    "hand": ("내가 누를 때만", "manual", ""),
    "custom": ("직접 정하기", "", ""),
}

#: Claude 에게 건넬 말 — 연결 화면의 «이렇게 말해 보세요».
SAY_TO_CLAUDE = [
    "루틴 목록 보여 줘",
    "매일 아침 8시에 경쟁 상품 값이 바뀌었는지 확인하는 루틴 만들어 줘",
    "승인 기다리는 글이 몇 건이야?",
    "3번 루틴 지금 한 번 돌려 줘",
    "어제 실패한 실행이 있었어?",
]
