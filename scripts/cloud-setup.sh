#!/usr/bin/env bash
# Claude Code 클라우드 세션의 개발 환경 준비. .claude/settings.json의 SessionStart 훅이 부른다.
# 로컬에서는 아무것도 하지 않는다. 다시 실행해도 된다.
[ "${CLAUDE_CODE_REMOTE:-}" = "true" ] || exit 0
cd "$(dirname "$0")/.." || exit 0
umask 077
work="$HOME/.cache/meeting-cloud"; mkdir -p "$work"
export PATH="$PATH:/usr/sbin:$HOME/.local/bin"  # mysqld, codex 위치
as_root=(); [ "$(id -u)" = 0 ] || as_root=(sudo -n)  # 비밀번호를 물어보며 멈추지 않게 한다

apt_install() {
  "${as_root[@]}" timeout 120 apt-get update -q &&
    "${as_root[@]}" timeout 300 env DEBIAN_FRONTEND=noninteractive apt-get install -y -q "$@"
}

python_deps() {
  if [ ! -x .venv/bin/pip ]; then python3 -m venv --clear .venv || return 1; fi
  timeout 400 .venv/bin/pip install -q -e '.[dev]'
}

node_deps() {
  [ frontend/node_modules/.package-lock.json -nt frontend/package-lock.json ] || timeout 300 npm --prefix frontend ci
}

codex_cli() {
  command -v codex || timeout 200 npm install -g @openai/codex || timeout 200 npm install -g --prefix "$HOME/.local" @openai/codex
}

port_open() { (exec 3<>/dev/tcp/127.0.0.1/3306) 2>/dev/null; }

# tests/conftest.py의 기본 주소(root:root@127.0.0.1:3306)에 맞춘 테스트 전용 DB. 실제 데이터를 넣지 않는다.
mysql_db() {
  port_open && return 0
  if timeout 20 docker info >/dev/null 2>&1 && timeout 180 docker compose up -d --wait mysql; then return 0; fi
  if ! command -v mysqld; then
    apt_install mysql-server || return 1
    # 패키지가 띄운 기본 서버는 root 비밀번호가 달라 쓰지 않는다. 방금 설치한 것이라 멈춰도 된다.
    "${as_root[@]}" timeout 60 service mysql stop || true
  fi
  local dir="$work/mysql" user; user=$(id -un)
  if [ ! -f "$dir/init.sql" ]; then  # 초기화가 끝나야 만들어지는 파일. 없으면 처음부터 다시 한다.
    rm -rf "$dir"; mkdir -p "$dir"
    timeout 120 mysqld --no-defaults --initialize-insecure --user="$user" --datadir="$dir/data" || return 1
    echo "ALTER USER 'root'@'localhost' IDENTIFIED BY 'root';" > "$dir/init.sql"
  fi
  nohup mysqld --no-defaults --user="$user" --datadir="$dir/data" --bind-address=127.0.0.1 --port=3306 \
    --socket="$dir/mysql.sock" --pid-file="$dir/mysql.pid" --mysqlx=0 --skip-log-bin \
    --character-set-server=utf8mb4 --collation-server=utf8mb4_0900_ai_ci --ngram-token-size=2 \
    --init-file="$dir/init.sql" > "$dir/server.log" 2>&1 < /dev/null &
  for _ in $(seq 60); do port_open && return 0; sleep 1; done
  return 1
}

# 포트만 열린 다른 서버를 준비된 것으로 보지 않도록, 테스트가 쓰는 계정으로 접속해 본다.
db_login() {
  .venv/bin/python - <<'PY'
import pymysql
pymysql.connect(host="127.0.0.1", port=3306, user="root", password="root", connect_timeout=5).close()
PY
}

report() { if [ "$2" = 0 ]; then echo "[준비됨] $1"; else echo "[실패] $1 (로그: $work/$1.log)"; fi; }

pids=(); steps=(python_deps node_deps mysql_db codex_cli)
for step in "${steps[@]}"; do "$step" > "$work/$step.log" 2>&1 & pids+=($!); done
for i in "${!steps[@]}"; do wait "${pids[$i]}"; report "${steps[$i]}" $?; done
db_login > "$work/db_login.log" 2>&1; report db_login $?
codex login status >/dev/null 2>&1 || echo "[확인 필요] Codex 로그인이 없어 GPT 아스트라를 쓸 수 없습니다. 진행 기록의 '클라우드에서 아스트라 쓰기'를 보세요."
echo "이어서 할 작업: docs/superpowers/plans/2026-12-24-react-frontend-progress.md"
exit 0  # 실패해도 세션은 시작하고, 위 출력으로 알린다
