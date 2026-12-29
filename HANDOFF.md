# 이어받기 메모 (HANDOFF)

> 새 세션은 이 파일을 먼저 읽는다. 끝낼 때 «지금 상태» 와 «다음 할 일» 을 고쳐 둔다.
> **공개 저장소** — 키·토큰·시트 ID·Apps Script 주소·서버 주소 같은 값은 여기에도 적지 않는다.

마지막 갱신: 2026-10-02 (세션 종료 시)

## 지금 상태

| 저장소 | 브랜치 | 내용 |
|---|---|---|
| `parkchihong7-gif/cash-flow` (공개) | `claude/new-session-9lqy1t` | 통합 관리자 대시보드, 상품 안내서, `tools/` |
| maim (네이버 블로그 초안 생성기) | `claude/great-brown-j376u0` | Node 20/TS · Fastify · SQLite · Cloud Run |

### 네이버 블로그 초안 생성기 — 마지막 작업
- 포스팅 5분 안: **조사(도구, 120초/75초 한도) → 글쓰기(도구 없음, 300초)**, 블로그 참고 주소 메모는 자리에 하나,
  카테고리 주소 메모는 카테고리마다(7일·주소 변경 시 다시 읽음). `src/pipeline/조사.ts`, `자료메모.ts`, `generatePost.ts`
- 블로그 관리 표: 주제(가장 긴 이름에 맞춰 자동) / 주제 키워드 / 활성(눌러 켜고 끔) / 포스팅 생성 / 상태(220px).
  하루 포스팅 수는 삭제(켜진 카테고리마다 하루 한 편).
- **사용자 확인 대기:** 배포 후 [지금 생성]의 `⏱` 줄(조사·글·사진 시간). 글쓰기가 3분 넘으면
  [관리자 설정] 1단계 모델을 `sonnet` 으로 바꿀지 사용자가 정한다.

배포(사용자가 Cloud Shell 에서):
```
cd ~/maim && git pull && gcloud run deploy maim --source . --region=us-central1 --allow-unauthenticated --concurrency=80
```

### 통합 대시보드(cash-flow) — 마지막 작업 (2026-10-02)
- **프로그램 순번**: 대시보드 순서 = `program.yaml` 의 `number` (1 공인중개사 · 2 시니어 영상 · 3 네이버 블로그 · 4 해외 연사 ·
  5 퍼널 · 6 후킹 · 7 전자책 · 8 강의 슬라이드 · 9 크몽 · 10 n8n · 11 공구 정산 · 12 수익 시뮬 · 13 노션 · 14 제휴 · 15 대행 키트 · 16 니치).
  `products/README.md` 와 문서·주석·시험 설명의 옛 번호(옛 1~12 → 5~16, 옛 13~16 → 1~4)를 모두 고쳤다.
  각 프로그램 **안의** 번호(수익 시뮬 모델 번호, 크몽 칸 번호 등)는 그대로다.
- **접속 코드**: 코드·문서에서 기본 접속 코드를 없앴다. `DASHBOARD_ACCESS_CODE` 가 없으면 로그인 자체를 막고 안내한다
  (`core/auth.py` `code_is_set`). 스냅샷은 그 자리에서만 임시 코드로 찍는다. GitHub Pages 잠금은 저장소 비밀
  `SNAPSHOT_KEY`(사용자가 등록함) — 없으면 빌드가 멈춘다. 시험은 `tests/conftest.py` 의 시험 전용 코드로 돈다.
- **점검(check.py)**: 3번은 자체 설치형이라 체험 서버(`live.demo`) 주소를 본다. 2·4번 종료 코드 2 는 «주의»(실패 아님).

### 접속키 발급·메일 «키 서버: 관리자 비밀번호가 필요합니다» (2026-12-29 해결)
- 원인: 대시보드 비밀값 `keyserver-password`(Cloud Run 대시보드 «cash-flow», us-central1)와 키 서버(앱스 스크립트)
  스크립트 속성 `ADMIN_PASSWORD` 가 달랐다. 키 서버 후보(`SIGNING_SECRET` 이 있는 앱스 스크립트 프로젝트)가 둘이라,
  둘 다 같은 새 비밀번호로 바꾸고 `bash deploy/키서버점검.sh --고치기` 로 대시보드에 넣어 해결 — 사장님이 메일 발송까지 확인.
