#!/usr/bin/env bash
# Build from source and deploy FloorVox to Cloud Run.
# Usage: bash deploy/deploy_cloud_run.sh   (uses the active gcloud project)
# Override any value: LIVE_MODEL_LOCATION=us-central1 bash deploy/deploy_cloud_run.sh
set -euo pipefail
# Run from the project root wherever the script is started from: the build needs the Dockerfile,
# and .env and .gcloudignore are read from there.
cd "$(dirname "$0")/.."
test -f Dockerfile || { echo "Dockerfile not found in $(pwd)"; exit 1; }
PROJECT_ID=$(gcloud config get-value project)
SERVICE=${SERVICE:-floorvox}
REGION=${REGION:-asia-south1}                          # Cloud Run + Firestore
FIRESTORE_DATABASE=${FIRESTORE_DATABASE:-floorvox-db}
LIVE_MODEL=${LIVE_MODEL:-gemini-3.8-live}
LIVE_MODEL_LOCATION=${LIVE_MODEL_LOCATION:-asia-south1}  # Step 1 result
TEXT_MODEL=${TEXT_MODEL:-gemini-3.8-flash}
TEXT_MODEL_LOCATION=${TEXT_MODEL_LOCATION:-global}       # Step 1 result
LIVE_VAD_SILENCE_MS=${LIVE_VAD_SILENCE_MS:-800}          # Step 2 result
PLANT_REJECT_RATE_LIMIT=${PLANT_REJECT_RATE_LIMIT:-0.05}  # plant rules (ADR 0007)
PLANT_APPROVAL_LIMIT_INR=${PLANT_APPROVAL_LIMIT_INR:-5000}
PLANT_UNDO_WINDOW_S=${PLANT_UNDO_WINDOW_S:-120}
PLANT_MIN_TRIAL_PIECES=${PLANT_MIN_TRIAL_PIECES:-10}
PLANT_TIMEZONE=${PLANT_TIMEZONE:-Asia/Kolkata}
ERPNEXT_URL=${ERPNEXT_URL:-https://floorvox-dev.m.frappe.cloud}  # Step 3: ERPNext site
AGENT_SEARCH_ENGINE=${AGENT_SEARCH_ENGINE:-floorvox-knowledge-app}  # Step 7 (empty = in-memory)
# Step 10: the plant head's agent on Agent Runtime, for the console's "Ask FloorVox" panel.
# Taken from .env when not set; empty = the panel says the agent is not deployed.
PLANT_HEAD_AGENT_RESOURCE=${PLANT_HEAD_AGENT_RESOURCE:-$(grep -s '^PLANT_HEAD_AGENT_RESOURCE=' .env | cut -d= -f2- | tr -d '\r')}

# --timeout 3600: a voice session is one long WebSocket request (Cloud Run maximum is 60 min).
# --session-affinity: a reconnecting browser lands on the same instance where possible.
gcloud run deploy "$SERVICE" \
  --source . \
  --project "$PROJECT_ID" \
  --region "$REGION" \
  --service-account "floorvox-app@${PROJECT_ID}.iam.gserviceaccount.com" \
  --allow-unauthenticated \
  --timeout 3600 \
  --session-affinity \
  --set-secrets "ERPNEXT_API_KEY=erpnext-api-key:latest,ERPNEXT_API_SECRET=erpnext-api-secret:latest" \
  --set-env-vars "APP_ENV=cloud,GOOGLE_CLOUD_PROJECT=${PROJECT_ID},FIRESTORE_DATABASE=${FIRESTORE_DATABASE},LIVE_MODEL=${LIVE_MODEL},LIVE_MODEL_LOCATION=${LIVE_MODEL_LOCATION},TEXT_MODEL=${TEXT_MODEL},TEXT_MODEL_LOCATION=${TEXT_MODEL_LOCATION},LIVE_VAD_SILENCE_MS=${LIVE_VAD_SILENCE_MS},ERPNEXT_URL=${ERPNEXT_URL},PLANT_REJECT_RATE_LIMIT=${PLANT_REJECT_RATE_LIMIT},PLANT_APPROVAL_LIMIT_INR=${PLANT_APPROVAL_LIMIT_INR},PLANT_UNDO_WINDOW_S=${PLANT_UNDO_WINDOW_S},PLANT_MIN_TRIAL_PIECES=${PLANT_MIN_TRIAL_PIECES},PLANT_TIMEZONE=${PLANT_TIMEZONE},AGENT_SEARCH_ENGINE=${AGENT_SEARCH_ENGINE},PLANT_HEAD_AGENT_RESOURCE=${PLANT_HEAD_AGENT_RESOURCE}"
