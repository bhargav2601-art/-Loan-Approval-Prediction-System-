#!/usr/bin/env bash
set -Eeuo pipefail

APP_DIR=/home/ec2-user/-Loan-Approval-Prediction-System-
TARGET="${1:?Pass the exact commit SHA}"
SERVICE=loan-approval.service

[[ "$TARGET" =~ ^[0-9a-f]{40}$ ]] || { echo "Invalid commit SHA"; exit 2; }

exec 9>/tmp/smartloan-deploy.lock
flock -n 9 || { echo "Another deployment is running"; exit 3; }

cd "$APP_DIR"
[[ -z "$(git status --porcelain)" ]] || { echo "Checkout has local changes"; exit 4; }

git fetch origin main
[[ "$(git rev-parse origin/main)" == "$TARGET" ]] ||
  { echo "Target is not the current origin/main"; exit 5; }

PREVIOUS=$(git rev-parse HEAD)

health_check() {
  for attempt in {1..30}; do
    if curl -fsS --max-time 5 http://127.0.0.1:5001/api/health >/dev/null; then
      return 0
    fi
    sleep 2
  done
  return 1
}

rollback() {
  trap - ERR
  echo "Deployment failed; restoring $PREVIOUS"
  git reset --hard "$PREVIOUS"
  ./venv/bin/python -m pip install -r requirements.txt
  npm --prefix frontend ci
  npm --prefix frontend run build
  sudo systemctl restart "$SERVICE"
  health_check || echo "Rollback health check failed; inspect the service journal"
  exit 1
}
trap rollback ERR

git reset --hard "$TARGET"
./venv/bin/python -m pip install -r requirements.txt
npm --prefix frontend ci
npm --prefix frontend run build

# Controlled lab failure: exercise rollback after code/build, before restart.
if [[ "${SMARTLOAN_DEPLOY_TEST_FAIL:-0}" == 1 ]]; then
  echo "Intentional deployment failure"
  false
fi

sudo systemctl restart "$SERVICE"
health_check
trap - ERR
echo "Deployment succeeded: $TARGET"
