#!/usr/bin/env bash
# Maps the Opami, OpenAI, Anthropic and LangSmith API hosts to loopback so that
# nothing in a CI job can reach them, then checks that the block works.
#
# This script must run in every CI job before tests or examples (R-27).
# raw.githubusercontent.com is deliberately not blocked, because setup
# actions use it.
set -euo pipefail

HOSTS=(api-protect.opami.ai api.openai.com api.anthropic.com api.smith.langchain.com)

for host in "${HOSTS[@]}"; do
  for addr in 127.0.0.1 ::1; do
    line="$addr $host"
    if ! grep -qxF "$line" /etc/hosts; then
      echo "$line" | sudo tee -a /etc/hosts >/dev/null
    fi
  done
done

for host in "${HOSTS[@]}"; do
  ok=1
  while read -r addr _; do
    case "$addr" in
      127.0.0.1|::1) ;;
      *) ok=0 ;;
    esac
  done < <(getent ahosts "$host")
  if [ -z "$(getent ahosts "$host")" ]; then ok=0; fi
  if curl -sS --max-time 5 "https://$host/" >/dev/null 2>&1; then ok=0; fi
  if [ "$ok" -ne 1 ]; then
    echo "network block for $host is not working"
    exit 1
  fi
done

echo "blocked: ${HOSTS[*]}"