- 다음에 또 나면: Cloud Shell `cd ~/cash-flow && bash deploy/키서버점검.sh` (확인) → `--고치기`.
  키 서버 프로젝트는 스크립트 속성에 `SIGNING_SECRET` 이 있는 것(배포 관리 주소 대조보다 빠름). `ADMIN_TOKEN` 칸은 우리 코드가 안 읽는다.
- Cloud Shell `~/cash-flow` 는 `claude/optimistic-edison-bxqjvv`(가장 최신, 17번 포함)에 있다 — `new-session-9lqy1t` 에서 배포하지 말 것.

## 검토 문서(아티팩트)
- 블로그 카테고리 개편안: https://claude.ai/artifact/3bAgSSyMai7nA6F9heHPvD (v7, 사진 분리 후 페이지 32KB)
- 원본은 그 아티팩트의 `src/page.txt`, `src/rounds/*.txt`. 새 회차를 더하려면
  Artifact read(`path`)로 받아 `page.html`·`rounds/*.html` 로 되돌리고, 사진은 `img/` 에 있는 것을 그대로 둔 채
  새 사진만 `tools/review_page.py img` → `build` → 같은 url 로 publish (새 사진·새 조각만 `files` 에).
- AI 루틴 대시보드 기획안(2026-12-11, 승인됨 · 만드는 중): https://claude.ai/artifact/WNkHAe1tev8t3sCzQuyLQg
  Aside 루틴(무료 3개·PC 켜져 있어야 함)을 보완하는 서버형 루틴 대시보드. 8단계·약 26시간.
  확정(2회차): **17번 프로그램**, Cloud Run, AI 계정은 [+ 추가]로 제한 없이 + AI 별 «업무 지시서»
  (예: 조사=Gemini, 이미지=나노바나나, 동영상=Grok). «Dust» 는 **Claude Duet** 이었다 — Claude 연결 문(MCP) 하나로
  대화창·Duet 이 함께 붙는다. 블로그 발행: 대시보드는 «발행 대기» 목록까지, 올리는 손은 사장님의 Aside·확장 프로그램
  (대시보드에 로그인 화면을 누르는 기능은 넣지 않는다). Duet 은 선택 — 말로 시키는 창구로만, 실행·예약은 서버가.
  **1·2·3단계 완료(2026-12-11)**: `products/routine-hub/` — 화면 틀, AI 등록·업무 지시서·담당표, 연결 확인,
  명령 한 줄 실행(Claude·Gemini·OpenAI 규격, 막히면 다음 AI), 승인함→발행 대기, 루틴 예약 실행(`cli.py tick --loop`,
  한국 시각, 같은 때 한 번만, 밀린 것은 몰아 돌리지 않음). 시험은 가짜 AI 서버로 62개 통과.
  **4단계 완료(2026-12-11)**: 승인함·발행 대기에 본문 펼침(5건까지), «고쳐서 다시»(`runner.redo` — 새 초안이
  나온 뒤에야 앞엣것을 닫음, 승인으로 치지 않음), 쓴 돈 = 토큰 × 사장님이 적은 단가(`won_in/won_out/won_image`,
  값을 짐작해 넣지 않음), 월 예산·AI 별 월 한도에 닿으면 유료 AI 만 건너뜀(`store.blocked_by_money`). 시험 74개.
  동작 뒤에는 늘 첫 탭으로 돌아가므로(공용 `dashboard/webapp.py` app_do) «골라서 보기» 대신 펼쳐 보이는 쪽을 택함.
  **실제 키로는 아직 못 불러 봄**(이 작업 환경에 키 없음). 동영상은 서버에서 아직 안 만듦.
  **5단계 완료(2026-12-11)**: 웹 명령 — `routine_hub/web.py`(공개 페이지만, https 만, robots.txt 준수, 같은 사이트
  1초 간격, 사설·로컬 주소와 그리로 가는 리다이렉트 차단, 429·503 재시도 없음), `runner.web_command`
  (읽고 요약·비교 표·표로 뽑기·변화 확인·검색), 명령·루틴 지시에 주소를 적으면 먼저 읽어 넘김, 루틴 단계 «변화 확인»
  (안 바뀌면 AI 안 부르고 조용히 끝). 답의 마크다운 표는 화면에서 진짜 표로. 시험 102개. 실제 pypi.org 한 곳 읽기 확인.
  **검색은 Gemini 규격에 `tools: [{google_search: {}}]` 를 붙이는데 실제 키로 확인 못 함** — 키가 생기면 맨 먼저 볼 것.
  **6단계 완료(2026-12-11)**: Claude 연결 문 `routine_hub/door.py` — MCP 도구 11개(보기 6·시키기 5), 표준 라이브러리로
  JSON-RPC 직접 구현. `python cli.py mcp`(stdio) / `mcp --http`(주소 `/mcp/<열쇠>` 또는 Bearer, `ROUTINE_HUB_MCP_TOKEN`
  24자 이상, 틀리면 404). **승인·지우기·예산·AI 등록은 문에 일부러 없다**(시험이 지킴). 공식 `mcp` 파이썬 클라이언트로
  stdio 접속·루틴 만들기 확인. **claude.ai 맞춤 커넥터·Duet 에서 붙는지는 미확인** — 클라우드에 올린 뒤 사장님 계정으로.
  Cloud Run 은 포트 하나라 웹 문을 대시보드에 얹어야 함 → 공용(`dashboard/`) 수정이라 8단계에서 먼저 묻기. 시험 119개.
  사장님 이해(2026-12-11): «Claude 가 주인, Aside 가 손». 대시보드가 Aside 를 직접 깨우지는 못하고 Aside 루틴 1개가
  PC 할 일·발행 대기를 가져가는 방식임을 말씀드림(7단계).
  **7단계 완료(2026-12-11)**: PC 문 `routine_hub/hook.py`(`/hook/<열쇠>/queue` 쪽지·`queue.json`·`published`·`pc_done`·
  `pc_failed`·`command`·`run`; 승인한 글만, «하루 발행 편수» 기본 3편까지만 내줌; 승인·지우기·설정 없음), PC 할 일 대기열
  (`pc_jobs`, 결과가 글·그림이면 승인함으로), 텔레그램 `routine_hub/notify.py`(공식 Bot API, getUpdates 물어보기,
  정해 둔 대화방만, 승인 없음), `python cli.py serve`(문 둘, 열쇠 서로 달라야 함). 시험 133개. 로컬 서버를 브라우저로 열어
  [올렸습니다]·[결과 보내기] 까지 확인. **미확인: 실제 Aside 가 쪽지를 읽고 단추를 누르는지, 실제 텔레그램**(이 환경에서
  api.telegram.org 가 안 열림). 휴대폰 폭에서 명령·실행 기록·AI 표가 가로로 넘침(8단계).
  **8단계 완료(2026-12-11, 공용 수정 허락 받음)**: `routine_hub/mount.py`(대시보드 위에 `/mcp`·`/hook`, 열쇠로 지킴),
  `routine_hub/keep.py`(hub.db 를 버킷 `<칸>/routine-hub/hub.db` 에 보관 — `core/gcsstate` 는 안 고침), `POST /hook/<열쇠>/tick`,
  `dashboard/app.py` 의 `PRODUCT_DOORS`(17번만), `console_base.html` 의 `app-<id>` 표시와 style.css 끝의 17번 전용 휴대폰 표 규칙,
  `deploy/루틴허브.sh`(열쇠·예약기·AI 키). 시험 141개, 휴대폰 390px 넘침 전 탭 0. 전체 시험 실패 81건은 모두 다른 번호의
  `data/` 파일 없음(기존). **실제 배포·실제 AI 키·Aside·텔레그램·claude.ai 커넥터·Cloud Scheduler 는 미확인** — 사장님이
  올린 뒤 `docs/admin.md` «처음 올린 뒤 확인할 것» 표대로 본다. (아래는 8단계 전의 메모)
  **개편 완료(2026-12-12, 사장님 승인, 17번 폴더 안에서만)**: 화면을 통째로 새로 지음 — 사장님 `/routine/…`,
  운영자·고객 `/c/routine-hub/app/…`(`routine_hub/site.py`·`views.py`·`assets.py`). 옛 공용 콘솔(`webui.py`)은 장부를 싣지 않는
  문간(새 화면으로 보냄). **작업 공간 분리**: 장부가 접속키 주인마다 따로(`data/hub.db`, `data/ws/k<1차키 번호>.db`, `space.py`),
  고객은 키를 준 사람의 AI 를 월 한도 안에서 빌려 씀. **돈(원·단가·예산) 삭제 → 횟수 한도**(프리셋 3개). **AI 키 금고**
  (`vault.py`, 주 열쇠 `ROUTINE_HUB_SECRET_KEY`, 클라우드는 `bash products/routine-hub/cloud.sh`). 메뉴 7개·휴대폰 하단 탭.
  `stages.py`·제작 현황 탭 삭제. 시험 158개(고객 2명 분리·한도·키 비노출·권한). **공용 파일은 권한 분류기가 막아 못 고침** —
  접속키 화면(`_std_keys.html`)의 «판매용 키: 프로그램 전부를 쓰십니다» 문구는 그대로(사장님 허락 필요),
  `deploy/루틴허브.sh 키 …`(환경변수 방식)는 남아 있으나 이제 화면에서 키를 넣는 것이 기본. **미확인**: 실제 키 호출,
  공급사 남은 한도 머리값, [공식 사용량 보기] 주소들, 모델 자동 선택, 실제 배포에서의 금고·작업 공간 버킷 보관. (아래는 그 전 메모)
  **연결 오류 고침(2026-12-26, 사장님이 실서버에서 눌러 보고 지시)**: 담당은 `store.candidates()` — 진짜 AI 가 있으면 예시 제외,
  키 있는 AI 먼저. 새 AI 는 고른 일의 담당을 넘겨받음(`site.take_duty`). 카드에 [키 넣기]/[키 다시 넣기](`provider_key`),
  상태 «키 없음·키 오류(400)·내 PC 에서 대신 함», 저장 성공(초록)+연결 확인 실패(노랑) 두 줄, 마법사 끝 «예시 지우고 시작».
  키 영속성은 이미 되는 구조(장부 속 암호 → 버킷, `keep.py`)임을 시험으로 확인, 설정→고급에 «장부·키 보관» 상태 줄 추가.
  시험 169개. 접속키 화면 문구는 사장님 허락 받아 17번에서만 고침(`_std_keys.html`).
  **연결 구조 변경(2026-12-26, 사장님 요청 «Aside 의 프로바이더 연결처럼»)**: 연결 화면 맨 위가 회사 목록(`views.provider_list`),
  줄마다 [연결] → 작은 창(`<dialog>`) 하나에 붙여 넣기 한 번. `runner.connect()` 가 보관→모델 목록→모델 고르기
  (`catalog.pick_models`: 계열 낱말의 가장 최신, 일마다 `task_models`)→시험 질문 1회. 담당은 기본 자동(`store.ranked`,
  `TASK_BEST`, 설정 `duty_auto`; 고급 담당표를 저장하면 수동). 구독은 `connect_pc` + PC 가 다녀간 때(`pc_seen`)로 상태.
  3단계 마법사·`provider_add`·`provider_key`·`take_duty` 는 지움. 2번 단가표는 조사하지 않기로 함(사장님).
  **하지 않은 것**: Gemini 를 서비스 계정(Vertex)으로 키 없이 — API 사용 설정·권한 부여가 필요하고 여기서 확인할 수 없어 보류.
  **미확인**: 진짜 연결 코드로의 호출, 회사별 실제 모델 목록에서의 고르기, Perplexity 의 모델 목록 주소, 만드는 화면 주소 5곳.
  **PC 전용으로 바꿈(2026-12-26, 사장님 «API 비용을 쓸 수 없다, 구독만»)**: 기본은 서버가 AI 회사를 부르지 않는다
  (`Store.server_ai()` — 서버 설정 `ROUTINE_HUB_SERVER_AI=1` 일 때만 옛 길, 화면 스위치 없음, 옛 시험은 이 값을 켜고 돈다).
  일은 모두 `pc_jobs` 쪽지 → 내 PC 의 Aside 가 `/hook/<열쇠>/queue` 에서 가져가 구독으로 처리 → `pc_done`.
  루틴은 단계마다 쪽지(`pc_jobs.run_id/step/so_far`), 결과가 오면 `runner._resume` → `_advance` 로 이어 돈다.
  작업 공간마다 PC 문이 따로(`mount.door_for` — 서버 PC 문 열쇠에서 만들어 냄, 장부에 안 적음), 고객은 홈의 «내 PC 연결».
  연결 화면은 `views.pc_connect`, 명령의 «기다리는 일» 은 `views.waiting_card`(20초마다 새로 고침). 시험 185개.
  **개편 3 — Aside 를 서브 루틴 관리자로(2026-12-26, v3.1)**: Aside 전용 JSON 문 `routine_hub/aside.py`
  (`/hook/<열쇠>/api/…`, 설명서는 `api/manifest` 가 스스로 내줌 — `ENDPOINTS` 표가 기준). 일은 15분 임대(`store.claim_jobs`),
  종류 `command`(화면 원문, 급함)/`routine_run`/`task`, 보고 `progress·done·failed·needs_input`. 되묻기는 `pc_jobs.status='asking'`
  → 화면 `views.ask_cards` → `store.answer_job`(문맥 붙은 새 일). 루틴 CRUD 는 `owner`(사장님/Aside)·`rules_ref/text`·휴지통(`deleted`, 7일),
  바꾼 것은 `changes` 표 → 기록 화면 [되돌리기]. «부족한 점» 은 `gaps` 표 → 설정 고급. 명령 화면 상태는 `/part/live` 조각을 5초마다 받음.
  열쇠 새로 만들기는 `door_gen`(`mount.new_door`), 분당 60 한도는 `mount.too_fast`(메모리). 예약 때 앞 일이 기다리면 «놓침» 이 아니라 그 하나만 둠.
  **다음 세션**: Aside 가 `api/gaps` 에 올린 것을 설정 → 고급에서 보고 이 저장소를 고친다. 그림은 https 주소로만 받는다(파일 올리기 없음).
  **대기 유지(같은 날 추가)**: 문 지기는 5분마다 시작 + 최대 4분 30초 `api/wait`(25초씩) 로 붙어 있음. `mount.aside_wait` 는 실(thread)을
  잡지 않는 비동기 대기(0.5초마다 확인, 동시 40까지), `claim=1` 이면 그 자리에서 임대. 일꾼별 마지막 확인은 `workers` 표
  (`store.saw_worker`), 가져간 데 걸린 시간은 `pc_jobs.made_at/took_at`. 붙어 있는 동안 Cloud Run 이 잠들지 않는다(비용 주의).
  **PC 다리로 확정(2026-12-26, v3.2)**: PC 의 AI 없는 «다리»(`routine-hub-bridge.ps1` — **Aside 쪽에서 만든다, 이 저장소에는 없다**)가
  `api/wait?claim=1` 로 붙어 있다가 `aside exec` / `aside session resume` 으로 시킨다. 서버는 manifest 의 `bridge`(프로토콜·권장 판)와
  `bridge_prompt_template`(지시 틀, 판 올림)만 준다. 명령은 대화(`pc_jobs.thread_id`) 단위, 앞 차례의 `aside_session` 을 job 의
  `aside_session_id` 로 넘긴다. 다리 연결 = `workers.seen` 45초 안(`store.bridges`). 경고는 «일이 있는데 다리가 없을 때» 뿐(`runner.pc_state`).
  wait 가 도는 동안 분마다 `runner.tick` 이 돌아 예약 루틴이 바로 나간다. 사용량은 `POST api/usage`(`aside.usage_view` — summary 우선,
  없으면 원문 키 이름으로 추측). 다리 설정 `bridge_max/timeout/quiet`. **선택 기능(기본 꺼짐, `aside_wake`)**: Aside 쪽 깨우기 일정
  (`api/sync`·`routines/<id>/link`·`jobs?claim=1&routine=`·`runner.wake/next_wake`), 호출 알림 웹훅(`call_hook`, 자리만).
  **확인 못 한 것**: 실제 `aside usage --json` 의 모양, 실제 다리 스크립트와의 맞물림, Cloud Run 에서 긴 대기.
  **Aside 루틴 대행(2026-12-26)**: 루틴에 `worker`(실행 PC, 일에는 `pc_jobs.target` — 이름 비교는 띄어쓰기·대소문자 무시),
  `timeout_min`(5~180, 0=다리 설정값), `mode`("pc" = PC 실행형: 승인함·AI 꼬리말·주소 미리 읽기 없음, 틀은 `variants.pc_run`),
  일정 `interval`(«09:00~22:30 매 30분»). 끊긴 대기 연결에는 맡기지 않음(`request.is_disconnected`, 맡긴 직후 끊기면 `store.unclaim`),
  `wait?fresh=1` 은 그 다리의 임대를 대기열로(`release_lost`). 기록의 시간은 다리가 받은 때부터(`store.job_seconds`),
  답의 `<citation>` 꼬리표는 서버가 지움. 다리가 붙어 있으면 깨우기 연결 배지 숨김.
  실서버에서 다리 v0.3 동작 확인됨(집 PC Aside 보고) — 다리는 아직 `fresh=1`·`variants` 를 모른다.
  시험 218개(가짜 다리 `Worker`).
  다음은 8단계(Cloud Run·휴대폰 화면·사용법). **먼저 물을 것**: Cloud Run 은 포트 하나라 문 둘(`/mcp`, `/hook`)과
  깨우기를 대시보드에 얹어야 함 → 공용 `dashboard/`·`deploy/` 수정. 클라우드에서 깨우기를 부를 HTTP 문은 8단계(공용 수정 필요 — 먼저 묻기). 단계표는 `routine_hub/stages.py` 와 그 문서. 원본은 `src/page.txt`, `src/rounds/*.txt`.
