#!/usr/bin/env bash
# Build from source and deploy FloorVox to Cloud Run.
# Usage: bash deploy/deploy_cloud_run.sh   (uses the active gcloud project)
set -euo pipefail
PROJECT_ID=$(gcloud config get-value project)
SERVICE=${SERVICE:-floorvox}
REGION=${REGION:-asia-south1}

gcloud run deploy "$SERVICE" \
  --source . \
  --region "$REGION" \
  --service-account "floorvox-app@${PROJECT_ID}.iam.gserviceaccount.com" \
  --allow-unauthenticated \
  --set-env-vars "APP_ENV=cloud,GOOGLE_CLOUD_PROJECT=${PROJECT_ID}"
