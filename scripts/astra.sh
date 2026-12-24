#!/usr/bin/env bash
# GPT 아스트라(Codex CLI)에 구현이나 검토를 맡긴다. 규칙은 CLAUDE.md의 "에이전트 분담과 검토".
# 사용법: scripts/astra.sh implement|review <지시서> <결과 파일> [이어서 할 세션 ID]
set -u
[ $# -ge 3 ] || { sed -n 2,3p "$0"; exit 2; }
command -v codex >/dev/null || { echo "codex 명령이 없습니다: npm install -g @openai/codex"; exit 1; }
codex login status >/dev/null 2>&1 || { echo "Codex에 로그인되어 있지 않습니다: codex login --device-auth"; exit 1; }

root=$(cd "$(dirname "$0")/.." && pwd)
command -v cygpath >/dev/null && root=$(cygpath -m "$root")
options=(-m "${ASTRA_MODEL:-gpt-6.3-astra}" --ignore-user-config -C "$root" --color never -o "$3"
         -c "model_reasoning_effort=\"${ASTRA_EFFORT:-medium}\"")
case $1 in
  # 테스트 DB에 접속하려면 네트워크가 필요하다.
  implement) options+=(-s workspace-write -c sandbox_workspace_write.network_access=true) ;;
  review) options+=(-s read-only) ;;
  *) echo "implement 또는 review를 쓰세요"; exit 2 ;;
esac
case $(uname -s) in MINGW*|MSYS*) options+=(-c 'windows.sandbox="elevated"') ;; esac

mkdir -p "$(dirname "$3")"
if [ $# -ge 4 ]; then
  codex exec "${options[@]}" resume "$4" - < "$2" > "$3.log" 2>&1
else
  codex exec "${options[@]}" --no-subagents - < "$2" > "$3.log" 2>&1
fi
status=$?
grep -m1 -i "session id" "$3.log"
if [ $status -eq 0 ]; then cat "$3"; else tail -20 "$3.log"; fi
exit $status