- 규칙: CLAUDE.md 10장.

## 로컬 화면 시험 (진짜 AI 없이)
```
cd <maim> && npm run build
DATA_DIR=<scratchpad>/data PORT=8793 DASHBOARD_TOKEN=owner-test-token-local \
  CLAUDE_BIN=$PWD/tools/fake-claude.mjs FAKE_SLEEP=3000 node dist/index.js &
python tools/ui_shot.py spec.json <출력폴더>     # cash-flow 의 공용 도구
fuser -k 8793/tcp                                 # 끄기 (pkill -f 는 셸까지 죽인다)
```
- init 스크립트: `localStorage.setItem('maim-dashboard-token','owner-test-token-local'); sessionStorage.setItem('maim-setup-warned','1')`
- 시험: maim `for f in tests/*.ts; do npx tsx $f; done` (10개) · cash-flow `python -m pytest -q`

## 꼭 지킬 것 (이전 세션에서 정해진 것)
- 공개 저장소에 비밀값 커밋 금지. 시험 코드에도 넣지 않는다.
- maim 의 네이버 자동 발행을 되살리자고 제안하지 않는다.
- 사용자에게 API 키를 채팅에 붙여넣지 말라고 안내한다(서버 비밀 저장소로).
- 사용자 지시: **사장님이 말하지 않은 번호는 먼저 꺼내지 않는다. 번호를 말하면 그 번호만 (CLAUDE.md 11장).**
- 브랜드 위탁 프로그램 작업은 **보류**(사용자가 홀딩).
- 예전에 채팅에 노출된 무료 이미지 사이트 키 3종은 교체 권고 상태(사용자 미처리) — 값은 적지 않는다.
- 커밋 메시지는 한국어, 기능 단위.

