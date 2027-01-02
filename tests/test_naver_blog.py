"""3번 네이버 블로그 초안 생성기 테스트.

핵심 검사 셋:
1. **자동 게시 경로가 없는가** (네이버는 글쓰기 API 가 없고, 흉내 내면 계정 정지)
2. **대가성 문구 없이 산출물이 나오는가** (나오면 안 된다 — 표시광고법)
3. **빈칸을 안 채운 글이 통과되는가** (통과되면 안 된다 — 원본성)
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from conftest import load_product_cli
from core.registry import Registry
from naver_blog.demand import (
    DAILY_CALL_LIMIT, DemandError, FixtureClient, Keyword, NaverClient,
    collect, competition_label, make_client,
)
from naver_blog.draft import (
    DRAFT_SYSTEM, Draft, PLACEHOLDER, Request, build_prompt, offline_draft, parse_draft,
)
from naver_blog.policy import (
    BANNED_AUTOMATION, DISCLOSURE, DISCLOSURE_RULES, DisclosureMissing,
    NO_WRITE_API, SPONSOR_KINDS, assert_disclosed, disclosure_for,
)
from naver_blog.review import MIN_CHARS, ready, review

PRODUCT = Path(__file__).resolve().parents[1] / "products" / "naver-blog"
FIXTURES = PRODUCT / "data" / "fixtures"

LONG_BODY = "\n".join([
    "## 첫 소제목", "본문 " * 200, "", "## 둘째 소제목", "본문 " * 200,
    "", "## 셋째 소제목", "본문 " * 200,
])


def _draft(**kwargs) -> Draft:
    base = dict(title="제목입니다", body=LONG_BODY, tags=["가", "나", "다"])
    base.update(kwargs)
    return Draft(**base)


# ------------------------------------------------ 자동 게시 경로가 없다
def test_no_posting_api_is_stated_plainly():
    assert "글쓰기 공개 API 를 제공하지 않습니다" in NO_WRITE_API
    assert "계정이 정지" in BANNED_AUTOMATION


def test_the_client_only_reads():
    """쓰기 메서드가 있으면 안 된다. 읽는 것 둘뿐이다."""
    methods = {name for name in dir(NaverClient) if not name.startswith("_")}
    assert methods == {"blog_count", "trend"}
    for forbidden in ("post_article", "publish", "write", "login"):
        assert forbidden not in methods


def test_no_module_mentions_a_password_field():
    """비밀번호를 받는 자리가 어디에도 없어야 한다."""
    for path in (PRODUCT / "naver_blog").glob("*.py"):
        source = path.read_text(encoding="utf-8")
        for forbidden in ("selenium", "webdriver", "pyautogui", "NAVER_PASSWORD"):
            assert forbidden not in source, f"{path.name} 에 {forbidden} 이 있습니다"


def test_env_example_warns_against_storing_naver_credentials():
    text = (PRODUCT / ".env.example").read_text(encoding="utf-8")
    assert "비밀번호를 여기 적지 마세요" in text


# --------------------------------------------------------- 대가성 문구
@pytest.mark.parametrize("kind", ["sponsored", "affiliate", "paid", "gift"])
def test_paid_posts_need_a_disclosure(kind):
    with pytest.raises(DisclosureMissing, match="대가성 문구가 없습니다"):
        assert_disclosed("아무 말도 없는 본문입니다", kind)


def test_unpaid_posts_need_nothing():
    assert_disclosed("본문", "none") is None
    assert_disclosed("본문", "") is None
    assert disclosure_for("none") == ""


def test_disclosure_fills_in_the_sponsor_name():
    text = disclosure_for("sponsored", "OO상사")
    assert "OO상사" in text
    assert "원고료" in text


def test_disclosure_without_a_name_keeps_the_placeholder():
    assert "OO" in disclosure_for("sponsored")


def test_unknown_sponsor_kind_lists_the_valid_ones():
    with pytest.raises(ValueError, match="쓸 수 있는 것"):
        disclosure_for("뭔가")


def test_draft_with_disclosure_passes_the_check():
    request = Request(topic="주제", sponsor_kind="sponsored", sponsor_name="OO상사")
    draft = offline_draft(request)
    assert draft.disclosure
    assert draft.full_text().startswith(draft.disclosure), "문구는 맨 위에 와야 한다"


def test_disclosure_rules_cover_where_to_put_it():
    joined = " ".join(DISCLOSURE_RULES)
    assert "맨 위" in joined
    assert "더보기" in joined
    assert "해시태그" in joined


def test_parse_draft_blocks_a_paid_post_missing_the_phrase(monkeypatch):
    """모델이 문구를 빼먹어도 여기서 막힌다."""
    import naver_blog.draft as draft_module

    monkeypatch.setattr(draft_module, "disclosure_for", lambda kind, name="": "")
    request = Request(topic="주제", sponsor_kind="sponsored")
    with pytest.raises(DisclosureMissing):
        draft_module.parse_draft("제목: 제목\n---\n본문\n---\n태그: 가", request)


# ------------------------------------------------------------ 빈칸 검사
def test_unfilled_placeholders_block_publishing():
    draft = _draft(body=f"## 소제목\n{PLACEHOLDER}\n{LONG_BODY}")
    issues = review(draft)
    assert not ready(issues)
    blocking = [item for item in issues if item.blocking]
    assert any("채우지 않은 자리" in item.title for item in blocking)


def test_offline_draft_leaves_places_to_fill():
    draft = offline_draft(Request(topic="전세 계약"))
    assert draft.placeholders >= 3, "사람이 쓸 자리를 남겨야 한다"
    assert not ready(review(draft))


def test_a_filled_draft_is_ready():
    assert ready(review(_draft()))


def test_short_body_is_warned_not_blocked():
    issues = review(_draft(body="## 소제목\n짧은 본문"))
    short = [item for item in issues if "짧습니다" in item.title]
    assert short and short[0].level == "warn"
    assert f"{MIN_CHARS:,}" in short[0].detail


def test_banned_phrases_block_publishing():
    draft = _draft(body=LONG_BODY + "\n이 방법이면 무조건 수익 보장됩니다")
    issues = review(draft)
    assert not ready(issues)
    assert any("과장 문구" in item.title for item in issues)


def test_too_many_tags_is_warned():
    issues = review(_draft(tags=[f"태그{n}" for n in range(15)]))
    assert any("태그가 15개" in item.title for item in issues)


# ---------------------------------------------------------------- 수요
def test_fixture_client_needs_no_key():
    client = make_client(fixture_dir=FIXTURES)
    assert isinstance(client, FixtureClient)
    assert client.blog_count("전세 계약 주의사항") > 0


def test_missing_key_tells_you_where_to_get_one():
    with pytest.raises(DemandError, match="developers.naver.com"):
        make_client("", "")


def test_collect_sorts_least_crowded_first():
    rows = collect(["전세 계약 주의사항", "인천 신축 아파트 하자"],
                   make_client(fixture_dir=FIXTURES))
    assert rows[0].total_posts < rows[-1].total_posts


def test_very_quiet_keywords_are_flagged_as_suspicious():
    """경쟁이 없는 게 아니라 찾는 사람이 없는 것일 수 있다."""
    quiet = Keyword(word="아주 좁은 말", total_posts=900)
    assert quiet.too_quiet
    assert not quiet.crowded
    assert competition_label(900) == "아주 한산함"


def test_trend_direction_reads_the_shape():
    assert Keyword(word="가", trend=[10, 12, 14, 30, 34, 40]).trend_direction == "오르는 중"
    assert Keyword(word="가", trend=[40, 38, 36, 12, 10, 9]).trend_direction == "내려가는 중"
    assert Keyword(word="가", trend=[20, 21, 20, 21, 20, 21]).trend_direction == "비슷함"
    assert Keyword(word="가", trend=[1, 2]).trend_direction == "알 수 없음"


def test_quota_message_says_to_wait_not_retry():
    assert "내일 도세요" in NaverClient._explain(429)
    assert f"{DAILY_CALL_LIMIT:,}" in NaverClient._explain(429)


def test_403_points_at_the_app_settings():
    assert "데이터랩" in NaverClient._explain(403)


# ---------------------------------------------------------------- 초안
def test_prompt_forbids_copying_and_overclaiming():
    assert "남의 글을 옮기지 않습니다" in DRAFT_SYSTEM
    assert "보장하는 말을 쓰지 않습니다" in DRAFT_SYSTEM
    assert PLACEHOLDER in DRAFT_SYSTEM


def test_prompt_carries_the_request_details():
    prompt = build_prompt(Request(topic="전세 계약", keyword="전세 주의사항",
                                  must_include=["등기부등본"]))
    assert "전세 계약" in prompt and "등기부등본" in prompt


def test_parse_draft_reads_the_three_blocks():
    raw = "제목: 좋은 제목\n---\n## 소제목\n본문입니다\n---\n태그: 가, 나, 다"
    draft = parse_draft(raw, Request(topic="주제"))
    assert draft.title == "좋은 제목"
    assert draft.headings == ["소제목"]
    assert draft.tags == ["가", "나", "다"]


def test_parse_draft_survives_a_malformed_answer():
    draft = parse_draft("형식이 다 틀린 답", Request(topic="원래 주제"))
    assert draft.title == "원래 주제"
    assert draft.body


# ------------------------------------------------------------------ CLI
def test_cli_dry_run_refuses_to_call_it_ready(tmp_path, capsys):
    cli = load_product_cli("naver-blog")
    code = cli.main(["draft", "--dry-run", "--out", str(tmp_path)])
    assert code == 2, "빈칸이 남은 초안은 아직 올리면 안 된다"
    out = capsys.readouterr().out
    assert "아직 올리시면 안 됩니다" in out
    assert len(list(tmp_path.glob("draft_*.md"))) == 1


def test_cli_demand_runs_without_a_key(capsys):
    cli = load_product_cli("naver-blog")
    assert cli.main(["demand", "--fixture"]) == 0
    out = capsys.readouterr().out
    assert "샘플 자료입니다" in out
    assert "붐빔" in out


def test_cli_policy_explains_what_is_not_possible(capsys):
    cli = load_product_cli("naver-blog")
    assert cli.main(["policy"]) == 0
    out = capsys.readouterr().out
    assert "글쓰기 공개 API" in out
    assert "맨 위" in out


def test_cli_disclosure_prints_the_phrase_and_the_rules(capsys):
    cli = load_product_cli("naver-blog")
    assert cli.main(["disclosure", "--kind", "gift", "--name", "OO전자"]) == 0
    out = capsys.readouterr().out
    assert "무상으로 제공받아" in out
    assert "OO전자" in out


# --------------------------------------------------------------- 등록
def test_registered_as_program_3():
    """본체가 maim(Cloud Run)으로 옮겨 갔다. 집 컴퓨터에서 돌릴 것이 없다."""
    program = Registry().require("naver-blog")
    assert program.number == 3
    assert program.status == "ready"
    assert program.requirements.home_pc == "no"
    assert program.requirements.internet == "needed"


def test_manifest_warns_about_the_account_risk():
    """**자동 발행이 계정을 잡아먹은 적이 있다.** 그 기억이 매니페스트에 남아야 한다.

    예전 판은 «네이버가 API 를 안 열어서 못 한다» 는 이유를 적었다. 지금은
    한 번 데인 뒤라 이유가 더 무겁다 — 넣었다가 계정 보호조치(비밀번호 강제
    재설정)가 걸렸다. 몇 달 뒤 «편할 텐데» 하실 때 이 줄이 브레이크가 된다.
    """
    cautions = " ".join(Registry().require("naver-blog").requirements.cautions)
    assert "자동 발행을 하지 않습니다" in cautions
    assert "계정 보호조치" in cautions
    assert "되살리자는 요청이 와도 하지 마십시오" in cautions
    assert "비밀번호를 이 프로그램에 넣지 않습니다" in cautions


def test_it_needs_no_paid_api():
    """돈 드는 계정이 없어야 파시기 쉽다.

    `claude -p` 는 **구독 한도 안에서** 돌고, 이미지 소스는 셋 다 무료다.
    하나라도 종량 과금이 끼면 «편당 얼마» 를 계산해야 해서 상품이 달라진다.
    """
    need = Registry().require("naver-blog").requirements
    assert need.accounts, "무엇이 필요한지 적혀 있어야 한다"
    for account in need.accounts:
        assert "무료" in account.cost or "구독" in account.cost, \
            f"{account.name} 이 종량 과금입니다: {account.cost}"
        assert account.lead_time == "즉시", f"{account.name} 이 기다려야 합니다"

    # 이미지 소스가 하나 죽어도 돌아야 한다.
    이미지 = next(a for a in need.accounts if "이미지" in a.name)
    assert not 이미지.blocking, "이미지 키가 없어도 글은 나와야 한다"


def test_all_sponsor_kinds_have_a_phrase():
    for kind in SPONSOR_KINDS:
        if kind == "none":
            continue
        assert kind in DISCLOSURE


# ── 접속 안내 메일(판매용) — 키마다 전용 서버 · 설치 시작 링크 · 체험 서버 절차 없음 (2026-10-03) ──

def _판매키(primary: str = "ABCD-EFGH-IJKL"):
    from core.keyauth import IssuedSet
    return IssuedSet(holder_name="홍길동", holder_email="hong@example.com", primary=primary,
                     secondary={"PC": "P1", "노트북": "N1", "모바일": "M1"},
                     program_id="naver-blog", service_url="", role="admin")


def test_dedicated_server_name_is_stable_and_differs_per_key():
    from core.keymail import 전용서버이름
    가 = 전용서버이름("maim", "ABCD-EFGH-IJKL")
    assert 가 == 전용서버이름("maim", "ABCD-EFGH-IJKL")          # 같은 키면 언제나 같은 이름
    assert 가 != 전용서버이름("maim", "ZZZZ-YYYY-XXXX")           # 키마다 다른 서버
    assert re.fullmatch(r"maim-[a-z2-7]{6}", 가)                  # Cloud Run 이름 규칙
    assert "abcd" not in 가                                       # 키 글자를 그대로 드러내지 않음


def test_install_guide_is_filled_for_this_key_and_has_no_trial_server():
    from core.keymail import install_html, 설치개인화
    program = Registry().require("naver-blog")
    assert program.live.server_base == "maim"
    원문 = (Path(program.resolve(program.manuals.install))).read_text(encoding="utf-8")
    assert "체험" not in 원문                                      # 체험 서버 절차는 모두 뺐다
    assert "📖 사용법" in 원문 and "처음 세팅 체크리스트" in 원문     # 새 사용법 흐름을 안내
    채움 = 설치개인화(원문, server="maim-k3f9qa", keyserver_url="https://script.google.com/macros/s/X/exec")
    assert "gcloud run deploy maim-k3f9qa \\" in 채움
    assert "gcloud run services update maim-k3f9qa " in 채움
    assert "maim-k3f9qa-data-YOUR_PROJECT_ID" in 채움 and "gs://maim-data-" not in 채움
    assert "jobs create http maim-k3f9qa-daily" in 채움
    assert "KEYSERVER_URL=https://script.google.com/macros/s/X/exec" in 채움
    assert "KEYSERVER_URL=YOUR_KEYSERVER_URL" not in 채움
    assert "git clone https://github.com/parkchihong7-gif/maim.git && cd maim" in 채움   # 폴더 이름은 그대로
    assert "maim-k3f9qa" in install_html(program, server="maim-k3f9qa")


def test_sale_mail_has_setup_link_and_dedicated_server():
    from core.keymail import CLOUD_SHELL_URL, mail_html, 전용서버이름
    키 = _판매키()
    키.server_name = 전용서버이름("maim", 키.primary)
    본문 = 키.mail_body("블로그 포스팅")
    assert CLOUD_SHELL_URL in 본문 and 키.server_name in 본문
    꾸민 = mail_html(program_name="블로그 포스팅", issued=키, note=본문, install_separate=True)
    assert f'href="{CLOUD_SHELL_URL}"' in 꾸민 and "설치 시작하기" in 꾸민
    assert "사장님 전용 서버" in 꾸민 and 키.server_name in 꾸민


def test_sale_mail_with_known_server_opens_it():
    from core.keymail import mail_html
    키 = _판매키()
    키.service_url = "https://maim-k3f9qa-uc.a.run.app"
    꾸민 = mail_html(program_name="블로그 포스팅", issued=키, note=키.mail_body("블로그 포스팅"))
    assert 'href="https://maim-k3f9qa-uc.a.run.app"' in 꾸민 and "프로그램 열기" in 꾸민
    assert "설치 시작하기" not in 꾸민


# ── 메일 세 통 · 설치 도우미 페이지 (2026-10-03) ──

def test_setup_helper_page_is_public_and_filled(monkeypatch):
    from fastapi.testclient import TestClient
    from dashboard.app import app
    monkeypatch.setenv("KEYSERVER_URL", "https://script.google.com/macros/s/TESTKS/exec")
    monkeypatch.setenv("KEYSERVER_PASSWORD", "pw")
    c = TestClient(app)
    r = c.get("/c/naver-blog/setup/maim-aero53", follow_redirects=False)
    assert r.status_code == 200                                   # 대시보드 접속 코드 없이 열린다
    assert "maim-aero53" in r.text and "📋 명령 복사" in r.text
    assert "gcloud run deploy $S" in r.text and "S=maim-aero53" in r.text
    assert "KEYSERVER_URL=https://script.google.com/macros/s/TESTKS/exec" in r.text
    assert "console.cloud.google.com/?cloudshell=true" in r.text
    assert "console.cloud.google.com/freetrial" in r.text and 'id="billing-ok"' in r.text      # 2단계 결제 계정
    assert r.text.index('id="s2"') < r.text.index('id="s4"') and 'id="copy-btn" type="button" disabled' in r.text
    # 실제 설치에서 막힌 곳(2027-01-02): 2단계 인증 · 승인 창이 다시 뜸 · Gemini 키는 무료 등급 프로젝트에서
    assert "2단계 인증" in r.text and "enable-mfa" in r.text and "시크릿 창" in r.text
    assert "mfa-requirement" in r.text and "다시</b> 뜹니다" in r.text
    assert "402" in r.text and "prepayment credits are depleted" in r.text and "결제가 연결되지 않은" in r.text
    assert c.get("/c/naver-blog/setup/maim-AAAA", follow_redirects=False).status_code == 404
    assert c.get("/c/naver-blog/setup/other-aero53", follow_redirects=False).status_code == 404


def test_setup_script_is_valid_bash_and_safe_to_rerun(tmp_path):
    import subprocess
    from core.keymail import 서버만들기명령
    program = Registry().require("naver-blog")
    s = 서버만들기명령(program, server="maim-aero53", keyserver_url="https://x.example/exec")
    assert s.startswith("(") and s.rstrip().endswith(")")         # 하위 셸 — 실패해도 검은 창이 안 닫힌다
    assert "{{" not in s and "S=maim-aero53" in s and "KEYSERVER_PROGRAM=naver-blog" in s
    assert "|| retry gcloud storage buckets create" in s and "services describe $S" in s   # 두 번 붙여넣어도 안전
    assert "latestReadyRevisionName" in s                          # 세우다 실패해 이름만 남은 서버는 다시 세운다
    assert s.count("retry gcloud") == 4 and "sleep 90" in s        # 구글이 아직 모를 때 기다렸다 다시
    assert "기능을 켜지 못해 멈췄습니다" in s and s.count("new_project_help") == 3
    for line in s.splitlines():                                    # 관리 비밀번호가 든 작업 내용을 화면에 찍지 않는다
        if line.lstrip().startswith(("gcloud scheduler jobs update", "retry gcloud scheduler jobs create")):
            assert line.rstrip().endswith(">/dev/null")
    assert "jobs update http" in s and "--update-headers" in s     # 다시 세우면 주소·암호를 맞춘다
    assert '"writable":true' in s and s.index("api/health") < s.index("🎉 완료")   # 서버가 답한 뒤에만 «완료»
    assert "--quiet" in s and "--concurrency=80" in s and "--max-instances=1" in s
    f = tmp_path / "s.sh"; f.write_text(s, encoding="utf-8")
    assert subprocess.run(["bash", "-n", str(f)]).returncode == 0


def test_first_mail_focuses_on_server_and_points_to_helper():
    from core.keymail import manual_mail_html, setup_mail_html, setup_subject, manual_subject, install_subject
    키 = _판매키()
    키.server_name = "maim-aero53"
    키.helper_url = "https://dash.example/c/naver-blog/setup/maim-aero53"
    본문 = 키.mail_body("블로그 포스팅")
    assert 키.helper_url in 본문 and "복사 한 번" in 본문
    첫 = setup_mail_html(program_name="블로그 포스팅", issued=키, note=본문, helper_url=키.helper_url, script="(echo 시험)")
    assert f'href="{키.helper_url}"' in 첫 and "설치 도우미 열기" in 첫
    assert "여섯 걸음" in 첫 and "(echo 시험)" in 첫                    # 도우미가 안 열릴 때 명령
    assert "결제 계정" in 첫 and 첫.index("결제 계정") < 첫.index("명령 붙여넣기")   # 결제 계정이 명령보다 먼저
    assert "관리자 매뉴얼" in 첫 and "<h2" not in 첫                     # 매뉴얼 본문은 안 들어가고 «따로 보냈다» 만
    assert "(1/3)" in setup_subject("x") and "(2/3)" in manual_subject("x") and "(3/3)" in install_subject("x")
    둘 = manual_mail_html(program_name="블로그 포스팅", holder_name="홍길동", manual="<p>매뉴얼</p>")
    assert "<p>매뉴얼</p>" in 둘 and "2번째" in 둘
