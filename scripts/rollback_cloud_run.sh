#!/usr/bin/env bash
# Instant Cloud Run rollback script with post-rollback /healthz and /readyz verification.
#
# Usage:
#   ./scripts/rollback_cloud_run.sh [SERVICE] [PROJECT] [REGION] [TARGET_REVISION]
# Defaults match the live SDA: Study & Discovery AI deployment.

set -euo pipefail

SERVICE="${1:-study-bhooot}"
PROJECT="${2:-innate-zoo-f4flp}"
REGION="${3:-asia-east1}"
TARGET_REVISION="${4:-}"

echo "Checking revisions for ${SERVICE} (${PROJECT} / ${REGION})..."

CURRENT_REVISION="$(gcloud run services describe "${SERVICE}" \
  --project="${PROJECT}" \
  --region="${REGION}" \
  --format='value(status.traffic[0].revisionName)')"

if [[ -z "${TARGET_REVISION}" ]]; then
  TARGET_REVISION="$(gcloud run revisions list \
    --service="${SERVICE}" \
    --project="${PROJECT}" \
    --region="${REGION}" \
    --sort-by='~metadata.creationTimestamp' \
    --filter="status.conditions.type=Ready AND status.conditions.status=True AND metadata.name!=${CURRENT_REVISION}" \
    --limit=1 \
    --format='value(metadata.name)')"
fi

if [[ -z "${TARGET_REVISION}" ]]; then
  echo "ERROR: No previous healthy revision found to roll back to." >&2
  exit 1
fi

echo "Current revision: ${CURRENT_REVISION}"
echo "Rolling back 100% traffic to: ${TARGET_REVISION}"

gcloud run services update-traffic "${SERVICE}" \
  --project="${PROJECT}" \
  --region="${REGION}" \
  --to-revisions="${TARGET_REVISION}=100" \
  --quiet

SERVICE_URL="$(gcloud run services describe "${SERVICE}" \
  --project="${PROJECT}" \
  --region="${REGION}" \
  --format='value(status.url)')"

# Note: Google Frontend intercepts /healthz on Cloud Run with its own 404 page; verify /readyz.
echo "Verifying ${SERVICE_URL}/readyz..."
curl -fsS --max-time 10 "${SERVICE_URL}/readyz" && echo
echo "Rollback complete: ${SERVICE} is now serving 100% on ${TARGET_REVISION}."
