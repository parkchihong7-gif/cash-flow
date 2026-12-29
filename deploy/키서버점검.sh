#!/usr/bin/env bash
# 통합 대시보드(Cloud Run «cash-flow») ↔ 키 서버(구글 앱스 스크립트)의 관리자 비밀번호가 맞는지 본다.
# 접속키 발급·메일 발송이 «관리자 비밀번호가 필요합니다» 로 막힐 때 Cloud Shell 에서:
#
#   bash deploy/키서버점검.sh            확인만 (아무것도 안 바꾼다)
#   bash deploy/키서버점검.sh --고치기    키 서버의 ADMIN_PASSWORD 를 (화면에 안 보이게) 입력받아,
#                                        맞는지 먼저 시험한 뒤 대시보드 비밀값에 넣고 다시 띄운다
#
# 비밀번호는 화면·명령 기록·저장소에 남기지 않는다(환경변수로만 파이썬에 넘긴다).
set -euo pipefail

SERVICE="${CF_SERVICE:-cash-flow}"
# 대시보드 주소 «cash-flow-….-uc.a.run.app» 의 uc = us-central1. Cloud Shell 에 따로 잡혀 있을 수 있는
# REGION 환경변수는 따라가지 않는다(다른 지역을 보면 «못 찾았습니다» 가 난다).
REGION="${CF_REGION:-us-central1}"
if [ -z "$(gcloud config get-value project 2>/dev/null)" ]; then
  # Cloud Shell 을 새로 열면 프로젝트 설정이 비어 있곤 한다. 대시보드가 있는 프로젝트를 스스로 찾는다.
  echo "gcloud 프로젝트가 비어 있어 대시보드(«$SERVICE»)가 있는 프로젝트를 찾는 중…"
  FOUND=""
  for p in $(gcloud projects list --format='value(projectId)' 2>/dev/null); do
    if gcloud run services describe "$SERVICE" --region="$REGION" --project="$p" --format='value(metadata.name)' >/dev/null 2>&1; then
      FOUND="$p"; break
    fi
  done
  if [ -z "$FOUND" ]; then
    echo "못 찾았습니다. 대시보드가 있는 프로젝트를 직접 정해 주세요:"
    gcloud projects list --format='table(projectId,name)' 2>/dev/null || true
    echo "→ gcloud config set project <위 표의 PROJECT_ID>  후 다시 실행"
    exit 1
  fi
  gcloud config set project "$FOUND" >/dev/null 2>&1
  echo "찾았습니다: $FOUND (이 프로젝트로 정해 두었습니다)"
fi
SECRET_NAME="${KEYSERVER_SECRET:-keyserver-password}"

json="$(gcloud run services describe "$SERVICE" --region="$REGION" --format=json)" || {
  echo "Cloud Run 서비스 «$SERVICE»($REGION)를 못 찾았습니다. gcloud config set project <대시보드 프로젝트> 후 다시."; exit 1; }

# KEYSERVER_URL 값과, KEYSERVER_PASSWORD 가 어디서 오는지(직접 값 / 비밀 저장소)를 읽는다.
read -r KS_URL PW_KIND PW_SECRET PW_VERSION < <(printf '%s' "$json" | python3 -c '
import json, sys
c = json.load(sys.stdin)["spec"]["template"]["spec"]["containers"][0]
env = {e["name"]: e for e in c.get("env", [])}
url = env.get("KEYSERVER_URL", {}).get("value", "") or "-"
pw = env.get("KEYSERVER_PASSWORD")
if not pw: print(url, "none", "-", "-")
elif "value" in pw: print(url, "value", "-", "-")
else:
    ref = pw.get("valueFrom", {}).get("secretKeyRef", {})
    print(url, "secret", ref.get("name", "-"), ref.get("key", "latest"))
')

[ "$PW_KIND" = "secret" ] && [ "$PW_SECRET" != "-" ] && SECRET_NAME="$PW_SECRET"
echo "대시보드: $SERVICE ($REGION)"
if [ "$KS_URL" = "-" ]; then echo "❌ KEYSERVER_URL 이 비어 있습니다 — 키 서버 주소부터 넣어야 합니다."; exit 1; fi
echo "키 서버 주소: 있음 (${KS_URL:0:45}…)"

# 지금 대시보드가 쓰는 비밀번호 (화면에 안 찍는다)
case "$PW_KIND" in
  none)   CUR_PW=""; echo "❌ KEYSERVER_PASSWORD 가 없습니다." ;;
  value)  CUR_PW="$(printf '%s' "$json" | python3 -c 'import json,sys; c=json.load(sys.stdin)["spec"]["template"]["spec"]["containers"][0]; print(next(e["value"] for e in c["env"] if e["name"]=="KEYSERVER_PASSWORD"))')"
          echo "비밀번호: 환경변수에 직접 들어 있음" ;;
  secret) CUR_PW="$(gcloud secrets versions access "$PW_VERSION" --secret="$PW_SECRET" 2>/dev/null || true)"
          echo "비밀번호: 비밀 저장소 «$PW_SECRET» (판 $PW_VERSION)"
          [ -n "$CUR_PW" ] || echo "  ⚠ 비밀 저장소 값을 읽지 못했습니다(권한이 없거나 비어 있음)." ;;
