#!/usr/bin/env bash
set -euo pipefail

LOCK_FILE="/tmp/feonk_retrain.lock"
LOG_FILE="/tmp/feonk_retraining.log"

exec 200>"$LOCK_FILE"
if ! flock -n 200; then
  echo "[$(date -u +%FT%TZ)] Retraining already in progress; skipping overlap." | tee -a "$LOG_FILE"
  exit 0
fi

echo "[$(date -u +%FT%TZ)] Starting weekly FEONK fraud model retraining..." | tee -a "$LOG_FILE"
python3 -m ml.training.retrain_and_promote 2>&1 | tee -a "$LOG_FILE"
echo "[$(date -u +%FT%TZ)] Weekly retraining completed successfully." | tee -a "$LOG_FILE"
