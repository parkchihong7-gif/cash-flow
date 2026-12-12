#!/usr/bin/env bash
# 17번 «AI 루틴 대시보드» — AI 키 금고의 주 열쇠를 클라우드에 넣는다.
#
#   bash products/routine-hub/cloud.sh
#
# 화면(연결 → AI 추가)에서 붙여 넣는 AI 키는 **암호로 잠가서** 장부에 넣는다. 그 암호의 주 열쇠가
# 이것이다. 기계가 만들어 Secret Manager 에 넣고, 대시보드가 읽게 한다. **한 번만** 돌리면 되고,
# 다시 돌려도 열쇠를 바꾸지 않는다(바꾸면 넣어 둔 AI 키를 못 푼다).
#
# 먼저 `bash deploy/올리기.sh` 로 대시보드를 올려 둔다. 열쇠 값은 화면에 찍지 않는다.

set -euo pipefail

SERVICE=cash-flow
SECRET=routine-hub-secret-key
ENV_NAME=ROUTINE_HUB_SECRET_KEY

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
NUMBER=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')
RUNNER="${NUMBER}-compute@developer.gserviceaccount.com"

gcloud services enable secretmanager.googleapis.com --quiet >/dev/null

if gcloud secrets describe "$SECRET" >/dev/null 2>&1; then
  echo "· 금고 열쇠가 이미 있습니다. 그대로 씁니다."
else
  python3 -c "import secrets; print(secrets.token_urlsafe(48), end='')" \
    | gcloud secrets create "$SECRET" --data-file=- >/dev/null
  echo "✓ 금고 열쇠를 만들었습니다."
fi

gcloud secrets add-iam-policy-binding "$SECRET" \
  --member="serviceAccount:$RUNNER" --role="roles/secretmanager.secretAccessor" --quiet >/dev/null

gcloud run services update "$SERVICE" --region "$REGION" \
  --update-secrets "${ENV_NAME}=${SECRET}:latest" --quiet >/dev/null

echo "✓ 끝났습니다. 대시보드의 «연결 → ＋ AI 추가» 에서 키를 붙여 넣을 수 있습니다."
echo "  ⚠ 이 열쇠($SECRET)를 지우거나 바꾸면 넣어 둔 AI 키를 못 풉니다. 그때는 화면에서 키를 다시 넣어야 합니다."
