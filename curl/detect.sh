#!/usr/bin/env bash
# Opami Protect, plain curl: steps 1 and 2 of the four. Steps 3 and 4 are in python/ and js/.
# Placeholders are pseudonymisation, not anonymity: context can still point at a person.
# Needs OPAMI_API_KEY, curl 7.76+ (for --fail-with-body) and jq.
# TEXT overrides the sample ticket.
set -euo pipefail

command -v jq >/dev/null || { echo "This script needs jq: https://jqlang.org" >&2; exit 1; }
: "${OPAMI_API_KEY:?Set OPAMI_API_KEY first}"
URL="https://api-protect.opami.ai/v1/detect"
TEXT="${TEXT:-👋 Ana Silva from Lusomar says her tax number 123 456 789 is wrong on \
invoice 2041. She wrote from ana.silva@lusomar.example and wants \
Bruno Costa to call her. Ana also asked Marta Reis to join.}"

# 1. Send text
# Two calls to show both kinds of result; each is billed. In your app, the call
# with output "placeholders" alone is enough: its response has the same detections.
# jq builds the JSON body, so any TEXT stays valid JSON. This script needs jq.
# printf is a shell builtin, so the text and the key stay out of the process list (ps). Copy this pattern into your own scripts.
BODY="$(printf '%s' "$TEXT" | jq -Rsc '{model: "protect-v1", text: .}')"
printf '%s' "$BODY" | curl -sS --fail-with-body --max-time 65 "$URL" \
  -H @<(printf 'Authorization: Bearer %s' "$OPAMI_API_KEY") \
  -H "Content-Type: application/json" \
  --data-binary @-
echo

# 2. Get badges back
# Same call with output "placeholders": the response adds
# placeholder_text (safe to send to a model) and placeholders
# (the map you keep in memory to restore real details later).
BODY="$(printf '%s' "$TEXT" | jq -Rsc '{model: "protect-v1", text: ., output: "placeholders"}')"
printf '%s' "$BODY" | curl -sS --fail-with-body --max-time 65 "$URL" \
  -H @<(printf 'Authorization: Bearer %s' "$OPAMI_API_KEY") \
  -H "Content-Type: application/json" \
  --data-binary @-
echo

# 3. Call your model: send placeholder_text to it. See python/ and js/.
# 4. Put real details back: restore with the placeholders map. See python/ and js/.
