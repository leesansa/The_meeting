#!/usr/bin/env bash
# 서버 테스트, 화면 테스트, 빌드, 린트를 동시에 실행한다. MySQL이 필요하다 (docs/setup.md 6절).
# pytest는 실행할 때마다 새 DB를 만들므로 여러 묶음을 동시에 돌려도 섞이지 않는다.
cd "$(dirname "$0")/.." || exit 1
py=.venv/bin/python; [ -x "$py" ] || py=.venv/Scripts/python
groups=$(nproc 2>/dev/null || echo 2); [ "$groups" -gt 4 ] && groups=4
out=$(mktemp -d) || exit 1
command -v cygpath >/dev/null && out=$(cygpath -m "$out")
trap 'rm -rf "$out"' EXIT

names=(); pids=()
start() { local name=$1; shift; "$@" > "$out/$name.log" 2>&1 & names+=("$name"); pids+=($!); }

for ((g = 0; g < groups; g++)); do
  start "pytest-$g" "$py" -m pytest -q -p no:cacheprovider --basetemp="$out/tmp-$g" \
    $(ls tests/test_*.py | awk -v n="$groups" -v g="$g" 'NR % n == g')
done
start vitest npm --prefix frontend test
start build npm --prefix frontend run build
start lint npm --prefix frontend run lint

failed=0
for i in "${!pids[@]}"; do
  if wait "${pids[$i]}"; then
    echo "[통과] ${names[$i]}: $(grep -E 'passed|Tests |built in' "$out/${names[$i]}.log" | tail -1)"
  else
    failed=1; echo "[실패] ${names[$i]}"; tail -40 "$out/${names[$i]}.log"
  fi
done
exit $failed
