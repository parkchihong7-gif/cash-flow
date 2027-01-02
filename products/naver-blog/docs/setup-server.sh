(
set -e
S={{SERVER}}; R=us-central1
# 구글이 방금 만든 것을 아직 모를 때가 있다 — 몇 번 기다렸다 다시 한다.
retry() { for i in 1 2 3 4; do "$@" && return 0; echo "   (구글이 준비하는 중 — 15초 뒤 다시)" >&2; sleep 15; done; "$@"; }
new_project_help() {
  NEWP=$S-$(openssl rand -hex 2)
  echo "   지금 구글 계정: $(gcloud config get-value account 2>/dev/null)  ·  지금 프로젝트: $P"
  echo "   이 계정의 새 프로젝트로 하면 됩니다. 아래 두 줄을 붙여 넣은 뒤, 이 명령을 **그대로 다시 붙여넣기** 하세요:"
  echo "      gcloud projects create $NEWP --name=blog-posting"
  echo "      gcloud config set project $NEWP"
}
P=$(gcloud config get-value project 2>/dev/null || true)
if [ -z "$P" ]; then
  # 검은 창에 프로젝트가 안 정해져 있으면: 하나뿐이면 그것을, 없으면 새로 만든다. 여럿이면 고르게 한다.
  N=$(gcloud projects list --format='value(projectId)' 2>/dev/null | grep -c . || true)
  if [ "$N" = 1 ]; then
    P=$(gcloud projects list --format='value(projectId)'); echo "▶ 0/5 프로젝트 $P 를 씁니다"
  elif [ "$N" = 0 ]; then
    P=$S-$(openssl rand -hex 2); echo "▶ 0/5 프로젝트 $P 만들기"
    gcloud projects create $P --name="blog-posting"
  else
    echo "⚠ 프로젝트가 여러 개입니다. 쓸 것의 ID 를 골라 아래 한 줄을 친 뒤 다시 붙여넣으세요:"
    gcloud projects list --format='table(projectId,name)'
    echo "   gcloud config set project 고른-프로젝트-ID"; false
  fi
  gcloud config set project $P
fi
# 결제 상태를 **읽을 수 있을 때만** 손댄다. 못 읽으면(그 프로젝트 결제를 다른 계정이 관리) 이미 연결된
# 것을 억지로 바꾸려다 «permission denied» 로 멈추므로, 건드리지 않고 넘어간다.
BILL=$(gcloud billing projects describe $P --format='value(billingEnabled)' 2>/dev/null || echo "모름")
if [ "$BILL" != "True" ] && [ "$BILL" != "모름" ]; then
  # 서버를 세우려면 결제 계정이 연결돼 있어야 한다(무료 한도 안이라 거의 0원). 있으면 이어 주고, 없으면 만들 곳을 알려 준다.
  BA=$(gcloud billing accounts list --filter=open=true --format='value(name)' --limit=1 2>/dev/null)
  if [ -n "$BA" ]; then
    echo "▶ 0/5 결제 계정 연결"
    gcloud billing projects link $P --billing-account=${BA##*/} || {
      echo ""
      echo "⚠ 이 프로젝트($P)에는 결제를 이을 권한이 없어 멈췄습니다 (서버는 아직 안 만들어졌습니다)."
      new_project_help
      false; }
  else
    echo ""
    echo "⚠ 이 구글 계정에 결제 계정이 없어 여기서 멈췄습니다 (서버는 아직 안 만들어졌습니다)."
    echo "   ① 아래 주소를 열어 [무료로 시작하기] → 카드 등록 (무료 한도 안이라 거의 0원, 자동 결제 안 됨)"
    echo "      https://console.cloud.google.com/freetrial"
    echo "   ② 끝나면 이 명령을 **그대로 다시 붙여넣기** — 결제 계정 연결부터 이어서 합니다 (프로젝트: $P)"; false
  fi
fi
echo "▶ 1/5 필요한 기능 켜기 (1~2분)"
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com cloudscheduler.googleapis.com storage.googleapis.com || {
  echo ""
  echo "⚠ 기능을 켜지 못해 멈췄습니다 (서버는 아직 안 만들어졌습니다). 이 프로젝트에 결제가 연결돼 있지 않거나 권한이 없습니다."
  new_project_help
  false; }
echo "▶ 2/5 저장통 만들기 (글이 쌓이는 곳)"
B=$S-data-$P
gcloud storage buckets describe gs://$B >/dev/null 2>&1 || retry gcloud storage buckets create gs://$B --location=$R
# 새 프로젝트의 기본 서비스 계정은 권한이 비어 있어 빌드·저장통 읽기가 막힌다(PERMISSION_DENIED). 필요한 만큼만 준다.
SA=$(gcloud projects describe $P --format='value(projectNumber)')-compute@developer.gserviceaccount.com
retry gcloud projects add-iam-policy-binding $P --member=serviceAccount:$SA --role=roles/run.builder --condition=None --quiet >/dev/null
retry gcloud storage buckets add-iam-policy-binding gs://$B --member=serviceAccount:$SA --role=roles/storage.objectAdmin >/dev/null
echo "▶ 3/5 프로그램 받기"
# 받다가 끊겼거나 손댄 폴더가 있으면 옆으로 치우고 새로 받는다.
if [ -d ~/maim ] && ! git -C ~/maim pull -q; then mv ~/maim ~/maim.old-$(openssl rand -hex 2); fi
[ -d ~/maim ] || git clone -q https://github.com/parkchihong7-gif/maim.git ~/maim
cd ~/maim
# «서버 이름이 있다» 가 아니라 «제대로 떠 있다» 를 본다. 세우다 실패한 서버도 이름은 남는다.
if [ -n "$(gcloud run services describe $S --region=$R --format='value(status.latestReadyRevisionName)' 2>/dev/null)" ]; then
  echo "▶ 4/5 서버가 이미 있습니다 — 설정을 지키려고 다시 세우지 않습니다"
else
  [ -s ~/$S-비밀번호.txt ] || openssl rand -hex 6 > ~/$S-비밀번호.txt
  PW=$(cat ~/$S-비밀번호.txt)
  echo "▶ 4/5 서버 세우기 (5~10분 — 이 창을 닫지 마세요)"
  echo "   (방금 준 권한이 퍼지길 90초 기다립니다)"; sleep 90
  deploy_it() { gcloud run deploy $S --source . --region=$R --allow-unauthenticated --quiet \
    --memory=2Gi --min-instances=0 --max-instances=1 --concurrency=80 --timeout=1800 \
    --set-env-vars=HOST=0.0.0.0,DATA_DIR=/tmp/maim-state,HOME=/tmp/maim-state/home,GCS_STATE_BUCKET=$B,TIMEZONE=Asia/Seoul,CLAUDE_BIN=claude,DASHBOARD_TOKEN=$PW,KEYSERVER_URL={{KEYSERVER_URL}},KEYSERVER_PROGRAM={{PROGRAM}}; }
  # 방금 준 권한은 퍼지는 데 1~2분 걸릴 수 있다 — 처음 실패하면 한 번만 기다렸다 다시 세운다.
  deploy_it || { echo "   (권한이 퍼지는 중 — 1분 기다렸다 한 번 더 세웁니다)"; sleep 60; deploy_it; }
fi
URL=$(gcloud run services describe $S --region=$R --format='value(status.url)')
PW=$(cat ~/$S-비밀번호.txt 2>/dev/null || true)
# 검은 창의 파일이 지워졌으면 서버에 적힌 값을 읽는다.
[ -n "$PW" ] || PW=$(gcloud run services describe $S --region=$R --format=json | python3 -c 'import json,sys; print(next((e.get("value","") for e in json.load(sys.stdin)["spec"]["template"]["spec"]["containers"][0]["env"] if e["name"]=="DASHBOARD_TOKEN"),""))')
# 서버가 실제로 답하는지 보고 나서 «완료» 를 말한다.
curl -fsS --retry 5 --retry-delay 10 --retry-all-errors --max-time 60 "$URL/api/health" | grep -q '"writable":true' || {
  echo ""
  echo "⚠ 서버는 만들어졌는데 아직 제대로 답하지 않습니다. 2~3분 뒤 이 명령을 그대로 다시 붙여넣어 주세요."
  false; }
echo "▶ 5/5 아침 6시 자동 준비 걸기"
if gcloud scheduler jobs describe $S-daily --location=$R >/dev/null 2>&1; then
  # 서버를 다시 세웠으면 주소·암호가 바뀌었을 수 있다. 시각은 건드리지 않는다.
  gcloud scheduler jobs update http $S-daily --location=$R --uri="$URL/api/run/daily" --update-headers="x-dashboard-token=$PW" >/dev/null
else
  retry gcloud scheduler jobs create http $S-daily --location=$R --schedule="0 6 * * *" --time-zone="Asia/Seoul" --uri="$URL/api/run/daily" --http-method=POST --attempt-deadline=1800s --headers="x-dashboard-token=$PW" >/dev/null
fi
echo ""
echo "🎉 완료! 사장님 접속 주소 → $URL"
echo "   관리용 비밀번호 → $PW   (검은 창의 ~/$S-비밀번호.txt 에도 저장해 두었습니다)"
)