## 번호별 작업 (CLAUDE.md 11장 · PROGRAMS.md)
- `python -m tools.programs list | scope N | test N | guard N | doc`
- 2026-12-11: 새로 받은 작업 환경에서는 2·14·16번 등의 시험이 약 80건 실패한다 — `.gitignore` 의 `data/` 때문에
  `products/*/data/` 파일(단가표 등)이 저장소에 없다. 17번과 무관, 고치지 않고 사장님께 보고만 함.
- 2026-10-02 기준 `test N`: 2~16번 모두 통과. 1번만 점검 실패 — `.env` 의 KEYSERVER_URL 이 이 작업 환경에 없어서
  (사장님 PC·서버에선 있음, 고칠 것 아님).
- 점검 종료 코드는 대시보드(core/runner.py)와 같게 읽는다: 0 성공 · 2 주의(결과 나옴, ⚠ 볼 것) · 그 밖 실패.

## 다음 할 일
1. **3번 블로그 작업은 세션을 maim 저장소(`parkchihong7-gif/maim`)로 연다.** 그 저장소의 `CLAUDE.md` 가 블로그 대시보드
   전체 안내서다(사본: `products/naver-blog/BLOG-DASHBOARD.md`). cash-flow 로만 열면 블로그 본체 코드가 안 보인다.
   배포 후 사용자가 보내 주는 `⏱` 시간 보고 → 느린 단계만 손본다.
2. 새 요청은 CLAUDE.md 10장(적은 사용량)·11장(«N번» 은 N번만) 규칙대로.

## 사용자와 일하는 방식
- **설명은 반드시 한글로.** 영어로 정리하면 이해하지 못하신다.
- 짧게: 결론 → 결정할 것 → 할 일(명령) 순서. 수정 전에 «정리 → 허락 → 수정» 을 원하실 때가 많다.
- 대시보드 등 외부 서버(run.app)는 이 작업 환경에서 열리지 않는다 — 화면 확인이 필요하면 사용자에게 부탁한다.
