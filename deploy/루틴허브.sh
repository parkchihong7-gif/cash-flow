#!/usr/bin/env bash
# 17번 «AI 루틴 대시보드» 를 클라우드에서 쓰게 하는 스크립트.
#
# **먼저 `bash deploy/올리기.sh` 로 대시보드를 올린 뒤** Cloud Shell 에서 돌린다.
#
#   bash deploy/루틴허브.sh                  문 열쇠 둘 + 1분 깨우기를 붙인다 (여러 번 돌려도 안전)
#   bash deploy/루틴허브.sh 키 GEMINI_API_KEY   AI 키 하나를 넣는다 (글자는 화면에 안 보임)
#   bash deploy/루틴허브.sh 주소              문 주소 둘을 다시 본다
#
# 하는 일
#   1. 문 열쇠 둘을 **기계가 만들어** Secret Manager 에 넣는다 (사람이 짓지 않는다)
#   2. 대시보드가 그 열쇠를 읽게 하고, 서버를 한 대로 묶는다(장부가 한 벌이라서)
#   3. Cloud Scheduler 가 1분마다 깨우게 한다 — 서버가 잠들어 있어도 루틴이 제때 돈다
#
# 열쇠가 든 주소는 **비밀번호와 같다.** 채팅·메일·저장소에 붙이지 않는다.

set -euo pipefail

SERVICE=cash-flow
MCP_SECRET=routine-hub-mcp-token
HOOK_SECRET=routine-hub-hook-token
JOB=routine-hub-tick

PROJECT=$(gcloud config get-value project 2>/dev/null || true)
if [ -z "$PROJECT" ] || [ "$PROJECT" = "(unset)" ]; then
  echo "✗ 프로젝트가 정해져 있지 않습니다:  gcloud config set project <프로젝트 이름>"
  exit 1
fi
REGION=$(gcloud run services list --filter="metadata.name=$SERVICE" --format='value(REGION)' 2>/dev/null | head -1 || true)
if [ -z "$REGION" ]; then
  echo "✗ 대시보드($SERVICE)가 아직 없습니다. 먼저:  bash deploy/올리기.sh"
  exit 1
fi
URL=$(gcloud run services describe "$SERVICE" --region "$REGION" --format='value(status.url)')
NUMBER=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')
RUNNER="${NUMBER}-compute@developer.gserviceaccount.com"

allow_read() {   # Cloud Run 이 그 비밀을 읽을 수 있게
  gcloud secrets add-iam-policy-binding "$1" \
    --member="serviceAccount:$RUNNER" --role="roles/secretmanager.secretAccessor" --quiet >/dev/null
}

show_doors() {
  local mcp hook
  mcp=$(gcloud secrets versions access latest --secret "$MCP_SECRET")
  hook=$(gcloud secrets versions access latest --secret "$HOOK_SECRET")
  echo
  echo "════════════════════════════════════════════════════"
  echo "  Claude 연결 문 (claude.ai → 설정 → 커넥터 → 맞춤 커넥터 추가)"
  echo "    $URL/mcp/$mcp"
  echo
  echo "  PC 문 (Aside 루틴 하나에 적어 두는 주소)"
  echo "    $URL/hook/$hook/queue"
  echo
  echo "  ⚠ 이 두 주소는 비밀번호와 같습니다. 채팅·메일에 붙이지 마세요."
  echo "    새면:  gcloud secrets delete <이름>  뒤 이 스크립트를 다시 돌리면 새 열쇠가 됩니다."
  echo "════════════════════════════════════════════════════"
}