esac

# 키 서버에 adminLogin 을 한 번 물어본다. 대시보드처럼 앞뒤 빈칸을 떼고 보낸다.
try_pw() {
  KS_URL="$KS_URL" KS_PW="$1" python3 - <<'PY'
import json, os, sys, urllib.request
pw = os.environ["KS_PW"].strip()
req = urllib.request.Request(os.environ["KS_URL"], data=json.dumps({"action": "adminLogin", "password": pw}).encode(),
                             headers={"Content-Type": "text/plain;charset=utf-8"})
try:
    body = urllib.request.urlopen(req, timeout=30).read().decode()
except Exception as e:
    print("닿지않음", e); sys.exit(0)
try:
    d = json.loads(body)
except ValueError:
    print("JSON아님"); sys.exit(0)
print("맞음" if d.get("ok") else ("틀림" if d.get("reason") == "bad_password" else "기타 " + str(d.get("message"))))
PY
}

if [ "${1:-}" != "--고치기" ]; then
  RES="$(try_pw "$CUR_PW")"
  case "$RES" in
    맞음) echo "✅ 대시보드 비밀번호와 키 서버 비밀번호가 맞습니다."
          echo "   그래도 막히면: 대시보드를 새로 띄우지 않아 옛 값을 쓰는 중일 수 있습니다 →"
          echo "   gcloud run services update $SERVICE --region $REGION --update-secrets KEYSERVER_PASSWORD=$SECRET_NAME:latest" ;;
    틀림) echo "❌ 원인 확정: 대시보드의 KEYSERVER_PASSWORD 가 키 서버의 ADMIN_PASSWORD 와 다릅니다."
          echo "   고치기: 앱스 스크립트 편집기 → ⚙ 프로젝트 설정 → 스크립트 속성 → ADMIN_PASSWORD 값을 복사한 뒤"
          echo "           bash deploy/키서버점검.sh --고치기" ;;
    JSON아님) echo "❌ 키 서버가 로그인 화면을 보냅니다 — 앱스 스크립트 [배포 관리]에서 액세스를 «모든 사용자»로." ;;
    닿지않음*) echo "❌ 키 서버에 닿지 못했습니다 — KEYSERVER_URL(/exec 주소)이 맞는지 보세요. ($RES)" ;;
    *) echo "⚠ 키 서버 답: $RES" ;;
  esac
  exit 0
fi

# ── 고치기 ──
echo
echo "앱스 스크립트 → ⚙ 프로젝트 설정 → 스크립트 속성 의 ADMIN_PASSWORD 값을 붙여 넣으세요 (화면에 안 보입니다)."
IFS= read -rs -p "ADMIN_PASSWORD: " NEW_PW; echo
[ -n "$NEW_PW" ] || { echo "비었습니다. 그만둡니다."; exit 1; }
# 붙여 넣은 값에 딸려 온 앞뒤 빈칸 때문에 헷갈리지 않게, 받은 글자 수를 보여 준다(값은 안 보인다).
TRIM_LEN="$(KS_PW="$NEW_PW" python3 -c 'import os; print(len(os.environ["KS_PW"].strip()))')"
echo "  받은 글자 수: ${#NEW_PW}자 (앞뒤 빈칸 빼면 ${TRIM_LEN}자) — 스크립트 속성의 값 글자 수와 같은지 보세요."
RES="$(try_pw "$NEW_PW")"
if [ "$RES" != "맞음" ]; then
  echo "❌ 키 서버가 이 비밀번호도 받지 않습니다($RES). 아무것도 안 바꿨습니다."
  echo "   가장 흔한 까닭: 대시보드가 쓰는 키 서버(주소 ${KS_URL:0:55}…)와 값을 복사한 앱스 스크립트 프로젝트가 다릅니다."
  echo "   그 프로젝트의 [배포] → [배포 관리] 웹 앱 주소가 위 주소와 같은지 보세요."
  exit 1
fi
echo "✅ 키 서버가 받습니다. 대시보드 비밀 저장소에 넣습니다."
if ! gcloud secrets describe "$SECRET_NAME" >/dev/null 2>&1; then
  gcloud secrets create "$SECRET_NAME" --replication-policy=automatic >/dev/null
fi
printf '%s' "$NEW_PW" | gcloud secrets versions add "$SECRET_NAME" --data-file=- >/dev/null
SA="$(printf '%s' "$json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["spec"]["template"]["spec"].get("serviceAccountName",""))')"
if [ -z "$SA" ]; then
  SA="$(gcloud projects describe "$(gcloud config get-value project 2>/dev/null)" --format='value(projectNumber)')-compute@developer.gserviceaccount.com"
fi
gcloud secrets add-iam-policy-binding "$SECRET_NAME" --member="serviceAccount:$SA" \
  --role=roles/secretmanager.secretAccessor >/dev/null
echo "대시보드를 새 비밀번호로 다시 띄웁니다 (1~2분)…"
gcloud run services update "$SERVICE" --region="$REGION" \
  --update-secrets "KEYSERVER_PASSWORD=$SECRET_NAME:latest" --quiet >/dev/null
unset NEW_PW
echo "✅ 끝. 접속키 화면에서 [발급] → [발송] 을 다시 해 보세요."
