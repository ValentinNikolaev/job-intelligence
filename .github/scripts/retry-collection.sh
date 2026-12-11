#!/usr/bin/env bash
set -euo pipefail

branch=$1
case "$PUSH_RETRY_COUNT" in
  0) ;;
  1)
    echo "origin/$branch advanced again during the clean retry; refusing to queue another run." | tee -a "$GITHUB_STEP_SUMMARY"
    exit 2
    ;;
  *)
    echo "::error::Invalid collection retry count."
    exit 1
    ;;
esac

payload=$(jq -cn --arg ref "$branch" --arg probe "${RETRY_PROBE:-}" \
  '{ref: $ref, inputs: {push_retry_count: "1", retry_probe: $probe}}')
response=$(curl --silent --show-error --fail --max-time 30 --request POST \
  --header "Accept: application/vnd.github+json" \
  --header "Authorization: Bearer $GITHUB_TOKEN" \
  --header "Content-Type: application/json" \
  --header "X-GitHub-Api-Version: 2026-03-10" \
  --data "$payload" \
  "$GITHUB_API_URL/repos/$GITHUB_REPOSITORY/actions/workflows/job-intelligence-collection.yml/dispatches") || exit 1

echo "retry_queued=true" >> "$GITHUB_OUTPUT"
echo "Queued one clean collection run from the latest origin/$branch." | tee -a "$GITHUB_STEP_SUMMARY"
if [ -n "$response" ]; then
  url=$(jq -r '.html_url // empty' <<< "$response")
  if [ -n "$url" ]; then
    echo "Retry run: $url" | tee -a "$GITHUB_STEP_SUMMARY"
  fi
fi