# ── AI 키 하나 넣기 ──────────────────────────────────────
if [ "${1:-}" = "키" ]; then
  NAME="${2:-}"
  if ! printf '%s' "$NAME" | grep -Eq '^[A-Z][A-Z0-9_]{2,60}$'; then
    echo "✗ 키 이름을 적어 주세요. 예:  bash deploy/루틴허브.sh 키 GEMINI_API_KEY"
    echo "  (대시보드 «AI» 탭에서 그 AI 에 적은 «키 이름» 과 같아야 합니다)"
    exit 1
  fi
  SECRET_NAME="routine-hub-$(printf '%s' "$NAME" | tr 'A-Z_' 'a-z-')"
  printf "  %s 값을 붙여 넣고 Enter (글자는 안 보입니다): " "$NAME"
  read -rs VALUE
  echo
  if [ ${#VALUE} -lt 8 ]; then
    echo "✗ 너무 짧습니다. 넣지 않았습니다."
    exit 1
  fi
  if gcloud secrets describe "$SECRET_NAME" >/dev/null 2>&1; then
    printf '%s' "$VALUE" | gcloud secrets versions add "$SECRET_NAME" --data-file=- >/dev/null
  else
    printf '%s' "$VALUE" | gcloud secrets create "$SECRET_NAME" --data-file=- >/dev/null
  fi
  unset VALUE
  allow_read "$SECRET_NAME"
  gcloud run services update "$SERVICE" --region "$REGION" \
    --update-secrets "${NAME}=${SECRET_NAME}:latest" --quiet >/dev/null
  echo "✓ $NAME 을 넣었습니다. 대시보드 «AI» 탭에서 [연결 확인] 을 눌러 보세요."
  exit 0
fi

if [ "${1:-}" = "주소" ]; then
  show_doors
  exit 0
fi

# ── 1. 문 열쇠 둘 ────────────────────────────────────────
gcloud services enable secretmanager.googleapis.com cloudscheduler.googleapis.com --quiet >/dev/null
for S in "$MCP_SECRET" "$HOOK_SECRET"; do
  if gcloud secrets describe "$S" >/dev/null 2>&1; then
    echo "열쇠    : $S 는 이미 있습니다 (그대로 씁니다)"
  else
    openssl rand -hex 24 | tr -d '\n' | gcloud secrets create "$S" --data-file=- >/dev/null
    echo "열쇠    : $S 를 만들었습니다"
  fi
  allow_read "$S"
done

# ── 2. 대시보드가 열쇠를 읽게 ────────────────────────────
#
# --update-* 만 쓴다(--set-* 는 다른 값을 통째로 지운다).
# --max-instances 1 : 장부(SQLite)가 한 벌이라 서버가 두 대로 늘면 서로 덮어쓴다.
# ROUTINE_HUB_SYNC=1 : Cloud Run 은 답을 보낸 뒤 CPU 를 멈추므로 «지금 돌리기» 를 답하기 전에 끝낸다.
echo "대시보드에 붙이는 중입니다 (1~2분)..."
gcloud run services update "$SERVICE" --region "$REGION" \
  --update-env-vars "ROUTINE_HUB_SYNC=1" \
  --update-secrets "ROUTINE_HUB_MCP_TOKEN=${MCP_SECRET}:latest,ROUTINE_HUB_HOOK_TOKEN=${HOOK_SECRET}:latest" \
  --max-instances 1 \
  --timeout 300 \
  --quiet >/dev/null
echo "대시보드: 붙였습니다"

# ── 3. 1분마다 깨우기 ────────────────────────────────────
HOOK=$(gcloud secrets versions access latest --secret "$HOOK_SECRET")
VERB=create
if gcloud scheduler jobs describe "$JOB" --location "$REGION" >/dev/null 2>&1; then
  VERB=update
fi
gcloud scheduler jobs "$VERB" http "$JOB" --location "$REGION" \
  --schedule "* * * * *" --time-zone "Asia/Seoul" \
  --uri "$URL/hook/$HOOK/tick" --http-method POST \
  --attempt-deadline 300s --quiet >/dev/null
unset HOOK
echo "깨우기  : 1분마다 깨웁니다 ($JOB)"

# ── 4. 확인 ──────────────────────────────────────────────
if gcloud scheduler jobs run "$JOB" --location "$REGION" --quiet >/dev/null 2>&1; then
  echo "확인    : 깨우기를 한 번 보냈습니다. 대시보드 17번 «루틴» 탭의 «마지막으로 깨운 때» 를 보세요."
fi
show_doors
echo
echo "AI 키는 하나씩 넣습니다:   bash deploy/루틴허브.sh 키 GEMINI_API_KEY"
echo "텔레그램을 쓰시면:         bash deploy/루틴허브.sh 키 TELEGRAM_BOT_TOKEN"
echo "깨우기를 멈추려면:         gcloud scheduler jobs pause $JOB --location $REGION"
