#!/usr/bin/env bash
# Run one example and check R-28's "green" rule. See TS-28.
set -u

USAGE='usage: run_example.sh answer <command…> | json-lines <N> <command…>'
usage() { echo "$USAGE" >&2; exit 2; }

[ $# -ge 1 ] || usage
mode=$1
shift
case "$mode" in
  answer) ;;
  json-lines)
    [ $# -ge 1 ] || usage
    n=$1
    shift
    case "$n" in
      '' | *[!0-9]*) usage ;;
    esac
    [ "$n" -ge 1 ] || usage
    ;;
  *) usage ;;
esac
[ $# -ge 1 ] || usage

cmd="$*"
out=$(mktemp "${TMPDIR:-/tmp}/run_example.XXXXXX") || exit 1
trap 'rm -f "$out"' EXIT

fail() {
  echo "run_example: FAIL $cmd: $1" >&2
  exit 1
}

"$@" >"$out"
rc=$?
cat "$out"

[ "$rc" -eq 0 ] || fail "exit $rc"

if [ "$mode" = answer ]; then
  k=$(grep -c '^Answer: ' "$out")
  [ "$k" -ge 1 ] || fail "no Answer: line"
  [ "$k" -eq 1 ] || fail "$k Answer: lines"
  block=$(sed -n '/^Answer: /,$p' "$out")
  case "$block" in
    *"Ana Silva"*) ;;
    *) fail "Answer: block lacks Ana Silva" ;;
  esac
  left=$(printf '%s\n' "$block" | grep -oE '\[[A-Z][A-Z0-9_]*_[0-9]+\]' | head -n 1)
  [ -z "$left" ] || fail "placeholder left: $left"
else
  k=$(grep -c '[^[:space:]]' "$out")
  [ "$k" -eq "$n" ] || fail "expected $n lines, got $k"
  i=0
  while IFS= read -r line; do
    i=$((i + 1))
    printf '%s' "$line" | jq -e 'type == "object" and (.detections | type == "array")' >/dev/null 2>&1 \
      || fail "line $i is not a detect response"
  done < <(grep '[^[:space:]]' "$out")
fi

echo "run_example: OK $cmd"
